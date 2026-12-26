"""Eksport nagrania LMU do MoTeC i2 (.ld + .ldx z podzialem na okrazenia).

    python to_motec.py records/plik.csv.gz                    # Twoje auto, cala sesja
    python to_motec.py records/plik.csv.gz --driver "Bacon"   # rywal

Kanaly z nagrania (predkosc, gaz, hamulec, bieg, dystans, paliwo, energia, pozycja), a dla auta
gracza takze podwozie: przeciazenia, opony, hamulce, zawieszenie, przeswit. Pogoda, jesli jest.
Wszystkie kanaly maja stala czestotliwosc (--hz), probki sa interpolowane po czasie.

Uklad pliku .ld (naglowek 1762 B, wydarzenie / tor / auto, lista kanalow po 124 B, dane float32)
wedlug publicznych opisow formatu: ldparser i motec-i2.
"""

from __future__ import annotations

import argparse
import os
import struct
import sys
from array import array
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import quoteattr

import csv

import lmu_laps
from analyze import meta_for
from to_tinypedal import strip_invalid_char

HEAD = struct.Struct("<4I20xI24x3HI8s2HI4x16s16x16s16x64s64s64x64s64x1024xI2x64s64s126x")
EVENT = struct.Struct("<64s64s1024sH")
VENUE = struct.Struct("<64s1034xH")
VEHICLE = struct.Struct("<64s128xI32s32s")
CHAN = struct.Struct("<4I4H3Hh32s8s12s40x")
META_PTR = 0x3448
GAP = 1.0                  # s; dluzsza przerwa w danych = trzymamy ostatnia wartosc

# nazwa w MoTeC, skrot, jednostka, kolumna nagrania, mnoznik
MAIN = [("Ground Speed", "Speed", "km/h", "speed", 3.6), ("Throttle Pos", "Throttle", "%", "throttle", 100),
        ("Brake Pos", "Brake", "%", "brake", 100), ("Steering Pos", "Steer", "%", "steering", 100),
        ("Gear", "Gear", "", "gear", 1), ("Engine RPM", "RPM", "rpm", "rpm", 1),
        ("Lap Distance", "LapDist", "m", "lap_dist", 1), ("Fuel Level", "Fuel", "l", "fuel", 1),
        ("Virtual Energy", "VE", "%", "virtual_energy", 100), ("Battery Charge", "SoC", "%", "soc", 100),
        ("Car Coord X", "X", "m", "x", 1), ("Car Coord Y", "Y", "m", "z", 1),
        ("Path Lateral", "PathLat", "m", "path_lateral", 1),
        ("TC Active", "TC", "", "tc_active", 1), ("ABS Active", "ABS", "", "abs_active", 1)]
STEPS = {"gear", "tc_active", "abs_active"}          # bez interpolacji
CHASSIS = [("G Force Lat", "GLat", "G", "ax", 1 / 9.81), ("G Force Long", "GLong", "G", "az", -1 / 9.81),
           ("Ride Height Front", "RHF", "mm", "rh_f", 1000), ("Ride Height Rear", "RHR", "mm", "rh_r", 1000)]
WHEEL = [("Tyre Temp Inner", "TTI", "C", "t_in", 1), ("Tyre Temp Centre", "TTC", "C", "t_mid", 1),
         ("Tyre Temp Outer", "TTO", "C", "t_out", 1), ("Tyre Pres", "TP", "kPa", "press", 1),
         ("Tyre Tread", "TW", "%", "wear", 100), ("Tyre Load", "TL", "N", "load", 1),
         ("Tyre Slip Angle", "TS", "deg", "slip", 1), ("Brake Temp", "BT", "C", "brake_t", 1),
         ("Susp Pos", "SP", "mm", "defl", 1000)]
WEATHER = [("Track Temp", "TrkT", "C", "track_temp", 1), ("Air Temp", "AirT", "C", "air_temp", 1),
           ("Rain", "Rain", "%", "rain", 100), ("Track Wetness", "Wet", "%", "wet_avg", 100)]


def _s(text, n):
    raw = (text or "").encode("utf-8")[:n]
    while raw:
        try:
            raw.decode("utf-8")
            break
        except UnicodeDecodeError:          # nie tnij znaku w polowie
            raw = raw[:-1]
    return raw


def read_columns(path, cols, want=None):
    """({kolumna: array}, czasy); want(row, ix) wybiera wiersze. Brak wartosci = ostatnia znana."""
    with lmu_laps._open(path) as fh:
        r = csv.reader(fh)
        head = next(r, [])
        ix = {k: i for i, k in enumerate(head)}
        cols = [c for c in cols if c in ix]
        data = {c: array("d") for c in cols}
        ts, last = array("d"), dict.fromkeys(cols, 0.0)
        seen = set()
        it = ix.get("car_et", ix.get("session_et"))
        for row in r:
            if len(row) < len(head) or (want and not want(row, ix)):
                continue
            t = lmu_laps._f(row[it])
            if t is None or (ts and t <= ts[-1]):
                continue
            ts.append(t)
            for c in cols:
                v = lmu_laps._f(row[ix[c]])
                if v is None:
                    v = last[c]
                else:
                    seen.add(c)
                last[c] = v
                data[c].append(v)
    return {c: v for c, v in data.items() if c in seen}, ts


def smooth_distance(ts, ds, track_len):
    """lap_dist zmienia sie ~5x/s: interpolacja miedzy zmianami zamiast schodkow."""
    out = array("d", ds)
    i = 0
    for j in range(1, len(ds)):
        if ds[j] != ds[i]:
            if 0 < ds[j] - ds[i] < 0.5 * track_len and ts[j] - ts[i] <= GAP:
                for k in range(i + 1, j):
                    out[k] = ds[i] + (ds[j] - ds[i]) * (ts[k] - ts[i]) / (ts[j] - ts[i])
            i = j
    return out


def resample(ts, vs, t0, n, hz, k=1.0, step=False, wrap=None):
    """Stala siatka czasu; wrap = nie interpoluj skokow wiekszych niz tyle (linia mety)."""
    out, j, last = array("f"), 0, len(ts) - 1
    for i in range(n):
        t = t0 + i / hz
        while j < last and ts[j + 1] <= t:
            j += 1
        v = vs[j]
        if not step and j < last and t > ts[j] and ts[j + 1] - ts[j] <= GAP:
            dv = vs[j + 1] - v
            if wrap is None or abs(dv) < wrap:
                v += dv * (t - ts[j]) / (ts[j + 1] - ts[j])
        out.append(v * k)
    return out


def write_ld(path, channels, hz, info):
    """channels: [(nazwa, skrot, jednostka, array('f'))]"""
    ev, ve = HEAD.size, HEAD.size + EVENT.size
    car = ve + VENUE.size
    data_ptr = META_PTR + CHAN.size * len(channels)
    dt = info["when"]
    with open(path, "wb") as f:
        f.write(HEAD.pack(0x40, 0, META_PTR, data_ptr, ev, 0, 0x4240, 0xF, 0x1F44, b"ADL", 420, 0xADB0,
                          len(channels), _s(f"{dt:%d/%m/%Y}", 16), _s(f"{dt:%H:%M:%S}", 16),
                          _s(info["driver"], 64), _s(info["vehicle"], 64), _s(info["track"], 64),
                          0xC81A4, _s(info["session"], 64), _s("LMU LoadTelemetry", 64)))
        f.write(EVENT.pack(_s(info["track"], 64), _s(info["session"], 64), b"", ve))
        f.write(VENUE.pack(_s(info["track"], 64), car))
        f.write(VEHICLE.pack(_s(info["vehicle"], 64), 0, _s(info["cls"], 32), b""))
        f.write(b"\0" * (META_PTR - f.tell()))
        pos = data_ptr
        for i, (name, short, unit, vals) in enumerate(channels):
            here = META_PTR + i * CHAN.size
            f.write(CHAN.pack(here - CHAN.size if i else 0,
                              here + CHAN.size if i + 1 < len(channels) else 0, pos, len(vals),
                              0x2EE1 + i, 7, 4, hz, 0, 1, 1, 0,       # 7/4 = float32
                              _s(name, 32), _s(short, 8), _s(unit, 12)))
            pos += 4 * len(vals)
        for *_, vals in channels:
            if sys.byteorder == "big":
                vals = array("f", vals)
                vals.byteswap()
            vals.tofile(f)


def write_ldx(path, beacons, best):
    """Znaczniki linii mety [s od poczatku pliku]; best = (numer w i2, czas) albo None."""
    marks = "\n".join(f'     <Marker Version="100" ClassName="BCN" Name={quoteattr(f"Manual.{i}")} '
                      f'Flags="77" Time="{t * 1e6:.0f}"/>' for i, t in enumerate(beacons, 1))
    det = f'   <String Id="Total Laps" Value="{len(beacons) + 1}"/>\n'
    if best:
        m = int(best[1] // 60)
        det += (f'   <String Id="Fastest Time" Value="{m}:{best[1] - m * 60:06.3f}"/>\n'
                f'   <String Id="Fastest Lap" Value="{best[0]}"/>\n')
    Path(path).write_text(
        '<?xml version="1.0"?>\n<LDXFile Locale="English_United States.1252" DefaultLocale="C" '
        'Version="1.6">\n <Layers>\n  <Layer>\n   <MarkerBlock>\n    <MarkerGroup Name="Beacons" '
        f'Index="3">\n{marks}\n    </MarkerGroup>\n   </MarkerBlock>\n   <RangeBlock/>\n  </Layer>\n'
        f'  <Details>\n{det}  </Details>\n </Layers>\n</LDXFile>\n', encoding="utf-8")


def pick_driver(path, name):
    """Dokladna nazwa kierowcy z nagrania; bez --driver: gracz z metadanych / kolumny is_player."""
    names, me = {}, None
    with lmu_laps._open(path) as fh:
        r = csv.reader(fh)
        head = next(r, [])
        i, p = head.index("driver"), head.index("is_player") if "is_player" in head else None
        for row in r:
            if len(row) == len(head):
                names[row[i]] = names.get(row[i], 0) + 1
                if me is None and p is not None and lmu_laps._yes(row[p]):
                    me = row[i]
    if not name:
        return me, names
    exact = [n for n in names if lmu_laps.same(n, name)]
    part = [n for n in names if name.lower() in n.lower()]
    return (exact or part or [None])[0], names


def export(path, out_dir, driver=None, hz=50):
    path = Path(path)
    meta = meta_for(str(path))
    who, names = pick_driver(path, driver or meta.get("player"))
    if not who:
        raise ValueError("driver not found. In this recording: " + ", ".join(sorted(names)[:40]))
    track_len = float(meta.get("track_length_m") or 0) or 1e9

    def mine(row, ix):
        return row[ix["driver"]] == who

    cols, ts = read_columns(path, [m[3] for m in MAIN] + ["lap", "lap_start_et"], mine)
    if len(ts) < 50:
        raise ValueError(f"not enough data for {who}")
    t0, n = ts[0], int((ts[-1] - ts[0]) * hz) + 1
    if "lap_dist" in cols:
        cols["lap_dist"] = smooth_distance(ts, cols["lap_dist"], track_len)
    channels = [(name, short, unit, resample(ts, cols[c], t0, n, hz, k, c in STEPS,
                                             0.5 * track_len if c == "lap_dist" else None))
                for name, short, unit, c, k in MAIN if c in cols]
    car = next((v for v in meta.get("vehicles") or [] if v.get("driver") == who), {})
    side = lmu_laps.sidecar(path, ".chassis.csv.gz")
    if side and (car.get("is_player") or lmu_laps.same(who, meta.get("player"))):
        want = [(a, b, u, c, k) for a, b, u, c, k in CHASSIS]
        want += [(f"{a} {w.upper()}", b + w.upper(), u, f"{w}_{c}", k)
                 for a, b, u, c, k in WHEEL for w in lmu_laps.WH]
        cc, ct = read_columns(side, [w[3] for w in want])
        if len(ct) > 50:
            channels += [(a, b, u, resample(ct, cc[c], t0, n, hz, k)) for a, b, u, c, k in want if c in cc]
    side = lmu_laps.sidecar(path, ".weather.csv")
    wx = lmu_laps.read_weather(side)
    if wx:
        wt = array("d", [r["session_et"] for r in wx])
        channels += [(a, b, u, resample(wt, [r.get(c) or 0.0 for r in wx], t0, n, hz, k, step=True))
                     for a, b, u, c, k in WEATHER]
    # linia mety: zmiana numeru okrazenia; dokladny moment z lap_start_et, gdy gra go podaje
    beacons, laps, starts = [], cols.get("lap") or [], cols.get("lap_start_et")
    for i in range(1, len(laps)):
        if laps[i] != laps[i - 1]:
            t = starts[i] if starts and ts[i] - 2 < starts[i] <= ts[i] else ts[i]
            if t > t0 and (not beacons or t - t0 - beacons[-1] > 5):
                beacons.append(t - t0)
    edges = [0.0] + beacons
    times = [(i, b - a) for i, (a, b) in enumerate(zip(edges, edges[1:]), 1)]
    data = lmu_laps.scan_laps(path, track_len, [0.0, track_len]).get(who, {}).get("laps", [])
    good = min((l["time"] for l in lmu_laps.clean_laps(data)), default=None)
    best = min(times, key=lambda x: abs(x[1] - good)) if times and good else None
    try:
        when = datetime.fromisoformat(meta["started_at"])
    except (KeyError, ValueError):
        when = datetime.fromtimestamp(path.stat().st_mtime)
    info = {"driver": who, "vehicle": car.get("vehicle") or "", "cls": car.get("class") or "",
            "track": meta.get("track") or "", "session": meta.get("session") or "", "when": when}
    os.makedirs(out_dir, exist_ok=True)
    base = Path(out_dir) / strip_invalid_char(f"{path.name[:-7]} - {who}")
    ld, ldx = Path(f"{base}.ld"), Path(f"{base}.ldx")
    write_ld(ld, channels, hz, info)
    write_ldx(ldx, beacons, (best[0], good) if best else None)
    return {"ld": ld, "ldx": ldx, "driver": who, "channels": len(channels), "laps": len(beacons) + 1,
            "seconds": n / hz}


def main(argv=None):
    ap = argparse.ArgumentParser(description="LMU recording -> MoTeC i2 (.ld + .ldx)")
    ap.add_argument("inputs", nargs="+", help=".csv.gz recordings")
    ap.add_argument("--out", default="motec", help="output folder")
    ap.add_argument("--driver", default=None, help="driver name (default: you)")
    ap.add_argument("--hz", type=int, default=50, help="channel sampling rate (default 50)")
    args = ap.parse_args(argv)
    rc = 0
    for p in args.inputs:
        try:
            r = export(p, args.out, args.driver, max(1, min(args.hz, 1000)))
        except (OSError, ValueError) as e:
            print(f"[ERROR] {Path(p).name}: {e}")
            rc = 1
            continue
        print(f"[OK] {r['driver']}: {r['laps']} laps, {r['channels']} channels, "
              f"{r['seconds'] / 60:.1f} min -> {r['ld']}")
    return rc


if __name__ == "__main__":
    sys.exit(main())

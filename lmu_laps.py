"""Wszystkie okrazenia sesji: czasy odcinkow, stinty, zuzycie opon i pogoda.

Z nagrania (<stem>.csv.gz) dla kazdego kierowcy: czas okrazenia, czasy odcinkow (zakretow),
paliwo, rodzaj okrazenia (wyjazdowe / pomiarowe / zjazdowe), numer stintu.
Z <stem>.chassis.csv.gz (tylko auto gracza): zuzycie, temperatura i cisnienie opon.
Z <stem>.weather.csv: temperatura toru i powietrza, deszcz, mokrosc toru.
Technika na pedalach (tylko auto gracza): lmu_technique.
Cache: analysis/_laps/<stem>.json.
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import statistics
from pathlib import Path

import lmu_technique

VERSION = 2
WH = ("fl", "fr", "rl", "rr")
CLEAN = 1.07            # okrazenia wolniejsze niz najlepsze * CLEAN nie licza sie do statystyk
NEW_SET = 0.02          # wzrost pozostalego bieznika o tyle = nowy komplet opon


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _yes(x):
    return x in ("1", "True", "true")


def _open(path):
    try:
        import lmu_io               # czyta tez nagrania uciete w polowie
        return lmu_io.open_csv(path)
    except ImportError:
        return gzip.open(path, "rt", encoding="utf-8", newline="")


def same(a, b):
    a, b = (a or "").lower().split("#")[0].strip(), (b or "").lower().split("#")[0].strip()
    return bool(a) and a == b


def sidecar(path: Path, ending: str) -> Path | None:
    p = Path(path)
    p = p.with_name(p.name[:-7] + ending)
    return p if p.exists() else None


# ------------------------------------------------------------------ okrazenia
class _Car:
    """Stan jednego auta podczas czytania nagrania."""

    def __init__(self, driver, cls):
        self.driver, self.cls = driver, cls
        self.laps = []
        self.cur = None
        self.wait = None            # zamkniete okrazenie czekajace na oficjalny czas z gry

    def open(self, lap, start, et, fuel, ve):
        self.cur = {"lap": lap, "start": start, "et0": et, "f0": fuel, "e0": ve, "cross": {}, "prev": None, "dmin": None, "dmax": 0.0,
                    "pit_in": False, "pit_out": False, "invalid": False}


def scan_laps(path: Path, track_len: float, cuts: list[float]) -> dict:
    """{kierowca: {"cls", "laps": [...]}}; cuts = granice odcinkow [0, ..., track_len]."""
    cars: dict = {}
    inner = [c for c in cuts if 0 < c < track_len]
    with _open(path) as fh:
        r = csv.reader(fh)
        head = next(r, [])
        ix = {k: i for i, k in enumerate(head)}
        if any(k not in ix for k in ("driver", "lap", "lap_dist", "lap_start_et")):
            return {}

        def col(name):
            i = ix.get(name)
            return (lambda row: row[i]) if i is not None else (lambda row: "")

        g_drv, g_car, g_cls, g_lap = col("driver"), col("car_id"), col("car_class"), col("lap")
        g_d, g_st, g_et, g_set = col("lap_dist"), col("lap_start_et"), col("car_et"), col("session_et")
        g_pit, g_inv, g_last = col("in_pits"), col("lap_invalid"), col("last_lap")
        g_fuel, g_ve = col("fuel"), col("virtual_energy")
        width = len(head)
        i_lap, i_d, i_st, i_et = ix["lap"], ix["lap_dist"], ix["lap_start_et"], ix.get("car_et")
        for row in r:
            if len(row) < width:
                continue
            try:                                    # zwykly wiersz
                et, d, start, lap = float(row[i_et]), float(row[i_d]), float(row[i_st]), float(row[i_lap])
                ok = math.isfinite(et + d + start + lap)
            except (TypeError, ValueError):
                ok = False
            if not ok:                              # puste pole albo NaN
                et = _f(g_et(row))
                if et is None:
                    et = _f(g_set(row))
                d, start, lap = _f(g_d(row)), _f(g_st(row)), _f(g_lap(row))
                if et is None or d is None or start is None or lap is None:
                    continue
            lap = int(lap)
            key = (g_car(row), g_drv(row))
            car = cars.get(key)
            if car is None:
                car = cars[key] = _Car(g_drv(row), g_cls(row))
            c = car.cur
            if c is None or c["lap"] != lap or abs(c["start"] - start) > 1e-3:
                fuel, ve = _f(g_fuel(row)), _f(g_ve(row))
                if c is not None:
                    _close(car, start if start > c["start"] else et, fuel, ve, track_len, inner)
                car.open(lap, start, et, fuel, ve)
                c = car.cur
            # czas z gry pojawia sie ze scoringiem (5 Hz) - czytamy go sekunde po linii
            if car.wait is not None and et - start >= 1.0:
                last = _f(g_last(row))
                if last and last > 0 and abs(last - car.wait["time"]) < 5.0:
                    car.wait["time"] = last
                _segments(car.wait, inner)
                car.wait = None
            age = et - start
            if _yes(g_inv(row)) and age > 2.0:
                c["invalid"] = True
            if age < 3.0 and d > 0.5 * track_len:     # dystans z konca poprzedniego okrazenia
                continue
            if _yes(g_pit(row)):
                if d < track_len / 3:
                    c["pit_out"] = True
                elif d > track_len * 2 / 3:
                    c["pit_in"] = True
            if c["dmin"] is None:
                c["dmin"] = d
            p = c["prev"]
            if p is None or d > p[0]:
                if p is not None:
                    for i, cut in enumerate(inner):
                        if p[0] < cut <= d and i not in c["cross"]:
                            c["cross"][i] = p[1] + (et - p[1]) * (cut - p[0]) / (d - p[0])
                c["prev"] = (d, et)
                if d > c["dmax"]:
                    c["dmax"] = d
    out = {}
    for car in cars.values():
        if car.wait is not None:
            _segments(car.wait, inner)
        if not car.laps:
            continue
        # to samo nazwisko pod innym id (powrot na serwer) - jedna lista
        dst = out.setdefault(car.driver, {"cls": car.cls, "laps": []})
        dst["laps"] += car.laps
    for v in out.values():
        v["laps"].sort(key=lambda l: l["start"])
        _stints(v["laps"])
    return out


def _close(car, end, fuel, ve, track_len, inner):
    c = car.cur
    if car.wait is not None:
        _segments(car.wait, inner)
        car.wait = None
    dur = end - c["start"]
    if dur < 15 or c["dmin"] is None:
        return
    full = (c["start"] > 0 and c["dmin"] < 0.05 * track_len and c["dmax"] > 0.95 * track_len
            and dur < 1800)
    kind = "in/out" if c["pit_out"] and c["pit_in"] else "out" if c["pit_out"] else \
        "in" if c["pit_in"] else "fly"
    used = lambda a, b: (a - b) if None not in (a, b) and a - b >= 0 else None
    lap = {"lap": c["lap"], "start": c["start"], "time": dur, "kind": kind, "full": full,
           "invalid": c["invalid"], "fuel": used(c["f0"], fuel), "ve": used(c["e0"], ve),
           "seg": None, "_cross": c["cross"]}
    car.laps.append(lap)
    car.wait = lap


def _segments(lap, inner):
    cross = lap.pop("_cross", None)
    if cross is None or not lap["full"] or len(cross) != len(inner):
        return
    ts = [lap["start"]] + [cross[i] for i in range(len(inner))] + [lap["start"] + lap["time"]]
    seg = [b - a for a, b in zip(ts, ts[1:])]
    if min(seg) > 0:
        lap["seg"] = [round(x, 4) for x in seg]


def _stints(laps):
    n, after_pit = 1, False
    for i, l in enumerate(laps):
        if i and (after_pit or l["kind"] in ("out", "in/out")):
            n += 1
        l["stint"] = n
        after_pit = l["kind"] in ("in", "in/out")


# ------------------------------------------------------------------ opony i pogoda
def scan_tyres(path: Path) -> dict:
    """{nr okrazenia: {"w0", "w1": pozostaly bieznik 0-1 na starcie / koncu, "temp", "press"}}"""
    out, cur, lap0 = {}, None, None
    with _open(path) as fh:
        r = csv.reader(fh)
        head = next(r, [])
        ix = {k: i for i, k in enumerate(head)}
        if "fl_wear" not in ix:
            return {}
        iw = [ix[f"{w}_wear"] for w in WH]
        it = [[ix[f"{w}_{k}"] for k in ("t_in", "t_mid", "t_out")] for w in WH]
        ip = [ix[f"{w}_press"] for w in WH]
        il = ix["lap"]
        for n, row in enumerate(r):
            if len(row) < len(head):
                continue
            lap = row[il]
            if lap != lap0 or n % 10 == 0:              # 100 Hz -> 10 Hz wystarcza
                wear = [_f(row[i]) for i in iw]
                if None in wear:
                    continue
                if lap != lap0:
                    num = _f(lap)
                    if num is None:
                        continue
                    if cur is not None:
                        cur["w1"] = wear if max(a - b for a, b in zip(wear, cur["w1"])) < NEW_SET \
                            else cur["w1"]
                    cur = out[int(num)] = {"w0": wear, "w1": wear, "t": [0.0] * 4, "p": [0.0] * 4, "n": 0}
                    lap0 = lap
                # wymiana opon w trakcie okrazenia (boks): zuzycie liczymy od nowego kompletu
                if max(a - b for a, b in zip(wear, cur["w1"])) >= NEW_SET:
                    cur["w0"], cur["new"] = wear, True
                cur["w1"] = wear
                cur["n"] += 1
                for k in range(4):
                    cur["t"][k] += sum(_f(row[i]) or 0.0 for i in it[k]) / 3
                    cur["p"][k] += _f(row[ip[k]]) or 0.0
    for v in out.values():
        n = max(1, v.pop("n"))
        v["temp"] = [round(x / n, 1) for x in v.pop("t")]
        v["press"] = [round(x / n, 1) for x in v.pop("p")]
        v["w0"] = [round(x, 5) for x in v["w0"]]
        v["w1"] = [round(x, 5) for x in v["w1"]]
    return out


def read_weather(path: Path | None) -> list[dict]:
    if not path:
        return []
    with open(path, encoding="utf-8", newline="") as f:
        rows = [{k: _f(v) for k, v in r.items() if k} for r in csv.DictReader(f)]
    return [r for r in rows if r.get("session_et") is not None and r.get("track_temp") is not None]


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return statistics.fmean(vals) if vals else None


def weather_summary(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    tr = [r["track_temp"] for r in rows]
    wet = [r.get("wet_avg") or 0.0 for r in rows]
    return {"track": _mean(tr), "track_min": min(tr), "track_max": max(tr),
            "air": _mean(r.get("air_temp") for r in rows),
            "rain": max(r.get("rain") or 0.0 for r in rows), "wet": max(wet), "wet_mean": _mean(wet)}


def weather_text(w: dict | None) -> str:
    if not w:
        return ""
    a, b = round(w["track_min"]), round(w["track_max"])
    out = f"track {a}°C" if a == b else f"track {a}–{b}°C"
    if w.get("air") is not None:
        out += f", air {w['air']:.0f}°C"
    if w["wet"] >= 0.01:
        out += f", wet track up to {w['wet'] * 100:.0f}%"
    else:
        out += ", dry"
    if w["rain"] >= 0.01:
        out += f", rain up to {w['rain'] * 100:.0f}%"
    return out


# ------------------------------------------------------------------ calosc + cache
def scan(path: Path, track_len: float, names: list[str], cuts: list[float], player: str | None) -> dict:
    path = Path(path)
    drivers = scan_laps(path, track_len, cuts)
    wx = read_weather(sidecar(path, ".weather.csv"))
    for d in drivers.values():
        for l in d["laps"]:
            part = [r for r in wx if l["start"] - 5 <= r["session_et"] <= l["start"] + l["time"]]
            if part:
                l["track_temp"] = round(_mean(r["track_temp"] for r in part), 1)
                l["wet"] = round(_mean(r.get("wet_avg") or 0.0 for r in part), 3)
    me = next((n for n in drivers if same(n, player)), None)
    ch = sidecar(path, ".chassis.csv.gz")
    if me and ch:
        tyres = scan_tyres(ch)
        for l in drivers[me]["laps"]:
            t = tyres.get(l["lap"])
            if t:
                l["tyres"] = t
    if me:
        data = (lmu_technique.read(ch, _open) if ch else None) or lmu_technique.read(path, _open, me)
        lmu_technique.scan(data, drivers[me]["laps"], track_len)
    return {"drivers": drivers, "me": me, "names": names, "cuts": cuts, "weather": weather_summary(wx)}


def cached(path: Path, cache_dir: Path, track_len: float, names=None, cuts=None, player=None) -> dict:
    """names/cuts = None: wystarczy dowolny wczesniejszy wynik (albo jeden odcinek)."""
    path = Path(path)
    stem = path.name[:-7]
    sig = [VERSION, player or ""]
    for p in (path, sidecar(path, ".chassis.csv.gz"), sidecar(path, ".weather.csv")):
        st = p.stat() if p else None
        sig += [st.st_size, int(st.st_mtime)] if st else [0, 0]
    cpath = Path(cache_dir) / f"{stem}.json"
    try:
        c = json.loads(cpath.read_text(encoding="utf-8"))
        if c.get("sig") == sig and (cuts is None or c["data"]["cuts"] == cuts):
            return c["data"]
    except (OSError, ValueError, KeyError):
        pass
    data = scan(path, track_len, names or ["Lap"], cuts or [0.0, track_len], player)
    try:
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps({"sig": sig, "data": data}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return data


# ------------------------------------------------------------------ statystyki
def clean_laps(laps: list[dict]) -> list[dict]:
    """Pelne, wazne okrazenia pomiarowe bez wyraznie zepsutych."""
    ok = [l for l in laps if l["full"] and l["kind"] == "fly" and not l["invalid"]]
    if not ok:
        return []
    best = min(l["time"] for l in ok)
    return [l for l in ok if l["time"] <= best * CLEAN]


def slope(pts: list[tuple[float, float]]) -> float | None:
    """Mediana nachylen par (Theil-Sen): odporna na pojedyncze okrazenie w tloku."""
    s = [(y2 - y1) / (x2 - x1) for i, (x1, y1) in enumerate(pts) for x2, y2 in pts[i + 1:] if x2 != x1]
    return statistics.median(s) if len(pts) >= 4 else None


def consistency(laps: list[dict], names: list[str]) -> dict | None:
    ok = clean_laps(laps)
    if len(ok) < 2:
        return None
    ts = [l["time"] for l in ok]
    out = {"n": len(ok), "best": min(ts), "median": statistics.median(ts), "std": statistics.stdev(ts),
           "ideal": None, "corners": []}
    seg = [l["seg"] for l in ok if l.get("seg")]
    if len(seg) >= 2:
        cols = list(zip(*seg))
        out["ideal"] = sum(min(c) for c in cols)
        for i, c in enumerate(cols):
            out["corners"].append({"i": i, "name": names[i] if i < len(names) else f"S{i + 1}",
                                   "best": min(c), "median": statistics.median(c),
                                   "std": statistics.stdev(c), "loss": statistics.median(c) - min(c)})
    return out


def stints(laps: list[dict], limit: float = 0.6) -> list[dict]:
    """Podsumowanie stintow; limit = pozostaly bieznik, przy ktorym chcesz zmienic opony."""
    good = {id(l) for l in clean_laps(laps)}
    out = []
    for n in sorted({l["stint"] for l in laps}):
        ls = [l for l in laps if l["stint"] == n]
        ok = [l for l in ls if id(l) in good]
        s = {"stint": n, "laps": len(ls), "clean": len(ok),
             "pace": statistics.fmean(l["time"] for l in ok) if ok else None,
             "slope": slope([(l["lap"], l["time"]) for l in ok]),
             "fuel": _mean(l.get("fuel") for l in ok), "track_temp": _mean(l.get("track_temp") for l in ls),
             "wear": None, "left": None, "worst": None, "laps_left": None}
        worn = [l for l in ls if l.get("tyres")]
        if worn:
            s["left"] = worn[-1]["tyres"]["w1"]
            use = [l for l in worn if l["kind"] == "fly" and l["full"]] or worn
            s["wear"] = [statistics.fmean(l["tyres"]["w0"][k] - l["tyres"]["w1"][k] for l in use)
                         for k in range(4)]
            # opona, ktora pierwsza dojdzie do limitu
            left = [((s["left"][k] - limit) / s["wear"][k], k) for k in range(4) if s["wear"][k] > 1e-5]
            if left:
                s["laps_left"], s["worst"] = max(0.0, min(left)[0]), min(left)[1]
        out.append(s)
    return out

"""Dane podwozia (<stem>.chassis.csv.gz) z wbudowanej telemetrii LMU (UserData/Telemetry/*.duckdb).

Plik gry nie ma katow poslizgu opon ani naciskow kol, wiec balans liczymy z modelu rowerowego:

    poslizg przod - tyl  =  kat skretu kol  -  rozstaw osi * a_boczne / v^2      [rad -> deg]

(w ustalonym zakrecie skret kol = L/R + alfa_przod - alfa_tyl, a 1/R = a_boczne / v^2).
Kat skretu kol = pozycja kierownicy [%] * maksymalny skret kol z setupu (SteerLockSetting,
np. "336 (13.0) deg" -> 13 deg). Rozstaw osi i ewentualna poprawka skali sa kalibrowane
z nagran aplikacji tego samego auta (one maja prawdziwe katy poslizgu), a bez nich - wartosci
typowe dla klasy. Predkosc katowa (do wykrywania zakretow) = a_boczne / v. Przeciazenie boczne to kanal
"G Force Long" (LMU ma zamienione nazwy Lat/Long).

Kolumny zgodne z nagraniem aplikacji (lmu_handling czyta te same nazwy); brakujace zostaja puste.
"""

from __future__ import annotations

import bisect
import csv
import gzip
import json
import math
import re
import statistics
from pathlib import Path

import lmu_io

G = 9.81
HZ = 50                      # probkowanie eksportu (plik gry: 100 Hz kierownica/predkosc, 10 Hz G)
WH = ("fl", "fr", "rl", "rr")
FIELDS = (["wall", "session_et", "car_et", "lap", "lap_dist", "speed", "throttle", "brake", "steering",
           "gear", "rpm", "ax", "ay", "az", "yaw", "tc_active", "abs_active", "us_kin"]
          + [f"{w}_{k}" for w in WH for k in ("load", "rh", "slip", "t_in", "t_mid", "t_out",
                                               "carcass", "press", "brake_t", "camber", "wear")])
# typowy rozstaw osi [m] (gdy nie ma nagran aplikacji do kalibracji)
WHEELBASE = (("LMP2", 3.01), ("LMP3", 2.80), ("HYPER", 3.10), ("LMH", 3.10), ("LMDH", 3.10),
             ("GTE", 2.70), ("GT3", 2.70))


def steer_lock_deg(svm_text: str | None) -> float | None:
    """Maksymalny skret kol z setupu: SteerLockSetting=3//336 (13.0) deg -> 13.0."""
    if not svm_text:
        return None
    m = re.search(r"^SteerLockSetting=\d+//\s*[\d.]+\s*\(([\d.]+)\)", svm_text, re.M)
    return float(m.group(1)) if m else None


def default_wheelbase(car_class: str) -> float:
    c = (car_class or "").upper()
    for k, v in WHEELBASE:
        if k in c:
            return v
    return 2.9


# ---------------------------------------------------------------- kalibracja z nagran aplikacji
def calibrate(records: Path, car_class: str, cache: Path | None = None, max_files: int = 3) -> dict | None:
    """Dopasowanie bal = k * (skret_kol) - L * a/v^2 do katow poslizgu z nagran aplikacji tej klasy.
    Zwraca {"k": skala skretu, "L": rozstaw osi, "r": korelacja, "n": probek} albo None."""
    records = Path(records)
    key = re.sub(r"\W+", "_", car_class or "?")
    if cache:
        try:
            c = json.loads(Path(cache).read_text(encoding="utf-8")).get(key)
            if c and c.get("files") == _calib_files(records, car_class)[:max_files]:
                return c
        except (OSError, ValueError):
            pass
    files = _calib_files(records, car_class)[:max_files]
    xs1, xs2, ys = [], [], []
    for name in files:
        stem = name.replace(".chassis.csv.gz", "")
        try:
            svm = (records / f"{stem}.setup1.svm").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        lock = steer_lock_deg(svm)
        if not lock:
            continue
        rows = []
        with lmu_io.open_csv(records / name) as fh:
            r = csv.reader(fh)
            head = next(r)
            ix = {k: i for i, k in enumerate(head)}
            need = ["speed", "ax", "steering", "fl_slip", "fr_slip", "rl_slip", "rr_slip"]
            if any(k not in ix for k in need):
                continue
            for i, row in enumerate(r):
                if i % 10:
                    continue
                try:
                    v, a, st = float(row[ix["speed"]]), float(row[ix["ax"]]), float(row[ix["steering"]])
                    sl = [abs(float(row[ix[f"{w}_slip"]])) for w in WH]
                except (ValueError, IndexError):
                    continue
                if v < 15 or abs(a) < 5:
                    continue
                rows.append((st, a, v, (sl[0] + sl[1]) / 2 - (sl[2] + sl[3]) / 2))
        sgn = 1.0 if sum(st * a for st, a, _, _ in rows) >= 0 else -1.0
        for st, a, v, b in rows:
            xs1.append(sgn * st * (1 if a > 0 else -1) * lock)
            xs2.append(-math.degrees(abs(a) / v ** 2))
            ys.append(b)
    if len(ys) < 500:
        return None
    a11 = sum(x * x for x in xs1)
    a12 = sum(p * q for p, q in zip(xs1, xs2))
    a22 = sum(x * x for x in xs2)
    b1 = sum(p * q for p, q in zip(xs1, ys))
    b2 = sum(p * q for p, q in zip(xs2, ys))
    det = a11 * a22 - a12 * a12
    if abs(det) < 1e-9:
        return None
    k, L = (b1 * a22 - b2 * a12) / det, (a11 * b2 - a12 * b1) / det
    pred = [k * p + L * q for p, q in zip(xs1, xs2)]
    out = {"k": k, "L": L, "r": _corr(pred, ys), "n": len(ys), "files": files}
    # dopasowanie empiryczne (kierownica != dokladnie skret kol, poslizg = srednia |kat|), wiec
    # parametry nie musza byc fizyczne - liczy sie zgodnosc z prawdziwym balansem
    if not (0.2 < k < 3.0 and 0.5 < L < 5.0) or out["r"] < 0.6:
        out["bad"] = True
    for kk, LL, name in ((1.0, default_wheelbase(car_class), "default"),):
        pr = [kk * p + LL * q for p, q in zip(xs1, xs2)]
        out[f"r_{name}"] = _corr(pr, ys)
        out[f"bias_{name}"] = sum(x - y for x, y in zip(pr, ys)) / len(ys)
    if cache:
        try:
            allc = json.loads(Path(cache).read_text(encoding="utf-8")) if Path(cache).exists() else {}
        except (OSError, ValueError):
            allc = {}
        allc[key] = out
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(allc, indent=1), encoding="utf-8")
    return out


def _calib_files(records: Path, car_class: str) -> list[str]:
    """Nagrania aplikacji z danymi podwozia i setupem tej klasy (najnowsze najpierw)."""
    out = []
    want = (car_class or "").split()[-1:] or [""]
    for p in sorted(Path(records).glob("*.chassis.csv.gz"), reverse=True):
        stem = p.name.replace(".chassis.csv.gz", "")
        if stem.endswith("_game"):
            continue
        sp = Path(records) / f"{stem}.setup1.svm"
        if not sp.exists() or p.stat().st_size < 1_000_000:
            continue
        head = sp.read_text(encoding="utf-8", errors="ignore")[:200]
        m = re.search(r'VehicleClassSetting="([^"]*)"', head)
        if m and want[0] and want[0] in m.group(1).split():
            out.append(p.name)
    return out


def _corr(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    sab = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    sa = sum((x - ma) ** 2 for x in a)
    sb = sum((y - mb) ** 2 for y in b)
    return sab / math.sqrt(sa * sb) if sa and sb else 0.0


# ---------------------------------------------------------------- eksport
def export(src, out_path: Path, svm_text: str | None, car_class: str, calib: dict | None, log=print) -> dict:
    """src = lmu_gamerec.Source (otwarty plik gry). Zapisuje out_path, zwraca opis modelu."""
    from lmu_gamerec import Lin, Step
    lock = steer_lock_deg(svm_text)
    if not lock:
        raise ValueError("no steering lock in the setup - cannot estimate balance")
    if calib and not calib.get("bad") and calib.get("r", 0) > 0.5:
        k, L, how = calib["k"], calib["L"], f"calibrated on your recordings (r={calib['r']:.2f})"
    else:
        k, L, how = 1.0, default_wheelbase(car_class), "class defaults"
    g = src.gps
    t0, t1 = g[0], g[-1]

    def ch(name, col="value"):
        tv = src.sampled(name, col)
        return Lin(tv) if tv else None

    speed = ch("Ground Speed")
    kmh = True
    sp_tv = src.sampled("Ground Speed")
    if sp_tv:
        kmh = max(v for v in sp_tv[1] if v is not None) > 150
    # UWAGA: w telemetrii LMU nazwy sa zamienione - "G Force Long" to przeciazenie boczne
    # (r=0.98 z krzywizna toru z GPS), "G Force Lat" to wzdluzne (r=-0.97 z dv/dt)
    steer, lat, lon = ch("Steering Pos"), ch("G Force Long"), ch("G Force Lat")
    thr, brk, rpm = ch("Throttle Pos"), ch("Brake Pos"), ch("Engine RPM")
    if not (speed and steer and lat):
        raise ValueError("no speed / steering / lateral g channels")
    rh = [ch("RideHeights", f"value{i}") for i in range(1, 5)]
    tl = [ch("TyresTempLeft", f"value{i}") for i in range(1, 5)]
    tc_ = [ch("TyresTempCentre", f"value{i}") for i in range(1, 5)]
    tr = [ch("TyresTempRight", f"value{i}") for i in range(1, 5)]
    pr = [ch("TyresPressure", f"value{i}") for i in range(1, 5)]
    ca = [ch("TyresCarcassTemp", f"value{i}") for i in range(1, 5)]
    bt = [ch("Brakes Temp", f"value{i}") for i in range(1, 5)]
    we = [ch("Tyres Wear", f"value{i}") for i in range(1, 5)]
    st_scale = 100.0 if max(abs(v) for v in src.sampled("Steering Pos")[1] if v is not None) > 1.5 else 1.0
    pd_scale = lambda f: 100.0 if f and f.v and max(x for x in f.v if x is not None) > 1.5 else 1.0
    thr_s, brk_s = pd_scale(thr), pd_scale(brk)
    gear = Step(src.events("Gear"), 0)
    tc_ev = Step(src.events("TC"), False)
    laps = src.events("Lap")
    lap_t = [t for t, _ in laps]
    lap_n = [int(v) if isinstance(v, (int, float)) else i for i, (_, v) in enumerate(laps)]
    # znak: czy pozycja kierownicy i przeciazenie boczne maja ten sam znak w zakrecie (kontra przy
    # nadsterownosci ma znak przeciwny, wiec nie mozna brac wartosci bezwzglednych)
    s1, s2 = Lin(src.sampled("Steering Pos")), Lin(src.sampled("G Force Long"))
    acc, tt = 0.0, t0
    while tt <= t1:
        acc += (s1(tt) or 0) * (s2(tt) or 0)
        tt += 0.5
    sgn = 1.0 if acc >= 0 else -1.0
    # dystans okrazenia: calka predkosci od zdarzenia "Lap" (pewniejsze niz interpolacja kanalu
    # "Lap Dist" 10 Hz, ktory przy przejsciu linii skacze z ~5800 m na 0)
    cur_lap, dist, prev_t = None, 0.0, None
    n = 0
    v = lambda f, t: f(t) if f else None
    with gzip.open(out_path, "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(FIELDS)
        t = t0
        step = 1.0 / HZ
        while t <= t1:
            s = speed(t)
            if s is None:
                t += step
                continue
            vm = s / 3.6 if kmh else s
            stp = (steer(t) or 0) / st_scale
            ay = (lat(t) or 0) * G
            li = bisect.bisect_right(lap_t, t) - 1
            lap = lap_n[li] if li >= 0 else 0
            if lap != cur_lap:
                cur_lap, dist = lap, 0.0
            elif prev_t is not None:
                dist += vm * (t - prev_t)
            prev_t = t
            us = None
            if vm > 12 and abs(ay) > 2.5:
                us = k * sgn * stp * (1 if ay > 0 else -1) * lock - L * math.degrees(abs(ay) / vm ** 2)
            row = {"wall": f"{t:.3f}", "session_et": f"{t - t0:.3f}", "car_et": f"{t - t0:.3f}",
                   "lap": lap, "lap_dist": _f(dist, 2), "speed": f"{vm:.3f}",
                   "throttle": _f((v(thr, t) or 0) / thr_s), "brake": _f((v(brk, t) or 0) / brk_s),
                   "steering": _f(stp), "gear": gear(t) or 0, "rpm": _f(v(rpm, t), 0),
                   "ax": _f(ay), "az": _f((v(lon, t) or 0) * G), "yaw": _f(ay / max(vm, 8.0)),
                   "tc_active": 1 if tc_ev(t) else 0, "abs_active": "", "us_kin": _f(us)}
            for i, wn in enumerate(WH):
                # Left/Right = strona opony patrzac od tylu auta: lewe kola maja wewnetrzna strone po
                # prawej, prawe kola - po lewej
                inner, outer = (tr[i], tl[i]) if wn in ("fl", "rl") else (tl[i], tr[i])
                row[f"{wn}_rh"] = _f(v(rh[i], t), 5)
                row[f"{wn}_t_in"] = _f(v(inner, t), 1)
                row[f"{wn}_t_mid"] = _f(v(tc_[i], t), 1)
                row[f"{wn}_t_out"] = _f(v(outer, t), 1)
                row[f"{wn}_press"] = _f(v(pr[i], t), 1)
                row[f"{wn}_carcass"] = _f(v(ca[i], t), 1)
                row[f"{wn}_brake_t"] = _f(v(bt[i], t), 0)
                wv = v(we[i], t)
                row[f"{wn}_wear"] = _f(wv / 100.0 if wv is not None and wv > 1.5 else wv, 4)
            w.writerow([row.get(c, "") for c in FIELDS])
            n += 1
            t += step
    log(f"[GAME] chassis estimate written ({n} samples, steering lock {lock:.1f}°, k={k:.2f}, "
        f"L={L:.2f} m, {how})")
    return {"lock": lock, "k": k, "L": L, "how": how}


def _f(x, nd=4):
    if x is None:
        return ""
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return ""
    return f"{x:.{nd}f}"

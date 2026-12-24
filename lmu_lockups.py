"""Blokady kol i buksowanie z <nagranie>.chassis.csv.gz (tylko Twoje auto).

Wymaga kolumn <kolo>_rot i <kolo>_lon_gv (record.py od 25.11.2026; starsze nagrania ich nie maja).

Poslizg wzdluzny kola: sr = (|obroty| * promien - |v_wzdl|) / |v_wzdl|
  sr < -LOCK_SR przy hamowaniu  -> blokada (kolo kreci sie wolniej niz jedzie auto)
  sr > +SPIN_SR przy gazie      -> buksowanie
Promien jest kalibrowany z danych (toczenie bez gazu/hamulca, prosto), bo mStaticUndeflectedRadius
to liczba calkowita w cm i bywa zerem.

Uzycie:  python lmu_lockups.py records/<nagranie>.chassis.csv.gz [--csv out.csv]
"""
from __future__ import annotations

import argparse
import csv
import gzip
import lmu_io
import statistics
from pathlib import Path

WHEELS = ("fl", "fr", "rl", "rr")
LOCK_SR = 0.15      # 15% wolniej niz auto = blokada
SPIN_SR = 0.15
MIN_SPEED = 8.0     # m/s; ponizej poslizg jest za bardzo zaszumiony
MIN_DUR = 0.06      # s
BIN_M = 50          # grupowanie po dystansie okrazenia
TIME = "car_et"     # czas telemetrii 100 Hz (session_et ze scoringu zmienia sie co 0,2 s)


def load(path: Path) -> list[dict]:
    rows = []
    with lmu_io.open_csv(path) as f:
        rd = csv.DictReader(f)
        if not rd.fieldnames or "fl_rot" not in rd.fieldnames:
            raise ValueError("Brak kolumn predkosci kol (fl_rot) - nagranie sprzed aktualizacji record.py.")
        for r in rd:
            try:
                rows.append({k: float(v) if v not in ("", None) else None for k, v in r.items()})
            except ValueError:
                continue
    return [r for r in rows if r.get("lap_dist") is not None]


def calibrate_radius(rows: list[dict]) -> dict[str, float]:
    """Promien efektywny kazdego kola z jazdy toczonej (bez gazu i hamulca, prawie prosto)."""
    out = {}
    for w in WHEELS:
        vals = [abs(r[f"{w}_lon_gv"]) / abs(r[f"{w}_rot"]) for r in rows
                if r["speed"] > 20 and r["brake"] < 0.02 and r["throttle"] < 0.05
                and abs(r["steering"]) < 0.05 and abs(r[f"{w}_rot"]) > 1]
        if len(vals) < 20:   # brak toczenia - lekki gaz, prosto
            vals = [abs(r[f"{w}_lon_gv"]) / abs(r[f"{w}_rot"]) for r in rows
                    if r["speed"] > 20 and r["brake"] < 0.02 and abs(r["steering"]) < 0.05
                    and abs(r[f"{w}_rot"]) > 1]
        static = statistics.median([r[f"{w}_radius"] for r in rows]) if rows else 0
        out[w] = statistics.median(vals) if len(vals) >= 20 else static
    return out


def slip(r: dict, w: str, rad: float) -> float | None:
    v = abs(r[f"{w}_lon_gv"])
    if v < MIN_SPEED or not rad:
        return None
    return (abs(r[f"{w}_rot"]) * rad - v) / v


def events(rows: list[dict], rad: dict[str, float]) -> list[dict]:
    out = []
    cur = None
    for r in rows:
        kind, worst, ws = None, 0.0, []
        for w in WHEELS:
            s = slip(r, w, rad[w])
            if s is None:
                continue
            if r["brake"] > 0.05 and s < -LOCK_SR:
                kind = "lock"; ws.append(w); worst = min(worst, s)
            elif r["throttle"] > 0.1 and s > SPIN_SR and kind is None:
                kind = "spin"; ws.append(w); worst = max(worst, s)
        if kind and cur and cur["kind"] == kind and r[TIME] - cur["t1"] < 0.06:
            cur["t1"] = r[TIME]; cur["wheels"].update(ws)
            cur["sr"] = min(cur["sr"], worst) if kind == "lock" else max(cur["sr"], worst)
            cur["v_end"] = r["speed"]; cur["dist_end"] = r["lap_dist"]
            cur["brake"].append(r["brake"]); cur["steer"].append(abs(r["steering"]))
        else:
            if cur:
                out.append(cur)
            cur = None
            if kind:
                cur = dict(kind=kind, lap=int(r["lap"]), dist=r["lap_dist"], dist_end=r["lap_dist"],
                           t0=r[TIME], t1=r[TIME], v=r["speed"], v_end=r["speed"],
                           sr=worst, wheels=set(ws), brake=[r["brake"]], steer=[abs(r["steering"])])
    if cur:
        out.append(cur)
    res = []
    for e in out:
        dur = e["t1"] - e["t0"]
        if dur < MIN_DUR:
            continue
        res.append(dict(kind=e["kind"], lap=e["lap"], dist=round(e["dist"]), dur=round(dur, 2),
                        v_kmh=round(e["v"] * 3.6), v_end_kmh=round(e["v_end"] * 3.6),
                        sr_pct=round(e["sr"] * 100), wheels="+".join(w for w in WHEELS if w in e["wheels"]),
                        brake=round(statistics.fmean(e["brake"]), 2),
                        brake_max=round(max(e["brake"]), 2),
                        steer=round(statistics.fmean(e["steer"]), 2)))
    return res


def summary(ev: list[dict]) -> list[dict]:
    bins: dict[tuple, list] = {}
    for e in ev:
        bins.setdefault((e["kind"], int(e["dist"] // BIN_M * BIN_M)), []).append(e)
    out = []
    for (kind, d), es in sorted(bins.items(), key=lambda kv: -len(kv[1])):
        out.append(dict(kind=kind, dist=d, n=len(es), laps=len({e["lap"] for e in es}),
                        v_kmh=round(statistics.median(e["v_kmh"] for e in es)),
                        brake=round(statistics.median(e["brake"] for e in es), 2),
                        steer=round(statistics.median(e["steer"] for e in es), 2),
                        wheels=max({e["wheels"] for e in es}, key=lambda w: sum(x["wheels"] == w for x in es))))
    return out


def analyze(path: str | Path) -> dict:
    rows = load(Path(path))
    rad = calibrate_radius(rows)
    ev = events(rows, rad)
    return {"radius_m": {w: round(v, 4) for w, v in rad.items()}, "events": ev, "summary": summary(ev),
            "laps": len({int(r["lap"]) for r in rows})}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("chassis")
    ap.add_argument("--csv", help="zapisz zdarzenia do CSV")
    a = ap.parse_args()
    res = analyze(a.chassis)
    print(f"Promien kol [m]: {res['radius_m']}   okrazenia: {res['laps']}")
    locks = [e for e in res["events"] if e["kind"] == "lock"]
    spins = [e for e in res["events"] if e["kind"] == "spin"]
    print(f"Blokady: {len(locks)}   buksowanie: {len(spins)}")
    print(f"\n{'typ':5} {'dyst':>5} {'ile':>4} {'okr':>4} {'km/h':>5} {'hamulec':>8} {'skret':>6}  kola")
    for s in res["summary"][:20]:
        print(f"{s['kind']:5} {s['dist']:>5} {s['n']:>4} {s['laps']:>4} {s['v_kmh']:>5} "
              f"{s['brake']:>8.2f} {s['steer']:>6.2f}  {s['wheels']}")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            if res["events"]:
                w = csv.DictWriter(f, fieldnames=list(res["events"][0]))
                w.writeheader(); w.writerows(res["events"])
        print(f"\nZapisano: {a.csv}")


if __name__ == "__main__":
    main()

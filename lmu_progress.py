"""Postep na torze w jednej klasie: "jak mi naprawde idzie i co jeszcze poprawic".

Zrodlo: pliki wynikow gry (lmu_stats) - kazda Twoja sesja (trening, kwalifikacje, wyscig)
z okrazeniami, sektorami i najszybszymi w Twojej klasie w tej sesji. Telemetria (analiza
toru dla klasy) dochodzi w widoku jako lista zakretow do poprawy (lmu_coach).
"""

from __future__ import annotations

import statistics

import lmu_stats

MIN_FIELD = 3          # roznica do klasy liczy sie tylko, gdy w klasie bylo >= 3 auta z czasem
RECENT = 5             # "ostatnio" = ostatnie 5 sesji
TIGHT = 1.03           # rownosc liczona z okrazen do 103 % najlepszego


def _mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def session_rows(sessions, track, cls):
    """Twoje sesje na torze w klasie, od najstarszej, z polami do wykresu i tabeli."""
    out = []
    for s in sessions:
        if s.get("track") != track or s.get("cls") != cls or not s.get("best"):
            continue
        laps = s.get("laps") or []
        best = s["best"]
        clean = lmu_stats._clean(laps, best)
        tight = [t for t in clean if t <= best * TIGHT]   # bez okrazen w korku / z bledem
        # najlepsze okrazenie tylko ze startu zatrzymanego / zjazdu do boksu nic nie mowi o tempie
        flying = any(l[1] and l[0] > 1 and not l[5] for l in laps)
        ref = s.get("ref_best") if (s.get("ref_n") or 0) >= MIN_FIELD else None
        bs = s.get("best_s") or [None] * 3
        rs = s.get("ref_s") or [None] * 3
        out.append({
            "epoch": s.get("epoch") or 0, "date": s.get("date", ""), "kind": s.get("kind", ""),
            "mode": s.get("mode", ""), "car": s.get("car", ""), "best": best,
            "ref_best": ref, "ref_by": s.get("ref_by", "") if ref else "",
            "ref_rank": s.get("ref_rank") if ref else None, "ref_n": s.get("ref_n") or 0,
            "gap_pct": (best / ref - 1) * 100 if (ref and flying) else None,
            "gap_s": [round(bs[i] - rs[i], 3) if (ref and flying and bs[i] and rs[i]) else None
                      for i in range(3)],
            "best_s": bs, "theo": sum(bs) if None not in bs else None,
            "ref_s": list(rs) if ref else [None] * 3,
            "avg_clean": statistics.mean(clean) if clean else None,
            "stdev": statistics.stdev(tight) if len(tight) >= 3 else None,
            "laps": sum(1 for l in laps if l[1]), "clean": len(clean),
            "class_pos": s.get("class_pos"), "finished": s.get("finished"),
        })
    out.sort(key=lambda r: r["epoch"])
    return out


def summary(rows):
    """Liczby do kafelkow: PB, idealne okrazenie, trend, roznica do klasy, rownosc."""
    if not rows:
        return {}
    pb = min(rows, key=lambda r: r["best"])
    ideal_s = [min((r["best_s"][i] for r in rows if r["best_s"][i]), default=None) for i in range(3)]
    ideal = sum(ideal_s) if None not in ideal_s else None
    first, last = rows[:RECENT], rows[-RECENT:]
    gaps = [r for r in rows if r["gap_pct"] is not None]
    stdevs = [r["stdev"] for r in rows if r["stdev"] is not None]
    refs = [r for r in rows if r["ref_best"]]
    rec = min(refs, key=lambda r: r["ref_best"]) if refs else None
    sec = []
    for i in range(3):
        v = [r["gap_s"][i] for r in gaps[-10:] if r["gap_s"][i] is not None and 0 <= r["gap_s"][i] < 10]
        sec.append(_mean(v))
    return {
        "sessions": len(rows), "laps": sum(r["laps"] for r in rows),
        "pb": pb["best"], "pb_date": pb["date"][:10], "pb_kind": pb["kind"],
        "ideal": ideal, "ideal_s": ideal_s, "potential": (pb["best"] - ideal) if ideal else None,
        "recent_best": _mean([r["best"] for r in last]),
        "early_best": _mean([r["best"] for r in first]) if len(rows) > RECENT else None,
        "gap_recent": _mean([r["gap_pct"] for r in gaps[-RECENT:]]),
        "gap_early": _mean([r["gap_pct"] for r in gaps[:RECENT]]) if len(gaps) > RECENT else None,
        "stdev_recent": statistics.median(stdevs[-RECENT:]) if stdevs else None,
        "class_record": rec["ref_best"] if rec else None,
        "class_record_by": rec["ref_by"] if rec else "",
        "sector_gap": sec,
        "races": sum(1 for r in rows if r["kind"] == "race"),
    }


def advice(s):
    """Krotkie wnioski z liczb (bez telemetrii)."""
    out = []
    if not s:
        return out
    g = s.get("sector_gap") or []
    known = [(v, i) for i, v in enumerate(g) if v is not None]
    if known:
        v, i = max(known)
        if v > 0.05:
            out.append(f"Most time is lost in sector {i + 1}: on average {v:.2f} s to the class's best "
                       f"sector - start there.")
    if s.get("potential") and s["potential"] > 0.15:
        out.append(f"Your best sectors add up to {s['potential']:.2f} s less than your best lap - "
                   f"you have already driven each part faster; put it into one lap.")
    if s.get("stdev_recent") and s["stdev_recent"] > 0.4:
        out.append(f"Lap-to-lap spread is {s['stdev_recent']:.2f} s (σ of clean laps) - "
                   f"consistency first: same braking points every lap.")
    if s.get("gap_recent") is not None and s.get("gap_early") is not None:
        d = s["gap_recent"] - s["gap_early"]
        if d < -0.1:
            out.append(f"You are getting closer to the front: gap to the fastest in class went from "
                       f"{s['gap_early']:.2f}% to {s['gap_recent']:.2f}%.")
        elif d > 0.1:
            out.append(f"The gap to the fastest in class grew from {s['gap_early']:.2f}% to "
                       f"{s['gap_recent']:.2f}% - check what changed (setup, car, conditions).")
    return out

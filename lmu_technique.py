"""Technika na pedalach, okrazenie po okrazeniu (tylko auto gracza).

Trzy pomiary pod treningi, dla kazdej strefy hamowania i wyjscia z niej:
  * odjecia gazu na wyjsciu - pedal spada o DIP i wraca, zanim pelny gaz utrzyma sie FULL_HOLD s,
  * puszczanie hamulca - czas od konca mocnego nacisku do zera, nagle puszczenie, ponowne
    wcisniecia i hamulec trzymany przy duzym skrecie,
  * rownosc - rozrzut punktu hamowania, predkosci minimalnej i miejsca pelnego gazu.

Dane: <stem>.chassis.csv.gz (100 Hz), a gdy go nie ma - wiersze gracza z <stem>.csv.gz.
Pedaly sa surowe (przed TC i ABS), wiec dzialanie TC nie jest liczone jako odjecie gazu.
"""

from __future__ import annotations

import csv
import statistics
from array import array
from bisect import bisect_left

DIP = 0.10              # o tyle pedal musi spasc i wrocic, zeby to byl ruch, a nie drzenie nogi
FULL = 0.95
FULL_HOLD = 1.5         # s pelnego gazu = koniec wyjscia z zakretu
SHIFT = 0.30            # s; krotsze odjecie razem ze zmiana biegu w gore to zmiana biegu
SUDDEN_T = 0.20         # s
SUDDEN = 0.60           # nagle puszczenie: tyle szczytowego nacisku znika w SUDDEN_T
HELD = 0.10             # hamulec przy duzym skrecie powinien byc ponizej tego
AFTER = 6.0             # s za linia mety: wyjscie z ostatniego zakretu
MATCH_M = 80.0          # ta sama strefa hamowania na roznych okrazeniach
KEYS = ("car_et", "speed", "throttle", "brake", "steering", "gear")


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def read(path, opener, driver=None):
    """Kolumny KEYS jako tablice; driver = filtr wierszy (glowne nagranie ma wszystkie auta)."""
    out = [array("d") for _ in KEYS]
    with opener(path) as fh:
        r = csv.reader(fh)
        head = next(r, [])
        ix = {k: i for i, k in enumerate(head)}
        if any(k not in ix for k in KEYS[:4]) or (driver is not None and "driver" not in ix):
            return None
        cols = [ix.get(k) for k in KEYS]
        i_drv, last = ix.get("driver"), float("-inf")
        for row in r:
            if len(row) < len(head) or (driver is not None and row[i_drv] != driver):
                continue
            et = _f(row[cols[0]])
            if et <= last:
                continue
            last = et
            for a, i in zip(out, cols):
                a.append(_f(row[i]) if i is not None else 0.0)
    return out if len(out[0]) else None


def dips(v, a, b):
    """[(szczyt, dol, powrot)]: v spada o >= DIP i potem rosnie o >= DIP, w zakresie [a, b)."""
    out = []
    top = low = a
    falling = False
    for i in range(a, b):
        if not falling:
            if v[i] >= v[top]:
                top = i
            elif v[top] - v[i] >= DIP:
                falling, low = True, i
        elif v[i] <= v[low]:
            low = i
        elif v[i] - v[low] >= DIP:
            out.append((top, low, i))
            falling, top = False, i
    return out


def _brakings(t, v, thr, brk):
    """[(poczatek, koniec)] stref hamowania; przerwa < 0,4 s bez gazu nie konczy strefy."""
    out, i, n = [], 0, len(t)
    while i < n:
        if brk[i] <= 0.10:
            i += 1
            continue
        s = e = i
        while i < n:
            if brk[i] >= 0.05:
                e = i
            elif thr[i] > 0.2 or t[i] - t[e] > 0.4:
                break
            i += 1
        e = min(e + 1, n - 1)
        if max(brk[s:e + 1]) >= 0.2 and v[s] - min(v[s:min(i + 1, n)]) >= 3.0:
            out.append((s, e))
    return out


def lap_corners(t, d, v, thr, brk, ste, gear, lap_end):
    """Pomiary jednego okrazenia; probki moga siegac za linie mety (lap_end = czas mety)."""
    zones = _brakings(t, v, thr, brk)
    out = []
    for k, (s, e) in enumerate(zones):
        if t[s] >= lap_end:
            break
        stop = zones[k + 1][0] if k + 1 < len(zones) else len(t)
        # wyjscie: od pierwszego gazu do utrzymanego pelnego gazu albo nastepnego hamowania
        pick = next((i for i in range(e, stop) if thr[i] > 0.2), stop)
        full, since, end = None, None, stop
        for i in range(pick, stop):
            if thr[i] >= FULL:
                if full is None:
                    full = i
                if since is None:
                    since = i
                elif t[i] - t[since] >= FULL_HOLD:
                    end = i + 1
                    break
            else:
                since = None
        lifts = [(a, b) for a, b, c in dips(thr, pick, end)
                 if not (t[c] - t[a] < SHIFT and max(gear[a:c + 1]) > gear[a])]
        # puszczanie: od ostatniej chwili z >= 90% szczytu
        peak = max(brk[s:e + 1])
        r0 = max(i for i in range(s, e + 1) if brk[i] >= 0.9 * peak)
        drop, j = 0.0, r0
        for i in range(r0, e + 1):
            while t[i] - t[j] > SUDDEN_T + 1e-6:
                j += 1
            drop = max(drop, (brk[j] - brk[i]) / peak)
        turn = max(abs(x) for x in ste[s:max(pick, e) + 1])
        held = max((brk[i] for i in range(s, e + 1) if abs(ste[i]) >= 0.7 * turn), default=0.0) \
            if turn > 0.03 else None
        low = min(range(s, max(end, s + 1)), key=v.__getitem__)
        out.append({"brk": round(d[s], 1), "apex": round(d[low], 1), "vmin": round(v[low] * 3.6, 1),
                    "full": round(d[full], 1) if full is not None else None,
                    "lifts": [[round(d[a], 1), round(thr[a] - thr[b], 2)] for a, b in lifts],
                    "peak": round(peak, 2), "rel": round(t[e] - t[r0], 2), "drop": round(drop, 2),
                    "again": len(dips(brk, s, e + 1)), "held": round(held, 2) if held is not None else None})
    return out


def scan(data, laps, track_len):
    """Dopisuje l["tech"] do kazdego pelnego okrazenia."""
    if not data:
        return
    et = data[0]
    for l in laps:
        if not l["full"]:
            continue
        end = l["start"] + l["time"]
        a, m, b = (bisect_left(et, x) for x in (l["start"], end, end + AFTER))
        t = et[a:b]
        n = m - a
        if n < 200 or t[0] - l["start"] > 0.5 or max(y - x for x, y in zip(t, t[1:n])) > 0.5:
            continue            # brak albo dziury w danych
        v = data[1][a:b]
        dist = array("d", [v[0] * (t[0] - l["start"])])
        for i in range(1, len(t)):
            dist.append(dist[-1] + (t[i] - t[i - 1]) * (v[i] + v[i - 1]) / 2)
        total = dist[n - 1] + v[n - 1] * (end - t[n - 1])
        if not 0.93 * track_len < total < 1.07 * track_len:
            continue
        k = track_len / total   # calka z predkosci dopasowana do dlugosci toru
        l["tech"] = lap_corners(t, [x * k for x in dist], v, *(c[a:b] for c in data[2:]), end)


# ------------------------------------------------------------------ podsumowanie
def _sd(xs):
    xs = [x for x in xs if x is not None]
    return statistics.stdev(xs) if len(xs) >= 3 else None


def rough(z):
    """Hamulec puszczony nagle albo wcisniety ponownie."""
    return z["drop"] >= SUDDEN or z["again"] > 0


def summary(laps, names=(), cuts=()):
    """Czyste okrazenia -> liczby dla calego okrazenia i dla kazdego zakretu.

    Strefy laczone sa miedzy okrazeniami wzgledem najszybszego; nazwy z podzialu na zakrety.
    """
    ok = [l for l in laps if l.get("tech")]
    if not ok:
        return None
    ref = min(ok, key=lambda l: l["time"])["tech"]
    rows, used = [[] for _ in ref], {}
    for n, l in enumerate(ok):
        for z in l["tech"]:
            i = min(range(len(ref)), key=lambda i: abs(ref[i]["brk"] - z["brk"]))
            gap = abs(ref[i]["brk"] - z["brk"])
            old = used.get((n, i))
            if gap <= MATCH_M and (old is None or gap < old[0]):
                used[n, i] = (gap, z)
    for (n, i), (_, z) in sorted(used.items(), key=lambda kv: kv[0]):
        rows[i].append(z)
    seen, corners = {}, []
    for i, zs in enumerate(rows):
        j = next((j for j in range(len(cuts) - 1) if cuts[j] <= ref[i]["apex"] < cuts[j + 1]), None)
        name = names[j] if j is not None and j < len(names) else f"{ref[i]['brk']:.0f} m"
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            name += f" ({seen[name]})"
        held = [z["held"] for z in zs if z["held"] is not None]
        full = [z["full"] for z in zs if z["full"] is not None]
        corners.append({
            "name": name, "d0": ref[i]["brk"], "d1": ref[i]["full"] or ref[i]["apex"], "n": len(zs),
            "lifts": sum(len(z["lifts"]) for z in zs), "lift_laps": sum(bool(z["lifts"]) for z in zs),
            "lift_max": max((x[1] for z in zs for x in z["lifts"]), default=0.0),
            "rel": statistics.median(z["rel"] for z in zs),
            "sudden": sum(z["drop"] >= SUDDEN for z in zs), "again": sum(z["again"] > 0 for z in zs),
            "rough": sum(map(rough, zs)), "held": statistics.median(held) if held else None,
            "brk_sd": _sd(z["brk"] for z in zs), "vmin": statistics.median(z["vmin"] for z in zs),
            "vmin_sd": _sd(z["vmin"] for z in zs), "full_sd": _sd(full)})
    clean = [not any(used[n, i][1]["lifts"] for i in range(len(ref)) if (n, i) in used)
             for n in range(len(ok))]
    run = best_run = 0
    for c in clean:
        run = run + 1 if c else 0
        best_run = max(best_run, run)
    sds = [c["brk_sd"] for c in corners if c["brk_sd"] is not None]
    vs = [c["vmin_sd"] for c in corners if c["vmin_sd"] is not None]
    return {"laps": len(ok), "corners": corners, "brakings": sum(c["n"] for c in corners),
            "lifts": sum(c["lifts"] for c in corners) / len(ok), "run": best_run,
            "rough": sum(c["rough"] for c in corners), "sudden": sum(c["sudden"] for c in corners),
            "again": sum(c["again"] for c in corners),
            "brk_sd": statistics.median(sds) if sds else None,
            "vmin_sd": statistics.median(vs) if vs else None}

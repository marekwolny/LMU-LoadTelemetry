"""Strategia wyscigu z tankowaniem: postoje z nagran, plan stintow, oszczedzanie paliwa, rywale.

scan()      jedno przejscie po nagraniu: postoje wszystkich aut + paliwo i czas gracza co 50 m
pit_model() ile trwa przejazd aleja, zmiana opon i ile litrow wchodzi na sekunde (z Twoich postojow)
plan()      stinty, okna zjazdu i ile dolac; variants() porownuje strategie na tym samym dystansie
saving()    gdzie na okrazeniu mniejsze zuzycie kosztuje najmniej czasu
rivals()    stinty i postoje innych aut
W LMU najpierw leje sie paliwo, a potem zmienia opony, wiec te czasy sie dodaja.
Cache: analysis/_stops/<stem>.json.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from pathlib import Path

import lmu_laps

VERSION = 1
BIN = 50.0              # m; siatka paliwa i czasu gracza
STILL = 0.5             # m/s; wolniej = auto stoi
LONG = 300.0            # s; dluzszy postoj to przerwa w garazu, nie pit stop
SLOWDOWN = 20.0         # hamowanie do alei, rozpedzanie i zimne opony po wyjezdzie [s]
# gdy nagrania nie maja jeszcze postoju: wartosci do poprawienia recznie
GUESS = {"lane": 25.0, "rate": 2.0, "tyres": 12.0}
MAX_LAPS = 2000


# ------------------------------------------------------------------ nagranie
def scan(path: Path, player: str | None, track_len: float) -> dict:
    """{"cars": {id: {...}}, "stops": [...], "grid": [...]}; grid = okrazenia gracza co 50 m."""
    cars, stops, grid = {}, [], []
    n_bins = max(1, int(track_len // BIN))
    with lmu_laps._open(Path(path)) as fh:
        r = csv.reader(fh)
        head = next(r, [])
        ix = {k: i for i, k in enumerate(head)}
        if any(k not in ix for k in ("driver", "lap", "in_pits", "speed", "session_et")):
            return {"cars": {}, "stops": [], "grid": []}
        f = lmu_laps._f
        i_drv, i_lap, i_pit, i_v, i_et = (ix[k] for k in ("driver", "lap", "in_pits", "speed", "session_et"))
        i_id, i_cls, i_fuel, i_ve, i_d, i_st, i_thr, i_brk, i_cet = (
            ix.get(k) for k in ("car_id", "car_class", "fuel", "virtual_energy", "lap_dist", "lap_start_et",
                                "throttle", "brake", "car_et"))
        g = lambda row, i: row[i] if i is not None else ""
        cur, mine, width = None, {}, len(head)
        for row in r:
            if len(row) < width:
                continue
            et, lap, v = f(g(row, i_cet)) or f(row[i_et]), f(row[i_lap]), f(row[i_v])
            if et is None or lap is None or v is None:
                continue
            lap, name = int(lap), row[i_drv]
            key = g(row, i_id) or name
            me = mine.get(name)
            if me is None:
                me = mine[name] = lmu_laps.same(name, player)
            pit = lmu_laps._yes(row[i_pit])
            fuel = ve = None
            if me or pit:                                   # rywal na torze: paliwo nie jest potrzebne
                fuel, ve = f(g(row, i_fuel)), f(g(row, i_ve))
            c = cars.get(key)
            if c is None:
                c = cars[key] = {"driver": name, "drivers": [], "cls": g(row, i_cls), "me": False, "lap0": lap,
                                 "et0": et, "out": None, "stop": None, "pit": None, "prev": et}
            c["driver"], c["lap"], c["et"] = name, lap, et
            c["me"] = c["me"] or me
            if not c["drivers"] or c["drivers"][-1][0] != name:
                c["drivers"].append([name, lap])            # zmiana kierowcy w tym samym aucie
            dt, c["prev"] = min(max(et - c["prev"], 0.0), 1.0), et
            s = c["stop"]
            if pit and c["pit"] is False:
                s = c["stop"] = {"car": key, "driver": name, "lap": lap, "in": et, "still": 0.0, "f0": fuel,
                                 "e0": ve, "f1": fuel, "e1": ve, "fa": None, "fb": None, "drove": v > 3.0}
            if s is not None and pit:
                if v < STILL:
                    s["still"] += dt
                if fuel is not None:
                    if s["f1"] is not None and fuel > s["f1"] + 1e-3:       # wlasnie leje sie paliwo
                        s["fa"] = c["fuel_et"] if s["fa"] is None else s["fa"]
                        s["fb"] = et
                    s["f1"], c["fuel_et"] = fuel, et
                s["e1"] = ve
            elif s is not None:
                _end_stop(s, et, lap, name, stops)
                c["stop"] = None
            c["pit"] = pit
            # --- siatka gracza
            d, start = f(g(row, i_d)), f(g(row, i_st))
            if not me or d is None or start is None or fuel is None:
                continue
            if cur is None or cur["start"] != start:
                if cur is not None:
                    cur["end"] = [start, fuel]              # linia mety = poczatek nastepnego okrazenia
                cur = {"lap": lap, "start": start, "t": [None] * (n_bins + 1), "f": [None] * (n_bins + 1),
                       "c": [0.0] * (n_bins + 1), "p": None, "end": None}
                grid.append(cur)
            if et - start < 3.0 and d > 0.5 * track_len:
                continue
            p = cur["p"]
            if p is None:
                cur["p"] = (d, et, fuel)
                if d < BIN:
                    cur["t"][0], cur["f"][0] = start, fuel
            elif d > p[0]:
                for b in range(int(p[0] // BIN) + 1, min(int(d // BIN), n_bins) + 1):
                    k = (b * BIN - p[0]) / (d - p[0])
                    cur["t"][b], cur["f"][b] = p[1] + (et - p[1]) * k, p[2] + (fuel - p[2]) * k
                cur["p"] = (d, et, fuel)
            if v > 15 and (f(g(row, i_thr)) or 0.0) < 0.05 and (f(g(row, i_brk)) or 0.0) < 0.03:
                cur["c"][min(int(d // BIN), n_bins)] += v * dt      # metry bez gazu i hamulca
    out = {}
    for key, c in cars.items():
        out[key] = {k: c[k] for k in ("driver", "drivers", "cls", "me", "lap0", "lap", "et0", "et")}
    for l in grid:
        l.pop("p")
        for k in ("t", "f", "c"):
            l[k] = [None if x is None else round(x, 4) for x in l[k]]
    return {"cars": out, "stops": stops, "grid": grid}


def _end_stop(s, et, lap, name, stops):
    if not s["drove"]:                              # powrot do garazu z menu, nie zjazd
        return
    up = lambda a, b: max(0.0, b - a) if None not in (a, b) else None
    flow = s["fb"] - s["fa"] if s["fa"] is not None else None
    stops.append({"car": s["car"], "driver": s["driver"], "next": name, "lap": s["lap"], "lap_out": lap,
                  "in": round(s["in"], 3), "out": round(et, 3), "still": round(s["still"], 2),
                  "fuel": up(s["f0"], s["f1"]), "ve": up(s["e0"], s["e1"]),
                  "flow": round(flow, 2) if flow else None})


def cached(path: Path, cache_dir: Path, player: str | None, track_len: float) -> dict:
    path = Path(path)
    st = path.stat()
    sig = [VERSION, st.st_size, int(st.st_mtime), player or "", round(track_len, 1)]
    cpath = Path(cache_dir) / f"{path.name[:-7]}.json"
    try:
        c = json.loads(cpath.read_text(encoding="utf-8"))
        if c.get("sig") == sig:
            return c["data"]
    except (OSError, ValueError, KeyError):
        pass
    data = scan(path, player, track_len)
    try:
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps({"sig": sig, "data": data}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return data


# ------------------------------------------------------------------ postoje
def own_stops(data: dict, laps: list[dict]) -> list[dict]:
    """Postoje gracza ze strata czasu wobec zwyklych okrazen i informacja o nowych oponach."""
    mine = {k for k, c in data["cars"].items() if c["me"]}
    ok = lmu_laps.clean_laps(laps)
    base = statistics.median(l["time"] for l in ok) if ok else None
    out = []
    for s in data["stops"]:
        if s["car"] not in mine or s["still"] >= LONG:
            continue
        s = dict(s, lost=None, lane=None, tyres=None)
        near = [l for l in laps if l["start"] <= s["out"] and l["start"] + l["time"] >= s["in"]]
        if near and near[-1] is not laps[-1] and near[-1]["start"] + near[-1]["time"] < s["out"] + 30:
            near.append(laps[laps.index(near[-1]) + 1])
        # linia mety bywa w alei: okrazenia od wjazdu do wyjazdu razem
        if base and near and all(l["full"] or l["time"] > base for l in near):
            lost = sum(l["time"] for l in near) - base * len(near)
            # strata wieksza niz caly pobyt w alei to nie aleja: okrazenie rozgrzewkowe, obrot, uszkodzenia
            if lost <= s["out"] - s["in"] + SLOWDOWN:
                s["lost"], s["lane"] = lost, max(0.0, lost - s["still"])
        worn = [l["tyres"] for l in near if l.get("tyres")]
        if worn:
            s["tyres"] = any(t.get("new") for t in worn) or any(
                max(b - a for a, b in zip(t0["w1"], t1["w0"])) >= lmu_laps.NEW_SET for t0, t1 in zip(worn, worn[1:]))
        out.append(s)
    return out


def pit_model(stops: list[dict]) -> dict:
    """{"lane", "rate", "tyres"}: mediany z postojow; None, gdy nie ma z czego zmierzyc."""
    med = lambda v: statistics.median(v) if v else None
    real = [s for s in stops if s["still"] > 1.0]
    flow = [s for s in real if s["flow"] and s["flow"] > 1.0 and (s["fuel"] or 0) > 2.0]
    return {"n": len(real),
            "lane": med([s["lane"] for s in stops if s["lane"] is not None]),
            "rate": med([s["fuel"] / s["flow"] for s in flow]),
            # reszta postoju po tankowaniu = opony
            "tyres": med([s["still"] - (s["flow"] or 0.0) for s in real
                          if s["tyres"] and s["still"] - (s["flow"] or 0.0) > 2.0])}


def rivals(data: dict) -> list[dict]:
    """Jeden wiersz na auto: ile postojow, jak dlugie stinty, kiedy ostatni zjazd."""
    out = []
    for key, c in data["cars"].items():
        st = [s for s in data["stops"] if s["car"] == key and 1.0 < s["still"] < LONG]
        laps = c["lap"] - c["lap0"]
        if laps < 1:
            continue
        marks = [c["lap0"]] + [s["lap"] for s in st]
        runs = [b - a for a, b in zip(marks, marks[1:])]
        out.append({"driver": c["driver"], "drivers": [n for n, _ in c["drivers"]], "cls": c["cls"], "me": c["me"],
                    "laps": laps, "stops": len(st), "runs": runs, "run": statistics.fmean(runs) if runs else None,
                    "since": c["lap"] - marks[-1], "still": statistics.fmean(s["still"] for s in st) if st else None,
                    "lane": statistics.fmean(s["out"] - s["in"] for s in st) if st else None,
                    "at": [s["lap"] for s in st]})
    return sorted(out, key=lambda r: (r["cls"], -r["laps"], r["stops"]))


# ------------------------------------------------------------------ plan wyscigu
def _driver(p, i):
    """Kierowca i-tego stintu; puste pola przejmuja wartosci auta."""
    who = p.get("drivers") or [{}]
    d = who[(i // max(1, int(p.get("in_a_row") or 1))) % len(who)]
    k = 1.0 - (p.get("save") or 0.0)
    return {"name": d.get("name") or "", "pace": (d.get("pace") or p["pace"]) + (p.get("save_cost") or 0.0),
            "fuel": (d.get("fuel") or p["fuel"]) * k, "ve": (p.get("ve") or 0.0) * k}


def stint_laps(p, d, lost=0.0):
    """Ile pelnych okrazen na pelnym baku / energii z zapasem; lost = okrazenia spalone wczesniej (formujace)."""
    caps = [p["tank"] / d["fuel"]] if d["fuel"] and p.get("tank") else []
    if d["ve"]:
        caps.append(100.0 / d["ve"])
    return max(0, math.floor(min(caps) - p.get("margin", 0.0) - lost + 1e-9)) if caps else 0


def _changes(p, i, age, laps):
    """Czy przed stintem i zmieniamy opony: co `tyre_every` stintow i zawsze, gdy nie dociagna."""
    every = p.get("tyre_every") or 0
    life = p.get("tyre_life") or 0
    return bool((every and i % every == 0) or (life and age + laps > life))


def plan(p: dict, laps: int | None = None) -> dict | None:
    """Plan przejazdu. p: pace, fuel, tank, ve (%/okr.), margin, formation (okrazenia), lane, rate, tyres,
    wear (s na okrazenie wieku opon), tyre_every, tyre_life, seconds albo laps, drivers, save, save_cost.

    Stinty do pelna, dopiero ostatnie tankowanie jest niepelne: tyle, ile brakuje do mety.
    laps = narzucony dystans (porownanie wariantow).
    """
    n = laps or p.get("laps")
    if not n:
        n = 0
        for _ in range(4):              # postoje zabieraja czas, a ich dlugosc zalezy od dystansu
            got = _drive(p, n or None)
            if got is None or got["n"] == n:
                break
            n = got["n"]
        if not n:
            return None
    return _drive(p, n)


def _drive(p, n):
    """n = None: jedz, az skonczy sie czas (kazde tankowanie do pelna)."""
    stints, t, lap, age, i = [], 0.0, 0, 0, 0
    left_f = left_e = 0.0                       # zapas po poprzednim stincie
    limit = p.get("seconds") or 0
    done = lambda: lap >= n if n else t >= limit
    if not n and not limit:
        return None
    while not done():
        d = _driver(p, i)
        lost = (p.get("formation") or 0.0) if i == 0 else 0.0
        cap = stint_laps(p, d, lost)
        if cap < 1 or lap > MAX_LAPS:
            return None
        k = min(cap, n - lap) if n else cap
        last = bool(n) and lap + k >= n
        use = k + lost + p.get("margin", 0.0)
        full = not last and i > 0
        start_f = p["tank"] if full and p.get("tank") else min(use * d["fuel"], p.get("tank") or 1e9)
        start_e = 100.0 if full and d["ve"] else min(use * d["ve"], 100.0)
        if i == 0 and not last:
            start_f, start_e = p.get("tank") or start_f, 100.0 if d["ve"] else 0.0
        st = {"driver": d["name"], "from": lap + 1, "laps": k, "start_fuel": start_f, "start_ve": start_e,
              "stop": None, "new": i == 0}
        if i:
            add_f, add_e = max(0.0, start_f - left_f), max(0.0, start_e - left_e)
            tyres = _changes(p, i, age, k)
            still = add_f / p["rate"] + (p["tyres"] if tyres else 0.0)
            st["new"] = tyres
            st["stop"] = {"lap": lap, "fuel": add_f, "ve": add_e if d["ve"] else None, "tyres": tyres,
                          "still": still, "time": still + p["lane"]}
            t += st["stop"]["time"]
            age = 0 if tyres else age
            start_f, start_e = max(start_f, left_f), max(start_e, left_e)
        st["t0"] = t
        ran = 0
        for _ in range(k):
            if not n and t >= limit:
                break
            t += d["pace"] + (p.get("wear") or 0.0) * age
            age, ran = age + 1, ran + 1
        lap += ran
        st.update(laps=ran, to=lap, t1=t, age=age, cap=cap)
        left_f, left_e = start_f - (ran + lost) * d["fuel"], start_e - (ran + lost) * d["ve"]
        if ran:
            stints.append(st)
        i += 1
    if n:
        _windows(p, stints, n)
    return {"n": lap, "time": t, "stints": stints, "stops": [s["stop"] for s in stints if s["stop"]],
            "pit": sum(s["stop"]["time"] for s in stints if s["stop"]),
            "over": bool(p.get("tyre_life")) and any(s["age"] > p["tyre_life"] for s in stints)}


def _windows(p, stints, n):
    """Okno zjazdu: od kiedy reszta wyscigu zmiesci sie w pozostalych stintach, do konca paliwa."""
    need = n
    for i in range(len(stints) - 1, 0, -1):
        need -= stints[i]["cap"]
        stints[i]["stop"]["first"] = max(1 if i == 1 else stints[i - 1]["from"], need)
        stints[i]["stop"]["last"] = stints[i]["stop"]["lap"]


def variants(p: dict, save_cost: float | None = None) -> list[dict]:
    """Strategie na tym samym dystansie, od najszybszej. save_cost = s straty za 1 L oszczednosci."""
    base = plan(p)
    if not base:
        return []
    if p.get("seconds"):
        n = max(x["n"] for x in (plan(dict(p, tyre_every=k)) for k in (1, 2, 3, 0)) if x)
    else:
        n = base["n"]
    out, seen = [], set()

    def add(kind, q, **more):
        r = plan(q, n)
        key = r and (len(r["stops"]), tuple(s["tyres"] for s in r["stops"]), round(q.get("save") or 0, 4))
        if r and key not in seen:
            seen.add(key)
            out.append(dict(r, kind=kind, params=q, **more))
        return r

    for every, kind in ((1, "tyres every stop"), (2, "tyres every 2nd stop"), (3, "tyres every 3rd stop"),
                        (0, "tyres only when worn")):
        add(kind, dict(p, tyre_every=every))
    best = min(out, key=lambda r: r["time"])
    if best["stops"]:
        q = _one_stop_less(best["params"], n, len(best["stops"]))
        if q:
            free = plan(q, n)
            even = (best["time"] - free["time"]) / n        # tyle mozna stracic na okrazeniu
            fuel = p["fuel"] * q["save"]
            cost = save_cost * fuel if save_cost is not None else None
            add("save fuel, one stop less", dict(q, save_cost=cost or 0.0), even=even, per=p["fuel"] - fuel,
                cost=cost)
    out.sort(key=lambda r: (r["kind"].startswith("save") and r.get("cost") is None, r["time"]))
    return out


def _one_stop_less(p, n, stops):
    """Najmniejsza oszczednosc (co 0,5%), przy ktorej wystarczy jeden postoj mniej; do 15%."""
    for k in range(1, 31):
        q = dict(p, save=k * 0.005)
        r = plan(q, n)
        if r and len(r["stops"]) < stops:
            return q
    return None


# ------------------------------------------------------------------ oszczedzanie paliwa
def _at(g, k, d, length):
    """Czas (k = "t") albo paliwo ("f") w punkcie d okrazenia."""
    if d >= length - 0.5:
        return g["end"][k == "f"] if g["end"] else None
    vals, i = g[k], int(d / BIN)
    a, width = vals[i], BIN
    if i + 1 < len(vals) and (i + 1) * BIN < length:
        b = vals[i + 1]
    else:                                   # ostatnie oczko siatki siega tylko do mety
        b, width = _at(g, k, length, length), length - i * BIN
    return None if a is None or b is None else a + (b - a) * (d - i * BIN) / width


def saving(grids: list[dict], laps: list[dict], names: list[str], cuts: list[float]) -> dict | None:
    """Okrazenia oszczedne wobec szybkich, w calosci i w kazdym zakrecie.

    cost = ile sekund kosztuje 1 L mniej (None: za mala roznica zuzycia, zeby to zmierzyc).
    """
    by = {round(g["start"], 1): g for g in grids}
    pairs = [(l, by[round(l["start"], 1)]) for l in lmu_laps.clean_laps(laps)
             if round(l["start"], 1) in by and l.get("fuel")]
    # korek, walka i bledy zmieniaja czas o wiecej niz oszczedzanie: zostaja okrazenia do 3% od najlepszego
    top = min((l["time"] for l, _ in pairs), default=0.0)
    pairs = [(l, g) for l, g in pairs if l["time"] <= top * 1.03]
    if len(pairs) < 6:
        return None
    k = max(2, len(pairs) // 3)

    def compare(rows, least):
        """rows = (paliwo, czas, metry bez pedalow): 1/3 najoszczedniejszych wobec 1/3 najbardziej lapczywych."""
        rows = sorted(rows)
        a, b = rows[:k], rows[-k:]
        m = lambda part, i: statistics.fmean(r[i] for r in part)
        df, dt, dc = m(b, 0) - m(a, 0), m(a, 1) - m(b, 1), m(a, 2) - m(b, 2)
        return {"fuel": statistics.fmean(r[0] for r in rows), "less": df, "slower": dt, "coast": dc,
                "cost": dt / df if df >= least else None}

    whole = compare([(l["fuel"], l["time"], sum(g["c"])) for l, g in pairs], 0.0)
    whole["cost"] = whole["slower"] / whole["less"] if whole["less"] >= 0.015 * whole["fuel"] else None
    corners = []
    for i, name in enumerate(names):
        rows = []
        for l, g in pairs:
            f0, f1, t0, t1 = (_at(g, k2, d, cuts[-1]) for k2 in "ft" for d in (cuts[i], cuts[i + 1]))
            if None not in (f0, f1, t0, t1):
                rows.append((f0 - f1, t1 - t0, sum(g["c"][int(cuts[i] // BIN):int(cuts[i + 1] // BIN) + 1])))
        if len(rows) >= 6:
            corners.append(dict(compare(rows, 0.01), i=i, name=name))
    corners.sort(key=lambda c: (c["cost"] is None, c["cost"] or 0.0))
    return {"n": len(pairs), "lap": whole, "corners": corners}


def where_to_save(s: dict, litres: float) -> tuple[list[dict], float, float]:
    """Najtansze zakrety, az uzbiera sie `litres`: (zakrety, razem L, razem s)."""
    got, cost, out = 0.0, 0.0, []
    for c in s["corners"]:
        if got >= litres - 1e-9 or c["cost"] is None:
            break
        part = min(1.0, (litres - got) / c["less"])
        got, cost = got + c["less"] * part, cost + max(0.0, c["slower"]) * part
        out.append(c)
    return out, got, cost


# ------------------------------------------------------------------ na zywo
def live(amount: float, per: float, cap: float, remain: float, margin: float = 0.5) -> dict:
    """Stan po okrazeniu: amount = paliwo albo energia, per = na okrazenie, cap = pelny bak w tej jednostce.

    stops   ile postojow jeszcze trzeba          box    najpozniej za ile okrazen zjechac
    first   za ile okrazen otwiera sie okno      add    ile dolac przy zjezdzie najpozniej
    save    ile mniej na okrazenie, zeby odpadl jeden postoj (tylko gdy to najwyzej 8%)
    """
    last = max(0, math.floor(amount / per - margin + 1e-9))
    run = max(1, math.floor(cap / per - margin + 1e-9))
    out = {"stops": 0, "box": None, "first": None, "add": None, "save": None, "full": False}
    if amount >= remain * per - 1e-9:
        return out
    out["stops"] = math.ceil((remain - last) / run - 1e-9)
    out["box"], out["first"] = last, max(0, math.ceil(remain - out["stops"] * run))
    rest = amount - last * per
    want = cap if out["stops"] > 1 else min(cap, (remain - last + margin) * per)
    out["add"], out["full"] = max(0.0, want - rest), want >= cap * 0.995
    for k in range(1, 33):                  # co 0,25%; stint to zawsze cale okrazenia
        lean = per * (1 - k * 0.0025)
        fit = lambda x: math.floor(x / lean - margin + 1e-9)
        if fit(amount) + (out["stops"] - 1) * fit(cap) >= remain:
            out["save"] = per - lean
            break
    return out


def after_stop(cars: list[dict], lost: float) -> dict | None:
    """cars = auta Twojej klasy {"n", "gap"} (gap > 0 = za Toba, w sekundach). Miejsce po postoju teraz."""
    if not cars:
        return None
    pos = 1 + sum(c["gap"] < lost for c in cars)
    ahead = max((c for c in cars if c["gap"] < lost), key=lambda c: c["gap"], default=None)
    behind = min((c for c in cars if c["gap"] >= lost), key=lambda c: c["gap"], default=None)
    return {"place": pos, "ahead": ahead and (ahead["n"], lost - ahead["gap"]),
            "behind": behind and (behind["n"], behind["gap"] - lost)}

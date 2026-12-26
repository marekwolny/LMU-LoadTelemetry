"""Obroty, przy ktorych warto wrzucic wyzszy bieg, dla kazdego auta w LMU.

Zrodla, od najwazniejszego:
  fastest    tak zmieniaja najszybsi kierowcy w powtorkach gry (lmu_shift_replays.py),
  published  tabela GT3, ktora zmierzyl Blamant (MIT, patrz THIRD_PARTY_NOTICES.md),
  own        policzone z Twoich nagran (shift_points.json w folderze danych),
  measured   policzone ta sama metoda z nagran autora programu,
  limiter    brak danych: tuz przed odcieciem podanym przez gre - tylko oszacowanie.

Metoda pomiaru: na pelnym gazie i na wprost przyspieszenie auta to
    a = r(bieg) * T(obroty) - C * v^2 - opor toczenia,      r = obroty / predkosc.
Krzywa T (ciag silnika) jest wspolna dla biegow, wiec dopasowujemy ja do wszystkich probek naraz.
Bieg zmienia sie tam, gdzie r1 * T(obroty) spada ponizej r2 * T(obroty po zmianie).

    python lmu_shift.py records --out shift_points.json
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import statistics
import sys
from pathlib import Path

import lmu_paths

OWN = lmu_paths.DATA / "shift_points.json"
OWN_FASTEST = lmu_paths.DATA / "shift_fastest.json"
BIN = 100                   # obr/min na jeden punkt krzywej silnika
ROLL = 0.15                 # opor toczenia [m/s2]
MARGIN = 50                 # tyle przed odcieciem, gdy silnik ciagnie do konca
MIN_BIN = 12                # probek w przedziale obrotow
SAME_ENGINE = 200           # rozne odciecie = gra zmienila silnik (BoP, aktualizacja): liczy sie nowsze nagranie
MIN_SAMPLES = 400

GT3, HYPER = ("GT3", "LMGT3"), ("Hyper", "HYPER")
LE_MANS = ("le mans", "lemans", "sarthe")

# (klasy, id, slowa w nazwie auta lub zespolu); kolejnosc ma znaczenie: pierwszy pasujacy wygrywa
CARS = [
    (GT3, "lamborghini-huracan-gt3", ("lamborghini", "lambo", "huracan", "iron lynx 2024", "iron dames 2024")),
    (GT3, "ferrari-296-gt3", ("af cors", "spirit of race", "kessel", "gr racing", "ferrari", "296gt3", "jmw",
                              "tempesta")),
    (GT3, "aston-vantage-gt3", ("heart of racing", "station", "aston", "racing spirit of l", "amr gt3")),
    (GT3, "bmw-m4-gt3", ("wrt", "bmw")),
    (GT3, "mclaren-720s-gt3", ("united autosports", "garage 59", "inception", "mclaren", "logitech g")),
    (GT3, "porsche-911-gt3", ("iron dames", "high class", "manthey", "porsche", "911gt3r")),
    (GT3, "ford-mustang-gt3", ("ford", "mustang")),
    (GT3, "lexus-rcf-gt3", ("akkodis", "lexus")),
    (GT3, "corvette-z06-gt3", ("tf sport", "corvette", "z06", "by tf", "awa racing", "13 autosport")),
    (GT3, "mercedes-amg-gt3", ("mercedes", "iron lynx")),
    (HYPER, "ferrari-499p", ("ferrari", "af corse", "499p")),
    (HYPER, "toyota-gr010", ("toyota", "gr010")),
    (HYPER, "lamborghini-sc63", ("lamborghini", "iron lynx", "sc63")),
    (HYPER, "cadillac-v-series-r", ("cadillac", "whelen", "wayne taylor", "action express", "vlmdh")),
    (HYPER, "bmw-m-hybrid-v8", ("bmw", "wrt")),
    (HYPER, "peugeot-9x8", ("peugeot", "9x8")),
    (HYPER, "alpine-a424", ("alpine", "a424")),
    (HYPER, "genesis-gmr-001", ("genesis", "gmr")),
    (HYPER, "aston-valkyrie", ("aston", "valkyrie", "heart of racing")),
    (HYPER, "porsche-963", ("porsche", "963", "proton", "jota")),
    (("GTE",), "aston-vantage-gte", ("aston", "vantage", "by tf", "tf sport", "station", "heart of racing", "gmb",
                                     "amv", "northwest")),
    (("GTE",), "corvette-c8r-gte", ("corvette", "c8r")),
    (("GTE",), "ferrari-488-gte", ("ferrari", "488", "af corse", "kessel", "walkenhorst", "jmw")),
    (("GTE",), "porsche-911-gte", ("porsche", "911", "project 1", "proton", "iron dames", "iron lynx", "gr racing")),
    (("LMP2",), "oreca-07-wec", ("",)),
    (("LMP2_ELMS",), "oreca-07-elms", ("",)),
    (("LMP3",), "adess-ad25", ("adess",)),
    (("LMP3",), "duqueine-d09", ("duqueine", "d09", "wtm", "r-ace")),
    (("LMP3",), "ligier-js-p325", ("ligier", "js p3", "inter europol", "eurointernational", "virage", "clx",
                                   "racing spirit of l", "ultimate", "m racing", "rinaldi", "rlr")),
    (("LMP3",), "ginetta-g61", ("ginetta", "g61", "dkr")),
]

# Blamant: https://www.youtube.com/watch?v=9aLDwIj8SJg, za https://github.com/MegaSzczur/lmu-shift-beep (MIT)
PUBLISHED = {                       # (zwykle przelozenia, przelozenia Le Mans)
    "ferrari-296-gt3": (7300, 7300), "aston-vantage-gt3": (6950, 6950), "bmw-m4-gt3": (6950, 6850),
    "mclaren-720s-gt3": (7600, 7700), "porsche-911-gt3": (8800, 8900), "ford-mustang-gt3": (7950, 7850),
    "lexus-rcf-gt3": (6950, 7150), "mercedes-amg-gt3": (7000, 7100), "lamborghini-huracan-gt3": (8200, 8100),
    "corvette-z06-gt3": (7600, 7700),
}
MEASURED = {                        # grudzien 2026, measure() na nagraniach autora
    "bmw-m-hybrid-v8": {"gears": {5: 7990, 6: 7990}, "recordings": 3},
    "cadillac-v-series-r": {"gears": {5: 8670, 6: 8670}, "recordings": 1},
    "genesis-gmr-001": {"gears": {6: 8150}, "recordings": 3},
    "ginetta-g61": {"gears": {4: 6840, 5: 6840}, "recordings": 3},
    "lamborghini-sc63": {"gears": {5: 7660, 6: 7660}, "recordings": 1},
    "oreca-07-elms": {"gears": {5: 8650}, "recordings": 3},
    "oreca-07-wec": {"gears": {3: 7930, 4: 7930}, "recordings": 2},
    "peugeot-9x8": {"gears": {5: 8190, 6: 8190}, "recordings": 3},
    "porsche-963": {"gears": {5: 8060, 6: 8040}, "recordings": 1},
    "toyota-gr010": {"gears": {4: 8160, 5: 8130, 6: 8100}, "recordings": 5},
}


FASTEST = {                         # grudzien 2026, 337 powtorek: mediana najszybszych kierowcow w danym aucie
    "adess-ad25": {"gears": {1: 6920, 2: 6840, 3: 6820, 4: 6760, 5: 6700}, "drivers": 48},
    "alpine-a424": {"gears": {2: 8530, 3: 8680, 4: 8670, 5: 8710, 6: 8620}, "drivers": 8},
    "aston-valkyrie": {"gears": {2: 8420, 3: 8360, 4: 8350, 5: 8330, 6: 8100}, "drivers": 8},
    "aston-vantage-gt3": {"gears": {1: 7030, 2: 7040, 3: 7070, 4: 7040, 5: 7000}, "drivers": 62},
    "aston-vantage-gte": {"gears": {1: 7040, 2: 7040, 3: 6980, 4: 6950, 5: 6860}, "drivers": 44},
    "bmw-m-hybrid-v8": {"gears": {1: 8060, 2: 8020, 3: 7980, 4: 7920, 5: 7940, 6: 7880}, "drivers": 46},
    "bmw-m4-gt3": {"gears": {1: 7210, 2: 7190, 3: 7170, 4: 7150, 5: 6960}, "drivers": 300},
    "cadillac-v-series-r": {"gears": {1: 8970, 2: 8700, 3: 8760, 4: 8680, 5: 8660, 6: 8590}, "drivers": 25},
    "corvette-c8r-gte": {"gears": {1: 7160, 2: 7190, 3: 7150, 4: 7130, 5: 6980}, "drivers": 27},
    "corvette-z06-gt3": {"gears": {1: 7840, 2: 7790, 3: 7770, 4: 7730, 5: 7680}, "drivers": 64},
    "duqueine-d09": {"gears": {1: 6940, 2: 6900, 3: 6850, 4: 6830, 5: 6800}, "drivers": 104},
    "ferrari-296-gt3": {"gears": {1: 7570, 2: 7520, 3: 7480, 4: 7460, 5: 7390}, "drivers": 164},
    "ferrari-488-gte": {"gears": {1: 7100, 2: 7110, 3: 7120, 4: 7060, 5: 6800}, "drivers": 44},
    "ferrari-499p": {"gears": {1: 8100, 2: 7850, 3: 7870, 4: 7840, 5: 7840, 6: 7650}, "drivers": 42},
    "ford-mustang-gt3": {"gears": {1: 7980, 2: 7950, 3: 7920, 4: 7920, 5: 7870}, "drivers": 90},
    "genesis-gmr-001": {"gears": {1: 8350, 2: 8270, 3: 8240, 4: 8220, 5: 8180, 6: 8070}, "drivers": 45},
    "ginetta-g61": {"gears": {1: 6940, 2: 6870, 3: 6850, 4: 6820, 5: 6740}, "drivers": 126},
    "lamborghini-huracan-gt3": {"gears": {1: 8120, 2: 8200, 3: 8230, 4: 8220, 5: 8130}, "drivers": 42},
    "lamborghini-sc63": {"gears": {2: 7920, 3: 7960, 4: 7980, 5: 7970, 6: 7930}, "drivers": 12},
    "lexus-rcf-gt3": {"gears": {1: 6990, 2: 6970, 3: 7000, 4: 6980, 5: 6910}, "drivers": 144},
    "ligier-js-p325": {"gears": {1: 6950, 2: 6940, 3: 6890, 4: 6850, 5: 6780}, "drivers": 62},
    "mclaren-720s-gt3": {"gears": {1: 7680, 2: 7630, 3: 7620, 4: 7590, 5: 7540}, "drivers": 125},
    "mercedes-amg-gt3": {"gears": {1: 7420, 2: 7350, 3: 7320, 4: 7280, 5: 7050}, "drivers": 93},
    "oreca-07-elms": {"gears": {1: 8610, 2: 8570, 3: 8590, 4: 8580, 5: 8570}, "drivers": 579},
    "oreca-07-wec": {"gears": {1: 7960, 2: 7930, 3: 7930, 4: 7910, 5: 7900}, "drivers": 142},
    "peugeot-9x8": {"gears": {1: 8540, 2: 8480, 3: 8390, 4: 8380, 5: 8290, 6: 8190}, "drivers": 44},
    "porsche-911-gt3": {"gears": {1: 9030, 2: 8990, 3: 9010, 4: 8940, 5: 8860}, "drivers": 286},
    "porsche-911-gte": {"gears": {1: 9040, 2: 9080, 3: 9020, 4: 9040, 5: 8940}, "drivers": 49},
    "porsche-963": {"gears": {1: 8200, 2: 8180, 3: 8130, 4: 8080, 5: 8040, 6: 7900}, "drivers": 27},
    "toyota-gr010": {"gears": {1: 8110, 2: 8210, 3: 8110, 4: 8100, 5: 8080, 6: 7940}, "drivers": 20},
}


def identify(cls: str, vehicle: str, model: str = "", max_rpm: float = 0.0) -> str | None:
    """Id auta z klasy i nazwy (gra podaje nazwe zespolu, czasem tez model)."""
    text = f"{vehicle} {model}".lower()
    if cls in GT3 and "proton" in text and not any(w in text for w in ("ford", "mustang", "porsche")):
        # Proton jezdzi dwoma autami: Porsche kreci sie powyzej 9000 obr/min
        return None if max_rpm <= 0 else "porsche-911-gt3" if max_rpm >= 9000 else "ford-mustang-gt3"
    for classes, car, words in CARS:
        if cls in classes and any(w in text for w in words):
            return car
    return None


def _load(path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def load_own(path: Path | None = None, fastest: Path | None = None) -> dict:
    """Policzone na tym komputerze: z nagran i z powtorek. Powtorki licza sie, gdy jest w nich wiecej
    szybkich kierowcow niz w tabeli FASTEST (Alpine i Valkyrie maja tam tylko po 8)."""
    own = {car: e for car, e in _load(path or OWN).items() if e.get("gears")}
    for car, e in _load(fastest or OWN_FASTEST).items():
        if e.get("gears") and e.get("drivers", 0) >= FASTEST.get(car, {}).get("drivers", 10):
            own[car] = {**e, "source": "fastest"}
    return own


def points(car: str | None, track: str, max_rpm: float, own: dict | None = None) -> dict | None:
    """{"gears": {bieg: obr/min}, "any": dla pozostalych biegow, "source"} albo None."""
    mine = (own or {}).get(car) if car else None
    if mine and mine.get("source") != "fastest" and (car in FASTEST or car in PUBLISHED):
        mine = None
    if not mine and car not in FASTEST and car in PUBLISHED:
        rpm = PUBLISHED[car][any(w in (track or "").lower() for w in LE_MANS)]
        return {"gears": {}, "any": rpm, "source": "published"}
    for e, source in ((mine, (mine or {}).get("source", "own")), (FASTEST.get(car), "fastest"),
                      (MEASURED.get(car), "measured")):
        if e:
            gears = {int(k): v for k, v in e["gears"].items()}
            return {"gears": gears, "any": int(statistics.median(gears.values())), "source": source}
    if max_rpm > 1000:
        return {"gears": {}, "any": round(max_rpm * 0.985, -1), "source": "limiter"}
    return None


# ------------------------------------------------------------------ pomiar z nagran
def samples(path: Path):
    """Probki pelnego gazu na wprost: (bieg, obroty, predkosc, przyspieszenie)."""
    out, seg = [], []

    def close():
        if len(seg) > 20:
            t = [s[0] for s in seg]
            n, i, j = len(seg), 0, 0
            nxt = t[0] + 0.25                       # poczatek: gaz i sprzeglo jeszcze sie ustalaja
            for m in range(n):
                if t[m] < nxt:
                    continue
                if t[m] > t[-1] - 0.2:
                    break
                while t[i] < t[m] - 0.12:
                    i += 1
                while j < n - 1 and t[j] < t[m] + 0.12:
                    j += 1
                a = (seg[j][1] - seg[i][1]) / (t[j] - t[i])
                if -2 < a < 15:
                    out.append((seg[m][3], seg[m][2], seg[m][1], a))
                nxt = t[m] + 0.08
        seg.clear()

    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        r = csv.reader(f)
        head = next(r, [])
        try:
            ix = [head.index(k) for k in ("car_et", "speed", "rpm", "gear", "throttle", "brake", "ax", "tc_active")]
        except ValueError:
            return out
        try:
            for row in r:
                try:
                    t, v, rpm, g, thr, brk, ax, tc = (float(row[i] or 0) for i in ix)
                except (ValueError, IndexError):
                    close()
                    continue
                if thr < 0.99 or brk > 0.01 or g < 1 or v < 15 or tc or abs(ax) > 3 or rpm < 3000 \
                        or (seg and (g != seg[-1][3] or not 0 < t - seg[-1][0] < 0.2)):
                    close()
                    if thr < 0.99 or g < 1:
                        continue
                seg.append((t, v, rpm, g))
        except (EOFError, OSError, csv.Error):      # nagranie uciete w polowie
            pass
        close()
    return out


def _solve(A, b):
    """Eliminacja Gaussa z wyborem elementu (uklad do ~100 niewiadomych)."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda i: abs(M[i][c]))
        if abs(M[p][c]) < 1e-12:
            return None
        M[c], M[p] = M[p], M[c]
        for i in range(c + 1, n):
            k = M[i][c] / M[c][c]
            if k:
                M[i] = [x - k * y for x, y in zip(M[i], M[c])]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (M[i][n] - sum(M[i][j] * x[j] for j in range(i + 1, n))) / M[i][i]
    return x


def _top(rpms):
    rpms = sorted(rpms)
    return rpms[int(len(rpms) * 0.995)]


def fit(recordings: list[list[tuple]]) -> dict | None:
    """Probki z nagran jednego auta (od najnowszego) -> obroty zmiany dla kazdego biegu."""
    data, steps, newest = [], {}, None
    for rec in recordings:
        by = {}
        for g, rpm, v, _a in rec:
            by.setdefault(int(g), []).append(rpm / v)
        ratio = {g: statistics.median(q) for g, q in by.items() if len(q) >= 15}
        good = [(rpm, v, a, ratio[int(g)]) for g, rpm, v, a in rec
                if int(g) in ratio and abs(rpm / v / ratio[int(g)] - 1) < 0.02]
        if len(good) < 60:
            continue
        top = _top([rpm for rpm, *_ in good])
        newest = newest or top
        if abs(top - newest) > SAME_ENGINE:
            continue
        for g in ratio:
            if g + 1 in ratio:
                steps.setdefault(g, []).append((ratio[g + 1] / ratio[g], len(good)))
        data.append(good)
    total = sum(map(len, data))
    if total < MIN_SAMPLES or not steps:
        return None
    count = {}
    for rec in data:
        for rpm, *_ in rec:
            count[int(rpm // BIN)] = count.get(int(rpm // BIN), 0) + 1
    used = sorted(b for b, n in count.items() if n >= MIN_BIN)
    # tylko ciagly zakres przy gornych obrotach
    lo = hi = used[-1] if used else 0
    while lo - 1 in count and count[lo - 1] >= MIN_BIN:
        lo -= 1
    if hi - lo < 5:
        return None
    n = hi - lo + 1
    size = n + len(data)                            # krzywa silnika + opor powietrza w kazdym nagraniu
    coef, scale = None, 0.3
    for _ in range(4):
        A = [[0.0] * size for _ in range(size)]
        b = [0.0] * size
        for k, rec in enumerate(data):
            c = n + k
            for rpm, v, a, q in rec:
                x = rpm / BIN - 0.5 - lo            # miedzy srodkami dwoch sasiednich przedzialow
                i = min(max(int(math.floor(x)), 0), n - 2)
                f = min(max(x - i, 0.0), 1.0)
                if rpm < lo * BIN or rpm >= (hi + 1) * BIN:
                    continue
                h0, h1, hv, y, w = q * (1 - f) / 100, q * f / 100, -v * v / 1000, a + ROLL, 1.0
                if coef:
                    e = abs(h0 * coef[i] + h1 * coef[i + 1] + hv * coef[c] - y)
                    w = 1.0 if e < scale else scale / e
                for p, hp in ((i, h0), (i + 1, h1), (c, hv)):
                    b[p] += w * hp * y
                    for s, hs in ((i, h0), (i + 1, h1), (c, hv)):
                        A[p][s] += w * hp * hs
        smooth = 0.02 * total / n
        for i in range(1, n - 1):                   # krzywa bez zebow
            for p, x in ((i - 1, 1), (i, -2), (i + 1, 1)):
                for s, y in ((i - 1, 1), (i, -2), (i + 1, 1)):
                    A[p][s] += smooth * x * y
        for i in range(size):
            A[i][i] += 1e-6 * total
        coef = _solve(A, b)
        if coef is None:
            return None
    T = coef[:n]
    if min(coef[n:]) <= 0 or min(T) <= 0:           # opor <= 0: za malo roznych predkosci, wynik bez sensu
        return None

    def pull(rpm):
        x = min(max(rpm / BIN - 0.5 - lo, 0.0), n - 1.0)
        i = min(int(x), n - 2)
        return T[i] + (T[i + 1] - T[i]) * (x - i)

    top = _top([rpm for rec in data for rpm, *_ in rec])
    end = min(top, hi * BIN + BIN // 2)             # dalej krzywej juz nie znamy
    gears, limited = {}, []
    for g, st in sorted(steps.items()):
        step = statistics.median(s for s, _ in st)
        start = math.ceil((lo * BIN + BIN // 2) / step)     # po zmianie obroty tez musza byc na krzywej
        cross = next((rpm for rpm in range(start, int(end), 10) if pull(rpm) <= pull(rpm * step) * step), None)
        if cross is not None and cross <= start:
            continue                                # przeciecie lezy nizej, niz siegaja nagrania
        if cross is None:
            if start > end - 2 * BIN or end < top - BIN:
                continue
            limited.append(g)
            cross = top - MARGIN
        gears[g] = int(round(min(cross, top - MARGIN), -1))
    if not gears:
        return None
    return {"gears": gears, "top": int(round(top, -1)), "limiter": limited, "samples": total,
            "recordings": len(data), "curve": {str((lo + i) * BIN + BIN // 2): round(t, 4) for i, t in enumerate(T)}}


def measure(records: Path, log=print, newest: int = 25) -> dict:
    """Wszystkie auta, ktorymi jezdzil gracz: id -> wynik fit()."""
    todo = {}
    for p in sorted(Path(records).glob("*.metadata.json"), reverse=True):
        chassis = p.with_name(p.name.replace(".metadata.json", ".chassis.csv.gz"))
        try:
            me = next(v for v in json.loads(p.read_text(encoding="utf-8")).get("vehicles", []) if v.get("is_player"))
        except (OSError, ValueError, StopIteration):
            continue
        car = identify(me.get("class") or "", me.get("vehicle") or "")
        if car and chassis.exists() and len(todo.setdefault(car, [])) < newest:
            todo[car].append(chassis)
    out = {}
    for n, (car, files) in enumerate(sorted(todo.items()), 1):
        r = fit([samples(f) for f in files])
        log(f"[SHIFT] {n}/{len(todo)} {car}: "
            + (f"{r['gears']} ({r['recordings']} recordings)" if r else "not enough full-throttle driving"))
        if r:
            out[car] = r
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Best upshift rpm from your recordings")
    ap.add_argument("records", nargs="?", default=str(lmu_paths.DATA / "records"))
    ap.add_argument("--out", default=str(OWN))
    a = ap.parse_args(argv)
    found = measure(Path(a.records), log=lambda s: print(s, flush=True))
    if not found:
        print("[SHIFT] no usable recordings")
        return 1
    merged = {**_load(a.out), **found}
    Path(a.out).write_text(json.dumps(merged, indent=1), encoding="utf-8")
    print(f"[OK] {len(found)} cars -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Przy jakich obrotach najszybsi kierowcy wrzucaja wyzszy bieg: z powtorek gry (UserData/Replays/*.Vcr).

Powtorka ma dla kazdego auta 50 zapisow na sekunde, a w nich bieg, obroty i gaz. Plik wynikow tej samej sesji
(UserData/Log/Results/*.xml) mowi, kto jakim autem jechal i ile trwalo kazde okrazenie. Oba pliki tylko czytamy.

Liczy sie zmiana biegu na pelnym gazie, na dobrym okrazeniu (do 2% od najlepszego danego kierowcy), bez pomocy
automatycznej skrzyni. Najszybsi to w kazdej sesji kierowcy do 1% od najlepszego czasu w takim samym aucie.

Format pliku .Vcr:
  "IRSR" na 45. bajcie, polozenie stopki (u32) na 53., ramki od 61.; w stopce lista kierowcow
  ramka      czas f32, liczba zdarzen u16, zdarzenia
  zdarzenie  u32 (bity 0-7 auto, 8-16 rozmiar, 17-22 typ), potem rozmiar + 1 bajtow
  auto       typ 7-16 i rozmiar 65: bieg = typ - 8; u32 na 9. bajcie zdarzenia: bity 11-16 gaz, 17 boksy, 18-31 obroty

    python lmu_shift_replays.py [folder Replays] [--results folder] [--out shift_fastest.json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import struct
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import lmu_paths
import lmu_setup
import lmu_shift

CACHE = lmu_paths.DATA / "cache" / "shift_replays.json"
VERSION = 1                 # zmiana sposobu liczenia: stare wyniki z CACHE sa niewazne
RPM = 1.36416               # obroty na jednostke zapisu
CARS = 104                  # numery aut 0-103, 104 to samochod bezpieczenstwa
GAP = 0.4                   # najdluzsza przerwa na luzie miedzy biegami [s]
FULL = 0.3                  # tyle pelnego gazu przed zmiana [s]
GOOD_LAP, FAST = 1.02, 1.01
MIN_DRIVER, MIN_DRIVERS = 4, 3      # zmian danego biegu u kierowcy, kierowcow na auto


def shifts(path) -> tuple[dict, bytes]:
    """(auto -> [(czas, bieg, obroty)] zmian w gore na pelnym gazie, stopka pliku)."""
    d = Path(path).read_bytes()
    if len(d) < 200 or d[45:49] != b"IRSR":
        raise ValueError("not an LMU replay")
    u32, frame = struct.Struct("<I").unpack_from, struct.Struct("<fH").unpack_from
    foot = u32(d, 53)[0]
    if not 61 < foot <= len(d):
        raise ValueError("unfinished replay")
    out = {}
    gear, prev, last_rpm = [0] * CARS, [0] * CARS, [0] * CARS
    full = [None] * CARS            # od kiedy pelny gaz na tym biegu
    wait = [None] * CARS            # (czas, bieg, obroty): bieg wlasnie wypiety
    pos, last = 61, -1.0
    try:
        while pos + 6 <= foot:
            t, n = frame(d, pos)
            pos += 6
            new = t > last          # gra miejscami powtarza ramki
            if new:
                last = t
            for _ in range(n):
                h = u32(d, pos)[0]
                size = h >> 8 & 511
                if size == 65 and new:
                    g, c = (h >> 17 & 63) - 8, h & 255
                    if -1 <= g <= 8 and c < CARS:
                        a = u32(d, pos + 9)[0]
                        rpm = a >> 18
                        was = gear[c]
                        if g != was:
                            if was > 0 and full[c] is not None and t - full[c] >= FULL:
                                wait[c] = (t, was, max(last_rpm[c], prev[c]))
                            w = wait[c]
                            if g > 0:
                                if w and g == w[1] + 1 and t - w[0] <= GAP:
                                    out.setdefault(c, []).append((round(w[0], 2), w[1], round(w[2] * RPM)))
                                wait[c] = None
                            gear[c], full[c] = g, None
                        if a >> 11 & 63 < 62 or a >> 17 & 1:        # gaz ponizej 98% albo boksy
                            full[c] = None
                        elif full[c] is None:
                            full[c] = t
                        prev[c], last_rpm[c] = last_rpm[c], rpm
                pos += size + 5
    except struct.error:
        raise ValueError("damaged replay") from None
    if pos != foot:
        raise ValueError("unknown replay version")
    return out, d[foot:]


def slots(footer: bytes, names) -> dict:
    """Kierowca -> numer auta. Wpis na liscie: numer auta, dlugosc nazwy, nazwa."""
    out = {}
    for name in names:
        raw = name.encode("utf-8")
        i = footer.find(bytes([len(raw)]) + raw) if 0 < len(raw) < 128 else -1
        if i > 0 and footer[i - 1] < CARS:
            out[name] = footer[i - 1]
    return out if len(set(out.values())) == len(out) else {}


def drivers(xml: Path) -> list[dict]:
    """Kierowcy z pliku wynikow: auto, najlepszy czas i dobre okrazenia [(od, do)]."""
    out = []
    for drv in ET.parse(xml).getroot().iter("Driver"):
        laps = []
        for lap in drv.findall("Lap"):
            try:
                laps.append((float(lap.get("et")), float((lap.text or "").strip())))
            except (TypeError, ValueError):         # "--.---" = okrazenie bez czasu
                pass
        aids = " ".join(a.text or "" for a in drv.findall("ControlAndAids"))
        if not laps or "AutoShift" in aids or "PlayerControl" not in aids:
            continue
        best = min(t for _et, t in laps)
        out.append({"name": (drv.findtext("Name") or "").strip(), "best": best,
                    "car": lmu_shift.identify(drv.findtext("CarClass") or "", "", drv.findtext("CarType") or ""),
                    "laps": [(et, et + t) for et, t in laps if t <= best * GOOD_LAP]})
    return [d for d in out if d["name"] and d["car"]]


def _letter(stem: str) -> str:
    """P, Q, R, W albo T: 'Fuji Speedway Q1 3' (powtorka) i '2026_12_26_21_04_13-94Q1' (wyniki)."""
    m = re.search(r"([PQRWT])\d*(?: \d+)?$", stem)
    return m[1] if m else ""


def read(path, results) -> list[dict]:
    """Jeden plik: [{"car", "best", "gears": {bieg: [ile zmian, mediana obrotow]}}] bez nazwisk."""
    path = Path(path)
    ups, footer = shifts(path)
    end, best = path.stat().st_mtime, []
    for xml in results:
        try:                                        # gra zapisuje oba pliki po sesji
            if abs(xml.stat().st_mtime - end) > 120 or _letter(xml.stem) != _letter(path.stem):
                continue
            found = drivers(xml)
        except (OSError, ET.ParseError):
            continue
        at = slots(footer, [d["name"] for d in found])
        if len(at) > len(best):
            best = [{**d, "slot": at[d["name"]]} for d in found if d["name"] in at]
    out = []
    for d in best:
        by = {}
        for t, g, rpm in ups.get(d["slot"], []):
            if any(a < t < b for a, b in d["laps"]):
                by.setdefault(g, []).append(rpm)
        out.append({"car": d["car"], "best": d["best"],
                    "gears": {str(g): [len(v), round(statistics.median(v))] for g, v in by.items()}})
    return out


def _read(job):
    try:
        return read(*job), None
    except (OSError, ValueError, MemoryError) as e:
        return [], str(e)


def track_of(name: str) -> str:
    return re.sub(r" [PQRWT]\d* \d+$", "", Path(name).stem)


def fastest(files: dict) -> dict:
    """{plik: kierowcy} -> auto -> {"gears", "drivers", "sessions"} z najszybszych kierowcow kazdej sesji."""
    top = {}
    for found in files.values():
        by = {}
        for d in found:
            by.setdefault(d["car"], []).append(d)
        for car, ds in by.items():
            lead = min(d["best"] for d in ds)
            top.setdefault(car, []).append([d for d in ds if d["best"] <= lead * FAST])
    out = {}
    for car, groups in sorted(top.items()):
        gears = {}
        for g in range(1, 8):
            v = [d["gears"][str(g)][1] for ds in groups for d in ds if d["gears"].get(str(g), [0])[0] >= MIN_DRIVER]
            if len(v) >= MIN_DRIVERS:
                gears[str(g)] = int(round(statistics.median(v), -1))
        if gears:
            out[car] = {"gears": gears, "drivers": sum(map(len, groups)), "sessions": len(groups)}
    return out


def collect(replays: Path, results: Path, cache: Path | None = None, log=print, workers: int = 2) -> dict:
    """Wszystkie powtorki -> {plik: kierowcy}; raz przeczytany plik zostaje w cache."""
    cache = cache or CACHE
    try:
        d = json.loads(Path(cache).read_text(encoding="utf-8"))
        old = d["files"] if d.get("version") == VERSION else {}
    except (OSError, ValueError, KeyError, AttributeError):
        old = {}
    xmls = [(x, x.stat().st_mtime) for x in sorted(Path(results).glob("*.xml"))]
    out, todo = dict(old), []           # gra kasuje stare powtorki: ich wyniki zostaja
    for p in sorted(Path(replays).glob("*.Vcr")):
        st = p.stat()
        key = f"{p.name}|{st.st_size}|{int(st.st_mtime)}"
        if key not in old:
            todo.append((key, p, [x for x, at in xmls if abs(at - st.st_mtime) <= 120]))

    def save():
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": VERSION, "files": out}), encoding="utf-8")
        os.replace(tmp, cache)

    with ProcessPoolExecutor(workers) as pool:
        for n, ((key, p, _x), (found, err)) in enumerate(zip(todo, pool.map(_read, [j[1:] for j in todo])), 1):
            out[key] = found
            log(f"[SHIFT] {n}/{len(todo)} {p.name}: " + (err or f"{len(found)} drivers"))
            if n % 10 == 0:
                save()
    if todo:
        save()
    return out


def folders() -> tuple[Path, Path] | None:
    d = lmu_setup.player_dir()
    return (d.parent / "Replays", d.parent / "Log" / "Results") if d else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Upshift rpm of the fastest drivers in the game replays")
    ap.add_argument("replays", nargs="?")
    ap.add_argument("--results")
    ap.add_argument("--cache", default=str(CACHE))
    ap.add_argument("--out", default=str(lmu_shift.OWN_FASTEST))
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args(argv)
    game = folders()
    if not (a.replays and a.results) and not game:
        print("[SHIFT] no replays folder")
        return 1
    found = fastest(collect(Path(a.replays or game[0]), Path(a.results or game[1]), Path(a.cache),
                            log=lambda s: print(s, flush=True), workers=a.workers))
    if not found:
        print("[SHIFT] no usable replays")
        return 1
    Path(a.out).write_text(json.dumps(found, indent=1), encoding="utf-8")
    print(f"[OK] {len(found)} cars -> {a.out}")
    return 0


if __name__ == "__main__":
    import lmu_shift_replays        # procesy pomocnicze musza znalezc _read() w module, a nie w __main__
    sys.exit(lmu_shift_replays.main())

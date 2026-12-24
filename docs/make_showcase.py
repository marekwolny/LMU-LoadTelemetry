"""Syntetyczne sesje do zrzutow ekranu (README i strona projektu). To NIE sa prawdziwe dane.

    python docs/make_showcase.py --out records

Tor to zamknieta krzywa, a predkosc wynika z jej krzywizny i przyczepnosci auta, wiec punkty hamowania,
gaz i linia jazdy pasuja do zakretow. Trzy klasy, zmyslone nazwiska, gracz = "Demo Driver".
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from record import CHASSIS_FIELDS, FIELDS, WEATHER_FIELDS, WHEELS       # noqa: E402

ME = "Demo Driver"
TRACKS = {
    "Demo Raceway": [
        (0, 0), (420, -20), (820, -10), (930, 70), (860, 170), (900, 290), (1080, 330), (1130, 450), (1010, 540),
        (760, 520), (640, 430), (500, 450), (460, 590), (300, 660), (60, 610), (-60, 480), (90, 360), (130, 260),
        (-40, 210), (-230, 250), (-330, 130), (-240, 20)],
    "Demo Coast Ring": [
        (0, 0), (350, 30), (700, 0), (840, 110), (740, 230), (520, 230), (470, 340), (620, 440), (560, 560),
        (300, 540), (130, 420), (-60, 440), (-200, 330), (-130, 200), (-240, 90)],
}
# klasa: auto, przyczepnosc boczna i hamowanie [m/s2], przyspieszenie [m/s2], vmax [m/s], paliwo L/okr.
CLASSES = {
    "Hyper": ("Demo Prototype", 24.0, 23.0, 11.5, 88.0, 3.1),
    "LMP2 ELMS": ("Demo LMP2", 21.5, 20.0, 9.6, 82.0, 2.8),
    "LMGT3": ("Demo GT3", 16.5, 15.5, 7.4, 74.0, 2.6),
}
FIELD = [("L. Varga", "Hyper", 1.000), ("T. Okada", "Hyper", 0.996), ("M. Hale", "Hyper", 0.990),
         ("J. Ferrand", "LMP2 ELMS", 1.000), ("S. Lindqvist", "LMP2 ELMS", 0.997), (ME, "LMP2 ELMS", 0.991),
         ("P. Moreau", "LMP2 ELMS", 0.986),
         ("K. Brandt", "LMGT3", 1.000), ("R. Costa", "LMGT3", 0.995), ("E. Novak", "LMGT3", 0.989)]
DS = 2.0


def build_track(points):
    """Punkty co DS metrow: x, z, normalna i krzywizna (+ = w lewo na ekranie)."""
    raw = []
    n = len(points)
    for i in range(n):
        p0, p1, p2, p3 = (points[(i + k) % n] for k in (-1, 0, 1, 2))
        for s in range(60):
            t = s / 60
            raw.append(tuple(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t
                                    + (3 * b - a - 3 * c + d) * t ** 3) for a, b, c, d in zip(p0, p1, p2, p3)))
    raw.append(raw[0])
    pts, left = [], 0.0
    for (x0, z0), (x1, z1) in zip(raw, raw[1:]):
        seg = math.hypot(x1 - x0, z1 - z0)
        while left < seg:
            f = left / seg
            pts.append((x0 + (x1 - x0) * f, z0 + (z1 - z0) * f))
            left += DS
        left -= seg
    n = len(pts)
    head = [math.atan2(pts[(i + 3) % n][1] - pts[i - 3][1], pts[(i + 3) % n][0] - pts[i - 3][0]) for i in range(n)]
    turn = [math.remainder(head[(i + 4) % n] - head[i - 4], 2 * math.pi) / (8 * DS) for i in range(n)]
    curv = [sum(turn[(i + k) % n] for k in range(-6, 7)) / 13 for i in range(n)]
    return [(x, z, -math.sin(h), math.cos(h), k) for (x, z), h, k in zip(pts, head, curv)]


def corners(track):
    """Zakresy zakretow: (poczatek, koniec) indeksow o wyraznej krzywiznie."""
    out, i, n = [], 0, len(track)
    while i < n:
        if abs(track[i][4]) > 1 / 260:
            j = i
            while j < n and abs(track[j][4]) > 1 / 300 and track[j][4] * track[i][4] > 0:
                j += 1
            if (j - i) * DS > 40:
                out.append((i, j))
            i = j
        i += 1
    return out


def line(track, turns, wide):
    """Przesuniecie od srodka toru: zewnetrzna - szczyt - zewnetrzna, wygladzone."""
    n = len(track)
    lat = [0.0] * n
    for i, j in turns:
        side, mid, half = (1 if track[(i + j) // 2][4] > 0 else -1), (i + j) / 2, (j - i) / 2 + 45 / DS
        for k in range(int(mid - 2 * half), int(mid + 2 * half)):
            u = (k - mid) / half
            lat[k % n] += side * wide * (1.35 * math.exp(-(u * 1.9) ** 2) - 0.75 * math.exp(-((abs(u) - 1.15) * 2) ** 2))
    return [max(-5.2, min(5.2, sum(lat[(i + k) % n] for k in range(-8, 9)) / 17)) for i in range(n)]


def drive(track, turns, spec, skill, rnd, me, lap):
    """Jedno okrazenie: (droga, predkosc, gaz, hamulec, kierownica, boczne, ax, ay) co DS metrow."""
    _, ay, ab, aa, vmax, _ = spec
    n = len(track)
    ab *= 1 - (1 - skill) * 9            # slabszy kierowca hamuje lzej, czyli wczesniej
    grip = [skill * (1 - 0.0011 * lap)] * n
    for c, (i, j) in enumerate(turns):
        g = 1 + rnd.gauss(0, 0.006)
        if me:
            g *= {1: 0.955, 4: 0.95, 6: 1.02, 8: 0.965}.get(c, 1.0)
        for k in range(i - 25, j + 25):
            grip[k % n] *= g
    lat = line(track, turns, 3.1 * (0.86 if me else 1) + rnd.gauss(0, 0.12))
    lim = [min(vmax, grip[i] * math.sqrt(ay * 1.18 / max(abs(track[i][4]) * 0.86, 1e-5)))
           for i in range(n)]
    v = lim[:]

    def spare(i, u):
        return math.sqrt(max(0.05, 1 - min(1.0, (u / lim[i]) ** 4) * (lim[i] < vmax)))
    for i in range(2 * n - 1, -1, -1):
        a, b = i % n, (i + 1) % n
        v[a] = min(v[a], math.sqrt(v[b] ** 2 + 2 * ab * grip[a] * spare(b, v[b]) * DS))
    for i in range(2 * n):
        a, b = i % n, (i + 1) % n
        push = aa * (1 - (v[a] / (vmax * 1.03)) ** 2.2) * spare(a, v[a])
        v[b] = min(v[b], math.sqrt(v[a] ** 2 + 2 * max(0.2, push) * DS))
    out, thr, brk = [], 1.0, 0.0
    for i in range(n):
        ax = (v[(i + 1) % n] ** 2 - v[i] ** 2) / (2 * DS)
        want_b = min(1.0, max(0.0, -ax - 0.8) / (ab * 0.97))
        want_b *= min(1.0, 1.5 - 1.4 * min(1.0, (v[i] / lim[i]) ** 2) if lim[i] < vmax * 0.99 else 1.0)
        want_t = 0.0 if want_b > 0.03 or ax < -1.5 else 1.0 if v[i] > vmax * 0.985 else min(1.0, max(0.0, ax + 0.5) / (aa * (1 - (v[i] / (vmax * 1.03)) ** 2.2) * 0.93 + 0.4))
        if me and lap % 3 == 1:
            for c in (2, 8):
                if c < len(turns) and 6 < i - turns[c][1] < 14:
                    want_t *= 0.45
        thr += (want_t - thr) * 0.45
        brk += (want_b - brk) * 0.55
        out.append((i * DS, v[i], 1.0 if thr > 0.97 else max(0.0, thr), 0.0 if brk < 0.02 else brk,
                    max(-1.0, min(1.0, track[i][4] * 26)), lat[i], ax, v[i] ** 2 * track[i][4]))
    return out


def by_time(lap, hz, start):
    """Okrazenie probkowane po czasie, jak przy nagrywaniu."""
    out, t, nxt, dt = [], 0.0, 0.0, 1 / hz
    for a, b in zip(lap, lap[1:] + [(lap[-1][0] + DS, *lap[0][1:])]):
        step = 2 * DS / (a[1] + b[1])
        while nxt < t + step:
            f = (nxt - t) / step
            out.append((start + nxt, *(p + (q - p) * f for p, q in zip(a, b))))
            nxt += dt
        t += step
    return out, t


def session(out_dir, when, track_name, kind, field, laps, hz, warm, gain=0.0):
    rnd = random.Random(f"{track_name}{when}")
    track = build_track(TRACKS[track_name])
    turns, length = corners(track), len(track) * DS
    sid = {"practice": 1, "quali": 5, "race": 10}[kind]
    base = Path(out_dir, f"{when:%Y%m%d_%H%M%S}_{track_name.split(' (')[0].replace(' ', '')}_{kind}")
    wall = when.timestamp()
    veh = [{"id": i + 1, "driver": n, "vehicle": f"{CLASSES[c][0]} #{7 + 9 * i}", "class": c, "is_player": n == ME,
            "control": 0 if n == ME else 2} for i, (n, c, _) in enumerate(field)]
    meta = {"started_at": when.isoformat(timespec="seconds"), "track": track_name, "track_length_m": length,
            "session_id": sid, "session": kind, "game_phase": 5, "game_mode": 2, "player": ME,
            "server": "DEMO (synthetic data)", "vehicles": veh, "synthetic": True}
    Path(f"{base}.metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    mine, end = [], 0.0
    with gzip.open(f"{base}.csv.gz", "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(FIELDS)
        for slot, (name, cls, skill) in enumerate(field):
            spec, me = CLASSES[cls], name == ME
            start, done = 40.0 + 6 * slot, dict.fromkeys(("best", "last", "s1", "s2", "b1", "b2"), 0.0)
            for lap in range(laps):
                samples, total = by_time(drive(track, turns, spec, skill + (gain if me else 0), rnd, me, lap), hz, start)
                if me:
                    mine.append((lap, samples))
                cut = [next(s[0] for s in samples if s[1] >= length * f / 3) - start for f in (1, 2)]
                for et, d, v, thr, brk, steer, lat, ax, ay in samples:
                    x, z, nx, nz, _ = track[int(d / DS) % len(track)]
                    row = {"wall": wall + et, "session_et": et, "car_et": et, "track": track_name, "session_id": sid,
                           "phase": 5, "mode": 2, "slot": slot, "car_id": slot + 1, "driver": name,
                           "vehicle": veh[slot]["vehicle"], "car_class": cls, "place": slot + 1,
                           "control": 0 if me else 2, "is_player": int(me), "lap": lap, "lap_start_et": start,
                           "lap_dist": d, "path_lateral": lat, "track_edge": 6.5, "best_lap": done["best"],
                           "last_lap": done["last"], "best_sector1": done["b1"], "best_sector2": done["b2"],
                           "last_sector1": done["s1"], "last_sector2": done["s2"], "throttle": thr, "brake": brk,
                           "steering": steer, "gear": max(1, min(7, 1 + int(v * 3.6 / 42))),
                           "rpm": 5200 + (v * 3.6 % 42) * 75, "speed": v, "vel_z": -v, "x": x + nx * lat, "y": 0.0,
                           "z": z + nz * lat, "fuel": 62 - (lap + d / length) * spec[5], "in_pits": 0,
                           "sector": int(d / length * 3), "delta_best": 0.0, "virtual_energy": 0.0, "soc": 0.0,
                           "tc": 4, "abs": 3, "tc_active": 0, "abs_active": 0, "lap_invalid": 0}
                    w.writerow([f"{q:.4f}" if isinstance(q, float) else q for q in (row.get(k, "") for k in FIELDS)])
                start += total
                done.update(last=total, s1=cut[0], s2=cut[1])
                if lap and (not done["best"] or total < done["best"]):
                    done.update(best=total, b1=cut[0], b2=cut[1])
            # dwie probki nastepnego okrazenia, zeby gra "podala" czas ostatniego
            for k in range(3):
                row.update(session_et=start + k * 0.2, car_et=start + k * 0.2, wall=wall + start + k * 0.2, lap=laps,
                           lap_start_et=start, lap_dist=1.0 + k, last_lap=done["last"], best_lap=done["best"],
                           best_sector1=done["b1"], best_sector2=done["b2"], last_sector1=done["s1"],
                           last_sector2=done["s2"])
                w.writerow([f"{q:.4f}" if isinstance(q, float) else q for q in (row.get(c, "") for c in FIELDS)])
            end = max(end, start)
    sidecars(base, wall, mine, length, end, warm, rnd)
    print(f"{base.name}: {length:.0f} m, {len(turns)} corners, best of {ME}: {done['best']:.3f}" if field[-1][0] == ME
          else base.name)


def sidecars(base, wall, mine, length, end, warm, rnd):
    """Podwozie auta gracza (balans, opony, zuzycie) i pogoda."""
    wear = {"fl": 0.0125, "fr": 0.0092, "rl": 0.0105, "rr": 0.0084}
    with gzip.open(f"{base}.chassis.csv.gz", "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(CHASSIS_FIELDS)
        for lap, samples in mine:
            for et, d, v, thr, brk, steer, lat, ax, ay in samples:
                g = ay / 9.81
                aero = v * v * 1.55
                row = dict.fromkeys(CHASSIS_FIELDS, 0.0)
                row.update(wall=wall + et, session_et=et, car_et=et, lap=lap, lap_dist=d, speed=v, throttle=thr, brake=brk,
                           steering=steer, gear=max(1, min(7, 1 + int(v * 3.6 / 42))), rpm=5200 + (v * 3.6 % 42) * 75,
                           ax=ay, az=-ax, yaw=v and ay / v, vz=-v, rh_f=0.046 - aero * 1.6e-6, rh_r=0.058 - aero * 2.2e-6,
                           df_f=aero * 0.44, df_r=aero * 0.56, drag=aero * 0.3)
                # wejscie: lekka nadsterownosc przy hamowaniu; wyjscie: podsterownosc z gazem
                front = abs(g) * (1.9 + 0.55 * thr)
                rear = abs(g) * (1.75 + 0.75 * brk + 0.1 * thr)
                for i, wh in enumerate(WHEELS):
                    left, fr = i in (0, 2), i < 2
                    out = (g < 0) == left
                    side = 1 if g > 0 else -1
                    load = (2500 + aero * (0.22 if fr else 0.28)) * (1 + (0.16 if out else -0.16) * abs(g)
                                                                    + (0.10 if fr else -0.10) * -ax / 9.81)
                    warm_t = 84 + 7 * (1 - math.exp(-lap / 2)) + (3 if left else 0) + rnd.uniform(-0.4, 0.4)
                    row.update({f"{wh}_load": max(200.0, load), f"{wh}_grip": 0.96, f"{wh}_slip": side * (front if fr else rear),
                                f"{wh}_lat_f": side * load * 0.9, f"{wh}_defl": 0.02, f"{wh}_rh": row["rh_f" if fr else "rh_r"] - (0.004 if out else 0) * abs(g),
                                f"{wh}_t_in": warm_t + 5, f"{wh}_t_mid": warm_t + 1, f"{wh}_t_out": warm_t - 4,
                                f"{wh}_carcass": warm_t - 2, f"{wh}_press": 168.0 + i + lap * 0.5,
                                f"{wh}_brake_t": 320 + 260 * brk, f"{wh}_camber": -0.045 if fr else -0.028,
                                f"{wh}_wear": 1.0 - (lap + d / length) * wear[wh]})
                w.writerow([f"{q:.5f}" if isinstance(q, float) else q for q in row.values()])
    with open(f"{base}.weather.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(WEATHER_FIELDS)
        et = 0.0
        while et < end:
            w.writerow([wall + et, et, round(warm + 3 * et / end, 2), round(warm * 0.55 + 6, 1), 0.0, 0.0, 0.0, 0.0, 0.2, 2.0,
                        3, 50000 + round(et)])
            et += 5.0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Synthetic sessions for the README screenshots")
    ap.add_argument("--out", default="records")
    args = ap.parse_args(argv)
    Path(args.out).mkdir(parents=True, exist_ok=True)
    main_track, other = TRACKS
    day = datetime(2026, 12, 20, 18, 30)
    few = [f for f in FIELD if f[1] == "LMP2 ELMS"]
    session(args.out, day, main_track, "practice", few, 6, 20, 24, -0.012)
    session(args.out, day + timedelta(days=1), other, "quali", few, 5, 20, 21)
    session(args.out, day + timedelta(days=2, hours=1), main_track, "race", few, 9, 20, 27, -0.006)
    session(args.out, day + timedelta(days=3, hours=2), main_track, "quali", FIELD, 9, 30, 29)
    print("NOTE: synthetic data, not from LMU.")


if __name__ == "__main__":
    main()

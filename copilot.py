"""Brake co-pilot: spoken braking points from the fastest recorded lap on a track.

Before every braking zone it says where to brake, in brake-board terms:
    "brake 150"        - brake at the 150 m board
    "late 150"         - a little after the 150 board (e.g. 140 m)
    "early 150"        - a little before the 150 board (e.g. 160-170 m)
and gives a short beep exactly at the reference braking point.

Distances are measured from the braking point to the corner apex (slowest point)
of the reference lap. Real boards are measured to the corner, not the apex, so use
--offset to shift every number for a track if it does not match the boards you see.

Usage:
    python copilot.py --list-tracks
    python copilot.py --track "Paul Ricard - 1A" --zones        # show the callouts
    python copilot.py --track auto                              # live, follows LMU
    python copilot.py --track "Paul Ricard - 1A" --simulate     # preview without the game

Audio is rendered once with Windows System.Speech (offline) and played with winsound,
so callouts start without delay. A Polish voice is used when installed (pl-PL), otherwise
English.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import analyze
import track_analysis

BASE = Path(__file__).resolve().parent
AUDIO = BASE / "copilot_audio"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

STEP = 2.0            # m, reference grid
MIN_DROP_KMH = 15.0   # smaller slowdowns are not braking zones
DECEL_START = 5.5     # m/s^2, deceleration that counts as braking
BOARD = 50            # boards every 50 m
EXACT_TOL = 7         # within +/- 7 m of a board -> no "late"/"early"


# ------------------------------------------------------------------ reference lap
def _truthy(s) -> bool:
    return str(s).strip().lower() in ("1", "true", "yes")


def lap_samples(lap: dict, track_len: float = 0.0):
    """Samples of one lap: (dist, speed m/s, brake, throttle, et); None if the lap is invalid."""
    out = []
    with analyze.open_csv(lap["file"]) as fh:
        for row in csv.DictReader(fh):
            if (row.get("driver") or "") != lap["driver"]:
                continue
            if (row.get("car_id") or row.get("slot") or "") != lap["car_id"]:
                continue
            if int(analyze.fnum(row.get("lap"), 0) or 0) != lap["lap"]:
                continue
            st = analyze.fnum(row.get("lap_start_et"))
            if st is None or abs(st - lap["start"]) > 1e-3:
                continue
            if analyze.row_invalid(row, analyze.fnum(row.get("car_et")), lap["start"]):
                return None
            d = analyze.fnum(row.get("lap_dist"))
            v = analyze.fnum(row.get("speed"))
            et = analyze.fnum(row.get("car_et"), 0.0) or 0.0
            if d is None or v is None:
                continue
            # just after the line 5 Hz scoring still reports the end of the previous lap
            if track_len and et - lap["start"] < 3.0 and d > 0.5 * track_len:
                continue
            out.append((d, v, analyze.fnum(row.get("brake"), 0.0) or 0.0,
                        analyze.fnum(row.get("throttle"), 0.0) or 0.0,
                        analyze.fnum(row.get("car_et"), 0.0) or 0.0,
                        analyze.fnum(row.get("x"), 0.0) or 0.0,
                        analyze.fnum(row.get("z"), 0.0) or 0.0))
    return out


def scan_cached(track: str):
    """track_analysis.scan_track with a cache (the scan reads every recording of the track)."""
    AUDIO.mkdir(exist_ok=True)
    sig = _signature(track, "scan")
    cp = AUDIO / f"scan_{track_analysis.track_slug(track)}.json"
    try:
        c = json.loads(cp.read_text(encoding="utf-8"))
        if c.get("sig") == sig:
            return c["laps"], c["track_len"]
    except Exception:
        pass
    files = track_analysis.recording_files(track)
    if not files:
        raise RuntimeError(f"No recordings for track: {track}")
    laps, track_len = track_analysis.scan_track(track, files)
    cp.write_text(json.dumps({"sig": sig, "laps": laps, "track_len": track_len}), encoding="utf-8")
    return laps, track_len


def pick_reference(track: str, driver: str | None = None, log=print):
    """Fastest valid lap on the track (optionally of one driver)."""
    laps, track_len = scan_cached(track)
    if driver:
        low = driver.lower()
        laps = [l for l in laps if low in l["driver"].lower()]
    laps.sort(key=lambda l: l["duration"])
    for lap in laps[:15]:
        s = lap_samples(lap, track_len)
        if s is None:
            log(f"[COPILOT] skip {lap['driver']} {track_analysis.fmt_lap(lap['duration'])}: invalid lap")
            continue
        if len(s) < 50:
            continue
        tl = track_len if track_len and track_len > 500 else max(x[0] for x in s)
        if tl <= 500:
            continue
        return lap, s, tl
    raise RuntimeError("No valid lap with telemetry on this track"
                       + (f" for driver '{driver}'" if driver else ""))


def _profile(samples, track_len):
    """Speed / brake on a STEP grid. Repeated values (5 Hz online data) are dropped first."""
    ss = sorted(samples, key=lambda s: s[0])
    pts, last_v = [], None
    for s in ss:
        if s[1] != last_v:
            pts.append(s)
            last_v = s[1]
    ds = [p[0] for p in pts]
    grid = [i * STEP for i in range(int(track_len / STEP) + 1)]

    def at(d, k):
        j = bisect.bisect_left(ds, d)
        if j <= 0:
            return pts[0][k]
        if j >= len(pts):
            return pts[-1][k]
        d0, d1 = ds[j - 1], ds[j]
        f = (d - d0) / (d1 - d0) if d1 > d0 else 0.0
        return pts[j - 1][k] + (pts[j][k] - pts[j - 1][k]) * f

    v = [at(d, 1) for d in grid]
    w = 4
    v = [sum(v[max(0, i - w):i + w + 1]) / len(v[max(0, i - w):i + w + 1]) for i in range(len(v))]
    # brake pedal: only when it is sampled densely (own laps, game imports)
    by_t = sorted(samples, key=lambda s: s[4])
    changes = sum(1 for a, b in zip(by_t, by_t[1:]) if a[2] != b[2])
    dur = max(by_t[-1][4] - by_t[0][4], 1.0)
    brake = [at(d, 2) for d in grid] if changes / dur > 8 else None
    return grid, v, brake


def find_brake_points(samples, track_len, min_drop_kmh=MIN_DROP_KMH):
    """Braking zones as runs of braking (pedal when dense, else deceleration from speed).

    Runs closer than MERGE m are one zone (two-stage braking). The apex is the slowest
    point from the zone start until the car accelerates again.
    """
    grid, v, brake = _profile(samples, track_len)
    # start the search at the fastest point (on a straight) so that a braking zone
    # across the start/finish line is not split in two
    if grid and grid[-1] >= track_len - 1e-6:
        grid, v = grid[:-1], v[:-1]
        brake = brake[:-1] if brake is not None else None
    o = max(range(len(v)), key=lambda k: v[k])
    v = v[o:] + v[:o]
    brake = (brake[o:] + brake[:o]) if brake is not None else None
    shift = grid[o]
    grid = [k * STEP for k in range(len(v))]
    n = len(v)
    acc = [v[j] * (v[j + 1] - v[j]) / STEP for j in range(n - 1)] + [0.0]
    on = [(brake[j] >= 0.10) if brake is not None else (acc[j] <= -DECEL_START) for j in range(n)]
    gap = int(10 / STEP)
    merge = int(60 / STEP)
    runs, j = [], 0
    while j < n:
        if not on[j]:
            j += 1
            continue
        k = j
        while k + 1 < n and (on[k + 1] or any(on[k + 1:k + 1 + gap])):
            k += 1
        runs.append([j, k])
        j = k + 1
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] <= merge:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    drop = min_drop_kmh / 3.6
    zones = []
    for a, b in merged:
        e = b
        while e + 1 < n and v[e + 1] <= v[e] + 0.05 and e - b < int(150 / STEP):
            e += 1
        i = min(range(a, e + 1), key=lambda k: v[k])
        if v[a] - v[i] < drop:
            continue                       # a lift or a brush of the brake
        peak_decel = -min(acc[a:max(a + 1, i)])
        if brake is not None:
            peak = max(brake[a:b + 1])
            force = "hard" if peak >= 0.85 else ("medium" if peak >= 0.55 else "light")
        else:
            peak = None
            force = "hard" if peak_decel >= 20 else ("medium" if peak_decel >= 12 else "light")
        zones.append({"brake_d": (grid[a] + shift) % track_len,
                      "apex_d": (grid[i] + shift) % track_len,
                      "end_d": (grid[b] + shift) % track_len,
                      "v_entry": v[a] * 3.6, "v_min": v[i] * 3.6,
                      "force": force, "peak_brake": peak, "peak_decel": peak_decel,
                      "source": "pedal" if brake is not None else "speed"})
    zones.sort(key=lambda z: z["brake_d"])
    return zones


# ------------------------------------------------------------------ selectable laps
def lap_key(lap: dict) -> str:
    """Stable id of one lap: recording file, car, lap number, lap start time, driver."""
    return (f"{Path(lap['file']).name}|{lap['car_id']}|{lap['lap']}|"
            f"{float(lap['start']):.3f}|{lap['driver']}")


def _samples_many(laps, track_len):
    """lap_samples for many laps, reading every recording only once.

    Returns {lap_key: samples} for valid laps; invalid laps are left out.
    """
    by_file = {}
    for lap in laps:
        by_file.setdefault(lap["file"], {})[(lap["driver"], lap["car_id"], lap["lap"],
                                             round(float(lap["start"]), 3))] = lap
    out = {}
    for f, want in by_file.items():
        acc, invalid = {}, set()
        with analyze.open_csv(f) as fh:
            for row in csv.DictReader(fh):
                st = analyze.fnum(row.get("lap_start_et"))
                if st is None:
                    continue
                k = (row.get("driver") or "", row.get("car_id") or row.get("slot") or "",
                     int(analyze.fnum(row.get("lap"), 0) or 0), round(st, 3))
                lap = want.get(k)
                if lap is None:
                    continue
                key = lap_key(lap)
                if key in invalid:
                    continue
                if analyze.row_invalid(row, analyze.fnum(row.get("car_et")), lap["start"]):
                    invalid.add(key)
                    acc.pop(key, None)
                    continue
                d = analyze.fnum(row.get("lap_dist"))
                v = analyze.fnum(row.get("speed"))
                et = analyze.fnum(row.get("car_et"), 0.0) or 0.0
                if d is None or v is None:
                    continue
                if track_len and et - lap["start"] < 3.0 and d > 0.5 * track_len:
                    continue
                acc.setdefault(key, []).append(
                    (d, v, analyze.fnum(row.get("brake"), 0.0) or 0.0,
                     analyze.fnum(row.get("throttle"), 0.0) or 0.0, et,
                     analyze.fnum(row.get("x"), 0.0) or 0.0, analyze.fnum(row.get("z"), 0.0) or 0.0))
        out.update(acc)
    return out


def _dense_pedal(samples) -> bool:
    by_t = sorted(samples, key=lambda s: s[4])
    changes = sum(1 for a, b in zip(by_t, by_t[1:]) if a[2] != b[2])
    return changes / max(by_t[-1][4] - by_t[0][4], 1.0) > 8


def list_laps(track: str, limit=25, per_driver=3, log=print):
    """Fastest valid laps on the track, anyone's (at most per_driver per driver).

    Each entry: lap fields + key, class, session label, dense (real pedal trace).
    """
    AUDIO.mkdir(exist_ok=True)
    sig = _signature(track, f"laps{limit}/{per_driver}/fill")
    cp = AUDIO / f"laps_{track_analysis.track_slug(track)}.json"
    try:
        c = json.loads(cp.read_text(encoding="utf-8"))
        if c.get("sig") == sig:
            return c["laps"], c["track_len"]
    except Exception:
        pass
    laps, track_len = scan_cached(track)
    laps = sorted(laps, key=lambda l: l["duration"])
    picked, per, i = [], {}, 0
    # check validity in rounds: invalid laps drop out and the next ones move up
    while len(picked) < limit and i < len(laps):
        batch, bper = [], {}
        while i < len(laps) and len(batch) < (limit - len(picked)) * 2:
            lap = laps[i]
            i += 1
            n = per.get(lap["driver"], 0) + bper.get(lap["driver"], 0)
            if n >= per_driver:
                continue
            batch.append(lap)
            bper[lap["driver"]] = bper.get(lap["driver"], 0) + 1
        if not batch:
            break
        got = _samples_many(batch, track_len)
        for lap in batch:
            s = got.get(lap_key(lap))
            if not s or len(s) < 50 or per.get(lap["driver"], 0) >= per_driver:
                continue
            try:
                classes = {v.get("driver", ""): v.get("class", "")
                           for v in (track_analysis.meta_for(Path(lap["file"])).get("vehicles") or [])}
            except Exception:
                classes = {}
            picked.append({**lap, "key": lap_key(lap), "class": classes.get(lap["driver"], ""),
                           "session": track_analysis.session_label(lap["file"]),
                           "dense": _dense_pedal(s)})
            per[lap["driver"]] = per.get(lap["driver"], 0) + 1
            if len(picked) >= limit:
                break
    # few drivers on this track: fill the list with their further laps
    if len(picked) < limit:
        have = {l["key"] for l in picked}
        rest = [l for l in laps if lap_key(l) not in have][: (limit - len(picked)) * 2]
        got = _samples_many(rest, track_len) if rest else {}
        for lap in rest:
            s = got.get(lap_key(lap))
            if not s or len(s) < 50:
                continue
            try:
                classes = {v.get("driver", ""): v.get("class", "")
                           for v in (track_analysis.meta_for(Path(lap["file"])).get("vehicles") or [])}
            except Exception:
                classes = {}
            picked.append({**lap, "key": lap_key(lap), "class": classes.get(lap["driver"], ""),
                           "session": track_analysis.session_label(lap["file"]),
                           "dense": _dense_pedal(s)})
            if len(picked) >= limit:
                break
    picked.sort(key=lambda l: l["duration"])
    cp.write_text(json.dumps({"sig": sig, "laps": picked, "track_len": track_len}), encoding="utf-8")
    return picked, track_len


def _compact(samples, track_len, step=4.0):
    """Lap samples -> profile every `step` m: [speed km/h], [brake 0-1 or None], [throttle], [x], [z]."""
    ss = sorted(samples, key=lambda s: s[0])
    ds = [p[0] for p in ss]
    n = int(track_len / step) + 1
    out = {"step": step, "v": [], "b": [], "t": [], "x": [], "z": []}
    _g, _v, brake = _profile(samples, track_len)
    dense = brake is not None
    for i in range(n):
        d = i * step
        j = min(max(bisect.bisect_left(ds, d), 1), len(ss) - 1)
        a, b = ss[j - 1], ss[j]
        f = (d - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0.0
        f = max(0.0, min(1.0, f))
        lerp = lambda k: a[k] + (b[k] - a[k]) * f
        out["v"].append(round(lerp(1) * 3.6, 1))
        out["b"].append(round(lerp(2), 3) if dense else None)
        out["t"].append(round(lerp(3), 3) if dense else None)
        if len(a) > 6:
            out["x"].append(round(lerp(5), 1))
            out["z"].append(round(lerp(6), 1))
    return out


def session_laps(track: str, player: str, log=print):
    """The player's best valid lap of every recorded session on the track (newest first)."""
    if not player:
        return []
    AUDIO.mkdir(exist_ok=True)
    sig = _signature(track, f"sessions|{player}")
    cp = AUDIO / f"sessions_{track_analysis.track_slug(track)}_{hashlib.sha1(player.encode()).hexdigest()[:6]}.json"
    try:
        c = json.loads(cp.read_text(encoding="utf-8"))
        if c.get("sig") == sig:
            return c["sessions"]
    except Exception:
        pass
    laps, track_len = scan_cached(track)
    low = player.lower().split("#")[0].strip()
    mine = sorted((l for l in laps if low and low in l["driver"].lower()), key=lambda l: l["duration"])
    by_file = {}
    for l in mine:
        by_file.setdefault(l["file"], []).append(l)
    out = []
    for f, ls in by_file.items():
        got = _samples_many(ls[:4], track_len)       # best 4 of the session; first valid wins
        for l in ls[:4]:
            smp = got.get(lap_key(l))
            if smp and len(smp) >= 50:
                tl = track_len if track_len > 500 else max(x[0] for x in smp)
                out.append({"key": lap_key(l), "file": Path(f).name, "lap_time": l["duration"],
                            "session": track_analysis.session_label(f), "vehicle": l.get("vehicle", ""),
                            "profile": _compact(smp, tl)})
                break
    out.sort(key=lambda r: r["file"], reverse=True)
    cp.write_text(json.dumps({"sig": sig, "sessions": out}), encoding="utf-8")
    return out


# ------------------------------------------------------------------ phrases
EN_NUM = {50: "fifty", 100: "one hundred", 150: "one fifty", 200: "two hundred",
          250: "two fifty", 300: "three hundred", 350: "three fifty", 400: "four hundred"}


FORCE_PL = {"light": "lekko", "medium": "średnio", "hard": "mocno"}


def board_call(dist_m: float, lang: str = "en", force: str | None = None):
    """Distance to the corner -> (board, kind, phrase). kind: exact/late/early.

    With force: "hard one fifty", "light one fifty late", "medium two hundred early".
    """
    board = int(max(BOARD, round(dist_m / BOARD) * BOARD))
    off = dist_m - board
    kind = "exact" if abs(off) <= EXACT_TOL else ("late" if off < 0 else "early")
    if lang == "pl":
        mod = {"exact": "", "late": " późno", "early": " wcześnie"}[kind]
        head = FORCE_PL[force] if force else "hamuj"
        return board, kind, f"{head} {board}{mod}"
    num = EN_NUM.get(board, str(board))
    if force:
        mod = {"exact": "", "late": " late", "early": " early"}[kind]
        return board, kind, f"{force} {num}{mod}"
    word = {"exact": "brake", "late": "late", "early": "early"}[kind]
    return board, kind, f"{word} {num}"


def _signature(track: str, driver) -> str:
    files = track_analysis.recording_files(track)
    parts = [f"{p.name}:{p.stat().st_size}" for p, _m in files]
    return hashlib.sha1(("|".join(sorted(parts)) + f"|{driver}|{STEP}|{MIN_DROP_KMH}|v8").encode()).hexdigest()


def reference_cached(track: str, driver=None, log=print, key=None):
    """pick_reference (or the lap `key` from list_laps) with a cache in copilot_audio/."""
    AUDIO.mkdir(exist_ok=True)
    who = f"{driver}|{key}" if key else str(driver)
    sig = _signature(track, who)
    cp = AUDIO / f"ref_{track_analysis.track_slug(track)}_{hashlib.sha1(who.encode()).hexdigest()[:8]}.json"
    try:
        c = json.loads(cp.read_text(encoding="utf-8"))
        if c.get("sig") == sig:
            return c["lap"], [tuple(x) for x in c["samples"]], c["track_len"]
    except Exception:
        pass
    if key:
        laps, track_len = list_laps(track, log=log)
        lap = next((l for l in laps if l["key"] == key), None)
        if lap is None:
            raise RuntimeError("the chosen lap is no longer in the list (recordings changed)")
        samples = lap_samples(lap, track_len)
        if not samples:
            raise RuntimeError("the chosen lap is invalid or has no samples")
        if not track_len or track_len <= 500:
            track_len = max(x[0] for x in samples)
    else:
        lap, samples, track_len = pick_reference(track, driver, log)
    cp.write_text(json.dumps({"sig": sig, "lap": lap, "samples": samples, "track_len": track_len}),
                  encoding="utf-8")
    return lap, samples, track_len


def build_callouts(track: str, driver=None, offset=0.0, lang="en", min_drop=MIN_DROP_KMH,
                   say_force=True, log=print, key=None):
    lap, samples, track_len = reference_cached(track, driver, log, key)
    zones = find_brake_points(samples, track_len, min_drop)
    for n, z in enumerate(zones, 1):
        dist = (z["apex_d"] - z["brake_d"]) % track_len + offset
        z["n"] = n
        z["to_apex"] = dist
        z["board"], z["kind"], z["phrase"] = board_call(dist, lang,
                                                        z["force"] if say_force else None)
    ref = {"driver": lap["driver"], "lap_time": lap["duration"], "vehicle": lap.get("vehicle", ""),
           "file": Path(lap["file"]).name, "track": track, "track_len": track_len,
           "key": lap_key(lap)}
    return ref, zones, samples


# ------------------------------------------------------------------ audio
PS_RENDER = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$job = Get-Content -Raw -Encoding UTF8 $args[0] | ConvertFrom-Json
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $s.GetInstalledVoices() | Where-Object { $_.Enabled }
$pick = $null
if ($job.voice) { $pick = $voices | Where-Object { $_.VoiceInfo.Name -eq $job.voice } | Select-Object -First 1 }
if (-not $pick) { $pick = $voices | Where-Object { $_.VoiceInfo.Culture.Name -like ($job.lang + '*') } | Select-Object -First 1 }
if ($pick) { $s.SelectVoice($pick.VoiceInfo.Name) }
$s.Rate = [int]$job.rate
foreach ($it in $job.items) {
  $s.SetOutputToWaveFile($it.path)
  $s.Speak($it.text)
}
$s.SetOutputToNull()
[Console]::Out.WriteLine('VOICE|' + $s.Voice.Name + '|' + $s.Voice.Culture.Name)
"""


def list_voices():
    ps = ("Add-Type -AssemblyName System.Speech;"
          "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices()|"
          "?{$_.Enabled}|%{$_.VoiceInfo.Name+'|'+$_.VoiceInfo.Culture.Name}")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    out = []
    for line in r.stdout.splitlines():
        if "|" in line:
            name, cult = line.strip().split("|", 1)
            out.append((name, cult))
    return out


def default_lang(voices=None) -> str:
    voices = voices if voices is not None else list_voices()
    return "pl" if any(c.lower().startswith("pl") for _, c in voices) else "en"


def render(phrases, lang="en", voice=None, rate=2):
    """Phrase -> wav path (cached in copilot_audio/)."""
    AUDIO.mkdir(exist_ok=True)
    tag = f"{voice or lang}|{rate}|trim"
    paths, todo = {}, []
    for text in sorted(set(phrases)):
        h = hashlib.sha1(f"{tag}|{text}".encode("utf-8")).hexdigest()[:16]
        p = AUDIO / f"{h}.wav"
        paths[text] = p
        if not p.exists():
            tmp = p.with_name(f"{p.stem}.{os.getpid()}.{threading.get_ident()}.tmp.wav")
            todo.append({"text": text, "path": str(tmp), "final": str(p)})
    if todo:
        with tempfile.TemporaryDirectory() as td:
            job = Path(td) / "job.json"
            job.write_text(json.dumps({"lang": lang, "voice": voice or "", "rate": rate,
                                       "items": todo}, ensure_ascii=False), encoding="utf-8")
            script = Path(td) / "render.ps1"
            script.write_text(PS_RENDER, encoding="utf-8-sig")
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                "-File", str(script), str(job)],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", creationflags=NO_WINDOW)
            if r.returncode != 0:
                raise RuntimeError(f"speech rendering failed: {r.stderr.strip()[:300]}")
        for it in todo:
            trim_silence(Path(it["path"]))
            try:
                os.replace(it["path"], it["final"])
            except OSError:
                Path(it["path"]).unlink(missing_ok=True)   # another process won the race
    return paths


def trim_silence(p: Path, thresh=400, pad_ms=25):
    """System.Speech adds silence around the phrase; cut it so the callout starts at once."""
    with wave.open(str(p), "rb") as w:
        params = w.getparams()
        raw = w.readframes(w.getnframes())
    if params.sampwidth != 2 or params.nchannels != 1:
        return
    smp = struct.unpack(f"<{len(raw) // 2}h", raw)
    idx = [i for i, x in enumerate(smp) if abs(x) > thresh]
    if not idx:
        return
    pad = int(params.framerate * pad_ms / 1000)
    a, b = max(0, idx[0] - pad), min(len(smp), idx[-1] + pad)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(params.framerate)
        w.writeframes(struct.pack(f"<{b - a}h", *smp[a:b]))


def tone_wav(name, segments, vol=14000):
    """WAV of consecutive tones: segments = [(freq Hz, ms), ...] (freq 0 = pause)."""
    AUDIO.mkdir(exist_ok=True)
    p = AUDIO / f"{name}.wav"
    if not p.exists():
        rate = 22050
        frames = bytearray()
        for freq, ms in segments:
            n = int(rate * ms / 1000)
            for i in range(n):
                env = min(1.0, i / 150, (n - i) / 150)
                x = 0 if freq <= 0 else vol * env * math.sin(2 * math.pi * freq * i / rate)
                frames += struct.pack("<h", int(x))
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))
    return p


def beep_wav(freq=1100, ms=110):
    return tone_wav(f"beep_{freq}_{ms}", [(freq, ms)])


SIGNALS = ("off", "point", "countdown")


def make_signals(mode="point", early=0.0, chime=False):
    """Sounds around the braking point.

    mode: off | point (one beep at the braking point) | countdown (short, short, long).
    early: play the beeps this many seconds earlier (reaction time).
    chime: a short two-tone "attention" sound right before the callout.
    """
    short = tone_wav("cd_short", [(1000, 70)])
    long_ = tone_wav("cd_long", [(1350, 220)])
    beeps = []
    if mode == "point":
        beeps = [(early, beep_wav(), "beep")]
    elif mode == "countdown":
        beeps = [(0.6 + early, short, "beep 3"), (0.3 + early, short, "beep 2"),
                 (early, long_, "beep 1")]
    ch = tone_wav("chime", [(784, 90), (0, 20), (1047, 120)]) if chime else None
    return {"beeps": beeps, "chime": ch, "mode": mode, "early": early}


def wav_seconds(p: Path) -> float:
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / float(w.getframerate())


class Player:
    def __init__(self, mute=False):
        self.mute = mute
        try:
            import winsound
            self._ws = winsound
        except ImportError:
            self._ws = None

    def play(self, path: Path):
        if self.mute or not self._ws:
            return
        self._ws.PlaySound(str(path), self._ws.SND_FILENAME | self._ws.SND_ASYNC
                           | self._ws.SND_NODEFAULT)


# ------------------------------------------------------------------ runner
class Copilot:
    """Decides when to play what; fed with (lap distance, speed) as the car moves.

    Per zone a schedule of (seconds before the braking point, sound): optional chime,
    the callout (ends `margin` s before braking) and the beeps.
    """

    def __init__(self, zones, track_len, sounds, margin=1.0, signals=None, player=None, log=print):
        self.zones = zones
        self.L = track_len
        self.player = player or Player()
        self.log = log
        sig = signals or make_signals("point")
        first_beep = max((t for t, _p, _l in sig["beeps"]), default=None)
        # the callout must end before the first beep, or the beep would cut it off
        m = max(margin, first_beep + 0.1) if first_beep is not None else margin
        chime_len = wav_seconds(sig["chime"]) + 0.05 if sig["chime"] else 0.0
        for z in zones:
            ev = []
            voice_t = z["dur"] + m
            if sig["chime"]:
                ev.append((voice_t + chime_len, sig["chime"], "chime"))
            ev.append((voice_t, sounds[z["phrase"]], "voice"))
            ev += list(sig["beeps"])
            z["events"] = sorted(ev, key=lambda e: -e[0])
        self.fired = {z["n"]: set() for z in zones}

    def update(self, d, v, t=None):
        if v < 12:
            return
        for z in self.zones:
            n = z["n"]
            ev = z["events"]
            ahead = (z["brake_d"] - d) % self.L
            since = (d - z["brake_d"]) % self.L
            lead = v * ev[0][0]
            if 40 < since < self.L - lead - 150:
                self.fired[n].clear()
                continue
            # a 5 Hz distance update can jump over the point: up to 0.3 s past still counts
            eff = ahead if ahead < self.L / 2 else -since
            if eff < -v * 0.3:
                continue
            due = [i for i, (tb, _p, _l) in enumerate(ev) if eff <= v * max(tb, 0.06)
                   and i not in self.fired[n]]
            if not due:
                continue
            i = due[-1]                       # several due at once (slow car): only the latest
            self.fired[n].update(range(i + 1))
            tb, path, label = ev[i]
            self.player.play(path)
            if label == "voice":
                self.log(f"[COPILOT] {'' if t is None else f'{t:7.2f}s '}H{n} @ {z['brake_d']:.0f} m: "
                         f"\"{z['phrase']}\" ({ahead:.0f} m / {ahead / v:.1f} s before)")


def prepare(track, driver=None, offset=0.0, lang=None, voice=None, rate=2, say_force=True, log=print,
            key=None):
    lang = lang or default_lang()
    ref, zones, samples = build_callouts(track, driver, offset, lang, say_force=say_force, log=log,
                                         key=key)
    sounds = render([z["phrase"] for z in zones], lang, voice, rate)
    for z in zones:
        z["dur"] = wav_seconds(sounds[z["phrase"]])
    return ref, zones, samples, sounds, lang


def print_zones(ref, zones):
    print(f"[COPILOT] reference: {ref['driver']} {track_analysis.fmt_lap(ref['lap_time'])} "
          f"({ref['vehicle']}) — {ref['file']}")
    print(f"[COPILOT] {len(zones)} braking zones on {ref['track']} ({ref['track_len']:.0f} m)")
    for z in zones:
        print(f"  H{z['n']:<2} brake @ {z['brake_d']:6.0f} m  apex @ {z['apex_d']:6.0f} m  "
              f"to apex {z['to_apex']:4.0f} m  {z['v_entry']:3.0f}->{z['v_min']:3.0f} km/h  {z['force']:6} "
              f"[{z['source']}]  \"{z['phrase']}\"")


def simulate(ref, zones, samples, sounds, margin, signals, speed=1.0, mute=False, stop_file=None):
    ss = sorted(samples, key=lambda s: s[4])
    t0 = ss[0][4]
    cp = Copilot(zones, ref["track_len"], sounds, margin, signals, Player(mute))
    start = time.time()
    for d, v, _b, _t, et, *_xz in ss:
        target = (et - t0) / speed
        wait = target - (time.time() - start)
        if wait > 0 and not mute:
            time.sleep(wait)
        if stop_file and os.path.exists(stop_file):
            print("[COPILOT] stopped")
            return
        cp.update(d, v, et - t0)
    time.sleep(1.0 if not mute else 0)


def live(zones_for, stop_file=None, log=print):
    import lmu_shm as L
    shm = L.LmuSharedMemory().open()
    log(f"[COPILOT] connected to LMU_Data (events: {'yes' if shm.has_events else 'no'})")
    cur_track, cp = None, None
    last_et = last_d = None
    t_upd = time.time()
    last_note = 0.0
    try:
        while True:
            if stop_file and os.path.exists(stop_file):
                log("[COPILOT] stopped")
                break
            if shm.has_events:
                shm.wait_update(50)
            else:
                time.sleep(0.02)
            sm = shm.snapshot()
            sc = sm.scoring.scoringInfo
            name = sc.mTrackName.split(b"\0", 1)[0].decode("utf-8", "replace")
            if not name:
                continue
            if name != cur_track:
                cur_track = name
                cp = None
                try:
                    cp = zones_for(name)
                    log(f"[COPILOT] track: {name} — {len(cp.zones)} braking zones ready")
                except Exception as e:
                    log(f"[COPILOT] track: {name} — no callouts ({e})")
            if cp is None or not sc.mInRealtime:
                continue
            me = next((v for v in L.vehicles(sm) if v["is_player"]), None)
            if me is None or me["in_pits"] or me["lap_dist"] is None:
                continue
            speed = abs(me["speed"])
            now = time.time()
            et = float(sc.mCurrentET)
            if et != last_et or last_d is None:
                last_et, last_d, t_upd = et, me["lap_dist"], now
            # no scoring update for long (pause, hitch): do not run the car around the lap
            if now - t_upd > 1.0:
                continue
            d = (last_d + speed * min(now - t_upd, 0.5)) % cp.L
            cp.update(d, speed)
            if now - last_note > 30:
                last_note = now
                log(f"[COPILOT] running — {name}, {d:.0f} m, {speed * 3.6:.0f} km/h")
    finally:
        shm.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Spoken braking points from the fastest recorded lap")
    ap.add_argument("--track", help='track name, or "auto" to follow the game')
    ap.add_argument("--driver", default=None, help="use the best lap of this driver only")
    ap.add_argument("--lap", default=None, help="use exactly this lap (key from --list-laps)")
    ap.add_argument("--list-laps", action="store_true",
                    help="fastest valid laps on --track (anyone's) with their keys")
    ap.add_argument("--offset", type=float, default=0.0, help="add metres to every board number")
    ap.add_argument("--margin", type=float, default=1.0,
                    help="seconds between the end of the callout and the braking point")
    ap.add_argument("--signal", choices=SIGNALS, default="point",
                    help="sound at the braking point: off, point (one beep), countdown (3 beeps)")
    ap.add_argument("--no-beep", action="store_true", help="same as --signal off")
    ap.add_argument("--beep-early", type=float, default=0.0,
                    help="play the beeps this many seconds earlier (reaction time)")
    ap.add_argument("--chime", action="store_true", help="short chime before every callout")
    ap.add_argument("--no-force", action="store_true", help="do not say light/medium/hard")
    ap.add_argument("--lang", choices=["en", "pl"], default=None)
    ap.add_argument("--voice", default=None, help="exact voice name (see --list-voices)")
    ap.add_argument("--rate", type=int, default=2, help="speech rate -10..10")
    ap.add_argument("--zones", action="store_true", help="only print the callouts")
    ap.add_argument("--json", action="store_true", help="with --zones: print JSON")
    ap.add_argument("--simulate", action="store_true", help="replay the reference lap with audio")
    ap.add_argument("--sim-speed", type=float, default=1.0)
    ap.add_argument("--mute", action="store_true")
    ap.add_argument("--stop-file", default=None)
    ap.add_argument("--list-tracks", action="store_true")
    ap.add_argument("--list-voices", action="store_true")
    a = ap.parse_args(argv)

    if a.list_voices:
        for n, c in list_voices():
            print(f"{n} | {c}")
        return 0
    if a.list_tracks:
        return track_analysis.main(["--list-tracks"])
    if not a.track:
        ap.error("--track is required")
    if a.list_laps:
        laps, _tl = list_laps(a.track)
        best = laps[0]["duration"] if laps else 0
        for i, l in enumerate(laps):
            print(f"{i:2}  {track_analysis.fmt_lap(l['duration'])}  +{l['duration'] - best:5.3f}  "
                  f"{l['driver'][:22]:22}  {l.get('class') or '?':10} {l['session']:14}  "
                  f"{'pedal' if l['dense'] else 'speed ~5 Hz':11}  {l['key']}")
        return 0

    lang = a.lang or default_lang()
    signals = make_signals("off" if a.no_beep else a.signal, max(0.0, a.beep_early), a.chime)

    if a.track == "auto":
        cache = {}

        def zones_for(name):
            if name not in cache:
                try:
                    ref, zones, _s, sounds, _l = prepare(name, a.driver, a.offset, lang, a.voice,
                                                         a.rate, not a.no_force, key=a.lap)
                except RuntimeError:
                    if not a.lap:
                        raise
                    # the chosen lap is from another track: use the fastest one here
                    ref, zones, _s, sounds, _l = prepare(name, a.driver, a.offset, lang, a.voice,
                                                         a.rate, not a.no_force)
                print_zones(ref, zones)
                cache[name] = Copilot(zones, ref["track_len"], sounds, a.margin, signals)
            return cache[name]

        live(zones_for, a.stop_file)
        return 0

    ref, zones, samples, sounds, lang = prepare(a.track, a.driver, a.offset, lang, a.voice, a.rate, not a.no_force, key=a.lap)
    if a.zones:
        if a.json:
            print(json.dumps({"ref": ref, "lang": lang, "zones": zones}, ensure_ascii=False))
        else:
            print_zones(ref, zones)
        return 0
    print_zones(ref, zones)
    if a.simulate:
        simulate(ref, zones, samples, sounds, a.margin, signals, a.sim_speed, a.mute, a.stop_file)
        return 0
    cp = Copilot(zones, ref["track_len"], sounds, a.margin, signals)

    def zones_for(name):
        if name != a.track:
            raise RuntimeError(f"co-pilot was started for {a.track}")
        return cp

    live(zones_for, a.stop_file)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())

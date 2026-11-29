"""Brake assist: the car brakes like a reference lap — OFFLINE PRACTICE ONLY.

At every (selected) braking zone the brake pedal of the reference lap is sent to a vJoy
axis, by lap distance, so you feel what the car and the wheel do when that corner is
braked like the reference driver did. You keep steering (and throttle).

Two ways to connect it in LMU (Settings → Controls):
  alt   : Brake = your pedal, Alternative Brake = vJoy axis. Your pedal always works;
          the assist only adds. (Use "test pulse" to check LMU accepts the second binding.)
  merge : Brake = vJoy axis only. This program reads your pedal and sends
          max(your pedal, assist). Without this program running your brake does nothing.

Safety: blocked in online sessions (game mode server/client), in pits, replays, below
36 km/h and when the game data stops; the axis is set to 0 on every exit.

Usage:
    python brakeassist.py --track "Sebring International Raceway" --list-refs
    python brakeassist.py --track "Sebring International Raceway" --simulate
    python brakeassist.py --test-pulse
    python brakeassist.py --track "..." --ref 0 --zones 1,4 --strength 100 --mode alt
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

import copilot
import track_analysis

BASE = Path(__file__).resolve().parent
CACHE = BASE / "copilot_audio"
STEP = copilot.STEP
MIN_SPEED = 10.0          # m/s (36 km/h)
STALE_S = 1.0             # no scoring update for this long -> assist off


# ------------------------------------------------------------------ reference laps
def _vehicle_classes(path) -> dict:
    try:
        m = track_analysis.meta_for(Path(path))
        return {v.get("driver", ""): v.get("class", "") for v in (m.get("vehicles") or [])}
    except Exception:
        return {}


def list_refs(track: str, limit=12, log=print):
    """Valid laps with a densely sampled brake pedal (usable as a brake trace), fastest first."""
    CACHE.mkdir(exist_ok=True)
    sig = copilot._signature(track, "brakeassist")
    cp = CACHE / f"refs_{track_analysis.track_slug(track)}.json"
    try:
        c = json.loads(cp.read_text(encoding="utf-8"))
        if c.get("sig") == sig:
            return c["refs"], c["track_len"]
    except Exception:
        pass
    files = track_analysis.recording_files(track)
    if not files:
        raise RuntimeError(f"No recordings for track: {track}")
    laps, track_len = track_analysis.scan_track(track, files)
    laps.sort(key=lambda l: l["duration"])
    refs = []
    for lap in laps[:60]:
        s = copilot.lap_samples(lap, track_len)
        if not s or len(s) < 50:
            continue
        tl = track_len if track_len > 500 else max(x[0] for x in s)
        _g, _v, brake = copilot._profile(s, tl)
        if brake is None:
            continue                       # online rival: pedal too sparse to drive with
        cls = _vehicle_classes(lap["file"]).get(lap["driver"], "")
        refs.append({**lap, "class": cls, "track_len": tl})
        if len(refs) >= limit:
            break
    cp.write_text(json.dumps({"sig": sig, "refs": refs, "track_len": track_len}), encoding="utf-8")
    return refs, track_len


def build_trace(ref: dict, zones_sel=None, strength=1.0, log=print):
    """Brake value per STEP of lap distance, 0 outside the selected braking zones."""
    s = copilot.lap_samples(ref, ref["track_len"])
    if not s:
        raise RuntimeError("reference lap has no samples (or is invalid)")
    L = ref["track_len"]
    grid, _v, brake = copilot._profile(s, L)
    if brake is None:
        raise RuntimeError("reference lap has no dense brake pedal data")
    zones = copilot.find_brake_points(s, L)
    for n, z in enumerate(zones, 1):
        z["n"] = n
    n = len(grid)
    out = [0.0] * n
    for z in zones:
        if zones_sel and z["n"] not in zones_sel:
            continue
        a = int((z["brake_d"] - 4) // STEP)
        b = int((z["end_d"] + 10) // STEP)
        if b < a:
            b += n
        for k in range(a, b + 1):
            out[k % n] = max(out[k % n], min(1.0, brake[k % n] * strength))
        z["peak"] = max(brake[k % n] for k in range(a, b + 1))
    return out, zones, L


# ------------------------------------------------------------------ live state
class GameState(threading.Thread):
    """Reads LMU_Data ~100x per second; the brake loop uses the latest values."""

    def __init__(self, log=print):
        super().__init__(daemon=True)
        import lmu_shm
        self.L = lmu_shm
        self.shm = lmu_shm.LmuSharedMemory().open()
        self.log = log
        self.lock = threading.Lock()
        self.track = ""
        self.mode = None
        self.realtime = False
        self.me = None
        self.d = None
        self.t_d = 0.0
        self.et = None
        self.stop = False

    def run(self):
        while not self.stop:
            if self.shm.has_events:
                self.shm.wait_update(20)
            else:
                time.sleep(0.01)
            try:
                sm = self.shm.snapshot()
            except Exception:
                continue
            sc = sm.scoring.scoringInfo
            me = next((v for v in self.L.vehicles(sm) if v["is_player"]), None)
            now = time.time()
            with self.lock:
                self.track = sc.mTrackName.split(b"\0", 1)[0].decode("utf-8", "replace")
                self.mode = int(sc.mGameMode)
                self.realtime = bool(sc.mInRealtime)
                self.me = me
                et = float(sc.mCurrentET)
                if me and me["lap_dist"] is not None and (et != self.et or self.d is None):
                    self.et, self.d, self.t_d = et, me["lap_dist"], now

    def position(self, lookahead):
        """(lap distance ahead by `lookahead` s, speed, reason-if-blocked)."""
        with self.lock:
            me, d, t_d, mode, rt = self.me, self.d, self.t_d, self.mode, self.realtime
        if not rt:
            return None, 0, "not driving (menu / monitor / replay)"
        if mode in (1, 2, 3):
            return None, 0, f"online session (game mode {mode}) — assist is offline only"
        if not me or d is None:
            return None, 0, "no player car"
        if me["control"] not in (0, None):
            return None, 0, "car not controlled by you"
        if me["in_pits"]:
            return None, 0, "in the pit lane"
        v = abs(me["speed"])
        age = time.time() - t_d
        if age > STALE_S:
            return None, v, "no data from the game"
        if v < MIN_SPEED:
            return None, v, "too slow"
        return d + v * (min(age, 0.5) + lookahead), v, None


# ------------------------------------------------------------------ run
def run_live(trace, zones, L, track, out, pedal=None, lookahead=0.06, stop_file=None, log=print,
             state=None):
    st = state or GameState(log)
    if state is None:
        st.start()
    n = len(trace)
    last_val, last_set, last_reason, last_zone = -1.0, 0.0, None, None
    zone_at = {}
    for z in zones:
        if "peak" in z:
            a, b = int((z["brake_d"] - 4) // STEP), int((z["end_d"] + 10) // STEP)
            for k in range(a, b + 1 + (n if b < a else 0)):
                zone_at[k % n] = z["n"]
    log(f"[ASSIST] waiting for {track} (offline session)…")
    try:
        while True:
            if stop_file and os.path.exists(stop_file):
                log("[ASSIST] stopped")
                break
            d, v, reason = st.position(lookahead)
            if reason is None and st.track != track:
                reason = f"different track ({st.track})"
            assist = 0.0
            if reason != last_reason:
                log(f"[ASSIST] {'active' if reason is None else 'off: ' + reason}")
                last_reason = reason
            if reason is None:
                k = int((d % L) // STEP) % n
                assist = trace[k]
                zn = zone_at.get(k)
                if zn and zn != last_zone and assist > 0:
                    log(f"[ASSIST] H{zn}: braking like the reference")
                last_zone = zn
            mine = pedal.read() if pedal else 0.0
            val = max(assist, mine or 0.0)
            now = time.time()
            if abs(val - last_val) > 0.002 or now - last_set > 0.1:
                out.set(val)
                last_val, last_set = val, now
            time.sleep(0.002 if pedal else 0.004)
    finally:
        st.stop = True
        out.set(0.0)


class PrintOut:
    def __init__(self):
        self.v = 0.0

    def set(self, x):
        self.v = x


def simulate(ref, trace, zones, L, lookahead=0.06):
    """Replay the reference lap and show what would be sent (no game, no vJoy)."""
    s = sorted(copilot.lap_samples(ref, L), key=lambda x: x[4])
    n = len(trace)
    per_zone = {}
    for d, v, brake, _t, _et in s:
        k = int(((d + v * lookahead) % L) // STEP) % n
        val = trace[k]
        z = next((z for z in zones if "peak" in z and
                  z["brake_d"] - 4 <= (d + v * lookahead) % L <= z["end_d"] + 10), None)
        if z:
            pz = per_zone.setdefault(z["n"], [0.0, 0.0])
            pz[0] = max(pz[0], val)
            pz[1] = max(pz[1], brake)
    for z in zones:
        if "peak" not in z:
            continue
        sent, real = per_zone.get(z["n"], [0, 0])
        print(f"  H{z['n']:<2} {z['brake_d']:6.0f}–{z['end_d']:6.0f} m  {z['v_entry']:3.0f}->{z['v_min']:3.0f} km/h"
              f"  reference peak {real * 100:3.0f}%  sent peak {sent * 100:3.0f}%")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Brake like the reference lap (offline practice)")
    ap.add_argument("--track")
    ap.add_argument("--ref", type=int, default=0, help="index from --list-refs (0 = fastest)")
    ap.add_argument("--list-refs", action="store_true")
    ap.add_argument("--zones", default="all", help='"all" or e.g. "1,4"')
    ap.add_argument("--strength", type=float, default=100, help="percent of the reference pedal")
    ap.add_argument("--lookahead-ms", type=float, default=60)
    ap.add_argument("--mode", choices=["alt", "merge"], default="alt")
    ap.add_argument("--device", type=int, default=1, help="vJoy device")
    ap.add_argument("--axis", default="Z", help="vJoy axis: X Y Z RX RY RZ SL0 SL1")
    ap.add_argument("--pedal-dev", type=int, default=None)
    ap.add_argument("--pedal-axis", default=None)
    ap.add_argument("--pedal-rest", type=float, default=None)
    ap.add_argument("--pedal-full", type=float, default=None)
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--test-pulse", action="store_true", help="50%% brake for 2 s on the vJoy axis")
    ap.add_argument("--stop-file", default=None)
    a = ap.parse_args(argv)

    import lmu_vjoy
    try:
        return _main(a, lmu_vjoy)
    except lmu_vjoy.VJoyError as e:
        print(f"[ASSIST] {e}")
        return 3


def _main(a, lmu_vjoy):
    if a.test_pulse:
        with lmu_vjoy.VJoy(a.device, a.axis) as vj:
            print(f"[ASSIST] vJoy {a.device} axis {a.axis}: 50% for 2 s")
            vj.set(0.5)
            time.sleep(2.0)
        print("[ASSIST] back to 0")
        return 0
    if not a.track:
        print("[ASSIST] --track is required")
        return 2
    refs, _tl = list_refs(a.track)
    if a.list_refs:
        for i, r in enumerate(refs):
            print(f"{i:2}  {track_analysis.fmt_lap(r['duration'])}  {r['driver'][:24]:24}  "
                  f"{r.get('class') or '?':10} {r['vehicle'][:34]:34}  {Path(r['file']).name}")
        if not refs:
            print("no laps with a dense brake pedal on this track (record your own laps or "
                  "import game telemetry)")
        return 0
    if not refs:
        print("[ASSIST] no usable reference lap on this track")
        return 2
    ref = refs[min(max(a.ref, 0), len(refs) - 1)]
    sel = None if a.zones.strip().lower() == "all" else {
        int(x) for x in a.zones.replace(" ", "").split(",") if x.isdigit()}
    trace, zones, L = build_trace(ref, sel, a.strength / 100.0)
    print(f"[ASSIST] reference: {ref['driver']} {track_analysis.fmt_lap(ref['duration'])} "
          f"({ref.get('class') or '?'} · {ref['vehicle']})")
    used = ", ".join("H%d" % z["n"] for z in zones if "peak" in z) or "none"
    print(f"[ASSIST] zones: {used} of {len(zones)} · strength {a.strength:.0f}% · mode {a.mode}")
    if a.simulate:
        simulate(ref, trace, zones, L, a.lookahead_ms / 1000)
        return 0

    pedal = None
    if a.mode == "merge":
        if a.pedal_dev is None or not a.pedal_axis or a.pedal_rest is None or a.pedal_full is None:
            print("[ASSIST] merge mode needs a calibrated pedal (--pedal-dev/--pedal-axis/"
                  "--pedal-rest/--pedal-full)")
            return 2
        pedal = lmu_vjoy.Pedal(a.pedal_dev, a.pedal_axis, a.pedal_rest, a.pedal_full)
        if pedal.read() is None:
            print("[ASSIST] pedal controller not readable")
            return 2
    vj = lmu_vjoy.VJoy(a.device, a.axis).acquire()
    atexit.register(vj.release)
    try:
        run_live(trace, zones, L, a.track, vj, pedal, a.lookahead_ms / 1000, a.stop_file)
    finally:
        vj.release()
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:
        pass
    raise SystemExit(main())

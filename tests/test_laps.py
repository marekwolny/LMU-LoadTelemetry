"""Tests of laps / tyres / weather / MoTeC export on synthetic data (no game needed).

Run:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import csv
import gzip
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import analyze           # noqa: E402
import lmu_engineer      # noqa: E402
import lmu_laps          # noqa: E402
import lmu_shm           # noqa: E402
import make_demo         # noqa: E402
import record            # noqa: E402
import to_motec          # noqa: E402

CUTS = [0.0, 1000.0, 2000.0, 3000.0, 4000.0]


def quiet(fn, *a):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a)


def fake_game(frames):
    """Replaces LmuSharedMemory: each frame = (session time, lap, wear, track temperature)."""

    class Fake:
        has_events = False

        def open(self):
            self.i = -1
            return self

        def close(self):
            pass

        def snapshot(self):
            self.i += 1
            if self.i >= len(frames):
                raise RuntimeError("end of the test")
            et, lap, wear, temp = frames[self.i]
            sm = lmu_shm.SharedMemoryObjectOut()
            sc = sm.scoring.scoringInfo
            sc.mTrackName, sc.mSession, sc.mNumVehicles, sc.mLapDist = b"Test", 10, 1, 1000
            sc.mCurrentET, sc.mTrackTemp, sc.mAmbientTemp, sc.mAvgPathWetness = et, temp, 20, 0.25
            sm.telemetry.activeVehicles, sm.telemetry.playerHasVehicle = 1, True
            t, s = sm.telemetry.telemInfo[0], sm.scoring.vehScoringInfo[0]
            s.mDriverName, s.mIsPlayer = b"Me", True
            t.mElapsedTime, t.mLapNumber, t.mLapStartET = et, lap, 1.0
            for w in t.mWheel:
                w.mWear = wear
            return sm

    return Fake


class Recorder(unittest.TestCase):
    def run_recorder(self, frames):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        real = record.L.LmuSharedMemory
        record.L.LmuSharedMemory = fake_game(frames)
        self.addCleanup(setattr, record.L, "LmuSharedMemory", real)
        self.assertEqual(quiet(record.main, ["--out", d.name, "--hz", "500"]), 0)
        return Path(d.name)

    def test_restart_makes_a_second_file(self):
        out = self.run_recorder([(e, 1, 1.0, 30) for e in (10, 20, 30, 1, 11)])
        recs = [p for p in out.glob("*.csv.gz") if "chassis" not in p.name]
        self.assertEqual(len(recs), 2)
        self.assertEqual(len(analyze.expand_inputs([str(out)])), 2)      # chassis files are not sessions

    def test_small_clock_correction_keeps_the_file(self):
        out = self.run_recorder([(e, 1, 1.0, 30) for e in (10, 20, 18, 30)])
        self.assertEqual(len(list(out.glob("*.metadata.json"))), 1)

    def test_weather_every_five_seconds(self):
        out = self.run_recorder([(e, 1, 1.0, 25 + e) for e in range(1, 13)])
        rows = lmu_laps.read_weather(next(out.glob("*.weather.csv")))
        self.assertEqual([r["session_et"] for r in rows], [1, 6, 11])
        self.assertEqual([r["track_temp"] for r in rows], [26, 31, 36])
        self.assertIn("wet track up to 25%", lmu_laps.weather_text(lmu_laps.weather_summary(rows)))


class Laps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        quiet(make_demo.main, ["--out", cls.dir.name, "--laps", "6", "--stint", "--hz", "20"])
        cls.rec = Path(analyze.expand_inputs([cls.dir.name])[0])
        cls.data = lmu_laps.scan(cls.rec, 4000.0, ["A", "B", "C", "D"], CUTS, "Demo_Mid")
        cls.laps = cls.data["drivers"]["Demo_Mid"]["laps"]

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_segments_add_up_to_the_lap(self):
        self.assertEqual(len(self.laps), 5)          # the last lap has no finish line crossing
        for l in self.laps:
            self.assertAlmostEqual(sum(l["seg"]), l["time"], places=2)

    def test_wear_and_pace(self):
        s, = lmu_laps.stints(self.laps, 0.6)
        for got, want in zip(s["wear"], (0.012, 0.009, 0.010, 0.008)):
            self.assertAlmostEqual(got, want, places=3)
        self.assertEqual(s["worst"], 0)
        self.assertAlmostEqual(s["laps_left"], (1 - 5 * 0.012 - 0.6) / 0.012, delta=0.5)
        self.assertGreater(self.laps[-1]["track_temp"], self.laps[0]["track_temp"])

    def test_slope_ignores_one_traffic_lap(self):
        pts = [(n, 100 + 0.1 * n) for n in range(10)]
        pts[4] = (4, 104.0)
        self.assertAlmostEqual(lmu_laps.slope(pts), 0.1, places=2)
        self.assertIsNone(lmu_laps.slope(pts[:3]))

    def test_consistency_finds_the_weak_corner(self):
        base = dict(full=True, kind="fly", invalid=False)
        laps = [dict(base, time=40 + x, seg=[10, 10 + x, 10, 10]) for x in (0.0, 0.4, 0.5)]
        c = lmu_laps.consistency(laps, ["A", "B", "C", "D"])
        self.assertEqual(max(c["corners"], key=lambda k: k["loss"])["name"], "B")
        self.assertAlmostEqual(c["ideal"], 40.0)

    def test_pit_stop_starts_a_new_stint(self):
        laps = [dict(start=i, kind=k) for i, k in enumerate(("fly", "in", "out", "fly"))]
        lmu_laps._stints(laps)
        self.assertEqual([l["stint"] for l in laps], [1, 1, 2, 2])

    def test_new_tyres_in_the_pits(self):
        p = Path(self.dir.name) / "x.chassis.gz"
        wear = {1: (1.0, 0.95), 2: (0.95, 0.90), 3: (1.0, 0.96)}
        with gzip.open(p, "wt", newline="") as f:
            w = csv.DictWriter(f, record.CHASSIS_FIELDS, restval=0)
            w.writeheader()
            for lap, (a, b) in wear.items():
                for i in range(101):
                    w.writerow({"lap": lap, **{f"{x}_wear": a + (b - a) * i / 100 for x in lmu_laps.WH}})
        t = lmu_laps.scan_tyres(p)
        for lap, (a, b) in wear.items():
            self.assertAlmostEqual(t[lap]["w0"][0], a, places=2)
            self.assertAlmostEqual(t[lap]["w1"][0], b, places=2)

    def test_motec_file(self):
        out = Path(self.dir.name) / "motec"
        r = to_motec.export(self.rec, out, None, 20)
        b = r["ld"].read_bytes()
        u = lambda off, f="I": struct.unpack_from("<" + f, b, off)[0]
        self.assertEqual((u(0), u(86), b[158:166]), (64, r["channels"], b"Demo_Mid"))
        ptr, chans, end = u(8), {}, 0
        while ptr:
            data, n = u(ptr + 8), u(ptr + 12)
            self.assertEqual((u(ptr + 18, "H"), u(ptr + 20, "H"), u(ptr + 22, "H")), (7, 4, 20))
            chans[b[ptr + 32:ptr + 64].split(b"\0")[0].decode()] = struct.unpack_from(f"<{n}f", b, data)
            ptr, end = u(ptr + 4), data + 4 * n
        self.assertEqual(end, len(b))
        self.assertLess(max(chans["Ground Speed"]), 260)
        self.assertAlmostEqual(min(chans["Tyre Tread FL"]), 100 - 6 * 1.2, delta=0.1)
        self.assertEqual(r["ldx"].read_text(encoding="utf-8").count("<Marker "), 5)


class Engineer(unittest.TestCase):
    def test_restart_forgets_the_old_best(self):
        e = lmu_engineer.Engineer()
        e.feed({"session": "race", "et": 200, "time": 90})
        e.feed({"session": "race", "et": 95, "time": 95})
        self.assertEqual(e.best, 95)


if __name__ == "__main__":
    unittest.main()

"""Tests of the pedal measurements (throttle lifts, brake release, repeatability); no game needed.

Run:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import analyze           # noqa: E402
import lmu_laps          # noqa: E402
import lmu_technique     # noqa: E402
import make_demo         # noqa: E402

HZ = 100


def line(points):
    """[(time, value)] -> samples at HZ."""
    out, j = [], 0
    for i in range(int(points[-1][0] * HZ) + 1):
        t = i / HZ
        while t > points[j + 1][0]:
            j += 1
        (t0, a), (t1, b) = points[j], points[j + 1]
        out.append(a + (b - a) * (t - t0) / (t1 - t0))
    return out


BRAKE = [(0, 0), (2, 0), (2.1, 1), (3, 1), (4.5, 0), (15, 0)]
GAS = [(0, 1), (1.8, 1), (1.9, 0), (5, 0), (6.5, 1), (15, 1)]


def corner(brake=BRAKE, gas=GAS, gear=None, lap_end=99):
    n = 15 * HZ + 1
    v = line([(0, 70), (2, 70), (5, 25), (15, 70)])
    d = [0.0]
    for x in v[1:]:
        d.append(d[-1] + x / HZ)
    steer = line([(0, 0), (3, 0), (4.5, 0.4), (5.5, 0.4), (7, 0), (15, 0)])
    return lmu_technique.lap_corners([i / HZ for i in range(n)], d, v, line(gas), line(brake), steer,
                                     gear or [3] * n, lap_end)


class Corner(unittest.TestCase):
    def test_clean_corner(self):
        z, = corner()
        self.assertEqual((z["lifts"], z["again"]), ([], 0))
        self.assertAlmostEqual(z["rel"], 1.3, delta=0.05)        # 90% -> 5% of a 1.5 s release
        self.assertLess(z["drop"], 0.2)
        self.assertAlmostEqual(z["vmin"], 90, delta=0.5)
        self.assertAlmostEqual(z["brk"], 140, delta=2)
        self.assertFalse(lmu_technique.rough(z))

    def test_lift_on_exit(self):
        z, = corner(gas=[(0, 1), (1.8, 1), (1.9, 0), (5, 0), (6, .7), (6.3, .3), (7, 1), (15, 1)])
        self.assertEqual(len(z["lifts"]), 1)
        self.assertAlmostEqual(z["lifts"][0][1], 0.4, delta=0.03)

    def test_what_is_not_a_lift(self):
        up = [(0, 1), (1.8, 1), (1.9, 0), (5, 0), (6, .7)]
        shift = up + [(6.05, .3), (6.15, .7), (6.5, 1), (15, 1)]
        gears = [3] * 602 + [4] * 899
        for name, kw in {"trembling foot": dict(gas=up + [(6.1, .64), (6.4, 1), (15, 1)]),
                         "gear change": dict(gas=shift, gear=gears),
                         "long after the exit": dict(gas=up + [(6.4, 1), (9, 1), (9.3, .4), (10, 1), (15, 1)]),
                         "no return to throttle": dict(gas=up + [(6.4, 1), (7, 1), (7.2, 0), (15, 0)])}.items():
            with self.subTest(name):
                self.assertEqual(corner(**kw)[0]["lifts"], [])
        self.assertEqual(len(corner(gas=shift)[0]["lifts"]), 1)  # the same move without a gear change

    def test_brake_dumped_at_turn_in(self):
        z, = corner(brake=[(0, 0), (2, 0), (2.1, 1), (3.5, 1), (3.6, .1), (4.5, 0), (15, 0)])
        self.assertGreater(z["drop"], 0.8)
        self.assertTrue(lmu_technique.rough(z))

    def test_brake_pressed_again(self):
        z, = corner(brake=[(0, 0), (2, 0), (2.1, 1), (3, 1), (3.8, .3), (4, .5), (4.6, 0), (15, 0)])
        self.assertEqual(z["again"], 1)

    def test_brake_held_while_turning(self):
        z, = corner(brake=[(0, 0), (2, 0), (2.1, 1), (3, 1), (3.5, .25), (4.6, .25), (4.8, 0), (15, 0)])
        self.assertAlmostEqual(z["held"], 0.25, delta=0.02)

    def test_braking_after_the_line_belongs_to_the_next_lap(self):
        self.assertEqual(corner(lap_end=1.5), [])


class Session(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        with contextlib.redirect_stdout(io.StringIO()):
            make_demo.main(["--out", cls.dir.name, "--laps", "6", "--stint"])
        cls.rec = Path(analyze.expand_inputs([cls.dir.name])[0])

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def check(self):
        cuts = [0.0, 700.0, 1250.0, 1850.0, 2500.0, 3100.0, 4000.0]
        d = lmu_laps.scan(self.rec, 4000.0, list("ABCDEF"), cuts, "Demo_Mid")
        self.assertFalse(any("tech" in l for l in d["drivers"]["Demo_Fast"]["laps"]))
        s = lmu_technique.summary(lmu_laps.clean_laps(d["drivers"]["Demo_Mid"]["laps"]), d["names"], cuts)
        c = {x["name"]: x for x in s["corners"]}
        self.assertEqual(list(c), list("ABCDEF"))
        # bledy wpisane w make_demo.pedals, 5 pelnych okrazen
        self.assertEqual([x["lift_laps"] for x in c.values()], [0, 2, 0, 0, 0, 0])
        self.assertEqual([x["sudden"] for x in c.values()], [0, 0, 0, 3, 0, 0])
        self.assertEqual([x["again"] for x in c.values()], [0, 0, 0, 0, 2, 0])
        self.assertGreater(c["F"]["brk_sd"], 8)
        self.assertLess(c["C"]["brk_sd"], 2)
        self.assertEqual((s["laps"], s["brakings"], s["rough"], s["run"]), (5, 30, 5, 1))

    def test_from_chassis_file(self):
        self.check()

    def test_from_the_main_recording_when_there_is_no_chassis_file(self):
        p = lmu_laps.sidecar(self.rec, ".chassis.csv.gz")
        away = p.rename(p.with_name("away"))
        try:
            self.check()
        finally:
            away.rename(p)


if __name__ == "__main__":
    unittest.main()

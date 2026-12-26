"""Core tests: no game, no personal recordings (synthetic data from make_demo).

Run:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import csv
import gzip
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import analyze            # noqa: E402
import brakeassist        # noqa: E402
import copilot            # noqa: E402
import lmu_chart          # noqa: E402
import lmu_gamerec        # noqa: E402
import lmu_io             # noqa: E402
import lmu_setup          # noqa: E402
import record             # noqa: E402
import lmu_shm            # noqa: E402
import make_demo          # noqa: E402
import track_analysis     # noqa: E402

TRACK = "Demo Raceway (SYNTHETIC)"


def _quiet(fn, *a, **kw):
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


class Demo:
    """One synthetic qualifying session (3 drivers x 3 laps), created once."""
    dir = None
    rec = None

    @classmethod
    def get(cls):
        if cls.dir is None:
            cls.dir = Path(tempfile.mkdtemp(prefix="lmu_tests_"))
            _quiet(make_demo.main, ["--out", str(cls.dir / "rec"), "--laps", "3"])
            cls.rec = sorted((cls.dir / "rec").glob("*.csv.gz"))[-1]
        return cls

    @classmethod
    def meta(cls):
        return json.loads(cls.rec.with_name(cls.rec.name[:-7] + ".metadata.json").read_text(encoding="utf-8"))

    @classmethod
    def laps(cls):
        laps, L = track_analysis.scan_track(TRACK, [(cls.rec, cls.meta())])
        return sorted(laps, key=lambda l: l["duration"]), L

    @classmethod
    def flagged(cls, rule):
        """Copy of the demo recording with lap_invalid set where rule(row) is true."""
        dst = cls.dir / "flag" / f"flag_{len(list((cls.dir / 'flag').glob('*.csv.gz'))) if (cls.dir / 'flag').exists() else 0}_{cls.rec.name}"
        dst.parent.mkdir(exist_ok=True)
        shutil.copy(cls.rec.with_name(cls.rec.name[:-7] + ".metadata.json"),
                    dst.with_name(dst.name[:-7] + ".metadata.json"))
        with gzip.open(cls.rec, "rt", encoding="utf-8") as fi, \
                gzip.open(dst, "wt", encoding="utf-8", newline="") as fo:
            rd = csv.DictReader(fi)
            w = csv.DictWriter(fo, fieldnames=rd.fieldnames, lineterminator="\n")
            w.writeheader()
            for r in rd:
                if rule(r):
                    r["lap_invalid"] = "1"
                w.writerow(r)
        return dst


def tearDownModule():
    if Demo.dir:
        shutil.rmtree(Demo.dir, ignore_errors=True)


# ---------------------------------------------------------------- shared memory layout
class SharedMemoryLayout(unittest.TestCase):
    def test_sizes_match_lmu_1_42(self):
        import ctypes
        self.assertEqual(lmu_shm.SIZE, 324820)
        self.assertEqual(ctypes.sizeof(lmu_shm.TelemInfoV01), 1888)
        self.assertEqual(ctypes.sizeof(lmu_shm.VehicleScoringInfoV01), 584)
        self.assertEqual(lmu_shm.SharedMemoryScoringData.vehScoringInfo.offset, 560)

    def test_real_dump_if_present(self):
        dump = Path("C:/soa1/local/lmu-spoof/data/shm_track.bin")
        if not dump.exists():
            self.skipTest("no shared memory dump on this machine")
        sm = lmu_shm.parse_dump(str(dump))
        vs = lmu_shm.vehicles(sm)
        self.assertEqual(len(vs), 44)
        self.assertEqual(vs[0]["driver"], "Tom Gamble")


# ---------------------------------------------------------------- reading recordings
class CutOffRecording(unittest.TestCase):
    def test_truncated_gzip_reads_up_to_the_cut(self):
        d = Path(tempfile.mkdtemp())
        try:
            p = d / "cut.csv.gz"
            with gzip.open(p, "wt", encoding="utf-8", newline="") as f:
                f.write("a,b\n")
                for i in range(20000):
                    f.write(f"{i},{i * 2}\n")
            raw = p.read_bytes()
            p.write_bytes(raw[: int(len(raw) * 0.7)])            # writer killed: no gzip end
            with self.assertRaises(EOFError):
                with gzip.open(p, "rt") as f:
                    f.read()
            import contextlib
            import io
            with contextlib.redirect_stderr(io.StringIO()):
                with lmu_io.open_csv(p) as f:
                    rows = list(csv.DictReader(f))
            self.assertGreater(len(rows), 1000)
            last = rows[-1]
            self.assertEqual(int(last["b"]), int(last["a"]) * 2)  # no half line at the end
        finally:
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- analysis
class SessionAnalysis(unittest.TestCase):
    def run_analyze(self, src, out):
        rc = _quiet(analyze.main, [str(src), "--out", str(out), "--top", "3", "--no-html"])
        self.assertEqual(rc, 0)
        return json.loads((out / "summary.json").read_text(encoding="utf-8"))

    def test_demo_session(self):
        D = Demo.get()
        s = self.run_analyze(D.rec, D.dir / "an")
        names = [d["name"] for d in s["drivers"]]
        self.assertEqual(names, ["Demo_Aliens", "Demo_Fast", "Demo_Mid"])
        self.assertAlmostEqual(s["drivers"][0]["lap_time_s"], 107.4, delta=0.2)
        self.assertEqual(len(s["braking"]), 6)
        for f in ("traces.csv", "braking.csv", "best_laps.csv"):
            self.assertTrue((D.dir / "an" / f).exists(), f)

    def test_invalid_lap_is_skipped(self):
        D = Demo.get()
        src = D.flagged(lambda r: r["driver"] == "Demo_Aliens" and r["lap"] == "3"
                        and float(r["car_et"]) - float(r["lap_start_et"]) > 5)
        s = self.run_analyze(src, D.dir / "an_flag")
        best = {d["name"]: d for d in s["drivers"]}
        self.assertEqual(s["drivers"][0]["name"], "Demo_Fast")
        self.assertNotEqual(best["Demo_Aliens"]["lap"], 3)

    def test_flag_just_after_the_line_is_ignored(self):
        D = Demo.get()
        src = D.flagged(lambda r: r["driver"] == "Demo_Aliens" and r["lap"] == "3"
                        and float(r["car_et"]) - float(r["lap_start_et"]) < 1)
        s = self.run_analyze(src, D.dir / "an_leak")
        self.assertEqual(s["drivers"][0]["name"], "Demo_Aliens")
        self.assertEqual(s["drivers"][0]["lap"], 3)

    def test_track_scan_skips_invalid_laps(self):
        D = Demo.get()
        src = D.flagged(lambda r: r["driver"] == "Demo_Aliens" and r["lap"] == "3"
                        and float(r["car_et"]) - float(r["lap_start_et"]) > 5)
        laps, _L = track_analysis.scan_track(TRACK, [(src, D.meta())])
        self.assertFalse(any(l["driver"] == "Demo_Aliens" and l["lap"] == 3 for l in laps))


# ---------------------------------------------------------------- co-pilot
class Callouts(unittest.TestCase):
    def test_boards(self):
        cases = {146: (150, "exact", "brake one fifty"), 140: (150, "late", "late one fifty"),
                 165: (150, "early", "early one fifty"), 180: (200, "late", "late two hundred"),
                 60: (50, "early", "early fifty"), 30: (50, "late", "late fifty")}
        for dist, want in cases.items():
            self.assertEqual(copilot.board_call(dist), want, dist)

    def test_force_and_polish(self):
        self.assertEqual(copilot.board_call(140, "en", "light")[2], "light one fifty late")
        self.assertEqual(copilot.board_call(150, "en", "hard")[2], "hard one fifty")
        self.assertEqual(copilot.board_call(165, "pl", "medium")[2], "średnio 150 wcześnie")

    def demo_ref(self):
        laps, L = Demo.get().laps()
        lap = laps[0]
        s = copilot.lap_samples(lap, L)
        self.assertTrue(s)
        return lap, s, L

    def test_braking_zones_match_the_demo_corners(self):
        lap, s, L = self.demo_ref()
        zones = copilot.find_brake_points(s, L)
        self.assertEqual(len(zones), len(make_demo.CORNERS))
        for z in zones:
            # make_demo reaches the corner's minimum speed 80 m before its nominal apex
            near = min(abs(z["apex_d"] - (c[0] - 80)) for c in make_demo.CORNERS)
            self.assertLess(near, 25, z)
            self.assertLess(z["brake_d"], z["apex_d"] + (L if z["apex_d"] < z["brake_d"] else 0))
            self.assertIn(z["force"], ("light", "medium", "hard"))
            self.assertEqual(z["source"], "pedal")

    def test_callout_and_beep_timing(self):
        lap, s, L = self.demo_ref()
        zones = copilot.find_brake_points(s, L)
        for n, z in enumerate(zones, 1):
            z.update(n=n, phrase=f"p{n}", dur=1.0)
        fired = []

        class Rec:
            def play(self, path):
                fired.append((cur["d"], cur["v"], Path(path).name))

        cur = {}
        cp = copilot.Copilot(zones, L, {f"p{n}": Path(f"p{n}.wav") for n in range(1, 9)}, 1.0,
                             copilot.make_signals("point"), Rec(), log=lambda m: None)
        # one lap starting mid-lap (at 2000 m), so every zone is approached exactly once
        by_t = sorted(s, key=lambda x: x[4])
        i0 = next(i for i, x in enumerate(by_t) if x[0] > 2000)
        for d, v, *_ in by_t[i0:] + by_t[:i0]:
            cur.update(d=d, v=v)
            cp.update(d, v)
        fired.sort(key=lambda f: (f[0] - 2000) % L)
        voices = [f for f in fired if f[2].startswith("p")]
        beeps = [f for f in fired if f[2].startswith("beep")]
        self.assertEqual(len(voices), len(zones))
        self.assertEqual(len(beeps), len(zones))
        order = sorted(zones, key=lambda z: (z["brake_d"] - 2000) % L)
        voices = [f for f in fired if f[2].startswith("p")]
        beeps = [f for f in fired if f[2].startswith("beep")]
        for (d, v, name), z in zip(voices, order):
            lead = ((z["brake_d"] - d) % L) / v
            self.assertAlmostEqual(lead, 2.0, delta=0.25, msg=name)     # 1.0 s callout + 1.0 s margin
        for (d, v, _n), z in zip(beeps, order):
            self.assertLess(abs((z["brake_d"] - d + L / 2) % L - L / 2), 8)  # beep at the point


# ---------------------------------------------------------------- brake assist
class BrakeAssist(unittest.TestCase):
    def test_trace_only_in_selected_zones_scaled(self):
        laps, L = Demo.get().laps()
        ref = {**laps[0], "track_len": L}
        full, zones, _ = brakeassist.build_trace(ref, None, 1.0)
        part, _z, _ = brakeassist.build_trace(ref, {1}, 0.5)
        self.assertGreater(max(full), 0.9)
        z1 = zones[0]
        inside = range(int((z1["brake_d"] - 4) // 2), int((z1["end_d"] + 10) // 2) + 1)
        self.assertAlmostEqual(max(part[k] for k in inside), max(full[k] for k in inside) * 0.5, delta=0.01)
        outside = [v for k, v in enumerate(part) if k not in inside]
        self.assertEqual(max(outside), 0.0)


# ---------------------------------------------------------------- charts
class LineStyles(unittest.TestCase):
    def test_roundtrip_and_kw(self):
        st = {}
        lmu_chart.set_style(st, "X", {"color": "#ff0000", "dash": "dashed", "alpha": 0.5, "width": 2.0})
        s = lmu_chart.style_of(st, "X")
        kw = lmu_chart.line_kw(s, "#2a78d6", 1.5)
        self.assertEqual(kw["fill"], "#ff0000")
        self.assertEqual(kw["dash"], lmu_chart.DASHES["dashed"])
        self.assertAlmostEqual(kw["width"], 3.0)
        self.assertAlmostEqual(kw["alpha"], 0.5)
        lmu_chart.set_style(st, "X", None)
        self.assertEqual(st["line_styles"], {})
        self.assertNotIn("alpha", lmu_chart.line_kw(lmu_chart.style_of(st, "X"), "#2a78d6", 1))

    def test_dash_split(self):
        segs = lmu_chart._dashed([(0, 0), (100, 0)], [10, 5])
        self.assertEqual(len(segs), 7)
        self.assertAlmostEqual(segs[0][-1][0] - segs[0][0][0], 10)


# ---------------------------------------------------------------- game import rule
class GameImportRule(unittest.TestCase):
    def test_full_lap_without_lap_time(self):
        L = 5000.0
        ldt = [i * 0.1 for i in range(2000)]
        ldv = [min(L, (t % 100) * 50) for t in ldt]                 # one lap = 100 s
        laps = [(0.0, 0), (100.0, 1), (200.0, 2)]
        self.assertTrue(lmu_gamerec._has_full_lap([(0.0, 0.0)], laps, (ldt, ldv)))
        self.assertFalse(lmu_gamerec._has_full_lap([(0.0, 0.0)], [(0.0, 0)], (ldt, ldv)))
        self.assertTrue(lmu_gamerec._has_full_lap([(100.0, 98.5)], [(0.0, 0)], None))


class TrackFolders(unittest.TestCase):
    """Nazwa toru z gry -> folder setupow w UserData/player/Settings."""

    FOLDERS = ["Bahrain", "Circuit De Barcelona", "Circuit Of The Americas", "Daytonarc", "Fuji",
               "Imola", "Indianapolis Road Course", "Interlagos", "Lagunaseca", "Lemans", "Longbeach",
               "Monza", "Paulricard", "Portimao", "Qatar", "Road Atlanta", "Sebring", "Silverstone",
               "Silverstone_International", "Silverstone_National", "Silverstonewec", "Spa",
               "Watkins Glen International", "Watkinsglen Short"]
    CASES = {
        "Circuit de Barcelona": "Circuit De Barcelona",
        "Circuit of the Americas": "Circuit Of The Americas",
        "Algarve International Circuit": "Portimao",
        "Autódromo José Carlos Pace": "Interlagos",
        "Circuit de Spa-Francorchamps": "Spa",
        "Paul Ricard - 1A": "Paulricard",
        "Silverstone Grand Prix Circuit - ELMS": "Silverstone",
        "Silverstone National Circuit": "Silverstone_National",
        "Daytona International Speedway Road Course": "Daytonarc",
        "Indianapolis Motor Speedway Road Course": "Indianapolis Road Course",
        "WeatherTech Raceway Laguna Seca": "Lagunaseca",
        "Grand Prix of Long Beach": "Longbeach",
        "Michelin Raceway Road Atlanta": "Road Atlanta",
        "Watkins Glen International": "Watkins Glen International",
        "Watkins Glen International - Short": "Watkinsglen Short",
    }

    def test_folders(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            for f in self.FOLDERS:
                (tmp / "Settings" / f).mkdir(parents=True)
            old = lmu_setup._player_dir
            lmu_setup._player_dir = tmp
            try:
                for track, want in self.CASES.items():
                    self.assertEqual(lmu_setup.track_folder(track).name, want, track)
            finally:
                lmu_setup._player_dir = old
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_same_track(self):
        self.assertFalse(lmu_gamerec._same_track("Circuit de Barcelona", "Circuit of the Americas"))
        self.assertTrue(lmu_gamerec._same_track("Paul_Ricard_-_1A", "Paul Ricard - 1A"))


class SetupClassCheck(unittest.TestCase):
    """Online gra nie odswieza TempModFile.svm - setup innego auta nie moze trafic do nagrania."""

    def check(self, cls, veh):
        w = record.SessionWriter.__new__(record.SessionWriter)
        w.meta = {"vehicles": [{"class": cls, "is_player": True}]}
        return w.setup_matches(f'VehicleClassSetting="{veh}"\n')[0]

    def test_classes(self):
        self.assertTrue(self.check("LMP2_ELMS", "ELMS2025 LMP2_ELMS Oreca_07"))
        self.assertTrue(self.check("LMP2_ELMS", "LMP2_ELMS"))
        self.assertFalse(self.check("LMP2_ELMS", "GTE GTE_Corvette_C8.R WEC2023"))
        self.assertFalse(self.check("GT3", "ELMS2025 LMP2_ELMS Oreca_07"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

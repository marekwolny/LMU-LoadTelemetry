"""Tests on your own recordings (records/). Skipped when there are none (e.g. on GitHub).

Run:  python -m unittest tests.test_real_data -v      (a few minutes: it reads real sessions)
All outputs go to a temporary folder; records/ and analysis/ are only read.
"""

from __future__ import annotations

import contextlib
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
REC = ROOT / "records"
OUT = Path(tempfile.mkdtemp(prefix="lmu_real_"))


def newest(pattern, exclude=("chassis",)):
    fs = [f for f in sorted(glob.glob(str(REC / pattern)), key=os.path.getmtime, reverse=True)
          if not any(x in f for x in exclude)]
    return Path(fs[0]) if fs else None


def meta(p):
    return json.loads(p.with_name(p.name[:-7] + ".metadata.json").read_text(encoding="utf-8"))


def run(args, timeout=900):
    r = subprocess.run([sys.executable, *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, cwd=ROOT,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if r.returncode != 0:
        raise AssertionError(f"{args[0]} rc={r.returncode}: {(r.stderr or r.stdout)[-400:]}")
    return r.stdout


APP_REC = newest("*.csv.gz", ("chassis", "_game")) if REC.exists() else None
GAME_REC = newest("*_game.csv.gz") if REC.exists() else None
CHASSIS = None
if APP_REC:
    c = APP_REC.with_name(APP_REC.name[:-7] + ".chassis.csv.gz")
    CHASSIS = c if c.exists() else newest("*.chassis.csv.gz", ())


def tearDownModule():
    shutil.rmtree(OUT, ignore_errors=True)


@unittest.skipUnless(APP_REC, "no recordings in records/")
class RealSessions(unittest.TestCase):
    def analyze(self, src, name):
        od = OUT / name
        run(["analyze.py", str(src), "--out", str(od), "--top", "8"])
        for f in ("summary.json", "report.html", "traces.csv", "braking.csv", "best_laps.csv"):
            self.assertTrue((od / f).exists(), f)
        return od, json.loads((od / "summary.json").read_text(encoding="utf-8"))

    def test_app_recording(self):
        import lmu_view
        import lmu_coach
        od, s = self.analyze(APP_REC, "app")
        self.assertGreaterEqual(len(s["drivers"]), 1)
        a = lmu_view.Analysis(od)
        me = next((d for d in a.drivers if "marek" in d.lower()), a.drivers[-1])
        lmu_coach.plan(a, me, a.reference if a.reference != me else None)

    @unittest.skipUnless(GAME_REC, "no game imports")
    def test_game_import(self):
        _od, s = self.analyze(GAME_REC, "game")
        self.assertEqual(len(s["drivers"]), 1)

    def test_track_analysis(self):
        track = meta(APP_REC)["track"]
        run(["track_analysis.py", "--track", track, "--player", "Marek", "--out", str(OUT / "track")])
        self.assertTrue((OUT / "track" / "report.html").exists())

    def test_copilot(self):
        track = meta(APP_REC)["track"]
        out = run(["copilot.py", "--track", track, "--zones"])
        self.assertTrue(any(l.strip().startswith("H1") for l in out.splitlines()), out[-300:])
        out = run(["copilot.py", "--track", track, "--simulate", "--mute", "--signal", "countdown"])
        self.assertIn("before)", out)

    def test_fuel_classes_setups(self):
        import lmu_classes
        import lmu_fuel
        import lmu_setup
        self.assertIn("laps", lmu_fuel.scan(APP_REC, None))
        rows = lmu_classes.scan(APP_REC)
        self.assertTrue(rows)
        lmu_classes.merge([(APP_REC.name, rows)])
        lmu_setup.library()

    @unittest.skipUnless(CHASSIS, "no chassis recording")
    def test_handling_and_lockups(self):
        import lmu_handling
        import lmu_lockups
        r = lmu_handling.analyze(CHASSIS, float(meta(APP_REC)["track_length_m"]))
        self.assertIn("corners", r)
        self.assertIn("events", lmu_lockups.analyze(CHASSIS))

    def test_tinypedal_export(self):
        run(["to_tinypedal.py", str(APP_REC), "--out", str(OUT / "tp")])
        self.assertTrue(list((OUT / "tp").glob("*.tplap")))

    def test_game_import_queue(self):
        import lmu_gamerec
        lmu_gamerec.pending(REC, ROOT / "analysis" / "_imported.json")


@unittest.skipUnless(APP_REC and os.environ.get("CI") is None, "GUI test needs recordings and a desktop")
class GuiSmoke(unittest.TestCase):
    """Opens the app, visits sessions and every viewer tab, the co-pilot and brake assist windows."""

    def test_app_windows(self):
        import time
        import tkinter as tk
        import traceback
        settings = ROOT / "lmu_app_settings.json"
        backup = OUT / "settings_backup.json"
        if settings.exists():
            shutil.copy(settings, backup)
        errors = []
        try:
            import lmu_app
            root = tk.Tk()
            root.withdraw()
            root.report_callback_exception = lambda *e: errors.append(
                "".join(traceback.format_exception(*e))[-500:])
            with contextlib.redirect_stderr(io.StringIO()):
                app = lmu_app.LmuApp(root)

                def pump(sec):
                    t = time.time()
                    while time.time() - t < sec:
                        root.update()
                        time.sleep(0.03)

                pump(1)
                items = []
                for top in app.lib.get_children():
                    items += [top] + list(app.lib.get_children(top))[:1]
                for iid in items[:6]:
                    app._select(iid)
                    pump(0.3)
                    for t in range(app.vnb.index("end")):
                        try:
                            app.vnb.select(t)
                            app._on_view_tab()
                        except tk.TclError:
                            pass
                        pump(0.4)
                pump(3)
                app.main_nb.select(1)
                app._on_main_tab()
                t = time.time()
                while app.stats.data is None and time.time() - t < 120:
                    pump(0.2)
                self.assertIsNotNone(app.stats.data, "stats did not load")
                for t in range(app.stats.nb.index("end")):
                    app.stats.nb.select(t)
                    pump(0.6)
                pump(3)                         # disk usage is measured in the background
                app.main_nb.select(0)
                app.open_copilot()
                pump(1)
                app.copilot.hide()
                app.open_assist()
                pump(1)
                app.assist.hide()
                pump(0.5)
            root.destroy()
        finally:
            if backup.exists():
                shutil.copy(backup, settings)
        self.assertEqual(errors, [], "\n".join(errors))


if __name__ == "__main__":
    unittest.main(verbosity=2)

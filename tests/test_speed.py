"""Tests of the faster readers and of the background worker processes.

Run:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import csv
import gzip
import io
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import analyze           # noqa: E402
import lmu_fuel          # noqa: E402
import lmu_work          # noqa: E402
import make_demo         # noqa: E402
import track_analysis    # noqa: E402


class Columns(unittest.TestCase):
    TEXT = 'a,b,c\n1,2,3\n\n"x,y",5,6\n7\n8,9,10,11\n'

    def test_same_as_dictreader(self):
        for names in (("c", "a"), ("b",), ("b", "nope"), ("a", "b", "c")):
            want = [tuple(r.get(n) for n in names) for r in csv.DictReader(io.StringIO(self.TEXT))]
            self.assertEqual(list(analyze.columns(io.StringIO(self.TEXT), *names)), want)

    def test_empty_file(self):
        self.assertEqual(list(analyze.columns(io.StringIO(""), "a", "b")), [])


class Worker(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.restart)

    def restart(self):
        lmu_work.stop()
        lmu_work._closed = False

    def test_result_and_reuse_of_the_process(self):
        self.assertEqual(lmu_work.call("analyze", "fmt_lap", 61.5), "1:01.500")
        self.assertEqual(lmu_work.call("analyze", "fnum", "x", 7), 7)
        self.assertEqual(len(lmu_work._all), 1)

    def test_error_comes_back(self):
        with self.assertRaises(FileNotFoundError):
            lmu_work.call("gzip", "open", "/no/such/file.gz")
        self.assertEqual(lmu_work.call("analyze", "fnum", "2"), 2.0)     # and the process still works

    def test_works_without_processes(self):
        with mock.patch.object(lmu_work, "_start", side_effect=OSError):
            self.assertEqual(lmu_work.call("analyze", "fnum", "2"), 2.0)

    def test_killed_process_does_not_lose_the_answer(self):
        lmu_work.call("analyze", "fnum", "1")
        lmu_work._all[0].kill()
        self.assertEqual(lmu_work.call("analyze", "fnum", "3"), 3.0)

    def test_newest_request_goes_first(self):
        done, go = [], threading.Event()

        def fake(module, name, args):
            if args[0] == 0:
                go.wait(5)
            done.append(args[0])

        with mock.patch.object(lmu_work, "WORKERS", 1), mock.patch.object(lmu_work, "_start", side_effect=OSError), \
                mock.patch.object(lmu_work, "_here", fake):
            ts = []
            for i in range(4):
                ts.append(threading.Thread(target=lmu_work.call, args=("m", "f", i)))
                ts[-1].start()
                time.sleep(0.05)
            go.set()
            for t in ts:
                t.join(5)
        self.assertEqual(done, [0, 3, 2, 1])

    def test_stop_ends_running_work(self):
        out = []

        def job():
            try:
                lmu_work.call("time", "sleep", 60)
            except lmu_work.Stopped:
                out.append("stopped")

        t = threading.Thread(target=job)
        t.start()
        end = time.time() + 10
        while not lmu_work._all and time.time() < end:
            time.sleep(0.02)
        proc = lmu_work._all[0]
        lmu_work.stop()
        t.join(5)
        self.assertEqual(out, ["stopped"])
        self.assertIsNotNone(proc.poll())


class Recordings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        with contextlib.redirect_stdout(io.StringIO()):
            make_demo.main(["--out", cls.tmp.name, "--hz", "10"])
        cls.rec = sorted(p for p in cls.dir.glob("*.csv.gz") if "." not in p.name[:-7])[0]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_track_analysis_reads_a_recording_once(self):
        meta = analyze.meta_for(str(self.rec))
        with analyze.open_csv(str(self.rec)) as fh:
            track = next(analyze.columns(fh, "track"))[0]
        job = self.rec, meta, track, float(meta["track_length_m"])
        with mock.patch.object(track_analysis, "ANALYSIS", self.dir), \
                contextlib.redirect_stdout(io.StringIO()):
            first = track_analysis.cached_file(*job)
            with mock.patch.object(track_analysis, "scan_file", side_effect=AssertionError("read again")):
                again = track_analysis.cached_file(*job)
            with mock.patch.object(track_analysis, "scan_file", return_value={"laps": []}) as scan:
                track_analysis.cached_file(*job[:3], job[3] + 1)       # other settings = read again
                scan.assert_called_once()
        self.assertTrue(first["laps"])
        self.assertEqual(again["laps"], first["laps"])

    def test_fuel_survives_a_cut_row(self):
        """The PC lost power while recording: the last row ends before the driver column."""
        with gzip.open(self.rec, "rt", encoding="utf-8", newline="") as fh:
            text = fh.read()
        cut = self.dir / "cut.csv.gz"
        with gzip.open(cut, "wt", encoding="utf-8", newline="") as fh:
            fh.write(text + "123.4,1\n")
        lmu_fuel.scan(cut, None)


if __name__ == "__main__":
    unittest.main()

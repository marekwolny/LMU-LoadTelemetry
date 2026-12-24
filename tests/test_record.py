"""Nagrywanie: szybka sciezka zapisu i kopiowania daje te same dane co prosta."""

import csv
import ctypes
import gzip
import tempfile
import unittest
from pathlib import Path

import lmu_shm as L
import record as R


def game(cars=5):
    sm = L.SharedMemoryObjectOut()
    si = sm.scoring.scoringInfo
    si.mTrackName, si.mSession, si.mNumVehicles, si.mCurrentET = b"Test", 10, cars, 12.5
    sm.telemetry.activeVehicles, sm.telemetry.playerHasVehicle = cars, True
    for i in range(cars):
        t, s = sm.telemetry.telemInfo[i], sm.scoring.vehScoringInfo[i]
        t.mID = s.mID = i + 7
        t.mTrackName, t.mVehicleName, s.mDriverName = b"Test", b"Car", b"Driver %d" % i
        t.mElapsedTime, t.mPos.x, t.mFuel, s.mLapDist, s.mBestLapTime = 3.25, i * 1.5, 40 - i, 100 * i, 90 + i
    return sm


class Memory(L.LmuSharedMemory):
    """Podlaczenie do bufora zamiast do gry."""

    def __init__(self, sm):
        self._mm = bytes(sm)


class Snapshot(unittest.TestCase):
    def test_partial_copy_has_every_car(self):
        for cars in (0, 5, L.MAX_VEHICLES):
            sm = game(cars)
            got = Memory(sm).snapshot()
            self.assertEqual(R.vehicles_full(got), R.vehicles_full(sm))
            self.assertEqual(R.build_meta(got, 0), R.build_meta(sm, 0))
            self.assertEqual(bytes(got.scoring.scoringInfo), bytes(sm.scoring.scoringInfo))
        self.assertEqual(ctypes.sizeof(got), L.SIZE)


class Cars(unittest.TestCase):
    def test_unchanged_car_is_reused_and_changed_one_read_again(self):
        sm, seen = game(), {}
        a = R.vehicles_full(sm, seen)
        sm.telemetry.telemInfo[1].mElapsedTime = 3.5
        sm.telemetry.telemInfo[1].mFuel = 11
        sm.scoring.vehScoringInfo[2].mPlace = 9
        b = R.vehicles_full(sm, seen)
        self.assertEqual(b, R.vehicles_full(sm))
        self.assertIs(a[0], b[0])
        self.assertIsNot(a[1], b[1])


class Rows(unittest.TestCase):
    def test_fast_row_equals_field_by_field(self):
        sm = game()
        sm.scoring.vehScoringInfo[1].mDriverName = 'Jan "Quick", Nowak'.encode()
        sm.telemetry.telemInfo[2].mFuel = float("nan")
        sm.scoring.vehScoringInfo[3].mID = 99               # auto bez scoringu
        sm.scoring.vehScoringInfo[4].mDriverName = "Łukasz Finnan".encode()
        rows = [R.row_from_vehicle(v, sm, 1.0) for v in R.vehicles_full(sm)]
        with tempfile.TemporaryDirectory() as d:
            w = R.SessionWriter(d, "Test", 10, {})
            for r in rows:
                w.write(r)
            w.close()
            with gzip.open(next(Path(d).glob("*race.csv.gz")), "rt", encoding="utf-8", newline="") as f:
                got = list(csv.reader(f))
        want = [[str(R.fmt(r.get(k))) for k in R.FIELDS] for r in rows]
        self.assertEqual(got, [R.FIELDS, *want])


if __name__ == "__main__":
    unittest.main()

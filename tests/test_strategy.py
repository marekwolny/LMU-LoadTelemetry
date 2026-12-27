"""Strategia wyscigu: plan, pomiar postojow, oszczedzanie, inzynier z postojami, dane z gry."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import analyze            # noqa: E402
import lmu_engineer       # noqa: E402
import lmu_gameapi        # noqa: E402
import lmu_laps           # noqa: E402
import lmu_shm            # noqa: E402
import lmu_strategy as S  # noqa: E402
import make_demo          # noqa: E402
import record             # noqa: E402

CAR = dict(pace=100.0, fuel=5.0, tank=75.0, margin=0.0, lane=40.0, rate=2.5, tyres=12.0, wear=0.0)


class Plan(unittest.TestCase):
    def check(self, p, r):
        """Zasady, ktore musi spelniac kazdy plan."""
        self.assertEqual(sum(s["laps"] for s in r["stints"]), r["n"])
        for s in r["stints"]:
            self.assertLessEqual(s["laps"], s["cap"])
            if s["stop"]:
                x = s["stop"]
                self.assertLessEqual(x["first"], x["last"])
                self.assertLessEqual(x["fuel"], p["tank"] + 1e-6)

    def test_fuel_is_split_between_stops(self):
        r = S.plan(dict(CAR, laps=62))
        self.check(CAR, r)
        self.assertEqual([x["lap"] for x in r["stops"]], [15, 30, 45, 60])
        self.assertEqual([x["fuel"] for x in r["stops"]], [75, 75, 75, 10])
        self.assertEqual([x["first"] for x in r["stops"]], [2, 17, 32, 47])
        self.assertAlmostEqual(r["time"], 6200 + 4 * 40 + 235 / 2.5)

    def test_every_lap_has_fuel(self):
        for margin in (0, 0.5, 1):
            for laps in (5, 14, 15, 16, 61, 217):
                p = dict(CAR, laps=laps, margin=margin, formation=0.5)
                r = S.plan(p)
                self.check(p, r)
                burnt = (laps + 0.5) * p["fuel"]
                self.assertGreaterEqual(r["stints"][0]["start_fuel"] + sum(x["fuel"] for x in r["stops"]), burnt - 1e-6)

    def test_stops_shorten_a_timed_race(self):
        r = S.plan(dict(CAR, seconds=6 * 3600))
        self.check(CAR, r)
        self.assertGreaterEqual(r["time"], 6 * 3600)
        self.assertLess(r["time"] - 100, 6 * 3600 + 70)
        self.assertLess(r["n"], 217)                   # tyle wychodzi bez postojow

    def test_energy_can_be_the_limit(self):
        r = S.plan(dict(CAR, laps=30, ve=10.0))
        self.assertEqual([s["laps"] for s in r["stints"]], [10, 10, 10])
        self.assertEqual([round(x["ve"]) for x in r["stops"]], [100, 100])

    def test_one_stop_less_and_its_price(self):
        v = S.variants(dict(CAR, laps=62))
        lean = next(x for x in v if x["kind"].startswith("save"))
        self.assertEqual(len(lean["stops"]), 3)
        self.assertLessEqual(lean["per"], 75 / 16)     # 3 postoje wymagaja 16 okrazen na baku
        self.assertGreater(lean["per"], 75 / 16 - 0.03)
        self.assertIsNone(lean["cost"])
        self.assertAlmostEqual(lean["even"], 40 / 62, delta=0.15)
        self.assertFalse(v[0]["kind"].startswith("save"))       # nieznanego kosztu nie nazywamy najszybszym
        v = S.variants(dict(CAR, laps=62), save_cost=0.5)
        self.assertTrue(v[0]["kind"].startswith("save"))

    def test_tyres(self):
        cheap = S.variants(dict(CAR, laps=60, wear=0.0))[0]
        self.assertEqual(sum(x["tyres"] for x in cheap["stops"]), 0)
        dear = S.variants(dict(CAR, laps=60, wear=0.2))[0]
        self.assertEqual(sum(x["tyres"] for x in dear["stops"]), 3)
        worn = S.plan(dict(CAR, laps=60, tyre_life=30))
        self.assertEqual([x["tyres"] for x in worn["stops"]], [False, True, False])

    def test_drivers_take_turns(self):
        r = S.plan(dict(CAR, laps=60, drivers=[{"name": "A"}, {"name": "B", "fuel": 7.5, "pace": 101}], in_a_row=2))
        self.assertEqual([(s["driver"], s["laps"]) for s in r["stints"]],
                         [("A", 15), ("A", 15), ("B", 10), ("B", 10), ("A", 10)])

    def test_impossible_race(self):
        self.assertIsNone(S.plan(dict(CAR, laps=10, tank=4)))
        self.assertEqual(S.variants(dict(CAR, seconds=0)), [])


class Recording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        with contextlib.redirect_stdout(io.StringIO()):
            make_demo.main(["--out", cls.dir.name, "--laps", "28", "--race", "--hz", "20"])
        rec = Path(analyze.expand_inputs([cls.dir.name])[0])
        cls.cuts = [0.0, 700.0, 1250.0, 1850.0, 2450.0, 3050.0, 4000.0]
        cls.names = [f"T{i}" for i in range(1, 7)]
        cls.laps = lmu_laps.scan(rec, 4000.0, cls.names, cls.cuts, "Demo_Mid")["drivers"]["Demo_Mid"]["laps"]
        cls.data = S.scan(rec, "Demo_Mid", 4000.0)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_pit_stops_are_measured(self):
        a, b = S.own_stops(self.data, self.laps)
        self.assertEqual((a["lap"], b["lap"], a["tyres"], b["tyres"]), (10, 20, False, True))
        m = S.pit_model([a, b])
        self.assertAlmostEqual(m["rate"], make_demo.RACE_RATE, delta=0.1)
        self.assertAlmostEqual(m["tyres"], make_demo.RACE_TYRE_TIME, delta=0.5)
        # 450 m aleja z 60 km/h zamiast pelnym tempem
        self.assertAlmostEqual(m["lane"], 18, delta=2)

    def test_slow_lap_is_not_time_lost_in_the_pit_lane(self):
        stop = S.own_stops(self.data, self.laps)[0]
        # okrazenie zjazdu dluzsze o 150 s (formujace, obrot): strata nieznana, a nie 170 s w alei
        laps = []
        for l in self.laps:
            slow = l["lap"] == stop["lap"]
            laps.append(dict(l, start=l["start"] - (150.0 if slow else 0.0), time=l["time"] + 150.0 * slow))
        self.assertIsNone(S.own_stops(self.data, laps)[0]["lane"])

    def test_rivals(self):
        r = {x["driver"]: x for x in S.rivals(self.data)}
        self.assertEqual({k: v["at"] for k, v in r.items()},
                         {k: list(v) for k, v in make_demo.RACE_STOPS.items()})
        self.assertTrue(r["Demo_Mid"]["me"])

    def test_where_fuel_was_saved(self):
        s = S.saving(self.data["grid"], self.laps, self.names, self.cuts)
        self.assertGreater(s["lap"]["less"], 0.05)
        known = {c["name"] for c in s["corners"] if c["cost"] is not None}
        self.assertEqual(known, {"T3", "T5"})           # make_demo.COAST: zakrety nr 2 i 4 od zera
        some, litres, cost = S.where_to_save(s, 0.05)
        self.assertAlmostEqual(litres, 0.05)
        self.assertGreater(cost, 0)
        self.assertIsNone(S.saving(self.data["grid"], self.laps[:4], self.names, self.cuts))


def lap(n, fuel, **more):
    return {"lap": n, "time": 100.0, "fuel": fuel, "fuel_used": 5.0, "ve": 0, "ve_used": 0, "et": n * 100.0,
            "end_et": 4500.0, "session": "race", "tank": 75.0, **more}


class Engineer(unittest.TestCase):
    def test_counts_stops_instead_of_one_huge_tank(self):
        e = lmu_engineer.Engineer()
        msg = e.feed(lap(1, 70.0))
        self.assertIn("stops to go", msg)
        self.assertNotIn("short", msg)
        self.assertNotIn("stops to go", e.feed(lap(2, 65.0, out_lap=False)).replace("3 stops to go. pit window open", ""))

    def test_calls_the_car_in(self):
        e = lmu_engineer.Engineer()
        for n in range(1, 13):
            msg = e.feed(lap(n, 75.0 - 5 * n, rivals=[{"n": "A", "gap": -4}, {"n": "B", "gap": 30}, {"n": "C", "gap": 90}]))
        self.assertIn("box within 2 laps", msg)
        self.assertIn("after the stop position 3", msg)

    def test_enough_fuel(self):
        e = lmu_engineer.Engineer()
        self.assertIn("fuel to the finish ok", e.feed(lap(40, 40.0)))

    def test_race_by_laps(self):
        e = lmu_engineer.Engineer()
        e.feed(lap(5, 50.0, end_et=0, max_laps=28, done=5))
        self.assertEqual((e.state["remain"], e.state["live"]["stops"]), (23, 1))
        self.assertAlmostEqual(50 + e.state["live"]["add"], 23.5 * 5)

    def test_energy_in_percent(self):
        e = lmu_engineer.Engineer()
        for n in range(1, 10):
            msg = e.feed(lap(n, 100 - 3.0 * n, fuel_used=3.0, ve=1 - 0.09 * n, ve_used=0.09, tank=110.0))
        self.assertIn("fill it up", msg)
        self.assertNotIn("litres", msg)

    def test_live_plan_reaches_the_finish(self):
        for amount in range(5, 76, 5):
            for remain in (3, 15, 16, 31, 100):
                x = S.live(amount, 5.0, 75.0, remain)
                if not x["stops"]:
                    self.assertGreaterEqual(amount, remain * 5)
                elif x["stops"] == 1:
                    self.assertGreaterEqual(amount + x["add"], remain * 5)


class LapEvents(unittest.TestCase):
    def frame(self, et, cars, tank=75.0):
        """cars = [(okrazenie, start okrazenia, w alei, ukonczone, ostatni czas)]; auto 0 = gracz."""
        sm = lmu_shm.SharedMemoryObjectOut()
        sc = sm.scoring.scoringInfo
        sc.mTrackName, sc.mSession, sc.mNumVehicles, sc.mCurrentET = b"Test", 10, len(cars), et
        sm.telemetry.activeVehicles, sm.telemetry.playerHasVehicle = len(cars), True
        for i, (n, start, pit, done, last) in enumerate(cars):
            t, s = sm.telemetry.telemInfo[i], sm.scoring.vehScoringInfo[i]
            t.mID = s.mID = i + 1
            s.mDriverName, s.mVehicleClass, s.mIsPlayer = b"D%d" % i, b"GT3", i == 0
            t.mLapNumber, t.mLapStartET, t.mFuel, t.mFuelCapacity = n, start, 50 - n, tank
            s.mInPits, s.mTotalLaps, s.mLastLapTime = pit, done, last
        return sm

    def test_waits_for_scoring_and_measures_gaps(self):
        w, out = record.LapWatch(), io.StringIO()
        with contextlib.redirect_stdout(out):
            for et, cars in ((150, [(2, 100, False, 1, 99), (2, 95, False, 1, 95), (2, 110, True, 1, 0)]),
                             (200.0, [(3, 200, False, 1, 99), (3, 194, False, 2, 99), (2, 110, True, 1, 0)]),
                             (200.4, [(3, 200, False, 2, 100), (3, 194, False, 2, 99), (2, 110, True, 1, 0)])):
                sm = self.frame(et, cars)
                w.poll(sm, record.vehicles_full(sm))
            self.assertEqual(out.getvalue(), "")
            sm = self.frame(201.2, [(3, 200, False, 2, 100), (3, 194, False, 2, 99), (2, 110, False, 1, 0)])
            w.poll(sm, record.vehicles_full(sm))
        ev = json.loads(out.getvalue().split("[LAP]")[1])
        self.assertEqual((ev["lap"], ev["time"], ev["done"], ev["tank"], ev["et"]), (2, 100, 2, 75, 200))
        self.assertEqual([(r["n"], r["gap"]) for r in ev["rivals"]], [("D1", -6), ("D2", 10)])

    def test_race_event_and_leader(self):
        w, laps, out = record.RaceWatch(), record.LapWatch(), io.StringIO()
        with contextlib.redirect_stdout(out):
            for n in range(1100):               # 220 s, okrazenie 100 s; drugie auto 4 s z przodu
                et = n / 5
                a, b = divmod(et, 100), divmod(et + 4, 100)
                sm = self.frame(et, [(int(x) + 1, et - t, False, int(x), 100 if x else 0) for x, t in (a, b)])
                sm.scoring.scoringInfo.mLapDist, sm.scoring.scoringInfo.mGamePhase = 5000, 5
                for i, (_, t) in enumerate((a, b)):
                    s = sm.scoring.vehScoringInfo[i]
                    s.mLapDist, s.mPlace = t * 50, 2 - i
                vs = record.vehicles_full(sm)
                laps.poll(sm, vs)
                w.poll(sm, vs, vs[0])
        lines = out.getvalue().splitlines()
        ev = json.loads([x for x in lines if x.startswith("[RACE]")][-1][7:])
        self.assertEqual((ev["place"], ev["of"], ev["done"], ev["ahead"]["gap"]), (2, 2, 2, 4.0))
        self.assertAlmostEqual(json.loads([x for x in lines if x.startswith("[LAP]")][-1][6:])["leader"][0], 196, delta=0.3)


class Game(unittest.TestCase):
    ANSWERS = {"/rest/strategy/pitstop-estimate": {"damage": 0.0, "driverSwap": 0.0, "fuel": 20.0, "tires": 12.0,
                                                   "total": 32.0, "ve": 21.5},
               "/rest/sessions/weather": {"RACE": {"START": {"WNV_RAIN_CHANCE": {"currentValue": 5},
                                                             "WNV_TEMPERATURE": {"currentValue": 23}},
                                                   "FINISH": {"WNV_RAIN_CHANCE": {"currentValue": 60}}}}}

    def test_reads_only_what_it_knows(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(h):
                seen.append(h.command)
                body = self.ANSWERS.get(h.path)
                h.send_response(200 if body else 404)
                h.end_headers()
                h.wfile.write(json.dumps(body).encode() if body else b"")

            def log_message(h, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old, lmu_gameapi.BASE = lmu_gameapi.BASE, f"http://127.0.0.1:{srv.server_port}"
        try:
            g = lmu_gameapi.read()
        finally:
            lmu_gameapi.BASE = old
            srv.shutdown()
            srv.server_close()
        self.assertEqual(g["stop"], {"total": 32.0, "fuel": 21.5, "tyres": 12.0, "damage": 0.0, "swap": 0.0})
        self.assertEqual([(n["at"], n["rain"]) for n in g["weather"]], [(0, 5), (1, 60)])
        self.assertIsNone(g["tyres"])
        self.assertEqual(set(seen), {"GET"})

    def test_strange_answers(self):
        for x in (None, [], 5, {"total": "x"}, {"RACE": None}, {"tireInventory": []}):
            self.assertIsNone(lmu_gameapi.stop(x))
            self.assertEqual(lmu_gameapi.weather(x), [])
            self.assertIsNone(lmu_gameapi.tyres(x))
        t = lmu_gameapi.tyres({"expectedUsage": {"fuelConsumption": 3.55, "fuelFractionPerLap": 0.0309}})
        self.assertAlmostEqual(t["tank"], 114.9, places=1)


if __name__ == "__main__":
    unittest.main()

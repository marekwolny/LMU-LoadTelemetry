"""Live VR panels, fastest laps and upshift rpm on synthetic data (no game needed)."""

from __future__ import annotations

import csv
import gzip
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lmu_gameapi       # noqa: E402
import lmu_live          # noqa: E402
import lmu_refs          # noqa: E402
import lmu_shift         # noqa: E402
import lmu_shift_replays # noqa: E402
import lmu_shm as L      # noqa: E402

TRACK, CLS, LENGTH = "Test Ring", "LMP2_ELMS", 4000.0


def lap(time, driver="Me", full=True):
    d = {"time": time, "driver": driver, "date": "2026-12-26 10:00", "source": "live"}
    if full:
        d["delta"] = [[m, time * m / LENGTH] for m in range(0, int(LENGTH) + 1, 5)]
        d["telemetry"] = [[m, 1.0, 0.0, 50.0, 0.0, 4] for m in range(0, int(LENGTH), 5)]
    return d


class Store(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_loaded_lap_stays_until_mine_is_faster(self):
        lmu_refs.add_own(TRACK, CLS, lap(81.0), self.dir)
        lmu_refs.set_ref(TRACK, CLS, lap(80.0, "Rival"), self.dir)
        d = lmu_refs.add_own(TRACK, CLS, lap(80.5), self.dir)
        self.assertEqual(lmu_refs.reference(d)["driver"], "Rival")
        d = lmu_refs.add_own(TRACK, CLS, lap(79.9), self.dir)
        self.assertEqual((d["ref"], lmu_refs.reference(d)["time"]), (None, 79.9))
        self.assertEqual([x["time"] for x in d["own"]], [79.9, 80.5, 81.0])

    def test_lap_without_trace_goes_to_history_only(self):
        d = lmu_refs.add_history(TRACK, CLS, lap(70.0), self.dir)
        self.assertEqual((d["own"], [h["time"] for h in d["history"]]), ([], [70.0]))
        self.assertNotIn("delta", d["history"][0])

    def test_file_goes_out_and_back(self):
        lmu_refs.write_tplap(self.dir / "a.tplap", TRACK, CLS, lap(80.0))
        track, cls, back = lmu_refs.read_tplap(self.dir / "a.tplap")
        self.assertEqual((track, cls, back["time"], len(back["delta"])), (TRACK, CLS, 80.0, 801))

    def test_bad_files_are_refused(self):
        good = {"format": "tinypedal-best-lap", "lap_time": 80, "track_name": TRACK, "class_name": CLS,
                "delta_best": lap(80.0)["delta"]}
        for change in ({"format": "x"}, {"lap_time": 0}, {"delta_best": [[5, 1], [0, 2]] * 10}, {"delta_best": None},
                       {"track_name": ""}, {"lap_time": "nan"}):
            (self.dir / "b.tplap").write_text(json.dumps({**good, **change}), encoding="utf-8")
            with self.assertRaises(ValueError, msg=str(change)):
                lmu_refs.read_tplap(self.dir / "b.tplap")

    def test_tinypedal_folder(self):
        (self.dir / "deltabest").mkdir()
        rows = "\n".join(f"{m},{t}" for m, t in lap(80.0)["delta"])
        (self.dir / "deltabest" / f"{TRACK} - {CLS}.csv").write_text(rows, encoding="utf-8")
        self.assertEqual(lmu_refs.from_tinypedal(self.dir, "Me", self.dir / "out"), 1)
        self.assertEqual(lmu_refs.load(lmu_refs.file_for(TRACK, CLS, self.dir / "out"))["own"][0]["time"], 80.0)

    def test_names_cannot_leave_the_folder(self):
        self.assertEqual(lmu_refs.file_for("../../x", "y", self.dir).parent, self.dir)


def drive(live, laps, invalid=(), hz=20):
    """Constant speed laps; the position comes 5 times a second, as in the game."""
    sm = L.SharedMemoryObjectOut()
    si, tl = sm.scoring.scoringInfo, sm.telemetry
    t, s = tl.telemInfo[0], sm.scoring.vehScoringInfo[0]
    si.mNumVehicles = tl.activeVehicles = 1
    tl.playerHasVehicle = True
    si.mTrackName, si.mLapDist, s.mVehicleClass, s.mDriverName = TRACK.encode(), LENGTH, CLS.encode(), b"Me"
    t.mMaxGears, t.mGear, t.mEngineMaxRPM, t.mEngineRPM = 6, 5, 8750, 8000
    t.mUnfilteredThrottle = 1.0
    et, start, tick, out = 0.0, 0.0, 0, []
    for n, time in enumerate(laps):
        t.mLapNumber, t.mLapStartET, t.mLapInvalidated = n, start, False
        v = LENGTH / time
        t.mLocalVel.z = -v
        while et < start + time - 1e-9:
            t.mElapsedTime = et
            t.mLapInvalidated = n in invalid and et - start > 5
            if tick % (hz // 5) == 0:
                si.mCurrentET, s.mLapDist = et, (et - start) * v
                s.mLastLapTime = -1.0 if n - 1 in invalid else laps[n - 1] if n else 0.0
            o = live.feed(sm, et)
            if live.saver:
                live.saver.join()               # okrazenie trwa tu milisekundy
            if o:
                out.append(o)
            tick += 1
            et = tick / hz
        start += time
    return out


class Live(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def saved(self):
        return lmu_refs.load(lmu_refs.file_for(TRACK, CLS, self.dir))

    def test_delta_to_the_loaded_lap(self):
        lmu_refs.set_ref(TRACK, CLS, lap(40.0, "Rival"), self.dir)
        out = drive(lmu_live.Live(self.dir, {}), [41.0, 41.0, 41.0])
        self.assertIsNone(out[100]["delta"])                    # pierwsze okrazenie nie jest pelne
        half = next(o for o in out if o["lap"] == 1 and o["time"] > 20.5)
        self.assertAlmostEqual(half["delta"], 0.5, delta=0.06)
        line = next(o for o in out if o["lap"] == 2)
        self.assertTrue(line["frozen"])
        self.assertAlmostEqual(line["delta"], 1.0, delta=0.01)
        steps = [abs(b["delta"] - a["delta"]) for a, b in zip(out, out[1:])
                 if a["delta"] is not None and b["delta"] is not None and a["frozen"] == b["frozen"]]
        self.assertLess(max(steps), 0.1)

    def test_my_laps_are_saved_and_a_faster_one_is_chased(self):
        lmu_refs.set_ref(TRACK, CLS, lap(40.0, "Rival"), self.dir)
        out = drive(lmu_live.Live(self.dir, {}), [45.0, 42.0, 39.0, 41.0, 41.0])
        d = self.saved()
        self.assertEqual([x["time"] for x in d["own"]], [39.0, 41.0, 42.0])
        self.assertIsNone(d["ref"])
        self.assertEqual(out[-1]["ref"], {"time": 39.0, "driver": "Me", "own": True})

    def test_invalid_lap_is_history_only(self):
        drive(lmu_live.Live(self.dir, {}), [45.0, 38.0, 42.0, 42.0], invalid=(1,))
        d = self.saved()
        self.assertEqual([x["time"] for x in d["own"]], [42.0])
        self.assertEqual([(h["time"], h["valid"]) for h in d["history"]], [(42.0, True), (38.0, False)])

    def test_nothing_without_a_car(self):
        self.assertIsNone(lmu_live.Live(self.dir, {}).feed(L.SharedMemoryObjectOut()))


class BrakeMarks(unittest.TestCase):
    def test_lock_and_abs_are_marked_on_the_brake_trace(self):
        sm = L.SharedMemoryObjectOut()
        tl = sm.telemetry
        t = tl.telemInfo[0]
        sm.scoring.scoringInfo.mNumVehicles = tl.activeVehicles = 1
        tl.playerHasVehicle = True
        live, speed, marks = lmu_live.Live(own_shift={}, save=False), 50.0, {}
        live._load_ref = lambda now: None
        t.mLocalVel.z = -speed
        for n in range(100):                            # 100 Hz: czesciej niz probki wykresu
            t.mElapsedTime = n / 100
            t.mUnfilteredBrake = 0.0 if n < 20 else 0.8
            t.mABSActive = n in (10, 41)                # 10: bez hamulca; 41: jedna klatka miedzy probkami
            for i in range(4):
                t.mWheel[i].mStaticUndeflectedRadius = 34
                t.mWheel[i].mRotation = speed / 0.33 * (0.5 if i == 1 and 60 <= n < 80 else 1.0)
            live.feed(sm, n / 100)
        for p in live.trail:
            marks[round(p[0], 2)] = p[-1]
        on = [et for et, m in marks.items() if m]
        self.assertEqual(sum(0.4 < et < 0.5 for et in on), 1)
        self.assertTrue(all(m for et, m in marks.items() if 0.6 <= et < 0.8))
        self.assertFalse([et for et in on if et < 0.4 or 0.5 <= et < 0.6 or et > 0.85])


class Damage(unittest.TestCase):
    def feed(self, suspension=None, dents=(), detached=False, wheel=None):
        sm = L.SharedMemoryObjectOut()
        tl = sm.telemetry
        t = tl.telemInfo[0]
        sm.scoring.scoringInfo.mNumVehicles = tl.activeVehicles = 1
        tl.playerHasVehicle, t.mElapsedTime, t.mDetached = True, 1.0, detached
        for i, v in dents:
            t.mDentSeverity[i] = v
        if wheel is not None:
            t.mWheel[wheel].mDetached = True
        live = lmu_live.Live(own_shift={}, save=False)
        live._load_ref, live.suspension = lambda now: None, suspension
        o = live.feed(sm, 1.0)
        return [o[k] and round(o[k], 2) for k in ("dmg_front", "dmg_rear", "susp_front", "susp_rear")]

    def test_front_rear_and_suspension(self):
        self.assertEqual(self.feed(), [0, 0, None, None])
        self.assertEqual(self.feed([0, 0.3, 0.1, 0], [(7, 1)]), [0.17, 0, 0.3, 0.1])        # 7 = prawy przod
        self.assertEqual(self.feed([0] * 4, [(3, 2), (4, 2), (5, 2)]), [0, 1, 0, 0])
        self.assertEqual(self.feed([0] * 4, [(2, 2), (6, 2)]), [0, 0, 0, 0])                # same boki
        self.assertEqual(self.feed(None, detached=True, wheel=3), [0, 1, None, 1])

    def test_suspension_from_the_game_page(self):
        s = lmu_gameapi.suspension
        self.assertEqual(s({"wearables": {"suspension": [0, 0.25, 0, 1]}}), [0, 0.25, 0, 1])
        for x in (None, [], {}, {"wearables": None}, {"wearables": {"suspension": [0, 1]}},
                  {"wearables": {"suspension": [0, 0, 0, -1]}}, {"wearables": {"suspension": [0, 0, 0, "x"]}}):
            self.assertIsNone(s(x))


class Memory(unittest.TestCase):
    def test_light_copy_gives_the_same_numbers(self):
        """player_snapshot copies one car; the panels must not notice."""
        sm = L.SharedMemoryObjectOut()
        si, tl = sm.scoring.scoringInfo, sm.telemetry
        si.mNumVehicles = tl.activeVehicles = 30
        tl.playerVehicleIdx, tl.playerHasVehicle = 17, True
        si.mTrackName, si.mLapDist, si.mCurrentET, sm.generic.FFBTorque = TRACK.encode(), LENGTH, 50.0, 0.3
        for i in range(30):
            t, s = tl.telemInfo[i], sm.scoring.vehScoringInfo[29 - i]       # inna kolejnosc niz w telemetrii
            t.mID = s.mID = 100 + i
            t.mElapsedTime, t.mEngineRPM, t.mFuel, s.mLapDist, s.mPlace = 50.0, 5000 + i, i, 10.0 * i, i + 1
        shm = L.LmuSharedMemory.__new__(L.LmuSharedMemory)
        shm._mm = bytes(sm)
        with tempfile.TemporaryDirectory() as d:
            a, b = (lmu_live.Live(Path(d), {}, save=False).feed(x) for x in (shm.snapshot(), shm.player_snapshot()))
            self.assertEqual((a["rpm"], a["place"]), (5017, 18))
            self.assertEqual({k: list(v) if hasattr(v, "append") else v for k, v in a.items()},
                             {k: list(v) if hasattr(v, "append") else v for k, v in b.items()})
            tl.playerVehicleIdx = 200                                        # bzdura w pamieci: brak auta, nie wyjatek
            shm._mm = bytes(sm)
            self.assertIsNone(lmu_live.Live(Path(d), {}, save=False).feed(shm.player_snapshot()))


class Shift(unittest.TestCase):
    def test_every_source(self):
        p = lmu_shift.points("ferrari-296-gt3", "Monza", 8000)
        self.assertEqual((p["gears"][3], p["source"]), (7480, "fastest"))
        own = {"toyota-gr010": {"gears": {"4": 8000}}}
        self.assertEqual(lmu_shift.points("toyota-gr010", "", 8500, own)["source"], "fastest")
        own["toyota-gr010"]["source"] = "fastest"                       # z powtorek na tym komputerze
        self.assertEqual(lmu_shift.points("toyota-gr010", "", 8500, own)["gears"], {4: 8000})
        with patch.object(lmu_shift, "FASTEST", {}):
            self.assertEqual(lmu_shift.points("ferrari-296-gt3", "Monza", 8000)["any"], 7300)
            self.assertEqual(lmu_shift.points("lexus-rcf-gt3", "Circuit de la Sarthe", 7500)["any"], 7150)
            self.assertEqual(lmu_shift.points("toyota-gr010", "", 8500)["source"], "measured")
            self.assertEqual(lmu_shift.points("x", "", 8500, {"x": {"gears": {"4": 8000}}})["source"], "own")
        self.assertEqual(lmu_shift.points(None, "", 8000), {"gears": {}, "any": 7880, "source": "limiter"})
        self.assertIsNone(lmu_shift.points(None, "", 0))

    def test_car_from_the_team_name(self):
        for cls, team, car in (("GT3", "Iron Lynx 2024 #60:WEC", "lamborghini-huracan-gt3"),
                               ("GT3", "Iron Lynx 2025 #61:WEC", "mercedes-amg-gt3"),
                               ("GT3", "Iron Dames 2025 #85:LM", "porsche-911-gt3"),
                               ("GT3", "Racing Spirit of L\ufffdman 2025 #10", "aston-vantage-gt3"),
                               ("GT3", "Racing Team Turkey by TF 2026 #34", "corvette-z06-gt3"),
                               ("GTE", "Iron Lynx #60:WEC", "porsche-911-gte"),
                               ("GTE", "AF Corse #21:WEC", "ferrari-488-gte"),
                               ("LMP3", "WTM by Rinaldi Racing 2025 #12", "duqueine-d09"),
                               ("LMP3", "DKR Engineering #4:ELMS", "ginetta-g61"),
                               ("Hyper", "Action Express Racing #311", "cadillac-v-series-r")):
            self.assertEqual(lmu_shift.identify(cls, team), car, team)
        for car in {c for _k, c, _w in lmu_shift.CARS}:
            self.assertIn(car, lmu_shift.FASTEST)

    def replay(self, folder, cars):
        """Powtorka i wyniki: cars = [(kierowca, czas okrazenia, obroty zmiany, pomoce)], 50 zapisow/s."""
        frames = []
        for k in range(50 * 110):
            t, body = k / 50 + 0.02, b""
            for slot, (_n, _lap, top, _a) in enumerate(cars):
                step = k % 100                          # co 2 s: 3. bieg, dwie ramki luzu, 4. bieg
                gear = 3 if step < 50 else 0 if step < 52 else 4
                rpm = top - (49 - step) * 20 if step < 50 else top - 200 if step < 52 else top - 900
                gas = 0 if gear == 0 else 63
                data = bytearray(66)
                data[5:9] = struct.pack("<I", gas << 11 | round(rpm / lmu_shift_replays.RPM) << 18)
                body += struct.pack("<I", slot | 65 << 8 | gear + 8 << 17) + data
            frames.append(struct.pack("<fH", t, len(cars)) + body)
        frames.insert(9, frames[5])                     # gra powtarza czasem ramke
        foot = 61 + sum(map(len, frames))
        head = bytearray(61)
        head[45:49], head[53:57] = b"IRSR", struct.pack("<I", foot)
        names = b"".join(bytes([s, len(c[0].encode())]) + c[0].encode() + bytes(27) for s, c in enumerate(cars))
        vcr, xml = folder / "Test Ring Q1 1.Vcr", folder / "2026_12_26_21_04_13-94Q1.xml"
        vcr.write_bytes(bytes(head) + b"".join(frames) + b"{}" + names)
        xml.write_text("<r><Qualify>" + "".join(
            f"<Driver><Name>{n}</Name><CarType>Oreca 07</CarType><CarClass>LMP2_ELMS</CarClass>"
            f'<Lap num="1" et="--.---">--.----</Lap><Lap num="2" et="10.0">{lap}</Lap>'
            f"<ControlAndAids>PlayerControl,{aids}</ControlAndAids></Driver>" for n, lap, _r, aids in cars)
            + "</Qualify></r>", encoding="utf-8")
        return vcr, xml

    def test_fastest_drivers_in_a_replay(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            vcr, xml = self.replay(d, [("Ann", 60.0, 8500, "Clutch"), ("Bo\u017cena", 60.2, 8600, "Clutch"),
                                       ("Cy", 60.4, 8550, "Clutch"), ("Slow", 64.0, 7000, "Clutch"),
                                       ("Robot", 59.0, 6500, "Clutch,AutoShift=3")])
            got = lmu_shift_replays.read(vcr, [xml])
            self.assertEqual(len(got), 4)                               # automatyczna skrzynia sie nie liczy
            self.assertNotIn("Ann", json.dumps(got))
            self.assertEqual(lmu_shift_replays.fastest({"a": got})["oreca-07-elms"]["gears"], {"3": 8550})
            out, cache = d / "shift_fastest.json", d / "cache" / "c.json"
            cmd = [sys.executable, str(ROOT / "lmu_shift_replays.py"), str(d), "--results", str(d),
                   "--cache", str(cache), "--out", str(out)]
            subprocess.run(cmd, check=True, capture_output=True)
            vcr.unlink()                                                # wynik skasowanej powtorki zostaje
            self.assertIn("[OK] 1 cars", subprocess.run(cmd, check=True, capture_output=True, text=True).stdout)
            self.assertEqual(lmu_shift.load_own(d / "none", out), {})   # za malo kierowcow, zostaje tabela
            with patch.dict(lmu_shift.FASTEST, {"oreca-07-elms": {"gears": {3: 1}, "drivers": 3}}):
                self.assertEqual(lmu_shift.load_own(d / "none", out)["oreca-07-elms"]["source"], "fastest")
            vcr.write_bytes(b"x" * 500)
            with self.assertRaises(ValueError):
                lmu_shift_replays.read(vcr, [xml])

    def pull(self, rate, noise=0.0, thr=1.0, top=False, hz=50):
        """[(rpm, lights, shift now)] of one full-throttle pull from 6000 to 8200 rpm, upshift at 8000."""
        lights, out, n = lmu_live.ShiftLights(), [], 0
        while (rpm := 6000 + rate * n / hz) < 8200:
            out.append((rpm, *lights.update(3, top, rpm + noise * (-1) ** n, rate, 8000, thr)))
            n += 1
        return out

    def test_blue_comes_right_after_the_last_red(self):
        for rate in (100, 300, 900, 1500, 2100):            # od najwyzszych biegow po pierwszy
            out = self.pull(rate)
            blue = next(i for i, o in enumerate(out) if o[2])
            self.assertEqual(out[blue - 1][1], lmu_live.LEDS, rate)             # przedtem swiecila ostatnia czerwona
            self.assertEqual(sorted({o[1] for o in out[:blue]}), list(range(lmu_live.LEDS + 1)), rate)
            self.assertTrue(all(o[2] for o in out[blue:]), rate)
            goal = 8000 * (1 - lmu_live.SHIFT_EARLY)
            lead = min(rate * lmu_live.SHIFT_LEAD, goal * lmu_live.MAX_LEAD)
            self.assertAlmostEqual(out[blue][0] + lead, goal, delta=rate / 50 + 1)

    def test_lights_do_not_flicker(self):
        steps = [o[1] + o[2] for o in self.pull(100, noise=70)]
        self.assertEqual(steps, sorted(steps))

    def test_no_shift_signal_without_throttle_or_a_higher_gear(self):
        self.assertFalse(any(o[2] for o in self.pull(900, thr=0.3)))
        self.assertFalse(any(o[1] or o[2] for o in self.pull(900, top=True)))
        lights = lmu_live.ShiftLights()
        self.assertEqual(lights.update(3, False, 8000, 0, 8000, 1.0), (lmu_live.LEDS, False))   # nagly skok obrotow
        self.assertEqual(lights.update(3, False, 8000, 0, 8000, 1.0), (lmu_live.LEDS, True))
        self.assertEqual(lights.update(0, False, 8000, 0, 8000, 1.0), (0, False))
        self.assertEqual(lights.update(4, False, 6500, 0, 8000, 1.0), (0, False))

    def test_measured_from_a_recording(self):
        """A car with a known engine: the upshift must be where the next gear pulls harder."""
        ratio = {3: 130.0, 4: 105.0, 5: 88.0}                               # obroty na m/s
        pull = lambda rpm: 1.0 - ((rpm - 6000) / 3500) ** 2                 # szczyt przy 6000
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.chassis.csv.gz"
            with gzip.open(p, "wt", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(("car_et", "speed", "rpm", "gear", "throttle", "brake", "ax", "tc_active"))
                t = 0.0
                for _ in range(12):
                    for g, r in ratio.items():
                        v = 4300 / r
                        while v * r < 8000:
                            w.writerow((round(t, 3), v, v * r, g, 1, 0, 0, 0))
                            v += (r * pull(v * r) * 0.09 - 0.0003 * v * v - lmu_shift.ROLL) * 0.02
                            t += 0.02
                        t += 1.0
            got = lmu_shift.fit([lmu_shift.samples(p)])
        for g in (3, 4):
            step = ratio[g + 1] / ratio[g]
            best = next(rpm for rpm in range(5000, 8000, 10) if pull(rpm) <= pull(rpm * step) * step)
            self.assertAlmostEqual(got["gears"][g], best, delta=80)


class LightColors(unittest.TestCase):
    def test_both_looks_end_with_red_and_then_blue(self):
        try:
            import vr_panel as V
        except ImportError:
            self.skipTest("no tkinter")
        self.assertEqual(V.light_colors(10, True), [V.CYAN] * 10)
        self.assertEqual((V.light_colors(9, False)[-1], V.light_colors(10, False)[-1]), (V.OFF, V.RED))
        side, dark = [V.GREEN, V.GREEN, V.YELLOW, V.RED], [V.OFF] * 3
        self.assertEqual(V.light_colors(10, True, True), side + [V.CYAN] * 3 + side[::-1])
        self.assertEqual(V.light_colors(10, False, True), side + dark + side[::-1])
        self.assertNotIn(V.RED, V.light_colors(9, False, True))             # czerwona para w tym samym kroku co w rzedzie
        self.assertEqual(V.light_colors(0, False, True), [V.OFF] * 11)


class Panels(unittest.TestCase):
    def test_sample_panels_open_and_close_with_the_app(self):
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception:
            self.skipTest("no display")
        with tempfile.TemporaryDirectory() as d:
            for f in ("vr_panel.py", *[p.name for p in ROOT.glob("lmu_*.py")]):
                Path(d, f).write_bytes((ROOT / f).read_bytes())
            p = subprocess.Popen([sys.executable, "-u", str(Path(d, "vr_panel.py")), "--demo", "--parent"], cwd=d,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.addCleanup(p.kill)
            self.assertIn("panels open", p.stdout.readline())
            try:
                p.wait(2)                       # rysuje; blad w rysowaniu wypisuje Traceback
            except subprocess.TimeoutExpired:
                pass
            rest, _ = p.communicate(timeout=15)
            self.assertEqual((p.returncode, rest), (0, ""))
            self.assertTrue(Path(d, "vr_windows.json").exists())


if __name__ == "__main__":
    unittest.main()

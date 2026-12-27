"""Briefing w wyscigu: caly wyscig na sztucznych pozycjach aut, zdania, przycisk na kierownicy."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lmu_briefing as B        # noqa: E402
import lmu_engineer             # noqa: E402
from lmu_i18n import polish     # noqa: E402

LENGTH = 5000.0


class Race:
    """Auta jada rownym tempem w kazdym sektorze: (klasa, (s1, s2, s3), spoznienie na starcie [s])."""

    def __init__(self, cars, pits=()):
        self.cars, self.pits = cars, set(pits)          # pits = {(auto, okrazenie od 0)}: 30 s postoju na mecie
        self.field, self.talk = B.Field(), B.Briefing({"every": 1})

    def at(self, i, et):
        """(okrazen, metry, ostatnie okrazenie, w alei)"""
        cls, sectors, late = self.cars[i]
        t, laps = et - late, 0
        if t < 0:
            return 0, 0.0, 0, False
        while True:
            total = sum(sectors)
            if t < total:
                break
            t, laps = t - total, laps + 1
            if (i, laps) in self.pits:
                if t < 30:
                    return laps, 1.0, total, True
                t -= 30
        for n, s in enumerate(sectors):
            if t < s:
                return laps, (n + t / s) * LENGTH / 3, total if laps else 0, False
            t -= s

    def frame(self, et, phase=B.GREEN):
        vs = []
        for i, (cls, s, _) in enumerate(self.cars):
            laps, dist, last, pit = self.at(i, et)
            vs.append({"id": i, "class": cls, "lap_dist": dist, "laps_done": laps, "in_pits": pit, "last_lap": last + laps / 1000,
                       "best_lap": last, "last_sector1": s[0] if laps else 0, "last_sector2": s[0] + s[1] if laps else 0,
                       "p": laps * LENGTH + dist})
        for n, v in enumerate(sorted(vs, key=lambda v: -v["p"])):
            v["place"] = n + 1
        return self.field.poll(vs, vs[0], et, LENGTH, phase)

    def run(self, until, start=0.0):
        """Zdarzenia i ostrzezenia az do chwili until; odczyt co 0,2 s jak w grze."""
        ev, said = None, []
        for n in range(round(start * 5), round(until * 5)):
            e = self.frame(n / 5)
            if e:
                ev = e
                text = self.talk.feed(e)
                if text:
                    said.append((e["et"], text))
        return ev, said


class Gaps(unittest.TestCase):
    CARS = [("LMP2", (30, 40, 30), 3), ("LMP2", (30, 40.2, 30.3), 0), ("LMP2", (30, 39.6, 29.9), 9)]

    def test_who_catches_whom_and_where(self):
        r = Race(self.CARS)
        ev, _ = r.run(520)
        self.assertEqual((ev["place"], ev["of"], ev["done"]), (2, 3, 5))
        self.assertAlmostEqual(ev["ahead"]["gap"], 3 - 5.17 * 0.5, delta=0.2)
        self.assertAlmostEqual(ev["ahead"]["rate"], -0.5, delta=0.02)
        self.assertAlmostEqual(ev["behind"]["rate"], -0.5, delta=0.02)
        self.assertEqual(ev["ahead"]["sectors"], [0, 0.2, 0.3])
        self.assertEqual(ev["behind"]["sectors"], [0, -0.4, -0.1])
        text = r.talk.press("Sectors")
        self.assertIn("you are faster than the car ahead in sectors 2 and 3, by 0.5", text)
        self.assertIn("car behind is faster in sectors 2 and 3, by 0.5", text)
        self.assertIn("contact in 1 lap", r.talk.press("Gaps"))
        self.assertIn("catching you 0.5 per lap, not before the finish", r.talk.press("Gaps", remain=3))

    def test_first_two_laps_are_quiet(self):
        r = Race(self.CARS)
        for until, done in ((104, 1), (205, 2)):
            ev, _ = r.run(until, until - 101)
            self.assertIsNone(ev["ahead"]["rate"])
            self.assertEqual(r.talk.lap(done), "")
        r = Race(self.CARS)
        r.run(405)
        self.assertIn("position 2 of 3", r.talk.lap(4))

    def test_pit_stop_is_not_catching(self):
        r = Race(self.CARS, pits=[(1, 4)])
        ev, _ = r.run(470)                      # lider stal 30 s: nie "dogania" nas o 30 s na okrazenie
        self.assertEqual(ev["place"], 1)
        r.run(520, 470)
        for side in ("ahead", "behind"):
            x = r.talk.state[side]
            self.assertTrue(x is None or x["rate"] is None or abs(x["rate"]) < 1, x)

    def test_yellow_flag_is_quiet(self):
        r = Race(self.CARS)
        r.run(420)
        r.talk.feed(r.frame(421.2, phase=6))
        self.assertEqual(r.talk.lap(5), "")


class OtherClasses(unittest.TestCase):
    def test_warns_once_before_the_contact(self):
        slow = [("GT3", (33 + n / 10, 44, 33), 5 + n) for n in range(7)]
        r = Race([("LMP2", (30, 40, 30), 0), *slow])
        _, said = r.run(1300)
        text = " ".join(t for _, t in said)
        for place in range(1, 6):
            self.assertEqual(text.count(f"closing on P{place} GT3"), 1, said)
        self.assertNotIn("P6 GT3", text)
        self.assertGreater(said[0][0], 200)

    def test_faster_class_from_behind(self):
        r = Race([("GT3", (33, 44, 33), 0), ("Hyper", (28, 38, 28), 4)])
        r.field.cars.clear()
        _, said = r.run(1000)
        self.assertIn("P1 Hypercar coming from behind", " ".join(t for _, t in said))


class Speech(unittest.TestCase):
    def test_polish(self):
        import lmu_briefing_ui as ui
        talk = B.Briefing()
        talk.state = ui.SAMPLE
        parts = talk.press("Everything", "get ready for the stop. add 34 litres.", 8).split(". ")
        self.assertEqual([polish(p) for p in parts], [
            "pozycja 4 z 14", "przed tobą 3.2 sekundy, doganiasz 0.4 na okrążenie, kontakt za 8 okrążeń",
            "za tobą 1.8 sekundy, dogania cię 0.3 na okrążenie, kontakt za 6 okrążeń",
            "od auta przed tobą jesteś szybszy w sektorach 1 i 2, o 0.4",
            "za tobą szybszy w sektorach 2 i 3, o 0.5",
            "zbliżasz się do P4 GT3, 6 sekund, za 1 okrążenie", "do mety 8 okrążeń",
            "przygotuj się do zjazdu", "dolej 34 litry."])

    def test_faster_everywhere(self):
        talk = B.Briefing()
        side = {"id": 1, "gap": 2.0, "rate": 0.9, "pit": False, "sectors": [-0.2, -0.4, -0.3]}
        talk.state = {"ahead": side, "behind": None}
        self.assertEqual([polish(x) for x in talk.sectors()],
                         ["przed tobą szybszy we wszystkich sektorach, o 0.9, najbardziej w sektorze 2"])


class Button(unittest.TestCase):
    def test_next_press_changes_the_option(self):
        talk = B.Briefing({"kind": "Gaps"})
        self.assertEqual([talk.next_kind(t) for t in (0, 5, 9, 40)], ["Gaps", "Sectors", "Other classes", "Gaps"])

    def test_wheel(self):
        import lmu_briefing_ui as ui
        mask, pressed, learned = {3: 0b1}, [], []
        w = ui.Wheel(lambda: pressed.append(1), learned.append, lambda: [(3, "Fanatec")], mask.get)
        w.learning = True
        w.step(0)                                   # przycisk 1 jest wcisniety od poczatku
        mask[3] = 0b1001
        w.step(0.02)
        self.assertEqual(learned, [{"device": "Fanatec", "button": 4}])
        w.binding, w.looked, w.old = learned[0], None, {}
        for m in (0, 0b1000, 0b1000, 0, 0b10, 0b1000, None, 0b1000, 0, 0b1000):
            mask[3] = m
            w.step(10 + len(pressed) * 4)
        self.assertEqual(len(pressed), 3)


def lap(n, fuel, **more):
    return {"lap": n, "done": n, "time": 100.0, "fuel": fuel, "fuel_used": 5.0, "ve": 0, "ve_used": 0, "et": n * 100.0,
            "end_et": 4500.0, "session": "race", "tank": 75.0, **more}


class Fuel(unittest.TestCase):
    def test_race_without_stops(self):
        e = lmu_engineer.Engineer()
        said = [e.feed(lap(n, 100 - 5 * n, end_et=1500, tank=100), time_on=False) for n in range(1, 12)]
        self.assertIn("fuel to the finish ok", said[0])
        self.assertEqual("".join(said[1:]), "")
        self.assertIn("fuel to the finish ok", e.status())
        e = lmu_engineer.Engineer()
        e.no_stops = True
        said = " ".join(e.feed(lap(n, 60 - 5 * n, end_et=1500)) for n in range(1, 12))
        self.assertIn("save", said)
        for word in ("stop", "box", "pit"):
            self.assertNotIn(word, said)

    def test_three_laps_before_the_stop(self):
        e = lmu_engineer.Engineer()
        said = [e.feed(lap(n, 75 - 5 * n, end_et=2000), time_on=False) for n in range(1, 13)]
        ready = [i for i, t in enumerate(said, 1) if "get ready for the stop" in t]
        self.assertEqual(ready, [11])
        self.assertIn("box within 3 laps. add 30 litres", said[10])

    def test_a_timed_race_may_last_one_lap_more(self):
        """Fuji 4.12.2026: gra dolala na 8 okrazen, a przejechac trzeba bylo 9."""
        e = lmu_engineer.Engineer()
        for n in range(1, 31):
            e.feed(lap(n, 70 - 2.19 * n, time=90.6, fuel_used=2.19, et=130 + 90.6 * n, end_et=3690))
        s = e.state
        self.assertGreater(s["fuel"] - s["live"]["box"] * 2.19 + s["live"]["add"], 9 * 2.19 - 0.01)

    def test_saves_instead_of_a_second_splash(self):
        e = lmu_engineer.Engineer()
        e.feed(lap(1, 75))
        e.feed(lap(20, 5, in_lap=True))
        msg = e.feed(lap(21, 23.5, end_et=2550), time_on=False)
        self.assertIn("short 1.5 litres to the finish, save 0.30 per lap", msg)
        self.assertNotIn("box", msg)
        self.assertEqual(e.feed(lap(26, 0.2, end_et=2550), time_on=False), "")

    def test_fuel_runs_out_before_energy(self):
        e = lmu_engineer.Engineer()
        for n in range(1, 4):
            e.feed(lap(n, 40 - 5 * n, ve=1 - 0.05 * n, ve_used=0.05))
        self.assertFalse(e.state["use_ve"])
        self.assertIn("fuel for 5.0 laps", e.status())

    def test_litres_next_to_energy(self):
        e = lmu_engineer.Engineer()
        for n in range(1, 9):
            msg = e.feed(lap(n, 60 - 5 * n, fuel_used=5.0, ve=1 - 0.1 * n, ve_used=0.1, end_et=1500))
        self.assertIn("percent", msg)
        self.assertRegex(msg, r"at least \d+ litres in the tank")

    def test_leader_adds_a_lap(self):
        e = lmu_engineer.Engineer()
        e.feed(lap(10, 50, end_et=1550))
        self.assertEqual(e.state["remain"], 6)
        e.feed(lap(11, 45, end_et=1550, leader=[1090, 85]))    # lider konczy o 1600: w granicy bledu dolicz okrazenie
        self.assertEqual(e.state["remain"], 6)
        e.feed(lap(12, 40, end_et=1550, leader=[1190, 95]))    # flaga 1570, nasze linie 1500, 1600
        self.assertEqual(e.state["remain"], 4)
        e.feed(lap(13, 35, end_et=1595, leader=[1290, 80]))    # flaga 1610: na linii w 1600 jeszcze jedziemy
        self.assertEqual(e.state["remain"], 4)


if __name__ == "__main__":
    unittest.main()

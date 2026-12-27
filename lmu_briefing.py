"""Briefing w wyscigu: roznice, kto kogo dogania, czolowka innych klas. Bez okien i bez gry.

Field     w procesie nagrywania: z pozycji wszystkich aut liczy raz na sekunde zdarzenie [RACE] {json}.
Briefing  w aplikacji: ze zdarzen uklada zdania (angielskie, polskie robi lmu_i18n) i pilnuje, kiedy mowic.

Roznica = o ile sekund pozniej drugie auto mija TO SAMO miejsce toru, wiec nie skacze w wolnych zakretach.
Tempo doganiania = ta sama roznica okrazenie wczesniej w tym samym miejscu.
"""

from __future__ import annotations

import math

MARKS = 60                  # punktow pomiaru na okrazenie
QUIET = 2                   # tyle pierwszych okrazen bez briefingu: stawka sie jeszcze rozciaga
TOP = 5                     # z innych klas tylko pierwsza piatka
STEADY = 0.1                # s/okr.: mniejsza zmiana roznicy = stala
GREEN = 5                   # mGamePhase: normalna jazda
GONE = 300.0                # s bez ruchu: auto odpadlo, sasiadem jest nastepne
WARN = 25.0                 # s do kontaktu z autem innej klasy: ostrzezenie
AGAIN = 60.0                # s bez zblizania, po ktorych to samo auto mozna zapowiedziec znowu
PAUSE = 15.0                # s miedzy ostrzezeniami
SOON = 3                    # okr. do kontaktu: mowimy od razu, nie czekajac na kolej briefingu
STALE = 10.0                # s: starsze dane juz nie opisuja wyscigu

CLOSE = 5.0                 # s: sektory sasiada w automatycznym briefingu tylko, gdy jest tak blisko
CHANGE = 10.0               # s: kolejne nacisniecie w tym czasie = nastepna opcja

KINDS = ("Everything", "Gaps", "Sectors", "Other classes", "Fuel and stops")
PARTS = ("time", "gaps", "sectors", "traffic", "fuel")
DEFAULTS = {"every": 2, "stops": "auto", "kind": KINDS[0], **{p: True for p in PARTS}}
SPOKEN = {"Hyper": "Hypercar", "HYPER": "Hypercar", "LMP2_ELMS": "LMP2", "LMGT3": "GT3"}


class _Car:
    def __init__(self, laps, dist, length, et):
        self.laps, self.dist = laps, dist
        self.p, self.et = laps * length + dist, et
        self.marks = {}         # numer punktu od startu wyscigu -> czas sesji, w ktorym auto go minelo
        self.k = None           # ostatni miniety punkt
        self.dirty = -1         # ostatni punkt z aleja albo zolta flaga: przez niego tempa nie liczymy
        self.moved = et
        self.last = None        # ostatnie okrazenie wedlug gry (s1, s1+s2, calosc)
        self.sectors = []       # do trzech ostatnich czystych okrazen: (s1, s2, s3)

    def clear(self):
        self.marks, self.k = {}, None


class Field:
    def __init__(self):
        self.cars = {}
        self.et = None
        self.sent = None

    def poll(self, vs, me, et, length, phase=GREEN) -> dict | None:
        """vs = record.vehicles_full, me = auto gracza. Zwraca zdarzenie raz na sekunde albo None."""
        if me is None or length <= 0 or et == self.et:
            return None
        self.et = et
        for v in vs:
            self._move(v, et, length, phase)
            self._sectors(v)
        if self.sent is not None and 0 <= et - self.sent < 1.0:
            return None
        self.sent = et
        return self._event(vs, me, et, phase)

    def _move(self, v, et, length, phase):
        if v["lap_dist"] is None or v["laps_done"] is None:
            return
        d = v["lap_dist"] % length
        c = self.cars.get(v["id"])
        if c is None:
            c = self.cars[v["id"]] = _Car(v["laps_done"], d, length, et)
        if d - c.dist < -length / 2:
            c.laps += 1
        elif d - c.dist > length / 2:
            c.laps -= 1
        c.dist = d
        # licznik gry sprawdzamy z dala od linii (na linii polozenie i licznik moga sie rozjechac)
        if 0.2 * length < d < 0.8 * length and c.laps != v["laps_done"]:
            c.laps = v["laps_done"]
            c.clear()
            c.p, c.et = c.laps * length + d, et
        p, step = c.laps * length + d, length / MARKS
        if abs(p - c.p) > length * 0.1 or et - c.et > 5:      # powrot do garazu, przerwa w danych
            c.clear()
        elif p > c.p:
            for k in range(math.floor(c.p / step) + 1, math.floor(p / step) + 1):
                c.marks[k] = c.et + (et - c.et) * (k * step - c.p) / (p - c.p)
                c.marks.pop(k - 3 * MARKS - 1, None)
                c.k = k
        else:                                                 # stoi albo cofa
            if v["in_pits"] or phase != GREEN:
                c.dirty = max(c.dirty, c.k or -1)
            c.et = et
            return
        if abs(p - c.p) > 1:
            c.moved = et
        c.p, c.et = p, et
        if v["in_pits"] or phase != GREEN:
            c.dirty = max(c.dirty, c.k or -1)

    def _sectors(self, v):
        c = self.cars.get(v["id"])
        now = v.get("last_sector1"), v.get("last_sector2"), v["last_lap"]
        if c is None or now == c.last:
            return
        first, c.last = c.last is None, now
        s1, s2, lap = (x or 0 for x in now)
        start = (v["laps_done"] - 1) * MARKS            # punkt, w ktorym to okrazenie sie zaczelo
        if not first and 0 < s1 < s2 < lap and self._clean(start, c):
            c.sectors = (c.sectors + [(s1, s2 - s1, lap - s2)])[-3:]

    @staticmethod
    def _compare(x, me):
        """Srednie sektory: o ile sekund auto x jest wolniejsze (+) albo szybsze (-) od nas."""
        if not x.sectors or not me.sectors:
            return None
        mean = lambda c, i: sum(s[i] for s in c.sectors) / len(c.sectors)
        return [round(mean(x, i) - mean(me, i), 2) for i in range(3)]

    @staticmethod
    def _clean(k, *cars):
        """Czy okrazenie wczesniej (punkt k) to juz normalne sciganie obu aut."""
        return k >= QUIET * MARKS and all(k > c.dirty for c in cars)

    def _gap(self, front, back):
        """(roznica w wyscigu [s], zmiana na okrazenie albo None); dodatnia = front jest przed back."""
        if front.k is None or back.k is None:
            return None
        k = min(front.k, back.k)
        at = lambda n: back.marks[n] - front.marks[n] if n in back.marks and n in front.marks else None
        now = at(k)
        if now is None:
            return None
        rate = None
        for laps in (2, 1):                 # srednia z dwoch okrazen jest spokojniejsza
            old = at(k - laps * MARKS)
            if old is not None and self._clean(k - laps * MARKS, front, back):
                rate = (now - old) / laps
                break
        return now, rate

    def _near(self, me, x, v_me, v_x):
        """Auto innej klasy na torze: (czy przed nami, roznica [s], o ile sekund na okrazenie maleje)."""
        if me.k is None or x.k is None:
            return None
        found = []
        for ahead, front, back in ((True, x, me), (False, me, x)):
            kf = front.k - (front.k - back.k) % MARKS         # to samo miejsce toru, ostatni przejazd
            if kf in front.marks:
                found.append((back.marks[back.k] - front.marks[kf], ahead, front, back, kf))
        if not found:
            return None
        gap, ahead, front, back, kf = min(found, key=lambda f: f[0])
        old_f, old_b = kf - MARKS, back.k - MARKS
        if old_f in front.marks and old_b in back.marks and self._clean(old_f, front) and self._clean(old_b, back):
            return ahead, gap, back.marks[old_b] - front.marks[old_f] - gap
        best_f, best_b = (v_x, v_me) if ahead else (v_me, v_x)
        if (best_f["best_lap"] or 0) > 0 and (best_b["best_lap"] or 0) > 0:
            return ahead, gap, best_f["best_lap"] - best_b["best_lap"]
        return None

    def _event(self, vs, v_me, et, phase):
        by_class = {}
        for v in vs:
            if v["place"] and v["class"] and v["id"] in self.cars:
                by_class.setdefault(v["class"], []).append(v)
        for cars in by_class.values():
            cars.sort(key=lambda v: v["place"])
        mine, me = by_class.get(v_me["class"], []), self.cars.get(v_me["id"])
        if me is None or v_me not in mine:
            return None
        lap = None
        if me.k is not None and me.k - MARKS in me.marks:
            lap = me.marks[me.k] - me.marks[me.k - MARKS]
        lap = v_me["best_lap"] if (v_me["best_lap"] or 0) > 0 and (not lap or lap > 2 * v_me["best_lap"]) else lap
        i = mine.index(v_me)
        ev = {"et": round(et, 1), "done": v_me["laps_done"], "green": phase == GREEN, "in_pits": v_me["in_pits"],
              "place": i + 1, "of": len(mine), "lap": lap and round(lap, 1),
              "ahead": self._neighbour(mine[:i][::-1], me, et, True),
              "behind": self._neighbour(mine[i + 1:], me, et, False), "traffic": []}
        for name, cars in by_class.items():
            if name == v_me["class"]:
                continue
            for n, v in enumerate(cars[:TOP]):
                near = None if v["in_pits"] else self._near(me, self.cars[v["id"]], v_me, v)
                if not near or not lap or near[2] < 0.3:
                    continue
                laps = near[1] / near[2]
                if laps <= SOON:
                    ev["traffic"].append({"id": v["id"], "cls": SPOKEN.get(name, name), "place": n + 1,
                                          "ahead": near[0], "gap": round(near[1], 1), "laps": round(laps, 2)})
        ev["traffic"].sort(key=lambda t: t["laps"])
        return ev

    def _neighbour(self, cars, me, et, ahead):
        for v in cars:
            c = self.cars[v["id"]]
            if et - c.moved > GONE:
                continue
            g = self._gap(c, me) if ahead else self._gap(me, c)
            if g is None or g[0] < 0:           # miejsca wlasnie sie zmieniaja
                return None
            return {"id": v["id"], "gap": round(g[0], 1), "rate": g[1] if g[1] is None else round(g[1], 2),
                    "pit": v["in_pits"], "sectors": self._compare(c, me)}
        return None


def _s(x):
    return (f"{x:.1f}".removesuffix(".0") if x < 10 else f"{x:.0f}") + " seconds"


class Briefing:
    """Kiedy i co powiedziec. Zdania rozdziela '. ', kazde ma wzor w lmu_i18n_pl."""

    def __init__(self, options=None):
        self.set(options or {})
        self.reset()

    def set(self, options):
        self.opt = {**DEFAULTS, **{k: v for k, v in options.items() if k in DEFAULTS}}

    def reset(self):
        self.state = None
        self.warned = {}            # auto innej klasy -> kiedy ostatnio sie zblizalo
        self.warned_at = -1e9
        self.pressed = None         # (chwila, numer opcji) ostatniego nacisniecia
        self.told = set()           # (strona, auto) z zapowiedzianym kontaktem w klasie

    def feed(self, ev: dict) -> str:
        """Zdarzenie [RACE]; zwraca ostrzezenie o autach innych klas albo ''."""
        if self.state and ev["et"] < self.state["et"]:
            self.reset()
        self.state = ev
        if not self.opt["traffic"] or not self.racing():
            return ""
        close = [t for t in ev["traffic"] if t["laps"] * (ev["lap"] or 0) <= WARN]
        fresh = [t for t in close if ev["et"] - self.warned.get(t["id"], -1e9) > AGAIN]
        speak = fresh and ev["et"] - self.warned_at >= PAUSE
        for t in close:
            if speak or t not in fresh:         # odlozone ostrzezenie zostaje na pozniej
                self.warned[t["id"]] = ev["et"]
        if not speak:
            return ""
        self.warned_at = ev["et"]
        return self._say([self._warning(t) for t in fresh[:3]])

    def racing(self):
        s = self.state
        return bool(s and s["green"] and not s["in_pits"] and s["done"] >= QUIET)

    @staticmethod
    def _say(parts):
        return ". ".join(parts) + ("." if parts else "")

    @staticmethod
    def _warning(t):
        car = f"P{t['place']} {t['cls']}"
        return f"closing on {car}, {_s(t['gap'])}" if t["ahead"] else f"{car} coming from behind, {_s(t['gap'])}"

    def lap(self, done, remain=None) -> str:
        """Po okrazeniu: co "every" okrazen calosc, a poza kolejka tylko bliski kontakt w klasie."""
        if not self.racing() or (done or 0) <= QUIET:
            return ""
        near = [(side, x["id"]) for side in ("ahead", "behind") if (x := self.state[side]) and self._soon(x, remain)]
        news = [n for n in near if n not in self.told]
        self.told = set(near)
        every = int(self.opt["every"])
        if every and (done - QUIET - 1) % every == 0:
            return self._say((self.gaps(remain) if self.opt["gaps"] else [])
                             + (self.sectors(CLOSE) if self.opt["sectors"] else [])
                             + (self.traffic(1.5) if self.opt["traffic"] else []))
        if every and self.opt["gaps"]:
            return self._say([self._car(side, remain) for side, _ in news])
        return ""

    @staticmethod
    def _laps_to(x):
        return max(1, math.ceil(x["gap"] / -x["rate"])) if x["rate"] is not None and x["rate"] <= -STEADY else None

    def _soon(self, x, remain):
        n = None if x["pit"] else self._laps_to(x)
        return n is not None and n <= SOON and (remain is None or n <= remain)

    def gaps(self, remain=None) -> list[str]:
        s = self.state
        return [f"position {s['place']} of {s['of']}", *filter(None, (self._car("ahead", remain), self._car("behind", remain)))]

    def _car(self, side, remain):
        x = self.state[side]
        if not x:
            return None
        if x["pit"]:
            return f"car {side} is in the pits"
        if self.state["lap"] and x["gap"] >= self.state["lap"]:
            return f"car {side} is more than a lap away"
        text, rate, n = f"{side} {_s(x['gap'])}", x["rate"], self._laps_to(x)
        if rate is None or not self.state["green"]:
            return text
        if abs(rate) < STEADY:
            return text + ", gap steady"
        if n is None:
            return text + (", losing" if side == "ahead" else ", pulling away") + f" {rate:.1f} per lap"
        late = remain is not None and n > remain
        text += f", {'you are catching' if side == 'ahead' else 'catching you'} {-rate:.1f} per lap"
        return text + (", not before the finish" if late else f", contact in {n} lap{'s' if n > 1 else ''}")

    def sectors(self, near=math.inf) -> list[str]:
        """Gdzie sasiad jest szybszy, a gdzie my."""
        out = []
        for side in ("ahead", "behind"):
            x = self.state[side]
            if not x or not x["sectors"] or x["pit"] or x["gap"] > near:
                continue
            d = x["sectors"]
            theirs, ours = ([i for i in range(3) if k * d[i] >= STEADY - 1e-9] for k in (-1, 1))
            if theirs:
                text = f"car {side} is faster in {self._names(theirs)}, by {-sum(d[i] for i in theirs):.1f}"
                out.append(text + (f", most in sector {d.index(min(d)) + 1}" if len(theirs) == 3 else ""))
            if ours:
                out.append(f"you are faster than the car {side} in {self._names(ours)}, by {sum(d[i] for i in ours):.1f}")
            if not theirs and not ours:
                out.append(f"car {side} has the same pace in all sectors")
        return out

    @staticmethod
    def _names(which):
        if len(which) == 3:
            return "all sectors"
        return f"sectors {which[0] + 1} and {which[1] + 1}" if len(which) == 2 else f"sector {which[0] + 1}"

    def traffic(self, laps=SOON) -> list[str]:
        out = []
        for t in self.state["traffic"][:3]:
            if t["laps"] <= laps:
                n = round(t["laps"])
                out.append(self._warning(t) + (f", in {n} lap{'s' if n > 1 else ''}" if n else ""))
        return out

    def next_kind(self, now) -> str:
        """Jeden przycisk: pierwsze nacisniecie = wybrana opcja, kolejne zaraz po nim = nastepna z listy."""
        k = KINDS.index(self.opt["kind"]) if self.opt["kind"] in KINDS else 0
        if self.pressed and 0 <= now - self.pressed[0] < CHANGE:
            k = (self.pressed[1] + 1) % len(KINDS)
        self.pressed = now, k
        return KINDS[k]

    def press(self, kind, fuel="", remain=None) -> str:
        """Przycisk na kierownicy: zawsze jakas odpowiedz, takze na pierwszych okrazeniach."""
        out, s = [], self.state
        if s and kind in (KINDS[0], KINDS[1]):
            out += self.gaps(remain)
        if s and kind in (KINDS[0], KINDS[2]):
            out += self.sectors() or (["no sector times to compare yet"] if kind == KINDS[2] else [])
        if s and kind in (KINDS[0], KINDS[3]):
            out += self.traffic() or (["no top five car of another class nearby"] if kind == KINDS[3] else [])
        text = self._say(out)
        if kind in (KINDS[0], KINDS[4]):
            if kind == KINDS[0] and s and remain:
                text += f"{' ' if text else ''}{remain} lap{'s' if remain > 1 else ''} to go."
            text += f"{' ' if text and fuel else ''}{fuel}"
        return text or "No data yet."

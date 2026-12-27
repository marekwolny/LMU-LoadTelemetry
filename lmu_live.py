"""Dane na zywo dla paneli VR: jedna klatka pamieci gry -> liczby gotowe do narysowania.

Bez okien i bez Windows, zeby dalo sie to sprawdzic na nagraniach (tests/test_live.py).
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from datetime import datetime

import lmu_refs
import lmu_shift
import lmu_shm as L

G = 9.81
TRAIL_SECONDS = 10.0
TRAIL_STEP = 0.033
FREEZE = 3.0                # s za linia: wynik calego okrazenia zamiast biezacej delty
SHIFT_LEAD = 0.35           # s: od niebieskich do zmiany (obraz w goglach i reakcja); 0.15 w grze bylo za pozno
MAX_LEAD = 0.05             # ale najwyzej o 5% obrotow zmiany: buksowanie nie zapala diod za wczesnie
SHIFT_EARLY = 0.007         # i ok. 60 obr/min wczesniej: dolna czesc zakresu, w ktorym zmieniaja najszybsi
LOCK, SPIN = 0.3, 0.1       # poslizg kola: blokada przy hamowaniu, buksowanie na gazie
DENTS_FRONT, DENTS_REAR = (1, 0, 7), (3, 4, 5)    # mDentSeverity: 0 = przod, dalej w lewo dookola auta
LEDS = 10
LED_RANGE = 0.07            # ostatnie 7% obrotow przed zmiana; szerzej zielone swieca tuz po zmianie (krotkie przelozenia)
RATE_SMOOTH = 0.25          # s: wygladzanie tempa obrotow (nierownosci toru kolysza nimi o ~100 obr/min)
SHIFT_THROTTLE = 0.8        # sygnal zmiany tylko na gazie


def txt(b) -> str:
    return b.split(b"\0", 1)[0].decode("utf-8", "replace") if isinstance(b, bytes) else str(b)


def player(sm):
    """(telemetria, scoring) auta gracza albo (None, None)."""
    tel, i = sm.telemetry, int(sm.telemetry.playerVehicleIdx)
    if not tel.playerHasVehicle or i >= min(int(tel.activeVehicles), L.MAX_VEHICLES):
        return None, None
    t = tel.telemInfo[i]
    for k in range(min(max(int(sm.scoring.scoringInfo.mNumVehicles), 0), L.MAX_VEHICLES)):
        s = sm.scoring.vehScoringInfo[k]
        if s.mID == t.mID:
            return t, s
    return None, None


class Lap:
    """Probki biezacego okrazenia."""

    def __init__(self, number, start, whole):
        self.number, self.start, self.whole = number, start, whole
        self.rows = []              # (metry, gaz, hamulec, skret, bieg, m/s, 0, 0, zegar) jak w to_tinypedal
        self.pits = self.invalid = False
        self.used = None            # (zuzycie opon, paliwo, energia) na starcie

    def add(self, dist, t, row):
        if not self.rows or dist > self.rows[-1][0] + 0.5:
            self.rows.append((dist, *row, 0.0, 0.0, t))

    def trace(self, total):
        return lmu_refs.Trace([(r[0], r[8] - self.start) for r in self.rows] if len(self.rows) > 1 else [], time=total)


class ShiftLights:
    """Diody po kolei w rownych krokach obrotow; krok po ostatniej czerwonej wszystkie naraz: zmiana biegu.

    Diody i sygnal licza sie z tych samych obrotow (z wyprzedzeniem), wiec sygnal nie wyprzedza czerwonych.
    """

    def __init__(self):
        self.gear, self.step = None, 0

    def update(self, gear, top, rpm, rate, target, thr):
        """(ile diod, czy zmieniac). top: najwyzszy bieg, nie ma na co zmienic."""
        if gear != self.gear:
            self.gear, self.step = gear, 0
        if gear < 1 or top or target <= 0:
            self.step = 0
            return 0, False
        target *= 1 - SHIFT_EARLY
        ahead = rpm + min(max(rate, 0.0) * SHIFT_LEAD, target * MAX_LEAD)
        # krok LEDS = ostatnia czerwona, LEDS + 1 = obroty zmiany
        x = LEDS + 1 + (ahead - target) / (target * LED_RANGE) * (LEDS + 1)
        step = min(max(math.floor(x), 0), LEDS + 1)
        if step > LEDS > self.step:
            self.step = LEDS                            # ostatnia czerwona zawsze mignie przed niebieskimi
        elif step > self.step or x < self.step - (4.5 if self.step > LEDS else 3):
            self.step = step                            # cofa sie dopiero o kilka krokow: diody nie migocza
        return min(self.step, LEDS), self.step > LEDS and thr > SHIFT_THROTTLE


class Live:
    def __init__(self, folder=None, own_shift=None, save=True):
        self.folder, self.save = folder, save
        self.own_shift = own_shift if own_shift is not None else lmu_shift.load_own()
        self.combo = None
        self.saver = None
        self.suspension = None          # z lokalnej strony gry (vr_panel.Game); None = gra nie podala
        self._new_combo(None)

    # -------------------------------------------------------------- sesja
    def _new_combo(self, combo):
        self.combo = combo
        self.ref_file = lmu_refs.file_for(combo[0], combo[1], self.folder) if combo else None
        self.ref_time = self.ref_seen = None
        self.ref = self.ref_info = None
        self._new_session()

    def _new_session(self):
        self.lap = self.pending = None
        self.session_best = self.stint_best = self.last = None
        self.last_et = -1.0
        self.frozen = None
        self.trail = deque()
        self.speed_min = self.speed_max = self.fastest = 0.0
        self.slowing = False
        self.brake_peak = self.brake_max = self.brake_prev = 0.0
        self.braking = False
        self.lock_f = self.lock_r = 0.0
        self.grab = False               # blokada albo ABS od ostatniej probki wykresu
        self.g_trace = deque(maxlen=90)
        self.g_max = 0.0
        self.bias0 = None
        self.rpm_prev = None
        self.rpm_rate = 0.0
        self.lights = ShiftLights()
        self.rpm_top = 0.0
        self.torque_top = self.power_top = 0.0
        self.wear_lap = None
        self.laps_used = []             # (paliwo, energia) na okrazenie
        self.lap_times = []
        self.weather = deque()
        self.prev_t = None

    def _load_ref(self, now):
        """Okrazenie odniesienia; wczytane na nowo, gdy zmieni je okno aplikacji."""
        if self.ref_seen is not None and now - self.ref_seen < 1.0:
            return
        self.ref_seen = now
        try:
            m = self.ref_file.stat().st_mtime_ns
        except OSError:
            m = None
        if m == self.ref_time:
            return
        d = lmu_refs.load(self.ref_file) if m else None
        if m and d is None:
            return                      # akurat podmieniany: sprobujemy za sekunde
        self.ref_time = m
        lap = lmu_refs.reference(d)
        self.ref = lmu_refs.Trace(lap["delta"], lap.get("telemetry") or [], lap["time"]) if lap else None
        self.ref_info = {"time": lap["time"], "driver": lap.get("driver", ""),
                         "own": not d.get("ref")} if lap else None

    # -------------------------------------------------------------- klatka
    def feed(self, sm, now=None) -> dict | None:
        """None = brak auta gracza albo ta sama klatka co poprzednio."""
        now = time.monotonic() if now is None else now
        t, s = player(sm)
        if t is None:
            return None
        sc = sm.scoring.scoringInfo
        track, cls, vehicle = txt(sc.mTrackName), txt(s.mVehicleClass), txt(t.mVehicleName)
        combo = (track, cls, vehicle, int(sc.mSession))
        et = float(t.mElapsedTime)
        if self.combo is None or combo[:3] != self.combo[:3]:
            self._new_combo(combo)
        elif combo != self.combo or et < self.last_et - 2.0:
            self.combo = combo
            self._new_session()
        if et <= self.last_et:
            return None                 # ta sama klatka
        dt = min(et - self.last_et, 0.2) if self.last_et >= 0 else 0.0
        self.last_et = et
        self._load_ref(now)

        vel = t.mLocalVel
        speed = math.sqrt(vel.x ** 2 + vel.y ** 2 + vel.z ** 2)
        # scoring podaje polozenie 5 razy/s: miedzy odczytami dokladamy przejechana droge
        dist = float(s.mLapDist) + speed * min(max(et - float(sc.mCurrentET), 0.0), 0.5)
        thr, brk = float(t.mUnfilteredThrottle), float(t.mUnfilteredBrake)
        length, since = float(sc.mLapDist), et - float(t.mLapStartET)
        # numer okrazenia (telemetria) i polozenie (scoring) nie zmieniaja sie w tej samej chwili
        if length > 0 and since < 2 and dist > length * 0.9:
            dist -= length
        elif length > 0 and since > 10 and dist < length * 0.1 and self.lap and self.lap.rows \
                and self.lap.rows[-1][0] > length * 0.9:
            dist += length
        self._laps(t, s, sc, et, dist, speed, thr, brk)
        out = {"track": track, "cls": cls, "vehicle": vehicle, "et": et, "dist": dist,
               "lap": int(t.mLapNumber), "place": int(s.mPlace), "in_pits": bool(s.mInPits),
               "time": et - float(t.mLapStartET) if self.lap and self.lap.whole else None,
               "invalid": bool(t.mLapInvalidated),
               "best": float(s.mBestLapTime) if s.mBestLapTime > 0 else None,
               "speed": speed, "gear": int(t.mGear), "gears": int(t.mMaxGears),
               "throttle": thr, "brake": brk, "clutch": float(t.mUnfilteredClutch),
               "throttle_f": float(t.mFilteredThrottle), "brake_f": float(t.mFilteredBrake),
               "ffb": abs(float(sm.generic.FFBTorque)), "limiter": bool(t.mSpeedLimiterActive),
               "soc": float(t.mSoC) if t.mSoC > 0 else None,
               "tc": int(t.mTC), "abs": int(t.mABS), "tc_on": bool(t.mTCActive), "abs_on": bool(t.mABSActive)}
        out.update(self._deltas(et, dist))
        out.update(self._engine(t, track, cls, vehicle, dt, thr))
        out.update(self._brakes(t, speed, thr, brk, dt))
        out.update(self._speeds(speed, thr, brk, et))
        out.update(self._tyres(t, s))
        out.update(self._weather(sc, et))
        out.update(self._damage(t))
        self._trail(et, dist, thr, brk, speed)
        out["trail"], out["trail_et"] = self.trail, et
        return out

    # -------------------------------------------------------------- okrazenia
    def _laps(self, t, s, sc, et, dist, speed, thr, brk):
        n = int(t.mLapNumber)
        tyres = [float(t.mWheel[i].mWear) for i in range(4)]
        state = (tyres, float(t.mFuel), float(t.mVirtualEnergy))
        if self.lap is None or n != self.lap.number:
            old, start = self.lap, float(t.mLapStartET)
            if old and n == old.number + 1 and old.whole and start > old.start:
                self.pending = (old, start - old.start, et, state)
                if self.ref and not old.pits:
                    self.frozen = (et + FREEZE, start - old.start - self.ref.time)
            self.lap = Lap(n, start, whole=old is not None and n == old.number + 1)
            self.lap.used = state
        if s.mInPits:
            self.lap.pits = True
            self.stint_best = None
            self.wear_lap = None
        self.lap.invalid = self.lap.invalid or bool(t.mLapInvalidated)
        if dist >= 0:
            self.lap.add(dist, et, (thr, brk, float(t.mUnfilteredSteering), int(t.mGear), speed))
        if self.pending and et - self.pending[2] >= 1.0:        # oficjalny czas przychodzi chwile po linii
            self._finish(*self.pending[:2], self.pending[3], t, s, sc)
            self.pending = None

    def _finish(self, lap, total, state, t, s, sc):
        official = float(s.mLastLapTime)
        length = float(sc.mLapDist)
        whole = lap.rows and lap.rows[-1][0] > length * 0.97 and lap.rows[0][0] < length * 0.03
        valid = official > 0 and abs(official - total) < 0.3 and not lap.invalid
        total = official if valid else total
        if not lap.pits:
            wear = [a - b for a, b in zip(lap.used[0], state[0])]
            if min(wear) >= 0:
                self.wear_lap = wear
            used = (lap.used[1] - state[1], lap.used[2] - state[2])
            if used[0] > 0.05:
                self.laps_used = (self.laps_used + [used])[-5:]
                self.lap_times = (self.lap_times + [total])[-5:]
        trace = lap.trace(total) if whole and not lap.pits else None
        if trace:
            self.last = trace
            if valid:
                if not self.session_best or total < self.session_best.time:
                    self.session_best = trace
                if not self.stint_best or total < self.stint_best.time:
                    self.stint_best = trace
        if self.save and int(s.mControl) == 0 and not lap.pits and total > 10:    # 0 = prowadzi gracz, nie AI ani powtorka
            entry = {"time": round(total, 4), "driver": txt(s.mDriverName), "vehicle": txt(t.mVehicleName),
                     "date": f"{datetime.now():%Y-%m-%d %H:%M}", "source": "live", "valid": valid,
                     "session": int(sc.mSession)}
            args = (self.combo[0], self.combo[1], entry, lap if trace and valid else None, length, self.folder)
            self.saver = threading.Thread(target=self._store, args=args)
            self.saver.start()

    @staticmethod
    def _store(track, cls, entry, lap, length, folder):
        """W osobnym watku: zapis nie moze zatrzymac obrazu na prostej startowej."""
        built = None
        if lap:
            from to_tinypedal import build_lap
            rows = [(d, a, b, st, g, v, x, z, e) for d, a, b, st, g, v, x, z, e in lap.rows]
            built = build_lap(rows, length, lap.start, entry["time"], 5.0)
        try:
            if built:
                lmu_refs.add_own(track, cls, dict(entry, delta=built[0], telemetry=built[1]), folder)
            else:
                lmu_refs.add_history(track, cls, entry, folder)
        except OSError as e:
            print(f"[VR] could not save the lap: {e}", flush=True)

    def _deltas(self, et, dist):
        now = et - self.lap.start
        live = self.lap.whole and dist >= 0

        def diff(trace):
            base = trace.at(dist) if trace and live else None
            return now - base if base is not None else None
        out = {"delta": diff(self.ref), "d_session": diff(self.session_best), "d_stint": diff(self.stint_best),
               "d_last": diff(self.last), "ref": self.ref_info, "frozen": False}
        if self.frozen and et < self.frozen[0]:
            out["delta"], out["frozen"] = self.frozen[1], True
        return out

    # -------------------------------------------------------------- silnik i bieg
    def _engine(self, t, track, cls, vehicle, dt, thr):
        rpm, gear, limit = float(t.mEngineRPM), int(t.mGear), float(t.mEngineMaxRPM)
        if dt > 0:
            if self.rpm_prev and self.rpm_prev[1] == gear:
                self.rpm_rate += ((rpm - self.rpm_prev[0]) / dt - self.rpm_rate) * min(1.0, dt / RATE_SMOOTH)
            else:
                self.rpm_rate = 0.0
        self.rpm_prev = (rpm, gear)
        self.rpm_top = max(self.rpm_top, rpm)
        torque = float(t.mEngineTorque)
        power = torque * rpm / 9549.3
        self.torque_top, self.power_top = max(self.torque_top, torque), max(self.power_top, power)
        car = lmu_shift.identify(cls, vehicle, txt(t.mVehicleModel), limit)
        p = lmu_shift.points(car, track, limit, self.own_shift)
        target = (p["gears"].get(gear, p["any"]) if p else limit) or 0
        top = bool(t.mMaxGears and gear >= t.mMaxGears)
        leds, now = self.lights.update(gear, top, rpm, self.rpm_rate, target, thr)
        return {"rpm": rpm, "rpm_max": limit, "rpm_top": self.rpm_top, "shift": target,
                "shift_source": p["source"] if p else None, "leds": leds,
                "shift_now": now,
                "turbo": float(t.mTurboBoostPressure) / 1e5, "torque": torque, "power": power,
                "torque_top": self.torque_top, "power_top": self.power_top,
                "water": float(t.mEngineWaterTemp), "oil": float(t.mEngineOilTemp)}

    # -------------------------------------------------------------- hamulce, poslizg, przeciazenia
    def _brakes(self, t, speed, thr, brk, dt):
        slip = []
        for i in range(4):
            w = t.mWheel[i]
            r = w.mStaticUndeflectedRadius / 100.0 * 0.97       # toczy sie na troche mniejszym promieniu
            slip.append(1 - abs(float(w.mRotation)) * r / speed if r > 0.1 and speed > 5 else 0.0)
        self.locked = brk > 0.05 and max(slip) > LOCK
        self.spinning = thr > 0.05 and brk < 0.05 and min(slip) < -SPIN
        # zbierane miedzy probkami wykresu: ABS i krotka blokada trwaja czasem jedna klatke
        self.grab = self.grab or self.locked or (brk > 0.05 and bool(t.mABSActive))
        lon, lat = float(t.mLocalAccel.z) / G, float(t.mLocalAccel.x) / G
        if brk > 0.05 and speed > 5:
            if not self.braking:
                self.braking, self.brake_peak, self.lock_f, self.lock_r = True, 0.0, 0.0, 0.0
            self.brake_peak = max(self.brake_peak, lon)         # +z = do tylu, czyli hamowanie
            self.lock_f += dt if max(slip[:2]) > LOCK else 0.0
            self.lock_r += dt if max(slip[2:]) > LOCK else 0.0
        elif brk < 0.01:
            self.braking = False
            self.brake_max = max(self.brake_max, self.brake_peak)
        self.g_trace.append((lat, lon))
        self.g_max = max(self.g_max, abs(lat)) if speed > 10 else self.g_max
        front = (1 - float(t.mRearBrakeBias)) * 100
        if self.bias0 is None:
            self.bias0 = front
        return {"bias": front if 0 < t.mRearBrakeBias < 1 else None, "bias_diff": front - self.bias0,
                "migration": int(t.mMigration), "migration_max": int(t.mMigrationMax),
                "decel": self.brake_peak, "decel_max": max(self.brake_max, self.brake_peak),
                "lock_f": self.lock_f, "lock_r": self.lock_r, "locked": self.locked, "spinning": self.spinning,
                "g_lat": lat, "g_lon": lon, "g_max": self.g_max, "g_trace": self.g_trace}

    def _speeds(self, speed, thr, brk, et):
        """Predkosc w ostatnim zakrecie i na koncu ostatniej prostej."""
        slow = thr < 0.5 or brk > 0.02
        if slow and not self.slowing:
            self.speed_max, self.speed_min = speed, speed
        self.slowing = slow
        self.speed_min = min(self.speed_min, speed) if slow else self.speed_min
        self.fastest = max(self.fastest, speed)
        return {"speed_min": self.speed_min, "speed_max": self.speed_max, "speed_top": self.fastest}

    # -------------------------------------------------------------- opony i pogoda
    def _tyres(self, t, s):
        wheels = [t.mWheel[i] for i in range(4)]
        load = [max(float(w.mTireLoad), 0.0) for w in wheels]
        total = sum(load)
        left = [float(w.mWear) for w in wheels]
        fuel_laps = None
        if self.laps_used:
            per = [sum(u[k] for u in self.laps_used) / len(self.laps_used) for k in (0, 1)]
            left_now = (float(t.mFuel), float(t.mVirtualEnergy))
            ways = [a / p for a, p in zip(left_now, per) if p > 1e-4 and a > 0]
            fuel_laps = min(ways) if ways else None
        tyres = []
        lap_time = sum(self.lap_times) / len(self.lap_times) if self.lap_times else None
        for i, w in enumerate(wheels):
            a, b, c = (float(x) - 273.15 for x in w.mTemperature)
            wear = self.wear_lap[i] if self.wear_lap else None
            laps = left[i] / wear if wear and wear > 1e-5 else None
            tyres.append({"temps": (a, b, c), "carcass": float(w.mTireCarcassTemperature) - 273.15,
                          "optimal": float(w.mOptimalTemp) - 273.15 if w.mOptimalTemp > 250 else None,
                          "left": left[i], "wear": wear, "laps": laps,
                          "minutes": laps * lap_time / 60 if laps and lap_time else None,
                          "end": left[i] - wear * fuel_laps if wear is not None and fuel_laps else None,
                          "load": load[i], "share": load[i] / total if total > 0 else 0.0,
                          "brake": float(w.mBrakeTemp) - 273.15, "flat": bool(w.mFlat)})
        return {"tyres": tyres, "compounds": (txt(t.mFrontTireCompoundName), txt(t.mRearTireCompoundName)),
                "fuel": float(t.mFuel), "fuel_laps": fuel_laps}

    def _weather(self, sc, et):
        now = (et, float(sc.mTrackTemp), float(sc.mAmbientTemp), float(sc.mRaining), float(sc.mAvgPathWetness))
        if not self.weather or et - self.weather[-1][0] >= 5:
            self.weather.append(now)
        while et - self.weather[0][0] > 60:
            self.weather.popleft()
        old = self.weather[0]
        return {"track_temp": now[1], "air_temp": now[2], "rain": now[3], "wet": now[4],
                "trend": tuple(a - b for a, b in zip(now[1:], old[1:]))}

    def _damage(self, t):
        """Uszkodzenia 0..1. Gra daje kazdemu z 8 miejsc karoserii tylko 0, 1 albo 2, wiec przod i tyl
        (po 3 miejsca) ida co 1/6. Zawieszenie: gorsze kolo osi; None = brak danych."""
        dents = [min(int(d), 2) for d in t.mDentSeverity]
        body = lambda places: sum(dents[i] for i in places) / (2 * len(places))
        susp = []
        for axle in ((0, 1), (2, 3)):
            if any(t.mWheel[i].mDetached for i in axle):
                susp.append(1.0)
            else:
                susp.append(max(self.suspension[i] for i in axle) if self.suspension else None)
        # jedyna czesc, ktora w LMU odpada (poza kolami), to tylne skrzydlo
        return {"dmg_front": body(DENTS_FRONT), "dmg_rear": 1.0 if t.mDetached else body(DENTS_REAR),
                "susp_front": susp[0], "susp_rear": susp[1]}

    def _trail(self, et, dist, thr, brk, speed):
        if self.trail and et - self.trail[-1][0] < TRAIL_STEP:
            return
        ref = self.ref.inputs(dist) if self.ref else None
        self.trail.append((et, thr, brk, speed, ref, self.locked, self.spinning, self.grab))
        self.grab = False
        while et - self.trail[0][0] > TRAIL_SECONDS:
            self.trail.popleft()

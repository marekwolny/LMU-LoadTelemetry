"""Inzynier wyscigowy na zywo: komunikaty glosowe po kazdym okrazeniu (do jazdy w VR).

Wejscie: zdarzenia [LAP] z record.py (czas, paliwo / energia, zuzycie, czas do konca sesji).
Wyjscie: tekst do powiedzenia + stan dla panelu VR. Glos: Windows SAPI przez jeden staly
proces PowerShell (System.Speech) - bez dodatkowych bibliotek. Glos w jezyku interfejsu
(polski: Ustawienia > Czas i jezyk > Mowa > Dodaj glosy), inaczej angielski albo domyslny systemu.
"""

from __future__ import annotations

import math
import os
import statistics
import subprocess
import threading

import lmu_strategy

SAVE = 0.1                  # tyle zuzycia da sie zaoszczedzic do mety bez dodatkowego postoju
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class Voice:
    def __init__(self, rate: int = 1):
        self.proc = None
        self.want = "en"          # jezyk glosu, ktorego szukamy w Windows
        self.lang = "en"
        self.voice = ""
        self.rate = rate
        self._lock = threading.Lock()

    def _start(self):
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$all=$s.GetInstalledVoices()|?{$_.Enabled};"
            f"$v=$all|?{{$_.VoiceInfo.Culture.Name -like '{self.want}*'}}|select -First 1;"
            "if(!$v){$v=$all|?{$_.VoiceInfo.Culture.Name -like 'en*'}|select -First 1};"
            "if($v){$s.SelectVoice($v.VoiceInfo.Name)};"
            f"$s.Rate={self.rate};"
            "[Console]::Out.WriteLine('VOICE '+$s.Voice.Name+' '+$s.Voice.Culture.Name);[Console]::Out.Flush();"
            "while(($l=[Console]::In.ReadLine()) -ne $null){ if($l -eq 'STOP'){$s.SpeakAsyncCancelAll()} "
            "elseif($l){$s.SpeakAsync($l)|Out-Null} }")
        self.proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", creationflags=NO_WINDOW)
        first = self.proc.stdout.readline().strip()
        if first.startswith("VOICE "):
            parts = first.split()
            self.voice = " ".join(parts[1:-1])
            self.lang = "pl" if parts[-1].lower().startswith("pl") else "en"

    def ensure(self):
        with self._lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
        return self.lang

    def say(self, text: str):
        if not text:
            return
        try:
            self.ensure()
            self.proc.stdin.write(text.replace("\n", " ") + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            self.proc = None

    def usable(self) -> bool:
        """Glos przez PowerShell jest tylko w Windows."""
        return os.name == "nt"

    def hush(self):
        """Przerywa to, co wlasnie mowi (nowe nacisniecie przycisku)."""
        if self.proc and self.proc.poll() is None:
            self.say("STOP")

    def stop(self):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.stdin.close()
                self.proc.terminate()
        except OSError:
            pass
        self.proc = None


def _num(v, nd, lang):
    s = f"{v:.{nd}f}"
    return s.replace(".", ",") if lang == "pl" else s


def _laptime(t, lang):
    """Czas okrazenia po 'wyscigowemu': 1 24 7 (minuta, sekundy, dziesiate)."""
    t = round(t, 1)          # 1:59.97 -> "2 00 0", not "1 59 0"
    m = int(t // 60)
    sec = t - m * 60
    whole = int(sec)
    tenth = int(round((sec - whole) * 10)) % 10
    return f"{m} {whole:02d} {tenth}" if m else f"{whole} {tenth}"


class Engineer:
    """Laczy zdarzenia okrazen w stan i komunikaty."""

    def __init__(self):
        # z planera wyscigu: strata na alei [s], tankowanie [L/s], opony [s], bak [L], zapas [okr.]
        self.pit = {**lmu_strategy.GUESS, "tank": None, "margin": 0.5}
        self.no_stops = False       # wyscig bez postoju: ani slowa o boksie
        self.estimate = None        # czas postoju wedlug gry [s], gdy wlaczono odczyt z gry
        self.reset()

    def reset(self):
        self.best = None
        self.fuel_rates: list[float] = []
        self.ve_rates: list[float] = []
        self.times: list[float] = []
        self.state = {}
        self.session = None
        self.last_et = 0.0
        self.ve_max = 0.0
        self.told = None            # (postoje, okno otwarte) z ostatniego komunikatu
        self.stopped = False        # po postoju w tym wyscigu
        self.ready = False          # zapowiedzielismy juz zblizajacy sie postoj
        self.enough = False         # powiedziane juz, ze paliwa wystarczy do mety

    def feed(self, ev: dict, lang: str = "en", fuel_on=True, time_on=True) -> str:
        et = ev.get("et") or 0.0
        # inna sesja albo restart tej samej (zegar sie cofnal): rekord i zuzycie od nowa
        if ev.get("session") != self.session or et < self.last_et:
            self.reset()
            self.session = ev.get("session")
        self.last_et = et
        self.stopped = self.stopped or ev.get("session") == "race" and bool(ev.get("in_lap"))
        t = ev.get("time") or 0
        plain = not ev.get("out_lap") and not ev.get("in_lap")
        valid_time = t > 0 and plain
        pb = valid_time and not ev.get("invalid") and (self.best is None or t < self.best - 1e-4)
        delta = (t - self.best) if (valid_time and self.best) else None
        if pb:
            self.best = t
        if valid_time:
            self.times.append(t)
        used = ev.get("fuel_used")
        if used and used > 0.05 and plain:
            self.fuel_rates.append(used)
        veu = ev.get("ve_used")
        if veu and veu > 0.0005 and plain:
            self.ve_rates.append(veu)
        fuel, ve = ev.get("fuel") or 0, ev.get("ve") or 0
        fuel_per = statistics.fmean(self.fuel_rates[-5:]) if self.fuel_rates else None
        use_ve = bool(self.ve_rates) and ve > 0
        if use_ve and fuel_per and fuel / fuel_per < ve / statistics.fmean(self.ve_rates[-5:]):
            use_ve = False              # energia by starczyla, ale wczesniej skonczy sie paliwo w baku
        # shared memory reports energy as a 0..1 fraction - messages use percent
        self.ve_max = max(self.ve_max, ve)
        ve_scale = 100.0 if use_ve and self.ve_max <= 1.0 + 1e-6 else 1.0
        recent = (self.ve_rates if use_ve else self.fuel_rates)[-5:]
        per = statistics.fmean(recent) if recent else None
        amount = ve if use_ve else fuel
        left = amount / per if per else None
        # pelny bak w jednostce, ktora sie liczy; energia nie przyda sie, gdy wczesniej skonczy sie paliwo
        tank = ev.get("tank") or self.pit.get("tank")
        cap = 100.0 / ve_scale if use_ve else tank
        if use_ve and per and tank and fuel_per:
            cap = min(cap, tank / fuel_per * per)
        remain, live = self._to_finish(ev, t, amount, per, cap, tank, use_ve)
        if live and live["stops"] == 1 and self.stopped and remain * per - amount <= per * max(SAVE * remain, 0.5):
            live = None                 # po ostatnim postoju brakuje odrobiny: oszczedzac, a nie zjezdzac drugi raz
        if live and live["stops"]:
            self._refuel(live, amount, per, cap, remain, recent, timed=bool(ev.get("end_et")))
            if use_ve and fuel_per and tank:    # ile litrow musi byc w baku na te sama jazde
                laps = cap / per if live["full"] else remain - live["box"] + self.pit["margin"]
                live["litres"] = min(tank, laps * fuel_per)
        need = (remain * per - amount) if (remain and per) else None
        self.state = {"lap": ev.get("lap"), "time": t if t > 0 else None, "best": self.best,
                      "delta": delta, "pb": pb, "fuel": fuel, "ve": ve, "use_ve": use_ve,
                      "per": per, "left": left, "remain": remain, "need": need,
                      "place": ev.get("place"), "session": ev.get("session"),
                      "invalid": ev.get("invalid"), "ve_scale": ve_scale, "live": live,
                      "after": self._after(ev, live, tank, use_ve, ve_scale)}
        return self.message(lang, fuel_on, time_on)

    def _to_finish(self, ev, t, amount, per, cap, tank, use_ve):
        """(okrazenia do mety, plan postojow); w wyscigu na czas postoje skracaja dystans."""
        laps = ev.get("max_laps") or 0
        by_laps = max(0, laps - ev["done"]) if 0 < laps < 10000 and ev.get("done") is not None else None
        if ev.get("end_et") and ev.get("session") == "race" and ev.get("et", 0) >= self._flag(ev):
            return 0, None                      # to byla ostatnia linia
        if not (ev.get("end_et") and self._flag(ev) > ev.get("et", 0) and self.best):
            return by_laps, by_laps and self._live(ev, amount, per, cap, by_laps)
        pace = max(statistics.median(self.times[-5:] or [t or self.best]), self.best)
        end = self._flag(ev)
        close_call = 0.05 if end > ev["end_et"] else 0.0    # flaga lidera tuz przed nasza linia: licz okrazenie wiecej
        seconds, stops, seen = end - ev["et"], 0, set()
        while True:
            # do mety: okrazenia z tempa + to, na ktorym skonczy sie czas
            driving = max(0.0, seconds - stops * self._stop_time(tank))
            remain = math.floor(driving / pace + close_call) + 1
            if by_laps is not None:             # limit okrazen i czasu naraz: co wypadnie pierwsze
                remain = min(remain, by_laps)
            live = self._live(ev, amount, per, cap, remain)
            if not live or live["stops"] == stops or stops in seen:
                return remain, live
            seen.add(stops)
            stops = live["stops"]

    @staticmethod
    def _flag(ev):
        """Kiedy pada flaga: lider konczy okrazenie, na ktorym minal czas, a my dopiero po nim."""
        start, pace = ev.get("leader") or (0, 0)
        if not start or not pace or start > ev["end_et"]:
            return ev["end_et"]
        return start + math.ceil((ev["end_et"] - start) / pace) * pace

    def _refuel(self, live, amount, per, cap, remain, recent, timed):
        """Ile dolac: wedlug zuzycia z szybszych okrazen, bo srednia z jazdy w tunelu bywa za niska."""
        high = max(per, sorted(recent)[-2]) if len(recent) > 2 else per
        rest = amount - live["box"] * per
        # wyscig na czas konczy sie nieraz okrazenie pozniej, niz wychodzi z zegara: cale okrazenie zapasu
        margin = max(self.pit["margin"], 1.0) if timed else self.pit["margin"]
        if live["stops"] == 1:
            live["add"] = max(live["add"], min(cap, (remain - live["box"] + margin) * high) - rest)
            live["full"] = live["full"] or live["add"] + rest >= cap * 0.995

    def _live(self, ev, amount, per, cap, remain):
        if self.no_stops or ev.get("session") != "race" or not per or not cap or cap / per < 2:
            return None
        return lmu_strategy.live(amount, per, cap, remain, self.pit["margin"])

    def _stop_time(self, litres):
        return self.pit["lane"] + (litres or 0.0) / self.pit["rate"]

    def _after(self, ev, live, tank, use_ve, ve_scale):
        """Miejsce w klasie po zjezdzie teraz: postoj z tankowaniem z planu, bez zmiany opon."""
        if not live or not live["stops"] or not ev.get("rivals"):
            return None
        litres = live["add"] * ve_scale / 100.0 * (tank or 0.0) if use_ve else live["add"]
        lost = self.pit["lane"] + self.estimate if self.estimate else self._stop_time(litres)
        return dict(lmu_strategy.after_stop(ev["rivals"], lost), lost=lost)

    def status(self, lang="en") -> str:
        """Paliwo i postoje na zadanie: calosc, bez wplywu na to, co inzynier powie po okrazeniu."""
        old, self.told, self.enough, self.ready = (self.told, self.enough, self.ready), None, False, True
        try:
            return self.message(lang, True, False)
        finally:
            self.told, self.enough, self.ready = old

    def message(self, lang="en", fuel_on=True, time_on=True) -> str:
        s = self.state
        out = []
        if time_on and s.get("time"):
            if s.get("pb"):
                out.append("Personal best! " + _laptime(s["time"], lang))
            else:
                out.append(_laptime(s["time"], lang))
                if s.get("delta") is not None and s["delta"] > 0.05:
                    out.append(f"plus {_num(s['delta'], 1, lang)}")
            if s.get("invalid"):
                out.append("lap invalid")
        if fuel_on and s.get("left") is not None and not (s.get("session") == "race" and s.get("remain") == 0):
            left, live = s["left"], s.get("live")
            finish = s.get("session") == "race" and s.get("remain") is not None and left >= s["remain"]
            need = s.get("need")
            # wystarczy do mety bez postoju: mowimy to raz i konczymy temat, dopoki sie to nie zmieni
            enough = s.get("session") == "race" and need is not None and need <= 0
            quiet, self.enough = enough and self.enough, enough
            if quiet:
                return ". ".join(out) + ("." if out else "")
            if left < 1.6 and not finish:
                out.append(f"Warning, fuel for {_num(left, 1, lang)} laps" + ("" if self.no_stops else ", box box"))
            else:
                out.append(f"fuel for {_num(left, 1, lang)} laps")
            k = s.get("ve_scale", 1.0) if s["use_ve"] else 1.0
            u = " percent" if s["use_ve"] else " litres"
            amount = lambda x: _num(x * k, 0 if s["use_ve"] else 1, lang)
            if live and live["stops"]:
                talk = self._pit_talk(s, live, amount, u, k, lang)
                if not talk:
                    out.pop()               # do postoju daleko i nic nowego: bez "paliwo na 14 okrazen" co okrazenie
                out += talk
            elif need is not None and s.get("session") == "race":
                if need > 0 and s.get("remain"):
                    out.append(f"short {amount(need)}{u} to the finish, save "
                               f"{_num(need / s['remain'] * k, 2 if not s['use_ve'] else 1, lang)} per lap")
                elif need <= 0:
                    out.append(f"fuel to the finish ok, {amount(-need)}{u} spare")
        return ". ".join(out) + ("." if out else "")

    def _pit_talk(self, s, live, amount, u, k, lang):
        """O postoju mowimy, gdy cos sie zmienia: nowa liczba postojow, otwarte okno, ostatnie 3 okrazenia."""
        now = (live["stops"], live["first"] == 0)
        fresh, self.told = now != self.told, now
        out = []
        close = live["box"] <= 3
        first, self.ready = close and not self.ready, close
        if close:
            if first and live["box"] > 1:
                out.append("get ready for the stop")
            if s["left"] >= 1.6:                # ponizej jest juz ostrzezenie "box box"
                out.append("box this lap" if live["box"] <= 1 else f"box within {live['box']} laps")
            up = math.ceil(live["add"] * k - 1e-6)      # w gore: zaokraglenie w dol to wyschniety bak
            out.append("fill it up" if live["full"] else f"add {up}{u}")
            if live.get("litres") and not live["full"]:
                out.append(f"at least {math.ceil(live['litres'])} litres in the tank after the stop")
        elif fresh:
            out.append(f"{live['stops']} stop{'s' if live['stops'] > 1 else ''} to go")
            out.append("pit window open" if now[1] else f"pit window in {live['first']} laps")
        if live["save"] and (fresh or live["box"] <= 3):
            out.append(f"save {_num(live['save'] * k, 2, lang)}{u} per lap to skip one stop")
        after = s.get("after")
        if after and (now[1] and fresh or live["box"] <= 3):
            out.append(f"after the stop position {after['place']}")
        return out

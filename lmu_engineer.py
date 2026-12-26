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

    def feed(self, ev: dict, lang: str = "en", fuel_on=True, time_on=True) -> str:
        et = ev.get("et") or 0.0
        # inna sesja albo restart tej samej (zegar sie cofnal): rekord i zuzycie od nowa
        if ev.get("session") != self.session or et < self.last_et:
            self.reset()
            self.session = ev.get("session")
        self.last_et = et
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
        use_ve = bool(self.ve_rates) and ve > 0
        # shared memory reports energy as a 0..1 fraction - messages use percent
        self.ve_max = max(self.ve_max, ve)
        ve_scale = 100.0 if use_ve and self.ve_max <= 1.0 + 1e-6 else 1.0
        recent = (self.ve_rates if use_ve else self.fuel_rates)[-5:]
        per = statistics.fmean(recent) if recent else None
        amount = ve if use_ve else fuel
        left = amount / per if per else None
        # pelny bak w jednostce, ktora sie liczy; energia nie przyda sie, gdy wczesniej skonczy sie paliwo
        tank = ev.get("tank") or self.pit.get("tank")
        fuel_per = statistics.fmean(self.fuel_rates[-5:]) if self.fuel_rates else None
        cap = 100.0 / ve_scale if use_ve else tank
        if use_ve and per and tank and fuel_per:
            cap = min(cap, tank / fuel_per * per)
        remain, live = self._to_finish(ev, t, amount, per, cap, tank, use_ve)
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
        if not (ev.get("end_et") and ev["end_et"] > ev.get("et", 0) and self.best):
            return by_laps, by_laps and self._live(ev, amount, per, cap, by_laps)
        pace = max(statistics.median(self.times[-5:] or [t or self.best]), self.best)
        seconds, stops, seen = ev["end_et"] - ev["et"], 0, set()
        while True:
            # do mety: okrazenia z tempa + to, na ktorym skonczy sie czas
            remain = math.floor(max(0.0, seconds - stops * self._stop_time(tank)) / pace) + 1
            if by_laps is not None:             # limit okrazen i czasu naraz: co wypadnie pierwsze
                remain = min(remain, by_laps)
            live = self._live(ev, amount, per, cap, remain)
            if not live or live["stops"] == stops or stops in seen:
                return remain, live
            seen.add(stops)
            stops = live["stops"]

    def _live(self, ev, amount, per, cap, remain):
        if ev.get("session") != "race" or not per or not cap or cap / per < 2:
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
        if fuel_on and s.get("left") is not None:
            left, live = s["left"], s.get("live")
            finish = s.get("session") == "race" and s.get("remain") is not None and left >= s["remain"]
            if left < 1.6 and not finish:
                out.append(f"Warning, fuel for {_num(left, 1, lang)} laps, box box")
            else:
                out.append(f"fuel for {_num(left, 1, lang)} laps")
            k = s.get("ve_scale", 1.0) if s["use_ve"] else 1.0
            u = " percent" if s["use_ve"] else " litres"
            amount = lambda x: _num(x * k, 0 if s["use_ve"] else 1, lang)
            need = s.get("need")
            if live and live["stops"]:
                out += self._pit_talk(s, live, amount, u, k, lang)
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
        if live["box"] <= 3:
            if s["left"] >= 1.6:                # ponizej jest juz ostrzezenie "box box"
                out.append("box this lap" if live["box"] <= 1 else f"box within {live['box']} laps")
            out.append("fill it up" if live["full"] else f"add {amount(live['add'])}{u}")
        elif fresh:
            out.append(f"{live['stops']} stop{'s' if live['stops'] > 1 else ''} to go")
            out.append("pit window open" if now[1] else f"pit window in {live['first']} laps")
        if live["save"] and (fresh or live["box"] <= 3):
            out.append(f"save {_num(live['save'] * k, 2, lang)}{u} per lap to skip one stop")
        after = s.get("after")
        if after and (now[1] and fresh or live["box"] <= 3):
            out.append(f"after the stop position {after['place']}")
        return out

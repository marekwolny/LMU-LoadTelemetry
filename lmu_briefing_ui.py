"""Okno "Race briefing": co i kiedy mowi inzynier oraz jeden przycisk na kierownicy."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import ttk

import lmu_briefing
import lmu_i18n
import lmu_theme
import lmu_vjoy
from lmu_view import FONT

BG, CARD, TEXT, MUTED = lmu_theme.BG, lmu_theme.CARD, lmu_theme.TEXT, lmu_theme.MUTED
EVERY = {"off": 0, "every lap": 1, "every 2 laps": 2, "every 3 laps": 3, "every 5 laps": 5}
STOPS = {"detect from fuel": "auto", "race without pit stops": "none"}
NAMES = {"time": "lap time", "gaps": "position and gaps in class, who is catching whom",
         "sectors": "sectors: where the car ahead and behind is faster",
         "traffic": "closing on the top 5 of other classes, and they on you", "fuel": "fuel and pit stops"}
SAMPLE = {"et": 1000.0, "done": 6, "green": True, "in_pits": False, "place": 4, "of": 14, "lap": 105.0,
          "ahead": {"id": 1, "gap": 3.2, "rate": -0.4, "pit": False, "sectors": [0.1, 0.3, 0.0]},
          "behind": {"id": 2, "gap": 1.8, "rate": -0.3, "pit": False, "sectors": [0.0, -0.2, -0.3]},
          "traffic": [{"id": 3, "cls": "GT3", "place": 4, "ahead": True, "gap": 6.0, "laps": 0.8}]}


class Wheel:
    """Czeka w watku na przycisk kontrolera; joyGetPosEx dziala takze, gdy na wierzchu jest gra."""

    def __init__(self, press, learned, devices=None, read=None):
        self.press, self.learned = press, learned
        self.devices = devices or (lambda: [(i, name) for i, name, _axes in lmu_vjoy.list_devices(include_vjoy=False)])
        self.read = read or lmu_vjoy.read_buttons
        self.binding = None         # {"device": nazwa, "button": numer od 1}
        self.learning = False
        self.old = {}               # kontroler -> przyciski wcisniete przy poprzednim odczycie
        self.found, self.looked = [], None
        self.thread, self.end = None, threading.Event()

    def update(self, binding=None, learning=False):
        self.binding, self.learning = binding, learning
        self.old, self.looked = {}, None
        if (binding or learning) and not (self.thread and self.thread.is_alive()):
            self.end.clear()
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def stop(self):
        self.end.set()

    def _run(self):
        while not self.end.wait(0.02) and (self.binding or self.learning):
            self.step(time.monotonic())

    def step(self, now):
        if self.looked is None or now - self.looked > 3 and (self.learning or not self.found):
            self.looked = now       # kontroler mogl zostac wlaczony albo zmienic numer
            self.found = [d for d in self.devices()
                          if self.learning or self.binding and d[1] == self.binding["device"]]
        for i, name in list(self.found):
            mask = self.read(i)
            if mask is None:
                self.found = []
                self.old.pop(i, None)
                return
            new, self.old[i] = mask & ~self.old.get(i, mask), mask      # wcisniete od poczatku sie nie liczy
            if not new:
                continue
            if self.learning:
                self.learning = False
                self.learned({"device": name, "button": (new & -new).bit_length()})
                return
            if self.binding and new >> (self.binding["button"] - 1) & 1:
                self.press()


class BriefingWindow:
    def __init__(self, app):
        self.app = app
        self.win = None
        self.seen = None            # kiedy przyszlo ostatnie zdarzenie [RACE]
        self.cfg = app.settings.setdefault("briefing", {})
        self.talk = lmu_briefing.Briefing(self.cfg)
        put = lambda *what: app.q.put(("brief", *what))
        self.wheel = Wheel(lambda: put("press"), lambda b: put("learned", b))
        self.wheel.update(self.cfg.get("button"))

    def close(self):
        self.wheel.stop()

    # ------------------------------------------------------------ przycisk
    def event(self, kind, *args):
        if kind == "press":
            self.answer(self.talk.next_kind(time.monotonic()))
        elif kind == "learned":
            self._bind(args[0])

    def answer(self, kind):
        """Odpowiedz na przycisk pada zawsze, takze gdy inzynier nie mowi sam z siebie."""
        app = self.app
        fresh = self.seen is not None and time.monotonic() - self.seen < lmu_briefing.STALE
        talk = self.talk if fresh else lmu_briefing.Briefing()
        app.voice.hush()
        lang = app.voice.ensure() if app.voice.usable() else lmu_i18n.LANG
        going = app._recording()
        fuel = app.engineer.status(lang) if going and app.engineer.state else ""
        app._speak(talk.press(kind, fuel, app.engineer.state.get("remain") if going else None), lang, True)

    def sample(self):
        talk, app = lmu_briefing.Briefing(self.cfg), self.app
        talk.state = SAMPLE
        app.voice.hush()
        lang = app.voice.ensure() if app.voice.usable() else lmu_i18n.LANG
        app._speak(talk.press(self.kind.get(), "fuel for 9.5 laps.", 8), lang, True)

    # ------------------------------------------------------------ okno
    def open(self):
        if not (self.win and self.win.winfo_exists()):
            self._build()
        self.win.deiconify()
        self.win.lift()

    def _text(self, parent, text="", bold=False):
        lab = tk.Label(parent, text=text, background=CARD, foreground=TEXT if bold else MUTED, anchor="w",
                       justify="left", font=(FONT, 12, "bold") if bold else (FONT, 10))
        lab.pack(fill="x", pady=(0, 4))
        lmu_theme.autowrap(lab)
        return lab

    def _section(self, title):
        card = self.app._card(self.win, padding=(16, 12))
        card.pack(fill="x", padx=12, pady=(12, 0))
        self._text(card, title, bold=True)
        return card

    def _choice(self, card, label, var, values):
        row = ttk.Frame(card, style="White.TFrame")
        row.pack(fill="x", pady=(2, 4))
        ttk.Label(row, text=label, style="WMuted.TLabel").pack(side="left")
        cb = ttk.Combobox(row, textvariable=var, values=list(values), state="readonly", width=24)
        cb.pack(side="left", padx=(6, 0))
        var.trace_add("write", lambda *_: self._save())

    def _build(self):
        w = self.win = tk.Toplevel(self.app.root)
        w.title("Race briefing")
        w.configure(background=BG)
        k = self.app.scale
        w.geometry(f"{round(680 * k)}x{round(640 * k)}")
        lmu_theme.title_bar(w)
        opt = self.talk.opt
        name = lambda table, value: next((n for n, v in table.items() if v == value), next(iter(table)))
        card = self._section("Automatic, after a lap")
        self._text(card, "Needs the “Voice engineer” switch and a running recording. Gaps start after lap 3: on the "
                         "first two laps they mean nothing.")
        self.every = tk.StringVar(w, value=name(EVERY, opt["every"]))
        self._choice(card, "Gaps and sectors:", self.every, EVERY)
        self.on = {}
        for key in lmu_briefing.PARTS:
            v = self.on[key] = tk.BooleanVar(w, value=bool(opt[key]))
            ttk.Checkbutton(card, text=NAMES[key], variable=v, style="Card.TCheckbutton",
                            command=self._save).pack(anchor="w", pady=1)
        self.stops = tk.StringVar(w, value=name(STOPS, opt["stops"]))
        self._choice(card, "Pit stops:", self.stops, STOPS)
        self._text(card, "When the fuel lasts to the finish, stops are not mentioned at all.")

        card = self._section("One button on the wheel")
        self._text(card, "One press = the option below. Press again within 10 seconds for the next one: everything, "
                         "gaps, sectors, other classes, fuel and stops.")
        row = ttk.Frame(card, style="White.TFrame")
        row.pack(fill="x", pady=(2, 4))
        self.btn = ttk.Button(row, text="Choose the button", command=self._learn)
        self.btn.pack(side="left")
        ttk.Button(row, text="Remove the button", command=lambda: self._bind(None)).pack(side="left", padx=8)
        self.shown = ttk.Label(row, style="WMuted.TLabel")
        self.shown.pack(side="left")
        self.kind = tk.StringVar(w, value=opt["kind"] if opt["kind"] in lmu_briefing.KINDS else lmu_briefing.KINDS[0])
        self._choice(card, "First press:", self.kind, lmu_briefing.KINDS)
        ttk.Button(card, text="Listen to a sample", command=self.sample).pack(anchor="w", pady=(4, 0))
        self._show()

    def _show(self):
        if not (self.win and self.win.winfo_exists()):
            return
        b = self.cfg.get("button")
        self.shown.configure(text="Press a button on the wheel…" if self.wheel.learning else
                             f"Button {b['button']}  ·  {b['device']}" if b else "No button chosen.")

    def _learn(self):
        self.wheel.update(self.cfg.get("button"), learning=True)
        self._show()

    def _bind(self, binding):
        self.cfg["button"] = binding
        self.wheel.update(binding)
        self.app.save_settings()
        self._show()

    def _save(self):
        self.cfg.update(every=EVERY[self.every.get()], stops=STOPS[self.stops.get()], kind=self.kind.get(),
                        **{k: bool(v.get()) for k, v in self.on.items()})
        self.talk.set(self.cfg)
        self.app.save_settings()

"""Grupa "Race": plan wyscigu z tankowaniem, postoje (Twoje i rywali), oszczedzanie paliwa.

Liczby w planie pochodza z Twoich nagran tego toru tym samym autem. Kazda mozna nadpisac: puste pole
= wartosc podana obok. Liczenie: lmu_strategy, dane z gry (wylaczone domyslnie): lmu_gameapi.
"""

from __future__ import annotations

import re
import statistics
import threading
import tkinter as tk
from tkinter import ttk

import lmu_gameapi
import lmu_laps
import lmu_strategy as S
import lmu_theme
import lmu_work
from lmu_view import FONT, fmt_lap

BG, CARD, TEXT, MUTED, LINE = lmu_theme.BG, lmu_theme.CARD, lmu_theme.TEXT, lmu_theme.MUTED, lmu_theme.LINE
tone = lmu_theme.tone
WARN, ACCENT = tone("#c93400"), lmu_theme.ACCENT
PAGES = ("Race plan", "Pit stops", "Fuel saving")
# pole: (podpis, miejsca po przecinku)
FIELDS = {"pace": ("Lap time [s]", 2), "fuel": ("Fuel per lap [L]", 2), "ve": ("Energy per lap [%]", 2),
          "tank": ("Tank [L]", 1), "lane": ("Lost in the pit lane [s]", 1), "rate": ("Refuelling [L/s]", 2),
          "tyres": ("Tyre change [s]", 1), "wear": ("Tyre wear costs [s/lap]", 3), "life": ("Tyres last [laps]", 0)}
VAR_COLS = {"kind": ("Strategy", 196), "stops": ("Stops", 50), "gap": ("Slower by", 86), "sets": ("Tyres", 48),
            "time": ("Race time", 76), "pit": ("Time in pits", 90)}
STOP_COLS = {"stint": ("Stint", 44), "driver": ("Driver", 80), "laps": ("Laps", 82), "at": ("Pit on lap", 70),
             "win": ("Window", 66), "fuel": ("Fuel [L]", 60), "ve": ("Energy [%]", 76),
             "tyres": ("Tyres", 62), "time": ("Stop time", 66), "clock": ("Race clock", 80)}
GAME_OFF = "Unofficial source, read only. Works while recording."
MY_COLS = {"when": ("Session", 130), "lap": ("Lap", 44), "still": ("Stationary", 84), "fuel": ("Fuel added [L]", 110),
           "ve": ("Energy added [%]", 120), "rate": ("Refuelling [L/s]", 120), "tyres": ("Tyres", 64),
           "lane": ("Lost in the pit lane", 130), "lost": ("Lost in total", 94)}
RIV_COLS = {"driver": ("Driver", 170), "cls": ("Class", 96), "laps": ("Laps", 60), "stops": ("Stops", 60),
            "run": ("Average stint [laps]", 140), "at": ("Pitted on laps", 130), "still": ("Stationary", 90),
            "lane": ("In the pit lane", 110), "since": ("Laps since stop", 120)}
SAVE_COLS = {"corner": ("Corner", 90), "less": ("Saved [L]", 90), "slower": ("Lost [s]", 90),
             "cost": ("Cost of 1 L [s]", 120), "coast": ("Longer coasting [m]", 150)}


def clock(t):
    s = int(round(t))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def number(text):
    """"1:45.5" -> 105.5, "5,1" -> 5.1; None, gdy to nie liczba."""
    m = re.fullmatch(r"(?:(\d+):)?(\d+(?:[.,]\d+)?)", str(text).strip())
    return int(m[1] or 0) * 60 + float(m[2].replace(",", ".")) if m else None


def crew(text):
    """"Marek, Jan 1:46.5 5.1" -> kierowcy z wlasnym czasem okrazenia i zuzyciem (oba nieobowiazkowe)."""
    out = []
    for part in text.split(","):
        words = part.split()
        # "5,1" rozcieloby liste, wiec zuzycie tylko z kropka
        nums = [number(w) for w in words if number(w) is not None]
        name = " ".join(w for w in words if number(w) is None)
        if name:
            out.append({"name": name, "pace": next((n for n in nums if n >= 25), None),
                        "fuel": next((n for n in nums if n < 25), None)})
    return out


class StrategyTab:
    def __init__(self, app):
        self.app = app
        self.data: dict = {}            # stem -> {"laps", "me", "scan"}
        self.loading: set = set()
        self.auto: dict = {}            # pole -> (wartosc, skad)
        self.plans: list = []
        self.save_cost = None
        self.game: dict = {}
        self.asking = False
        old = app.settings.get("plan")
        self.saved = old if isinstance(old, dict) else {}
        self.own = self.saved.get("own") if isinstance(self.saved.get("own"), dict) else {}
        self.pits = self.saved.get("pits") if isinstance(self.saved.get("pits"), dict) else {}
        self.track = None
        self.frames = []
        for name in PAGES:
            f = ttk.Frame(app.vnb, padding=8)
            app.vnb.add(f, text=f"  {name}  ")
            self.frames.append(f)
        self._build_plan(self.frames[0])
        self._build_stops(self.frames[1])
        self._build_saving(self.frames[2])

    # ------------------------------------------------------------ budowa
    def _var(self, key, default, kind=tk.StringVar):
        v = self.saved.get(key, default)
        return kind(value=v if isinstance(v, type(default)) else default)

    def _tree(self, parent, cols, height=None):
        box = self.app._card(parent, padding=(8, 6))
        t = ttk.Treeview(box, columns=list(cols), show="headings", selectmode="browse",
                         **({"height": height} if height else {}))
        for c, (text, width) in cols.items():
            t.heading(c, text=text)
            w = round(width * self.app.scale)
            t.column(c, width=w, minwidth=w, anchor="w" if c in ("kind", "driver") else "center", stretch=False)
        ys = ttk.Scrollbar(box, orient="vertical", command=t.yview)
        xs = ttk.Scrollbar(box, orient="horizontal", command=t.xview)
        t.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        t.pack(side="left", fill="both", expand=True)
        t.tag_configure("me", background=tone("#fff5d6"))
        t.tag_configure("skip", foreground=MUTED)
        return box, t

    def _info(self, parent):
        lab = tk.Label(parent, background=BG, foreground=MUTED, anchor="w", justify="left", font=(FONT, 9))
        lab.pack(fill="x", pady=(0, 6))
        lmu_theme.autowrap(lab)
        return lab

    def _build_plan(self, f):
        top = self.app._card(f, padding=(14, 8))
        top.pack(fill="x", pady=(0, 8))

        def lbl(parent, text, **kw):
            return tk.Label(parent, text=text, background=CARD, foreground=MUTED, font=(FONT, 9), anchor="w",
                            justify="left", **kw)
        form = tk.Frame(top, background=CARD)
        form.pack(anchor="w", fill="x")
        self.mode = self._var("mode", "time")
        if self.mode.get() not in ("time", "laps"):
            self.mode.set("time")
        self.minutes, self.laps = self._var("minutes", "120"), self._var("laps", "60")
        self.margin, self.row = self._var("margin", "0.5"), self._var("row", "1")
        self.drivers = self._var("drivers", "")
        self.form = self._var("form", True, tk.BooleanVar)
        self.use_game = self._var("game", False, tk.BooleanVar)

        def field(n, label, widget, span=1):
            """Pole nr n w siatce 4 kolumny x 4 wiersze (wypelnianej kolumnami)."""
            c, r = divmod(n, 4)
            lbl(form, label).grid(row=r, column=c * 2, sticky="w", padx=(0 if c == 0 else 10, 6), pady=2)
            widget.grid(row=r, column=c * 2 + 1, columnspan=span, sticky="w", pady=2)
            return widget
        spin = lambda var, a, b, step: ttk.Spinbox(form, textvariable=var, from_=a, to=b, increment=step, width=5,
                                                   command=self._changed)
        cb = field(0, "Race length in", ttk.Combobox(form, textvariable=self.mode, state="readonly", width=6,
                                                     values=["time", "laps"]))
        cb.bind("<<ComboboxSelected>>", lambda e: self._changed())
        self.w_min = field(1, "Minutes", spin(self.minutes, 10, 1440, 10))
        self.w_laps = field(2, "Laps", spin(self.laps, 2, 1000, 1))
        spins = [self.w_min, self.w_laps, field(3, "Margin [laps]", spin(self.margin, 0, 5, 0.5))]
        self.entry, self.box = {}, {}
        for n, (key, (label, _)) in enumerate(FIELDS.items(), 4):
            self.entry[key] = tk.StringVar()
            e = self.box[key] = field(n, label, ttk.Entry(form, textvariable=self.entry[key], width=6))
            e.bind("<KeyRelease>", lambda ev, k=key: self._typed(k))
            e.bind("<FocusIn>", lambda ev: ev.widget.select_range(0, "end"))
            e.bind("<FocusOut>", lambda ev: self._show_values())
        who = field(13, "Drivers", ttk.Entry(form, textvariable=self.drivers, width=20))
        who.grid_configure(sticky="we")             # w waskim oknie to pole sie zweza, reszta zostaje cala
        form.columnconfigure(7, weight=1)
        form.columnconfigure(8, weight=1000)
        spins += [who, field(14, "Stints in a row", spin(self.row, 1, 6, 1))]
        for w in spins:
            w.bind("<KeyRelease>", lambda e: self._changed())
        ttk.Checkbutton(form, text="formation lap", variable=self.form, style="Card.TCheckbutton",
                        command=self._changed).grid(row=3, column=6, columnspan=2, sticky="w", padx=(12, 0))
        self.legend = lbl(top, "Grey = measured in your recordings, orange = a guess to check. Type your own number to "
                               "replace it, clear the field to go back. Drivers can have their own lap time and fuel: "
                               "Anna, Jan 1:46.5 5.1")
        self.legend.pack(fill="x", pady=(4, 0))
        lmu_theme.autowrap(self.legend)
        game = tk.Frame(top, background=CARD)
        game.pack(fill="x", pady=(4, 0))
        ttk.Checkbutton(game, text="read pit time and weather from the game", variable=self.use_game,
                        style="Card.TCheckbutton", command=self._toggle_game).pack(side="left", anchor="n")
        self.game_lbl = lbl(game, GAME_OFF)
        self.game_lbl.pack(side="left", padx=(10, 0))

        left = ttk.Frame(f, width=round(400 * self.app.scale))
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)
        self.info = self._info(left)
        box, self.var_tree = self._tree(left, VAR_COLS, height=4)
        box.pack(fill="x")
        self.var_tree.bind("<<TreeviewSelect>>", lambda e: self._show_variant())
        self.advice = self._info(left)
        self.advice.configure(foreground=TEXT)
        self.advice.pack_configure(pady=6)
        right = ttk.Frame(f)
        right.pack(side="left", fill="both", expand=True)
        card = self.app._card(right, padding=(8, 6))
        card.pack(fill="x")
        self.line = tk.Canvas(card, height=round(74 * self.app.scale), background=CARD, highlightthickness=0)
        self.line.pack(fill="x")
        self.line.bind("<Configure>", lambda e: self._draw_line())
        box, self.stop_tree = self._tree(right, STOP_COLS)
        box.pack(fill="both", expand=True)

    def _build_stops(self, f):
        self.stops_info = self._info(f)
        box, self.my_tree = self._tree(f, MY_COLS, height=6)
        box.pack(fill="x", pady=(0, 8))
        self.riv_info = self._info(f)
        box, self.riv_tree = self._tree(f, RIV_COLS)
        box.pack(fill="both", expand=True)

    def _build_saving(self, f):
        self.save_info = self._info(f)
        box, self.save_tree = self._tree(f, SAVE_COLS)
        box.pack(fill="both", expand=True)
        self.save_tree.bind("<Double-1>", self._save_double)
        self.save_geo = {}

    # ------------------------------------------------------------ ustawienia
    def settings(self) -> dict:
        return {"plan": {"mode": self.mode.get(), "minutes": self.minutes.get(), "laps": self.laps.get(),
                         "margin": self.margin.get(), "row": self.row.get(), "drivers": self.drivers.get(),
                         "form": bool(self.form.get()), "game": bool(self.use_game.get()),
                         "own": self.own, "pits": self.pits}}

    def _changed(self):
        self.fill_plan()
        self.app.save_settings()

    def _typed(self, key):
        """Pole z wlasna liczba; puste wraca do wartosci z nagran."""
        text = self.entry[key].get().strip()
        mine = self.own.setdefault(self.track, {})
        if text == self._auto_text(key) and key not in mine:
            return                          # klawisz Tab albo strzalka, nic nie wpisano
        if text:
            mine[key] = text
        else:
            mine.pop(key, None)
        if not mine:
            self.own.pop(self.track, None)
        self._changed()

    def _auto_text(self, key):
        v = self.auto.get(key, (None, ""))[0]
        return f"{v:.{FIELDS[key][1]}f}" if v is not None else ""

    def _show_values(self):
        """W polach widac to, czym liczy plan; pola, w ktorym wlasnie piszesz, nie ruszamy."""
        mine, busy = self.own.get(self.track) or {}, self.app.root.focus_get()
        for k, e in self.box.items():
            text = str(mine.get(k, ""))
            e.configure(foreground=TEXT if text else WARN if "check" in self.auto.get(k, (0, ""))[1] else MUTED)
            if e is not busy:
                self.entry[k].set(text or self._auto_text(k))

    # ------------------------------------------------------------ dane (w tle)
    def reset(self):
        self.data.clear()

    def _stems(self, info):
        """Sesje na tym torze tym samym autem, od najnowszej."""
        app = self.app
        stems = sorted(app.tracks.get(info["track"], {}).get("stems", []), key=lambda s: app.sessions[s]["dt"],
                       reverse=True)
        first = info["stem"] if info["kind"] == "session" else next(iter(stems), None)
        car = app._player_vehicle(app.sessions[first]) if first else None
        return [s for s in stems if s == first or not car or app._player_vehicle(app.sessions[s]) in (None, car)]

    def load(self):
        info = self.app._info()
        if not info:
            return
        stems = self._stems(info)
        todo = []
        for s in stems:
            if s not in self.data and s not in self.loading:
                self.loading.add(s)
                si = self.app.sessions[s]
                length = float(si["meta"].get("track_length_m") or 0) or (
                    self.app.view.track_len if self.app.view else 0)
                todo.append((s, si["path"], length, si.get("player")))
        if todo:
            threading.Thread(target=self._work, args=(todo,), daemon=True).start()
        waiting = sum(s in self.loading for s in stems)
        if waiting:
            text = f"Reading laps from {waiting} recording{'s' if waiting > 1 else ''}…"
            for lab in (self.info, self.stops_info, self.save_info):
                lab.configure(text=text, foreground=MUTED)
            return
        self.fill(info, stems)

    def _work(self, todo):
        base = self.app.laps_cache.parent
        for stem, path, length, player in todo:
            try:
                if length <= 0:
                    raise ValueError("unknown track length")
                d = lmu_work.call("lmu_laps", "cached", path, self.app.laps_cache, length, None, None, player)
                me = d.get("me")
                data = {"laps": d["drivers"][me]["laps"] if me else [], "len": length,
                        "scan": lmu_work.call("lmu_strategy", "cached", path, base / "_stops", player, length)}
            except Exception as e:
                data = {"laps": [], "len": length, "scan": {"cars": {}, "stops": [], "grid": []},
                        "error": f"{type(e).__name__}: {e}"}
            self.app.q.put(("strategy_done", stem, data))

    def done(self, stem, data):
        self.loading.discard(stem)
        self.data[stem] = data
        if self.app.vnb.select() in map(str, self.frames):
            self.load()

    # ------------------------------------------------------------ wartosci z nagran
    def _measure(self, info, stems):
        app, auto = self.app, {}
        races = [s for s in stems if app.sessions[s]["session"] == "race"]
        clean = {s: lmu_laps.clean_laps(self.data[s]["laps"]) for s in stems}
        this = info.get("stem")
        if this in races and len(clean[this]) >= 5:
            use, src = [this], "this race"
        elif sum(len(clean[s]) for s in races) >= 5:
            use, src = races, "your races"
        else:
            use, src = stems, "all sessions"
        laps = [l for s in use for l in clean[s]]
        med = lambda vals: statistics.median(vals) if vals else None
        auto["pace"] = (med([l["time"] for l in laps]), src)
        auto["fuel"] = (med([l["fuel"] for l in laps if (l.get("fuel") or 0) > 0.05]), src)
        ve = med([l["ve"] for l in laps if (l.get("ve") or 0) > 0.0005])
        auto["ve"] = (ve * 100 if ve and ve < 1.0 else ve, src)
        tank = next((app.sessions[s]["meta"].get("fuel_capacity") for s in stems
                     if app.sessions[s]["meta"].get("fuel_capacity")), None) or (self.game.get("tyres") or {}).get("tank")
        most = max([g["f"][0] for s in stems for g in self.data[s]["scan"]["grid"] if g["f"][0]], default=None)
        auto["tank"] = (tank, "from the game") if tank else (most, "most seen, check it")
        self.stops = [(s, x) for s in stems for x in S.own_stops(self.data[s]["scan"], self.data[s]["laps"])
                      if app.sessions[s]["session"] == "race" or x["still"] < 120]
        m = S.pit_model([x for _, x in self.stops])
        for k in ("lane", "rate", "tyres"):
            auto[k] = (m[k], "measured") if m[k] else (S.GUESS[k], "guess, check it")
        stints = [x for s in use for x in lmu_laps.stints(self.data[s]["laps"], app.laps_tab._limit())]
        drop = med([x["slope"] for x in stints if x["slope"] is not None and x["clean"] >= 5])
        auto["wear"] = (max(0.0, drop), "at least") if drop is not None else (0.0, "not measured")
        worst = max([max(x["wear"]) for x in stints if x["wear"]], default=0)
        limit = app.laps_tab._limit()
        auto["life"] = ((1 - limit) / worst if worst > 1e-4 else None, f"to {limit * 100:.0f}% tread")
        self.auto = auto
        self.model = m

    def _value(self, key):
        own = number((self.own.get(self.track) or {}).get(key, ""))
        return own if own is not None else self.auto.get(key, (None, ""))[0]

    # ------------------------------------------------------------ plan
    def fill(self, info, stems):
        if self.track != info["track"]:
            self.track = info["track"]
            self.app.root.focus_set()
        self._measure(info, stems)
        self._fill_saving(info, stems)
        self.fill_plan()
        self._fill_stops(info, stems)

    def params(self) -> dict | None:
        p = {k: self._value(k) for k in FIELDS}
        if not (p["pace"] and p["fuel"] and p["tank"] and p["rate"]) or p["pace"] < 10:
            return None
        for k in ("ve", "lane", "tyres", "wear"):
            p[k] = p[k] or 0.0
        p["tyre_life"] = int(p.pop("life") or 0)
        p.update(margin=number(self.margin.get()) or 0.0, formation=0.5 if self.form.get() else 0.0,
                 drivers=crew(self.drivers.get()), in_a_row=int(number(self.row.get()) or 1))
        if self.mode.get() == "time":
            p["seconds"] = min(number(self.minutes.get()) or 0, 2000) * 60
        else:
            p["laps"] = min(int(number(self.laps.get()) or 0), S.MAX_LAPS)
        return p

    def fill_plan(self):
        self._show_values()
        self.w_min.configure(state="normal" if self.mode.get() == "time" else "disabled")
        self.w_laps.configure(state="normal" if self.mode.get() == "laps" else "disabled")
        t = self.var_tree
        t.delete(*t.get_children())
        self.stop_tree.delete(*self.stop_tree.get_children())
        p, self.plans = self.params(), []
        if p:
            self.pits[self.track] = {"lane": p["lane"], "rate": p["rate"], "tyres": p["tyres"], "tank": p["tank"],
                                     "margin": p["margin"]}
            self.plans = S.variants(p, self.save_cost)
        if not self.plans:
            self.info.configure(foreground=WARN, text=(
                "The race does not fit these numbers: one tank must last at least one lap plus the margin." if p else
                "Not enough data for a plan. Fill in the lap time, fuel per lap and tank above."))
            self.advice.configure(text="")
            return self._draw_line()
        best = self.plans[0]
        self.info.configure(foreground=MUTED, text=(
            f"Plan for {best['n']} laps. Every stop but the last fills the tank. Tyres are changed after refuelling."))
        for i, v in enumerate(self.plans):
            sets = sum(s["tyres"] for s in v["stops"])
            unknown = v["kind"].startswith("save") and v["cost"] is None
            t.insert("", "end", iid=str(i), tags=("skip",) if v["over"] else (), values=(
                v["kind"], len(v["stops"]),
                "depends" if unknown else "fastest" if i == 0 else f"+{v['time'] - best['time']:.0f} s",
                f"{sets}×", clock(v["time"]), f"{v['pit']:.0f} s"))
        self.stop_tree.configure(displaycolumns=[c for c in STOP_COLS if (c != "driver" or p["drivers"])
                                                 and (c != "ve" or p["ve"])])
        lean = next((v for v in self.plans if v["kind"].startswith("save")), None)
        text = ""
        if lean:
            text = (f"Use {lean['per']:.2f} L per lap instead of {p['fuel']:.2f} and you skip one stop. "
                    f"It pays off while you lose less than {lean['even']:.2f} s per lap. ")
            text += (f"Your own laps suggest a loss of about {max(0.0, lean['cost']):.2f} s per lap."
                     if lean["cost"] is not None else "How much you lose is not measured yet: see Fuel saving.")
        elif best["stops"]:
            text = "Skipping one stop would take more than 15% fuel saving, so it is not worth planning."
        self.advice.configure(text=text)
        t.selection_set("0")
        self._show_variant()

    def _chosen(self):
        sel = self.var_tree.selection()
        return self.plans[int(sel[0])] if sel and int(sel[0]) < len(self.plans) else None

    def _show_variant(self):
        v, t = self._chosen(), self.stop_tree
        t.delete(*t.get_children())
        if not v:
            return
        for i, s in enumerate(v["stints"]):
            x = v["stints"][i + 1]["stop"] if i + 1 < len(v["stints"]) else None
            t.insert("", "end", values=(
                i + 1, s["driver"], f"{s['from']}–{s['to']} ({s['laps']})", x["lap"] if x else "finish",
                (f"{x['first']}–{x['last']}" if x["first"] < x["last"] else str(x["last"])) if x else "",
                f"{x['fuel']:.1f}" if x else "", f"{x['ve']:.0f}" if x and x["ve"] else "",
                ("change" if x["tyres"] else "keep") if x else "", f"{x['time']:.0f} s" if x else "", clock(s["t1"])))
        first = v["stints"][0]
        head = f"Start with {first['start_fuel']:.1f} L" + (
            f" and {first['start_ve']:.0f}% energy" if first["start_ve"] else "")
        t.insert("", 0, tags=("skip",), values=("start", "", "", "", "", f"{first['start_fuel']:.1f}",
                                                f"{first['start_ve']:.0f}" if first["start_ve"] else "", "", "", ""))
        names = {s["driver"] for s in v["stints"] if s["driver"]}
        if len(names) > 1:
            total = v["time"] - v["pit"]
            head += ".  " + ",  ".join(
                f"{n}: {clock(sum(s['t1'] - s['t0'] for s in v['stints'] if s['driver'] == n))} "
                f"({100 * sum(s['t1'] - s['t0'] for s in v['stints'] if s['driver'] == n) / total:.0f}%)"
                for n in sorted(names))
        self.head = head
        self._draw_line()

    def _draw_line(self):
        cv, v, k = self.line, self._chosen(), self.app.scale
        cv.delete("all")
        w = cv.winfo_width()
        if not v or w < 200:
            return
        cv.create_text(12, 14 * k, anchor="w", text=self.head, fill=TEXT, font=(FONT, 9, "bold"))
        X = lambda lap: 12 + (w - 24) * lap / v["n"]
        y0, y1 = 28 * k, 50 * k
        for i, s in enumerate(v["stints"]):
            cv.create_rectangle(X(s["from"] - 1), y0, X(s["to"]), y1, outline=CARD, width=2,
                                fill=tone("#9ccaff") if i % 2 else ACCENT)
            if X(s["to"]) - X(s["from"] - 1) > 30 * k:
                cv.create_text((X(s["from"] - 1) + X(s["to"])) / 2, (y0 + y1) / 2, text=str(s["laps"]),
                               fill=TEXT if i % 2 else "#ffffff", font=(FONT, 9, "bold"))
            if s["stop"]:
                x = s["stop"]
                cv.create_line(X(x["first"]), y1 + 5 * k, X(x["last"]), y1 + 5 * k, fill=WARN, width=3)
                cv.create_text(X(x["last"]), y1 + 15 * k, text=str(x["lap"]), fill=MUTED, font=(FONT, 8))

    # ------------------------------------------------------------ postoje
    def _fill_stops(self, info, stems):
        app, t = self.app, self.my_tree
        t.delete(*t.get_children())
        sec = lambda x: f"{x:.1f} s" if x is not None else ""
        for s, x in self.stops:
            si = app.sessions[s]
            ve = (x["ve"] or 0) * (100 if (x["ve"] or 0) <= 1 else 1)
            t.insert("", "end", values=(
                f"{si['session']} {si['dt']:%d.%m %H:%M}", x["lap"], sec(x["still"]) if x["still"] > 1 else "drove through",
                f"{x['fuel']:.1f}" if x["fuel"] else "", f"{ve:.0f}" if ve > 0.5 else "",
                f"{x['fuel'] / x['flow']:.2f}" if x["flow"] and x["flow"] > 1 and (x["fuel"] or 0) > 2 else "",
                {True: "change", False: "keep"}.get(x["tyres"], ""), sec(x["lane"]), sec(x["lost"])))
        self.stops_info.configure(foreground=MUTED, text=(
            "Your pit stops on this track with this car. Lost in the pit lane = extra time compared with normal laps, "
            "without the time you stood still. The race plan uses the middle values." if self.stops else
            "No pit stops of yours on this track yet. The plan uses guesses for the pit lane, refuelling and tyres: "
            "record one race with a stop and they are measured."))
        t = self.riv_tree
        t.delete(*t.get_children())
        stem = info.get("stem") or next((s for s in stems if app.sessions[s]["session"] == "race"), stems[0])
        rows = S.rivals(self.data[stem]["scan"])
        si = app.sessions[stem]
        self.riv_info.configure(text=f"All cars in {si['session']} {si['dt']:%d.%m %H:%M}. "
                                     "Several names in one row = drivers sharing that car.")
        for r in rows:
            t.insert("", "end", tags=("me",) if r["me"] else (), values=(
                " / ".join(dict.fromkeys(n.split("#")[0] for n in r["drivers"])), r["cls"], r["laps"], r["stops"],
                f"{r['run']:.1f}" if r["run"] else "", ", ".join(map(str, r["at"])), sec(r["still"]),
                sec(r["lane"]), r["since"]))

    # ------------------------------------------------------------ oszczedzanie
    def _segments(self, length):
        segs = self.app.view.segments_for("corners") if self.app.view else []
        if len(segs) >= 3:
            return [s[0] for s in segs], [0.0] + [min(float(s[2]), length) for s in segs[:-1]] + [length]
        n = max(4, round(length / 500))
        return [f"S{i + 1}" for i in range(n)], [length * i / n for i in range(n + 1)]

    def _fill_saving(self, info, stems):
        t = self.save_tree
        t.delete(*t.get_children())
        self.save_cost, self.save_geo = None, {}
        best = None
        order = [info["stem"]] if info["kind"] == "session" else stems
        for s in order + [x for x in stems if x not in order]:
            d = self.data[s]
            if not d["scan"]["grid"]:
                continue
            names, cuts = self._segments(d["len"])
            r = S.saving(d["scan"]["grid"], d["laps"], names, cuts)
            if r and (best is None or (best[0]["lap"]["cost"] is None and r["lap"]["cost"] is not None)):
                best = (r, s, cuts)
            if best and best[0]["lap"]["cost"] is not None:
                break
        if not best:
            return self.save_info.configure(foreground=WARN, text=(
                "Needs at least 6 clean laps with fuel data in one session. Drive a few laps lifting early before "
                "some corners and a few at full pace."))
        r, stem, cuts = best
        si, lap = self.app.sessions[stem], r["lap"]
        text = f"{r['n']} clean laps from {si['session']} {si['dt']:%d.%m %H:%M}. "
        if lap["cost"] is None:
            text += ("All your laps used almost the same fuel, so the cost of saving cannot be measured. Drive a few "
                     "laps lifting early before some corners and a few at full pace.")
        else:
            self.save_cost = max(0.0, lap["cost"])
            text += (f"Your thriftiest laps used {lap['less']:.2f} L less than the thirstiest ones and were "
                     f"{abs(lap['slower']):.2f} s {'slower' if lap['slower'] > 0 else 'faster'}. ")
            some, litres, cost = S.where_to_save(r, 0.03 * lap["fuel"])
            if some:
                text += (f"Cheapest way to save {litres:.2f} L per lap: lift earlier in "
                         f"{', '.join(c['name'] for c in some)} (about {cost:.2f} s). ")
            text += "Traffic and tyre wear also change lap times, so treat small numbers with care."
        self.save_info.configure(text=text, foreground=MUTED)
        for c in r["corners"]:
            known = c["cost"] is not None
            iid = t.insert("", "end", tags=() if known else ("skip",), values=(
                c["name"], f"{c['less']:.3f}" if known else "no difference", f"{c['slower']:+.2f}" if known else "",
                f"{c['cost']:.2f}" if known else "", f"{c['coast']:+.0f}" if known else ""))
            self.save_geo[iid] = (cuts[c["i"]], cuts[c["i"] + 1])

    def _save_double(self, e):
        span = self.save_geo.get(self.save_tree.identify_row(e.y))
        if span and self.app.view:
            self.app.vnb.select(1)
            self.app.root.update_idletasks()
            self.app.chart.zoom_to(*span)

    # ------------------------------------------------------------ na zywo
    def pit_for(self, track) -> dict:
        """Czasy postoju dla inzyniera na torze, ktory wlasnie jest nagrywany."""
        p = self.pits.get(track)
        return p if isinstance(p, dict) else {}

    def _toggle_game(self):
        self.app.save_settings()
        if not self.use_game.get():
            self.game, self.app.engineer.estimate = {}, None
            self.game_lbl.configure(text=GAME_OFF)
        else:
            self.ask_game()

    def ask_game(self):
        """Co kilka sekund podczas nagrywania; odpowiedz wraca przez kolejke."""
        if self.asking or not self.use_game.get():
            return
        self.asking = True
        threading.Thread(target=lambda: self.app.q.put(("game_done", lmu_gameapi.read())), daemon=True).start()

    def game_done(self, g):
        self.asking = False
        if not self.use_game.get():
            return
        self.game = g
        stop, wx, ty = g["stop"], g["weather"], g["tyres"]
        self.app.engineer.estimate = stop["total"] if stop and stop["total"] > 1 else None
        out = []
        if stop:
            out.append(f"Next stop {stop['total']:.0f} s: fuel {stop['fuel']:.0f} s, tyres {stop['tyres']:.0f} s"
                       + (f", repairs {stop['damage']:.0f} s" if stop["damage"] else "")
                       + (f", driver change {stop['swap']:.0f} s" if stop["swap"] else ""))
        if wx:
            out.append("Rain: " + ", ".join(f"{n['at'] * 100:.0f}% of the race {n['rain']:.0f}%" for n in wx))
        if ty and ty["new"] is not None:
            out.append(f"New tyres left: {ty['new']:.0f}" + (f" of {ty['max']:.0f}" if ty["max"] else ""))
        self.game_lbl.configure(text="\n".join(out) or "The game does not answer. It must be running.")

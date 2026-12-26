"""Grupa "Laps": stinty z zuzyciem opon, rownosc okrazen, warunki w sesjach toru.

Sesja:  "stint & tyres" - karty stintow, wykres czasu i bieznika, lista okrazen (z pogoda),
        "corner consistency" - kazde okrazenie x kazdy zakret, kolor = strata do Twojego najlepszego,
        "driving technique" - odjecia gazu, puszczanie hamulca i powtarzalnosc w kazdym zakrecie.
Tor:    wszystkie sesje obok siebie: tempo, zuzycie opon i warunki na torze.
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk

import lmu_laps
import lmu_technique
import lmu_theme
import lmu_work
from lmu_view import FONT, MapView, fmt_lap, short

BG, CARD, TEXT, MUTED = lmu_theme.BG, lmu_theme.CARD, lmu_theme.TEXT, lmu_theme.MUTED
tone = lmu_theme.tone
WARN = tone("#c93400")
GOOD, MID, BAD = tone("#c9efd3"), CARD, tone("#ffb3ad")
TYRE_COL = (tone("#007aff"), tone("#ff3b30"), tone("#28b14c"), tone("#af52de"))
KINDS = {"out": "out lap", "in": "in lap", "in/out": "in + out", "fly": "timed"}
VIEWS = ("stint & tyres", "corner consistency", "driving technique")
STINT_COLS = {"stint": ("Stint", 48), "lap": ("Lap", 44), "kind": ("Type", 84), "time": ("Time", 82),
              "gap": ("Gap to best", 84), "fuel": ("Fuel [L]", 62), "ve": ("Energy [%]", 74),
              "left": ("Tread left FL FR RL RR [%]", 176), "wear": ("Worst wear [%]", 96),
              "temp": ("Tyre temp FL FR RL RR [°C]", 172), "track": ("Track [°C]", 72), "wet": ("Wet [%]", 58)}
TRACK_COLS = {"date": ("Session", 150), "best": ("Best", 82), "pace": ("Median", 82), "std": ("Spread ±", 70),
              "laps": ("Clean laps", 76), "wear": ("Worst wear / lap", 112), "slope": ("Pace change / lap", 118),
              "track": ("Track [°C]", 90), "air": ("Air [°C]", 66), "wet": ("Wet [%]", 62), "rain": ("Rain [%]", 64),
              "lifts": ("Throttle lifts / lap", 124), "rough": ("Rough brake releases", 134),
              "brk": ("Brake point ±", 90)}
TECH_COLS = {"corner": ("Corner", 66), "lifts": ("Lift on exit", 84), "deep": ("Lift depth", 78),
             "rel": ("Release", 64), "sudden": ("Sudden", 64), "again": ("Pressed again", 100),
             "held": ("Brake in turn", 96), "brk": ("Brake point ±", 98), "vmin": ("Slowest", 76),
             "vsd": ("Its speed ±", 84), "full": ("Full throttle ±", 104)}


class LapsTab:
    def __init__(self, app):
        self.app = app
        self.data: dict = {}            # stem -> wynik lmu_laps
        self.loading: set = set()
        self.cur = None
        f = self.frame = ttk.Frame(app.vnb, padding=8)
        app.vnb.add(f, text="  Laps & tyres  ")
        bar = self.bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        self.view = tk.StringVar(value=app._opt("laps_view", VIEWS[0], VIEWS))
        self.driver = tk.StringVar()
        self.limit = tk.StringVar(value=str(app.settings.get("laps_limit", "60")))
        self.views, self.view_buttons = VIEWS, []       # przyciski widokow tworzy lmu_nav
        ttk.Label(bar, text="Driver:", style="Muted.TLabel").pack(side="left")
        self.driver_cb = self._combo(bar, self.driver, (), 26)
        ttk.Label(bar, text="Change tyres at [% tread]:", style="Muted.TLabel").pack(side="left")
        sp = ttk.Spinbox(bar, textvariable=self.limit, from_=0, to=95, increment=5, width=5,
                         command=self._changed)
        sp.pack(side="left", padx=(6, 0))
        sp.bind("<Return>", lambda e: self._changed())
        sp.bind("<FocusOut>", lambda e: self._changed())
        self.info = tk.Label(f, background=BG, foreground=MUTED, anchor="w", justify="left", font=(FONT, 9))
        self.info.pack(fill="x", pady=(0, 6))
        self.cards = ttk.Frame(f)
        self.chart_box = app._card(f, padding=(8, 6))
        self.chart = tk.Canvas(self.chart_box, height=160, background=CARD, highlightthickness=0)
        self.chart.pack(fill="x")
        self.chart.bind("<Configure>", lambda e: self._draw_chart())
        self.table = app._card(f, padding=(8, 6))
        self.tree = ttk.Treeview(self.table, show="headings", selectmode="browse")
        self.tree.tag_configure("skip", foreground=MUTED)
        self.tree.tag_configure("best", background=tone("#fff5d6"))
        self.tree.bind("<Double-1>", self._tech_double)
        self._scrolled(self.table, self.tree)
        self.heat_box = app._card(f, padding=(8, 6))
        self.heat = tk.Canvas(self.heat_box, background=CARD, highlightthickness=0)
        self._scrolled(self.heat_box, self.heat)
        self.heat.bind("<Double-1>", self._heat_double)
        self.heat.bind("<MouseWheel>", lambda e: self.heat.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        k = app.scale
        self.CW, self.RH, self.LEFT, self.TOP = (round(x * k) for x in (74, 22, 150, 74))
        self._heat_geo = None
        self._tech_geo: dict = {}        # wiersz -> odcinek toru

    # ------------------------------------------------------------ pomocnicze
    def _combo(self, bar, var, values, width):
        cb = ttk.Combobox(bar, textvariable=var, values=list(values), width=width, state="readonly")
        cb.pack(side="left", padx=(6, 14))
        cb.bind("<<ComboboxSelected>>", lambda e: self._changed())
        return cb

    @staticmethod
    def _scrolled(box, w):
        ys = ttk.Scrollbar(box, orient="vertical", command=w.yview)
        xs = ttk.Scrollbar(box, orient="horizontal", command=w.xview)
        w.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        w.pack(side="left", fill="both", expand=True)

    def settings(self) -> dict:
        return {"laps_view": self.view.get(), "laps_limit": self.limit.get()}

    def _limit(self):
        try:
            return min(max(float(self.limit.get()) / 100, 0.0), 0.95)
        except ValueError:
            return 0.6

    def _changed(self):
        self.fill()
        self.app.save_settings()

    def _layout(self, *widgets):
        for w in (self.cards, self.chart_box, self.table, self.heat_box):
            w.pack_forget()
        for w in widgets:
            grow = w in (self.table, self.heat_box)
            w.pack(fill="both" if grow else "x", expand=grow, pady=(0, 0 if grow else 8))

    def _controls(self, session):
        """Na wierszu toru widok i kierowca nic nie zmieniaja - nie udajemy, ze dzialaja."""
        for b in self.view_buttons:
            b.configure(state="normal" if session else "disabled")
        self.driver_cb.configure(state="readonly" if session else "disabled")

    def _message(self, text, color=MUTED):
        self.cur = None
        self._layout()
        self.info.configure(text=text, foreground=color)

    def _columns(self, cols):
        self.tree.configure(columns=list(cols))
        for c, (text, width) in cols.items():
            self.tree.heading(c, text=text)
            width = round(width * self.app.scale)
            self.tree.column(c, width=width, minwidth=width, anchor="center", stretch=False)
        self.tree.delete(*self.tree.get_children())

    def _clear_cards(self):
        for c in self.cards.winfo_children():
            c.destroy()

    def _add_card(self, lines):
        card = self.app._card(self.cards, padding=(14, 8))
        card.pack(side="left", padx=(0, 8), fill="y")
        for txt, col, bold in lines:
            tk.Label(card, text=txt, background=CARD, foreground=col, anchor="w",
                     font=(FONT, 10 if bold else 9, "bold" if bold else "normal")).pack(anchor="w")

    # ------------------------------------------------------------ dane (w tle)
    def reset(self):
        self.data.clear()

    def _jobs(self, info):
        if info["kind"] == "track":
            return [(s, None, None) for s in info["stems"]]
        a = self.app.view
        segs = a.segments_for("corners") if a else []
        return [(info["stem"], [s[0] for s in segs], [0.0] + [round(s[2], 2) for s in segs])]

    def load(self):
        info = self.app._info()
        if not info:
            return
        todo = []
        for stem, names, cuts in self._jobs(info):
            d = self.data.get(stem)
            if d is not None and (cuts is None or d.get("error") or d["cuts"] == cuts):
                continue
            if stem not in self.loading:
                self.loading.add(stem)
                si = self.app.sessions[stem]
                tl = float(si["meta"].get("track_length_m") or 0) or (self.app.view.track_len if self.app.view else 0)
                todo.append((stem, si["path"], tl, names, cuts, si.get("player")))
        if todo:
            threading.Thread(target=self._work, args=(todo,), daemon=True).start()
        waiting = [s for s, *_ in self._jobs(info) if s in self.loading]
        if waiting:
            self._message(f"Reading laps from {len(waiting)} recording{'s' if len(waiting) > 1 else ''}…")
        else:
            self.fill()

    def _work(self, todo):
        for stem, path, tl, names, cuts, player in todo:
            try:
                if tl <= 0:
                    raise ValueError("unknown track length")
                data = lmu_work.call("lmu_laps", "cached", path, self.app.laps_cache, tl, names, cuts, player)
            except Exception as e:
                data = {"error": f"{type(e).__name__}: {e}", "drivers": {}, "cuts": cuts}
            self.app.q.put(("laps_done", stem, data))

    def done(self, stem, data):
        self.loading.discard(stem)
        self.data[stem] = data
        if self.app.vnb.select() == str(self.frame):
            self.load()

    # ------------------------------------------------------------ wypelnianie
    def fill(self):
        info = self.app._info()
        if not info or any(s not in self.data for s, *_ in self._jobs(info)):
            return
        if info["kind"] == "track":
            self._controls(False)
            return self._fill_track(info)
        self._controls(True)
        d = self.data[info["stem"]]
        if d.get("error") or not d["drivers"]:
            return self._message("No complete laps in this recording."
                                 + (f" ({d['error']})" if d.get("error") else ""), WARN)
        names = sorted(d["drivers"], key=lambda n: min((l["time"] for l in lmu_laps.clean_laps(
            d["drivers"][n]["laps"])), default=1e9))
        self.driver_cb.configure(values=names, state="readonly")
        if self.driver.get() not in names:
            self.driver.set(d["me"] if d["me"] in names else names[0])
        laps = d["drivers"][self.driver.get()]["laps"]
        self.cur = (d, laps)
        if self.view.get() == VIEWS[1]:
            self._fill_heat(d, laps)
        elif self.view.get() == VIEWS[2]:
            self._fill_tech(d, laps)
        else:
            self._fill_stints(d, laps)

    def _fill_stints(self, d, laps):
        has_tyres = any(l.get("tyres") for l in laps)
        wx = lmu_laps.weather_text(d.get("weather"))
        note = []
        if not has_tyres:
            note.append("No tyre data: it is recorded for your own car only, by the app's recorder."
                        if self.driver.get() == d["me"] else "Tyre data exists only for your own car.")
        note.append(f"Conditions: {wx}." if wx else "No weather data: this recording was made before the "
                    "recorder stored it, or imported from the game.")
        note.append("Pace change = how much slower each next lap is (traffic laps matter little); "
                    "burning fuel makes the car faster, so real tyre wear costs a bit more.")
        self.info.configure(text="  ".join(note), foreground=MUTED)
        self._clear_cards()
        sts = [s for s in lmu_laps.stints(laps, self._limit()) if s["clean"] or s["wear"]]
        for s in sts[-5:]:
            lines = [(f"Stint {s['stint']}  ·  {s['laps']} lap{'s' if s['laps'] != 1 else ''}", TEXT, True)]
            if s["pace"]:
                lines.append((f"average {fmt_lap(s['pace'])}", TEXT, False))
            if s["slope"] is not None:
                lines.append((f"pace change {s['slope']:+.3f} s/lap", WARN if s["slope"] > 0.05 else MUTED, False))
            if s["wear"]:
                lines.append(("wear/lap  " + "  ".join(f"{w.upper()} {x * 100:.1f}%" for w, x in
                                                       zip(lmu_laps.WH, s["wear"])), MUTED, False))
            if s["laps_left"] is not None:
                lines.append((f"{lmu_laps.WH[s['worst']].upper()} reaches {self._limit() * 100:.0f}% in "
                              f"≈ {s['laps_left']:.0f} laps", TEXT, False))
            self._add_card(lines)
        self._columns(STINT_COLS)
        ok = lmu_laps.clean_laps(laps)
        best = min(ok, key=lambda l: l["time"], default=None)
        for l in laps:
            t = l.get("tyres")
            ve = l.get("ve")
            tag = "best" if l is best else "skip" if l not in ok else ""
            self.tree.insert("", "end", tags=(tag,) if tag else (), values=(
                l["stint"], l["lap"], "invalid" if l["invalid"] else KINDS.get(l["kind"], "")
                if l["full"] else "partial", fmt_lap(l["time"]),
                f"+{l['time'] - best['time']:.3f}" if best and l is not best and l in ok else "",
                f"{l['fuel']:.2f}" if l.get("fuel") is not None else "",
                f"{ve * 100:.2f}" if ve else "",
                "  ".join(f"{x * 100:.0f}" for x in t["w1"]) if t else "",
                f"{max(a - b for a, b in zip(t['w0'], t['w1'])) * 100:.2f}" if t else "",
                "  ".join(f"{x:.0f}" for x in t["temp"]) if t else "",
                f"{l['track_temp']:.0f}" if l.get("track_temp") is not None else "",
                f"{l['wet'] * 100:.0f}" if l.get("wet") is not None else ""))
        self._layout(self.cards, self.chart_box, self.table)
        self._draw_chart()

    def _draw_chart(self):
        cv = self.chart
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if not self.cur or w < 200 or h < 80:
            return
        laps = self.cur[1]
        ok = lmu_laps.clean_laps(laps)
        worn = [l for l in laps if l.get("tyres")]
        if not ok:
            cv.create_text(w / 2, h / 2, text="No clean timed laps to plot.", fill=MUTED, font=(FONT, 10))
            return
        xs = [l["lap"] for l in laps]
        x0, x1 = min(xs), max(max(xs), min(xs) + 1)
        half = (w - 20) // 2 if worn else w - 10

        def panel(left, title, lo, hi, fmt):
            L, R, T, B = left + 62, left + half - 14, 26, h - 22
            cv.create_text(left + 12, 12, anchor="w", text=title, fill=TEXT, font=(FONT, 9, "bold"))
            for i in range(3):
                v = lo + (hi - lo) * i / 2
                y = B - (B - T) * i / 2
                cv.create_line(L, y, R, y, fill=tone("#ececf0"))
                cv.create_text(L - 6, y, anchor="e", text=fmt(v), fill=MUTED, font=(FONT, 8))
            step = max(1, round((x1 - x0) / 10))
            for n in range(x0, x1 + 1, step):
                cv.create_text(L + (R - L) * (n - x0) / (x1 - x0), B + 11, text=str(n), fill=MUTED, font=(FONT, 8))
            return (lambda n: L + (R - L) * (n - x0) / (x1 - x0)), (lambda v: B - (B - T) * (v - lo) / (hi - lo))

        ts = [l["time"] for l in ok]
        pad = max(0.05, (max(ts) - min(ts)) * 0.08)
        X, Y = panel(0, "Lap time by lap", min(ts) - pad, max(ts) + pad, fmt_lap)
        for a, b in zip(ok, ok[1:]):
            if a["stint"] == b["stint"]:
                cv.create_line(X(a["lap"]), Y(a["time"]), X(b["lap"]), Y(b["time"]), fill=tone("#9ccaff"), width=2)
        for l in ok:
            x, y = X(l["lap"]), Y(l["time"])
            cv.create_oval(x - 3, y - 3, x + 3, y + 3, fill=tone("#007aff"), outline=CARD)
        if not worn:
            return
        lim = self._limit()
        lo = min([min(l["tyres"]["w1"]) for l in worn] + [lim]) - 0.02
        X, Y = panel(half + 10, "Tread left after the lap", lo, 1.0, lambda v: f"{v * 100:.0f}%")
        x_lim = X(x0), X(x1)
        cv.create_line(x_lim[0], Y(lim), x_lim[1], Y(lim), fill=WARN, dash=(4, 3))
        for k in range(4):
            for a, b in zip(worn, worn[1:]):
                if not b["tyres"].get("new"):
                    cv.create_line(X(a["lap"]), Y(a["tyres"]["w1"][k]), X(b["lap"]), Y(b["tyres"]["w1"][k]),
                                   fill=TYRE_COL[k], width=2)
            cv.create_text(half + 230 + k * 34, 12, text=lmu_laps.WH[k].upper(), fill=TYRE_COL[k],
                           font=(FONT, 9, "bold"))

    # ------------------------------------------------------------ rownosc
    def _fill_heat(self, d, laps):
        c = lmu_laps.consistency(laps, d["names"])
        cv = self.heat
        cv.delete("all")
        self._heat_geo = None
        if not c:
            return self._message("Needs at least two clean timed laps by this driver.", WARN)
        txt = (f"{c['n']} clean laps  ·  best {fmt_lap(c['best'])}  ·  median {fmt_lap(c['median'])}  ·  "
               f"spread ±{c['std']:.3f} s")
        if not c["corners"]:
            return self._message(txt + "  ·  too few samples to split the laps into corners.", WARN)
        top = sorted(c["corners"], key=lambda x: -x["loss"])[:3]
        txt += (f"  ·  ideal lap {fmt_lap(c['ideal'])}.  You usually lose the most to your own best in: "
                + ", ".join(f"{x['name']} ({x['loss']:+.2f} s)" for x in top)
                + ".  Red = slower than your best there. Double-click a corner = show it on the charts.")
        self.info.configure(text=txt, foreground=MUTED)
        ok = lmu_laps.clean_laps(laps)
        rows = [l for l in laps if l.get("seg") and l in ok]
        k = self.app.scale
        CW, RH, LEFT, TOP = self.CW, self.RH, self.LEFT, self.TOP
        worst = {x["i"] for x in top}
        for x in c["corners"]:
            cx = LEFT + x["i"] * CW + CW / 2
            cv.create_text(cx, 13 * k, text=short(x["name"], 10), font=(FONT, 10, "bold"),
                           fill=WARN if x["i"] in worst else TEXT)
            cv.create_text(cx, 32 * k, text=f"{x['best']:.2f}", font=(FONT, 9), fill=MUTED)
            cv.create_text(cx, 51 * k, text=f"±{x['std']:.2f}", font=(FONT, 9), fill=MUTED)
        for y, t in ((13, "Corner"), (32, "Your best [s]"), (51, "Spread [s]")):
            cv.create_text(10, y * k, anchor="w", text=t, font=(FONT, 9), fill=MUTED)
        for r, l in enumerate(rows):
            y = TOP + r * RH
            cv.create_text(10, y + RH / 2, anchor="w", font=(FONT, 9, "bold" if l["time"] == c["best"] else "normal"),
                           fill=TEXT, text=f"lap {l['lap']}   {fmt_lap(l['time'])}")
            for x in c["corners"]:
                dv = l["seg"][x["i"]] - x["best"]
                col = MapView._mix(MID, BAD, min(1.0, dv / 0.5)) if dv > 0.03 else GOOD
                x0 = LEFT + x["i"] * CW
                cv.create_rectangle(x0, y, x0 + CW - 2, y + RH - 2, fill=col, outline="")
                cv.create_text(x0 + CW / 2, y + RH / 2 - 1, font=(FONT, 9), fill=TEXT,
                               text="best" if dv < 1e-6 else f"+{dv:.2f}")
        cv.configure(scrollregion=(0, 0, LEFT + len(c["corners"]) * CW + 10, TOP + len(rows) * RH + 10))
        self._heat_geo = d["cuts"]
        self._layout(self.heat_box)

    def _heat_double(self, e):
        i = int((self.heat.canvasx(e.x) - self.LEFT) // self.CW)
        if self._heat_geo and 0 <= i < len(self._heat_geo) - 1:
            self.app.vnb.select(1)
            self.app.root.update_idletasks()
            self.app.chart.zoom_to(self._heat_geo[i], self._heat_geo[i + 1])

    # ------------------------------------------------------------ technika
    def _fill_tech(self, d, laps):
        if self.driver.get() != d["me"]:
            return self._message("Pedal technique is measured for your own car only: rivals' pedals arrive "
                                 "too rarely online. Pick yourself in the driver list.", WARN)
        s = lmu_technique.summary(lmu_laps.clean_laps(laps), d["names"], d["cuts"])
        if not s or not s["corners"]:
            return self._message("No clean timed lap with complete pedal data in this recording.", WARN)

        def worst(key, text):
            c = max(s["corners"], key=lambda c: c[key] or 0)
            return (f"worst: {c['name']} ({text(c)})", TEXT, False) if c[key] else ("no weak corner", MUTED, False)

        self._clear_cards()
        n = s["laps"]
        self._add_card([("Throttle lifts on exit", TEXT, True),
                        (f"{s['lifts']:.1f} per lap", TEXT, False),
                        worst("lift_laps", lambda c: f"{c['lift_laps']} of {c['n']} laps"),
                        (f"best run without a lift: {s['run']} lap{'s' if s['run'] != 1 else ''} (goal: 5)",
                         MUTED, False)])
        self._add_card([("Brake release", TEXT, True),
                        (f"{100 * (1 - s['rough'] / s['brakings']):.0f}% of {s['brakings']} brakings smooth",
                         TEXT, False),
                        worst("rough", lambda c: f"{c['rough']} of {c['n']} rough"),
                        (f"sudden: {s['sudden']}   pressed again: {s['again']}", MUTED, False)])
        self._add_card([("Repeatability in a typical corner", TEXT, True),
                        (f"brake point ±{s['brk_sd']:.1f} m, slowest point ±{s['vmin_sd']:.1f} km/h"
                         if s["brk_sd"] is not None else "needs at least 3 clean laps", TEXT, False),
                        worst("brk_sd", lambda c: f"brake point ±{c['brk_sd']:.1f} m"), ("", MUTED, False)])
        self.info.configure(foreground=MUTED, text=(
            f"{n} clean lap{'s' if n != 1 else ''}.  Lift = the throttle drops by 10 points or more and comes "
            "back before full throttle is held for 1.5 s: you picked it up too early.  Sudden release = 60% of "
            "the peak pressure gone within 0.2 s.  Brake in turn = pressure at big steering, keep it under 10%.  "
            "Orange = where to start.  Double-click a corner = show it on the charts."))
        self._columns(TECH_COLS)
        self.tree.tag_configure("work", foreground=WARN)
        score = {c["name"]: c["lift_laps"] + c["rough"] + ((c["held"] or 0) > lmu_technique.HELD) * c["n"] / 2
                 for c in s["corners"]}
        first = [k for k in sorted(score, key=score.get, reverse=True)[:2] if score[k] > 0]
        sd = lambda x, unit: f"±{x:.1f} {unit}" if x is not None else ""
        self._tech_geo = {}
        for c in s["corners"]:
            iid = self.tree.insert("", "end", tags=("work",) if c["name"] in first else (), values=(
                c["name"], f"{c['lift_laps']} of {c['n']}", f"-{c['lift_max'] * 100:.0f}%" if c["lifts"] else "",
                f"{c['rel']:.2f} s", f"{c['sudden']} of {c['n']}", f"{c['again']} of {c['n']}",
                f"{c['held'] * 100:.0f}%" if c["held"] is not None else "", sd(c["brk_sd"], "m"),
                f"{c['vmin']:.0f} km/h", sd(c["vmin_sd"], "km/h"), sd(c["full_sd"], "m")))
            self._tech_geo[iid] = (max(0.0, c["d0"] - 50), min(c["d1"] + 100, d["cuts"][-1]))
        self._layout(self.cards, self.table)

    def _tech_double(self, e):
        span = self._tech_geo.get(self.tree.identify_row(e.y))
        if span and self.tree["columns"] == tuple(TECH_COLS):
            self.app.vnb.select(1)
            self.app.root.update_idletasks()
            self.app.chart.zoom_to(*span)

    # ------------------------------------------------------------ caly tor
    def _fill_track(self, info):
        self._columns(TRACK_COLS)
        me = self.app._player_for(info)
        n = 0
        for stem in sorted(info["stems"], key=lambda s: self.app.sessions[s]["dt"], reverse=True):
            d, si = self.data[stem], self.app.sessions[stem]
            who = next((x for x in d["drivers"] if lmu_laps.same(x, me)), None) or d.get("me")
            laps = d["drivers"][who]["laps"] if who in d["drivers"] else []
            c = lmu_laps.consistency(laps, ["Lap"])
            ok = lmu_laps.clean_laps(laps)
            if not ok:
                continue
            n += 1
            st = max(lmu_laps.stints(laps, self._limit()), key=lambda s: s["clean"])
            w = d.get("weather")
            te = lmu_technique.summary(ok)
            self.tree.insert("", "end", values=(
                f"{si['session']} {si['dt']:%d.%m %H:%M}", fmt_lap(min(l["time"] for l in ok)),
                fmt_lap(c["median"]) if c else "", f"{c['std']:.3f}" if c else "", len(ok),
                f"{max(st['wear']) * 100:.2f}%" if st["wear"] else "",
                f"{st['slope']:+.3f} s" if st["slope"] is not None else "",
                (f"{w['track_min']:.0f}–{w['track_max']:.0f}" if w else ""),
                f"{w['air']:.0f}" if w and w["air"] is not None else "",
                f"{w['wet'] * 100:.0f}" if w else "", f"{w['rain'] * 100:.0f}" if w else "",
                f"{te['lifts']:.1f}" if te else "",
                f"{100 * te['rough'] / te['brakings']:.0f}%" if te and te["brakings"] else "",
                f"±{te['brk_sd']:.1f} m" if te and te["brk_sd"] is not None else ""))
        self.info.configure(foreground=MUTED, text=(
            "Your sessions on this track side by side: compare pace only between sessions with similar "
            "conditions. Wear and pace change come from the longest stint. Conditions are stored by the "
            "new recorder only. The last three columns show whether your pedal training works: lower is better."
            if n else "None of your sessions on this track has a complete timed lap."))
        self._layout(self.table)

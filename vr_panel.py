"""Panele z danymi na zywo do gogli VR (okna przechwytywane przez OpenKneeboard) i na monitor.

Osobny proces, uruchamiany z aplikacji. Czyta pamiec gry tak samo jak nagrywanie i niczego w grze nie
zmienia. Nagrywanie nie musi byc wlaczone. Ustawienia: vr_panels.json, miejsca okien: vr_windows.json.

    python vr_panel.py            # czeka na gre
    python vr_panel.py --demo     # przykladowe dane, do ustawienia okien w goglach
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import deque

import lmu_gameapi
import lmu_i18n
import lmu_live
import lmu_paths
import lmu_shm as L

CONFIG = lmu_paths.DATA / "vr_panels.json"
PLACES = lmu_paths.DATA / "vr_windows.json"
TITLES = {"dash": "LMU VR Dash", "delta": "LMU VR Delta", "tyres": "LMU VR Tyres", "car": "LMU VR Car"}
DEFAULTS = {"on": ["dash", "delta", "tyres", "car"], "size": 100, "top": False, "kmh": True, "center": False}
SIZES = {"dash": (900, 318), "delta": (440, 128), "tyres": (440, 386), "car": (440, 548)}
FAST, SLOW = 25, 200        # ms miedzy klatkami: szybkie panele / opony i auto
DAMAGE = 2.0                # s miedzy pytaniami gry o zawieszenie
IDLE = 250                  # ms, gdy gra nie daje nowych klatek (menu, pauza)

BG, BOX, INK, DIM, LINE = "#0b0b0d", "#1b1b1f", "#ffffff", "#b8b8c0", "#3a3a40"
GREEN, RED, YELLOW, CYAN, PINK, ORANGE, BLUE = ("#5fe000", "#ff3b30", "#ffd60a", "#00e5ff", "#ff4dff", "#ff9f0a",
                                                "#4da3ff")
OFF = "#222226"             # zgaszona dioda
NUMBERS = "Consolas"
LABELS = "Segoe UI"


def read_config() -> dict:
    try:
        d = json.loads(CONFIG.read_text(encoding="utf-8"))
        return {**DEFAULTS, **d} if isinstance(d, dict) else dict(DEFAULTS)
    except (OSError, ValueError):
        return dict(DEFAULTS)


def clock(t):
    if t is None or not math.isfinite(t) or t < 0:
        return "-:--.---"
    m = int(t // 60)
    return f"{m}:{t - m * 60:06.3f}"


def signed(v, nd=3):
    return "–" if v is None else f"{max(-99.0, min(99.0, v)):+.{nd}f}"


def light_colors(leds, now, center=False):
    """Kolory diod. Zmiana biegu to niebieskie, bez migania, w obu wygladach w tej samej chwili:

    od lewej do prawej (10 diod): wszystkie; od brzegow do srodka (11 diod): trzy srodkowe, zgaszone az do zmiany.
    """
    if center:                          # ostatnia, czerwona para zapala sie w kroku 10, jak ostatnia czerwona w rzedzie
        side = [c if now or leds >= step else OFF for c, step in ((GREEN, 1), (GREEN, 4), (YELLOW, 7), (RED, 10))]
        return side + [CYAN if now else OFF] * 3 + side[::-1]
    if now:
        return [CYAN] * 10
    return [(GREEN if i < 4 else YELLOW if i < 7 else RED) if i < leds else OFF for i in range(10)]


def damage(v):
    """(tekst, kolor) uszkodzenia 0..1; najmniejsze widac jako 1%."""
    if v is None:
        return "–", INK
    return f"{max(round(v * 100), 1 if v > 0 else 0)}%", INK if v <= 0 else YELLOW if v < 0.5 else RED


def gear_name(g):
    return "R" if g < 0 else "N" if g == 0 else str(g)


def heat(temp, best=None):
    """Kolor temperatury opony: niebieska zimna, zielona w oknie, czerwona przegrzana."""
    d = temp - (best or 90.0)
    stops = ((-45, (60, 120, 255)), (-15, (0, 190, 200)), (0, (60, 210, 60)), (12, (240, 200, 0)), (30, (255, 60, 40)))
    if d <= stops[0][0]:
        c = stops[0][1]
    elif d >= stops[-1][0]:
        c = stops[-1][1]
    else:
        i = next(k for k in range(len(stops) - 1) if d <= stops[k + 1][0])
        (a, ca), (b, cb) = stops[i], stops[i + 1]
        f = (d - a) / (b - a)
        c = tuple(round(x + (y - x) * f) for x, y in zip(ca, cb))
    return "#%02x%02x%02x" % c


class Panel:
    """Okno z plotnem; elementy tworzymy raz, a potem tylko zmieniamy te, ktorych wartosc jest inna."""

    def __init__(self, app, key):
        self.app, self.key = app, key
        w, h = SIZES[key]
        self.k = k = app.cfg["size"] / 100.0
        self.win = tk.Toplevel(app.root)
        self.win.title(TITLES[key])
        self.win.configure(background=BG)
        self.win.resizable(False, False)
        self.win.attributes("-topmost", bool(app.cfg["top"]))
        self.win.protocol("WM_DELETE_WINDOW", lambda: app.close_panel(key))
        self.cv = tk.Canvas(self.win, width=round(w * k), height=round(h * k), background=BG, highlightthickness=0)
        self.cv.pack()
        x, y = app.places.get(key) or (40 + 40 * len(app.panels), 40 + 60 * len(app.panels))
        self.win.geometry(f"+{int(x)}+{int(y)}")
        self.old = {}
        self.build()

    def font(self, px, bold=True, face=NUMBERS):
        return tkfont.Font(self.win, family=face, size=-max(round(px * self.k), 6), weight="bold" if bold else "normal")

    def xy(self, *v):
        return [x * self.k for x in v]

    def rect(self, x0, y0, x1, y1, fill=BOX, **kw):
        return self.cv.create_rectangle(*self.xy(x0, y0, x1, y1), fill=fill, outline="", **kw)

    def text(self, x, y, px, text="", fill=INK, anchor="center", bold=True, face=NUMBERS):
        return self.cv.create_text(*self.xy(x, y), text=text, fill=fill, anchor=anchor, font=self.font(px, bold, face))

    def label(self, x, y, text, anchor="w", px=17):
        return self.text(x, y, px, text, DIM, anchor, False, LABELS)

    def line(self, *pts, fill=LINE, width=1, **kw):
        return self.cv.create_line(*self.xy(*pts), fill=fill, width=max(1, width * self.k), **kw)

    def set(self, item, **kw):
        old = self.old.setdefault(item, {})
        new = {a: b for a, b in kw.items() if old.get(a) != b}
        if new:
            old.update(new)
            self.cv.itemconfigure(item, **new)

    def move(self, item, *v):
        old = self.old.setdefault(item, {})
        if old.get("xy") != v:
            old["xy"] = v
            self.cv.coords(item, *self.xy(*v))


class Dash(Panel):
    """Diody zmiany biegu, bieg, predkosc, pedaly i wykres z okrazeniem odniesienia."""

    def build(self):
        self.center = bool(self.app.cfg["center"])
        n = len(light_colors(0, False, self.center))
        gap, w = 8, (900 - 20 - (n - 1) * 8) / n
        self.leds = [self.rect(10 + i * (w + gap), 10, 10 + i * (w + gap) + w, 38, OFF) for i in range(n)]
        self.rect(10, 48, 170, 208)
        self.gear = self.text(90, 118, 128, "N")
        self.shift = self.text(90, 193, 23, "", DIM)
        self.rect(180, 48, 400, 128)
        self.speed = self.text(388, 90, 64, "0", anchor="e")
        self.label(188, 62, "km/h")
        self.rpm_bg = self.rect(180, 136, 400, 156)
        self.rpm_bar = self.rect(180, 136, 180, 156, INK)
        self.mark = self.line(380, 132, 380, 160, fill=CYAN, width=3)
        self.rpm = self.text(388, 182, 30, "0", anchor="e")
        self.label(188, 182, "rpm")
        self.names = []
        for i, (name, col) in enumerate((("min", INK), ("max", INK), ("top", DIM))):
            self.rect(410 + i * 100, 48, 502 + i * 100, 92)
            self.label(415 + i * 100, 70, name)
            self.names.append(self.text(498 + i * 100, 70, 27, "", col, "e"))
        self.bias_box = self.rect(410, 100, 602, 144)
        self.label(416, 122, "bias")
        self.bias = self.text(548, 122, 27, "", anchor="e")
        self.bias_d = self.text(598, 122, 20, "", DIM, "e")
        self.rect(610, 100, 702, 144)
        self.label(615, 122, "migr.")
        self.mig = self.text(698, 122, 27, "", anchor="e")
        self.tc_box = self.rect(410, 152, 552, 208)
        self.label(418, 180, "TC", px=20)
        self.tc = self.text(545, 180, 38, "", anchor="e")
        self.abs_box = self.rect(560, 152, 702, 208)
        self.label(568, 180, "ABS", px=20)
        self.abs = self.text(695, 180, 38, "", anchor="e")
        self.bars = {}
        for i, (key, col) in enumerate((("soc", CYAN), ("ffb", "#a0a0a0"), ("clutch", BLUE), ("brake", RED),
                                        ("throttle", GREEN))):
            x = 712 + i * 36
            self.rect(x, 48, x + 30, 188)
            self.label(x + 15, 199, {"soc": "bat", "ffb": "ffb", "clutch": "clu", "brake": "brk", "throttle": "thr"}[key],
                       "center", 15)
            self.bars[key] = (self.rect(x, 188, x + 30, 188, col), x, col)
        # wykres ostatnich 10 s; przerywane = okrazenie odniesienia w tym samym miejscu toru.
        # Osobne plotno: inaczej Tk maluje przy kazdej klatce caly panel, od diod po wykres
        k = self.k
        self.gw, self.gh = round(880 * k), round(90 * k)
        g = self.graph = tk.Canvas(self.win, width=self.gw, height=self.gh, background=BOX, highlightthickness=0)
        g.place(x=round(10 * k), y=round(218 * k))
        for f in (0.25, 0.5, 0.75):
            g.create_line(0, self.gh * f, self.gw, self.gh * f, fill=LINE)
        self.plots = [g.create_line(0, 0, 0, 0, fill=c, width=max(1, w * k), state="hidden", **kw) for c, w, kw in (
            (GREEN, 3, {}), (RED, 3, {}), (YELLOW, 2, {}),
            ("#7fd04a", 1.5, {"dash": (5, 4)}), ("#e07a6e", 1.5, {"dash": (5, 4)}), ("#cfbd4a", 1.5, {"dash": (5, 4)}))]
        for item in self.plots[3:]:
            g.tag_lower(item, self.plots[0])
        self.slips = [g.create_rectangle(0, 0, 0, 0, outline="", state="hidden") for _ in range(24)]
        self.grabs = []                 # zolte odcinki na linii hamulca: blokada kola albo ABS
        self.hist = deque()             # (czas, gotowe wysokosci linii, kolor poslizgu, blokada albo ABS)
        self.odd = False
        self.limit = self.text(450, 24, 24, "", INK)

    def bar(self, key, v, col=None):
        item, x, base = self.bars[key]
        self.move(item, x, round(188 - 140 * min(max(v or 0.0, 0.0), 1.0)), x + 30, 188)
        self.set(item, fill=col or base)

    def draw(self, o):
        if o["limiter"]:
            colors = [GREEN if int(o["et"] * 4) % 2 == 0 else OFF] * len(self.leds)
        else:
            colors = light_colors(o["leds"], o["shift_now"], self.center)
        for item, c in zip(self.leds, colors):
            self.set(item, fill=c)
        self.set(self.limit, text="LIMIT" if o["limiter"] else "")
        self.set(self.gear, text=gear_name(o["gear"]), fill=CYAN if o["shift_now"] else INK)
        guess = "~" if o["shift_source"] in (None, "limiter") else ""
        self.set(self.shift, text=f"▲ {guess}{o['shift']:.0f}" if o["shift"] else "")
        unit = 3.6 if self.app.cfg["kmh"] else 2.23694
        self.set(self.speed, text=f"{o['speed'] * unit:.0f}")
        self.set(self.rpm, text=f"{round(o['rpm'], -1):.0f}")
        full = max(o["rpm_max"], o["shift"] * 1.03, 1000)
        lo = full * 0.5
        x = lambda r: 180 + 220 * min(max((r - lo) / (full - lo), 0.0), 1.0)
        self.move(self.rpm_bar, 180, 136, x(o["rpm"]), 156)
        self.set(self.rpm_bar, fill=CYAN if o["shift_now"] else INK)
        self.move(self.mark, x(o["shift"]), 132, x(o["shift"]), 160)
        for item, v in zip(self.names, (o["speed_min"], o["speed_max"], o["speed_top"])):
            self.set(item, text=f"{v * unit:.0f}")
        self.set(self.bias, text=f"{o['bias']:.1f}%" if o["bias"] is not None else "–")
        d = o["bias_diff"]
        self.set(self.bias_d, text=f"{d:+.1f}" if abs(d) >= 0.05 and o["bias"] is not None else "")
        self.set(self.mig, text=str(o["migration"]) if o["migration_max"] else "–")
        self.set(self.tc, text=str(o["tc"]))
        self.set(self.tc_box, fill="#7a5200" if o["tc_on"] else BOX)
        self.set(self.abs, text=str(o["abs"]))
        self.set(self.abs_box, fill="#0a4f9e" if o["abs_on"] else BOX)
        self.bar("throttle", o["throttle"])
        self.bar("brake", o["brake"], YELLOW if o["locked"] else None)
        self.bar("clutch", o["clutch"])
        self.bar("ffb", o["ffb"], ORANGE if o["ffb"] >= 0.99 else None)
        self.bar("soc", o["soc"])
        self.trail(o)

    def trail(self, o):
        """20 razy na sekunde; wysokosci liczone raz, potem punkty tylko sie przesuwaja."""
        self.odd = not self.odd
        if self.odd:
            return
        pts, end, hist = o["trail"], o["trail_et"], self.hist
        bottom, h, w = self.gh - 2 * self.k, self.gh - 4 * self.k, self.gw
        Y = lambda v: round(bottom - min(max(v, 0.0), 1.0) * h, 1)
        if hist and (not pts or hist[-1][0] > pts[-1][0]):       # nowa sesja: zegar zaczyna od nowa
            hist.clear()
        new = []
        for p in reversed(pts):
            if hist and p[0] <= hist[-1][0]:
                break
            new.append(p)
        for t, thr, brk, spd, ref, lock, spin, grab in reversed(new):
            hist.append((t, (Y(thr), Y(brk), Y(spd / 95.0), *((Y(ref[0]), Y(ref[1]), Y(ref[2] / 95.0)) if ref else
                                                              (None,) * 3)), YELLOW if lock else PINK if spin else None, grab))
        while hist and end - hist[0][0] > lmu_live.TRAIL_SECONDS:
            hist.popleft()
        scale = w / lmu_live.TRAIL_SECONDS
        xs = [round(w - (end - e[0]) * scale, 1) for e in hist]
        for n, item in enumerate(self.plots):
            line, y0, y1, x1 = [], None, None, 0
            for x, e in zip(xs, hist):
                y = e[1][n]
                if y is None:
                    continue
                if y == y1 == y0:           # prosty odcinek: wystarcza jego konce
                    line[-2] = x
                else:
                    line += (x, y)
                y0, y1 = y1, y
            if len(line) >= 4:
                self.graph.coords(item, *line)
            self.show(item, len(line) >= 4)
        slips, run = [], None
        for x, e in zip(xs, hist):
            if run and run[0] == e[2]:
                run[2] = x
            else:
                run = [e[2], x, x] if e[2] else None
                if run:
                    slips.append(run)
        slips = slips[-len(self.slips):]
        for i, item in enumerate(self.slips):
            if i < len(slips):
                c, a, b = slips[i]
                self.graph.coords(item, a, 0, max(b, a + 3), 7 * self.k)
                self.graph.itemconfigure(item, fill=c)
            self.show(item, i < len(slips))
        self.draw_grabs(xs)

    def draw_grabs(self, xs):
        """Chwila to kropka, dluzsza blokada albo praca ABS to odcinek, dokladnie na linii hamulca."""
        runs, on = [], False
        for x, e in zip(xs, self.hist):
            if e[3]:
                if not on:
                    runs.append([])
                runs[-1] += (x, e[1][1])
            on = e[3]
        while len(self.grabs) < len(runs):
            self.grabs.append(self.graph.create_line(0, 0, 0, 0, fill=YELLOW, width=max(3, 6 * self.k),
                                                     capstyle="round", joinstyle="round", state="hidden"))
        for i, item in enumerate(self.grabs):
            if i < len(runs):
                p = runs[i]
                self.graph.coords(item, *(p if len(p) > 2 else (p[0], p[1], p[0] + 0.1, p[1])))
            self.show(item, i < len(runs))

    def show(self, item, on):
        if self.old.get(("graph", item)) != on:
            self.old["graph", item] = on
            self.graph.itemconfigure(item, state="normal" if on else "hidden")


class Delta(Panel):
    """Delta do wczytanego albo Twojego najszybszego okrazenia, do sesji, stintu i poprzedniego."""

    def build(self):
        self.rect(10, 8, 430, 26)
        self.good = self.rect(220, 8, 220, 26, GREEN)
        self.line(220, 6, 220, 28, fill=INK, width=2)
        self.box = self.rect(10, 34, 220, 90)
        self.big = self.text(115, 62, 46, "–")
        self.time = self.text(430, 49, 27, "", anchor="e")
        self.ref = self.text(430, 77, 21, "", DIM, "e", False)
        self.small = []
        for i, name in enumerate(("session", "stint", "last lap")):
            x = 10 + i * 142
            self.rect(x, 96, x + 136, 120)
            self.label(x + 5, 108, name, px=16)
            self.small.append(self.text(x + 132, 108, 21, "–", anchor="e"))

    def draw(self, o):
        d = o["delta"]
        col = INK if d is None else GREEN if d < 0 else RED
        w = 210 * min(abs(d or 0.0) / 2.0, 1.0)
        self.move(self.good, 220 - (w if (d or 0) > 0 else 0), 8, 220 + (w if (d or 0) < 0 else 0), 26)
        self.set(self.good, fill=col)
        self.set(self.big, text=signed(d), fill="#000000" if o["frozen"] else col)
        self.set(self.box, fill=col if o["frozen"] else BOX)
        self.set(self.time, text=clock(o["time"]), fill=RED if o["invalid"] else INK)
        r = o["ref"]
        name = "" if not r else "★" if r["own"] else r["driver"].split("#")[0][:14]
        self.set(self.ref, text=f"{name} {clock(r['time'])}".strip() if r else "")
        for item, v in zip(self.small, (o["d_session"], o["d_stint"], o["d_last"])):
            self.set(item, text=signed(v, 2), fill=INK if v is None else GREEN if v < 0 else RED)


class Tyres(Panel):
    """Temperatury, zuzycie i obciazenie opon, w ukladzie auta widzianego z gory."""

    def build(self):
        self.t = []
        for i in range(4):
            x, y = 10 + (i % 2) * 215, 10 + (i // 2) * 188
            self.rect(x, y, x + 205, y + 180)
            cells = [(self.rect(x + 6 + n * 65, y + 6, x + 69 + n * 65, y + 44),
                      self.text(x + 37 + n * 65, y + 26, 31, "", "#000000")) for n in range(3)]
            item = {"cells": cells, "left": self.text(x + 8, y + 66, 34, "", anchor="w")}
            item["wear"] = self.text(x + 198, y + 67, 23, "", DIM, "e")
            for n, name in enumerate(("laps", "min", "end")):
                self.label(x + 8 + n * 66, y + 97, name, px=16)
                item[name] = self.text(x + 8 + n * 66, y + 121, 26, "", anchor="w")
            self.rect(x + 8, y + 148, x + 197, y + 172, "#2c2c31")
            item["bar"], item["x"], item["y"] = self.rect(x + 8, y + 148, x + 8, y + 172, "#6c6c75"), x + 8, y + 148
            item["load"] = self.text(x + 96, y + 160, 19, "", INK)
            item["name"] = self.text(x + 194, y + 160, 18, "", YELLOW, "e")
            self.t.append(item)

    def draw(self, o):
        for item, t in zip(self.t, o["tyres"]):
            for (box, txt), v in zip(item["cells"], t["temps"]):
                self.set(box, fill=heat(v, t["optimal"]))
                self.set(txt, text=f"{v:.0f}")
            self.set(item["left"], text=f"{t['left'] * 100:.1f}%", fill=RED if t["left"] < 0.3 else INK)
            self.set(item["wear"], text=f"-{t['wear'] * 100:.2f}" if t["wear"] is not None else "",
                     fill=RED if (t["wear"] or 0) > 0.03 else DIM)
            num = lambda v: "–" if v is None else f"{min(v, 999):.0f}"
            self.set(item["laps"], text=num(t["laps"]), fill=RED if (t["laps"] or 99) < 5 else INK)
            self.set(item["min"], text=num(t["minutes"]), fill=RED if (t["minutes"] or 99) < 6 else INK)
            self.set(item["end"], text="–" if t["end"] is None else f"{max(t['end'], 0) * 100:.0f}%",
                     fill=RED if (t["end"] if t["end"] is not None else 1) < 0.3 else INK)
            self.move(item["bar"], item["x"], item["y"], item["x"] + 189 * min(t["share"] * 2, 1.0), item["y"] + 24)
            self.set(item["load"], text=f"{t['share'] * 100:.0f}%", fill=RED if t["load"] < 1 else INK)
        front, rear = o["compounds"]
        for item, name in zip(self.t, (front, front, rear, rear)):
            self.set(item["name"], text=name[:3].upper())


class Car(Panel):
    """Silnik, hamowanie, kolo przeciazen, pogoda i uszkodzenia."""

    ROWS = (("rpm max", "rpm_top"), ("torque", "torque"), ("power", "power"), ("turbo bar", "turbo"),
            ("water", "water"), ("oil", "oil"))

    def build(self):
        self.v = {}
        for i, (name, key) in enumerate(self.ROWS):
            self.cell(10 + (i % 2) * 110, 10 + (i // 2) * 56, 104, name, key)
        for i, (name, key) in enumerate((("braking g", "decel"), ("best g", "decel_max"), ("lock front", "lock_f"),
                                         ("lock rear", "lock_r"))):
            self.cell(10 + (i % 2) * 110, 186 + (i // 2) * 56, 104, name, key)
        self.cx, self.cy, self.r = 335, 115, 95
        for g in (1, 2, 3):
            r = self.r * g / 3.2
            self.cv.create_oval(*self.xy(self.cx - r, self.cy - r, self.cx + r, self.cy + r), outline=LINE, dash=(3, 3))
        self.line(self.cx - self.r, self.cy, self.cx + self.r, self.cy)
        self.line(self.cx, self.cy - self.r, self.cx, self.cy + self.r)
        self.g = self.line(0, 0, 0, 0, fill="#c23a2c", width=3)
        self.dot = self.cv.create_oval(0, 0, 0, 0, fill=INK, outline="")
        self.g_text = self.text(self.cx, 232, 25, "")
        self.label(self.cx, 262, "side g / long g", "center", 16)
        self.line(10, 302, 430, 302)
        for i, (name, key) in enumerate((("track °C", "track_temp"), ("air °C", "air_temp"), ("rain", "rain"),
                                         ("wet track", "wet"))):
            self.cell(10 + i * 106, 312, 100, name, key)
        self.cell(10, 370, 206, "fuel", "fuel")
        self.cell(222, 370, 208, "fuel for laps", "fuel_laps")
        self.cell(10, 428, 420, "best upshift rpm", "shift")
        for i, (name, key) in enumerate((("dmg front", "dmg_front"), ("dmg rear", "dmg_rear"),
                                         ("susp. front", "susp_front"), ("susp. rear", "susp_rear"))):
            self.cell(10 + i * 106, 486, 100, name, key)

    def cell(self, x, y, w, name, key):
        self.rect(x, y, x + w, y + 52)
        self.label(x + 5, y + 12, name, px=16)
        self.v[key] = self.text(x + w - 5, y + 35, 25, "", anchor="e")

    def draw(self, o):
        up = [" ▲" if d > e else " ▼" if d < -e else "" for d, e in zip(o["trend"], (0.2, 0.2, 0.01, 0.01))]
        src = {"fastest": "fastest drivers", "published": "measured by Blamant", "own": "from your recordings", "measured": "from recordings",
               "limiter": "estimate"}.get(o["shift_source"], "")
        for key, text in {
            "rpm_top": f"{o['rpm_top']:.0f}", "torque": f"{o['torque']:.0f} Nm", "power": f"{o['power']:.0f} kW",
            "turbo": f"{o['turbo']:.2f}", "water": f"{o['water']:.0f}°" if o["water"] else "–",
            "oil": f"{o['oil']:.0f}°" if o["oil"] else "–",
            "decel": f"{o['decel']:.2f}", "decel_max": f"{o['decel_max']:.2f}", "lock_f": f"{o['lock_f']:.2f} s",
            "lock_r": f"{o['lock_r']:.2f} s", "track_temp": f"{o['track_temp']:.1f}{up[0]}",
            "air_temp": f"{o['air_temp']:.1f}{up[1]}", "rain": f"{o['rain'] * 100:.0f}%{up[2]}",
            "wet": f"{o['wet'] * 100:.0f}%{up[3]}", "fuel": f"{o['fuel']:.1f} L",
            "fuel_laps": "–" if o["fuel_laps"] is None else f"{o['fuel_laps']:.1f}",
        }.items():
            self.set(self.v[key], text=text)
        self.set(self.v["shift"], text=f"{o['shift']:.0f}  {lmu_i18n.tr(src)}" if o["shift"] else "–")
        self.set(self.v["lock_f"], fill=YELLOW if o["lock_f"] > 0.05 else INK)
        self.set(self.v["lock_r"], fill=YELLOW if o["lock_r"] > 0.05 else INK)
        for key in ("dmg_front", "dmg_rear", "susp_front", "susp_rear"):
            text, color = damage(o[key])
            self.set(self.v[key], text=text, fill=color)
        s = self.r / 3.2
        p = [c for a, b in o["g_trace"] for c in (self.cx + a * s, self.cy - b * s)]
        if len(p) >= 4:
            self.cv.coords(self.g, *self.xy(*p))
            self.move(self.dot, p[-2] - 6, p[-1] - 6, p[-2] + 6, p[-1] + 6)
        self.set(self.g_text, text=f"{abs(o['g_lat']):.1f} / {abs(o['g_lon']):.1f}")


KINDS = {"dash": Dash, "delta": Delta, "tyres": Tyres, "car": Car}


class App:
    def __init__(self, source):
        lmu_i18n.install()
        self.root = tk.Tk()
        self.root.withdraw()
        if lmu_paths.FROZEN:
            self.root.iconbitmap(default=str(lmu_paths.CODE / "app.ico"))
        self.source = source
        self.cfg = read_config()
        self.stamp = self._mtime()
        try:
            self.places = json.loads(PLACES.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.places = {}
        self.panels = {}
        self.last = None
        self.count = self.empty = 0
        self.stop = threading.Event()
        self.rebuild()
        self.root.after(10, self.tick)
        self.root.after(1000, self.watch)

    def _mtime(self):
        try:
            return CONFIG.stat().st_mtime_ns
        except OSError:
            return None

    def rebuild(self):
        self.remember()
        for p in self.panels.values():
            p.win.destroy()
        self.panels = {}
        for key in KINDS:
            if key in self.cfg["on"]:
                self.panels[key] = KINDS[key](self, key)
        if self.last:
            self.draw(self.last, True)

    def close_panel(self, key):
        """Krzyzyk zamyka jeden panel; ostatni zamyka program."""
        self.cfg["on"] = [k for k in self.cfg["on"] if k != key]
        try:
            CONFIG.write_text(json.dumps(self.cfg, indent=1), encoding="utf-8")
            self.stamp = self._mtime()
        except OSError:
            pass
        self.rebuild()
        if not self.panels:
            self.quit()

    def remember(self):
        for key, p in self.panels.items():
            if p.win.state() == "normal":
                x, y = p.win.geometry().split("+", 1)[1].split("+")
                self.places[key] = [int(x), int(y)]

    def watch(self):
        """Zmiana ustawien w aplikacji dziala od razu; zamkniecie aplikacji zamyka panele."""
        m = self._mtime()
        if m != self.stamp:
            self.stamp, self.cfg = m, read_config()
            self.rebuild()
        self.root.after(1000, self.watch)

    def quit(self):
        self.remember()
        try:
            PLACES.write_text(json.dumps(self.places), encoding="utf-8")
        except OSError:
            pass
        self.root.destroy()

    def tick(self):
        if self.stop.is_set():
            return self.quit()
        t0 = time.perf_counter()
        o = self.source()
        if o:
            self.last = o
            self.count += 1
            self.draw(o, self.count % (SLOW // FAST) == 1)
        spent = (time.perf_counter() - t0) * 1000
        self.empty = 0 if o else self.empty + 1
        wait = FAST if self.empty < 40 else IDLE        # po sekundzie bez nowych klatek
        self.root.after(max(2, round(wait - spent)), self.tick)

    def draw(self, o, slow):
        for key, p in self.panels.items():
            if slow or key in ("dash", "delta"):
                p.draw(o)


class Game:
    """Klatki z gry; gdy gry nie ma, sprawdza co 2 s."""

    def __init__(self):
        self.shm = None
        self.next = 0.0
        self.live = lmu_live.Live()
        self.asked, self.asking = 0.0, None
        self.wanted = lambda: True          # czy ktorys panel pokazuje zawieszenie

    def ask(self, now):
        """Zawieszenia nie ma w pamieci gry, tylko na jej lokalnej stronie: w tle, zeby nie wstrzymac obrazu."""
        if now - self.asked < DAMAGE or (self.asking and self.asking.is_alive()) or not self.wanted():
            return
        self.asked = now

        def work():
            self.live.suspension = lmu_gameapi.suspension(lmu_gameapi.get("wear"))
        self.asking = threading.Thread(target=work, daemon=True)
        self.asking.start()

    def __call__(self):
        now = time.monotonic()
        if self.shm is None:
            if now < self.next:
                return None
            self.next = now + 2.0
            try:
                self.shm = L.LmuSharedMemory().open()
                self.checked = now
                print("[VR] connected to the game", flush=True)
            except (L.SharedMemoryError, OSError, AttributeError):
                return None
        try:
            o = self.live.feed(self.shm.player_snapshot(), now)
        except (L.SharedMemoryError, OSError, ValueError) as e:
            print(f"[VR] lost the game: {e}", flush=True)
            self.shm.close()
            self.shm = None
            return None
        if o:
            self.checked = now
            self.ask(now)
        elif now - self.checked > 10:       # menu albo zamknieta gra: puszczamy jej pamiec i laczymy sie od nowa
            self.shm.close()
            self.shm, self.next = None, now + 2.0
        return o


class Demo:
    """Udawana jazda, zeby ustawic panele w goglach bez wchodzenia na tor."""

    def __init__(self):
        self.live = lmu_live.Live(save=False)
        self.t0 = time.monotonic()
        self.live.ref_file = None
        self.live.suspension = [0.12, 0.0, 0.0, 0.0]

    def __call__(self):
        et = time.monotonic() - self.t0 + 100
        sm = L.SharedMemoryObjectOut()
        si, tl = sm.scoring.scoringInfo, sm.telemetry
        t, s = tl.telemInfo[0], sm.scoring.vehScoringInfo[0]
        si.mNumVehicles = tl.activeVehicles = 1
        tl.playerHasVehicle = True
        phase = et % 12
        speed = 35 + phase * 6 if phase < 8 else 83 - (phase - 8) * 12
        gear = min(max(int((speed - 20) / 11), 1), 6)
        si.mTrackName, si.mCurrentET, si.mLapDist, si.mTrackTemp, si.mAmbientTemp = b"Demo", et, 5000.0, 31.4, 22.0
        s.mVehicleClass, s.mLapDist, s.mPlace, s.mBestLapTime = b"LMP2_ELMS", (et * 60) % 5000, 3, 89.07
        t.mVehicleName, t.mLapNumber, t.mLapStartET, t.mElapsedTime = b"Demo", 3, 95.0, et
        t.mLocalVel.z, t.mGear, t.mMaxGears, t.mEngineMaxRPM = -speed, gear, 6, 8750
        t.mEngineRPM = 6900 + ((speed - 20) / 11 % 1) * 1900
        t.mUnfilteredThrottle = t.mFilteredThrottle = 1.0 if phase < 8 else 0.0
        t.mUnfilteredBrake = t.mFilteredBrake = 0.0 if phase < 8 else max(0.0, 1 - (phase - 8) / 4)
        t.mABSActive = 9 < phase < 11 and phase % 0.3 < 0.12
        t.mEngineTorque, t.mRearBrakeBias, t.mTC, t.mABS = 480 * t.mUnfilteredThrottle, 0.46, 4, 3
        t.mEngineWaterTemp, t.mEngineOilTemp, t.mFuel, t.mSoC = 88, 96, 41.5, 0.0
        t.mLocalAccel.x, t.mLocalAccel.z = 15 * math.sin(et), 25 * t.mUnfilteredBrake - 5 * t.mUnfilteredThrottle
        t.mDentSeverity[0] = t.mDentSeverity[7] = 1
        sm.generic.FFBTorque = 0.4 + 0.3 * math.sin(et)
        t.mFrontTireCompoundName = t.mRearTireCompoundName = b"Medium"
        for i in range(4):
            w = t.mWheel[i]
            w.mTireLoad, w.mWear, w.mStaticUndeflectedRadius = 4200 + 900 * math.sin(et + i), 0.86 - i * 0.02, 34
            # najpierw krotka blokada przedniego kola, potem pulsuje ABS
            w.mRotation = speed / 0.33 * (0.5 if i == 0 and 8.3 < phase < 8.7 else 1.0)
            for k in range(3):
                w.mTemperature[k] = 273.15 + 78 + 5 * i + 6 * k
        o = self.live.feed(sm)
        if o:
            d = math.sin(et / 5) * 0.8
            o.update(delta=d, d_session=d + 0.12, d_stint=d - 0.05, d_last=d - 0.3, time=et % 89,
                     ref={"time": 88.92, "driver": "", "own": True}, soc=0.6)
        return o


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Live panels for VR")
    ap.add_argument("--demo", action="store_true", help="sample data instead of the game")
    ap.add_argument("--parent", action="store_true", help="close when standard input closes")
    args = ap.parse_args(argv)
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    source = Demo() if args.demo else Game()
    app = App(source)
    source.wanted = lambda: "car" in app.panels
    if args.parent:
        def wait():
            try:
                # bez bufora sys.stdin: jego blokada wywala Pythona, gdy panele zamyka sie krzyzykiem
                while os.read(sys.stdin.fileno(), 64):
                    pass                    # koniec wejscia = aplikacja zamknieta albo kliknieto Stop
            except (OSError, ValueError, AttributeError):
                pass
            app.stop.set()
        threading.Thread(target=wait, daemon=True).start()
    print("[VR] panels open", flush=True)
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

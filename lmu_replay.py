"""Odtwarzanie dwoch okrazen na mapie: oba auta startuja razem, widac kto i gdzie odjezdza.

Pasek pod mapa: start / pauza, tempo, suwak czasu i roznica w sekundach oraz metrach. Gdy wykres
jest przyblizony, odtwarza sie tylko ten fragment (oba auta ruszaja z jego poczatku).
"""

from __future__ import annotations

import bisect
import time
import tkinter as tk
from tkinter import ttk

import lmu_theme
from lmu_view import FONT, short

SPEEDS = ("0.25×", "0.5×", "1×", "2×", "4×")
FRAME_MS = 33


def dist_at(trace: dict, t: float) -> float:
    """Dystans na okrazeniu po czasie t (odwrotnosc Analysis.t_at)."""
    ts, ds = trace["t"], trace["d"]
    i = bisect.bisect_left(ts, t)
    if i <= 0:
        return ds[0]
    if i >= len(ts):
        return ds[-1]
    f = (t - ts[i - 1]) / max(ts[i] - ts[i - 1], 1e-9)
    return ds[i - 1] + f * (ds[i] - ds[i - 1])


class ReplayBar(ttk.Frame):
    def __init__(self, master, chart, mapview, speed="1×", on_option=None):
        super().__init__(master, style="White.TFrame", padding=(0, 6, 0, 0))
        self.chart, self.map = chart, mapview
        self.a = self.f = self.b = None
        self.range = (0.0, 0.0)
        self.t = self.end = 0.0
        self.job = None
        self.active = False             # auta sa na mapie (gra albo pauza)
        self._setting = False
        row = ttk.Frame(self, style="White.TFrame")
        row.pack(fill="x")
        self.btn = ttk.Button(row, text="▶ Replay", command=self.toggle, state="disabled")
        self.btn.pack(side="left")
        self.speed = tk.StringVar(value=speed if speed in SPEEDS else "1×")
        cb = ttk.Combobox(row, textvariable=self.speed, values=SPEEDS, width=5, state="readonly")
        cb.pack(side="left", padx=(6, 6))
        cb.bind("<<ComboboxSelected>>", lambda e: on_option and on_option())
        self.pos = tk.DoubleVar()
        self.scale = ttk.Scale(row, variable=self.pos, from_=0, to=1, command=self._seek)
        self.stop_btn = ttk.Button(row, text="✕", width=3, command=self.stop)
        self.stop_btn.pack(side="right", padx=(6, 0))
        self.scale.pack(side="left", fill="x", expand=True)
        self.label = tk.Label(self, background=lmu_theme.CARD, foreground=lmu_theme.MUTED, anchor="w",
                              font=(FONT, 9), text="Two laps on the map, started together.")
        self.label.pack(fill="x", pady=(4, 0))
        self.bind("<Destroy>", lambda e: self._cancel())
        # inna zakladka = pauza (nie rysujemy niewidocznej mapy)
        self.bind("<Unmap>", lambda e: self.pause())

    # ------------------------------------------------------------ dane
    def set_data(self, a, focus, base):
        ok = bool(a and focus in a.traces and base in a.traces and focus != base
                  and a.traces[focus]["t"] and a.traces[base]["t"])
        same = ok and (a, focus, base) == (self.a, self.f, self.b)
        if not same:
            self.stop()
        self.a, self.f, self.b = (a, focus, base) if ok else (None, None, None)
        self.btn.configure(state="normal" if ok else "disabled")
        if same and self.active:
            self._show()

    def set_range(self, d0, d1):
        """Nowe przyblizenie wykresu: odtwarzaj ten fragment od poczatku."""
        if self.active and (d0, d1) != self.range:
            self._prepare()
            self._show()

    def _prepare(self):
        a = self.a
        self.range = (self.chart.x0, self.chart.x1)
        d0, d1 = max(0.0, self.range[0]), min(a.track_len, self.range[1])
        self.t0 = {n: a.t_at(n, d0) for n in (self.f, self.b)}
        self.end = max(a.t_at(n, d1) - self.t0[n] for n in (self.f, self.b))
        self.t = 0.0
        self.scale.configure(to=max(self.end, 0.01))

    # ------------------------------------------------------------ sterowanie
    def toggle(self):
        if self.job:
            return self.pause()
        if not self.a:
            return
        if not self.active or self.t >= self.end - 1e-6:
            self._prepare()
        self.active = True
        self.btn.configure(text="❚❚ Pause")
        self._last = time.perf_counter()
        self.job = self.after(FRAME_MS, self._tick)
        self._show()

    def pause(self):
        self._cancel()
        if self.btn.winfo_exists():
            self.btn.configure(text="▶ Replay")

    def stop(self):
        self.pause()
        if self.active:
            self.active = False
            self.map.set_ghost(None)
            self.chart.show_cursor(None)
        self.label.configure(text="Two laps on the map, started together.")
        self._set_pos(0.0)

    def _cancel(self):
        if self.job:
            self.after_cancel(self.job)
            self.job = None

    def _set_pos(self, v):
        self._setting = True
        self.pos.set(v)
        self._setting = False

    def _seek(self, v):
        if self._setting or not self.a:
            return
        if not self.active:
            self._prepare()
            self.active = True
        self.t = min(max(float(v), 0.0), self.end)
        self._show()

    def _tick(self):
        now = time.perf_counter()
        self.t += (now - self._last) * float(self.speed.get().rstrip("×"))
        self._last = now
        if self.t >= self.end:
            self.t = self.end
            self.job = None
            self.btn.configure(text="▶ Replay")
        else:
            self.job = self.after(FRAME_MS, self._tick)
        self._show()

    def _show(self):
        a = self.a
        d = {n: dist_at(a.traces[n], self.t0[n] + self.t) for n in (self.f, self.b)}
        self._set_pos(self.t)
        self.map.set_ghost(d)
        self.chart.show_cursor(d[self.f])
        # roznica czasu w miejscu, w ktorym jest "f": ile wczesniej / pozniej byl tu "b"
        at = min(d[self.f], a.track_len)
        gap = (a.t_at(self.f, at) - self.t0[self.f]) - (a.t_at(self.b, at) - self.t0[self.b])
        m = d[self.f] - d[self.b]
        end = min(a.track_len, self.range[1])
        if max(d.values()) >= end - 1:          # ktores auto juz skonczylo: metry nic nie znacza
            where = f"{short(self.f)} vs {short(self.b)}"
        else:
            where = f"{short(self.f)} {abs(m):.0f} m {'ahead of' if m >= 0 else 'behind'} {short(self.b)}"
        self.label.configure(text=f"{self.t:.1f} s   {where}   ({gap:+.2f} s)")

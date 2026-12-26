"""Stats tab of the LMU Telemetry app: race statistics from the game's result files, where
telemetry takes disk space, and cleanup of telemetry that is already analysed / imported."""

from __future__ import annotations

import os
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime

import lmu_chart
import lmu_stats
import lmu_theme
from lmu_stats import fmt_bytes

C_BG, C_CARD, C_TEXT, C_MUTED, C_LINE = (lmu_theme.BG, lmu_theme.CARD, lmu_theme.TEXT,
                                         lmu_theme.MUTED, lmu_theme.LINE)
C_BLUE, C_GOLD, C_GREEN, C_RED = lmu_theme.ACCENT, "#e0a100", lmu_theme.GREEN, lmu_theme.RED
C_GREY = lmu_theme.AXIS if lmu_theme.IS_DARK else "#c7c7cc"
ALL = "All"


def lap(t, dash="—"):
    if not t:
        return dash
    m = int(t // 60)
    return f"{m}:{t - m * 60:06.3f}" if m else f"{t:.3f}"


def f3(v, dash=""):
    return dash if v is None else f"{v:.3f}"


def f1(v, dash=""):
    return dash if v is None else f"{v:.1f}"


class Table(ttk.Frame):
    """Treeview + scrollbars; columns = [(key, title, width, anchor)]. Click a heading to sort."""

    def __init__(self, master, columns, height=10, on_select=None, tree=False):
        super().__init__(master, style="White.TFrame")
        self.cols = columns
        self.tv = ttk.Treeview(self, columns=[c[0] for c in columns], height=height,
                               show="tree headings" if tree else "headings", selectmode="extended")
        for key, title, width, anchor in columns:
            self.tv.heading(key, text=title, command=lambda k=key: self._sort(k))
            self.tv.column(key, width=width, anchor=anchor, stretch=anchor == "w")
        if tree:
            self.tv.column("#0", width=230, stretch=True)
        sy = ttk.Scrollbar(self, orient="vertical", command=self.tv.yview)
        sx = ttk.Scrollbar(self, orient="horizontal", command=self.tv.xview)
        self.tv.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.tv.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.tv.tag_configure("good", foreground=lmu_theme.OK)
        self.tv.tag_configure("bad", foreground=lmu_theme.ERR)
        self.tv.tag_configure("muted", foreground=C_MUTED)
        self.tv.tag_configure("sel", background=lmu_theme.tint(lmu_theme.ACCENT, 0.12))
        self.tv.tag_configure("group", font=("Segoe UI", 10, "bold"),
                              background=lmu_theme.GROUP)
        if on_select:
            self.tv.bind("<<TreeviewSelect>>", lambda e: on_select())
        self._rev = {}

    def fill(self, rows):
        """rows: [(iid, values, tags)]"""
        self.tv.delete(*self.tv.get_children())
        for iid, vals, tags in rows:
            self.tv.insert("", "end", iid=iid, values=vals, tags=tags)

    def _sort(self, key):
        rev = self._rev[key] = not self._rev.get(key, False)

        def k(iid):
            v = self.tv.set(iid, key)
            s = v.replace("+", "").replace("%", "").replace("P", "").replace("—", "").strip()
            try:
                if ":" in s:
                    m, sec = s.split(":", 1)
                    return (0, int(m) * 60 + float(sec))
                return (0, float(s.split("/")[0].split()[0]))
            except (ValueError, IndexError):
                return (1, v.lower())

        items = sorted(self.tv.get_children(""), key=k, reverse=rev)
        for i, iid in enumerate(items):
            self.tv.move(iid, "", i)


class MiniChart(tk.Canvas):
    """Small anti-aliased chart: draw(fn) where fn(cv, x0, y0, x1, y1) draws in the plot area."""

    def __init__(self, master, title, height=230):
        super().__init__(master, height=height, background=C_CARD, highlightthickness=0)
        self.title = title
        self.painter = None
        self.tips = []
        self._tip = None
        self.bind("<Configure>", lambda e: self.after_idle(self.redraw))
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._hide())

    def draw(self, painter):
        self.painter = painter
        self.redraw()

    def redraw(self):
        self.delete("all")
        self.tips = []
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50:
            return
        self.create_text(10, 8, text=self.title, anchor="nw", fill=C_TEXT,
                         font=("Segoe UI", 10, "bold"))
        if not self.painter:
            return
        cv = lmu_chart.AACanvas(self)
        try:
            self.painter(cv, 48, 34, w - 14, h - 26)
        finally:
            cv.finish()

    def tip(self, x, y, text):
        self.tips.append((x, y, text))

    def _motion(self, e):
        best = min(self.tips, key=lambda t: (t[0] - e.x) ** 2 + (t[1] - e.y) ** 2, default=None)
        if not best or (best[0] - e.x) ** 2 + (best[1] - e.y) ** 2 > 14 ** 2:
            return self._hide()
        self._hide()
        x = min(best[0] + 10, self.winfo_width() - 10)
        t = self.create_text(x, best[1] - 10, text=best[2], anchor="sw" if x == best[0] + 10 else "se",
                             fill=C_TEXT, font=("Segoe UI", 9), tags="tip")
        bb = self.bbox(t)
        if bb:
            r = self.create_rectangle(bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3, fill=C_CARD,
                                      outline=C_LINE, tags="tip")
            self.tag_raise(t, r)
            bx = bb[2] + 5 - self.winfo_width()
            if bx > 0:
                self.move("tip", -bx - 4, 0)
            if bb[1] - 3 < 0:
                self.move("tip", 0, 4 - (bb[1] - 3))

    def _hide(self):
        self.delete("tip")


def axes(cv, x0, y0, x1, y1, lo, hi, fmt, n=5, invert=False, ticks=None):
    """Horizontal grid + y labels; returns y(value)."""
    span = (hi - lo) or 1

    def y(v):
        f = (v - lo) / span
        return (y0 + f * (y1 - y0)) if invert else (y1 - f * (y1 - y0))

    if ticks is None:
        step = lmu_chart.nice_step(span, n)
        ticks, v = [], (lo // step) * step
        while v <= hi + 1e-9:
            if v >= lo - 1e-9:
                ticks.append(v)
            v += step
    for v in ticks:
        yy = y(v)
        cv.create_line(x0, yy, x1, yy, fill=C_LINE)
        cv.create_text(x0 - 6, yy, text=fmt(v), anchor="e", fill=C_MUTED, font=("Segoe UI", 8))
    return y


def time_axis(cv, x0, x1, yb, t0, t1):
    span = (t1 - t0) or 1

    def x(t):
        return x0 + (t - t0) / span * (x1 - x0)

    d = datetime.fromtimestamp(t0).replace(day=1, hour=0, minute=0, second=0)
    months = []
    while d.timestamp() <= t1:
        months.append(d)
        d = d.replace(year=d.year + (d.month == 12), month=d.month % 12 + 1)
    every = max(1, int(len(months) / max(1, (x1 - x0) / 60)) + 1)
    for i, m in enumerate(months):
        if m.timestamp() >= t0 and i % every == 0:
            cv.create_text(x(m.timestamp()), yb + 6, text=m.strftime("%b %y"), anchor="n",
                           fill=C_MUTED, font=("Segoe UI", 8))
    return x


class StatsTab:
    def __init__(self, master, app):
        self.app = app
        self.root = app.root
        self.data = None
        self.loading = False
        self.rows = []
        self.sel_race = None
        self.f = ttk.Frame(master, padding=(0, 6, 0, 0))
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self):
        top = ttk.Frame(self.f, style="Card.TFrame", padding=(14, 10))
        top.pack(fill="x")
        row = ttk.Frame(top, style="White.TFrame")
        row.pack(fill="x")
        self.vars = {}
        for key, label, w in (("mode", "Mode", 10), ("cls", "Class", 16), ("track", "Track", 30)):
            ttk.Label(row, text=label + ":", style="WMuted.TLabel").pack(side="left", padx=(0, 4))
            v = self.vars[key] = tk.StringVar(value=ALL)
            cb = ttk.Combobox(row, textvariable=v, width=w, state="readonly", values=[ALL])
            cb.pack(side="left", padx=(0, 12))
            cb.bind("<<ComboboxSelected>>", lambda e: self._apply())
            setattr(self, f"cb_{key}", cb)
        ttk.Button(row, text="Clear filters", style="Link.TButton", command=self._clear).pack(side="left")
        ttk.Button(row, text="⟳ Reload", command=lambda: self.load(force=True)).pack(side="right")
        self.info = ttk.Label(row, text="", style="WMuted.TLabel")
        self.info.pack(side="right", padx=(0, 12))
        self.lead = tk.Label(top, text="", background=C_CARD, foreground=C_TEXT, anchor="w",
                             font=("Segoe UI", 10), justify="left")
        self.lead.pack(fill="x", pady=(8, 0))

        tiles = ttk.Frame(self.f)
        tiles.pack(fill="x", pady=(8, 0))
        self.tiles = {}
        for i, (key, label) in enumerate((("races", "Races"), ("finished", "Finished"),
                                          ("wins", "Class wins"), ("podiums", "Podiums"),
                                          ("top5", "Top 5"), ("avg_pos", "Avg class finish"),
                                          ("avg_gained", "Avg places gained"),
                                          ("avg_gap_pct", "Avg gap to class best"),
                                          ("laps", "Race laps"))):
            c = ttk.Frame(tiles, style="Card.TFrame", padding=(12, 8))
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            tiles.columnconfigure(i, weight=1)
            v = tk.Label(c, text="—", background=C_CARD, foreground=C_TEXT, font=(lmu_theme.HEAD, 20, "bold"))
            v.pack(anchor="w")
            tk.Label(c, text=label, background=C_CARD, foreground=C_MUTED,
                     font=("Segoe UI", 8)).pack(anchor="w")
            self.tiles[key] = v

        self.nb = ttk.Notebook(self.f)
        self.nb.pack(fill="both", expand=True, pady=(8, 0))
        self._build_overview()
        self._build_races()
        self._build_tracks()
        self._build_records()
        self._build_storage()
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._on_tab())

    def _build_overview(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text="  Overview  ")
        g = ttk.Frame(f)
        g.pack(fill="both", expand=True)
        self.ch_pos = MiniChart(g, "Class finishing position (finished races)")
        self.ch_pace = MiniChart(g, "Pace: best lap vs fastest in class (%)  —  line = mean of last 10")
        self.ch_month = MiniChart(g, "Races (blue) and wins (gold) per month")
        self.ch_sect = MiniChart(g, "Where time is lost: avg gap of your best sector to class best")
        for i, c in enumerate((self.ch_pos, self.ch_pace, self.ch_month, self.ch_sect)):
            c.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0 if i % 2 == 0 else 6, 0),
                   pady=(0 if i < 2 else 6, 0))
        g.columnconfigure(0, weight=1)
        g.columnconfigure(1, weight=1)
        g.rowconfigure(0, weight=1)
        g.rowconfigure(1, weight=1)

    def _build_races(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text="  Races  ")
        pw = ttk.PanedWindow(f, orient="vertical")
        pw.pack(fill="both", expand=True)
        self.t_races = Table(pw, [
            ("date", "Date", 110, "center"), ("track", "Track", 200, "w"), ("cls", "Class", 90, "center"),
            ("car", "Car", 190, "w"), ("mode", "Mode", 62, "center"), ("min", "Min", 42, "center"),
            ("field", "In class", 58, "center"), ("grid", "Start", 46, "center"),
            ("pos", "Finish", 50, "center"), ("gained", "+/−", 42, "center"),
            ("status", "Status", 70, "center"), ("laps", "Laps", 44, "center"),
            ("best", "Best lap", 76, "center"), ("gap", "Gap", 62, "center"),
            ("rank", "Lap rank", 62, "center"), ("s1", "S1", 58, "center"), ("s2", "S2", 58, "center"),
            ("s3", "S3", 58, "center"), ("theo", "Ideal", 76, "center"),
            ("avg", "Avg clean", 76, "center"), ("std", "Std dev", 56, "center"),
            ("inc", "Contacts", 60, "center"), ("pen", "Penalties", 64, "center"),
            ("winner", "Class winner", 170, "w")], height=12, on_select=self._race_selected)
        pw.add(self.t_races, weight=3)
        low = ttk.Frame(pw, style="Card.TFrame", padding=(12, 8))
        pw.add(low, weight=2)
        self.race_head = tk.Label(low, text="Pick a race above", background=C_CARD, foreground=C_TEXT,
                                  font=("Segoe UI", 10, "bold"), anchor="w", justify="left")
        self.race_head.pack(fill="x")
        self.race_sub = tk.Label(low, text="", background=C_CARD, foreground=C_MUTED,
                                 font=("Segoe UI", 9), anchor="w", justify="left")
        self.race_sub.pack(fill="x", pady=(0, 6))
        lw = ttk.Frame(low, style="White.TFrame")
        lw.pack(fill="both", expand=True)
        self.t_laps = Table(lw, [("lap", "Lap", 44, "center"), ("time", "Time", 80, "center"),
                                 ("delta", "To best", 72, "center"), ("s1", "S1", 62, "center"),
                                 ("s2", "S2", 62, "center"), ("s3", "S3", 62, "center"),
                                 ("pos", "Pos", 44, "center"), ("note", "Notes", 120, "w")], height=8)
        self.t_laps.pack(side="left", fill="both", expand=False)
        self.ch_laps = MiniChart(lw, "Lap times (best = gold, lap 1 / pit / slow = grey)", height=200)
        self.ch_laps.pack(side="left", fill="both", expand=True, padx=(8, 0))

    def _build_tracks(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text="  Tracks  ")
        self.t_tracks = Table(f, [("track", "Track", 240, "w"), ("cls", "Class", 100, "center"),
                                  ("races", "Races", 60, "center"), ("wins", "Wins", 56, "center"),
                                  ("pod", "Podiums", 64, "center"), ("bestf", "Best finish", 80, "center"),
                                  ("avgp", "Avg finish", 76, "center"), ("gap", "Avg gap %", 76, "center"),
                                  ("pb", "Lap record", 90, "center")])
        self.t_tracks.pack(fill="both", expand=True)

    def _build_records(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text="  Lap records  ")
        ttk.Label(f, style="Muted.TLabel",
                  text="Best lap and best sectors from every session (practice, qualifying, race). "
                       "Ideal = sum of best sectors; 'to gain' = record − ideal.").pack(anchor="w", pady=(0, 4))
        self.t_pbs = Table(f, [("track", "Track", 230, "w"), ("cls", "Class", 100, "center"),
                               ("best", "Record", 80, "center"), ("s1", "Best S1", 66, "center"),
                               ("s2", "Best S2", 66, "center"), ("s3", "Best S3", 66, "center"),
                               ("theo", "Ideal", 80, "center"), ("gain", "To gain", 62, "center"),
                               ("sess", "Session", 66, "center"), ("when", "Date", 116, "center"),
                               ("car", "Car", 200, "w"), ("laps", "Laps total", 70, "center")])
        self.t_pbs.pack(fill="both", expand=True)

    def _build_storage(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text="  Disk space  ")
        top = ttk.Frame(f, style="Card.TFrame", padding=(12, 10))
        top.pack(fill="x")
        self.st_total = tk.Label(top, text="", background=C_CARD, foreground=C_TEXT,
                                 font=("Segoe UI", 10, "bold"), anchor="w", justify="left")
        self.st_total.pack(fill="x")
        tk.Label(top, background=C_CARD, foreground=C_MUTED, font=("Segoe UI", 9), anchor="w",
                 justify="left", text="Double-click a row to open its folder.").pack(fill="x")
        clean = ttk.Frame(f, style="Card.TFrame", padding=(12, 10))
        clean.pack(side="bottom", fill="x", pady=(8, 0))
        self.t_usage = Table(f, [("files", "Files", 80, "center"), ("size", "Size", 100, "center"),
                                 ("share", "Share", 220, "w")], height=6, tree=True)
        self.t_usage.tv.heading("#0", text="Location / kind")
        self.t_usage.tv.column("#0", width=320)
        self.t_usage.pack(fill="both", expand=True, pady=(8, 0))
        self.t_usage.tv.bind("<Double-1>", self._open_usage)

        tk.Label(clean, text="Free space: telemetry that is already analysed or imported",
                 background=C_CARD, foreground=C_TEXT, font=("Segoe UI", 10, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(clean, background=C_CARD, foreground=C_MUTED, font=("Segoe UI", 9), anchor="w",
                 justify="left", wraplength=1000,
                 text="Files go to the Recycle Bin (you can restore them). Files changed in the last "
                      "15 minutes and game files still being written (.wal) are never offered.").pack(fill="x")
        self.clean_rows = {}
        for key, title, desc in (
                ("game_imported", "Game telemetry already imported",
                 "LMU .duckdb files whose laps are already in the app (records/*_game.csv.gz). "
                 "Nothing is lost."),
                ("game_empty", "Game telemetry with no complete lap",
                 "LMU .duckdb files the import skipped (pit exit only / no timed lap). Nothing to analyse."),
                ("app_analyzed", "App recordings that are analysed",
                 "Raw recordings (+ chassis data) of sessions with a finished analysis. Results, charts, "
                 "braking zones and the HTML report stay; re-analysis, track analysis, fuel/handling "
                 "and the co-pilot no longer see these laps.")):
            r = ttk.Frame(clean, style="White.TFrame")
            r.pack(fill="x", pady=(8, 0))
            lab = tk.Label(r, text=title, background=C_CARD, foreground=C_TEXT, anchor="w",
                           font=("Segoe UI", 10, "bold"), width=34)
            lab.pack(side="left")
            cnt = tk.Label(r, text="…", background=C_CARD, foreground=C_TEXT, anchor="w", width=22)
            cnt.pack(side="left")
            btn = ttk.Button(r, text="Review & remove…", state="disabled",
                             command=lambda k=key, t=title: self._review(k, t))
            btn.pack(side="right")
            tk.Label(r, text=desc, background=C_CARD, foreground=C_MUTED, anchor="w", justify="left",
                     font=("Segoe UI", 9), wraplength=620).pack(side="left", fill="x", expand=True, padx=(8, 8))
            self.clean_rows[key] = (cnt, btn)
        self.cands = {}

    # ------------------------------------------------------------------ data
    def trees(self):
        """Wszystkie tabele zakladki (skalowanie kolumn przy skalowaniu Windows)."""
        out, todo = [], [self.f]
        while todo:
            w = todo.pop()
            todo += w.winfo_children()
            if isinstance(w, ttk.Treeview):
                out.append(w)
        return out

    def shown(self):
        if self.data is None and not self.loading:
            self.load()
        if self.nb.index("current") == 4:
            self._load_storage()

    def load(self, force=False):
        if self.loading:
            return
        self.loading = True
        self.info.configure(text="Reading the game's result files…")
        box = {}

        def prog(i, n):
            box["p"] = (i, n)

        def work():
            try:
                box["data"] = lmu_stats.load(prog)
            except Exception as e:                       # noqa: BLE001 - shown to the user
                box["err"] = str(e)

        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                if "p" in box:
                    i, n = box["p"]
                    self.info.configure(text=f"Reading result files… {i}/{n}")
                self.root.after(200, poll)
                return
            self.loading = False
            if "err" in box:
                self.info.configure(text="Failed: " + box["err"][:80])
                return
            self.data = box["data"]
            self._after_load()

        self.root.after(200, poll)
        if force:
            self._load_storage()

    def _after_load(self):
        d = self.data
        if not d["dir"]:
            self.info.configure(text="LMU result folder not found (UserData/Log/Results).")
            return
        races = [s for s in d["sessions"] if s["kind"] == "race"]

        def by_count(key):
            c = {}
            for r in races:
                c[r[key]] = c.get(r[key], 0) + 1
            return [ALL] + sorted(c, key=lambda k: -c[k])

        self.cb_mode["values"] = [ALL] + sorted({r["mode"] for r in races})
        self.cb_cls["values"] = by_count("cls")
        self.cb_track["values"] = by_count("track")
        err = f", {len(d['errors'])} unreadable" if d["errors"] else ""
        self.info.configure(text=f"{d['files']} result files, {len(d['sessions'])} sessions "
                                 f"you drove in{err}")
        self._apply()

    def _clear(self):
        for v in self.vars.values():
            v.set(ALL)
        self._apply()

    def _filters(self):
        return {k: ("" if v.get() == ALL else v.get()) for k, v in self.vars.items()}

    def _apply(self):
        if not self.data:
            return
        fl = self._filters()
        self.rows = lmu_stats.races(self.data["sessions"], **fl)
        k = lmu_stats.kpi(self.rows)
        self.tiles["races"].configure(text=str(k["races"]))
        self.tiles["finished"].configure(text=str(k["finished"]))
        self.tiles["wins"].configure(text=str(k["wins"]))
        self.tiles["podiums"].configure(text=str(k["podiums"]))
        self.tiles["top5"].configure(text=str(k["top5"]))
        self.tiles["laps"].configure(text=str(k["laps"]))
        self.tiles["avg_pos"].configure(text="—" if k["avg_pos"] is None else f"P{k['avg_pos']:.1f}")
        self.tiles["avg_gained"].configure(
            text="—" if k["avg_gained"] is None else f"{k['avg_gained']:+.1f}")
        self.tiles["avg_gap_pct"].configure(
            text="—" if k["avg_gap_pct"] is None else f"+{k['avg_gap_pct']:.2f}%")
        if self.rows:
            first = min(r["date"] for r in self.rows)[:10]
            last = max(r["date"] for r in self.rows)[:10]
            gap = "" if k["avg_gap_pct"] is None else (
                f" Your best lap is on average {k['avg_gap_pct']:.2f}% slower than the fastest in class.")
            self.lead.configure(text=f"{k['races']} races between {first} and {last}: {k['wins']} class wins "
                                     f"and {k['podiums']} podiums.{gap}")
        else:
            self.lead.configure(text="No races for these filters.")
        self._fill_races()
        self._fill_tracks()
        self._draw_overview()

    # ------------------------------------------------------------------ tables
    def _fill_races(self):
        out = []
        for i, r in enumerate(self.rows):
            tags = []
            if r["win"]:
                tags.append("good")
            elif not r["finished"]:
                tags.append("muted")
            bs = r.get("best_s") or [None] * 3
            out.append((str(i), (
                r["date"][:16], r["track"], r["cls"], r["car"], r["mode"], r["minutes"] or "",
                r["class_field"], r["class_grid"] or "", r["class_pos"] if r["finished"] else "",
                "" if r["gained"] is None else f"{r['gained']:+d}", r["status"], r["nlaps"],
                lap(r["best"], ""), "" if r["gap_pct"] is None else f"+{r['gap_pct']:.2f}%",
                f"{r['best_rank']}/{r['class_ranked']}" if r["best_rank"] else "",
                f3(bs[0]), f3(bs[1]), f3(bs[2]), lap(r["theo"], ""), lap(r["avg_clean"], ""),
                f3(r["stdev_clean"]), r["incidents"] or "", r["penalties"] or "", r["winner"]), tags))
        self.t_races.fill(out)
        if self.rows:
            self.t_races.tv.selection_set("0")
        else:
            self._race_selected()

    def _race_selected(self):
        sel = self.t_races.tv.selection()
        if not sel or not self.rows:
            self.race_head.configure(text="Pick a race above")
            self.race_sub.configure(text="")
            self.t_laps.fill([])
            self.ch_laps.draw(None)
            return
        r = self.rows[int(sel[0])]
        g = r.get("gap_s") or [None] * 3
        rank = f" ({r['best_rank']}. in class)" if r["best_rank"] else ""
        self.race_head.configure(
            text=f"{r['track']} · {r['cls']} · {r['mode']} · {r['date'][:16]} · {r['car']}")
        self.race_sub.configure(text=(
            f"Start → finish (class): P{r['class_grid'] or '?'} → "
            f"{'P' + str(r['class_pos']) if r['finished'] else r['status']} / {r['class_field']}   ·   "
            f"best {lap(r['best'])}{rank}   ·   "
            f"class best {lap(r['class_best'])}{' — ' + r['class_best_by'] if r['class_best_by'] else ''}   ·   "
            f"ideal {lap(r['theo'])}   ·   avg clean {lap(r['avg_clean'])} "
            f"(σ {f3(r['stdev_clean'], '—')})   ·   sector loss "
            + " / ".join("—" if v is None else f"+{v:.3f}" for v in g)
            + (f"   ·   contacts {r['incidents']}" if r["incidents"] else "")
            + (f"   ·   penalties {r['penalties']}" if r["penalties"] else "")))
        laps = sorted(r["laps"], key=lambda l: l[0])
        best = min((l[1] for l in laps if l[1]), default=None)
        rows = []
        for l in laps:
            note = ", ".join(x for x in ("start" if l[0] == 1 else "", "pit" if l[5] else "",
                                         "no time" if not l[1] else "") if x)
            tags = ["good"] if l[1] and l[1] == best else (["muted"] if note else [])
            delta = "" if not l[1] or not best else ("best" if l[1] == best else f"+{l[1] - best:.3f}")
            rows.append((str(l[0]), (l[0], lap(l[1]), delta, f3(l[2]), f3(l[3]), f3(l[4]),
                                     l[6] or "", note), tags))
        self.t_laps.fill(rows)
        self.ch_laps.draw(lambda cv, x0, y0, x1, y1: self._paint_laps(cv, x0, y0, x1, y1, laps, best))

    def _paint_laps(self, cv, x0, y0, x1, y1, laps, best):
        timed = [l for l in laps if l[1]]
        if not timed:
            return
        clean = [l[1] for l in timed if l[0] > 1 and not l[5] and l[1] <= best * 1.07]
        top = min(max(l[1] for l in timed), (max(clean) if clean else best) * 1.04)
        lo = best * 0.99
        y = axes(cv, x0, y0, x1, y1, lo, top, lambda v: lap(v)[:-2])
        n = max(len(laps), 1)
        bw = (x1 - x0) / n
        for i, l in enumerate(laps):
            if not l[1]:
                continue
            slow = l[0] == 1 or l[5] or l[1] > best * 1.07
            col = C_GOLD if l[1] == best else (C_GREY if slow else C_BLUE)
            yt = max(y0, y(min(l[1], top)))
            xa = x0 + i * bw + bw * 0.12
            cv.create_rectangle(xa, yt, x0 + (i + 1) * bw - bw * 0.12, y1, fill=col, outline="")
            self.ch_laps.tip(x0 + (i + 0.5) * bw, yt, f"Lap {l[0]}: {lap(l[1])}  pos {l[6] or '?'}")
        step = max(1, int(n / max(1, (x1 - x0) / 28)) + 1)
        for i, l in enumerate(laps):
            if i % step == 0:
                cv.create_text(x0 + (i + 0.5) * bw, y1 + 6, text=str(l[0]), anchor="n",
                               fill=C_MUTED, font=("Segoe UI", 8))

    def _fill_tracks(self):
        fl = self._filters()
        pbs = lmu_stats.personal_bests(self.data["sessions"], cls=fl["cls"], track=fl["track"])
        rows = lmu_stats.by_track(self.rows, pbs)
        self.t_tracks.fill([(str(i), (r["track"], r["cls"], r["races"], r["wins"], r["podiums"],
                                      r["best_finish"] or "", f1(r["avg_pos"]),
                                      "" if r["avg_gap_pct"] is None else f"{r['avg_gap_pct']:.2f}",
                                      lap(r["pb"], "")), [])
                            for i, r in enumerate(rows)])
        self.t_pbs.fill([(str(i), (p["track"], p["cls"], lap(p["best"], ""), f3(p["s"][0]), f3(p["s"][1]),
                                   f3(p["s"][2]), lap(p["theo"], ""), f3(p["gain"]), p.get("session", ""),
                                   p.get("when", ""), p.get("car", ""), p["laps"]), [])
                         for i, p in enumerate(pbs)])

    # ------------------------------------------------------------------ charts
    def _draw_overview(self):
        rows = self.rows
        fin = sorted((r for r in rows if r["finished"] and r["class_pos"]), key=lambda r: r["epoch"])
        pace = lmu_stats.pace(rows)
        months = lmu_stats.by_month(rows)
        sect = [s for s in lmu_stats.sectors(rows) if s[1] is not None]

        def pos(cv, x0, y0, x1, y1):
            if not fin:
                return cv.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="No finished races", fill=C_MUTED)
            hi = max(10, max(r["class_pos"] for r in fin))
            step = 1 if hi <= 10 else (2 if hi <= 20 else 5)
            y = axes(cv, x0, y0, x1, y1, 0.5, hi + 0.5, lambda v: f"P{v:.0f}", invert=True,
                     ticks=[1] + list(range(step if step > 1 else 2, hi + 1, step)))
            x = time_axis(cv, x0, x1, y1, fin[0]["epoch"] - 86400, fin[-1]["epoch"] + 86400)
            for r in fin:
                c = C_GOLD if r["win"] else (C_GREEN if r["podium"] else C_BLUE)
                xx, yy = x(r["epoch"]), y(r["class_pos"])
                cv.create_oval(xx - 4, yy - 4, xx + 4, yy + 4, fill=c, outline="", alpha=0.85)
                self.ch_pos.tip(xx, yy, f"P{r['class_pos']}/{r['class_field']} — {r['track']}\n"
                                        f"{r['date'][:16]} · {r['cls']} · start P{r['class_grid'] or '?'}")

        def pc(cv, x0, y0, x1, y1):
            if not pace:
                return cv.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="No data", fill=C_MUTED)
            vals = sorted(r["gap_pct"] for r, _ in pace)
            hi = max(1.0, min(8.0, vals[int(0.97 * (len(vals) - 1))]))
            y = axes(cv, x0, y0, x1, y1, 0, hi, lambda v: f"{v:g}%")
            x = time_axis(cv, x0, x1, y1, pace[0][0]["epoch"] - 86400, pace[-1][0]["epoch"] + 86400)
            for r, _ in pace:
                xx, yy = x(r["epoch"]), y(min(r["gap_pct"], hi))
                cv.create_oval(xx - 3, yy - 3, xx + 3, yy + 3, fill=C_BLUE, outline="", alpha=0.45)
                self.ch_pace.tip(xx, yy, f"+{r['gap_pct']:.2f}% — {r['track']}\n{r['date'][:16]} · {r['cls']}")
            pts = [(x(r["epoch"]), y(min(m, hi))) for r, m in pace]
            if len(pts) > 1:
                cv.create_line(*pts, fill=C_GOLD, width=2)

        def mon(cv, x0, y0, x1, y1):
            if not months:
                return
            hi = max(m[1] for m in months)
            y = axes(cv, x0, y0, x1, y1, 0, hi, lambda v: f"{v:.0f}")
            bw = (x1 - x0) / len(months)
            for i, (m, n, w, p) in enumerate(months):
                xa = x0 + i * bw + bw * 0.12
                half = (bw * 0.76) / 2
                cv.create_rectangle(xa, y(n), xa + half, y1, fill=C_BLUE, outline="")
                cv.create_rectangle(xa + half, y(w), xa + 2 * half, y1, fill=C_GOLD, outline="")
                self.ch_month.tip(xa + half, y(n), f"{m}: {n} races, {w} wins, {p} podiums")
                lab = datetime.strptime(m, "%Y-%m").strftime("%b %y")
                cv.create_text(xa + half, y1 + 6, text=lab if bw > 40 else lab[:3], anchor="n",
                               fill=C_MUTED, font=("Segoe UI", 8))

        def sec(cv, x0, y0, x1, y1):
            if not sect:
                return cv.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="No sector data", fill=C_MUTED)
            hi = max(s[1] for s in sect) * 1.25
            worst = max(s[1] for s in sect)
            bh = (y1 - y0) / len(sect)
            for i, (name, v, n) in enumerate(sect):
                ya, yb = y0 + i * bh + bh * 0.2, y0 + (i + 1) * bh - bh * 0.2
                xe = x0 + v / hi * (x1 - x0)
                cv.create_rectangle(x0, ya, xe, yb, fill=C_RED if v == worst else C_BLUE, outline="")
                cv.create_text(x0 - 6, (ya + yb) / 2, text=name, anchor="e", fill=C_MUTED,
                               font=("Segoe UI", 9, "bold"))
                cv.create_text(xe + 6, (ya + yb) / 2, text=f"+{v:.3f} s  ({n} races)", anchor="w",
                               fill=C_TEXT, font=("Segoe UI", 9))

        self.ch_pos.draw(pos)
        self.ch_pace.draw(pc)
        self.ch_month.draw(mon)
        self.ch_sect.draw(sec)

    def _on_tab(self):
        if self.nb.index("current") == 4:
            self._load_storage()

    # ------------------------------------------------------------------ storage
    def _load_storage(self):
        if getattr(self, "_st_loading", False):
            return
        self._st_loading = True
        self.st_total.configure(text="Measuring folders…")
        box = {}

        def work():
            try:
                box["usage"] = lmu_stats.usage()
                box["cands"] = lmu_stats.cleanup_candidates()
            except Exception as e:                       # noqa: BLE001
                box["err"] = str(e)

        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                self.root.after(150, poll)
                return
            self._st_loading = False
            if "err" in box:
                self.st_total.configure(text="Failed: " + box["err"])
                return
            self._fill_storage(box["usage"], box["cands"])

        self.root.after(150, poll)

    def _fill_storage(self, usage, cands):
        tv = self.t_usage.tv
        tv.delete(*tv.get_children())
        self.usage_dirs = {}
        parts = []
        for li, (loc, folder, items) in enumerate(usage):
            tot = sum(b for _, _, b, _ in items)
            parts.append(f"{loc}: {fmt_bytes(tot)}")
            pid = f"L{li}"
            tv.insert("", "end", iid=pid, text=f" {loc}  —  {folder}", open=True, tags=("group",),
                      values=(sum(n for _, n, _, _ in items), fmt_bytes(tot), ""))
            self.usage_dirs[pid] = folder
            for ii, (lab, n, b, d) in enumerate(items):
                iid = f"{pid}_{ii}"
                bar = "█" * max(0, round(24 * b / tot)) if tot else ""
                tv.insert(pid, "end", iid=iid, text=f"   {lab}",
                          values=(n, fmt_bytes(b) if n else "—", f"{bar} {100 * b / tot:.0f}%" if tot else ""),
                          tags=() if n else ("muted",))
                self.usage_dirs[iid] = d
        self.st_total.configure(text="   ·   ".join(parts))
        self.cands = cands
        for key, (cnt, btn) in self.clean_rows.items():
            c = cands.get(key) or []
            cnt.configure(text=f"{len(c)} files · {fmt_bytes(sum(x['size'] for x in c))}" if c else "nothing")
            btn.configure(state="normal" if c else "disabled")

    def _open_usage(self, _e=None):
        sel = self.t_usage.tv.selection()
        d = self.usage_dirs.get(sel[0]) if sel else None
        if d and os.path.isdir(d):
            os.startfile(d)                              # noqa: S606 - opening a folder

    def _review(self, key, title):
        items = self.cands.get(key) or []
        if not items:
            return
        w = tk.Toplevel(self.root)
        w.title(title)
        w.configure(background=C_BG)
        w.geometry("880x560")
        w.transient(self.root)
        fr = ttk.Frame(w, padding=12)
        fr.pack(fill="both", expand=True)
        ttk.Label(fr, text=f"{title}: select what to move to the Recycle Bin "
                           "(all selected; Ctrl/Shift-click to change).",
                  wraplength=840).pack(anchor="w")
        t = Table(fr, [("name", "File / session", 520, "w"), ("date", "Date", 130, "center"),
                       ("size", "Size", 90, "center"), ("why", "Note", 120, "w")], height=16)
        bot = ttk.Frame(fr)
        bot.pack(side="bottom", fill="x")
        t.pack(fill="both", expand=True, pady=(8, 8))
        t.fill([(str(i), (c["label"], time.strftime("%Y-%m-%d %H:%M", time.localtime(c["when"])),
                          fmt_bytes(c["size"]), c.get("why", "")), []) for i, c in enumerate(items)])
        t.tv.selection_set(t.tv.get_children())
        total = ttk.Label(bot, text="")
        total.pack(side="left")

        def chosen():
            return [items[int(i)] for i in t.tv.selection()]

        def upd(_e=None):
            c = chosen()
            total.configure(text=f"Selected: {len(c)} files · {fmt_bytes(sum(x['size'] for x in c))}")

        t.tv.bind("<<TreeviewSelect>>", upd, add="+")
        upd()

        def go():
            c = chosen()
            if not c:
                return
            size = sum(x["size"] for x in c)
            extra = ("\n\nThe analyses stay; these sessions can no longer be re-analysed, and track "
                     "analysis / co-pilot / fuel / handling will not use their laps."
                     if key == "app_analyzed" else "")
            if not messagebox.askyesno(
                    "Move to Recycle Bin",
                    f"Move {len(c)} files ({fmt_bytes(size)}) to the Recycle Bin?{extra}\n\n"
                    "You can restore them from the Recycle Bin until it is emptied.", parent=w):
                return
            paths = []
            for x in c:
                paths.append(x["path"])
                paths.extend(x.get("extra") or [])
            w.configure(cursor="watch")
            w.update()
            done, errors = lmu_stats.to_recycle_bin(paths)
            w.configure(cursor="")
            self.app.log(f"stats cleanup ({key}): {done} files to Recycle Bin, {len(errors)} failed")
            if errors:
                messagebox.showwarning("Recycle Bin", f"Moved {done}; {len(errors)} failed:\n" +
                                       "\n".join(f"{p.name}: {e}" for p, e in errors[:8]), parent=w)
            w.destroy()
            if key == "app_analyzed":
                self.app.refresh_library()
            self._load_storage()

        ttk.Button(bot, text="Move to Recycle Bin", style="Accent.TButton", command=go).pack(side="right")
        ttk.Button(bot, text="Cancel", command=w.destroy).pack(side="right", padx=(0, 8))

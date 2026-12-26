"""Zakladka "Progress" dla wiersza Tor -> Klasa: jak Ci naprawde idzie i co jeszcze poprawic.

Liczby z plikow wynikow gry (lmu_progress / lmu_stats): PB, idealne okrazenie z najlepszych
sektorow, trend najlepszego czasu, roznica do najszybszych w klasie, rownosc okrazen.
Zakrety do poprawy z telemetrii: analiza toru dla tej klasy (lmu_coach.plan).
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk

import lmu_coach
import lmu_progress
import lmu_stats
import lmu_theme as T
from lmu_view import Analysis

KIND_COL = {"practice": T.ACCENT, "quali": T.PURPLE, "race": T.ORANGE}
KIND_TAG = {"practice": "P", "quali": "Q", "race": "R", "warmup": "W"}


def lap(t):
    if not t:
        return "—"
    m = int(t // 60)
    return f"{m}:{t - m * 60:06.3f}"


class ProgressTab:
    def __init__(self, app, nb):
        self.app = app
        self.f = ttk.Frame(nb, padding=(8, 6, 8, 8))
        nb.add(self.f, text="  Progress  ")
        self.data = None            # lmu_stats.load()
        self.loading = False
        self.info = None

        self.head = tk.Label(self.f, background=T.BG, foreground=T.MUTED, anchor="w",
                             font=(T.FONT, 10), justify="left")
        self.head.pack(fill="x")
        tiles = ttk.Frame(self.f)
        tiles.pack(fill="x", pady=(6, 0))
        self.tiles = {}
        for i, (key, label) in enumerate((("pb", "Personal best"), ("ideal", "Ideal lap (best sectors)"),
                                          ("recent", f"Avg best, last {lmu_progress.RECENT}"),
                                          ("gap", "Gap to class fastest"),
                                          ("stdev", "Consistency (σ)"), ("record", "Class best seen"))):
            c = ttk.Frame(tiles, style="Card.TFrame", padding=(12, 8))
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            tiles.columnconfigure(i, weight=1)
            v = tk.Label(c, text="—", background=T.CARD, foreground=T.TEXT,
                         font=(T.HEAD, 19, "bold"), anchor="w")
            v.pack(anchor="w")
            sub = tk.Label(c, text="", background=T.CARD, foreground=T.MUTED, font=(T.FONT, 8),
                           anchor="w")
            sub.pack(anchor="w")
            tk.Label(c, text=label.upper(), background=T.CARD, foreground=T.AXIS,
                     font=(T.HEAD, 8)).pack(anchor="w", pady=(2, 0))
            self.tiles[key] = (v, sub)

        chart_card = ttk.Frame(self.f, style="Card.TFrame", padding=(10, 8))
        chart_card.pack(fill="x", pady=(8, 0))
        self.cv = tk.Canvas(chart_card, background=T.CARD, highlightthickness=0, height=185)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda e: self._draw())
        self.cv.bind("<Motion>", self._hover)
        self.cv.bind("<Leave>", lambda e: self.cv.delete("hover"))

        low = ttk.PanedWindow(self.f, orient="horizontal")
        low.pack(fill="both", expand=True, pady=(8, 0))
        left = ttk.Frame(low, style="Card.TFrame", padding=(12, 10))
        right = ttk.Frame(low, style="Card.TFrame", padding=(10, 8))
        low.add(left, weight=3)
        low.add(right, weight=2)

        top = tk.Frame(left, background=T.CARD)
        top.pack(fill="x")
        tk.Label(top, text="WHAT TO IMPROVE", background=T.CARD, foreground=T.TEXT,
                 font=(T.HEAD, 12, "bold")).pack(side="left")
        self.btn_an = ttk.Button(top, text="Generate class analysis", style="Accent.TButton",
                                 command=self.app.analyze_current)
        self.txt = tk.Text(left, wrap="word", background=T.CARD, foreground=T.TEXT,
                           relief="flat", borderwidth=0, highlightthickness=0, padx=2, pady=6,
                           font=(T.FONT, 10), cursor="arrow")
        self.txt.pack(fill="both", expand=True, pady=(4, 0))
        X = self.txt
        X.tag_configure("h", font=(T.HEAD, 11, "bold"), foreground=T.MUTED, spacing1=10, spacing3=4)
        X.tag_configure("bul", lmargin1=4, lmargin2=18, spacing3=6)
        X.tag_configure("corner", font=(T.HEAD, 12, "bold"), spacing1=8)
        X.tag_configure("loss", font=(T.HEAD, 12, "bold"), foreground=T.LOSS)
        X.tag_configure("why", lmargin1=18, lmargin2=18)
        X.tag_configure("tip", lmargin1=18, lmargin2=18, foreground=T.ACCENT, spacing3=4)
        X.tag_configure("muted", foreground=T.MUTED)

        tk.Label(right, text="SECTORS", background=T.CARD, foreground=T.TEXT,
                 font=(T.HEAD, 12, "bold")).pack(anchor="w")
        self.sec = ttk.Treeview(right, columns=("mine", "ideal", "gap"), show="tree headings",
                                height=3, selectmode="none")
        for c, t, w in (("#0", "", 50), ("mine", "Your best", 90), ("ideal", "Class best seen", 110),
                        ("gap", "Avg gap (last 10)", 120)):
            self.sec.heading(c, text=t)
            self.sec.column(c, width=w, anchor="center" if c != "#0" else "w", stretch=c != "#0")
        self.sec.pack(fill="x", pady=(4, 10))
        tk.Label(right, text="SESSIONS", background=T.CARD, foreground=T.TEXT,
                 font=(T.HEAD, 12, "bold")).pack(anchor="w")
        box = ttk.Frame(right, style="White.TFrame")
        box.pack(fill="both", expand=True, pady=(4, 0))
        cols = (("date", "Date", 96), ("kind", "", 26), ("best", "Best", 70), ("ref", "Class best", 76),
                ("gap", "Gap", 56), ("sd", "σ", 44), ("laps", "Laps", 40))
        self.ses = ttk.Treeview(box, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for c, t, w in cols:
            self.ses.heading(c, text=t)
            self.ses.column(c, width=w, anchor="center", stretch=c == "date")
        self.ses.tag_configure("pb", foreground=T.GREEN)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.ses.yview)
        self.ses.configure(yscrollcommand=sb.set)
        self.ses.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.rows, self.sum = [], {}

    # ------------------------------------------------------------ dane
    def show(self, info):
        self.info = info
        if self.data is None:
            self._load()
            self.head.configure(text="Reading the game's result files…")
            return
        self._render()

    def _load(self):
        if self.loading:
            return
        self.loading = True
        box = {}

        def work():
            try:
                box["d"] = lmu_stats.load(None)
            except Exception as e:          # noqa: BLE001 - shown to the user
                box["e"] = str(e)

        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                self.f.after(200, poll)
                return
            self.loading = False
            self.data = box.get("d") or {"sessions": []}
            if "e" in box:
                self.head.configure(text=f"Could not read the result files: {box['e']}")
            if self.info:
                self._render()
        poll()

    def _render(self):
        info = self.info
        if not info or not info.get("cls"):
            return
        track, cls = info["track"], info["cls"]
        self.rows = lmu_progress.session_rows(self.data.get("sessions") or [], track, cls)
        s = self.sum = lmu_progress.summary(self.rows)
        if not self.rows:
            self.head.configure(text=f"{track} · {cls}: no sessions in the game's result files "
                                     f"(they are in UserData/Log/Results).")
        else:
            self.head.configure(text=f"{track}  ·  {cls}   —   {s['sessions']} sessions "
                                     f"({s['races']} races), {s['laps']} laps, from the game's "
                                     f"result files")
        self._tiles(s)
        self._fill_sectors(s)
        self._fill_sessions()
        self._fill_advice(s)
        self._draw()

    def _tiles(self, s):
        def put(k, v, sub="", col=T.TEXT):
            self.tiles[k][0].configure(text=v, foreground=col)
            self.tiles[k][1].configure(text=sub)
        if not s:
            for k in self.tiles:
                put(k, "—")
            return
        put("pb", lap(s["pb"]), f"{s['pb_date']} · {s['pb_kind']}")
        put("ideal", lap(s["ideal"]),
            f"{s['potential']:.3f} s left in your best lap" if s.get("potential") else "")
        if s.get("early_best"):
            d = s["recent_best"] - s["early_best"]
            put("recent", lap(s["recent_best"]), f"{d:+.3f} s vs first {lmu_progress.RECENT} sessions",
                T.GAIN if d < 0 else T.TEXT)
        else:
            put("recent", lap(s["recent_best"]))
        if s.get("gap_recent") is not None:
            sub = (f"was {s['gap_early']:.2f}% at the start" if s.get("gap_early") is not None
                   else "recent sessions")
            better = s.get("gap_early") is not None and s["gap_recent"] < s["gap_early"]
            put("gap", f"+{s['gap_recent']:.2f}%", sub, T.GAIN if better else T.TEXT)
        else:
            put("gap", "—", f"needs ≥{lmu_progress.MIN_FIELD} cars in class")
        if s.get("stdev_recent") is not None:
            put("stdev", f"{s['stdev_recent']:.2f} s", "clean laps within 3% of best",
                T.WARN if s["stdev_recent"] > 0.4 else T.TEXT)
        else:
            put("stdev", "—")
        put("record", lap(s.get("class_record")), (s.get("class_record_by") or "").split("#")[0])

    def _fill_sectors(self, s):
        self.sec.delete(*self.sec.get_children())
        if not s:
            return
        for i in range(3):
            best_ref = min((r["ref_s"][i] for r in self.rows if r["ref_s"][i]), default=None)
            g = (s.get("sector_gap") or [None] * 3)[i]
            self.sec.insert("", "end", text=f" S{i + 1}", values=(
                f"{s['ideal_s'][i]:.3f}" if s["ideal_s"][i] else "—",
                f"{best_ref:.3f}" if best_ref else "—",
                f"+{g:.3f} s" if g is not None else "—"))

    def _fill_sessions(self):
        self.ses.delete(*self.ses.get_children())
        best = float("inf")
        pbs = set()                      # sesje, w ktorych padl nowy rekord
        for i, r in enumerate(self.rows):
            if r["best"] < best:
                best = r["best"]
                pbs.add(i)
        for i in range(len(self.rows) - 1, -1, -1):
            r = self.rows[i]
            self.ses.insert("", "end", iid=str(i), tags=("pb",) if i in pbs else (), values=(
                r["date"][:16].replace("-", "."), KIND_TAG.get(r["kind"], "?"), lap(r["best"]),
                lap(r["ref_best"]) if r["ref_best"] else "", f"+{r['gap_pct']:.2f}%"
                if r["gap_pct"] is not None else "", f"{r['stdev']:.2f}" if r["stdev"] else "",
                r["laps"]))

    def _fill_advice(self, s):
        X = self.txt
        X.configure(state="normal")
        X.delete("1.0", "end")
        info = self.info
        self.btn_an.pack_forget()
        plan, me = self._plan(info)
        X.insert("end", "CORNERS (TELEMETRY)\n", "h")
        if plan is None and self.app.busy and self.app.busy_iid == self.app.current:
            X.insert("end", "Analyzing the telemetry of your sessions in this class (usually under a "
                            "minute) - the corners where you lose time will appear here.\n", "muted")
        elif plan is None:
            X.insert("end", "No telemetry analysis for this class yet. Generate it to see which "
                            "corners cost you the most and why.\n", "muted")
            self.btn_an.pack(side="right")
        elif not plan:
            X.insert("end", "No corner where you lose time to the fastest in your class - "
                            "or no rival faster than you in the recordings.\n", "muted")
        else:
            for c in plan[:5]:
                X.insert("end", f"{c['name']}   ", "corner")
                X.insert("end", f"−{c['loss']:.2f} s", "loss")
                X.insert("end", f"   vs {lmu_coach.short(c['rival'], 20)}\n", "muted")
                for score, text, tip in c["reasons"][:2]:
                    X.insert("end", text + "\n", "why")
                    X.insert("end", "→ " + tip + "\n", "tip")
        tips = lmu_progress.advice(s)
        if tips:
            X.insert("end", "FROM YOUR TIMES\n", "h")
            for t in tips:
                X.insert("end", "•  " + t + "\n", "bul")
        X.configure(state="disabled")

    def _plan(self, info):
        """Lista zakretow z analizy toru dla tej klasy albo None, gdy jej nie ma."""
        if not info or not info.get("summary"):
            return None, None
        try:
            a = Analysis.load(info["outdir"])
        except Exception:
            return None, None
        pl = info["summary"].get("player") or self.app.player_var.get()
        me = next((n for n in a.drivers if lmu_stats.base_name(n) == lmu_stats.base_name(pl)), None)
        if not me:
            return [], None
        return [c for c in lmu_coach.plan(a, me) if c["loss"] > 0.03], me

    # ------------------------------------------------------------ wykres
    def _draw(self):
        cv = self.cv
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        rows = self.rows
        if w < 80 or h < 60:
            return
        cv.create_text(8, 4, anchor="nw", text="BEST LAP PER SESSION", fill=T.TEXT,
                       font=(T.HEAD, 11, "bold"))
        lx = 190
        for k, t in (("practice", "practice"), ("quali", "quali"), ("race", "race")):
            cv.create_oval(lx, 9, lx + 8, 17, fill=KIND_COL[k], outline="")
            cv.create_text(lx + 12, 13, anchor="w", text=t, fill=T.MUTED, font=(T.FONT, 8))
            lx += 70
        cv.create_line(lx, 13, lx + 16, 13, fill=T.GREEN, width=2)
        cv.create_text(lx + 20, 13, anchor="w", text="personal best", fill=T.MUTED, font=(T.FONT, 8))
        lx += 100
        cv.create_line(lx, 13, lx + 16, 13, fill=T.AXIS, dash=(2, 2))
        cv.create_text(lx + 20, 13, anchor="w", text="fastest in class (session)", fill=T.MUTED,
                       font=(T.FONT, 8))
        if not rows:
            cv.create_text(w / 2, h / 2, text="No sessions.", fill=T.MUTED, font=(T.FONT, 11))
            return
        ML, MR, MT, MB = 64, 14, 30, 24
        vals = sorted(r["best"] for r in rows)
        refs = [r["ref_best"] for r in rows if r["ref_best"]]
        lo = min(vals[0], min(refs) if refs else vals[0]) - 0.2
        hi = vals[min(len(vals) - 1, int(len(vals) * 0.85))] + 0.3   # odstajace (mokro, kraksy) przyciete
        if hi - lo < 1:
            hi = lo + 1
        n = len(rows)
        X = lambda i: ML + (w - ML - MR) * (i + 0.5) / n
        Y = lambda v: MT + (h - MT - MB) * (1 - (min(max(v, lo), hi) - lo) / (hi - lo))
        nt = max(2, int((h - MT - MB) // 28))          # etykiety osi co >= 28 px
        step = 0.1
        while (hi - lo) / step > nt:
            step = {0.1: 0.25, 0.25: 0.5, 0.5: 1.0}.get(step, step * 2)
        v = (int(lo / step) + 1) * step
        while v < hi:
            y = Y(v)
            cv.create_line(ML, y, w - MR, y, fill=T.GRID)
            cv.create_text(ML - 6, y, anchor="e", text=lap(v), fill=T.AXIS, font=(T.FONT, 8))
            v += step
        # daty pod osia (kilka)
        k = max(1, n // 8)
        for i in range(0, n, k):
            cv.create_text(X(i), h - MB + 6, anchor="n", text=rows[i]["date"][5:10].replace("-", "."),
                           fill=T.AXIS, font=(T.FONT, 8))
        # najlepszy w klasie w sesji
        for i, r in enumerate(rows):
            if r["ref_best"]:
                y = Y(r["ref_best"])
                cv.create_line(X(i) - 6, y, X(i) + 6, y, fill=T.AXIS, width=2)
        # PB (schodki)
        pts, best = [], float("inf")
        for i, r in enumerate(rows):
            best = min(best, r["best"])
            pts += [X(i) - (w - ML - MR) / n / 2, Y(best), X(i) + (w - ML - MR) / n / 2, Y(best)]
        if len(pts) >= 4:
            cv.create_line(*pts, fill=T.GREEN, width=2)
        self._pts = []
        for i, r in enumerate(rows):
            x, y = X(i), Y(r["best"])
            col = KIND_COL.get(r["kind"], T.MUTED)
            clipped = r["best"] > hi
            cv.create_oval(x - 4, y - 4, x + 4, y + 4, fill=col if not clipped else T.CARD,
                           outline=col, width=1.5)
            self._pts.append((x, y, i))

    def _hover(self, e):
        cv = self.cv
        cv.delete("hover")
        pts = getattr(self, "_pts", [])
        if not pts:
            return
        x, y, i = min(pts, key=lambda p: abs(p[0] - e.x))
        if abs(x - e.x) > 20:
            return
        r = self.rows[i]
        txt = f"{r['date'][:16]}  ·  {r['kind']}  ·  {lap(r['best'])}"
        if r["ref_best"]:
            txt += f"  ·  class best {lap(r['ref_best'])} ({r['ref_by'].split('#')[0]})"
            if r["gap_pct"] is not None:
                txt += f"  +{r['gap_pct']:.2f}%"
        cv.create_line(x, 26, x, cv.winfo_height() - 24, fill=T.AXIS, dash=(2, 3), tags="hover")
        tid = cv.create_text(min(max(x, 160), cv.winfo_width() - 160), 30, anchor="n", text=txt,
                             fill=T.TEXT, font=(T.FONT, 9, "bold"), tags="hover")
        b = cv.bbox(tid)
        rid = cv.create_rectangle(b[0] - 6, b[1] - 3, b[2] + 6, b[3] + 3, fill=T.RAISED,
                                  outline=T.LINE, tags="hover")
        cv.tag_raise(tid, rid)

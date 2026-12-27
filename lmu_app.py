"""LMU Telemetry — lokalna aplikacja offline, wszystko w jednym oknie.

  * pasek nagrywania (gora)  — start/stop (F9), licznik, stan na zywo, auto-analiza po stopie,
  * biblioteka (lewa strona) — tory i ich sesje; wiersz toru = analiza ze wszystkich sesji,
  * podglad (prawa strona)   — wyniki, wykresy predkosc/gaz/hamulec + mapa toru,
                               strefy hamowania i brief AI — bez otwierania przegladarki.

Ustawienia (kierowca, filtr, opcje) sa zapamietywane w lmu_app_settings.json.

Uruchomienie: START_LMU_TELEMETRY.cmd albo pythonw lmu_app.py
"""

from __future__ import annotations

import json
import math
import os
import queue
import re
import statistics
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import lmu_classes
import lmu_gamerec
import lmu_coach
import copilot_ui
import lmu_chart
import brakeassist_ui
import lmu_stats_ui
import lmu_results
import lmu_briefing_ui
import lmu_engineer
import lmu_fuel
import lmu_handling
import lmu_i18n
import lmu_laps
import lmu_laps_ui
import lmu_nav
import lmu_paths
import lmu_replay
import lmu_setup
import lmu_strategy_ui
import setup_engineer_ui
import progress_ui
import track_analysis
import lmu_theme
import lmu_update_ui
import lmu_version
import lmu_vr_ui
import lmu_work
from lmu_view import FONT as FONT_UI, Analysis, ChartView, Legend, MapView

BASE = lmu_paths.DATA          # nagrania, analizy i ustawienia
RECORDS = BASE / "records"
ANALYSIS = BASE / "analysis"
TINYPEDAL = BASE / "tinypedal_laps"
MOTEC = BASE / "motec"
STOP_FILE = RECORDS / ".stop"
SETTINGS = BASE / "lmu_app_settings.json"
MIN_RECORD_BYTES = 200_000
SESSION_NAMES = {
    0: "testday", 1: "practice", 2: "practice", 3: "practice", 4: "practice",
    5: "quali", 6: "quali", 7: "quali", 8: "quali", 9: "warmup",
    10: "race", 11: "race", 12: "race", 13: "race",
}
FILTERS = [
    ("faster or faster sector", "faster_or_sector"),
    ("faster only", "faster"),
    ("everyone", "all"),
]
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
# analizy i eksporty licza w tle: gra ma pierwszenstwo do procesora
BACKGROUND = NO_WINDOW | (subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0)
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8")

# record.py status line: "[REC] track | session | cars=N | best=97.707 (driver) | 123 rows | 1.2 MB"
REC_STATUS_RE = re.compile(
    r"\[REC\] (?P<track>.+?) \| (?P<session>.+?) \| cars=(?P<cars>\d+) \| "
    r"best=(?P<best>\S+)(?: \((?P<who>.*?)\))? \| (?P<rows>\d+) rows \| "
    r"(?P<mb>[\d.]+) MB")

tone = lmu_theme.tone
C_BG = lmu_theme.BG
C_CARD = lmu_theme.CARD
C_TEXT = lmu_theme.TEXT
C_MUTED = lmu_theme.MUTED
C_LINE = lmu_theme.LINE
C_ACCENT = lmu_theme.ACCENT
C_OK = lmu_theme.OK
C_WARN = lmu_theme.WARN
C_ERR = lmu_theme.ERR
C_REC = lmu_theme.RED
C_ME = lmu_theme.ME
C_GROUP = lmu_theme.GROUP
FONT = FONT_UI
RC_NO_LAPS = 3            # analyze.py: nagranie bez pelnego okrazenia (to nie blad)


_json_seen: dict = {}


def read_json(path: Path, known=None) -> dict:
    """Plik JSON ({} gdy go nie ma); niezmieniony od ostatniego razu nie jest czytany ponownie."""
    try:
        st = known or os.stat(path)
        stamp, key = (st.st_mtime_ns, st.st_size), str(path)
        hit = _json_seen.get(key)
        if hit is None or hit[0] != stamp:
            hit = _json_seen[key] = stamp, json.loads(path.read_text(encoding="utf-8"))
        return hit[1]
    except Exception:
        return {}


def fmt_lap(t):
    if not t:
        return "—"
    m = int(t // 60)
    return f"{m}:{t - m * 60:06.3f}"


def fmt_gap(g):
    if g is None:
        return ""
    return "—" if abs(g) < 1e-6 else f"+{g:.3f}"


def fmt_m(v):
    return "" if v is None else f"{v:+.0f} m"


def fmt_dur(sec):
    sec = int(sec)
    return f"{sec // 3600:d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def same_driver(a, b):
    if not a or not b:
        return False
    a, b = a.lower().split("#")[0].strip(), b.lower().split("#")[0].strip()
    return a == b or a in b or b in a


def track_slug(track):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", track).strip("_")[:80] or "track"


def short_name(n, k=22):
    n = (n or "").split("#")[0]
    return n if len(n) <= k else n[:k - 1] + "…"


class _MenuEntry:
    """Pozycja menu udajaca przycisk (configure(state=...))."""

    def __init__(self, menu, index):
        self.menu, self.index = menu, index

    def configure(self, **kw):
        if "state" in kw:
            self.menu.entryconfigure(self.index, state=kw["state"])


class LmuApp:
    def __init__(self, root: tk.Tk):
        lmu_i18n.install()
        self.root = root
        self.engineer = lmu_engineer.Engineer()
        self.voice = lmu_engineer.Voice()
        self.copilot = None
        self.assist = None
        self.vr_win = None
        self.vr = lmu_vr_ui.VrWindow(self)
        self.root.title("LMU Telemetry")
        self.scale = k = lmu_theme.scale(self.root)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(round(1440 * k), sw)}x{min(round(900 * k), sh)}")
        self.root.minsize(min(round(1100 * k), sw), min(round(700 * k), sh - 80))
        lmu_theme.title_bar(self.root)
        self.voice.want = lmu_i18n.LANG
        self.q: queue.Queue = queue.Queue()
        self.sessions = {}        # stem -> info
        self.tracks = {}          # track -> info
        self.current = None       # iid w bibliotece
        self.view = None          # Analysis albo None
        self.view_sel = {}        # outdir -> lista zaznaczonych kierowcow
        self.compare = {}         # outdir -> (porownywany, wzgledem kogo)
        self.rec_proc = None
        self.rec_started = None
        self.rec_error = None
        self.last_saved = None
        self.fullscreen = False
        self.busy = None          # opis trwajacej operacji albo None
        self.busy_iid = None      # wiersz listy, dla ktorego trwa analiza toru / klasy
        self._cls_auto = set()    # klasy, dla ktorych analiza ruszyla sama (raz na uruchomienie)
        self.batch = []           # kolejka "analizuj nowe"
        self.batch_running = set()  # sesje analizowane teraz rownolegle
        self.batch_stats = [0, 0]   # [gotowe, bledy]
        self.track_auto = False     # analiza klasy zaczeta sama, nie przyciskiem
        self.settings = read_json(SETTINGS)
        RECORDS.mkdir(exist_ok=True)
        ANALYSIS.mkdir(exist_ok=True)
        self.race_brief = lmu_briefing_ui.BriefingWindow(self)
        self._style()
        self._build()
        self._bind_keys()
        self.log(f"version {lmu_version.FULL}  ·  {lmu_paths.CODE}")
        self.refresh_library(select=self.settings.get("selected"))
        self._reopen(self.settings.get("reopen"))
        self.updates = lmu_update_ui.Updates(self, self.header, self.foot)
        self.root.after(100, self._poll_queue)
        # indeks zapisanych setupow (1000+ plikow) budujemy w tle, zeby zakladka Setup byla od razu
        threading.Thread(target=self._setup_library, daemon=True).start()
        self.root.after(1000, self._tick)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    @staticmethod
    def _setup_library():
        try:
            lmu_setup.preload(lmu_work.call("lmu_setup", "library"))
        except Exception:
            pass                        # zakladka Setup wczyta pliki sama

    def restart_with(self, key, value):
        """Zmiana motywu albo jezyka: zapisuje wybor i otwiera okno od nowa w tym samym miejscu."""
        if self._recording() or self.busy:
            messagebox.showinfo("Theme and language", (
                "Stop the recording first: this change restarts the window." if self._recording() else
                "Wait for the current task to finish: this change restarts the window."))
            return
        self.settings[key] = value
        if not self.remember_place():
            return
        try:
            subprocess.Popen([sys.executable, str(lmu_paths.CODE / "lmu_app.py"), *sys.argv[1:]], cwd=str(BASE))
        except OSError as e:
            self.log(f"ERROR: {e}")
            return
        self.voice.stop()
        self.race_brief.close()
        self.vr.stop()
        lmu_work.stop()
        self.root.destroy()

    def remember_place(self):
        """Po ponownym uruchomieniu okno otworzy sie w tym samym miejscu."""
        self.settings["reopen"] = {"page": self.vnb.index("current"), "state": self.root.state(),
                                   "geometry": self.root.geometry(), "vr": self.vr.running()}
        return self.save_settings()

    def _reopen(self, was):
        """Miejsce okna i zakladka sprzed zmiany motywu lub jezyka."""
        self.settings.pop("reopen", None)
        if not isinstance(was, dict):
            return
        try:
            self.root.geometry(was["geometry"])
            if was["state"] == "zoomed":
                self.root.state("zoomed")
            self.vnb.select(was["page"])
            if was.get("vr"):
                self.vr.start()
        except (KeyError, tk.TclError):
            pass

    def _opt(self, key, default, allowed):
        """Saved option, or the default when it is not one of the current choices."""
        v = self.settings.get(key, default)
        return v if v in allowed else default

    # ================================================================ wyglad
    def _style(self):
        lmu_theme.apply(self.root, FONT)

    def show_version(self):
        messagebox.showinfo("Version", f"Version: {lmu_version.VERSION}\nBuild: {lmu_version.BUILD}\n\n"
                                       f"Program folder:\n{lmu_paths.CODE}\n\nRecordings:\n{RECORDS}")

    def _card(self, parent, padding=12):
        return ttk.Frame(parent, style="Card.TFrame", padding=padding)

    def _build(self):
        # --- naglowek
        header = self.header = tk.Frame(self.root, background=C_BG)
        header.pack(fill="x")
        logo = tk.Canvas(header, width=22, height=22, background=C_BG, highlightthickness=0)
        logo.create_polygon(4, 20, 11, 2, 18, 2, 11, 20, fill=C_ACCENT, outline="")
        logo.create_polygon(13, 20, 17, 10, 21, 10, 17, 20, fill=lmu_theme.RED, outline="")
        logo.pack(side="left", padx=(16, 8), pady=(10, 4))
        tk.Label(header, text="LMU TELEMETRY", background=C_BG, foreground=C_TEXT,
                 font=(lmu_theme.HEAD, 17, "bold")).pack(side="left", pady=(10, 4))
        ttk.Button(header, text=f"v{lmu_version.FULL}", style="Link.TButton", command=self.show_version).pack(
            side="left", padx=(8, 0), pady=(12, 4))
        self.main_page = tk.IntVar(value=0)         # Sessions | Stats: strony main_nb
        for i, text in enumerate(("Sessions", "Stats")):
            ttk.Radiobutton(header, text=text, value=i, variable=self.main_page, style="Group.TRadiobutton",
                            command=lambda i=i: self.main_nb.select(i)).pack(
                side="left", padx=(22 if i == 0 else 0, 0), pady=(10, 4))
        self.pill = ttk.Label(header, text="● READY", style="PillOk.TLabel")
        self.pill.pack(side="right", padx=16, pady=(10, 4))
        dark = lmu_theme.IS_DARK
        for text, key, value in (("Light theme" if dark else "Dark theme", "theme", "light" if dark else "dark"),
                                 ("English", "lang", "en") if lmu_i18n.LANG == "pl" else ("Polski", "lang", "pl")):
            ttk.Button(header, text=text, style="Link.TButton",
                       command=lambda k=key, v=value: self.restart_with(k, v)).pack(
                side="right", padx=(0, 8), pady=(10, 4))
        self.header_line = tk.Frame(self.root, height=0, background=C_BG)
        self.header_line.pack(fill="x")

        # --- stopka (status + log)
        foot = self.foot = ttk.Frame(self.root, padding=(14, 3, 14, 5))
        foot.pack(side="bottom", fill="x")
        self.status = ttk.Label(foot, text="Ready.", style="Muted.TLabel")
        self.status.pack(side="left")
        self.btn_log = ttk.Button(foot, text="Show log ▾", style="Link.TButton",
                                  command=self.toggle_log)
        self.btn_log.pack(side="right")
        ttk.Label(foot, text="F9 record · F5 refresh · Ctrl+L log",
                  style="Muted.TLabel").pack(side="right", padx=(0, 14))
        self.progress = ttk.Progressbar(foot, mode="indeterminate", length=150)

        self.logf = ttk.Frame(self.root, padding=(14, 0, 14, 0))
        self.log_text = tk.Text(self.logf, height=5, wrap="word", font=(lmu_theme.MONO, 9),
                                background=C_CARD, foreground=C_TEXT, relief="flat",
                                borderwidth=0, highlightthickness=0, padx=8, pady=6)
        lsb = ttk.Scrollbar(self.logf, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=lsb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")
        self.log_text.tag_configure("err", foreground=C_ERR)
        self.log_text.tag_configure("ok", foreground=C_OK)
        self.log_text.configure(state="disabled")
        self.log_visible = False
        if self.settings.get("log_visible"):
            self.toggle_log(save=False)

        # --- pasek nagrywania
        recwrap = self.recwrap = ttk.Frame(self.root, padding=(14, 6, 14, 0))
        recwrap.pack(fill="x")
        self._build_rec_bar(recwrap)

        # --- biblioteka | podglad
        # --- zakladki glowne: sesje | statystyki
        self.main_nb = ttk.Notebook(self.root, style="Full.TNotebook")
        self.main_nb.pack(fill="both", expand=True, padx=14, pady=(6, 4))
        body = self.body = ttk.PanedWindow(self.main_nb, orient="horizontal")
        self.main_nb.add(body, text="  Sessions  ")
        self.stats = lmu_stats_ui.StatsTab(self.main_nb, self)
        self.main_nb.add(self.stats.f, text="  Stats  ")
        self.main_nb.bind("<<NotebookTabChanged>>", lambda e: self._on_main_tab())
        left = self.left_pane = ttk.Frame(body)
        right = ttk.Frame(body)
        body.add(left, weight=1)
        body.add(right, weight=3)
        self._build_library(left)
        self._build_viewer(right)
        self._sash = self.settings.get("sash")
        body.bind("<Map>", lambda e: self.root.after_idle(self._place_sash))
        body.bind("<ButtonRelease-1>", lambda e: self._keep_sash())
        self._fit_layout()

    def _place_sash(self):
        """Szerokosc biblioteki: ostatnio ustawiona albo taka, by miescily sie jej kolumny."""
        if self.fullscreen or len(self.body.panes()) < 2:
            return
        self.root.update_idletasks()
        w = self.body.winfo_width()
        want = self._sash if isinstance(self._sash, int) else round(430 * self.scale)
        self.body.sashpos(0, max(round(200 * self.scale), min(want, round(w * 0.31))))

    def _keep_sash(self):
        if not self.fullscreen and len(self.body.panes()) == 2:
            pos = self.body.sashpos(0)
            if pos != self._sash:
                self._sash = pos
                self.save_settings()

    def _fit_height(self, e):
        """Niskie okno: szczegoly sesji ustepuja miejsca wykresom i tabelom."""
        if e.widget is not self.root:
            return
        low = e.height < 780 * self.scale
        if low and self.v_sub.winfo_manager():
            self.v_sub.pack_forget()
        elif not low and not self.v_sub.winfo_manager():
            self.v_sub.pack(fill="x", before=self.acts)

    def _fit_layout(self):
        """Paski, opisy, tabele i zakladki dopasowane do szerokosci okna i skalowania Windows."""
        for bar in (self.acts, self.track_opts):
            lmu_theme.flow(bar)
        for page in map(self.root.nametowidget, self.vnb.tabs()):
            for w in page.winfo_children():         # opisy i paski narzedzi u gory zakladki
                if isinstance(w, (tk.Label, ttk.Label)):
                    lmu_theme.autowrap(w)
                elif isinstance(w, ttk.Frame) and w.pack_slaves() and all(
                        s.pack_info()["side"] != "top" and not s.pack_info()["expand"]
                        and not isinstance(s, (ttk.Treeview, ttk.Scrollbar)) for s in w.pack_slaves()):
                    if w.winfo_manager() == "pack" and w.pack_info()["fill"] == "x":
                        lmu_theme.flow(w)
        lmu_theme.flow(self.btn_batch.master)
        lmu_theme.autowrap(self.lib_count)
        lmu_theme.autowrap(self.fu_info)
        lmu_theme.autowrap(self.v_sub)
        for t in (self.lib, self.board, self.brk, self.cls_tree, self.su_tree, self.hd_tree, self.fu_tree):
            for c in ("#0", *t["columns"]):
                t.column(c, width=round(int(t.column(c, "width")) * self.scale))
            if t is not self.lib:
                lmu_theme.hscroll(t)
        for t in (self.eng.tree, self.eng.hist, self.prog_tab.sec, self.prog_tab.ses, *self.stats.trees()):
            for c in ("#0", *t["columns"]):
                t.column(c, width=round(int(t.column(c, "width")) * self.scale))
        lmu_theme.hscroll(self.eng.tree)

    def _on_main_tab(self):
        try:
            self.main_page.set(self.main_nb.index("current"))
            if self.main_page.get() == 1:
                self.stats.shown()
        except tk.TclError:
            pass

    # ================================================================ pasek nagrywania
    def _build_rec_bar(self, parent):
        card = self._card(parent, padding=(12, 8))
        card.pack(fill="x")
        card.columnconfigure(2, weight=1)
        self.btn_rec = ttk.Button(card, text="●  REC", style="Rec.TButton",
                                  command=self.toggle_recording)
        self.btn_rec.grid(row=0, column=0, rowspan=2, sticky="w")
        self.rec_timer = tk.Label(card, text="0:00:00", background=C_CARD, foreground=C_MUTED,
                                  font=(lmu_theme.HEAD, 20, "bold"))
        self.rec_timer.grid(row=0, column=1, rowspan=2, padx=(16, 16))
        self.rec_state = tk.Label(card, text="Not recording", background=C_CARD,
                                  foreground=C_TEXT, font=(FONT, 11, "bold"), anchor="w")
        self.rec_state.grid(row=0, column=2, sticky="w")
        self.rec_hint = tk.Label(card, background=C_CARD, foreground=C_MUTED, anchor="w",
                                 font=(FONT, 9), justify="left",
                                 text="Start LMU, get on track or play a replay and click "
                                      "Record. All cars are recorded.")
        self.rec_hint.grid(row=1, column=2, sticky="we")
        tools = ttk.Frame(card, style="White.TFrame")
        tools.grid(row=0, column=3, rowspan=2, sticky="e")
        self.auto_analyze_var = tk.BooleanVar(value=self.settings.get("auto_analyze", True))
        ttk.Checkbutton(tools, text="Auto-analyze", style="Card.TCheckbutton",
                        variable=self.auto_analyze_var, command=self.save_settings).pack(
            side="left", padx=(0, 14))
        self.voice_on = tk.BooleanVar(value=self.settings.get("voice_on", False))
        ttk.Checkbutton(tools, text="Voice engineer", style="Card.TCheckbutton",
                        variable=self.voice_on, command=self._toggle_voice).pack(side="left",
                                                                                 padx=(0, 14))
        self.hz_var = tk.StringVar(value=str(self.settings.get("hz", "30")))
        if self.hz_var.get() not in ("30", "60", "100"):
            self.hz_var.set("30")
        hz_lbl = tk.Label(tools, background=C_CARD, foreground=lmu_theme.AXIS,
                          font=(lmu_theme.HEAD, 10))
        hz_lbl.pack(side="left", padx=(0, 14))

        def hz_changed(*_):
            hz_lbl.configure(text=f"{self.hz_var.get()} HZ")
            self.save_settings()
        self.hz_var.trace_add("write", hz_changed)
        hz_lbl.configure(text=f"{self.hz_var.get()} HZ")

        # rzadziej uzywane narzedzia w jednym menu - pasek zostaje czysty
        m = self.tools_menu = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Brake co-pilot", command=self.open_copilot)
        m.add_command(label="Brake assist", command=self.open_assist)
        m.add_command(label="VR panels", command=self.vr.open)
        m.add_command(label="Race briefing", command=self.race_brief.open)
        m.add_separator()
        hz = tk.Menu(m, tearoff=0)
        for v in ("30", "60", "100"):
            hz.add_radiobutton(label=f"{v} Hz", value=v, variable=self.hz_var)
        m.add_cascade(label="Recording rate", menu=hz)
        m.add_command(label="Test connection", command=self.run_probe)
        self._probe_index = m.index("end")
        m.add_command(label="Recordings folder", command=lambda: self._open_path(RECORDS))
        self.btn_probe = _MenuEntry(m, self._probe_index)
        btn = ttk.Button(tools, text="Tools  ▾")
        btn.configure(command=lambda: m.tk_popup(btn.winfo_rootx(),
                                                 btn.winfo_rooty() + btn.winfo_height() + 2))
        btn.pack(side="left")
        lmu_theme.autowrap(self.rec_hint)

        def fit(e):
            """Przelaczniki obok opisu nagrania, a gdy sie nie mieszcza - w drugim wierszu."""
            used = self.btn_rec.winfo_reqwidth() + self.rec_timer.winfo_reqwidth() + tools.winfo_reqwidth() + 60
            if e.width - used < 240 * self.scale:
                tools.grid(row=2, column=0, columnspan=4, rowspan=1, sticky="w", pady=(8, 0))
            else:
                tools.grid(row=0, column=3, columnspan=1, rowspan=2, sticky="e", pady=0)
        card.bind("<Configure>", fit)

    # ================================================================ biblioteka
    def _build_library(self, f):
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        self.search_var = tk.StringVar()
        ent = ttk.Entry(bar, textvariable=self.search_var)
        ent.pack(side="left", fill="x", expand=True)
        self._placeholder(ent, lmu_i18n.tr("Search track or driver…"))
        self._search_job = None
        self.search_var.trace_add("write", lambda *a: self._search_soon())
        self.sess_filter = tk.StringVar(value="all")
        cb = ttk.Combobox(bar, textvariable=self.sess_filter, width=10, state="readonly",
                          values=["all", "practice", "quali", "race", "warmup", "testday"])
        cb.pack(side="left", padx=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._fill_library())

        box = self._card(f, padding=(8, 6))
        box.pack(fill="both", expand=True)
        self.lib = ttk.Treeview(box, columns=("best", "mine", "rep"), show="tree headings",
                                selectmode="browse")
        self.lib.heading("#0", text="Track / session")
        self.lib.heading("best", text="Best")
        self.lib.heading("mine", text="Mine")
        self.lib.heading("rep", text="✓")
        self.lib.column("#0", width=190, stretch=True)
        self.lib.column("best", width=74, anchor="center", stretch=False)
        self.lib.column("mine", width=90, anchor="center", stretch=False)
        self.lib.column("rep", width=28, anchor="center", stretch=False)
        self.lib.tag_configure("track", font=(FONT, 10, "bold"), background=C_GROUP)
        self.lib.tag_configure("cls", font=(lmu_theme.HEAD, 10), foreground=C_ACCENT)
        self.lib.tag_configure("demo", foreground=C_MUTED)
        self.lib.tag_configure("new", foreground=C_ACCENT)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.lib.yview)
        self.lib.configure(yscrollcommand=sb.set)
        self.lib.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.lib.bind("<<TreeviewSelect>>", lambda e: self._on_lib_select(from_click=True))
        self.lib.bind("<Double-1>", lambda e: self._lib_double())
        self.lib.bind("<Return>", lambda e: self._lib_double())
        self.lib.bind("<Button-3>", self._lib_menu)
        self.lib_empty = tk.Label(box, background=C_CARD, foreground=C_MUTED, justify="center",
                                  font=(FONT, 10), wraplength=280)

        bot = ttk.Frame(f)
        bot.pack(fill="x", pady=(6, 0))
        self.btn_batch = ttk.Button(bot, text="Analyze new", command=self.analyze_all_missing)
        self.btn_batch.pack(side="left")
        self.btn_import = ttk.Button(bot, text="Import from game", command=self.import_game)
        self.btn_import.pack(side="left", padx=(6, 0))
        ttk.Button(bot, text="⟳ Refresh", command=self.refresh_library).pack(side="right")
        self.lib_count = ttk.Label(f, text="", style="Muted.TLabel", wraplength=380)
        self.lib_count.pack(fill="x", pady=(4, 0))

        self.lib_menu = tk.Menu(self.root, tearoff=0)
        self.lib_menu.add_command(label="Analyze", command=self.analyze_current)
        self.lib_menu.add_command(label="Open HTML report", command=self.open_in_browser)
        self.lib_menu.add_command(label="Export to TinyPedal", command=self.export_tinypedal)
        self.lib_menu.add_command(label="Export to MoTeC", command=self.export_motec)
        self.lib_menu.add_command(label="Fastest lap → VR delta", command=self.vr.from_selected)
        self.lib_menu.add_separator()
        self.lib_menu.add_command(label="Show recording file", command=self.reveal_record)
        self.lib_menu.add_command(label="Results folder", command=self.open_result_dir)

    def _placeholder(self, entry, text):
        var = self.search_var
        self._ph_active = False

        def show(_=None):
            if not var.get():
                self._ph_active = True
                entry.configure(foreground=C_MUTED)
                var.set(text)

        def hide(_=None):
            if self._ph_active:
                self._ph_active = False
                var.set("")
                entry.configure(foreground=C_TEXT)

        entry.bind("<FocusIn>", hide)
        entry.bind("<FocusOut>", show)
        show()

    def _query(self):
        if self._ph_active:
            return ""
        return self.search_var.get().strip().lower()

    # ================================================================ podglad
    def _build_viewer(self, f):
        top = self.v_top = self._card(f, padding=(14, 8))
        top.pack(fill="x")
        head = ttk.Frame(top, style="White.TFrame")
        head.pack(fill="x")
        self.cls_mode = tk.StringVar(value=self._opt("cls_mode", "my class", ("my class", "all classes")))
        cb = ttk.Combobox(head, textvariable=self.cls_mode, width=14, state="readonly",
                          values=["my class", "all classes"])
        cb.pack(side="right")
        cb.bind("<<ComboboxSelected>>", lambda e: self.save_settings())
        ttk.Label(head, text="Analysis compares:", style="WMuted.TLabel").pack(side="right", padx=(12, 6))
        self.v_title = tk.Label(head, text="Pick a session or a track from the list", background=C_CARD,
                                foreground=C_TEXT, font=(lmu_theme.HEAD, 16, "bold"), anchor="w")
        self.v_title.pack(side="left", fill="x", expand=True)
        self.v_sub = tk.Label(top, text="", background=C_CARD, foreground=C_MUTED, anchor="w",
                              font=(FONT, 9), justify="left")
        self.v_sub.pack(fill="x")

        # opcje analizy toru (widoczne tylko dla wiersza toru)
        self.track_opts = ttk.Frame(top, style="White.TFrame")

        def lbl(t):
            ttk.Label(self.track_opts, text=t, style="WMuted.TLabel").pack(side="left", padx=(0, 4))

        lbl("Me:")
        self.player_var = tk.StringVar(value=self.settings.get("player", ""))
        self.player_combo = ttk.Combobox(self.track_opts, textvariable=self.player_var, width=22)
        self.player_combo.pack(side="left", padx=(0, 12))
        lbl("my lap:")
        self.player_lap_var = tk.StringVar(value=str(self.settings.get("player_lap", 1)))
        ttk.Combobox(self.track_opts, textvariable=self.player_lap_var, width=3, state="readonly",
                     values=["1", "2", "3"]).pack(side="left", padx=(0, 12))
        lbl("rivals:")
        self.filter_var = tk.StringVar(value=self.settings.get("filter", FILTERS[0][0]))
        if self.filter_var.get() not in [x[0] for x in FILTERS]:
            self.filter_var.set(FILTERS[0][0])
        ttk.Combobox(self.track_opts, textvariable=self.filter_var, width=22, state="readonly",
                     values=[x[0] for x in FILTERS]).pack(side="left", padx=(0, 12))
        lbl("max:")
        self.top_var = tk.StringVar(value=str(self.settings.get("top", 8)))
        ttk.Combobox(self.track_opts, textvariable=self.top_var, width=3, state="readonly",
                     values=[str(i) for i in range(2, 9)]).pack(side="left")

        acts = ttk.Frame(top, style="White.TFrame")
        acts.pack(fill="x", pady=(8, 0))
        self.acts = acts
        self.btn_analyze = ttk.Button(acts, text="Analyze", style="Accent.TButton",
                                      command=self.analyze_current, state="disabled")
        self.btn_analyze.pack(side="left")
        self.btn_browser = ttk.Button(acts, text="HTML report", command=self.open_in_browser,
                                      state="disabled")
        self.btn_browser.pack(side="left", padx=(8, 0))
        self.btn_tp = ttk.Button(acts, text="Export to TinyPedal", command=self.export_tinypedal,
                                 state="disabled")
        self.btn_tp.pack(side="left", padx=(8, 0))
        self.btn_motec = ttk.Button(acts, text="Export to MoTeC", command=self.export_motec,
                                    state="disabled")
        self.btn_motec.pack(side="left", padx=(8, 0))
        self.btn_dir = ttk.Button(acts, text="Folder", command=self.open_result_dir,
                                  state="disabled")
        self.btn_dir.pack(side="left", padx=(8, 0))

        body = self.v_body = ttk.Frame(f)
        body.pack(fill="both", expand=True, pady=(8, 0))
        self.v_empty = ttk.Frame(body, style="Card.TFrame")
        self.v_empty_msg = tk.Label(self.v_empty, background=C_CARD, foreground=C_MUTED,
                                    font=(FONT, 12), justify="center", wraplength=560)
        self.v_empty_msg.place(relx=0.5, rely=0.42, anchor="center")
        self.v_empty_btn = ttk.Button(self.v_empty, text="Analyze", style="Accent.TButton",
                                      command=self.analyze_current)

        self.vnb = ttk.Notebook(body)
        self._build_tab_results()
        self._build_tab_charts()
        self._build_tab_braking()
        self._build_tab_brief()
        self._build_tab_classes()
        self._build_tab_setup()
        self._build_tab_handling()
        self._build_tab_fuel()
        self._build_tab_coach()
        self.eng = setup_engineer_ui.EngineerTab(self, self.vnb, RECORDS, ANALYSIS,
                                                 backup_dirs=[BASE.parent / "LMU-setups-backup"])
        self.prog_tab = progress_ui.ProgressTab(self, self.vnb)
        self.laps_cache = ANALYSIS / "_laps"
        self.laps_tab = lmu_laps_ui.LapsTab(self)
        self.strategy = lmu_strategy_ui.StrategyTab(self)
        self.vnb.bind("<<NotebookTabChanged>>", lambda e: self._on_view_tab())
        self.nav = lmu_nav.NavBar(body, self.vnb, self.laps_tab)
        self._show_empty("Pick a session or a track from the list on the left.")

    def _build_tab_results(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  Results  ")
        cols = ("pos", "driver", "lap", "gap", "brake", "pickup", "rate", "vehicle")
        box = self._card(f, padding=(8, 6))
        self.board = ttk.Treeview(box, columns=cols, show="tree headings", selectmode="browse")
        self.board.heading("#0", text="Chart")
        self.board.column("#0", width=64, anchor="w", stretch=False)
        for c, (text, width, anchor) in {
            "pos": ("#", 34, "center"),
            "driver": ("Driver", 230, "w"), "lap": ("Time", 90, "center"),
            "gap": ("Gap", 75, "center"), "brake": ("Δ braking", 100, "center"),
            "pickup": ("Δ throttle", 85, "center"), "rate": ("Data", 70, "center"),
            "vehicle": ("Car", 220, "w"),
        }.items():
            self.board.heading(c, text=text)
            self.board.column(c, width=width, anchor=anchor, stretch=c == "vehicle")
        self.board.tag_configure("me", background=C_ME)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.board.yview)
        self.board.configure(yscrollcommand=sb.set)
        ttk.Label(f, style="Muted.TLabel", wraplength=900, justify="left",
                  text="Click the square in the “Chart” column to add/remove a driver from the charts "
                       "and map. Double-click = go to the charts.  ★ = reference.  Δ braking / "
                       "Δ throttle: average in metres relative to the reference (negative = earlier). "
                       "“Data” = samples/s of the lap: at ~5 Hz differences < 10–15 m are approximate.").pack(
            side="bottom", fill="x", pady=(6, 0))
        box.pack(fill="both", expand=True)
        self.board.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.board.bind("<Button-1>", self._board_click)
        self.board.bind("<Double-1>", self._board_double)
        self.board.bind("<<TreeviewSelect>>", lambda e: self._update_actions())

    def _build_tab_charts(self):
        f = ttk.Frame(self.vnb, padding=(8, 6, 8, 8))
        self.vnb.add(f, text="  Charts & map  ")
        cmp = ttk.Frame(f)
        cmp.pack(fill="x", pady=(0, 6))
        ttk.Label(cmp, text="Compare:", font=(FONT, 10, "bold")).pack(side="left")
        self.focus_var = tk.StringVar()
        self.focus_combo = ttk.Combobox(cmp, textvariable=self.focus_var, width=32,
                                        state="readonly")
        self.focus_combo.pack(side="left", padx=(6, 6))
        ttk.Label(cmp, text="vs").pack(side="left")
        self.base_var = tk.StringVar()
        self.base_combo = ttk.Combobox(cmp, textvariable=self.base_var, width=32,
                                       state="readonly")
        self.base_combo.pack(side="left", padx=(6, 6))
        ttk.Button(cmp, text="↔ swap", command=self._swap_compare).pack(side="left")
        # okrazenia z innych sesji tego toru (np. Twoj najlepszy czas z wczoraj)
        self.extra_var = tk.StringVar()
        self.extra_combo = ttk.Combobox(cmp, textvariable=self.extra_var, width=34,
                                        state="readonly", height=20)
        self.extra_combo.pack(side="left", padx=(12, 0))
        self.extra_combo.bind("<<ComboboxSelected>>", lambda e: self._add_extra_lap())
        self._extra = {}
        for cb in (self.focus_combo, self.base_combo):
            cb.bind("<<ComboboxSelected>>", lambda e: self._on_compare())
        self.map_delta_var = tk.BooleanVar(value=self.settings.get("map_delta", True))
        ttk.Checkbutton(cmp, text="map: gain / loss", variable=self.map_delta_var,
                        command=self._on_compare).pack(side="right", padx=(12, 0))
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        self.btn_full = ttk.Button(bar, text="⛶ Full screen", command=self.toggle_fullscreen)
        self.btn_full.pack(side="right", anchor="n")
        ttk.Button(bar, text="Whole track", command=lambda: self.chart.reset_zoom()).pack(
            side="right", anchor="n", padx=(8, 8))
        self.legend = Legend(bar, on_click=self._toggle_driver, on_style=self._edit_style)
        self.legend.pack(side="left", fill="x", expand=True)
        pane = ttk.PanedWindow(f, orient="horizontal")
        pane.pack(fill="both", expand=True)
        cbox = ttk.Frame(pane, style="Card.TFrame", padding=(8, 8, 8, 6))
        mbox = ttk.Frame(pane, style="Card.TFrame", padding=8)
        pane.add(cbox, weight=3)
        pane.add(mbox, weight=2)

        def split(e):           # wykresy dostaja wieksza czesc takze w waskim oknie
            if e.width > 300:
                pane.unbind("<Configure>")
                pane.after_idle(lambda: pane.sashpos(0, round(pane.winfo_width() * 0.62)))
        pane.bind("<Configure>", split)
        self.chart = ChartView(cbox, on_hover=self._chart_hover, on_range=self._chart_range,
                               on_option=self.save_settings,
                               seg_mode=self.settings.get("seg_mode", "braking"),
                               seg_sort=self.settings.get("seg_sort", "in order"))
        self.chart.pack(fill="both", expand=True, pady=(4, 0))
        self.map = MapView(mbox, on_pick=self._map_pick, on_hover=self._map_hover)
        self.replay = lmu_replay.ReplayBar(mbox, self.chart, self.map,
                                           speed=self.settings.get("replay_speed", "1×"),
                                           on_option=self.save_settings)
        self.replay.pack(side="bottom", fill="x")
        self.map.pack(fill="both", expand=True)

    def _build_tab_braking(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  Braking zones  ")
        cols = ("start", "dstart", "end", "pickup", "dpickup", "vmin", "maxb")
        box = self._card(f, padding=(8, 6))
        self.brk = ttk.Treeview(box, columns=cols, show="tree headings")
        self.brk.heading("#0", text="Corner / driver")
        self.brk.column("#0", width=230)
        for c, (text, width) in {
            "start": ("Brake start [m]", 105), "dstart": ("Δ start", 80),
            "end": ("End [m]", 90), "pickup": ("Throttle [m]", 80), "dpickup": ("Δ throttle", 80),
            "vmin": ("V min [km/h]", 95), "maxb": ("Max brake", 80),
        }.items():
            self.brk.heading(c, text=text)
            self.brk.column(c, width=width, anchor="center", stretch=False)
        self.brk.tag_configure("corner", font=(FONT, 10, "bold"), background=C_GROUP)
        self.brk.tag_configure("me", background=C_ME)
        self.brk.tag_configure("miss", foreground=C_MUTED)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.brk.yview)
        self.brk.configure(yscrollcommand=sb.set)
        ttk.Label(f, style="Muted.TLabel",
                  text="Shows the drivers selected in Results.  Negative Δ = earlier than "
                       "the reference.  Double-click a corner = zoom to it on the chart.").pack(
            side="bottom", fill="x", pady=(6, 0))
        box.pack(fill="both", expand=True)
        self.brk.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.brk.bind("<Double-1>", self._brk_double)

    def _build_tab_brief(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  AI brief  ")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, style="Muted.TLabel",
                  text="Ready-made tables + prompt. Copy and paste into Claude / ChatGPT — "
                       "nothing is sent automatically.").pack(side="left")
        self.btn_copy = ttk.Button(bar, text="Copy to clipboard", style="Accent.TButton",
                                   command=self.copy_brief)
        self.btn_copy.pack(side="right")
        ttk.Button(bar, text="Save as…", command=self.save_brief).pack(side="right", padx=(0, 8))
        box = self._card(f, padding=(8, 6))
        box.pack(fill="both", expand=True)
        self.brief = tk.Text(box, wrap="word", font=(lmu_theme.MONO, 10), background=C_CARD,
                             foreground=C_TEXT, relief="flat", borderwidth=0, padx=14, pady=10,
                             highlightthickness=0)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.brief.yview)
        self.brief.configure(yscrollcommand=sb.set)
        self.brief.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.brief_text = ""
        self.brief_for = None

    # ================================================================ plan treningu
    def _build_tab_coach(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  Training plan  ")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Compare with:", style="Muted.TLabel").pack(side="left")
        self.co_rival = tk.StringVar(value="fastest on each segment")
        self.co_rival_cb = ttk.Combobox(bar, textvariable=self.co_rival, width=30, state="readonly")
        self.co_rival_cb.pack(side="left", padx=(6, 14))
        self.co_rival_cb.bind("<<ComboboxSelected>>", lambda e: self._fill_coach())
        ttk.Label(bar, text="Show:", style="Muted.TLabel").pack(side="left")
        self.co_top = tk.StringVar(value=self._opt("co_top", "3 corners", ("3 corners", "5 corners", "all")))
        cb = ttk.Combobox(bar, textvariable=self.co_top, width=12, state="readonly",
                          values=["3 corners", "5 corners", "all"])
        cb.pack(side="left", padx=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: (self._fill_coach(), self.save_settings()))
        box = self._card(f, padding=(8, 8))
        box.pack(fill="both", expand=True)
        self.co_text = tk.Text(box, wrap="word", background=C_CARD, foreground=C_TEXT,
                               relief="flat", borderwidth=0, highlightthickness=0, padx=18, pady=14,
                               font=(FONT, 11), cursor="arrow", spacing1=2, spacing3=2)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.co_text.yview)
        self.co_text.configure(yscrollcommand=sb.set)
        self.co_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        T = self.co_text
        T.tag_configure("h1", font=(lmu_theme.HEAD, 18, "bold"), spacing3=4)
        T.tag_configure("sum", font=(FONT, 11), foreground=C_MUTED, spacing3=10)
        T.tag_configure("corner", font=(lmu_theme.HEAD, 15, "bold"), spacing1=14)
        T.tag_configure("loss", font=(lmu_theme.HEAD, 15, "bold"), foreground=C_ERR)
        T.tag_configure("gain", font=(lmu_theme.HEAD, 13, "bold"), foreground=C_OK)
        T.tag_configure("split", font=(FONT, 10), foreground=C_MUTED)
        T.tag_configure("reason", font=(FONT, 11, "bold"), lmargin1=26, lmargin2=40, spacing1=6)
        T.tag_configure("tip", font=(FONT, 11), foreground=C_ACCENT, lmargin1=40, lmargin2=40)
        T.tag_configure("note", font=(FONT, 9), foreground=C_MUTED, spacing1=14)
        T.tag_configure("h2", font=(lmu_theme.HEAD, 14, "bold"), spacing1=18)

    def _load_coach(self):
        a, info = self.view, self._info()
        if not a or not info:
            return
        me = next((n for n in a.drivers if same_driver(n, self._player_for(info))), None)
        vals = ["fastest on each segment"] + [n for n in a.drivers if n != me]
        self.co_rival_cb["values"] = vals
        if self.co_rival.get() not in vals:
            self.co_rival.set(vals[0])
        self._fill_coach()

    def _fill_coach(self):
        a, info = self.view, self._info()
        T = self.co_text
        T.configure(state="normal")
        T.delete("1.0", "end")
        for w in T.winfo_children():
            w.destroy()
        if not a or not info:
            T.configure(state="disabled")
            return
        me = next((n for n in a.drivers if same_driver(n, self._player_for(info))), None)
        if not me:
            T.insert("end", "You are not in this analysis.\n", "h1")
            T.insert("end", "Set your driver (“Me”) or analyze a session you drove in.",
                     "sum")
            T.configure(state="disabled")
            return
        rv = self.co_rival.get()
        rival = None if rv == "fastest on each segment" else rv
        res = lmu_coach.plan(a, me, rival)
        losses = [c for c in res if c["loss"] > 0.01]
        gains = sorted([c for c in res if c["loss"] < -0.01], key=lambda c: c["loss"])
        n = {"3 corners": 3, "5 corners": 5}.get(self.co_top.get(), len(losses))
        top = losses[:n]
        top_sum = sum(c["loss"] for c in top)
        who = short_name(rival, 24) if rival else "the fastest on each segment"
        T.insert("end", f"Training plan — {short_name(me, 24)} vs {who}\n", "h1")
        if top:
            word = "corner" if len(top) == 1 else "corners"
            T.insert("end", f"In total you lose {sum(c['loss'] for c in losses):.2f} s per lap. "
                            f"The {len(top)} {word} below account for {top_sum:.2f} s — start with them.\n", "sum")
        else:
            T.insert("end", "No clear losses anywhere — great!\n", "sum")
        for k, c in enumerate(top, 1):
            T.insert("end", f"{k}. {c['name']}   ", "corner")
            T.insert("end", f"{c['loss']:+.3f} s", "loss")
            parts = []
            if c["entry"] is not None:
                parts.append(f"entry {c['entry']:+.2f}")
            if c["exit"] is not None:
                parts.append(f"exit {c['exit']:+.2f}")
            T.insert("end", f"    {' · '.join(parts)}"
                            + (f"  ·  vs {short_name(c['rival'], 18)}" if not rival else "")
                            + f"  ·  {c['d0']:.0f}–{c['d1']:.0f} m   ", "split")
            btn = ttk.Button(T, text="show on chart", style="Link.TButton",
                             command=lambda c=c: self._coach_show(c))
            T.window_create("end", window=btn)
            T.insert("end", "\n")
            if not c["reasons"]:
                T.insert("end", "• the difference is spread evenly — no single clear cause\n", "reason")
            for _, text, tip in c["reasons"][:3]:
                T.insert("end", f"• {text}\n", "reason")
                T.insert("end", f"→ {tip}\n", "tip")
        if gains:
            T.insert("end", "Where you are faster (keep it up)\n", "h2")
            for c in gains[:6]:
                T.insert("end", f"{c['name']}  ", "split")
                T.insert("end", f"{c['loss']:+.3f} s", "gain")
                T.insert("end", (f"  vs {short_name(c['rival'], 18)}" if not rival else "") + "     ",
                         "split")
            T.insert("end", "\n")
        rivals = [rival] if rival else [c["rival"] for c in top]
        low = any(a.rate.get(r, 99) < 15 for r in rivals)
        T.insert("end", ("Note: rival data is ~5 Hz — braking and throttle points ±10 m, line "
                         "approximate. " if low else "")
                 + "Tips are indicative: change one thing at a time and check in the next "
                   "session.\n", "note")
        T.configure(state="disabled")

    def _coach_show(self, c):
        info = self._info()
        me = next((n for n in self.view.drivers if same_driver(n, self._player_for(info))), None)
        if me:
            self._cmp_set(self.focus_var, me)
        self._cmp_set(self.base_var, c["rival"])
        self._on_compare()
        self.vnb.select(1)
        self.root.update_idletasks()
        self.chart.zoom_to(c["d0"] - 20, c["d1"] + 20)

    # ================================================================ VR: inzynier glosowy + panel
    def _on_lap_event(self, line):
        try:
            ev = json.loads(line.split("[LAP]", 1)[1])
        except (ValueError, IndexError):
            return
        if self.voice_on.get():
            self.voice.ensure()
        lang = self.voice.lang if self.voice_on.get() else lmu_i18n.LANG
        self.engineer.pit.update(self.strategy.pit_for(ev.get("track")))
        opt = self.race_brief.talk.opt
        self.engineer.no_stops = opt["stops"] == "none"
        msg = self.engineer.feed(ev, lang, fuel_on=False, time_on=opt["time"])
        gaps = self.race_brief.talk.lap(ev.get("done"), self.engineer.state.get("remain"))
        fuel = self.engineer.message(lang, True, False) if opt["fuel"] else ""
        self._speak(" ".join(x for x in (msg, gaps, fuel) if x), lang, self.voice_on.get())

    def _on_race_event(self, line):
        try:
            ev = json.loads(line.split("[RACE]", 1)[1])
        except (ValueError, IndexError):
            return
        msg = self.race_brief.talk.feed(ev)
        self.race_brief.seen = time.monotonic()
        if msg:
            self._speak(msg, self.voice.lang if self.voice_on.get() else lmu_i18n.LANG, self.voice_on.get())

    def _speak(self, msg, lang, aloud):
        if lang == "pl":
            msg = ". ".join(lmu_i18n.polish(x) for x in msg.split(". "))     # kazde zdanie osobno
            msg = re.sub(r"(?<=\d)\.(?=\d)", ",", msg)
        self.log(f"engineer: {msg}")
        if aloud and msg:
            self.voice.say(msg)
        self._vr_update(msg)

    def _toggle_voice(self):
        self.save_settings()
        if self.voice_on.get():
            def hello():
                self.voice.ensure()
                pl = self.voice.lang == "pl"
                self.voice.say(lmu_i18n.polish("Engineer ready.") if pl else "Engineer ready.")
                self.q.put(("log", f"voice: {self.voice.voice}"))
                if lmu_i18n.LANG == "pl" and not pl:
                    self.q.put(("log", "no Polish voice in Windows: speaking English"))
            threading.Thread(target=hello, daemon=True).start()
        else:
            self.voice.stop()

    def open_assist(self):
        if self.assist is None:
            self.assist = brakeassist_ui.BrakeAssistWindow(self)
        self.assist.show()

    def open_copilot(self):
        if self.copilot is None:
            self.copilot = copilot_ui.CopilotWindow(self)
        self.copilot.show()

    def open_vr_panel(self):
        if self.vr_win and self.vr_win.winfo_exists():
            self.vr_win.lift()
            return
        w = self.vr_win = tk.Toplevel(self.root)
        w.title("LMU VR Panel")
        w.configure(background="#000000")
        w.geometry("560x380")
        w.attributes("-topmost", bool(self.settings.get("vr_top", False)))
        big, mid, small = (lmu_theme.HEAD, 48, "bold"), (FONT, 20, "bold"), (FONT, 13)
        self.vr_lbl = {}
        for key, font, fg in (("time", big, "#ffffff"), ("delta", mid, "#30d158"),
                              ("fuel", mid, "#ffffff"), ("finish", small, "#ff9f0a"),
                              ("after", small, "#ffffff"), ("msg", small, "#aeaeb2")):
            lab = tk.Label(w, text="", font=font, fg=fg, bg="#000000", anchor="w", justify="left",
                           wraplength=530)
            lab.pack(fill="x", padx=16, pady=(8 if key == "time" else 0, 0))
            self.vr_lbl[key] = lab
        self.vr_lbl["msg"].configure(
            text="Waiting for the first lap…\nIn the headset: OpenKneeboard → add a "
                 "“Window capture” tab → window “LMU VR Panel”.")
        if self.engineer.state:
            self._vr_update("")

    def _vr_update(self, msg):
        if not (self.vr_win and self.vr_win.winfo_exists()):
            return
        s = self.engineer.state
        L = self.vr_lbl
        lap = f"Lap {s.get('lap')}  " if s.get("lap") is not None else ""
        L["time"].configure(text=(lap + fmt_lap(s["time"])) if s.get("time") else lap + "—")
        d = s.get("delta")
        if s.get("pb"):
            L["delta"].configure(text="PERSONAL BEST", fg="#bf5af2")
        elif d is not None:
            L["delta"].configure(text=f"{d:+.3f} s to best", fg="#ff453a" if d > 0 else "#30d158")
        else:
            L["delta"].configure(text="", fg="#30d158")
        if s.get("left") is not None:
            unit = "%" if s["use_ve"] else " L"
            amount = s["ve"] * (100 if s["use_ve"] and s["ve"] < 1.5 else 1) if s["use_ve"] else s["fuel"]
            L["fuel"].configure(text=f"Fuel {amount:.1f}{unit}  ·  for {s['left']:.1f} laps",
                                fg="#ff453a" if s["left"] < 1.6 else "#ffffff")
        need, live, after = s.get("need"), s.get("live"), s.get("after")
        L["after"].configure(text="")
        if live and live["stops"]:
            k = s.get("ve_scale", 1.0) if s.get("use_ve") else 1.0
            unit = "%" if s.get("use_ve") else " L"
            L["finish"].configure(
                text=(f"Stops left: {live['stops']}  ·  "
                      + ("window open" if live["first"] == 0 else f"window in {live['first']} laps")
                      + ("\nbox this lap  ·  " if live["box"] <= 1 else f"\nbox within {live['box']} laps  ·  ")
                      + ("Fill it up" if live["full"] else f"Add {live['add'] * k:.1f}{unit}")
                      + (f"  ·  save {live['save'] * k:.2f}{unit}/lap = one stop less" if live["save"] else "")),
                fg="#ff453a" if live["box"] <= 1 else "#ff9f0a" if live["box"] <= 3 else "#ffffff")
            if after:
                near = []
                if after["ahead"]:
                    near.append(f"{after['ahead'][1]:.0f} s behind {short_name(after['ahead'][0])}")
                if after["behind"]:
                    near.append(f"{after['behind'][1]:.0f} s ahead of {short_name(after['behind'][0])}")
                L["after"].configure(text="  ·  ".join([f"Stop now: P{after['place']} in class", *near]))
        elif need is not None and s.get("session") == "race":
            need *= s.get("ve_scale", 1.0) if s.get("use_ve") else 1.0
            L["finish"].configure(
                text=(f"To the finish (~{s['remain']} laps): short {need:.1f} — save "
                      f"{need / s['remain']:.2f}/lap" if need > 0 else
                      f"To the finish (~{s['remain']} laps): enough, {-need:.1f} spare"),
                fg="#ff453a" if need > 0 else "#30d158")
        else:
            L["finish"].configure(text="")
        if msg:
            L["msg"].configure(text=msg)

    # ================================================================ paliwo
    def _build_tab_fuel(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  Fuel  ")
        left = self._card(f, padding=(16, 12))
        left.pack(side="left", fill="y", padx=(0, 10))
        W = lambda: tk.Frame(left, background=C_CARD)

        def lbl(parent, text, **kw):
            return tk.Label(parent, text=text, background=C_CARD, foreground=kw.pop("fg", C_MUTED),
                            font=kw.pop("font", (FONT, 9)), anchor="w", **kw)

        lbl(left, "Fuel calculator", fg=C_TEXT, font=(lmu_theme.HEAD, 14, "bold")).pack(anchor="w")
        lbl(left, "from your real consumption on this track", ).pack(anchor="w", pady=(0, 6))
        self.fu_mode = tk.StringVar(value=self._opt("fu_mode", "Qualifying",
                                                     ("Qualifying", "Race — time", "Race — laps")))
        self.fu_laps = tk.StringVar(value=str(self.settings.get("fu_laps", 3)))
        self.fu_min = tk.StringVar(value=str(self.settings.get("fu_min", 30)))
        self.fu_margin = tk.StringVar(value=str(self.settings.get("fu_margin", 1)))
        self.fu_rate = tk.StringVar(value=self._opt("fu_rate", "maximum", ("maximum", "average")))
        self.fu_src = tk.StringVar(value=self._opt("fu_src", "all sessions on this track",
                                                    ("all sessions on this track", "this session only")))
        self.fu_inlap = tk.BooleanVar(value=self.settings.get("fu_inlap", True))
        self.fu_form = tk.BooleanVar(value=self.settings.get("fu_form", True))
        form = tk.Frame(left, background=C_CARD)
        form.pack(anchor="w", fill="x")
        rows = [("Mode", ttk.Combobox(form, textvariable=self.fu_mode, state="readonly", width=20,
                                       values=["Qualifying", "Race — time", "Race — laps"])),
                ("Laps", ttk.Spinbox(form, from_=1, to=200, width=8,
                                                               textvariable=self.fu_laps)),
                ("Race length [min]", ttk.Spinbox(form, from_=5, to=1440, increment=5, width=8,
                                                    textvariable=self.fu_min)),
                ("Margin [laps]", ttk.Spinbox(form, from_=0, to=5, increment=0.5, width=8,
                                                   textvariable=self.fu_margin)),
                ("Consumption per lap", ttk.Combobox(form, textvariable=self.fu_rate, width=20,
                                                      state="readonly",
                                                      values=["maximum", "average"])),
                ("Data from", ttk.Combobox(form, textvariable=self.fu_src, width=24, state="readonly",
                                        values=["all sessions on this track", "this session only"]))]
        self.fu_rows = {}
        for r, (label, w) in enumerate(rows):
            lbl(form, label).grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
            w.grid(row=r, column=1, sticky="w", pady=3)
            self.fu_rows[label] = w
            if isinstance(w, ttk.Combobox):
                w.bind("<<ComboboxSelected>>", lambda e: self._fuel_changed(reload=True))
            else:
                w.configure(command=self._fuel_changed)
                w.bind("<KeyRelease>", lambda e: self._fuel_changed())
        laps = W()
        laps.pack(anchor="w", pady=(6, 0))
        for text, var in (("in lap (quali)", self.fu_inlap),
                          ("formation lap (race)", self.fu_form)):
            ttk.Checkbutton(laps, text=text, variable=var, style="Card.TCheckbutton",
                            command=self._fuel_changed).pack(side="left", padx=(0, 10))
        tk.Frame(left, background=C_LINE, height=1).pack(fill="x", pady=8)
        res, big = W(), W()             # wynik po lewej, z czego sie sklada - po prawej
        res.pack(fill="x")
        big.pack(in_=res, side="left", anchor="n")
        lbl(big, "Fuel to add", fg=C_MUTED, font=(FONT, 10)).pack(anchor="w")
        self.fu_total = lbl(big, "—", fg=C_ACCENT, font=(lmu_theme.HEAD, 28, "bold"))
        self.fu_total.pack(anchor="w")
        self.fu_parts = lbl(left, "", justify="left", wraplength=round(200 * self.scale))
        self.fu_parts.pack(in_=res, side="left", anchor="n", padx=(16, 0))
        self.fu_game = lbl(left, "", justify="left", wraplength=300, fg=C_WARN)
        self.fu_game.pack(anchor="w", pady=(8, 0))
        tk.Frame(left, background=C_LINE, height=1).pack(fill="x", pady=8)
        lbl(left, "Set in game: base setup").pack(anchor="w")
        self.fu_base = tk.StringVar()
        self.fu_base_cb = ttk.Combobox(left, textvariable=self.fu_base, width=34, state="readonly")
        self.fu_base_cb.pack(anchor="w", pady=(2, 6))
        self.fu_base_cb.bind("<<ComboboxSelected>>", lambda e: self._fill_fuel_calc())
        ttk.Button(left, text="Save setup with this fuel", style="Accent.TButton",
                   command=self._write_fuel_setup).pack(anchor="w")
        self.fu_write = lbl(left, "Saves a copy of the setup with this fuel to the game's setup "
                                  "folder — load it in the garage (Setup → Load).", justify="left",
                            wraplength=300)
        self.fu_write.pack(anchor="w", pady=(6, 0))
        self.fu_bases = {}

        right = ttk.Frame(f)
        right.pack(side="left", fill="both", expand=True)
        self.fu_info = tk.Label(right, background=C_BG, foreground=C_MUTED, anchor="w",
                                justify="left", font=(FONT, 9), wraplength=900)
        self.fu_info.pack(fill="x", pady=(0, 6))
        self.fu_stints = tk.Frame(right, background=C_BG)
        self.fu_stints.pack(fill="x", pady=(0, 6))
        box = self._card(right, padding=(8, 6))
        box.pack(fill="both", expand=True)
        cols = ("lap", "kind", "time", "fuel", "ve", "start")
        self.fu_tree = ttk.Treeview(box, columns=cols, show="tree headings", selectmode="browse")
        self.fu_tree.heading("#0", text="Session / stint")
        self.fu_tree.column("#0", width=160, stretch=False)
        for c, (text, width) in {"lap": ("Lap", 50), "kind": ("Type", 110),
                                 "time": ("Time", 80), "fuel": ("Fuel [L]", 90),
                                 "ve": ("Energy [%]", 90), "start": ("At start [L]", 100)}.items():
            self.fu_tree.heading(c, text=text)
            self.fu_tree.column(c, width=width, anchor="center")
        self.fu_tree.tag_configure("grp", font=(FONT, 10, "bold"), background=C_GROUP)
        self.fu_tree.tag_configure("skip", foreground=lmu_theme.AXIS)
        self.fu_tree.tag_configure("empty", background=lmu_theme.ERR_BG)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.fu_tree.yview)
        self.fu_tree.configure(yscrollcommand=sb.set)
        self.fu_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.fu_data = {}
        self.fu_loading = set()

    def _fuel_changed(self, reload=False):
        if reload:
            self._load_fuel()
        else:
            self._fill_fuel_calc()
        self.save_settings()

    def _fuel_stems(self, info):
        if info["kind"] == "track" or self.fu_src.get() == "all sessions on this track":
            track = info["track"]
            stems = self.tracks.get(track, {}).get("stems", [])
        else:
            stems = [info["stem"]]
        return sorted(stems, key=lambda s: self.sessions[s]["dt"])

    def _player_vehicle(self, si):
        pl = si.get("player")
        return next((v.get("vehicle") for v in si["meta"].get("vehicles") or []
                     if same_driver(v.get("driver"), pl)), None)

    def _load_fuel(self):
        info = self._info()
        if not info:
            return
        stems = [s for s in self._fuel_stems(info) if not self.sessions[s].get("archived")]
        todo = [s for s in stems if s not in self.fu_data and s not in self.fu_loading]
        for s in todo:
            self.fu_loading.add(s)
            si = self.sessions[s]

            def work(s=s, path=si["path"], pl=si.get("player")):
                try:
                    data = lmu_work.call("lmu_fuel", "cached", path, pl, ANALYSIS / "_fuel")
                except Exception as e:
                    data = {"laps": [], "stints": [], "error": str(e)}
                self.q.put(("fuel_done", s, data))

            threading.Thread(target=work, daemon=True).start()
        if any(s in self.fu_loading for s in stems):
            self.fu_info.configure(text="Calculating fuel use from recordings…")
            return
        self._fill_fuel()

    def _fuel_done(self, stem, data):
        self.fu_loading.discard(stem)
        self.fu_data[stem] = data
        if self.vnb.index(self.vnb.select()) == 7:
            self._load_fuel()

    def _fuel_laps(self):
        """Okrazenia do kalkulatora: z wybranych sesji, tym samym autem co biezaca sesja."""
        info = self._info()
        if not info:
            return [], []
        stems = self._fuel_stems(info)
        car = self._player_vehicle(info) if info["kind"] == "session" else None
        laps, used = [], []
        for s in stems:
            si = self.sessions[s]
            if car and self._player_vehicle(si) and self._player_vehicle(si) != car:
                continue
            d = self.fu_data.get(s) or {}
            race = si["session"] == "race"
            for l in d.get("laps", []):
                laps.append(dict(l, race=race, stem=s))
            used.append(s)
        return laps, used

    def _fill_fuel(self):
        info = self._info()
        t = self.fu_tree
        t.delete(*t.get_children())
        for c in self.fu_stints.winfo_children():
            c.destroy()
        laps, used = self._fuel_laps()
        rate = lmu_fuel.rates(laps)
        kinds = {"out": "out lap", "fly": "timed", "in": "in lap"}
        ok_laps = {id(l) for l in laps}
        for s in reversed(used):
            si = self.sessions[s]
            d = self.fu_data.get(s) or {}
            if not d.get("laps"):
                continue
            gid = t.insert("", "end", open=s == (info.get("stem") or used[-1]), tags=("grp",),
                           text=f"{si['session']}  ·  {si['dt']:%d.%m %H:%M}",
                           values=("", "", "", f"{sum((l['fuel'] or 0) for l in d['laps']):.1f}",
                                   "", ""))
            for n, st in enumerate(d.get("stints", []), 1):
                empty = st.get("empty_lap") is not None
                sid = t.insert(gid, "end", open=True, tags=("empty",) if empty else (),
                               text=f"stint {n}: start {st['start_fuel'] or 0:.1f} L",
                               values=("", st.get("end") or "", "", f"{st.get('used', 0):.1f}",
                                       "", ""))
                for l in d["laps"]:
                    if l["lap"] not in st["laps"]:
                        continue
                    ve = l.get("ve")
                    t.insert(sid, "end", tags=() if l["kind"] == "fly" else ("skip",),
                             values=(l["lap"], kinds.get(l["kind"], l["kind"]),
                                     fmt_lap(l["time"]) if l.get("time") else "—",
                                     f"{l['fuel']:.3f}" if l.get("fuel") is not None else "—",
                                     f"{ve * 100 if ve < 1.5 else ve:.2f}" if ve else "",
                                     f"{l['f_start']:.2f}" if l.get("f_start") is not None else ""))
            # ostrzezenie o braku paliwa
            for st in d.get("stints", []):
                if st.get("empty_lap") is not None:
                    lp = [l for l in d["laps"] if l["lap"] in st["laps"] and l["kind"] == "fly"]
                    r = lmu_fuel.rates(lp)["avg"]
                    msg = (f"⚠ {si['session']} {si['dt']:%d.%m}: ran out of fuel — {st['end']}. "
                           f"Start {st['start_fuel']:.1f} L at {r:.2f} L/lap = fuel for "
                           f"{st['start_fuel'] / r:.1f} laps." if r else "")
                    if msg:
                        tk.Label(self.fu_stints, text=msg, background=lmu_theme.ERR_BG, foreground=C_ERR,
                                 font=(FONT, 9, "bold"), anchor="w", padx=10, pady=4).pack(fill="x")
        if not laps:
            self.fu_info.configure(text="None of your laps in these sessions have fuel data.",
                                   foreground=C_WARN)
        else:
            self.fu_info.configure(
                text=f"Consumption from {plural(rate['n'], 'timed lap')} ({plural(len(used), 'session')}, same car): "
                     f"average {rate['avg']:.3f} L/lap, max {rate['max']:.3f} L/lap"
                     + (f", out lap {rate['out']:.2f} L" if rate['out'] else "")
                     + (f", formation ≈ {rate['formation']:.2f} L" if rate.get('formation') else "")
                     + (f"  ·  lap time ≈ {fmt_lap(rate['lap_time'])}" if rate['lap_time'] else "")
                     + ".  Grey = out/in laps (not counted in the average).",
                foreground=C_MUTED)
        self._fu_rate = rate
        ve = lmu_fuel.rates(laps, key="ve")
        if ve.get("avg"):   # energia wirtualna: ulamek 0..1 -> %
            k = 100.0 if (ve["max"] or 0) < 1.5 else 1.0
            ve = {kk: (v * k if isinstance(v, float) and kk not in ("lap_time",) else v)
                  for kk, v in ve.items()}
        self._fu_ve = ve
        self._fill_fuel_bases(used)
        self._fill_fuel_calc()

    def _fill_fuel_bases(self, used):
        """Setupy, na ktorych mozna ustawic paliwo: z nagran tej sesji/toru + zapisane tego auta."""
        info = self._info()
        self.fu_bases = {}
        cls = None
        stems = [info["stem"]] if info and info["kind"] == "session" else list(reversed(used))
        for st in stems:
            si = self.sessions.get(st)
            if not si:
                continue
            pl = si.get("player")
            cls = cls or next((v.get("class") for v in si["meta"].get("vehicles") or []
                               if same_driver(v.get("driver"), pl)), None)
            for i, s in enumerate(self._session_setups(st), 1):
                self.fu_bases[f"from recording {si['session']} {si['dt']:%d.%m} #{i} — "
                              f"{s.get('name') or '?'}"] = (s["path"], None)
        folder = lmu_setup.track_folder(info["track"]) if info else None
        tok = (cls or "").lower()
        for e in sorted(lmu_setup.library(), key=lambda e: e["name"]):
            if folder and e["folder"] != folder.name:
                continue
            if tok and not any(w.lower().startswith(tok[:4]) for w in e["vehicle"].split()):
                continue
            self.fu_bases[f"{e['name']}"] = (Path(e["path"]), Path(e["path"]).parent)
        self.fu_base_cb["values"] = list(self.fu_bases)
        if self.fu_base.get() not in self.fu_bases:
            self.fu_base.set(next(iter(self.fu_bases), ""))

    def _write_fuel_setup(self):
        base = self.fu_bases.get(self.fu_base.get())
        total = getattr(self, "_fu_total", None)
        info = self._info()
        if not base or not info:
            self.fu_write.configure(text="Pick a base setup.", foreground=C_WARN)
            return
        src, folder = base
        folder = folder or lmu_setup.track_folder(info["track"])
        if not folder:
            self.fu_write.configure(text="LMU setups folder not found (UserData/player/Settings).",
                                    foreground=C_ERR)
            return
        text = Path(src).read_text(encoding="utf-8", errors="ignore")
        new, desc = lmu_setup.with_fuel(text, liters=total, ve_pct=getattr(self, "_fu_total_ve", None))
        if new is None:
            self.fu_write.configure(text=f"Not possible: {desc}.", foreground=C_ERR)
            return
        stem = Path(src).stem if folder == Path(src).parent else (
            lmu_setup.identify(lmu_setup.parse(text))[0] or "setup")
        stem = re.sub(r"\s*-\s*(paliwo|fuel) .*$", "", stem)
        mode = {"Qualifying": "Q", "Race — time": "R", "Race — laps": "R"}.get(self.fu_mode.get(), "Q")
        tag = f"{desc.split()[-1]}VE" if "%" in desc else "".join(desc.split()[-2:])
        name = re.sub(r'[<>:"/\|?*]', "", f"{stem} - fuel {mode} {tag}")
        dest = Path(folder) / f"{name}.svm"
        if dest.exists() and not messagebox.askyesno("Setup", f"{dest.name} already exists. Overwrite?"):
            return
        try:
            dest.write_text(new, encoding="utf-8")
        except OSError as e:
            self.fu_write.configure(text=f"Could not save: {e}", foreground=C_ERR)
            return
        self.log(f"setup with fuel: {dest}")
        self.fu_write.configure(
            text=f"✓ Saved “{dest.name}” ({desc}) in Settings/{dest.parent.name}. In the game: "
                 f"Garage → Setup → Load and pick this file.", foreground=C_OK)

    def _game_fuel_estimate(self):
        """L/okr. zakladane przez gre (z zapisanego setupu: 'xx.xL (yy.y laps)')."""
        info = self._info()
        if not info or info["kind"] != "session":
            return None
        sets = self._session_setups(info["stem"])
        if not sets:
            return None
        ps = lmu_setup.read(sets[0]["path"])
        for k, v in (ps or {}).get("values", {}).items():
            m = re.search(r"([\d.]+)\s*L\s*\(([\d.]+)\s*laps\)", v)
            if m and k.startswith("GENERAL.Fuel") and float(m.group(2)) > 0:
                return float(m.group(1)) / float(m.group(2)), k
        return None

    def _fill_fuel_calc(self):
        rate = getattr(self, "_fu_rate", None)
        mode = self.fu_mode.get()
        q = mode == "Qualifying"
        self.fu_rows["Race length [min]"].configure(state="normal" if mode == "Race — time" else "disabled")
        self.fu_rows["Laps"].configure(
            state="disabled" if mode == "Race — time" else "normal")
        if not rate or not rate.get("avg"):
            self.fu_total.configure(text="—")
            self.fu_parts.configure(text="No consumption data.")
            self.fu_game.configure(text="")
            return
        per = rate["max"] if self.fu_rate.get() == "maximum" else rate["avg"]

        def num(v, d):
            try:
                return float(str(v.get()).replace(",", "."))
            except ValueError:
                return d

        total, parts = lmu_fuel.plan(
            per, "quali" if q else ("race_time" if mode == "Race — time" else "race_laps"),
            laps=int(num(self.fu_laps, 3)), minutes=num(self.fu_min, 30),
            lap_time=rate.get("lap_time"), out_lap=rate.get("out"), in_lap=self.fu_inlap.get(),
            in_lap_rate=rate.get("in"), formation=self.fu_form.get(),
            margin_laps=num(self.fu_margin, 1), formation_rate=rate.get("formation"))
        self._fu_total = total
        self.fu_total.configure(text=f"{math.ceil(total * 10) / 10:.1f} L")
        # auta z energia wirtualna (Hypercar / GT3) tankuje sie w %
        ve = getattr(self, "_fu_ve", None) or {}
        self._fu_total_ve = None
        if ve.get("avg"):
            per_ve = ve["max"] if self.fu_rate.get() == "maximum" else ve["avg"]
            tv, _ = lmu_fuel.plan(
                per_ve, "quali" if q else ("race_time" if mode == "Race — time" else "race_laps"),
                laps=int(num(self.fu_laps, 3)), minutes=num(self.fu_min, 30),
                lap_time=rate.get("lap_time"), out_lap=ve.get("out"), in_lap=self.fu_inlap.get(),
                in_lap_rate=ve.get("in"), formation=self.fu_form.get(),
                margin_laps=num(self.fu_margin, 1), formation_rate=ve.get("formation"))
            self._fu_total_ve = tv
            self.fu_total.configure(text=f"{math.ceil(total * 10) / 10:.1f} L  ·  {math.ceil(tv)}% VE")
        self.fu_parts.configure(text="\n".join(f"{name}: {v:.2f} L" for name, v in parts)
                                + f"\n(consumption {per:.3f} L/lap — {self.fu_rate.get()})")
        game = self._game_fuel_estimate()
        if game:
            g = game[0]
            diff = (per - g) / g * 100
            self.fu_game.configure(
                text=f"The game's setup assumes {g:.3f} L/lap — you actually use {per:.3f} "
                     f"({diff:+.0f}%). With {total:.0f} L the game will show "
                     f"{total / g - total / per:.1f} laps more than you will actually drive."
                if abs(diff) >= 1 else f"The game's estimate ({g:.3f} L/lap) matches your consumption.")
        else:
            self.fu_game.configure(text="")

    # ================================================================ prowadzenie
    def _build_tab_handling(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  Handling  ")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Compare with session:", style="Muted.TLabel").pack(side="left")
        self.hd_cmp = tk.StringVar(value="(none)")
        self.hd_cmp_cb = ttk.Combobox(bar, textvariable=self.hd_cmp, width=46, state="readonly")
        self.hd_cmp_cb.pack(side="left", padx=(6, 14))
        self.hd_cmp_cb.bind("<<ComboboxSelected>>", lambda e: self._load_handling())
        self.hd_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="only phases with clear under/oversteer",
                        variable=self.hd_only, command=self._fill_handling).pack(side="left")
        self.hd_info = tk.Label(f, background=C_BG, foreground=C_MUTED, anchor="w",
                                justify="left", font=(FONT, 9))
        self.hd_info.pack(fill="x", pady=(0, 6))
        self.hd_cards = ttk.Frame(f)
        self.hd_cards.pack(fill="x", pady=(0, 8))
        box = self._card(f, padding=(8, 6))
        box.pack(fill="both", expand=True)
        cols = ("bal", "dbal", "vmin", "lat", "front", "lltd", "outs", "rh", "time", "dtime", "hint")
        self.hd_tree = ttk.Treeview(box, columns=cols, show="tree headings", selectmode="browse")
        self.hd_tree.heading("#0", text="Corner / phase")
        self.hd_tree.column("#0", width=170, stretch=False)
        for c, (text, width, anchor) in {
            "bal": ("Balance", 205, "w"), "dbal": ("Δ balance", 78, "center"),
            "vmin": ("v min", 58, "center"), "lat": ("Lat G", 52, "center"),
            "front": ("Front load", 86, "center"), "lltd": ("Front LLTD", 78, "center"),
            "outs": ("Outside", 64, "center"), "rh": ("Min ride height F/R", 110, "center"),
            "time": ("Time", 62, "center"), "dtime": ("Δ time", 66, "center"),
            "hint": ("Setup hint", 360, "w")}.items():
            self.hd_tree.heading(c, text=text)
            self.hd_tree.column(c, width=width, anchor=anchor, stretch=c == "hint")
        self.hd_tree.tag_configure("corner", font=(FONT, 10, "bold"), background=C_GROUP)
        self.hd_tree.tag_configure("us", background=lmu_theme.US_BG)
        self.hd_tree.tag_configure("os", background=lmu_theme.OS_BG)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.hd_tree.yview)
        self.hd_tree.configure(yscrollcommand=sb.set)
        self.hd_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.hd_tree.bind("<Double-1>", self._hd_double)
        ttk.Label(f, style="Muted.TLabel", wraplength=1150, justify="left",
                  text="Balance = average tyre slip angle front − rear: orange = understeer "
                       "(the front slides more), blue = oversteer. Front LLTD = how much "
                       "of the lateral load transfer goes to the front axle (more = more "
                       "understeer; tuned with anti-roll bars and springs). Δ = this session − "
                       "compared one (Δ balance + = more understeer, Δ time + = slower). Average of the 3 "
                       "fastest laps. Double-click a corner = show on the charts. Chassis "
                       "data is only from your car and only in new recordings.").pack(
            side="bottom", fill="x", pady=(6, 0), before=box)
        self.hd_data = {}
        self.hd_loading = set()
        self.hd_cmps = {}

    def _chassis_path(self, stem):
        p = RECORDS / f"{stem}.chassis.csv.gz"
        return p if p.exists() else None

    def _corner_names(self, info):
        out = []
        for z in (info.get("summary") or {}).get("braking") or []:
            if z.get("ref_start") is not None:
                out.append((z.get("corner", "?"), float(z["ref_start"])))
        return out

    def _handling_for(self, stem, then):
        """Wynik analizy prowadzenia sesji (z cache albo liczony w tle)."""
        if stem in self.hd_data:
            return self.hd_data[stem]
        info = self.sessions.get(stem)
        path = self._chassis_path(stem) if info else None
        if not path:
            return None
        if stem not in self.hd_loading:
            self.hd_loading.add(stem)
            tl = float(info["meta"].get("track_length_m") or 0) or (
                Analysis.load(info["outdir"]).track_len if info["summary"] else 0)
            names = self._corner_names(info)

            def work():
                try:
                    data = lmu_work.call("lmu_handling", "cached", path, tl, ANALYSIS / "_handling", names)
                except Exception as e:
                    data = {"error": f"{type(e).__name__}: {e}"}
                self.q.put(("handling_done", stem, data))

            threading.Thread(target=work, daemon=True).start()
        return "loading"

    def _handling_done(self, stem, data):
        self.hd_loading.discard(stem)
        self.hd_data[stem] = data
        if self.vnb.index(self.vnb.select()) == 6:
            self._load_handling()

    def _load_handling(self):
        info = self._info()
        if not info:
            return
        if info["kind"] == "track":
            return self._fill_handling_track(info)
        stem = info["stem"]
        # sesje do porownania: ten sam tor, maja dane podwozia
        self.hd_cmps = {}
        for st in sorted(self.tracks.get(info["track"], {}).get("stems", []),
                         key=lambda s: self.sessions[s]["dt"]):
            if st != stem and self._chassis_path(st):
                si = self.sessions[st]
                self.hd_cmps[f"{si['session']} {si['dt']:%d.%m %H:%M} — "
                             f"{self._used_setup_name(si)}"] = st
        self.hd_cmp_cb["values"] = ["(none)"] + list(self.hd_cmps)
        if self.hd_cmp.get() not in self.hd_cmps:
            self.hd_cmp.set("(none)")
        if not self._chassis_path(stem):
            self._hd_clear("This recording has no chassis data — only the newer recorder "
                           "writes it (your car only). Record the session again to see "
                           "under/oversteer and load-transfer analysis for every corner here.", C_WARN)
            return
        a = self._handling_for(stem, None)
        other = self.hd_cmps.get(self.hd_cmp.get())
        b = self._handling_for(other, None) if other else None
        if a == "loading" or b == "loading":
            self._hd_clear("Calculating handling from chassis data…", C_MUTED)
            return
        self._hd_cur = (a, b)
        self._fill_handling()

    def _used_setup_name(self, si):
        sets = self._session_setups(si["stem"])
        et, _ = self._best_lap_et(si)
        used = lmu_setup.setup_for_lap(sets, et)
        return (used.get("name") or "?") if used else "setup unknown"

    def _hd_clear(self, msg, color):
        self.hd_tree.delete(*self.hd_tree.get_children())
        for c in self.hd_cards.winfo_children():
            c.destroy()
        self.hd_cards.pack_forget()
        self.hd_info.configure(text=msg, foreground=color)

    def _hd_card(self, title, lines):
        if not self.hd_cards.winfo_ismapped():
            self.hd_cards.pack(fill="x", pady=(0, 8), before=self.hd_tree.master)
        card = self._card(self.hd_cards, padding=(14, 8))
        card.pack(side="left", padx=(0, 8), fill="y")
        tk.Label(card, text=title, background=C_CARD, foreground=C_TEXT,
                 font=(FONT, 10, "bold")).pack(anchor="w")
        for txt, col in lines:
            tk.Label(card, text=txt, background=C_CARD, foreground=col, font=(FONT, 9),
                     justify="left", anchor="w").pack(fill="x")

    def _fill_handling(self):
        cur = getattr(self, "_hd_cur", None)
        info = self._info()
        if not cur or not info or info["kind"] != "session":
            return
        a, b = cur
        self._hd_clear("", C_MUTED)
        if not a or a.get("error"):
            self.hd_info.configure(text=(a or {}).get("error", "No data."), foreground=C_WARN)
            return
        laps = ", ".join(fmt_lap(l["time"]) for l in a["laps"])
        txt = (f"Average of the {len(a['laps'])} fastest laps ({laps}) out of {a['all_laps']} complete"
               f"  ·  setup: {self._used_setup_name(info)}")
        if b and not b.get("error"):
            txt += f"   ⇄ comparison: {self.hd_cmp.get()}"
        self.hd_info.configure(text=txt, foreground=C_MUTED)
        H = lmu_handling
        # karty: balans ogolny, opony, przeswit
        lines = []
        for ph, lab in H.PHASES:
            vals = [c["phases"][ph].get("bal") for c in a["corners"] if c["phases"][ph].get("bal") is not None]
            v = statistics.fmean(vals) if vals else None
            col = C_TEXT if v is None or abs(v) < H.BAL_TH else (lmu_theme.ORANGE if v > 0 else C_ACCENT)
            lines.append((f"{lab}: {H.describe_bal(v)}", col))
        self._hd_card("Balance (average)", lines)
        ty = a["tyres"]
        tl = []
        n0 = lambda v, f: format(v, f) if v is not None else "—"
        for w, lab in zip(H.WH, ("FL", "FR", "RL", "RR")):
            t = ty[w]
            if t.get("t_in") is None:
                continue
            spread = t["t_in"] - t["t_out"]
            tl.append((f"{lab}: {t['t_in']:.0f} / {t['t_mid']:.0f} / {t['t_out']:.0f} °C  ·  "
                       f"{n0(t['press'], '.0f')} kPa  ·  camber {n0(t['camber'], '.1f')}°  "
                       f"(in−out {spread:+.0f})", C_TEXT))
        if tl:
            self._hd_card("Tyres: inner / middle / outer", tl)
        r = a["ride"]
        if r:
            self._hd_card("Ride height", [
            (f"minimum: front {r['min_f']:.1f} cm · rear {r['min_r']:.1f} cm", C_TEXT),
            (f"at top speed: front {r['fast_f']:.1f} · rear {r['fast_r']:.1f} cm "
             f"(rake {r['fast_r'] - r['fast_f']:+.1f})", C_TEXT),
            (f"bottoming (<0.4 cm): {r['bottom']:.0f} samples / lap",
             C_ERR if r["bottom"] > 5 else C_MUTED)])
        if any(c["phases"][ph].get("bal_src") == "steer" for c in a["corners"] for ph, _ in H.PHASES):
            self.hd_info.configure(text=self.hd_info.cget("text") + "\nGame recording: balance estimated "
                                   "from steering vs lateral g (no tyre slip angles in LMU's own telemetry).")
        pairs = H.match(a["corners"], b["corners"]) if b and not b.get("error") else {}
        t = self.hd_tree
        for c in a["corners"]:
            o = pairs.get(c["name"])
            dt = (c["time"] - o["time"]) if o else None
            worst = max(((ph, c["phases"][ph].get("bal")) for ph, _ in H.PHASES
                         if c["phases"][ph].get("bal") is not None),
                        key=lambda x: abs(x[1]), default=(None, None))
            rows = []
            for ph, lab in H.PHASES:
                p = c["phases"][ph]
                bal = p.get("bal")
                if self.hd_only.get() and (bal is None or abs(bal) < H.BAL_TH):
                    continue
                op = o["phases"][ph] if o else {}
                dbal = (bal - op["bal"]) if bal is not None and op.get("bal") is not None else None
                tag = () if bal is None or abs(bal) < H.BAL_TH else (("us",) if bal > 0 else ("os",))
                rows.append((lab, (
                    H.describe_bal(bal), f"{dbal:+.2f}°" if dbal is not None else "",
                    f"{p['vmin']:.0f}" if p.get("vmin") else "", f"{p['lat_g']:.2f}" if p.get("lat_g") else "",
                    f"{p['front']:.1f}%" if p.get("front") else "", f"{p['lltd']:.0f}%" if p.get("lltd") else "",
                    f"{p['outside']:.0f}%" if p.get("outside") else "",
                    f"{p['rh_f']:.1f} / {p['rh_r']:.1f}" if p.get("rh_f") is not None else "",
                    f"{p['t']:.2f}" if p.get("t") else "", "", p.get("hint", "")), tag))
            if self.hd_only.get() and not rows:
                continue
            cid = t.insert("", "end", iid=f"C|{c['name']}", open=True, tags=("corner",),
                           text=f"{c['name']}  {'↰' if c['dir'] == 'L' else '↱'}",
                           values=(f"{H.describe_bal(worst[1])} · {dict(H.PHASES)[worst[0]]}"
                                   if worst[0] else "",
                                   "", f"{c['vmin']:.0f}", "", "", "", "",
                                   "", f"{c['time']:.2f}",
                                   (f"{dt:+.3f}" if dt is not None else ""),
                                   f"{c['d0']:.0f}–{c['d1']:.0f} m"))
            for lab, vals, tag in rows:
                t.insert(cid, "end", text=f"   {lab}", values=vals, tags=tag)

    def _fill_handling_track(self, info):
        self._hd_clear("Your sessions on this track with chassis data — average balance on entry / "
                       "mid / exit and the setup. Double-click = open the session.", C_MUTED)
        self.hd_cmp_cb["values"] = ["(none)"]
        self.hd_cmp.set("(none)")
        t = self.hd_tree
        any_rows = False
        for st in sorted(info["stems"], key=lambda s: self.sessions[s]["dt"], reverse=True):
            if not self._chassis_path(st):
                continue
            si = self.sessions[st]
            data = self._handling_for(st, None)
            vals = ["…"] * 3
            if isinstance(data, dict) and not data.get("error"):
                vals = []
                for ph, _ in lmu_handling.PHASES:
                    v = [c["phases"][ph].get("bal") for c in data["corners"]
                         if c["phases"][ph].get("bal") is not None]
                    vals.append(lmu_handling.describe_bal(statistics.fmean(v) if v else None))
            any_rows = True
            t.insert("", "end", iid=f"S|{st}", text=f"{si['session']} {si['dt']:%d.%m %H:%M}",
                     values=(vals[0], "", "", "", "", "", "", "", "", "",
                             f"Your best {si.get('mine') or '—'}  ·  entry / mid / "
                             f"exit: {vals[0]} · {vals[1]} · {vals[2]}  ·  "
                             f"setup: {self._used_setup_name(si)}"))
        if not any_rows:
            self.hd_info.configure(text="No session on this track has chassis data yet "
                                        "(record a new session).", foreground=C_WARN)

    def _hd_double(self, e):
        iid = self.hd_tree.identify_row(e.y)
        if iid.startswith("S|") and self.lib.exists(iid[2:]):
            self.lib.selection_set(iid[2:])
            self.lib.see(iid[2:])
            return
        while iid and not iid.startswith("C|"):
            iid = self.hd_tree.parent(iid)
        cur = getattr(self, "_hd_cur", None)
        if not iid or not cur or not self.view:
            return
        c = next((c for c in cur[0]["corners"] if c["name"] == iid[2:]), None)
        if c:
            self.vnb.select(1)
            self.root.update_idletasks()
            self.chart.zoom_to(c["d0"] - 40, c["d1"] + 40)

    # ================================================================ setup
    def _build_tab_setup(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  Setup  ")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Setup:", font=(FONT, 10, "bold")).pack(side="left")
        self.su_pick = tk.StringVar()
        self.su_pick_cb = ttk.Combobox(bar, textvariable=self.su_pick, width=44, state="readonly")
        self.su_pick_cb.pack(side="left", padx=(6, 14))
        self.su_pick_cb.bind("<<ComboboxSelected>>", lambda e: self._fill_setup())
        ttk.Label(bar, text="compare with:", style="Muted.TLabel").pack(side="left")
        self.su_cmp = tk.StringVar(value="(none)")
        self.su_cmp_cb = ttk.Combobox(bar, textvariable=self.su_cmp, width=40, state="readonly")
        self.su_cmp_cb.pack(side="left", padx=(6, 10))
        self.su_cmp_cb.bind("<<ComboboxSelected>>", lambda e: self._fill_setup())
        self.su_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="differences only", variable=self.su_only,
                        command=self._fill_setup).pack(side="left")
        ttk.Button(bar, text="Setups folder", command=self._open_setup_dir).pack(side="right")
        ttk.Button(bar, text="Assign setup from file…",
                   command=self._assign_setup).pack(side="right", padx=(0, 8))
        self.su_info = tk.Label(f, background=C_BG, foreground=C_MUTED, anchor="w",
                                justify="left", font=(FONT, 9))
        self.su_info.pack(fill="x", pady=(0, 6))
        box = self._card(f, padding=(8, 6))
        box.pack(fill="both", expand=True)
        self.su_tree = ttk.Treeview(box, columns=("val", "cmp"), show="tree headings",
                                    selectmode="browse")
        self.su_tree.heading("#0", text="Parameter")
        self.su_tree.heading("val", text="This setup")
        self.su_tree.heading("cmp", text="Comparison")
        self.su_tree.column("#0", width=260, stretch=False)
        self.su_tree.column("val", width=300, anchor="w")
        self.su_tree.column("cmp", width=300, anchor="w")
        self.su_tree.tag_configure("grp", font=(FONT, 10, "bold"), background=C_GROUP)
        self.su_tree.tag_configure("diff", background=lmu_theme.DIFF)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.su_tree.yview)
        self.su_tree.configure(yscrollcommand=sb.set)
        self.su_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.su_tree.bind("<Double-1>", self._setup_hist_open)
        self.su_opts = {}     # etykieta -> sciezka .svm (wersje tej sesji)
        self.su_cmps = {}     # etykieta -> sciezka .svm (do porownania)

    def _session_setups(self, stem):
        info = self.sessions.get(stem)
        if not info:
            return []
        out = []
        for s in (info["meta"].get("setups") or []):
            p = RECORDS / s.get("file", "")
            if p.exists():
                out.append(dict(s, path=p))
        return out

    def _best_lap_et(self, info):
        """ET startu Twojego najlepszego okrazenia (z best_laps.csv analizy)."""
        import csv
        try:
            with open(info["outdir"] / "best_laps.csv", encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    if same_driver(r.get("driver"), info.get("player")):
                        return float(r["lap_start_et"]), float(r["lap_time_s"])
        except (OSError, ValueError, KeyError):
            pass
        return None, None

    def _setup_name(self, path):
        ps = lmu_setup.read(path)
        return lmu_setup.describe(ps) if ps else "?"

    def _load_setup(self):
        info = self._info()
        if not info:
            return
        self.su_opts, self.su_cmps = {}, {}
        if info["kind"] == "track":
            return self._fill_setup_history(info)
        sets = self._session_setups(info["stem"])
        et, lap = self._best_lap_et(info)
        used = lmu_setup.setup_for_lap(sets, et)
        pick = None
        for i, s in enumerate(sets, 1):
            when = "from start" if s.get("session_et") is None else f"from min {s['session_et'] / 60:.0f}"
            star = "  ★ best lap" if s is used and lap else ""
            lab = f"#{i} {when} — {s.get('name') or self._setup_name(s['path'])}{star}"
            self.su_opts[lab] = s["path"]
            if s is used:
                pick = lab
        self.su_pick_cb["values"] = list(self.su_opts)
        self.su_pick.set(pick or (list(self.su_opts)[0] if self.su_opts else ""))
        # do porownania: setupy z innych sesji na tym torze + zapisane setupy tego auta
        ps = lmu_setup.read(self.su_opts[self.su_pick.get()]) if self.su_opts else None
        tinfo = self.tracks.get(info["track"], {})
        for st in sorted(tinfo.get("stems", []), key=lambda s: self.sessions[s]["dt"]):
            if st == info["stem"]:
                continue
            for i, s in enumerate(self._session_setups(st), 1):
                si = self.sessions[st]
                self.su_cmps[f"{si['session']} {si['dt']:%d.%m %H:%M} #{i} — "
                              f"{s.get('name') or '?'}"] = s["path"]
        if ps:
            for e in sorted(lmu_setup.library(), key=lambda e: e["name"]):
                if lmu_setup.same_vehicle(e["vehicle"], ps["vehicle"]):
                    self.su_cmps[f"saved: {e['folder']} / {e['name']}"] = Path(e["path"])
        self.su_cmp_cb["values"] = ["(none)"] + list(self.su_cmps)
        if self.su_cmp.get() not in self.su_cmps:
            self.su_cmp.set("(none)")
        if not sets:
            self.su_info.configure(
                text="This recording has no saved setup (recorded with an older version). New recordings "
                     "save it automatically. You can assign a setup manually: “Assign setup from file…”.",
                foreground=C_WARN)
        else:
            txt = (f"Setup from the game (TempModFile.svm) saved while recording · {len(sets)} version"
                   f"{'' if len(sets) == 1 else 's'} in this session.")
            if lap:
                txt += f"  ★ = setup used on your best lap ({fmt_lap(lap)})."
            veh = ps["vehicle"] if ps else ""
            if veh:
                txt += f"  Car in setup: {veh}."
            self.su_info.configure(text=txt, foreground=C_MUTED)
        self._fill_setup()

    def _fill_setup(self):
        t = self.su_tree
        t.delete(*t.get_children())
        t.configure(columns=("val", "cmp"), show="tree headings")
        t.heading("#0", text="Parameter")
        t.heading("val", text="This setup")
        t.heading("cmp", text="Comparison")
        path = self.su_opts.get(self.su_pick.get())
        if not path:
            return
        ps = lmu_setup.read(path)
        other = lmu_setup.read(self.su_cmps[self.su_cmp.get()]) if self.su_cmp.get() in self.su_cmps else None
        t.heading("cmp", text="Comparison" if not other else self.su_cmp.get()[:48])
        groups, ndiff = {}, 0
        for grp, lab, val, oval, changed in lmu_setup.rows(ps, other):
            ndiff += changed
            if self.su_only.get() and other and not changed:
                continue
            if grp not in groups:
                groups[grp] = t.insert("", "end", text=grp, open=True, tags=("grp",))
            t.insert(groups[grp], "end", text=lab, values=(val, oval),
                     tags=("diff",) if changed else ())
        if other:
            self.su_info.configure(text=self.su_info.cget("text").split("   ⇄")[0]
                                   + f"   ⇄ differences: {ndiff}")

    def _fill_setup_history(self, info):
        t = self.su_tree
        t.delete(*t.get_children())
        t.configure(columns=("best", "setup"), show="tree headings")
        t.heading("#0", text="Session")
        t.heading("best", text="Your best (position)")
        t.heading("setup", text="Setup on the best lap")
        t.column("best", width=200, anchor="center")
        t.column("setup", width=420, anchor="w")
        self.su_pick_cb["values"] = []
        self.su_pick.set("")
        self.su_cmp_cb["values"] = ["(none)"]
        self.su_cmp.set("(none)")
        for st in sorted(info["stems"], key=lambda s: self.sessions[s]["dt"], reverse=True):
            si = self.sessions[st]
            sets = self._session_setups(st)
            et, _ = self._best_lap_et(si)
            used = lmu_setup.setup_for_lap(sets, et)
            name = (used.get("name") or self._setup_name(used["path"])) if used else "— not saved"
            t.insert("", "end", iid=f"S|{st}", text=f"{si['session']}  ·  {si['dt']:%d.%m %H:%M}",
                     values=(si.get("mine") or "—", name))
        self.su_info.configure(text="Your sessions on this track and the setup from the best lap. "
                                    "Double-click = open the session.", foreground=C_MUTED)

    def _setup_hist_open(self, e):
        iid = self.su_tree.identify_row(e.y)
        if iid.startswith("S|") and self.lib.exists(iid[2:]):
            self.lib.selection_set(iid[2:])
            self.lib.see(iid[2:])
            self.root.after(50, lambda: self.vnb.select(5))

    def _assign_setup(self):
        info = self._info()
        if not info or info["kind"] != "session":
            return
        folder = lmu_setup.track_folder(info["track"])
        path = filedialog.askopenfilename(
            title="Pick the setup used in this session", initialdir=str(folder) if folder else None,
            filetypes=[("LMU setup", "*.svm"), ("All files", "*.*")])
        if not path:
            return
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
        sets = self._session_setups(info["stem"])
        fname = f"{info['stem']}.setup{len(sets) + 1}.svm"
        (RECORDS / fname).write_text(text, encoding="utf-8")
        meta = info["meta"]
        entry = {"file": fname, "session_et": None, "manual": True, "name": Path(path).stem,
                 "vehicle": lmu_setup.parse(text)["vehicle"]}
        if sets:
            entry["session_et"] = 0.0
        meta["setups"] = [s for s in (meta.get("setups") or [])] + [entry]
        mpath = info["path"].with_name(info["path"].name[:-7] + ".metadata.json")
        mpath.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        self.log(f"setup assigned: {Path(path).name} -> {info['stem']}")
        self._load_setup()

    def _open_setup_dir(self):
        info = self._info()
        folder = lmu_setup.track_folder(info["track"]) if info else None
        if folder:
            self._open_path(folder)
        else:
            messagebox.showinfo("Setup", "LMU folder not found (UserData/player/Settings).")

    # ================================================================ klasy i auta
    def _cls_arg(self):
        return "all" if self.cls_mode.get() == "all classes" else "mine"

    def _build_tab_classes(self):
        f = ttk.Frame(self.vnb, padding=8)
        self.vnb.add(f, text="  Classes & cars  ")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 8))
        self.cls_group = tk.StringVar(value=self.settings.get("cls_group", "class"))
        self.cls_show = tk.StringVar(value=self._opt("cls_show", "all classes", ("all classes", "my class")))
        self.cls_ref = tk.StringVar(value=self._opt("cls_ref", "class leader",
                                                     ("me (you)", "class leader", "class best sectors")))
        self.cls_view = tk.StringVar(value=self._opt("cls_view", "time + gap",
                                                      ("time + gap", "gap only", "times only")))
        if self.cls_group.get() not in ("class", "class → car model", "class → team"):
            self.cls_group.set("class")
        for label, var, vals, w in (("Group:", self.cls_group,
                                     ["class", "class → car model", "class → team"], 17),
                                    ("Show:", self.cls_show, ["all classes", "my class"], 14),
                                    ("Sectors:", self.cls_view,
                                     ["time + gap", "gap only", "times only"], 13),
                                    ("gap to:", self.cls_ref,
                                     ["me (you)", "class leader", "class best sectors"], 24)):
            ttk.Label(bar, text=label, style="Muted.TLabel").pack(side="left", padx=(0, 6))
            cb = ttk.Combobox(bar, textvariable=var, values=vals, width=w, state="readonly")
            cb.pack(side="left", padx=(0, 14))
            cb.bind("<<ComboboxSelected>>", lambda e: (self._fill_classes(), self.save_settings()))
        self.cls_info = ttk.Label(bar, style="Muted.TLabel", text="")
        self.cls_info.pack(side="left")
        self.cls_cards = ttk.Frame(f)
        self.cls_cards.pack(fill="x", pady=(0, 8))
        box = self._card(f, padding=(8, 6))
        box.pack(fill="both", expand=True)
        cols = ("pos", "driver", "car", "best", "gap", "pct", "d1", "d2", "d3", "s1", "s2", "s3",
                "ideal", "laps", "sess")
        self.cls_tree = ttk.Treeview(box, columns=cols, show="tree headings", selectmode="browse")
        self.cls_tree.heading("#0", text="Class / car")
        self.cls_tree.column("#0", width=150, stretch=False)
        for c, (text, width, anchor) in {
            "pos": ("#", 34, "center"), "driver": ("Driver", 190, "w"),
            "car": ("Car / team", 210, "w"), "best": ("Best", 82, "center"),
            "gap": ("Gap", 70, "center"), "pct": ("%", 54, "center"),
            "d1": ("Δ S1", 74, "center"), "d2": ("Δ S2", 74, "center"), "d3": ("Δ S3", 74, "center"),
            "s1": ("S1", 62, "center"), "s2": ("S2", 62, "center"), "s3": ("S3", 62, "center"),
            "ideal": ("Ideal", 82, "center"), "laps": ("Laps", 72, "center"),
            "sess": ("Session", 120, "w")}.items():
            self.cls_tree.heading(c, text=text)
            self.cls_tree.column(c, width=width, anchor=anchor, stretch=c in ("driver", "car"))
        self.cls_tree.tag_configure("grp", font=(FONT, 10, "bold"), background=C_GROUP)
        self.cls_tree.tag_configure("sub", font=(FONT, 10, "bold"))
        self.cls_tree.tag_configure("me", background=C_ME)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.cls_tree.yview)
        self.cls_tree.configure(yscrollcommand=sb.set)
        self.cls_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.cls_tree.bind("<Double-1>", lambda e: self._cls_compare())
        ttk.Label(f, style="Muted.TLabel", wraplength=1100, justify="left",
                  text="Best laps according to the game, separately for each class (Hypercar / LMP2 / "
                       "GT3…). On a track row: aggregated over all sessions on this track. "
                       "S1–S3 = sectors of the best lap, Ideal = sum of the best "
                       "sectors. Double-click a driver = compare with them on the charts (if they are "
                       "in the analysis).").pack(side="bottom", fill="x", pady=(6, 0), before=box)
        self.cls_data = {}
        self.cls_loading = set()

    def _load_classes(self):
        info = self._info()
        if not info:
            return
        key = self.current
        if key in self.cls_data:
            return self._fill_classes()
        self.cls_info.configure(text="Calculating best times…")
        if key in self.cls_loading:
            return
        self.cls_loading.add(key)
        stems = info["stems"] if info["kind"] == "track" else [info["stem"]]
        jobs = [(self.sessions[s]["path"],
                 f"{self.sessions[s]['session']} {self.sessions[s]['dt']:%d.%m %H:%M}",
                 self.sessions[s].get("player"), s, self.sessions[s]["track"])
                for s in stems if s in self.sessions and not self.sessions[s].get("archived")]

        def work():
            out, players = [], set()
            for path, label, pl, stem, track in jobs:
                try:
                    rows = lmu_work.call("lmu_classes", "best_laps", path, ANALYSIS / "_best")
                    # sektory wszystkich kierowcow z pliku wynikow LMU (tez dla starszych nagran)
                    rows = lmu_classes.enrich(rows, lmu_results.for_recording(stem, track))
                    out.append((label, rows))
                    if pl:
                        players.add(pl)
                except Exception as e:
                    self.q.put(("log", f"classes: {path.name}: {e}"))
            self.q.put(("classes_done", key, lmu_classes.merge(out), players, len(out)))

        threading.Thread(target=work, daemon=True).start()

    def _classes_done(self, key, rows, players, nsess):
        self.cls_loading.discard(key)
        self.cls_data[key] = (rows, players, nsess)
        if key == self.current:
            self._fill_classes()

    def _is_me(self, e, players):
        pl = self.player_var.get().strip()
        return bool(e.get("player") or any(same_driver(e["driver"], p) for p in players)
                    or (pl and same_driver(e["driver"], pl)))

    def _fill_classes(self):
        t = self.cls_tree
        t.delete(*t.get_children())
        for c in self.cls_cards.winfo_children():
            c.destroy()
        got = self.cls_data.get(self.current)
        if not got:
            return
        rows, players, nsess = got
        by_cls = {}
        for e in rows:
            by_cls.setdefault(e.get("cls") or "?", []).append(e)
        my_cls = {e.get("cls") or "?" for e in rows if self._is_me(e, players)}
        order = sorted(by_cls, key=lambda c: (c not in my_cls, lmu_classes.class_rank(c), c))
        if self.cls_show.get() == "my class" and my_cls:
            order = [c for c in order if c in my_cls]
        fmt_s = lambda v: f"{v:.3f}" if v else ""
        grp = self.cls_group.get()
        sub = grp != "class"
        to_best = self.cls_ref.get() == "class best sectors"
        to_me = self.cls_ref.get() == "me (you)"
        KS = ("s1", "s2", "s3")

        view = self.cls_view.get()

        def sec_deltas(e, ref):
            """Strata w kazdym sektorze; najwieksza oznaczona ▲."""
            if not e.get("s1") or None in ref:
                return ["", "", ""]
            ds = [(r - e[k]) if mine_ref else (e[k] - r) for k, r in zip(KS, ref)]
            worst = max(range(3), key=lambda i: ds[i])
            return [("—" if abs(d) < 0.0005 else f"{d:+.3f}") + (" ▲" if i == worst and d > 0.05 else "")
                    for i, d in enumerate(ds)]

        def sec_cells(e, ref):
            """Kolumny S1-S3: sam czas albo (tryb laczony) czas + strata w nawiasie."""
            times = [fmt_s(e.get(k)) for k in KS]
            if view != "time + gap":
                return times
            ds = sec_deltas(e, ref)
            return [f"{t}  ({d})" if t and d and d != "—" else t for t, d in zip(times, ds)]

        for cls in order:
            arr = sorted(by_cls[cls], key=lambda e: e["best"])
            lead = arr[0]["best"]
            bs = [min((e[k] for e in arr if e.get(k)), default=None) for k in KS]
            me = next(((i, e) for i, e in enumerate(arr, 1) if self._is_me(e, players)), None)
            mine_ref = bool(to_me and me)
            if mine_ref:
                ref, base_t = [me[1].get(k) for k in KS], me[1]["best"]
            else:
                ref, base_t = (bs if to_best else [arr[0].get(k) for k in KS]), lead
            # karta podsumowania klasy
            card = self._card(self.cls_cards, padding=(14, 8))
            card.pack(side="left", padx=(0, 8))
            tk.Label(card, text=lmu_classes.class_label(cls), background=C_CARD, foreground=C_TEXT,
                     font=(FONT, 11, "bold")).pack(anchor="w")
            tk.Label(card, text=f"{len(arr)} cars · best {fmt_lap(lead)} "
                                f"({short_name(arr[0]['driver'], 18)})",
                     background=C_CARD, foreground=C_MUTED, font=(FONT, 9)).pack(anchor="w")
            if me:
                gap = me[1]["best"] - lead
                tk.Label(card, text=f"You: P{me[0]} · {fmt_lap(me[1]['best'])} · "
                                    + ("fastest in class" if gap < 1e-4 else
                                       f"+{gap:.3f} s ({gap / lead * 100:.2f}%)"),
                         background=C_CARD, foreground=C_OK if gap < 1e-4 else C_ACCENT,
                         font=(FONT, 9, "bold")).pack(anchor="w")
                e = me[1]
                lref = bs if to_best else [arr[0].get(k) for k in KS]
                if e.get("s1") and None not in lref:
                    ds = [e[k] - r for k, r in zip(KS, lref)]
                    worst = max(range(3), key=lambda i: ds[i])
                    row = tk.Frame(card, background=C_CARD)
                    row.pack(anchor="w", pady=(2, 0))
                    for i, d in enumerate(ds):
                        tk.Label(row, text=f"S{i + 1} {d:+.3f}", background=C_CARD,
                                 foreground=C_ERR if (i == worst and d > 0.05) else
                                 (C_OK if d <= 0.0005 else C_TEXT),
                                 font=(FONT, 9, "bold" if i == worst and d > 0.05 else "normal")
                                 ).pack(side="left", padx=(0, 10))
                    if e.get("ideal"):
                        tk.Label(card, text=f"Your ideal lap: {fmt_lap(e['ideal'])} "
                                            f"({e['ideal'] - e['best']:+.3f})",
                                 background=C_CARD, foreground=C_MUTED, font=(FONT, 9)).pack(anchor="w")
            gid = f"C|{cls}"
            t.insert("", "end", iid=gid, open=True, tags=("grp",),
                     text=f"{lmu_classes.class_label(cls)}  ·  {len(arr)}",
                     values=("", "", "", fmt_lap(lead), "", "", "", "", "",
                             fmt_s(bs[0]), fmt_s(bs[1]), fmt_s(bs[2]),
                             fmt_lap(sum(bs)) if None not in bs else "", "", ""))
            parents = {}
            if sub:
                groups = {}
                for e in arr:
                    key = (e.get("model") or lmu_classes.team_of(e["vehicle"])) if grp == "class → car model" \
                        else lmu_classes.team_of(e["vehicle"])
                    groups.setdefault(key, []).append(e)
                for tn, te in sorted(groups.items(), key=lambda kv: kv[1][0]["best"]):
                    pid = f"{gid}|{tn}"
                    mine = any(self._is_me(e, players) for e in te)
                    t.insert(gid, "end", iid=pid, open=True,
                             tags=("sub",) + (("me",) if mine else ()),
                             text=f"{tn}  ·  {len(te)}",
                             values=("", "", "", fmt_lap(te[0]["best"]),
                                     (f"{base_t - te[0]['best']:+.3f}" if mine_ref else
                                      f"+{te[0]['best'] - lead:.3f}")
                                     if abs(te[0]["best"] - base_t) > 1e-4 else "—",
                                     "", *sec_deltas(te[0], ref), *sec_cells(te[0], ref),
                                     "", "", ""))
                    for e in te:
                        parents[id(e)] = pid
            for i, e in enumerate(arr, 1):
                gap = (base_t - e["best"]) if mine_ref else (e["best"] - lead)
                mine = self._is_me(e, players)
                t.insert(parents.get(id(e), gid), "end", tags=("me",) if mine else (),
                         values=(i, short_name(e["driver"], 28) + ("  (you)" if mine else ""),
                                 e["vehicle"], fmt_lap(e["best"]),
                                 "—" if abs(gap) < 1e-4 else f"{gap:+.3f}",
                                 "" if abs(gap) < 1e-4 else f"{gap / base_t * 100:+.2f}",
                                 *sec_deltas(e, ref), *sec_cells(e, ref),
                                 fmt_lap(e["ideal"]) if e.get("ideal") else "", e.get("laps") or "",
                                 e.get("session", "")))
        has_sec = any(e.get("s1") or e.get("ideal") for e in rows)
        hide = set() if has_sec else {"d1", "d2", "d3", "s1", "s2", "s3", "ideal"}
        if view == "time + gap":
            hide |= {"d1", "d2", "d3"}
        elif view == "gap only":
            hide |= {"s1", "s2", "s3"}
        if nsess <= 1:
            hide.add("sess")
        t.configure(displaycolumns=[c for c in t["columns"] if c not in hide])
        wide = view == "time + gap"
        for i, k in enumerate(KS, 1):
            t.column(k, width=round((150 if wide else 62) * self.scale))
            t.heading(k, text=f"S{i}" + (("  (you vs them)" if to_me else "  (gap)") if wide else ""))
        for i in (1, 2, 3):
            t.heading(f"d{i}", text=f"Δ S{i}" + (" you vs them" if to_me else
                                                 (" to best" if to_best else "")))
        t.heading("gap", text="You vs them" if to_me else "Gap")
        t.heading("pct", text="%")
        self.cls_info.configure(
            text=f"{len(rows)} drivers · {len(by_cls)} class(es) · "
                 + (f"aggregated from {nsess} sessions" if nsess > 1 else "1 session")
                 + ("  ·  relative to you: + = how much you lose to them, − = how much faster you are"
                    if to_me else ""))

    def _cls_compare(self):
        sel = self.cls_tree.selection()
        if not sel or not self.view:
            return
        name = str(self.cls_tree.set(sel[0], "driver")).split("  (")[0]
        if not name:
            return
        hit = next((n for n in self.view.drivers
                    if short_name(n, 28) == name or same_driver(n, name)), None)
        if not hit:
            self.set_status(f"{name} is not in this analysis — increase “max” or change the filter "
                            f"and analyze again.")
            return
        focus, _ = self._compare_pair()
        if hit == focus:
            return
        self._cmp_set(self.focus_var, focus)
        self._cmp_set(self.base_var, hit)
        self._on_compare()
        self.vnb.select(1)

    def _bind_keys(self):
        self.root.bind("<F9>", lambda e: self.toggle_recording())
        self.root.bind("<F5>", lambda e: self.refresh_library())
        self.root.bind("<Control-l>", lambda e: self.toggle_log())
        self.root.bind("<Configure>", self._fit_height, add="+")
        self.root.bind("<F11>", lambda e: self.toggle_fullscreen())
        self.root.bind("<Escape>", lambda e: self.fullscreen and self.toggle_fullscreen())
        ttk.Style().layout("Full.TNotebook.Tab", [])

    def toggle_fullscreen(self):
        """Same wykresy + mapa na calym ekranie (F11 / Esc)."""
        if not self.fullscreen and not self.view:
            return
        self.fullscreen = not self.fullscreen
        if self.fullscreen:
            self.vnb.select(1)
            self._log_before_full = self.log_visible
            if self.log_visible:
                self.toggle_log(save=False)
            for w in (self.header, self.header_line, self.recwrap, self.v_top):
                w.pack_forget()
            self.main_nb.select(0)
            self.body.forget(self.left_pane)
            self.main_nb.pack_configure(padx=4, pady=4)
            self.v_body.pack_configure(pady=0)
            self.nav.pack_forget()
            self.btn_full.configure(text="✕ Exit full screen (Esc)")
            self.root.attributes("-fullscreen", True)
        else:
            self.root.attributes("-fullscreen", False)
            self.header.pack(fill="x", side="top", before=self.main_nb)
            self.header_line.pack(fill="x", side="top", after=self.header)
            self.recwrap.pack(fill="x", side="top", before=self.main_nb)
            self.body.insert(0, self.left_pane, weight=1)
            self.main_nb.pack_configure(padx=14, pady=(6, 4))
            self.v_top.pack(fill="x", before=self.v_body)
            self.v_body.pack_configure(pady=(8, 0))
            self.nav.pack(fill="x", before=self.vnb)
            self.btn_full.configure(text="⛶ Full screen")
            self.root.after_idle(self._place_sash)
            if getattr(self, "_log_before_full", False) and not self.log_visible:
                self.toggle_log(save=False)

    # ================================================================ ustawienia / log / stan
    def save_settings(self):
        try:
            data = {
                "player": self.player_var.get().strip(),
                "player_lap": int(self.player_lap_var.get() or 1),
                "filter": self.filter_var.get(),
                "top": int(self.top_var.get() or 8),
                "auto_analyze": bool(self.auto_analyze_var.get()),
                "map_delta": bool(self.map_delta_var.get()),
                "hz": self.hz_var.get(),
                **{k: self.settings[k] for k in ("theme", "lang", "reopen", "auto_update") if k in self.settings},
                "replay_speed": self.replay.speed.get(),
                "sash": self._sash,
                **self.laps_tab.settings(),
                **self.strategy.settings(),
                "seg_mode": self.chart.seg_mode.get(),
                "cls_mode": self.cls_mode.get(),
                "voice_on": bool(self.voice_on.get()),
                "co_top": self.co_top.get(),
                "fu_mode": self.fu_mode.get(), "fu_laps": self.fu_laps.get(),
                "fu_min": self.fu_min.get(), "fu_margin": self.fu_margin.get(),
                "fu_rate": self.fu_rate.get(), "fu_src": self.fu_src.get(),
                "fu_inlap": bool(self.fu_inlap.get()), "fu_form": bool(self.fu_form.get()),
                "cls_group": self.cls_group.get(),
                "cls_show": self.cls_show.get(),
                "cls_ref": self.cls_ref.get(),
                "cls_view": self.cls_view.get(),
                "seg_sort": self.chart.seg_sort.get(),
                "log_visible": self.log_visible,
                "selected": self.current,
                "copilot": self.settings.get("copilot", {}),
                "briefing": self.settings.get("briefing", {}),
                "brakeassist": self.settings.get("brakeassist", {}),
                "line_styles": self.settings.get("line_styles", {}),
                "corner_sessions": self.settings.get("corner_sessions", {}),
            }
            SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return True
        except Exception as e:
            self.log(f"Could not save: {e}")
            return False

    def toggle_log(self, save=True):
        self.log_visible = not self.log_visible
        if self.log_visible:
            # przed main_nb: spakowany po nim nie dostalby miejsca (np. po wyjsciu z pelnego ekranu)
            self.logf.pack(side="bottom", fill="x", **({"before": self.main_nb} if hasattr(self, "main_nb") else {}))
            self.btn_log.configure(text="Hide log ▴")
        else:
            self.logf.pack_forget()
            self.btn_log.configure(text="Show log ▾")
        if save:
            self.save_settings()

    def log(self, text):
        ts = datetime.now().strftime("%H:%M:%S")
        low = text.lower()
        tag = "err" if ("error" in low or "traceback" in low or "failed" in low
                        or "could not" in low) else ""
        if "report ready" in low or "saved:" in low or text.startswith("[OK]"):
            tag = "ok"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{ts}] {lmu_i18n.tr(text)}\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def set_status(self, text):
        self.status.configure(text=text)

    def _recording(self):
        return bool(self.rec_proc and self.rec_proc.poll() is None)

    def _update_pill(self):
        if self._recording():
            self.pill.configure(text="● REC", style="PillRec.TLabel")
        elif self.busy:
            self.pill.configure(text="● " + self.busy.upper() + "…", style="PillWarn.TLabel")
        else:
            self.pill.configure(text="● READY", style="PillOk.TLabel")
        if self.busy:
            if not self.progress.winfo_ismapped():
                self.progress.pack(side="right", padx=(0, 12))
                self.progress.start(12)
        elif self.progress.winfo_ismapped():
            self.progress.stop()
            self.progress.pack_forget()

    def _set_busy(self, label):
        self.busy = label
        self._update_pill()
        self._update_actions()
        self.btn_probe.configure(state="disabled" if (label or self._recording()) else "normal")
        missing = any(self._needs_analysis(r) for r in self.sessions.values())
        self.btn_batch.configure(state="normal" if (missing and not label) else "disabled")
        if hasattr(self, "btn_import"):
            self.btn_import.configure(state="disabled" if label else "normal")

    # ================================================================ biblioteka: dane
    def _scan(self):
        self.sessions.clear()
        self.tracks.clear()
        self.hidden_small = 0
        players = []
        with os.scandir(RECORDS) as it:         # Windows podaje rozmiar i date razem z lista plikow
            files = {e.name: e for e in it}
        for name, entry in files.items():
            if not name.endswith(".csv.gz") or name.endswith(".chassis.csv.gz"):
                continue                        # dane podwozia to nie osobna sesja
            p, st, about = RECORDS / name, entry.stat(), files.get(name[:-7] + ".metadata.json")
            meta = read_json(RECORDS / about.name, about.stat()) if about else {}
            if meta.get("player"):
                players.append((st.st_mtime, meta["player"]))
            if st.st_size < MIN_RECORD_BYTES:
                self.hidden_small += 1
                continue
            stem = p.name[:-7]
            outdir = ANALYSIS / stem
            summ = read_json(outdir / "summary.json")
            try:
                dt = datetime.fromisoformat(meta["started_at"])
            except Exception:
                dt = datetime.fromtimestamp(st.st_mtime)
            sess = meta.get("session")
            if not sess:
                try:
                    sess = SESSION_NAMES.get(int(meta.get("session_id")),
                                             str(meta.get("session_id")))
                except Exception:
                    sess = "?"
            drivers = summ.get("drivers") or []
            player = meta.get("player")
            mine = next(((i, d) for i, d in enumerate(drivers, 1)
                         if same_driver(d.get("name"), player)), None)
            track = meta.get("track") or "?"
            self.sessions[stem] = {
                "kind": "session", "path": p, "meta": meta, "outdir": outdir, "stem": stem,
                "summary": summ, "dt": dt, "track": track, "session": sess,
                "no_laps": not summ and (outdir / "no_laps.json").exists(),
                "cls": track_analysis.player_class(meta),
                "cars": len(meta.get("vehicles") or []), "size": st.st_size / 1e6,
                "demo": bool(meta.get("synthetic")), "player": player,
                "best": fmt_lap(drivers[0].get("lap_time_s")) if drivers else "",
                "mine": (f"{fmt_lap(mine[1].get('lap_time_s'))} "
                         f"P{mine[1].get('position') or mine[0]}") if mine else "",
            }
            self.tracks.setdefault(track, {"stems": [], "track": track})["stems"].append(stem)
        # sesje, ktorych surowe nagranie usunieto (zakladka Stats), ale analiza zostala
        for mp in RECORDS.glob("*.metadata.json"):
            stem = mp.name[:-len(".metadata.json")]
            if stem in self.sessions or (RECORDS / f"{stem}.csv.gz").exists():
                continue
            outdir = ANALYSIS / stem
            summ = read_json(outdir / "summary.json")
            if not summ:
                continue
            meta = read_json(mp)
            try:
                dt = datetime.fromisoformat(meta["started_at"])
            except Exception:
                dt = datetime.fromtimestamp(mp.stat().st_mtime)
            sess = meta.get("session") or SESSION_NAMES.get(meta.get("session_id"), "?")
            drivers = summ.get("drivers") or []
            player = meta.get("player")
            mine = next(((i, d) for i, d in enumerate(drivers, 1)
                         if same_driver(d.get("name"), player)), None)
            track = meta.get("track") or "?"
            self.sessions[stem] = {
                "kind": "session", "path": RECORDS / f"{stem}.csv.gz", "meta": meta,
                "outdir": outdir, "stem": stem, "summary": summ, "dt": dt, "track": track,
                "session": sess, "cars": len(meta.get("vehicles") or []), "size": 0.0,
                "cls": track_analysis.player_class(meta),
                "demo": bool(meta.get("synthetic")), "player": player, "archived": True,
                "best": fmt_lap(drivers[0].get("lap_time_s")) if drivers else "",
                "mine": (f"{fmt_lap(mine[1].get('lap_time_s'))} "
                         f"P{mine[1].get('position') or mine[0]}") if mine else "",
            }
            self.tracks.setdefault(track, {"stems": [], "track": track})["stems"].append(stem)
        # Tor -> Klasa: sesje, w ktorych jechales dana klasa (analiza i postep osobno dla klasy)
        self.classes = {}
        for stem, r in self.sessions.items():
            key = (r["track"], r["cls"] or "")
            g = self.classes.setdefault(key, {"kind": "track", "track": key[0], "cls": key[1],
                                              "stems": []})
            g["stems"].append(stem)
        for (track, cls), g in self.classes.items():
            g["outdir"] = ANALYSIS / f"track_{track_slug(track)}__{track_slug(cls or 'unknown')}"
            g["summary"] = read_json(g["outdir"] / "summary.json")
            g["last"] = max(self.sessions[s]["dt"] for s in g["stems"])
            mine = [self.sessions[s]["mine"] for s in g["stems"] if self.sessions[s]["mine"]]
            g["mine"] = min(mine, key=lambda m: m.split()[0]) if mine else ""
            g["best"] = min((self.sessions[s]["best"] for s in g["stems"] if self.sessions[s]["best"]),
                            default="")
        for track, t in self.tracks.items():
            t["kind"] = "track"
            t["outdir"] = ANALYSIS / f"track_{track_slug(track)}"
            t["summary"] = read_json(t["outdir"] / "summary.json")
            t["last"] = max(self.sessions[s]["dt"] for s in t["stems"])
            drivers = t["summary"].get("drivers") or []
            pl = t["summary"].get("player") or self.player_var.get()
            mine = next(((i, d) for i, d in enumerate(drivers, 1)
                         if same_driver(d.get("name"), pl)), None)
            t["best"] = fmt_lap(drivers[0].get("lap_time_s")) if drivers else ""
            t["mine"] = f"{fmt_lap(mine[1].get('lap_time_s'))} P{mine[0]}" if mine else ""
        self.player_combo["values"] = sorted({n for _, n in players})
        if not self.player_var.get().strip() and players:
            self.player_var.set(max(players)[1])

    def refresh_library(self, select=None):
        select = select or self.current
        self.cls_data.clear()
        self.fu_data.clear()
        self.laps_tab.reset()
        self.strategy.reset()
        self._scan()
        self._fill_library()
        if select and self.lib.exists(select):
            self._select(select)
        elif self.lib.get_children():
            first = self.lib.get_children()[0]
            kids = self.lib.get_children(first)
            self._select(kids[0] if kids else first)
        else:
            self.lib.selection_set(())
            self._on_lib_select()

    def _select(self, iid):
        parent = self.lib.parent(iid)
        while parent:
            self.lib.item(parent, open=True)
            parent = self.lib.parent(parent)
        self.lib.selection_set(iid)
        self.lib.focus(iid)
        self.lib.see(iid)
        self._on_lib_select()

    def _search_soon(self):
        """Lista odswieza sie po krotkiej przerwie w pisaniu, a nie po kazdej literze."""
        if self._search_job:
            self.root.after_cancel(self._search_job)
        self._search_job = self.root.after(120, self._fill_library)

    def _lib_row(self, parent, s):
        r = self.sessions[s]
        tags = ["demo"] if r["demo"] else (["new"] if not r["summary"] else [])
        label = f"{r['session']} · {r['dt']:%d.%m %H:%M}"
        if r["meta"].get("source") == "lmu_telemetry":
            label = f"{r['session']} · {r['dt']:%d.%m %H:%M} · game"
        if r.get("archived"):
            label += " · analysis only"
            tags = ["demo"]
        elif r.get("no_laps"):
            label += " · no full lap"
            tags = ["demo"]
        self.lib.insert(parent, "end", iid=s, text=label, tags=tags, values=(
            r["best"], r["mine"], "✓" if r["summary"] else ("–" if r.get("no_laps") else "•")))

    def _fill_library(self):
        self._search_job = None
        if not hasattr(self, "lib"):
            return
        sel = self.current
        closed = {i for t in self.lib.get_children() for i in (t, *self.lib.get_children(t))
                  if not self.lib.item(i, "open")}
        self.lib.delete(*self.lib.get_children())
        q = self._query()
        sf = self.sess_filter.get()
        shown = 0
        for track, t in sorted(self.tracks.items(), key=lambda kv: kv[1]["last"], reverse=True):
            stems = []
            for s in sorted(t["stems"], key=lambda s: self.sessions[s]["dt"], reverse=True):
                r = self.sessions[s]
                if sf != "all" and r["session"] != sf:
                    continue
                if q and q not in track.lower() and not any(
                        q in (v.get("driver") or "").lower()
                        for v in r["meta"].get("vehicles") or []):
                    continue
                stems.append(s)
            if not stems:
                continue
            tid = "T|" + track
            self.lib.insert("", "end", iid=tid, text=f" {track}", tags=("track",),
                            open=tid not in closed,
                            values=(t["best"], t["mine"], "✓" if t["summary"] else ""))
            by_cls = {}
            for s in stems:
                by_cls.setdefault(self.sessions[s]["cls"] or "", []).append(s)
            # klasy: najczesciej jezdzona na gorze
            for cls, cstems in sorted(by_cls.items(), key=lambda kv: -len(kv[1])):
                g = self.classes[(track, cls)]
                cid = f"C|{track}|{cls}"
                self.lib.insert(tid, "end", iid=cid, open=cid not in closed, tags=("cls",),
                                text=f" {cls or 'unknown class'}   ·  {len(cstems)}",
                                values=(g["best"], g["mine"], "✓" if g["summary"] else ""))
                for s in cstems:
                    self._lib_row(cid, s)
                    shown += 1
        missing = sum(1 for r in self.sessions.values() if self._needs_analysis(r))
        self.btn_batch.configure(text=f"Analyze new ({missing})",
                                 state="normal" if (missing and not self.busy) else "disabled")
        self._update_import_button()
        if not self.sessions:
            self.lib_empty.configure(text="No recordings.\n\nClick ● Record at the top while LMU "
                                          "is running and you are on track (or in a replay).")
            self.lib_empty.place(relx=0.5, rely=0.4, anchor="center")
        elif not shown:
            self.lib_empty.configure(text="Nothing matches the filter.")
            self.lib_empty.place(relx=0.5, rely=0.4, anchor="center")
        else:
            self.lib_empty.place_forget()
        extra = f", {self.hidden_small} short ones hidden" if self.hidden_small else ""
        self.lib_count.configure(text=f"{plural(len(self.sessions), 'recording')}, {plural(len(self.tracks), 'track')}"
                                      f"{extra}.  Blue = not analyzed.  Track row = "
                                      f"analysis across all sessions.")
        if sel and self.lib.exists(sel):
            self.lib.selection_set(sel)

    def _info(self, iid=None):
        iid = iid or self.current
        if not iid:
            return None
        if iid.startswith("T|"):
            return self.tracks.get(iid[2:])
        if iid.startswith("C|"):
            track, _, cls = iid[2:].rpartition("|")
            return self.classes.get((track, cls))
        return self.sessions.get(iid)

    # ================================================================ biblioteka: akcje
    def _on_lib_select(self, from_click=False):
        sel = self.lib.selection()
        iid = sel[0] if sel else None
        if from_click and iid == self.current:      # to samo zaznaczenie zglasza tez kazde _select()
            return
        changed = iid != self.current
        self.current = iid
        self._load_view(new_item=changed)
        if changed:
            self.save_settings()

    def _lib_double(self):
        info = self._info()
        if info and not info["summary"]:
            self.analyze_current()

    def _lib_menu(self, event):
        row = self.lib.identify_row(event.y)
        if not row:
            return
        self._select(row)
        info = self._info()
        st = lambda ok: "normal" if ok else "disabled"
        is_sess = info["kind"] == "session"
        self.lib_menu.entryconfigure(0, state=st(not self.busy),
                                     label="Analyze again" if info["summary"] else "Analyze")
        self.lib_menu.entryconfigure(1, state=st((info["outdir"] / "report.html").exists()))
        self.lib_menu.entryconfigure(2, state=st(is_sess and not self.busy))
        self.lib_menu.entryconfigure(3, state=st(is_sess and not self.busy))
        self.lib_menu.entryconfigure(5, state=st(is_sess))
        self.lib_menu.entryconfigure(6, state=st(info["outdir"].exists()))
        try:
            self.lib_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.lib_menu.grab_release()

    # ================================================================ podglad: ladowanie
    def _show_empty(self, msg, button=None):
        self.nav.pack_forget()
        self.vnb.pack_forget()
        self.v_empty.pack(fill="both", expand=True)
        self.v_empty_msg.configure(text=msg)
        if button:
            self.v_empty_btn.configure(text=button)
            self.v_empty_btn.place(relx=0.5, rely=0.62, anchor="center")
        else:
            self.v_empty_btn.place_forget()

    def _load_view(self, new_item=False):
        info = self._info()
        if not info:
            self.view = None
            self.v_title.configure(text="Pick a session or a track from the list")
            self.v_sub.configure(text="")
            self.track_opts.pack_forget()
            self._update_actions()
            if self.sessions:
                self._show_empty("Pick a session or a track from the list on the left.")
            else:
                self._show_empty("No recordings yet.\n\nStart LMU, get on track (or "
                                 "play a replay) and click ● Record at the top.")
            return
        self._tabs_for(info)
        if info["kind"] == "track":
            if self._is_cls(info):
                self.v_title.configure(text=f"{info['track']}  ·  {info['cls'] or 'unknown class'}")
                sub = (f"{plural(len(info['stems']), 'recording')} in which you drove this class: "
                       f"progress from the game's results + your best laps vs the fastest in the class.")
            else:
                self.v_title.configure(text=f"{info['track']}  ·  track analysis")
                sub = (f"Combines {plural(len(info['stems']), 'recording')} from this track (all "
                       f"classes): your best laps vs rivals. Pick a class below the track for progress.")
            if info["summary"]:
                when = datetime.fromtimestamp(
                    (info["outdir"] / "summary.json").stat().st_mtime).strftime("%d.%m %H:%M")
                sub += f"  Last analysis: {when}."
            self.v_sub.configure(text=sub)
            self.track_opts.pack(fill="x", pady=(8, 0), before=self.acts)
        else:
            m = info["meta"]
            classes = sorted({v.get("class") for v in m.get("vehicles") or [] if v.get("class")})
            self.v_title.configure(text=f"{info['track']}  ·  {info['session']}"
                                        + ("  (DEMO)" if info["demo"] else ""))
            self.v_sub.configure(
                text=f"{info['dt']:%Y-%m-%d %H:%M}  ·  {info['cars']} cars"
                     + (f" ({', '.join(classes)})" if classes else "")
                     + (f"  ·  You: {info['player']}" if info["player"] else "")
                     + f"  ·  {info['size']:.1f} MB"
                     + self._weather_note(info))
            self.track_opts.pack_forget()
        self._update_actions()
        if self._is_cls(info):
            self._auto_class(info)
        if not info["summary"] and self._is_cls(info):
            # klasa bez analizy telemetrii: sam postep (z wynikow gry) + przycisk analizy
            self.view = None
            self.v_empty.pack_forget()
            self.vnb.pack(fill="both", expand=True)
            self.nav.pack_forget()
            self.vnb.select(self.prog_tab.f)
            self.prog_tab.show(info)
            return
        if not info["summary"]:
            self.view = None
            if info["kind"] == "track":
                self._show_empty("This track has no analysis yet.\n\nSet your driver and the "
                                 "rival filter above, then click the button.",
                                 "Generate track analysis")
            elif info.get("no_laps"):
                self._show_empty("This recording has no full lap (out-lap and back to the pits, "
                                 "or the session was cut short),\nso there is nothing to analyze.\n\n"
                                 "Your times on this track are in the track row "
                                 f"\"{info['track']}\" above.", "Analyze again")
            else:
                self._show_empty("This recording is not analyzed yet.", "Analyze now")
            return
        try:
            a = Analysis.load(info["outdir"])
        except Exception as e:
            self.view = None
            self._show_empty(f"Could not load the analysis:\n{e}", "Analyze again")
            return
        same = a is self.view
        self.view = a
        key = str(info["outdir"])
        sel = [n for n in self.view_sel.get(key, []) if n in a.drivers]
        self.view_sel[key] = sel or self._default_selection(a, info)
        self.v_empty.pack_forget()
        self.vnb.pack(fill="both", expand=True)
        if not self.fullscreen:
            self.nav.pack(fill="x", before=self.vnb)
        self._fill_results()
        self._refresh_charts(keep_zoom=same and not new_item)
        self._fill_braking()
        self.brief_for = None
        if self._is_cls(info) and new_item:
            self.vnb.select(self.prog_tab.f)
        self.nav.sync()
        self._on_view_tab()

    def _weather_note(self, info):
        """Warunki sesji do podtytulu ('' dla starszych nagran bez pogody)."""
        try:
            rows = lmu_laps.read_weather(lmu_laps.sidecar(info["path"], ".weather.csv"))
        except (OSError, ValueError):
            return ""
        text = lmu_laps.weather_text(lmu_laps.weather_summary(rows))
        return f"  ·  {text}" if text else ""

    def _player_for(self, info):
        if info["kind"] == "track":
            return info["summary"].get("player") or self.player_var.get()
        return info.get("player")

    def _default_selection(self, a, info):
        me = next((n for n in a.drivers if same_driver(n, self._player_for(info))), None)
        sel = [n for n in [me, a.reference] if n]
        for n in a.drivers:
            if len(sel) >= 4:
                break
            if n not in sel:
                sel.append(n)
        return sel

    def _selected(self):
        info = self._info()
        return self.view_sel.get(str(info["outdir"]), []) if info else []

    def _fill_results(self):
        a, info = self.view, self._info()
        self.board.delete(*self.board.get_children())
        sel = self._selected()
        me = self._player_for(info)
        for i, d in enumerate(a.summary.get("drivers") or [], 1):
            n = d.get("name", "?")
            mine = same_driver(n, me)
            is_ref = n == a.reference
            self.board.insert("", "end", iid=n, tags=["me"] if mine else [], image=self._mark(n, n in sel), values=(
                i,
                ("★ " if is_ref else "") + n + ("   (you)" if mine else ""),
                fmt_lap(d.get("lap_time_s")), fmt_gap(d.get("gap_s")),
                "ref." if is_ref else fmt_m(d.get("mean_brake_delta_m")),
                "ref." if is_ref else fmt_m(d.get("mean_pickup_delta_m")),
                f"{a.rate[n]:.0f} Hz" if n in a.rate else "",
                d.get("vehicle", "")))

    def _mark(self, name, on):
        return lmu_theme.mark(self.view.colors.get(name, C_TEXT), on, self.scale)

    def _toggle_driver(self, name, force_on=False):
        info = self._info()
        if not info or not self.view:
            return
        sel = self.view_sel.setdefault(str(info["outdir"]), [])
        if name in sel:
            if force_on or len(sel) <= 1:
                return
            sel.remove(name)
        else:
            sel.append(name)
        if self.board.exists(name):
            self.board.item(name, image=self._mark(name, name in sel))
        self._refresh_charts(keep_zoom=True)
        self._fill_braking()

    def _board_click(self, e):
        if self.board.identify_region(e.x, e.y) in ("cell", "tree") and self.board.identify_column(e.x) == "#0":
            row = self.board.identify_row(e.y)
            if row:
                self._toggle_driver(row)
                return "break"

    def _board_double(self, e):
        row = self.board.identify_row(e.y)
        if row:
            self._toggle_driver(row, force_on=True)
            self.vnb.select(1)

    def _refresh_charts(self, keep_zoom=False):
        a = self.view
        sel = self._selected()
        if a:
            if not hasattr(a, "_base_colors"):
                a._base_colors = dict(a.colors)
            for n in a.colors:
                a.colors[n] = (lmu_chart.style_of(self.settings, n)["color"]
                               or a._base_colors.setdefault(n, a.colors[n]))
            self.chart.styles = {n: lmu_chart.style_of(self.settings, n) for n in a.drivers}
        self.legend.show([(n, a.colors[n], n in sel) for n in a.drivers] if a else [])
        self._fill_extra_laps()
        focus, base = self._compare_pair()
        self._cmp_names = {}
        for n in (a.drivers if a else []):
            t = a.lap_time.get(n)
            self._cmp_names[f"{short_name(n, 30)}   {fmt_lap(t)}" if t else short_name(n, 30)] = n
        self.focus_combo["values"] = list(self._cmp_names)
        self.base_combo["values"] = list(self._cmp_names)
        self._cmp_set(self.focus_var, focus)
        self._cmp_set(self.base_var, base)
        self.chart.set_data(a, sel, focus=focus, base=base, keep_zoom=keep_zoom)
        self.map.set_data(a, sel, base=focus,
                          delta_vs=base if self.map_delta_var.get() else None, rival=base)
        self.map.set_range(self.chart.x0, self.chart.x1)
        self.replay.set_data(a, focus, base)

    def _edit_style(self, name):
        a = self.view
        if not a:
            return

        def changed(st):
            lmu_chart.set_style(self.settings, name, st)
            self.save_settings()
            self._refresh_charts(keep_zoom=True)

        lmu_chart.StyleEditor(self.root, name, lmu_chart.style_of(self.settings, name),
                              getattr(a, "_base_colors", a.colors).get(name, "#2a78d6"), changed)

    def _compare_pair(self):
        """(focus, base) dla biezacej analizy: domyslnie Ty vs najszybszy (albo P2)."""
        a, info = self.view, self._info()
        if not a or not info:
            return None, None
        key = str(info["outdir"])
        pair = self.compare.get(key)
        if pair and pair[0] in a.drivers and pair[1] in a.drivers:
            return pair
        me = next((n for n in a.drivers if same_driver(n, self._player_for(info))), None)
        focus = me or (a.drivers[1] if len(a.drivers) > 1 else a.reference)
        base = a.reference if a.reference != focus else next(
            (n for n in a.drivers if n != focus), None)
        self.compare[key] = (focus, base)
        return focus, base

    def _on_compare(self):
        info = self._info()
        if not info or not self.view:
            return
        focus, base = self._cmp_get(self.focus_var), self._cmp_get(self.base_var)
        if focus == base:
            others = [n for n in self.view.drivers if n != focus]
            base = others[0] if others else base
        self.compare[str(info["outdir"])] = (focus, base)
        sel = self.view_sel.setdefault(str(info["outdir"]), [])
        for n in (focus, base):
            if n and n not in sel:
                sel.append(n)
                if self.board.exists(n):
                    self.board.item(n, image=self._mark(n, True))
        self.save_settings()
        self._refresh_charts(keep_zoom=True)
        self._fill_braking()

    # ---- okrazenia z innych sesji tego samego toru
    EXTRA_PH = "+ lap from another session…"

    def _extra_candidates(self, info):
        """[(etykieta listy, folder analizy, kierowca, nazwa w porownaniu, czas)]."""
        if not info or not self.view:
            return []
        if info["kind"] == "session":
            t = self.classes.get((info["track"], info.get("cls") or ""))
        else:
            t = info if self._is_cls(info) else self.tracks.get(info.get("track"))
        if not t:
            return []
        me_name = self.player_var.get()
        out = []
        for stem in t["stems"]:
            r = self.sessions.get(stem)
            if not r or not r["summary"] or (info["kind"] == "session" and stem == info["stem"]):
                continue
            drivers = [d for d in r["summary"].get("drivers") or [] if d.get("lap_time_s")]
            if not drivers:
                continue
            tag = {"practice": "P", "quali": "Q", "race": "R", "warmup": "W"}.get(r["session"], "S")
            when = f"{tag} {r['dt']:%d.%m %H:%M}"
            mine = next((d for d in drivers if same_driver(d.get("name"), r.get("player") or me_name)),
                        None)
            pick = [mine] if mine else []
            if drivers[0] is not mine:
                pick.append(drivers[0])
            for d in pick:
                who = "You" if d is mine else short_name(d["name"], 18)
                label = f"{who} · {when}"
                out.append((f"{fmt_lap(d['lap_time_s'])}   {label}", r["outdir"], d["name"], label,
                            d["lap_time_s"]))
        out.sort(key=lambda x: x[4])
        return out[:60]

    def _fill_extra_laps(self):
        info = self._info()
        cands = [c for c in self._extra_candidates(info) if c[3] not in (self.view.drivers if self.view else [])]
        self._extra = {c[0]: c for c in cands}
        self.extra_combo["values"] = list(self._extra) or ["(no other analyzed sessions on this track)"]
        self.extra_var.set(self.EXTRA_PH)

    def _add_extra_lap(self):
        c = self._extra.get(self.extra_var.get())
        info, a = self._info(), self.view
        if not c or not a or not info:
            self.extra_var.set(self.EXTRA_PH)
            return
        _, outdir, name, label, _t = c
        try:
            other = Analysis.load(outdir)
        except Exception as e:
            self.set_status(f"Could not load that session: {e}")
            return
        if not a.add_lap(other, name, label):
            self.set_status("That lap has no telemetry trace in its analysis.")
            self.extra_var.set(self.EXTRA_PH)
            return
        key = str(info["outdir"])
        sel = self.view_sel.setdefault(key, [])
        if label not in sel:
            sel.append(label)
        focus = self.compare.get(key, (None, None))[0] or self._compare_pair()[0]
        self.compare[key] = (focus, label)          # porownaj z dodanym okrazeniem
        self.set_status(f"Added {label} ({fmt_lap(_t)}) to the comparison.")
        self._refresh_charts(keep_zoom=True)

    def _swap_compare(self):
        f, b = self.focus_var.get(), self.base_var.get()
        self.focus_var.set(b)
        self.base_var.set(f)
        self._on_compare()

    def _cmp_get(self, var):
        """Kierowca z listy Compare / vs (etykieta = nazwa + czas okrazenia)."""
        v = var.get()
        return getattr(self, "_cmp_names", {}).get(v, v)

    def _cmp_set(self, var, name):
        lab = next((k for k, n in getattr(self, "_cmp_names", {}).items() if n == name), name)
        var.set(lab or "")

    def _chart_hover(self, d):
        self.map.set_hover(d)

    def _chart_range(self, d0, d1):
        self.map.set_range(d0, d1)
        self.replay.set_range(d0, d1)

    def _map_pick(self, d):
        self.chart.zoom_to(d - 250, d + 250)

    def _map_hover(self, d):
        self.chart.show_cursor(d)
        self.map.set_hover(self.chart._hover_d)

    def _fill_braking(self):
        a, info = self.view, self._info()
        self.brk.delete(*self.brk.get_children())
        if not a:
            return
        sel = set(self._selected())
        me = self._player_for(info)

        def num(v, fmt="{:.0f}"):
            return "" if v is None else fmt.format(v)

        for zi, z in enumerate(a.braking):
            cid = f"z{zi}"
            rs = z.get("ref_start")
            self.brk.insert("", "end", iid=cid, open=True, tags=("corner",),
                            text=f"{z.get('corner', '?')}   (ref. {rs:.0f} m)" if rs is not None
                            else z.get("corner", "?"))
            for d in z.get("drivers") or []:
                n = d.get("name")
                if n not in sel:
                    continue
                tags = ["me"] if same_driver(n, me) else []
                if not d.get("matched", True):
                    self.brk.insert(cid, "end", text=short_name(n, 28), tags=tags + ["miss"],
                                    values=("none", "", "", "", "", "", ""))
                    continue
                self.brk.insert(cid, "end", text=short_name(n, 28), tags=tags, values=(
                    num(d.get("brake_start")), fmt_m(d.get("delta_start")),
                    num(d.get("brake_end")), num(d.get("pickup")), fmt_m(d.get("delta_pickup")),
                    num(d.get("min_speed_kmh")), num((d.get("max_brake") or 0) * 100, "{:.0f}%")))

    def _brk_double(self, e):
        row = self.brk.identify_row(e.y)
        if not row or not self.view:
            return
        cid = row if row.startswith("z") else self.brk.parent(row)
        try:
            z = self.view.braking[int(cid[1:])]
        except (ValueError, IndexError):
            return
        rs = z.get("ref_start") or 0
        ends = [d.get("pickup") for d in z.get("drivers") or [] if d.get("pickup")]
        self.vnb.select(1)
        self.root.update_idletasks()
        self.chart.zoom_to(rs - 150, (max(ends) if ends else rs + 300) + 100)

    def _auto_class(self, info):
        """Analiza telemetrii klasy liczy sie sama, gdy jej brak albo doszly nowsze nagrania."""
        key = (info["track"], info["cls"])
        if key in self._cls_auto or self.busy or not self.player_var.get().strip():
            return
        f = info["outdir"] / "summary.json"
        try:
            fresh = info["summary"] and f.stat().st_mtime >= info["last"].timestamp()
        except OSError:
            fresh = False
        if fresh:
            return
        self._cls_auto.add(key)
        self.log(f"class analysis starts by itself: {info['track']} / {info['cls'] or '?'}")
        self.generate_track_report()
        self.track_auto = bool(self.busy)

    @staticmethod
    def _is_cls(info):
        """Wiersz Tor -> Klasa (a nie tor ani sesja)."""
        return bool(info) and info.get("kind") == "track" and "cls" in info

    def _tabs_for(self, info):
        """Progress tylko dla wiersza klasy; klasa bez analizy telemetrii = sam Progress."""
        is_cls = self._is_cls(info)
        only = is_cls and not info["summary"]
        for t in self.vnb.tabs():
            if t == str(self.prog_tab.f):
                self.vnb.tab(t, state="normal" if is_cls else "hidden")
            else:
                self.vnb.tab(t, state="hidden" if only else "normal")

    def _on_view_tab(self):
        if not self.vnb.select():
            return
        if self.vnb.select() == str(self.prog_tab.f):
            self.prog_tab.show(self._info())
            return
        i = self.vnb.index(self.vnb.select())
        if i == 3:
            self._load_brief()
        elif i == 4:
            self._load_classes()
        elif i == 5:
            self._load_setup()
        elif i == 6:
            self._load_handling()
        elif i == 7:
            self._load_fuel()
        elif i == 8:
            self._load_coach()
        elif i == 9:
            self.eng.load()
        elif i == 11:
            self.laps_tab.load()
        elif i >= 12:
            self.strategy.load()

    def _load_brief(self):
        info = self._info()
        if not info or not info["summary"] or self.brief_for == self.current:
            return
        try:
            import ai_coach
            text = ai_coach.build_brief(info["outdir"], self._player_for(info))
            if lmu_i18n.LANG == "pl":
                text += "\n\nAnswer in Polish.\n"
            (info["outdir"] / "ai_brief.md").write_text(text, encoding="utf-8")
        except Exception as e:
            text = f"Could not build the brief: {e}"
        self.brief_text = text
        self.brief_for = self.current
        self.brief.configure(state="normal")
        self.brief.delete("1.0", "end")
        self.brief.insert("1.0", text)
        self.brief.configure(state="disabled")

    def copy_brief(self):
        self._load_brief()
        if not self.brief_text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.brief_text)
        self.btn_copy.configure(text="✓ Copied")
        self.root.after(1800, lambda: self.btn_copy.configure(text="Copy to clipboard"))
        self.set_status("Brief copied to clipboard.")

    def save_brief(self):
        self._load_brief()
        if not self.brief_text:
            return
        p = filedialog.asksaveasfilename(defaultextension=".md",
                                         filetypes=[("Markdown", "*.md"), ("All", "*.*")],
                                         initialfile="ai_brief.md")
        if p:
            Path(p).write_text(self.brief_text, encoding="utf-8")
            self.set_status(f"Saved {p}")

    # ================================================================ przyciski akcji
    def _update_actions(self):
        info = self._info()
        idle = not self.busy
        if not info:
            for b in (self.btn_analyze, self.btn_browser, self.btn_tp, self.btn_motec, self.btn_dir):
                b.configure(state="disabled")
            return
        is_track = info["kind"] == "track"
        has = bool(info["summary"])
        if is_track:
            label = "Generate again" if has else ("Generate class analysis" if self._is_cls(info) else "Generate track analysis")
        else:
            label = "Analyze again" if has else "Analyze"
        self.btn_analyze.configure(text=label, state="normal" if idle else "disabled")
        self.v_empty_btn.configure(state="normal" if idle else "disabled")
        self.btn_browser.configure(
            state="normal" if (info["outdir"] / "report.html").exists() else "disabled")
        self.btn_dir.configure(state="normal" if info["outdir"].exists() else "disabled")
        if is_track:
            self.btn_tp.pack_forget()
            self.btn_motec.pack_forget()
        else:
            if not self.btn_tp.winfo_ismapped():
                self.btn_tp.pack(side="left", padx=(8, 0), before=self.btn_dir)
                self.btn_motec.pack(side="left", padx=(8, 0), before=self.btn_dir)
            who = self._board_driver() or info.get("player")
            self.btn_tp.configure(
                text=f"TinyPedal: {short_name(who, 18)}" if who else "Export to TinyPedal",
                state="normal" if (who and idle) else "disabled")
            self.btn_motec.configure(state="normal" if (who and idle) else "disabled")

    def _board_driver(self):
        sel = self.board.selection()
        return sel[0] if sel else None

    def analyze_current(self):
        info = self._info()
        if not info or self.busy:
            return
        if info["kind"] == "track":
            self.generate_track_report()
        else:
            self.analyze_session(info["stem"])

    def open_in_browser(self):
        info = self._info()
        if info and (info["outdir"] / "report.html").exists():
            self._open_path(info["outdir"] / "report.html")

    def open_result_dir(self):
        info = self._info()
        if info and info["outdir"].exists():
            self._open_path(info["outdir"])

    def reveal_record(self):
        info = self._info()
        if not info or info["kind"] != "session":
            return
        if info.get("archived"):
            return self._open_path(info["outdir"])
        try:
            subprocess.Popen(["explorer", "/select,", str(info["path"])])
        except Exception:
            self._open_path(RECORDS)

    def _open_path(self, path: Path):
        try:
            os.startfile(str(path))
        except Exception:
            webbrowser.open(Path(path).as_uri())

    # ================================================================ procesy
    def _run(self, cmd, done_kind, *extra):
        def worker():
            try:
                p = subprocess.Popen(cmd, cwd=str(BASE), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace",
                                     env=CHILD_ENV, creationflags=BACKGROUND)
                tail = []
                for line in p.stdout:
                    line = line.rstrip()
                    tail = (tail + [line])[-6:]
                    self.q.put(("log", line))
                rc = p.wait()
                self.q.put((done_kind, rc, tail, *extra))
            except Exception as e:
                self.q.put(("log", f"ERROR: {e}"))
                self.q.put((done_kind, 1, [str(e)], *extra))

        threading.Thread(target=worker, daemon=True).start()

    def _fail(self, title, tail, quiet=False):
        if quiet:
            return
        detail = "\n".join(t for t in tail if t.strip())[-700:]
        if not self.log_visible:
            self.toggle_log()
        messagebox.showerror(title, "Failed.\n\n" + (detail or "Details in the log."))

    # ================================================================ analiza sesji
    def analyze_session(self, stem):
        if self.busy or stem not in self.sessions:
            return
        info = self.sessions[stem]
        if info.get("archived"):
            self.set_status("The raw recording of this session was removed - only its analysis is kept.")
            return
        info["outdir"].mkdir(parents=True, exist_ok=True)
        left = f" (queued: {len(self.batch)})" if self.batch else ""
        self._set_busy("Analyzing")
        self.set_status(f"Analyzing {info['track']} / {info['session']}…{left}")
        self.log(f"analysis: {info['path'].name}")
        cmd = [sys.executable, "-u", str(lmu_paths.CODE / "analyze.py"), str(info["path"]),
               "--out", str(info["outdir"]), "--top", "8", "--cls", self._cls_arg()]
        self._run(cmd, "analysis_done", stem)

    # ---------------------------------------------------------------- import z gry (DuckDB)
    def _update_import_button(self):
        try:
            n = len(lmu_gamerec.pending(RECORDS, ANALYSIS / "_imported.json"))
        except Exception:
            n = 0
        self.btn_import.configure(text=f"Import from game ({n})" if n else "Import from game",
                                  state="disabled" if self.busy else "normal")

    def import_game(self):
        if self.busy:
            return
        if not lmu_gamerec.available():
            messagebox.showinfo(
                "Import from game", "Reading the game's recordings needs the duckdb library.\n\n"
                                "Install it in a terminal:\n    python -m pip install duckdb\n\n"
                                "and restart the app.")
            return
        todo = lmu_gamerec.pending(RECORDS, ANALYSIS / "_imported.json")
        if not todo and lmu_gamerec.in_progress():
            names = ", ".join(p.stem for p in lmu_gamerec.in_progress())
            messagebox.showinfo("Import from game", f"The game is still writing the session:\n{names}\n\n"
                                                "Import it after leaving the session (or the game).")
            return
        if not todo:
            d = lmu_gamerec.telemetry_dir()
            messagebox.showinfo(
                "Import from game", "No new game recordings to import.\n\n"
                                "Turn on in LMU: Settings → Controls → Gameplay → Telemetry "
                                f"Recording, drive a session and click again.\n\nFolder: {d or '?'}")
            return
        self._set_busy("Importing from game")
        self.set_status(f"Importing {len(todo)} game recordings…")
        player = self.player_var.get().strip() or None

        def work():
            try:
                stems = lmu_gamerec.import_all(RECORDS, ANALYSIS, player,
                                               log=lambda m: self.q.put(("log", m)))
                lmu_gamerec.backfill_setups(RECORDS, ANALYSIS, log=lambda m: self.q.put(("log", m)))
                lmu_gamerec.backfill_chassis(RECORDS, ANALYSIS, log=lambda m: self.q.put(("log", m)))
            except Exception as e:
                self.q.put(("log", f"import from game: {type(e).__name__}: {e}"))
                stems = []
            self.q.put(("import_done", stems))

        threading.Thread(target=work, daemon=True).start()

    def _import_done(self, stems):
        self._set_busy(None)
        self.refresh_library(select=stems[0] if stems else None)
        self.set_status(f"Imported {len(stems)} game recordings." if stems else
                        "Import from game: nothing imported (details in the log).")
        if stems and self.auto_analyze_var.get():
            self._start_batch(stems)

    def analyze_all_missing(self):
        if self.busy:
            return
        todo = [s for s, r in sorted(self.sessions.items()) if self._needs_analysis(r)]
        if not todo:
            return
        if len(todo) > 1 and not messagebox.askyesno(
                "Analysis", f"Analyze {len(todo)} recordings without an analysis?\n"
                           "This may take a few minutes."):
            return
        self._start_batch(todo)

    # ---- wiele analiz naraz (kazda to osobny proces = osobny rdzen)
    @staticmethod
    def _needs_analysis(r):
        return not r["summary"] and not r.get("no_laps") and not r.get("archived")

    def _batch_workers(self):
        return max(1, min(8, (os.cpu_count() or 2) - 2))

    def _start_batch(self, stems):
        stems = [s for s in stems if s in self.sessions and not self.sessions[s].get("archived")]
        if not stems or self.busy:
            return
        self.batch = list(stems)
        self.batch_running = set()
        self.batch_stats = [0, 0]
        self._set_busy("Analyzing")
        self.log(f"analysis of {len(stems)} recordings, {self._batch_workers()} at a time")
        self._batch_fill()

    def _batch_fill(self):
        while self.batch and len(self.batch_running) < self._batch_workers():
            stem = self.batch.pop(0)
            info = self.sessions.get(stem)
            if not info:
                continue
            info["outdir"].mkdir(parents=True, exist_ok=True)
            self.batch_running.add(stem)
            self.log(f"analysis: {info['path'].name}")
            cmd = [sys.executable, "-u", str(lmu_paths.CODE / "analyze.py"), str(info["path"]),
                   "--out", str(info["outdir"]), "--top", "8", "--cls", self._cls_arg()]
            self._run(cmd, "batch_done", stem)
        done, failed = self.batch_stats
        total = done + failed + len(self.batch_running) + len(self.batch)
        self.set_status(f"Analyzing recordings: {done + failed}/{total} done, "
                        f"{len(self.batch_running)} running…")

    def _batch_done(self, rc, tail, stem):
        self.batch_running.discard(stem)
        ok = rc == 0 and (ANALYSIS / stem / "summary.json").exists()
        nolap = rc == RC_NO_LAPS
        if not nolap:
            self.batch_stats[0 if ok else 1] += 1
        self.log(f"report ready: {stem}" if ok else
                 (f"no full lap: {stem}" if nolap else f"analysis failed: {stem}"))
        self.view_sel.pop(str(ANALYSIS / stem), None)
        if self.batch or self.batch_running:
            self._batch_fill()
            return
        done, failed = self.batch_stats
        self._set_busy(None)
        self.refresh_library()
        self.set_status(f"Analysis ready: {done} recordings" + (f", {failed} failed (see log)." if failed else "."))

    def _analysis_done(self, rc, tail, stem):
        self._set_busy(None)
        ok = rc == 0 and (ANALYSIS / stem / "summary.json").exists()
        nolap = rc == RC_NO_LAPS
        self.log(f"report ready: {stem}" if ok else
                 (f"no full lap: {stem}" if nolap else f"analysis failed: {stem}"))
        self.view_sel.pop(str(ANALYSIS / stem), None)
        self.refresh_library(select=stem)
        if ok:
            self.set_status("Analysis ready.")
        elif nolap:
            self.set_status("This recording has no full lap - nothing to analyze.")
        else:
            self.set_status("Analysis failed.")
            self._fail("Session analysis", tail)

    # ================================================================ TinyPedal
    def export_tinypedal(self):
        """Okienko: wybor kierowcy i konkretnego okrazenia, potem eksport do TinyPedal."""
        info = self._info()
        if not info or info["kind"] != "session" or self.busy or info.get("archived"):
            return
        if getattr(self, "tp_win", None) and self.tp_win.winfo_exists():
            self.tp_win.lift()
            return
        path = info["path"]
        want = self._board_driver() or info.get("player") or ""
        self._tp_build_window(path, want)
        laps = self._tp_cache_load(path)
        if laps:
            self._tp_fill(laps)
            return
        self._tp_msg.set("Reading laps from the recording… (first time ~1-2 min)")
        self.set_status("TinyPedal: reading laps…")
        cmd = [sys.executable, "-u", str(lmu_paths.CODE / "to_tinypedal.py"), str(path), "--list"]

        def worker():
            laps, out, rc = [], [], 1
            try:
                p = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True,
                                   encoding="utf-8", errors="replace",
                                   env=CHILD_ENV, creationflags=NO_WINDOW)
                rc = p.returncode
                for line in (p.stdout + p.stderr).splitlines():
                    out.append(line)
                    if line.startswith("[LAP] "):
                        f = line[6:].split("\t") + ["", "", ""]
                        laps.append({"lap": int(f[0]), "time": float(f[1]), "best": f[2] == "1",
                                     "driver": f[3], "cls": f[4], "vehicle": f[5]})
            except Exception as e:
                out.append(f"ERROR: {e}")
            self.q.put(("tp_list", rc, laps, out[-6:], path))

        threading.Thread(target=worker, daemon=True).start()

    # --- cache listy okrazen (zeby kolejne otwarcie okna bylo natychmiastowe)
    def _tp_cache_file(self, path):
        return BASE / "cache" / "tp_laps" / (Path(path).name + ".json")

    def _tp_cache_load(self, path):
        try:
            f = self._tp_cache_file(path)
            data = json.loads(f.read_text(encoding="utf-8"))
            if data.get("mtime") == Path(path).stat().st_mtime and data.get("laps"):
                return data["laps"]
        except Exception:
            pass
        return None

    def _tp_cache_save(self, path, laps):
        try:
            f = self._tp_cache_file(path)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"mtime": Path(path).stat().st_mtime, "laps": laps}),
                         encoding="utf-8")
        except Exception:
            pass

    def _tp_list_done(self, rc, laps, tail, path):
        if rc == 0 and laps:
            self._tp_cache_save(path, laps)
        w = getattr(self, "tp_win", None)
        if not w or not w.winfo_exists() or self._tp_path != path:
            return
        if rc != 0 or not laps:
            self._tp_msg.set("No complete laps in this recording.")
            self.set_status("TinyPedal: no laps.")
            self.log("\n".join(tail))
            return
        self.set_status("TinyPedal: choose driver and lap.")
        self._tp_fill(laps)

    def _tp_build_window(self, path, want):
        w = self.tp_win = tk.Toplevel(self.root)
        w.title("Export to TinyPedal")
        w.transient(self.root)
        w.geometry("430x420")
        self._tp_path, self._tp_want, self._tp_laps = path, want, []
        self._tp_msg = tk.StringVar(value="")
        self._tp_driver = tk.StringVar()
        top = ttk.Frame(w)
        top.pack(fill="x", padx=10, pady=(10, 4))
        ttk.Label(top, text="Driver:").pack(side="left")
        self._tp_combo = ttk.Combobox(top, textvariable=self._tp_driver, state="readonly")
        self._tp_combo.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self._tp_combo.bind("<<ComboboxSelected>>", lambda _e: self._tp_show_laps())
        ttk.Label(w, textvariable=self._tp_msg).pack(anchor="w", padx=10)
        tv = self._tp_tv = ttk.Treeview(w, columns=("lap", "time", "gap"), show="headings",
                                        selectmode="browse")
        for col, txt, wd in (("lap", "Lap", 60), ("time", "Time", 120), ("gap", "Gap", 90)):
            tv.heading(col, text=txt)
            tv.column(col, width=wd, anchor="center")
        tv.pack(fill="both", expand=True, padx=10, pady=(4, 0))
        btns = ttk.Frame(w)
        btns.pack(fill="x", padx=10, pady=10)
        ttk.Button(btns, text="Close", command=w.destroy).pack(side="right")
        self._tp_btn = ttk.Button(btns, text="Export", command=self._tp_export, state="disabled")
        self._tp_btn.pack(side="right", padx=(0, 6))
        tv.bind("<Double-1>", lambda _e: self._tp_export())
        tv.bind("<<TreeviewSelect>>", lambda _e: self._tp_btn.configure(
            state="normal" if tv.selection() and not self.busy else "disabled"))
        w.bind("<Return>", lambda _e: self._tp_export())
        w.bind("<Escape>", lambda _e: w.destroy())

    def _tp_fill(self, laps):
        self._tp_laps = laps
        best = {}
        for l in laps:
            if l["driver"] not in best or l["time"] < best[l["driver"]]:
                best[l["driver"]] = l["time"]
        order = sorted(best, key=best.get)  # najszybsi na gorze
        self._tp_labels = {}
        values = []
        for i, d in enumerate(order, 1):
            cls = next((l["cls"] for l in laps if l["driver"] == d and l["cls"]), "")
            m, s = divmod(best[d], 60)
            lab = f"{i}. {d}  ({int(m)}:{s:06.3f}{', ' + cls if cls else ''})"
            self._tp_labels[lab] = d
            values.append(lab)
        self._tp_combo["values"] = values
        want = (self._tp_want or "").lower()
        pick = next((v for v in values if self._tp_labels[v].lower() == want), None) \
            or next((v for v in values if want and want in self._tp_labels[v].lower()), None) \
            or values[0]
        self._tp_driver.set(pick)
        self._tp_show_laps()

    def _tp_show_laps(self):
        tv = self._tp_tv
        tv.delete(*tv.get_children())
        drv = self._tp_labels.get(self._tp_driver.get())
        mine = sorted((l for l in self._tp_laps if l["driver"] == drv), key=lambda l: l["lap"])
        if not mine:
            return
        best_t = min(l["time"] for l in mine)
        sel = None
        for l in mine:
            m, s = divmod(l["time"], 60)
            iid = tv.insert("", "end", iid=str(l["lap"]), values=(
                l["lap"], f"{int(m)}:{s:06.3f}" + (" ★" if l["time"] == best_t else ""),
                "" if l["time"] == best_t else f"+{l['time'] - best_t:.3f}"))
            if l["time"] == best_t:
                sel = iid
        veh = mine[0].get("vehicle") or ""
        self._tp_msg.set(f"{len(mine)} complete laps  ★ = best" + (f"   |  {veh}" if veh else ""))
        if sel:
            tv.selection_set(sel)
            tv.see(sel)

    def _tp_export(self):
        sel = self._tp_tv.selection()
        drv = self._tp_labels.get(self._tp_driver.get()) if getattr(self, "_tp_labels", None) else None
        if not sel or not drv or self.busy:
            return
        lap = int(sel[0])
        path = self._tp_path
        cmd = [sys.executable, "-u", str(lmu_paths.CODE / "to_tinypedal.py"), str(path),
               "--out", str(TINYPEDAL), "--driver", drv, "--lap", str(lap)]
        self._tp_btn.configure(state="disabled")
        self._tp_msg.set(f"Exporting lap {lap} of {drv}… (~1-2 min)")
        self._set_busy("TinyPedal export")
        self.set_status(f"Exporting lap {lap}: {drv}…")
        self.log(f"TinyPedal: {Path(path).name} | {drv} | lap {lap}")
        self._run(cmd, "tp_done", drv)

    def _tp_done(self, rc, tail, who):
        self._set_busy(None)
        ok_lines = [t for t in tail if t.startswith("[OK]")]
        w = getattr(self, "tp_win", None)
        if w and w.winfo_exists():
            self._tp_msg.set("Saved: " + ok_lines[-1][5:].split("  ")[0] if rc == 0 and ok_lines
                             else "Export failed - see the log.")
            if self._tp_tv.selection():
                self._tp_btn.configure(state="normal")
        if rc == 0 and ok_lines:
            self.set_status(f"Saved the lap of {who} to tinypedal_laps.")
            if messagebox.askyesno(
                    "TinyPedal", ok_lines[-1][5:] + "\n\nFile saved in tinypedal_laps/.\n"
                    "In TinyPedal: Tools → Best Lap Manager → Import.\n\nOpen the folder?",
                    parent=w if w and w.winfo_exists() else self.root):
                self._open_path(TINYPEDAL)
        else:
            self.set_status("TinyPedal export failed.")
            self._fail("TinyPedal", tail)

    # ================================================================ MoTeC
    def export_motec(self):
        info = self._info()
        if not info or info["kind"] != "session" or self.busy:
            return
        who = self._board_driver() or info.get("player")
        cmd = [sys.executable, "-u", str(lmu_paths.CODE / "to_motec.py"), str(info["path"]), "--out", str(MOTEC)]
        if who:
            cmd += ["--driver", who]
        self._set_busy("MoTeC export")
        self.set_status(f"Exporting the session of {who} to MoTeC…")
        self.log(f"MoTeC: {info['path'].name} | {who}")
        self._run(cmd, "motec_done", who)

    def _motec_done(self, rc, tail, who):
        self._set_busy(None)
        ok_lines = [t for t in tail if t.startswith("[OK]")]
        if rc == 0 and ok_lines:
            self.set_status(f"Saved the session of {who} to the motec folder.")
            if messagebox.askyesno("MoTeC", ok_lines[-1][5:] + "\n\nOpen the .ld file in MoTeC i2 (keep the "
                                   ".ldx next to it: it holds the lap markers).\n\nOpen the folder?"):
                self._open_path(MOTEC)
        else:
            self.set_status("MoTeC export failed.")
            self._fail("MoTeC", tail)

    # ================================================================ analiza toru
    def generate_track_report(self):
        info = self._info()
        if self.busy or not info or info["kind"] != "track":
            return
        track = info["track"]
        player = self.player_var.get().strip()
        if not player:
            messagebox.showinfo("Track analysis", "Type or pick your driver (the “Me” field).")
            return
        fkey = dict(FILTERS).get(self.filter_var.get(), "faster_or_sector")
        plap = max(1, min(3, int(self.player_lap_var.get() or 1)))
        top = max(2, min(8, int(self.top_var.get() or 8)))
        cmd = [sys.executable, "-u", str(lmu_paths.CODE / "track_analysis.py"),
               "--track", track, "--player", player, "--filter", fkey,
               "--top", str(top), "--player-lap", str(plap), "--out", str(info["outdir"]),
               "--cls", self._cls_arg()]
        if self._is_cls(info):
            cmd += ["--player-class", info["cls"]]
        self.save_settings()
        self._set_busy("Analyzing track")
        self.set_status(f"Track analysis {track} ({plural(len(info['stems']), 'recording')})…")
        self.log(f"track analysis: {track} | {player} | {fkey} | lap#{plap} | top={top}")
        self.busy_iid = self.current
        self._run(cmd, "track_done", self.current)
        if self._is_cls(info) and self.vnb.select() == str(self.prog_tab.f):
            self.prog_tab.show(info)

    def _track_done(self, rc, tail, iid):
        self.busy_iid = None
        self._set_busy(None)
        quiet, self.track_auto = self.track_auto, False
        old = self._info(iid)
        if old:
            self.view_sel.pop(str(old["outdir"]), None)
        self.refresh_library(select=iid)
        info = self._info(iid)
        if rc == 0 and info and info["summary"]:
            self.set_status("Track analysis ready.")
            self.log("report ready: track analysis")
        else:
            self.set_status("Track analysis failed.")
            # analiza zaczeta przez program: bez okna, ktore zatrzymaloby pobieranie aktualizacji i reszte
            self._fail("Track analysis", tail, quiet)

    # ================================================================ nagrywanie
    def toggle_recording(self):
        if self._recording():
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self):
        if self._recording():
            return
        try:
            STOP_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        # limit 25 h tylko jako bezpiecznik - 2 h ucinaly wyscigi dlugodystansowe
        cmd = [sys.executable, "-u", str(lmu_paths.CODE / "record.py"),
               "--out", str(RECORDS), "--hz", self.hz_var.get() or "30",
               "--max-seconds", "90000", "--stop-file", str(STOP_FILE)]
        try:
            self.rec_proc = subprocess.Popen(
                cmd, cwd=str(BASE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                env=CHILD_ENV, creationflags=BACKGROUND)
        except Exception as e:
            self.rec_proc = None
            messagebox.showerror("Recording", f"Could not start: {e}")
            return
        self.rec_started = time.time()
        self.rec_error = None
        self.rec_off = False
        self.last_saved = None
        self.btn_rec.configure(text="■  STOP", style="Card.Stop.TButton")
        self.rec_timer.configure(text="0:00:00", foreground=C_REC)
        self.rec_state.configure(text="Connecting to LMU…", foreground=C_WARN)
        self.rec_hint.configure(text="Waiting for data from the game (you must be on track or in a replay).")
        self.btn_probe.configure(state="disabled")
        self.set_status("Recording…")
        self.log("recording started")
        self._update_pill()

        def reader(proc):
            try:
                for line in proc.stdout:
                    self.q.put(("rec_log", line.rstrip()))
            finally:
                rc = proc.wait()
                self.q.put(("rec_done", rc))

        threading.Thread(target=reader, args=(self.rec_proc,), daemon=True).start()

    def _rec_line(self, line):
        if line.startswith("[LAP]"):
            return self._on_lap_event(line)
        if line.startswith("[RACE]"):
            return self._on_race_event(line)
        self.log(line)
        m = REC_STATUS_RE.search(line)
        if m:
            try:
                best = fmt_lap(float(m["best"]))
            except ValueError:
                best = "—"
            who = f" ({short_name(m['who'], 20)})" if m["who"] else ""
            rows = f"{int(m['rows']):,}".replace(",", " ")
            self.rec_state.configure(text=f"Recording:  {m['track']}  ·  {m['session']}",
                                     foreground=C_REC)
            self.rec_hint.configure(text=f"{m['cars']} cars   ·   best {best}{who}   ·   "
                                         f"{rows} samples   ·   {m['mb']} MB")
        elif "[REC] PLUGINS OFF" in line:
            self.rec_off = True
            self.rec_state.configure(text="LMU does not publish telemetry", foreground=C_ERR)
            self.rec_hint.configure(text="Turn on Settings → Gameplay → Enable external plugins "
                                         "in LMU and restart the game (updates can reset it).")
        elif "connected to LMU_Data" in line:
            self.rec_state.configure(text="Connected — waiting for cars", foreground=C_WARN)
            self.rec_hint.configure(text="If this takes long: get on track / start a replay "
                                         "(menus and the garage give no data).")
        elif "waiting: telemetry empty" in line and getattr(self, "rec_off", False):
            pass
        elif "waiting: telemetry empty" in line:
            replay = "3" in line.split("ctrl=")[1].split(",")[0] if "ctrl=" in line else False
            frozen = "ET=0.0)" in line
            self.rec_state.configure(text="Connected — the game sends no car data", foreground=C_WARN)
            if replay:
                self.rec_hint.configure(
                    text="Replay: the car list is there, but telemetry is empty"
                         + (" and the clock is stopped" if frozen else "")
                         + ". Play the replay (play, not pause) in a view showing the track.")
            else:
                self.rec_hint.configure(text="Get on track / start a replay "
                                             "(menus and the garage give no data).")
        elif "[REC] saved:" in line:
            self.last_saved = Path(line.split("saved:", 1)[1].split(" (")[0].strip())
        elif "[REC] ERROR" in line:
            self.rec_error = line
            self.rec_state.configure(text="No connection to LMU", foreground=C_ERR)
            self.rec_hint.configure(text="Start LMU and turn on Settings → Gameplay → "
                                         "Enable external plugins.")

    def _tick(self):
        if self._recording() and self.rec_started:
            self.rec_timer.configure(text=fmt_dur(time.time() - self.rec_started))
            if int(time.time() - self.rec_started) % 10 == 0:
                self.strategy.ask_game()
        self.root.after(1000, self._tick)

    def stop_recording(self):
        if not self._recording():
            return
        try:
            STOP_FILE.write_text("", encoding="utf-8")
        except Exception as e:
            self.log(f"could not write the stop file: {e}")
        self.btn_rec.configure(state="disabled")
        self.rec_state.configure(text="Stopping and saving…", foreground=C_WARN)
        self.set_status("Stopping the recording…")

    def _rec_done(self, rc):
        self.rec_proc = None
        self.btn_rec.configure(text="●  REC", style="Card.Rec.TButton", state="normal")
        self.rec_timer.configure(foreground=C_MUTED)
        self.btn_probe.configure(state="disabled" if self.busy else "normal")
        self.log(f"recording finished (rc={rc})")
        self._update_pill()
        saved = self.last_saved if self.last_saved and self.last_saved.exists() else None
        stem = saved.name[:-7] if saved else None
        self.refresh_library(select=stem)
        if self.rec_error:
            self.set_status("Could not connect to LMU.")
            return
        self.rec_state.configure(text="Recording finished", foreground=C_OK)
        if not saved:
            self.rec_hint.configure(text="Nothing saved (no cars on track).")
            self.set_status("Recording finished — no data.")
            return
        size = saved.stat().st_size / 1e6
        if stem not in self.sessions:
            self.rec_hint.configure(text=f"{saved.name} ({size:.1f} MB) — too short to analyze.")
        elif self.auto_analyze_var.get():
            self.rec_hint.configure(text=f"{saved.name} ({size:.1f} MB) — analyzing, the result "
                                         f"will appear on the right.")
            self.analyze_session(stem)
        else:
            self.rec_hint.configure(text=f"{saved.name} ({size:.1f} MB) — selected in the list.")
        self.set_status("Recording finished.")

    def run_probe(self):
        if self.busy or self._recording():
            return
        if not self.log_visible:
            self.toggle_log()
        self._set_busy("Connection test")
        self.set_status("Testing the connection to LMU (10 s)…")
        self._run([sys.executable, "-u", str(lmu_paths.CODE / "record.py"), "--probe-seconds", "10"],
                  "probe_done")

    def _probe_done(self, rc, tail):
        self._set_busy(None)
        self.set_status("Test finished — result in the log." if rc == 0
                        else "No connection to LMU (details in the log).")

    # ================================================================ petla
    def _poll_queue(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "log":
                    self.log(item[1])
                elif kind == "rec_log":
                    self._rec_line(item[1])
                elif kind == "analysis_done":
                    self._analysis_done(*item[1:])
                elif kind == "batch_done":
                    self._batch_done(*item[1:])
                elif kind == "track_done":
                    self._track_done(*item[1:])
                elif kind == "tp_done":
                    self._tp_done(*item[1:])
                elif kind == "tp_list":
                    self._tp_list_done(*item[1:])
                elif kind == "motec_done":
                    self._motec_done(*item[1:])
                elif kind == "laps_done":
                    self.laps_tab.done(*item[1:])
                elif kind == "strategy_done":
                    self.strategy.done(*item[1:])
                elif kind == "game_done":
                    self.strategy.game_done(item[1])
                elif kind == "import_done":
                    self._import_done(item[1])
                elif kind == "fuel_done":
                    self._fuel_done(*item[1:])
                elif kind == "handling_done":
                    self._handling_done(*item[1:])
                elif kind == "engineer_done":
                    self.eng.done(*item[1:])
                elif kind == "classes_done":
                    self._classes_done(*item[1:])
                elif kind == "probe_done":
                    self._probe_done(*item[1:])
                elif kind == "rec_done":
                    self._rec_done(item[1])
                elif kind == "brief":
                    self.race_brief.event(*item[1:])
                elif kind == "vr":
                    self.vr.event(*item[1:])
                elif kind == "update":
                    self.updates.done(*item[1:])
        except queue.Empty:
            pass
        except Exception:
            # an error in one handler must not stop the loop (log, recording status)
            self.log("ERROR: " + traceback.format_exc().strip().splitlines()[-1])
        self.root.after(120, self._poll_queue)

    def on_close(self):
        if self._recording():
            if not messagebox.askyesno("Recording", "Recording is in progress. Stop, save "
                                                     "and close?"):
                return
            self.stop_recording()
            try:
                self.rec_proc.wait(timeout=8)
            except Exception:
                pass
        if self.copilot:
            self.copilot.close()
        if self.assist:
            self.assist.close()
        self.save_settings()
        self.voice.stop()
        self.race_brief.close()
        self.vr.stop()
        lmu_work.stop()                 # przed instalatorem aktualizacji: zaden proces nie trzyma plikow
        self.root.destroy()
        self.updates.on_exit()


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    if lmu_paths.FROZEN:
        root.iconbitmap(default=str(lmu_paths.CODE / "app.ico"))
    LmuApp(root)
    if "--smoke-test" in sys.argv:
        root.after(1500, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = BASE / "lmu_app_error.log"
        err.write_text(traceback.format_exc(), encoding="utf-8")
        try:
            messagebox.showerror("LMU Telemetry", f"Application error.\nDetails: {err}")
        except Exception:
            pass
        raise

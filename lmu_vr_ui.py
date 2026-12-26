"""Okno "VR panels": panele na zywo (osobny proces vr_panel.py) i najszybsze okrazenia, do ktorych liczy sie delta."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import lmu_classes
import lmu_i18n
import lmu_kneeboard
import lmu_paths
import lmu_refs
import lmu_shift
import lmu_theme
import vr_panel
from lmu_view import FONT, fmt_lap

BG, CARD, TEXT, MUTED = lmu_theme.BG, lmu_theme.CARD, lmu_theme.TEXT, lmu_theme.MUTED
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
NAMES = {"dash": "gear, shift lights, pedals and trace", "delta": "delta to the fastest lap",
         "tyres": "tyres: temperature, wear, load", "car": "engine, braking, weather, fuel"}
SOURCES = {"live": "VR panels", "recording": "recording", "tinypedal": "TinyPedal", "import": "file"}
COMBO_COLS = {"track": ("Track", 210), "cls": ("Class", 90), "ref": ("Delta to", 84), "driver": ("Driver", 130),
              "own": ("My best", 84), "laps": ("Laps", 50)}
LAP_COLS = {"use": ("", 34), "time": ("Time", 84), "driver": ("Driver", 130), "date": ("Date", 124),
            "source": ("Source", 90), "vehicle": ("Car", 190)}


class VrWindow:
    def __init__(self, app):
        self.app = app
        self.win = None
        self.proc = None
        self.demo = False
        self.working = False
        self.rows = {}              # wiersz listy okrazen -> okrazenie
        self.combos = {}
        self.stamp = None
        if vr_panel.read_config().get("auto"):
            app.root.after(1500, lambda: self.running() or self.start())

    # ------------------------------------------------------------ proces paneli
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, demo=False):
        self.stop()
        cfg = vr_panel.read_config()
        if not cfg["on"]:           # wszystkie zamkniete krzyzykiem
            self._write({"on": list(vr_panel.TITLES)})
        cmd = [sys.executable, "-u", str(lmu_paths.CODE / "vr_panel.py"), "--parent"] + (["--demo"] if demo else [])
        try:
            # wejscie zostaje otwarte: gdy aplikacja zniknie, system je zamknie i panele zamkna sie same
            self.proc = subprocess.Popen(cmd, cwd=str(lmu_paths.DATA), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                         env=dict(os.environ, PYTHONIOENCODING="utf-8"), creationflags=NO_WINDOW)
        except OSError as e:
            self.proc = None
            messagebox.showerror("VR panels", f"Could not start: {e}")
            return
        self.demo = demo

        def reader(proc):
            for line in proc.stdout:
                self.app.q.put(("log", line.rstrip()))
            self.app.q.put(("vr", "closed", proc, proc.wait()))
        threading.Thread(target=reader, args=(self.proc,), daemon=True).start()
        self.show_state()

    def stop(self):
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            try:
                proc.stdin.close()
                proc.wait(timeout=4)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
        self.show_state()

    def show_state(self):
        if not self.is_open():
            return
        on = self.running()
        self.btn.configure(text="■  Stop" if on else "Start panels", style="Stop.TButton" if on else "Accent.TButton")
        self.btn_demo.configure(state="disabled" if on else "normal")
        self.state.configure(text=("Sample data on the panels." if self.demo else
                                   "Panels are open. They start to move when you are on track.") if on else
                             "Panels are closed.")

    def event(self, kind, *args):
        """Wyniki z watkow, odbierane w petli aplikacji."""
        if kind == "closed":
            proc, rc = args
            if proc is self.proc:           # nie przez Stop
                self.proc = None
                if rc:
                    self.app.log(f"ERROR: the VR panels closed (code {rc})")
                self.show_state()
        elif kind == "worked":
            self.working = False
            text, error = args
            if self.is_open():
                self._note(text if not error else "")
                self._shift_text()
                self.fill()
            if error:
                messagebox.showerror("VR panels", f"Failed.\n\n{error}")
        elif kind == "note" and self.is_open():
            self._note(args[0])

    # ------------------------------------------------------------ okno
    def is_open(self):
        return self.win is not None and bool(self.win.winfo_exists())

    def open(self, page=0):
        if not self.is_open():
            self._build()
        self.win.deiconify()
        self.win.lift()
        self.nb.select(page)

    def _build(self):
        w = self.win = tk.Toplevel(self.app.root)
        w.title("VR panels")
        w.configure(background=BG)
        k = self.app.scale
        w.geometry(f"{round(900 * k)}x{round(640 * k)}")
        lmu_theme.title_bar(w)
        self.nb = ttk.Notebook(w)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(12, 0))
        self.note = ttk.Label(w, text="", style="Muted.TLabel")
        self.note.pack(fill="x", padx=16, pady=(4, 8))
        for name, build in (("Live panels", self._build_panels), ("Fastest laps", self._build_laps)):
            f = ttk.Frame(self.nb, padding=8)
            self.nb.add(f, text=f"  {lmu_i18n.tr(name)}  ")
            build(f)
        self.show_state()
        self._shift_text()
        self.fill()
        self._watch()

    def _note(self, text):
        self.note.configure(text=text)

    def _text(self, parent, text="", bold=False, **kw):
        lab = tk.Label(parent, text=text, background=CARD, foreground=TEXT if bold else MUTED, anchor="w",
                       justify="left", font=(FONT, 12, "bold") if bold else (FONT, 10), **kw)
        lab.pack(fill="x", pady=(0, 4))
        lmu_theme.autowrap(lab)
        return lab

    def _section(self, parent, title):
        card = self.app._card(parent, padding=(16, 12))
        card.pack(fill="x", pady=(0, 8))
        self._text(card, title, bold=True)
        return card

    def _build_panels(self, f):
        cfg, w = vr_panel.read_config(), self.win
        card = self._section(f, "Live panels")
        row = ttk.Frame(card, style="White.TFrame")
        row.pack(fill="x", pady=(2, 6))
        self.btn = ttk.Button(row, command=self._toggle)
        self.btn.pack(side="left")
        self.btn_demo = ttk.Button(row, text="Show with sample data", command=lambda: self.start(demo=True))
        self.btn_demo.pack(side="left", padx=8)
        ttk.Button(row, text="Strategy panel", command=self.app.open_vr_panel).pack(side="left")
        lmu_theme.flow(row)
        self.state = self._text(card)
        self.on = {}
        for key, text in NAMES.items():
            v = self.on[key] = tk.BooleanVar(w, value=key in cfg["on"])
            box = ttk.Frame(card, style="White.TFrame")
            box.pack(fill="x", pady=1)
            ttk.Checkbutton(box, text=text, variable=v, style="Card.TCheckbutton", command=self._save).pack(side="left")
            tk.Label(box, text=vr_panel.TITLES[key], background=CARD, foreground=MUTED,
                     font=(FONT, 9)).pack(side="left", padx=8)
        opts = ttk.Frame(card, style="White.TFrame")
        opts.pack(fill="x", pady=(8, 0))
        self.size = tk.StringVar(w, value=str(cfg["size"]))
        self.top = tk.BooleanVar(w, value=bool(cfg["top"]))
        self.mph = tk.BooleanVar(w, value=not cfg["kmh"])
        self.center = tk.BooleanVar(w, value=bool(cfg["center"]))
        self.auto = tk.BooleanVar(w, value=bool(cfg.get("auto")))
        ttk.Label(opts, text="Size [%]:", style="WMuted.TLabel").pack(side="left")
        cb = ttk.Combobox(opts, textvariable=self.size, width=5, state="readonly",
                          values=["75", "100", "125", "150", "200"])
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self._save())
        for text, var in (("always on top", self.top), ("mph", self.mph),
                          ("shift lights from the edges to the centre", self.center),
                          ("open together with the app", self.auto)):
            ttk.Checkbutton(opts, text=text, variable=var, style="Card.TCheckbutton",
                            command=self._save).pack(side="left", padx=(0, 12))
        lmu_theme.flow(opts)

        card = self._section(f, "In the headset")
        self._text(card, "The panels are shown in the headset by OpenKneeboard. One click adds them there and turns off "
                         "the TinyPedal windows. OpenKneeboard must be closed.")
        row = ttk.Frame(card, style="White.TFrame")
        row.pack(fill="x", pady=(2, 6))
        ttk.Button(row, text="Show the panels in OpenKneeboard", command=self._kneeboard).pack(side="left")
        self.btn_back = ttk.Button(row, text="Undo", command=lambda: self._kneeboard(back=True))
        self.btn_back.pack(side="left", padx=8)
        lmu_theme.flow(row)
        self._back_state()
        self._text(card, "Do not minimize the panels: OpenKneeboard gets no picture from a minimized window. Other "
                         "windows may cover them.")

        card = self._section(f, "Upshift rpm")
        self.shift = self._text(card)
        row = ttk.Frame(card, style="White.TFrame")
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Measure from the game replays", command=self._replays).pack(side="left")
        ttk.Button(row, text="Measure from my recordings", command=self._measure).pack(side="left", padx=8)
        lmu_theme.flow(row)

    def _back_state(self):
        on = lmu_kneeboard.switched(lmu_kneeboard.settings_dir())
        self.btn_back.configure(state="normal" if on else "disabled")

    def _kneeboard(self, back=False):
        root = lmu_kneeboard.settings_dir()
        try:
            if back:
                lmu_kneeboard.restore(root)
            else:
                lmu_kneeboard.switch(root, [k for k in NAMES if k in vr_panel.read_config()["on"]])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            messagebox.showerror("VR panels", str(e), parent=self.win)
            return
        self._back_state()
        self._note("OpenKneeboard is back to its previous settings." if back else
                   "Done. Start OpenKneeboard: it shows the panels as soon as they are open.")

    def _build_laps(self, f):
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        for text, cmd in (("Load this lap", self._load), ("Back to my best", self._restore),
                          ("From the selected recording", self.from_selected), ("Open file…", self._import),
                          ("Save file…", self._export), ("From TinyPedal…", self._tinypedal),
                          ("Search all recordings", self._scan)):
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=(0, 6))
        lmu_theme.flow(bar)
        info = ttk.Label(f, style="Muted.TLabel", text="The delta and the dashed lines on the panel compare you with "
                         "the lap marked ★. My faster lap replaces it by itself.")
        info.pack(fill="x", pady=(0, 6))
        lmu_theme.autowrap(info)
        box, self.t_combo = self._tree(f, COMBO_COLS, 7)
        box.pack(fill="both", expand=True)
        sort = ttk.Frame(f)
        sort.pack(fill="x", pady=(8, 4))
        self.sort = tk.StringVar(self.win, value="by time")
        for v in ("by time", "by date"):
            ttk.Radiobutton(sort, text=v, value=v, variable=self.sort, style="Page.TRadiobutton",
                            command=self._fill_laps).pack(side="left")
        ttk.Label(sort, text="● = saved with pedals and speed, can be loaded", style="Muted.TLabel").pack(
            side="left", padx=10)
        box, self.t_laps = self._tree(f, LAP_COLS, 9)
        box.pack(fill="both", expand=True)
        self.t_combo.bind("<<TreeviewSelect>>", lambda e: self._fill_laps())
        self.t_laps.bind("<Double-1>", lambda e: self._load() if self.t_laps.identify_row(e.y) else None)

    def _tree(self, parent, cols, height):
        box = ttk.Frame(parent)
        t = ttk.Treeview(box, columns=list(cols), show="headings", selectmode="browse", height=height)
        for c, (text, width) in cols.items():
            t.heading(c, text=text)
            left = c in ("track", "driver", "vehicle")
            t.column(c, width=round(width * self.app.scale), anchor="w" if left else "center", stretch=left)
        sb = ttk.Scrollbar(box, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.tag_configure("ref", background=lmu_theme.tone("#fff5d6"))
        t.tag_configure("off", foreground=MUTED)
        return box, t

    # ------------------------------------------------------------ ustawienia
    def _toggle(self):
        self.stop() if self.running() else self.start()

    def _write(self, new):
        """Otwarte panele same zauwazaja zmiane pliku."""
        try:
            vr_panel.CONFIG.write_text(json.dumps({**vr_panel.read_config(), **new}, indent=1), encoding="utf-8")
        except OSError as e:
            self.app.log(f"Could not save: {e}")

    def _save(self):
        self._write({"on": [k for k, v in self.on.items() if v.get()], "size": int(self.size.get()),
                     "top": self.top.get(), "kmh": not self.mph.get(), "auto": self.auto.get(),
                     "center": self.center.get()})

    def _watch(self):
        """Nowe okrazenie zapisane przez panele albo panel zamkniety krzyzykiem."""
        if not self.is_open():
            return
        cfg = vr_panel.read_config()
        for key, v in self.on.items():
            if v.get() != (key in cfg["on"]):
                v.set(key in cfg["on"])
        if self._stamp() != self.stamp:
            self.fill()
        self.win.after(2000, self._watch)

    def _shift_text(self):
        own = lmu_shift.load_own()
        self.shift.configure(text=(
            "The shift lights fill up one by one. Right after the last red one they all turn blue: shift now. "
            "From the edges to the centre: the three middle ones turn blue. "
            "The rpm is set for each car and gear: this is where the fastest drivers change up in the game replays. "
            "“~” marks a guess for a car without data (just before the limiter)."))
        if own:
            self._note(f"Measured on this computer: rpm for {len(own)} cars.")

    # ------------------------------------------------------------ prace w tle
    def _work(self, start, fn):
        """fn() w watku; zwraca tekst do pokazania."""
        if self.working:
            return
        self.working = True
        self._note(start)

        def run():
            try:
                self.app.q.put(("vr", "worked", fn(), None))
            except (OSError, ValueError, EOFError) as e:
                self.app.q.put(("vr", "worked", "", str(e)))
            except (Exception, SystemExit) as e:     # bez tego przyciski zostalyby zablokowane
                self.app.q.put(("vr", "worked", "", f"{type(e).__name__}: {e}"))
        threading.Thread(target=run, daemon=True).start()

    def _script(self, *cmd):
        """Dlugie liczenie w osobnym procesie o niskim priorytecie, zeby nie zabierac klatek grze."""
        low = subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
        p = subprocess.Popen([sys.executable, "-u", *map(str, cmd)], cwd=str(lmu_paths.DATA), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             env=dict(os.environ, PYTHONIOENCODING="utf-8"), creationflags=NO_WINDOW | low)
        last = ""
        for line in p.stdout:
            last = line.rstrip()
            self.app.q.put(("log", last))
            self.app.q.put(("vr", "note", last))
        return p.wait(), last

    def _measure(self):
        def go():
            rc, last = self._script(lmu_paths.CODE / "lmu_shift.py", self._records())
            if rc and "no usable" not in last:
                raise ValueError(last)
            return ("Too little full-throttle driving in the recordings." if rc else
                    "Done. The panels use it from the next start.")
        self._work("Measuring the upshift rpm…", go)

    def _replays(self):
        def go():
            rc, last = self._script(lmu_paths.CODE / "lmu_shift_replays.py")
            if rc and "[SHIFT] no" not in last:
                raise ValueError(last)
            return ("No usable replays found." if rc else "Done. The panels use it from the next start.")
        self._work("Reading the game replays, this takes a few minutes…", go)

    def _records(self):
        return lmu_paths.DATA / "records"

    def _scan(self):
        def go():
            rc, last = self._script(lmu_paths.CODE / "lmu_refs.py", "--scan", self._records())
            if rc:
                raise ValueError(last)
            return "Done. My best laps from the recordings are on the list."
        self._work("Searching the recordings…", go)

    # ------------------------------------------------------------ najszybsze okrazenia
    def _stamp(self):
        try:
            return sorted((p.name, p.stat().st_mtime_ns) for p in lmu_refs.FOLDER.glob("*.json"))
        except OSError:
            return None

    def fill(self, select=None):
        self.stamp = self._stamp()
        old = select or (self.t_combo.selection() or (None,))[0]
        self.t_combo.delete(*self.t_combo.get_children())
        self.combos = {}
        for d in lmu_refs.everything():
            iid = f"{d['track']}|{d['cls']}"
            self.combos[iid] = d
            ref, own = lmu_refs.reference(d), d["own"][0] if d.get("own") else None
            self.t_combo.insert("", "end", iid=iid, values=(
                d["track"], lmu_classes.class_label(d["cls"]), fmt_lap(ref["time"]) if ref else "—",
                ref.get("driver", "") if ref else "", fmt_lap(own["time"]) if own else "—",
                len(d.get("history") or [])))
        if old in self.combos:
            self.t_combo.selection_set(old)
            self.t_combo.see(old)
        elif self.combos:
            self.t_combo.selection_set(next(iter(self.combos)))
        self._fill_laps()

    def _combo(self):
        sel = self.t_combo.selection()
        return self.combos.get(sel[0]) if sel else None

    def _fill_laps(self):
        self.t_laps.delete(*self.t_laps.get_children())
        self.rows = {}
        d = self._combo()
        if not d:
            return
        ref = lmu_refs.reference(d)
        laps = ([d["ref"]] if d.get("ref") else []) + [o for o in d["own"] if not lmu_refs.same_lap(o, d.get("ref"))]
        laps += [h for h in d.get("history") or [] if not any(lmu_refs.same_lap(h, x) for x in laps)]
        laps.sort(key=lambda x: (not x.get("valid", True), x["time"])) if self.sort.get() == "by time" else \
            laps.sort(key=lambda x: x.get("date", ""), reverse=True)
        for n, lap in enumerate(laps):
            iid = str(n)
            self.rows[iid] = lap
            is_ref, full = lmu_refs.same_lap(lap, ref), bool(lap.get("delta"))
            self.t_laps.insert("", "end", iid=iid, tags=("ref",) if is_ref else () if full else ("off",), values=(
                "★" if is_ref else "●" if full else "", fmt_lap(lap["time"]) + ("" if lap.get("valid", True) else " ✕"),
                lap.get("driver", ""), lap.get("date", ""), SOURCES.get(lap.get("source"), ""), lap.get("vehicle", "")))

    def _selected(self):
        """(zestaw, okrazenie z pelnym zapisem) albo None z wyjasnieniem."""
        d, sel = self._combo(), self.t_laps.selection()
        lap = self.rows.get(sel[0]) if sel else None
        if not d or not lap:
            messagebox.showinfo("Fastest laps", "Select a lap on the list first.", parent=self.win)
        elif not lap.get("delta"):
            messagebox.showinfo("Fastest laps", "Only the time of this lap was saved. Laps marked ● can be loaded.",
                                parent=self.win)
        else:
            return d, lap
        return None

    def _load(self):
        got = self._selected()
        if got:
            d, lap = got
            best = d["own"] and lmu_refs.same_lap(lap, d["own"][0])
            lmu_refs.set_ref(d["track"], d["cls"], None if best else lap)
            self.fill()

    def _restore(self):
        d = self._combo()
        if d:
            lmu_refs.set_ref(d["track"], d["cls"], None)
            self.fill()

    def from_selected(self):
        """Najszybsze okrazenie kierowcy zaznaczonego w wynikach (bez zaznaczenia: moje)."""
        info = self.app._info()
        if not info or info["kind"] != "session":
            messagebox.showinfo("Fastest laps", "Select a session on the left and a driver in the results first.",
                                parent=self.win if self.is_open() else self.app.root)
            return
        self.open(1)
        path, who = info["path"], self.app._board_driver() or info.get("player")

        def go():
            got = lmu_refs.from_recording(path, who)
            if not got:
                raise ValueError("no complete lap in the recording")
            lmu_refs.set_ref(*got)
            return f"Loaded: {fmt_lap(got[2]['time'])}  {got[2]['driver']}"
        self._work("Reading the recording…", go)

    def _import(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("TinyPedal Best Lap", "*.tplap")])
        if not path:
            return
        try:
            track, cls, lap = lmu_refs.read_tplap(Path(path))
            lmu_refs.set_ref(track, cls, lap)
        except (ValueError, OSError) as e:
            messagebox.showerror("Fastest laps", f"Could not open the file.\n\n{e}", parent=self.win)
            return
        self.fill(f"{track}|{cls}")

    def _export(self):
        got = self._selected()
        if not got:
            return
        d, lap = got
        name = lmu_refs.file_for(d["track"], d["cls"]).stem + f" {fmt_lap(lap['time']).replace(':', '.')}.tplap"
        path = filedialog.asksaveasfilename(parent=self.win, initialfile=name, defaultextension=".tplap",
                                            filetypes=[("TinyPedal Best Lap", "*.tplap")])
        if path:
            try:
                lmu_refs.write_tplap(Path(path), d["track"], d["cls"], lap)
            except OSError as e:
                messagebox.showerror("Fastest laps", f"Could not save: {e}", parent=self.win)

    def _tinypedal(self):
        start = Path(os.environ.get("APPDATA", "")) / "TinyPedal"
        folder = filedialog.askdirectory(parent=self.win, title="TinyPedal", mustexist=True,
                                         **({"initialdir": str(start)} if start.is_dir() else {}))
        if not folder:
            return

        me = self.app.player_var.get().strip()

        def go():
            n = lmu_refs.from_tinypedal(Path(folder), me)
            if not n:
                raise ValueError("there are no best laps in this folder")
            return f"Copied laps: {n}."
        self._work("Copying laps from TinyPedal…", go)

"""Brake co-pilot window for the LMU Telemetry app.

Pick a track (or "follow the game"), see the callouts, preview them with sound, then
press Start: copilot.py runs in the background and speaks before every braking zone.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

import copilot
import lmu_theme
import track_analysis

BASE = Path(__file__).resolve().parent
STOP_FILE = BASE / "copilot_audio" / ".stop"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8")
AUTO = "auto — follow the game"
REF_FASTEST = "fastest lap on the track"
REF_MINE = "my best lap"
SIGNAL_OFF = "nothing"
SIGNAL_POINT = "one beep"
SIGNAL_COUNT = "countdown: beep, beep, BEEP"
SIGNAL_KEYS = {SIGNAL_OFF: "off", SIGNAL_POINT: "point", SIGNAL_COUNT: "countdown"}
KIND = {"exact": "on the board", "late": "after the board", "early": "before the board"}


class CopilotWindow:
    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.cfg = dict(app.settings.get("copilot") or {})
        self.proc = None
        self.q: queue.Queue = queue.Queue()
        self.win = None

    # ------------------------------------------------------------ window
    def show(self):
        if self.win and self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            return
        w = self.win = tk.Toplevel(self.root)
        w.title("Brake co-pilot")
        w.geometry("980x660")
        w.minsize(720, 480)
        w.configure(background=lmu_theme.BG)
        w.protocol("WM_DELETE_WINDOW", self.hide)

        top = ttk.Frame(w, style="Card.TFrame", padding=12)
        top.pack(fill="x", padx=12, pady=(12, 6))
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Track:", style="WMuted.TLabel").grid(row=0, column=0, sticky="w")
        self.track_var = tk.StringVar(value=self.cfg.get("track", AUTO))
        tracks = [AUTO] + self._tracks()
        self.track_cb = ttk.Combobox(top, textvariable=self.track_var, values=tracks,
                                     state="readonly", width=46)
        self.track_cb.grid(row=0, column=1, sticky="w", padx=(6, 12))
        self.track_cb.bind("<<ComboboxSelected>>", lambda e: self.load_zones())

        ttk.Label(top, text="Reference:", style="WMuted.TLabel").grid(row=0, column=2, sticky="w")
        self.ref_var = tk.StringVar(value=self.cfg.get("ref", REF_FASTEST))
        cb = ttk.Combobox(top, textvariable=self.ref_var, values=[REF_FASTEST, REF_MINE],
                          state="readonly", width=24)
        cb.grid(row=0, column=3, sticky="w", padx=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self.load_zones())

        opts = ttk.Frame(top, style="White.TFrame")
        opts.grid(row=1, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Label(opts, text="Board offset (m):", style="WMuted.TLabel").pack(side="left")
        self.offset_var = tk.StringVar(value=str(self.cfg.get("offset", 0)))
        sp = ttk.Spinbox(opts, from_=-100, to=100, increment=5, width=5,
                         textvariable=self.offset_var, command=self.load_zones)
        sp.pack(side="left", padx=(4, 14))
        sp.bind("<Return>", lambda e: self.load_zones())
        ttk.Label(opts, text="Finish callout before braking (s):",
                  style="WMuted.TLabel").pack(side="left")
        self.margin_var = tk.StringVar(value=str(self.cfg.get("margin", 1.0)))
        ttk.Spinbox(opts, from_=0.3, to=3.0, increment=0.1, width=5,
                    textvariable=self.margin_var).pack(side="left", padx=(4, 14))
        self.force_var = tk.BooleanVar(value=self.cfg.get("force", True))
        ttk.Checkbutton(opts, text="say force (light/medium/hard)", style="Card.TCheckbutton",
                        variable=self.force_var, command=self.load_zones).pack(side="left",
                                                                              padx=(0, 14))
        ttk.Label(opts, text="Voice:", style="WMuted.TLabel").pack(side="left")
        self.voice_var = tk.StringVar(value=self.cfg.get("voice", "auto"))
        self.voice_cb = ttk.Combobox(opts, textvariable=self.voice_var, values=["auto"],
                                     state="readonly", width=26)
        self.voice_cb.pack(side="left", padx=(4, 0))
        threading.Thread(target=self._load_voices, daemon=True).start()

        sig = ttk.Frame(top, style="White.TFrame")
        sig.grid(row=2, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Label(sig, text="At the braking point:", style="WMuted.TLabel").pack(side="left")
        old_beep = self.cfg.get("beep", True)
        self.signal_var = tk.StringVar(value=self.cfg.get("signal", SIGNAL_POINT if old_beep
                                                         else SIGNAL_OFF))
        ttk.Combobox(sig, textvariable=self.signal_var, state="readonly", width=30,
                     values=[SIGNAL_OFF, SIGNAL_POINT, SIGNAL_COUNT]).pack(side="left",
                                                                          padx=(4, 14))
        ttk.Label(sig, text="Beeps earlier by (s):", style="WMuted.TLabel").pack(side="left")
        self.early_var = tk.StringVar(value=str(self.cfg.get("early", 0.0)))
        ttk.Spinbox(sig, from_=0.0, to=0.8, increment=0.05, width=5,
                    textvariable=self.early_var).pack(side="left", padx=(4, 14))
        self.chime_var = tk.BooleanVar(value=self.cfg.get("chime", False))
        ttk.Checkbutton(sig, text="chime before the callout", style="Card.TCheckbutton",
                        variable=self.chime_var).pack(side="left")

        bar = ttk.Frame(w)
        bar.pack(fill="x", padx=12, pady=(4, 6))
        self.btn_start = ttk.Button(bar, text="▶  Start co-pilot", style="Accent.TButton",
                                    command=self.toggle)
        self.btn_start.pack(side="left")
        self.btn_preview = ttk.Button(bar, text="Preview lap (sound)", command=self.preview)
        self.btn_preview.pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Refresh", command=self.load_zones).pack(side="left", padx=(8, 0))
        self.state_lbl = ttk.Label(bar, text="Stopped", style="Muted.TLabel")
        self.state_lbl.pack(side="left", padx=(14, 0))

        self.ref_lbl = ttk.Label(w, text="", style="Muted.TLabel", padding=(14, 0))
        self.ref_lbl.pack(fill="x")

        tf = ttk.Frame(w)
        tf.pack(fill="both", expand=True, padx=12, pady=(6, 6))
        cols = ("n", "brake", "apex", "to", "speed", "force", "call", "how")
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", height=10)
        for c, (t, wd, an) in {
            "n": ("Zone", 55, "center"), "brake": ("Brake at [m]", 95, "e"),
            "apex": ("Apex [m]", 80, "e"), "to": ("To apex [m]", 90, "e"),
            "speed": ("Speed [km/h]", 110, "center"), "force": ("Force", 70, "center"),
            "call": ("Callout", 200, "w"),
            "how": ("Meaning", 130, "w"),
        }.items():
            self.tree.heading(c, text=t)
            self.tree.column(c, width=wd, anchor=an)
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.out = tk.Text(w, height=7, wrap="word", font=("Consolas", 9),
                           background=lmu_theme.CARD, foreground=lmu_theme.TEXT,
                           relief="flat", borderwidth=0, padx=8, pady=6)
        self.out.pack(fill="x", padx=12, pady=(0, 12))
        self.out.configure(state="disabled")

        ttk.Label(w, style="Muted.TLabel", padding=(14, 0, 14, 10), wraplength=820,
                  text="Numbers are the distance from the braking point to the corner apex of "
                       "the reference lap, rounded to 50 m boards: 'late 150' = a bit after the "
                       "150 board (~140 m), 'early 150' = a bit before it (~160–170 m). If they "
                       "do not match the boards on a track, set the board offset.").pack(fill="x")
        self.root.after(150, self._poll)
        self.load_zones()

    def hide(self):
        self.save()
        if self.win:
            self.win.withdraw()

    def _tracks(self):
        try:
            return sorted({m.get("track") for p in (BASE / "records").glob("*.csv.gz")
                           for m in [track_analysis.meta_for(p)] if m.get("track")})
        except Exception:
            return []

    def _load_voices(self):
        try:
            vs = copilot.list_voices()
        except Exception:
            vs = []
        self.q.put(("voices", [f"{n} ({c})" for n, c in vs]))

    def _voice_name(self):
        v = self.voice_var.get()
        return None if v in ("", "auto") else v.rsplit(" (", 1)[0]

    def _lang(self):
        v = self.voice_var.get()
        if v not in ("", "auto") and "(" in v:
            return "pl" if v.rsplit("(", 1)[1].lower().startswith("pl") else "en"
        return None

    def _driver(self):
        if self.ref_var.get() == REF_MINE:
            return (self.app.player_var.get().strip() if hasattr(self.app, "player_var") else "") or None
        return None

    def _margin(self):
        try:
            return max(0.2, min(4.0, float(self.margin_var.get().replace(",", "."))))
        except ValueError:
            return 1.0

    def _early(self):
        try:
            return max(0.0, min(1.0, float(self.early_var.get().replace(",", "."))))
        except ValueError:
            return 0.0

    def _offset(self):
        try:
            return float(self.offset_var.get().replace(",", "."))
        except ValueError:
            return 0.0

    # ------------------------------------------------------------ zones
    def load_zones(self):
        self.save()
        track = self.track_var.get()
        self.tree.delete(*self.tree.get_children())
        if track == AUTO:
            self.ref_lbl.configure(text="Follows the track you drive in LMU; callouts are "
                                        "prepared when the session loads.")
            return
        self.ref_lbl.configure(text="Preparing callouts… (first time on a track takes ~1 min)")
        args = (track, self._driver(), self._offset(), self._lang(), self._voice_name(), 2,
                bool(self.force_var.get()))
        self.gen = getattr(self, "gen", 0) + 1
        gen = self.gen

        def work():
            try:
                ref, zones, _s, _snd, lang = copilot.prepare(*args, log=lambda m: self.q.put(("out", m)))
                self.q.put(("zones", gen, track, ref, zones, lang))
            except Exception as e:
                self.q.put(("zones_err", gen, track, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _show_zones(self, gen, track, ref, zones, lang):
        if gen != getattr(self, "gen", 0) or track != self.track_var.get():
            return                      # an older request finished after a newer one
        self.tree.delete(*self.tree.get_children())
        for z in zones:
            self.tree.insert("", "end", values=(
                f"H{z['n']}", f"{z['brake_d']:.0f}", f"{z['apex_d']:.0f}", f"{z['to_apex']:.0f}",
                f"{z['v_entry']:.0f} → {z['v_min']:.0f}", z["force"], z["phrase"],
                KIND.get(z["kind"], "")))
        src = {"pedal": "brake pedal", "speed": "speed trace (online rival)"}.get(
            zones[0]["source"] if zones else "", "")
        self.ref_lbl.configure(
            text=f"Reference: {ref['driver']}  {track_analysis.fmt_lap(ref['lap_time'])}  "
                 f"({ref['vehicle']})  ·  {len(zones)} zones  ·  from {src}  ·  voice: "
                 f"{'Polish' if lang == 'pl' else 'English'}")

    # ------------------------------------------------------------ run
    def _cmd(self, extra):
        cmd = [sys.executable, "-u", str(BASE / "copilot.py"),
               "--track", "auto" if self.track_var.get() == AUTO else self.track_var.get(),
               "--offset", str(self._offset()), "--margin", str(self._margin()),
               "--stop-file", str(STOP_FILE)]
        cmd += ["--signal", SIGNAL_KEYS.get(self.signal_var.get(), "point"),
                "--beep-early", str(self._early())]
        if self.chime_var.get():
            cmd.append("--chime")
        if not self.force_var.get():
            cmd.append("--no-force")
        if self._driver():
            cmd += ["--driver", self._driver()]
        if self._voice_name():
            cmd += ["--voice", self._voice_name()]
        if self._lang():
            cmd += ["--lang", self._lang()]
        return cmd + extra

    def running(self):
        return bool(self.proc and self.proc.poll() is None)

    def toggle(self):
        if self.running():
            self.stop()
        else:
            self.start([])

    def preview(self):
        if self.track_var.get() == AUTO:
            messagebox.showinfo("Co-pilot", "Pick a track to preview its callouts.", parent=self.win)
            return
        if self.running():
            self.stop()
        self.start(["--simulate"], label="Preview")

    def start(self, extra, label="Running"):
        self.save()
        self._stop_now()                # never two co-pilots at once
        try:
            STOP_FILE.parent.mkdir(exist_ok=True)
            STOP_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            self.proc = subprocess.Popen(self._cmd(extra), cwd=str(BASE), stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                         errors="replace", bufsize=1, env=CHILD_ENV,
                                         creationflags=NO_WINDOW)
        except Exception as e:
            messagebox.showerror("Co-pilot", f"Could not start: {e}", parent=self.win)
            return
        self.btn_start.configure(text="■  Stop co-pilot", style="Stop.TButton")
        self.state_lbl.configure(text=f"{label}…")
        self.app.log(f"co-pilot: {label.lower()} ({self.track_var.get()})")

        def reader(proc):
            for line in proc.stdout:
                self.q.put(("out", line.rstrip()))
            self.q.put(("done", proc, proc.wait()))

        threading.Thread(target=reader, args=(self.proc,), daemon=True).start()

    def _stop_now(self, wait=1.5):
        """Stop the running co-pilot and wait for it (kill if it does not react)."""
        proc = self.proc
        if not proc or proc.poll() is not None:
            return
        try:
            STOP_FILE.write_text("", encoding="utf-8")
        except Exception:
            pass
        try:
            proc.wait(timeout=wait)
        except Exception:
            proc.kill()
            try:
                proc.wait(timeout=2)
            except Exception:
                pass

    def stop(self):
        if not self.running():
            return
        try:
            STOP_FILE.write_text("", encoding="utf-8")
        except Exception:
            pass

        def kill(proc):
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()

        threading.Thread(target=kill, args=(self.proc,), daemon=True).start()

    def _out(self, line):
        if not self.win or not self.win.winfo_exists():
            return
        self.out.configure(state="normal")
        self.out.insert("end", line + "\n")
        self.out.see("end")
        self.out.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                it = self.q.get_nowait()
                kind = it[0]
                if kind == "out":
                    self._out(it[1])
                elif kind == "zones":
                    self._show_zones(*it[1:])
                elif kind == "zones_err":
                    if it[1] == getattr(self, "gen", 0) and it[2] == self.track_var.get():
                        self.ref_lbl.configure(text=f"No callouts: {it[3]}")
                elif kind == "voices":
                    self.voice_cb.configure(values=["auto"] + it[1])
                elif kind == "done":
                    if it[1] is not self.proc:
                        continue            # an older process finished, not the current one
                    self.proc = None
                    self.btn_start.configure(text="▶  Start co-pilot", style="Accent.TButton")
                    self.state_lbl.configure(text="Stopped")
        except queue.Empty:
            pass
        if self.win and self.win.winfo_exists():
            self.root.after(150, self._poll)

    def save(self):
        if not self.win:
            return
        self.cfg = {"track": self.track_var.get(), "ref": self.ref_var.get(),
                    "offset": self._offset(), "margin": self.margin_var.get(),
                    "signal": self.signal_var.get(), "early": self._early(),
                    "chime": bool(self.chime_var.get()), "force": bool(self.force_var.get()),
                    "voice": self.voice_var.get()}
        self.app.settings["copilot"] = self.cfg
        try:
            self.app.save_settings()
        except Exception:
            pass

    def close(self):
        self.save()
        self._stop_now()

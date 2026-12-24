"""Brake assist window: brake like a reference lap in OFFLINE practice (vJoy)."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

import brakeassist
import lmu_theme
import lmu_vjoy
import track_analysis
import copilot
import corner_view
import lmu_chart

BASE = Path(__file__).resolve().parent
STOP_FILE = BASE / "copilot_audio" / ".assist_stop"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8")
MODE_ALT = "add to my pedal (LMU Alternative Brake = vJoy)"
MODE_MERGE = "merge (LMU Brake = vJoy, my pedal read by this app)"
VJOY_URL = "https://github.com/BrunnerInnovation/vJoy/releases"


class BrakeAssistWindow:
    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.cfg = dict(app.settings.get("brakeassist") or {})
        self.q: queue.Queue = queue.Queue()
        self.proc = None
        self.win = None
        self.refs = []
        self.zones = []
        self.zone_vars = {}
        self.gen = 0

    # ------------------------------------------------------------ window
    def show(self):
        if self.win and self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            return
        w = self.win = tk.Toplevel(self.root)
        w.title("Brake assist — offline practice")
        w.geometry("1180x940")
        w.minsize(820, 560)
        w.configure(background=lmu_theme.BG)
        w.protocol("WM_DELETE_WINDOW", self.hide)

        warn = tk.Label(w, background="#fff4d6", foreground="#5c4400", anchor="w", justify="left",
                        padx=12, pady=8, wraplength=960, font=(None, 9),
                        text="OFFLINE PRACTICE ONLY. The assist presses the brake for you like the "
                             "reference lap so you can feel the car in a corner. It switches itself "
                             "off in online sessions, in the pits, in replays and when the game data "
                             "stops. Using it online would be a driving aid against fair play.")
        warn.pack(fill="x", padx=12, pady=(12, 6))

        top = ttk.Frame(w, style="Card.TFrame", padding=12)
        top.pack(fill="x", padx=12, pady=(0, 6))
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Track:", style="WMuted.TLabel").grid(row=0, column=0, sticky="w")
        self.track_var = tk.StringVar(value=self.cfg.get("track", ""))
        tracks = self._tracks()
        if self.track_var.get() not in tracks and tracks:
            self.track_var.set(tracks[0])
        cb = ttk.Combobox(top, textvariable=self.track_var, values=tracks, state="readonly", width=46)
        cb.grid(row=0, column=1, sticky="w", padx=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self.load_refs())

        ttk.Label(top, text="Reference lap (only laps with a real brake pedal trace — "
                            "your laps and game imports; pick the same car class you drive):",
                  style="WMuted.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 4))
        rf = ttk.Frame(top, style="White.TFrame")
        rf.grid(row=2, column=0, columnspan=2, sticky="ew")
        cols = ("i", "time", "driver", "class", "car", "file")
        self.ref_tree = ttk.Treeview(rf, columns=cols, show="headings", height=5, selectmode="browse")
        for c, (t, wd) in {"i": ("#", 34), "time": ("Lap", 80), "driver": ("Driver", 170),
                           "class": ("Class", 90), "car": ("Car", 260), "file": ("Session", 300)}.items():
            self.ref_tree.heading(c, text=t)
            self.ref_tree.column(c, width=wd, anchor="w")
        self.ref_tree.pack(side="left", fill="x", expand=True)
        self.ref_tree.bind("<<TreeviewSelect>>", lambda e: self.load_zones())

        zf = ttk.Frame(top, style="White.TFrame")
        zf.grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(zf, text="Braking zones:", style="WMuted.TLabel").pack(side="left", anchor="n")
        ttk.Button(zf, text="all", command=lambda: self._all_zones(True)).pack(side="left",
                                                                              anchor="n", padx=(6, 0))
        ttk.Button(zf, text="none", command=lambda: self._all_zones(False)).pack(
            side="left", anchor="n", padx=(4, 10))
        self.zone_box = ttk.Frame(zf, style="White.TFrame")
        self.zone_box.pack(side="left")

        of = ttk.Frame(top, style="White.TFrame")
        of.grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(of, text="Strength (%):", style="WMuted.TLabel").pack(side="left")
        self.strength_var = tk.StringVar(value=str(self.cfg.get("strength", 100)))
        self.strength_var.trace_add("write", lambda *a: self._update_assist_line())
        ttk.Spinbox(of, from_=30, to=120, increment=5, width=5,
                    textvariable=self.strength_var).pack(side="left", padx=(4, 14))
        ttk.Label(of, text="Lookahead (ms):", style="WMuted.TLabel").pack(side="left")
        self.look_var = tk.StringVar(value=str(self.cfg.get("lookahead", 60)))
        ttk.Spinbox(of, from_=0, to=200, increment=10, width=5,
                    textvariable=self.look_var).pack(side="left", padx=(4, 14))
        ttk.Label(of, text="vJoy device / axis:", style="WMuted.TLabel").pack(side="left")
        self.dev_var = tk.StringVar(value=str(self.cfg.get("device", 1)))
        ttk.Spinbox(of, from_=1, to=16, width=3, textvariable=self.dev_var).pack(side="left",
                                                                                padx=(4, 4))
        self.axis_var = tk.StringVar(value=self.cfg.get("axis", "Z"))
        ttk.Combobox(of, textvariable=self.axis_var, values=list(lmu_vjoy.AXES), width=5,
                     state="readonly").pack(side="left")

        mf = ttk.Frame(top, style="White.TFrame")
        mf.grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(mf, text="Mode:", style="WMuted.TLabel").pack(side="left")
        self.mode_var = tk.StringVar(value=self.cfg.get("mode", MODE_ALT))
        ttk.Combobox(mf, textvariable=self.mode_var, values=[MODE_ALT, MODE_MERGE], width=52,
                     state="readonly").pack(side="left", padx=(4, 14))
        self.pedal_lbl = ttk.Label(mf, style="WMuted.TLabel", text=self._pedal_text())
        self.pedal_lbl.pack(side="left")
        ttk.Button(mf, text="Detect my brake pedal", command=self.detect_pedal).pack(
            side="left", padx=(8, 0))

        bar = ttk.Frame(w)
        bar.pack(fill="x", padx=12, pady=(4, 6))
        self.btn_start = ttk.Button(bar, text="▶  Start assist", style="Accent.TButton",
                                    command=self.toggle)
        self.btn_start.pack(side="left")
        ttk.Button(bar, text="Test pulse (50% for 2 s)", command=self.test_pulse).pack(
            side="left", padx=(8, 0))
        ttk.Button(bar, text="Check what it would send", command=self.simulate).pack(
            side="left", padx=(8, 0))
        self.vjoy_lbl = ttk.Label(bar, style="Muted.TLabel", text=self._vjoy_text())
        self.vjoy_lbl.pack(side="left", padx=(14, 0))

        vf = ttk.Frame(w)
        vf.pack(fill="x", padx=12, pady=(0, 4))
        ttk.Label(vf, text="Show in telemetry:", style="Muted.TLabel").pack(side="left")
        self.show_var = tk.StringVar(value="")
        self.show_cb = ttk.Combobox(vf, textvariable=self.show_var, values=[], width=30,
                                    state="readonly")
        self.show_cb.pack(side="left", padx=(6, 0))
        self.show_cb.bind("<<ComboboxSelected>>", lambda e: self._show_zone())
        ttk.Label(vf, style="Muted.TLabel",
                  text="  dark dashed line on the brake chart = exactly what the assist sends (selected zones × strength)").pack(side="left")
        self.view = corner_view.CornerView(w, self.app, "assist", ref_note="assist",
                                           brake_label="assist brakes here")
        self.view.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.out = tk.Text(w, height=5, wrap="word", font=("Consolas", 9),
                           background=lmu_theme.CARD, foreground=lmu_theme.TEXT,
                           relief="flat", borderwidth=0, padx=8, pady=6)
        self.out.pack(fill="x", padx=12, pady=(0, 6))
        self.out.configure(state="disabled")
        ttk.Label(w, style="Muted.TLabel", padding=(14, 0, 14, 10), wraplength=960, justify="left",
                  text="Setup once: 1) install vJoy (" + VJOY_URL + "). 2) LMU → Settings → "
                       "Controls → Brake: add the vJoy axis as the ALTERNATIVE brake (keep your "
                       "pedal as the main one) — use Test pulse while assigning. 3) Pick a track, "
                       "a reference lap and zones, press Start, then drive an offline practice "
                       "session. If LMU ignores the alternative binding, use merge mode: bind Brake "
                       "to vJoy only and detect your pedal here (the assist must then run for "
                       "your brake to work).").pack(fill="x")
        self.root.after(150, self._poll)
        self.load_refs()

    def hide(self):
        self.save()
        if self.win:
            self.win.withdraw()

    def close(self):
        self.save()
        self._stop_now()

    # ------------------------------------------------------------ helpers
    def _tracks(self):
        try:
            return sorted({m.get("track") for p in (BASE / "records").glob("*.csv.gz")
                           for m in [track_analysis.meta_for(p)] if m.get("track")})
        except Exception:
            return []

    def _vjoy_text(self):
        if not lmu_vjoy.find_dll():
            return "vJoy: not installed"
        try:
            return f"vJoy device {self.dev_var.get()}: {lmu_vjoy.VJoy(int(self.dev_var.get()), self.axis_var.get()).status()}"
        except Exception as e:
            return f"vJoy: {e}"

    def _pedal_text(self):
        p = self.cfg.get("pedal")
        return f"pedal: controller {p['dev']} axis {p['axis']}" if p else "pedal: not detected"

    def _num(self, var, default, lo, hi):
        try:
            return max(lo, min(hi, float(var.get().replace(",", "."))))
        except ValueError:
            return default

    def _out(self, line):
        if not self.win or not self.win.winfo_exists():
            return
        self.out.configure(state="normal")
        self.out.insert("end", line + "\n")
        self.out.see("end")
        self.out.configure(state="disabled")

    # ------------------------------------------------------------ data
    def load_refs(self):
        self.save()
        track = self.track_var.get()
        self.ref_tree.delete(*self.ref_tree.get_children())
        self._set_zones([])
        self.view.set_track(track)
        if not track:
            return
        self._out(f"Looking for reference laps on {track}… (first time can take ~1 min)")
        self.gen += 1
        gen = self.gen

        player = (self.app.player_var.get().strip() if hasattr(self.app, "player_var") else "") \
            or self.app.settings.get("player", "")

        def work():
            try:
                refs, _ = brakeassist.list_refs(track)
                self.q.put(("refs", gen, refs))
            except Exception as e:
                self.q.put(("out", f"No reference laps: {e}"))
                return
            try:
                self.q.put(("sessions", track, copilot.session_laps(track, player)))
            except Exception as e:
                self.q.put(("out", f"sessions: {e}"))

        threading.Thread(target=work, daemon=True).start()

    def _show_refs(self, gen, refs):
        if gen != self.gen:
            return
        self.refs = refs
        self.ref_tree.delete(*self.ref_tree.get_children())
        for i, r in enumerate(refs):
            self.ref_tree.insert("", "end", iid=str(i), values=(
                i, track_analysis.fmt_lap(r["duration"]), r["driver"], r.get("class") or "?",
                r["vehicle"], Path(r["file"]).name))
        if not refs:
            self._out("No lap with a real brake pedal trace on this track. Record your own laps "
                      "or import game telemetry (online rivals' pedals are too sparse).")
            return
        want = str(min(int(self.cfg.get("ref", 0)), len(refs) - 1)) \
            if self.cfg.get("track") == self.track_var.get() else "0"
        self.ref_tree.selection_set(want)
        self._out(f"{len(refs)} reference laps.")

    def _ref_index(self):
        sel = self.ref_tree.selection()
        return int(sel[0]) if sel else 0

    def load_zones(self):
        if not self.refs:
            return
        ref = self.refs[self._ref_index()]
        self.gen += 1
        gen = self.gen

        def work():
            try:
                _t, zones, L = brakeassist.build_trace(ref)
                prof = copilot._compact(copilot.lap_samples(ref, L), L)
                self.q.put(("zones", gen, zones, ref, prof, L))
            except Exception as e:
                self.q.put(("out", f"Reference not usable: {e}"))

        threading.Thread(target=work, daemon=True).start()

    def _set_zones(self, zones):
        for c in self.zone_box.winfo_children():
            c.destroy()
        self.zone_vars = {}
        saved = self.cfg.get("zones")
        for i, z in enumerate(zones):
            on = True if saved in (None, "all") else z["n"] in saved
            v = tk.BooleanVar(value=on)
            self.zone_vars[z["n"]] = v
            ttk.Checkbutton(self.zone_box, text=f"H{z['n']} ({z['brake_d']:.0f} m, "
                                                f"{z['v_entry']:.0f}→{z['v_min']:.0f})",
                            style="Card.TCheckbutton", variable=v,
                            command=self._update_assist_line).grid(
                row=i // 4, column=i % 4, sticky="w", padx=(0, 6))
        self.zones = zones

    def _show_zone(self):
        i = self.show_cb.current()
        if 0 <= i < len(self.zones):
            self.view.show_zone(self.zones[i]["n"])

    def _all_zones(self, on):
        for v in self.zone_vars.values():
            v.set(on)
        self._update_assist_line()

    def _update_assist_line(self):
        """Dark dashed line on the brake chart = exactly what the assist sends (zones x strength)."""
        view = getattr(self, "view", None)
        prof = view.ref_profile if view else None
        if not prof or not prof.get("b") or prof["b"][0] is None or not self.zones:
            if view:
                view.extra = []
            return
        L = view.track_len
        st = prof["step"]
        k = self._num(self.strength_var, 100, 30, 120) / 100.0
        on = [z for z in self.zones if self.zone_vars.get(z["n"]) is None or self.zone_vars[z["n"]].get()]
        out = [0.0] * len(prof["b"])
        for z in on:
            a, b = z["brake_d"] - 4, z["end_d"] + 10
            if b < a:
                b += L
            i = int(a // st)
            while i * st <= b:
                j = i % len(out)
                out[j] = max(out[j], min(1.0, (prof["b"][j] or 0.0) * k))
                i += 1
        line = lmu_chart.line_kw(lmu_chart.style_of(self.app.settings, "assist:out"), "#3a3a3c",
                                 2.2, (6, 3))
        view.extra = [(f"assist output ({k * 100:.0f}%)", line, {"step": st, "b": out})]
        view.redraw(keep_zoom=True)

    def _zones_arg(self):
        sel = [n for n, v in self.zone_vars.items() if v.get()]
        if not self.zone_vars or len(sel) == len(self.zone_vars):
            return "all"
        return ",".join(map(str, sel)) if sel else ""

    # ------------------------------------------------------------ pedal / vJoy
    def detect_pedal(self):
        devs = lmu_vjoy.list_devices()
        devs = [d for d in devs if "vjoy" not in d[1].lower()]
        if not devs:
            messagebox.showinfo("Brake pedal", "No game controller found. Connect the wheel/pedals.",
                                parent=self.win)
            return
        if not messagebox.askokcancel(
                "Brake pedal", "After OK: press the BRAKE pedal fully and release it, "
                               "a few times, within 4 seconds.\n\nControllers: " +
                               ", ".join(f"{i}: {n}" for i, n, _a in devs), parent=self.win):
            return

        def work():
            best = None
            for i, name, _a in devs:
                try:
                    axis, rest, full = lmu_vjoy.detect_axis(i, 4.0 / len(devs) if len(devs) > 1 else 4.0)
                    best = (i, name, axis, rest, full)
                    break
                except Exception:
                    continue
            self.q.put(("pedal", best))

        threading.Thread(target=work, daemon=True).start()

    def _pedal_done(self, best):
        if not best:
            messagebox.showwarning("Brake pedal", "No pedal movement detected. Try again and press "
                                                  "the brake fully.", parent=self.win)
            return
        i, name, axis, rest, full = best
        self.cfg["pedal"] = {"dev": i, "name": name, "axis": axis, "rest": rest, "full": full}
        self.pedal_lbl.configure(text=self._pedal_text())
        self._out(f"Brake pedal: {name} (controller {i}) axis {axis}, rest {rest:.0f}, full {full:.0f}")
        self.save()

    # ------------------------------------------------------------ run
    def _base_cmd(self):
        return [sys.executable, "-u", str(BASE / "brakeassist.py"),
                "--device", str(int(self._num(self.dev_var, 1, 1, 16))), "--axis", self.axis_var.get()]

    def _cmd(self, extra):
        cmd = self._base_cmd() + [
            "--track", self.track_var.get(), "--ref", str(self._ref_index()),
            "--zones", self._zones_arg() or "0",
            "--strength", str(self._num(self.strength_var, 100, 30, 120)),
            "--lookahead-ms", str(self._num(self.look_var, 60, 0, 300)),
            "--mode", "merge" if self.mode_var.get() == MODE_MERGE else "alt",
            "--stop-file", str(STOP_FILE)]
        p = self.cfg.get("pedal")
        if self.mode_var.get() == MODE_MERGE and p:
            cmd += ["--pedal-dev", str(p["dev"]), "--pedal-axis", p["axis"],
                    "--pedal-rest", str(p["rest"]), "--pedal-full", str(p["full"])]
        return cmd + extra

    def running(self):
        return bool(self.proc and self.proc.poll() is None)

    def toggle(self):
        if self.running():
            self.stop()
            return
        if not self.track_var.get() or not self.refs:
            messagebox.showinfo("Brake assist", "Pick a track with a reference lap first.",
                                parent=self.win)
            return
        if self._zones_arg() == "":
            messagebox.showinfo("Brake assist", "Select at least one braking zone.", parent=self.win)
            return
        if self.mode_var.get() == MODE_MERGE and not self.cfg.get("pedal"):
            messagebox.showinfo("Brake assist", "Merge mode needs your brake pedal: click "
                                                "'Detect my brake pedal'.", parent=self.win)
            return
        self._run(self._cmd([]), "Assist running")

    def test_pulse(self):
        if self.running():
            messagebox.showinfo("Brake assist", "Stop the assist first.", parent=self.win)
            return
        self._run(self._base_cmd() + ["--test-pulse"], "Test pulse")

    def simulate(self):
        if not self.refs:
            return
        self._run(self._cmd(["--simulate"]), "Check")

    def _run(self, cmd, label):
        self.save()
        self._stop_now()
        try:
            STOP_FILE.parent.mkdir(exist_ok=True)
            STOP_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            self.proc = subprocess.Popen(cmd, cwd=str(BASE), stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                         errors="replace", bufsize=1, env=CHILD_ENV,
                                         creationflags=NO_WINDOW)
        except Exception as e:
            messagebox.showerror("Brake assist", f"Could not start: {e}", parent=self.win)
            return
        if label == "Assist running":
            self.btn_start.configure(text="■  Stop assist", style="Stop.TButton")
        self._out(f"— {label} —")
        self.app.log(f"brake assist: {label.lower()} ({self.track_var.get()})")

        def reader(proc):
            for line in proc.stdout:
                self.q.put(("out", line.rstrip()))
            self.q.put(("done", proc, proc.wait()))

        threading.Thread(target=reader, args=(self.proc,), daemon=True).start()

    def _stop_now(self, wait=2.0):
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
        self._reset_axis()

    def stop(self):
        threading.Thread(target=self._stop_now, daemon=True).start()

    def _reset_axis(self):
        # a killed process leaves the vJoy axis at its last value: put the brake back to 0
        lmu_vjoy.reset_axis(int(self._num(self.dev_var, 1, 1, 16)), self.axis_var.get())

    def _poll(self):
        try:
            while True:
                it = self.q.get_nowait()
                kind = it[0]
                if kind == "out":
                    self._out(it[1])
                elif kind == "refs":
                    self._show_refs(it[1], it[2])
                elif kind == "zones":
                    if it[1] == self.gen:
                        self._set_zones(it[2])
                        ref, prof, L = it[3], it[4], it[5]
                        self.view.set_reference(
                            f"{ref['driver']} {track_analysis.fmt_lap(ref['duration'])}",
                            copilot.lap_key(ref), prof, L)
                        self.show_cb.configure(values=[
                            f"H{z['n']}  ({z['brake_d']:.0f} m, {z['v_entry']:.0f}→{z['v_min']:.0f} km/h)"
                            for z in it[2]])
                        if it[2]:
                            self.show_cb.current(0)
                        self.view.set_zones(it[2])
                        self._update_assist_line()
                elif kind == "sessions":
                    if it[1] == self.track_var.get():
                        self.view.set_sessions(it[2])
                elif kind == "pedal":
                    self._pedal_done(it[1])
                elif kind == "done":
                    if it[1] is not self.proc:
                        continue
                    self.proc = None
                    if it[2] not in (0, None):
                        threading.Thread(target=self._reset_axis, daemon=True).start()
                    self.btn_start.configure(text="▶  Start assist", style="Accent.TButton")
                    self.vjoy_lbl.configure(text=self._vjoy_text())
        except queue.Empty:
            pass
        if self.win and self.win.winfo_exists():
            self.root.after(150, self._poll)

    def save(self):
        if not self.win:
            return
        z = self._zones_arg() if self.zone_vars else self.cfg.get("zones", "all")
        self.cfg.update({
            "track": self.track_var.get(), "ref": self._ref_index() if self.refs else 0,
            "zones": "all" if z == "all" else [int(x) for x in str(z).split(",") if x.isdigit()],
            "strength": self._num(self.strength_var, 100, 30, 120),
            "lookahead": self._num(self.look_var, 60, 0, 300),
            "device": int(self._num(self.dev_var, 1, 1, 16)), "axis": self.axis_var.get(),
            "mode": self.mode_var.get()})
        self.app.settings["brakeassist"] = self.cfg
        try:
            self.app.save_settings()
        except Exception:
            pass

"""Zakladka "Setup engineer": profil prowadzenia i stylu z sesji na torze -> propozycja setupu.

Sesje na torze sa grupowane po setupie z najlepszego okrazenia (to samo auto). Dla wybranego
setupu: mapa balansu (typ zakretu x faza), styl jazdy, propozycje zmian (podwojny klik = wlacz /
wylacz), uwagi; na dole historia setupow na tym torze = porownanie przed / po.
"""

from __future__ import annotations

import json
import statistics
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox

import lmu_handling
import lmu_setup
import lmu_setup_engineer as E
import lmu_theme
from lmu_view import FONT

C_BG, C_CARD, C_TEXT, C_MUTED = lmu_theme.BG, lmu_theme.CARD, lmu_theme.TEXT, lmu_theme.MUTED
C_OK, C_WARN, C_US, C_OS = lmu_theme.OK, lmu_theme.WARN, lmu_theme.ACCENT, lmu_theme.WARN


def _fmt_lap(t):
    if not t:
        return "—"
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}"


def _bal_txt(v):
    if v is None:
        return "  —  "
    if v > 0.35:
        return f"US {v:+.1f}"
    if v < -0.35:
        return f"OS {v:+.1f}"
    return f"ok {v:+.1f}"


class EngineerTab:
    def __init__(self, app, nb, records: Path, analysis: Path, backup_dirs=()):
        self.app, self.records, self.analysis = app, Path(records), Path(analysis)
        self.backup_dirs = [str(d) for d in backup_dirs if Path(d).is_dir()] + [str(self.records)]
        self.groups = {}        # etykieta -> dict(setup_path, stems, ...)
        self.loaded_for = None
        self.loading = None
        self.res = None
        self.enabled = {}
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text="  Setup engineer  ")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Setup:", font=(FONT, 10, "bold")).pack(side="left")
        self.pick = tk.StringVar()
        self.pick_cb = ttk.Combobox(bar, textvariable=self.pick, width=62, state="readonly")
        self.pick_cb.pack(side="left", padx=(6, 14))
        self.pick_cb.bind("<<ComboboxSelected>>", lambda e: self._fill())
        ttk.Button(bar, text="Save new setup", style="Accent.TButton",
                   command=self._save).pack(side="right")
        ttk.Button(bar, text="Setups folder", command=app._open_setup_dir).pack(side="right", padx=(0, 8))
        ttk.Button(bar, text="Rain versions…", command=self._rain).pack(side="right", padx=(0, 8))
        self.info = tk.Label(f, background=C_BG, foreground=C_MUTED, anchor="w", justify="left",
                             font=(FONT, 9), wraplength=1100)
        self.info.pack(fill="x", pady=(0, 6))
        self.cards = ttk.Frame(f)
        self.cards.pack(fill="x", pady=(0, 8))
        top = ttk.Frame(f)
        top.pack(fill="x")
        cols = ("on", "change", "values", "why", "conf", "cda")
        self.tree = ttk.Treeview(top, columns=cols, show="headings", selectmode="browse", height=4)
        for c, (text, w, anc) in {
                "on": ("Apply", 50, "center"), "change": ("Change", 230, "w"),
                "values": ("Current → new", 260, "w"), "why": ("Why (from telemetry)", 420, "w"),
                "conf": ("Confidence", 80, "center"), "cda": ("CDA variants", 190, "w")}.items():
            self.tree.heading(c, text=text)
            self.tree.column(c, width=w, anchor=anc, stretch=c == "why")
        self.tree.tag_configure("off", foreground=C_MUTED)
        self.tree.tag_configure("skip", foreground=C_MUTED, background=lmu_theme.GROUP)
        self.tree.bind("<Double-1>", self._toggle)
        self.tree.bind("<<TreeviewSelect>>", self._detail)
        self.tree.pack(fill="x")
        self.why = tk.Label(top, background=C_BG, foreground=lmu_theme.TEXT, anchor="w", justify="left",
                            font=(FONT, 9))
        self.why.pack(side="bottom", fill="x", pady=(4, 0))
        lmu_theme.autowrap(self.why)
        bot = ttk.Frame(f)
        bot.pack(fill="both", expand=True)
        ttk.Label(bot, text="Setup history on this track (before / after)",
                  font=(FONT, 10, "bold")).pack(anchor="w", pady=(8, 4))
        hc = ("sess", "best", "es", "ms", "mm", "mf", "ex", "tc")
        self.hist = ttk.Treeview(bot, columns=hc, show="tree headings", selectmode="browse", height=4)
        self.hist.heading("#0", text="Setup")
        self.hist.column("#0", width=330, stretch=True)
        for c, (text, w) in {"sess": ("Sessions", 70), "best": ("Best lap", 85),
                             "es": ("Entry", 75), "ms": ("Mid slow", 80), "mm": ("Mid medium", 85),
                             "mf": ("Mid fast", 80), "ex": ("Exit", 75), "tc": ("TC exit", 65)}.items():
            self.hist.heading(c, text=text)
            self.hist.column(c, width=w, anchor="center", stretch=False)
        self.hist.tag_configure("cur", background=lmu_theme.ME)
        self.hist.bind("<Double-1>", self._hist_pick)
        self.hist.pack(fill="both", expand=True)

    def _detail(self, _=None):
        """Pelny opis zaznaczonej zmiany: w tabeli dluzsze teksty sa uciete."""
        sel = self.tree.selection()
        v = self.tree.item(sel[0], "values") if sel else ()
        self.why.configure(text="  ·  ".join(str(x) for x in v[1:6] if x))

    # ------------------------------------------------------------ dane
    def load(self, force=False):
        info = self.app._info()
        if not info:
            return
        track = info["track"]
        if self.loaded_for == track and not force:
            return self._select_for(info)
        if self.loading == track:
            return
        self.loading = track
        self.info.configure(text="Analysing handling of all your sessions on this track…", foreground=C_MUTED)
        all_stems = list(self.app.tracks.get(track, {}).get("stems", []))

        def work():
            log = lambda m: self.app.q.put(("log", m))
            # sesje online: setup z pliku gry; sesje z gry: dane podwozia (balans z kierownicy)
            try:
                import lmu_gamerec
                if lmu_gamerec.available():
                    lmu_gamerec.backfill_setups(self.records, self.analysis, log, track=track)
                    todo = [s for s in all_stems if s.endswith("_game")
                            and not (self.records / f"{s}.chassis.csv.gz").exists()]
                    if todo:
                        log(f"[ENGINEER] estimating chassis data for {len(todo)} game recordings "
                            "on this track (~10 s each)…")
                        lmu_gamerec.backfill_chassis(self.records, self.analysis, log, track=track)
            except Exception as e:
                log(f"[ENGINEER] game recordings: {type(e).__name__}: {e}")
            out = []
            for st in all_stems:
                cp = self.records / f"{st}.chassis.csv.gz"
                if not cp.exists():
                    continue
                try:
                    md = json.loads((self.records / f"{st}.metadata.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                sets = [dict(s, path=self.records / s["file"]) for s in (md.get("setups") or [])
                        if (self.records / s.get("file", "")).exists()]
                et, _ = self.app._best_lap_et(self.app.sessions[st])
                used = lmu_setup.setup_for_lap(sets, et)
                if not used:
                    continue
                try:
                    d = lmu_handling.cached(cp, float(md.get("track_length_m") or 0), self.analysis / "_handling")
                except Exception as e:
                    d = {"error": str(e)}
                if d.get("error"):
                    continue
                ps = lmu_setup.read(used["path"])
                if not ps:
                    continue
                out.append({"stem": st, "setup": Path(used["path"]), "vehicle": ps["vehicle"],
                            "name": lmu_setup.describe(ps), "data": d, "game": st.endswith("_game"),
                            "best": min((l["time"] for l in d.get("laps") or []), default=None)})
            self.app.q.put(("engineer_done", track, out))

        threading.Thread(target=work, daemon=True).start()

    def done(self, track, rows):
        self.loading = None
        self.loaded_for = track
        groups = {}
        for r in rows:
            key = next((k for k in groups if k[1] == r["name"] and lmu_setup.same_vehicle(k[0], r["vehicle"])),
                       (r["vehicle"], r["name"]))
            g = groups.setdefault(key, {"rows": [], "vehicle": r["vehicle"], "name": r["name"]})
            if len(r["vehicle"]) > len(g["vehicle"]):
                g["vehicle"] = r["vehicle"]
            g["rows"].append(r)
        self.groups = {}
        for g in sorted(groups.values(), key=lambda g: -max(self.app.sessions[r["stem"]]["dt"].timestamp()
                                                          for r in g["rows"])):
            g["rows"].sort(key=lambda r: self.app.sessions[r["stem"]]["dt"])
            g["prof"] = E.profile([r["data"] for r in g["rows"]])
            g["best"] = min((r["best"] for r in g["rows"] if r["best"]), default=None)
            last = self.app.sessions[g["rows"][-1]["stem"]]["dt"]
            car = next((w for w in (g["vehicle"] or "?").split() if "_" in w or w.isupper()),
                       (g["vehicle"] or "?").split()[-1])
            lab = f"{g['name']}  ·  {car}  ·  {len(g['rows'])} sessions, last {last:%d.%m}"
            self.groups[lab] = g
        self.pick_cb["values"] = list(self.groups)
        self._fill_hist()
        info = self.app._info()
        if info and info.get("track") == track:
            self._select_for(info)

    def _select_for(self, info):
        if not self.groups:
            self.pick.set("")
            self._clear("No sessions with chassis data and a known setup on this track. Record a session "
                        "with the app (chassis data) - online setups are read from LMU's own telemetry "
                        "(Import from game).")
            return
        want = None
        if info.get("kind") == "session":
            want = next((lab for lab, g in self.groups.items()
                         if any(r["stem"] == info["stem"] for r in g["rows"])), None)
        if self.pick.get() not in self.groups or want:
            self.pick.set(want or next(iter(self.groups)))
        self._fill()

    # ------------------------------------------------------------ widok
    def _clear(self, msg, color=C_MUTED):
        self.tree.delete(*self.tree.get_children())
        for c in self.cards.winfo_children():
            c.destroy()
        self.info.configure(text=msg, foreground=color)

    def _card(self, title, lines, width=None):
        card = self.app._card(self.cards, padding=(14, 8))
        card.pack(side="left", padx=(0, 8), fill="y")
        tk.Label(card, text=title, background=C_CARD, foreground=C_TEXT,
                 font=(FONT, 10, "bold")).pack(anchor="w")
        for txt, col in lines:
            tk.Label(card, text=txt, background=C_CARD, foreground=col, font=(FONT, 9),
                     justify="left", wraplength=width or 0).pack(anchor="w")
        return card

    def _fill(self):
        g = self.groups.get(self.pick.get())
        if not g:
            return
        self._clear("")
        prof = g["prof"]
        base_path = g["rows"][-1]["setup"]
        try:
            text, base_name = E.base_text(base_path)
            folder = lmu_setup.track_folder(self.loaded_for or "")
            self.res = E.recommend(prof, text, self.backup_dirs, folder.name if folder else None, base_name)
        except Exception as e:
            self.res = None
            self.info.configure(text=f"Could not build recommendations: {type(e).__name__}: {e}",
                                foreground=C_WARN)
            return
        self.base = (text, base_name)
        laps = sum(len(r["data"].get("laps") or []) for r in g["rows"])
        n_game = sum(1 for r in g["rows"] if r.get("game"))
        game_txt = (f"  {n_game} of these are LMU game recordings: balance estimated from steering vs "
                    "lateral g, calibrated on your app recordings." if n_game else "")
        self.info.configure(
            text=f"Based on {len(g['rows'])} sessions ({laps} fastest laps, {prof['corners']} corner passes) "
                 f"with “{g['name']}”, best {_fmt_lap(g['best'])}.  Balance = front minus rear tyre slip "
                 f"angle [°]: + understeer, − oversteer; target is neutral to slightly understeer.  "
                 f"Double-click a row to turn the change on/off, then “Save new setup”.{game_txt}", foreground=C_MUTED)
        # mapa balansu
        lines = [("            entry      mid       exit", C_MUTED)]
        for cls in E.CLASSES:
            vals = [prof["grid"][(cls, ph)]["bal"] for ph in E.PHASES]
            row = f"{cls:7}  " + "  ".join(f"{_bal_txt(v):>8}" for v in vals)
            lines.append((row, C_TEXT))
        c = self._card("Balance by corner type", lines)
        for w in c.winfo_children()[1:]:
            w.configure(font=(lmu_theme.MONO, 9))
        self._card("Driving style", [(t, C_TEXT) for t in E.describe_style(prof["style"])] or
                   [("—", C_MUTED)], width=330)
        notes = self.res["notes"]
        self._card("Notes", [(t, C_TEXT) for t in notes] or [("Nothing else stands out.", C_MUTED)], width=420)
        # propozycje
        self.enabled = {}
        for i, r in enumerate(self.res["recs"]):
            iid = f"r{i}"
            why = "; ".join(r["why"][:3])
            if r["skip"]:
                self.tree.insert("", "end", iid=iid, tags=("skip",),
                                 values=("—", r["label"], f"skipped: {r['skip']}", why, "", ""))
                continue
            on = r["confidence"] != "low"
            self.enabled[iid] = on
            vals = ",  ".join(f"{c['label']}: {c['old_disp']} → {c['new_disp']}"
                              + ("" if c["seen"] else " (new value, check in garage)")
                              for c in r["changes"][:1]) + ("  (both sides)" if len(r["changes"]) == 2 else "")
            self.tree.insert("", "end", iid=iid, tags=() if on else ("off",),
                             values=("✔" if on else "", r["label"], vals, why, r["confidence"], r.get("cda") or ""))
        if not self.res["recs"]:
            self.tree.insert("", "end", values=("", "No change needed", "balance is within the target "
                                                "everywhere", "", "", ""))
        self._fill_hist()

    def _toggle(self, e):
        iid = self.tree.identify_row(e.y)
        if iid not in self.enabled:
            return
        self.enabled[iid] = not self.enabled[iid]
        self.tree.set(iid, "on", "✔" if self.enabled[iid] else "")
        self.tree.item(iid, tags=() if self.enabled[iid] else ("off",))

    def _fill_hist(self):
        self.hist.delete(*self.hist.get_children())
        cur = self.groups.get(self.pick.get())
        for lab, g in self.groups.items():
            gr = g["prof"]["grid"]
            mean = lambda ph: statistics.fmean([gr[(c, ph)]["bal"] for c in E.CLASSES
                                                if gr[(c, ph)]["bal"] is not None] or [0])
            tc = g["prof"]["style"].get("tc_exit")
            self.hist.insert("", "end", iid=lab, text=lab.split("  ·  ")[0], tags=("cur",) if g is cur else (),
                             values=(len(g["rows"]), _fmt_lap(g["best"]), _bal_txt(mean("entry")),
                                     _bal_txt(gr[("slow", "mid")]["bal"]), _bal_txt(gr[("medium", "mid")]["bal"]),
                                     _bal_txt(gr[("fast", "mid")]["bal"]), _bal_txt(mean("exit")),
                                     f"{tc:.0%}" if tc is not None else "—"))

    def _hist_pick(self, e):
        iid = self.hist.identify_row(e.y)
        if iid in self.groups:
            self.pick.set(iid)
            self._fill()

    # ------------------------------------------------------------ zapis
    def _save(self):
        if not self.res:
            return
        recs = [r for i, r in enumerate(self.res["recs"]) if self.enabled.get(f"r{i}")]
        changes = [c for r in recs for c in r["changes"]]
        if not changes:
            messagebox.showinfo("Setup engineer", "No changes selected (double-click a row to turn it on).")
            return
        folder = lmu_setup.track_folder(self.loaded_for or "")
        if not folder:
            messagebox.showerror("Setup engineer", "LMU Settings folder not found.")
            return
        text, base_name = self.base
        new = E.apply(text, changes, E.note_for(recs))
        listing = "\n".join(f"• {c['label']}: {c['old_disp']} → {c['new_disp']}" for c in changes)
        if not messagebox.askyesno("Save new setup",
                                   f"Base: {base_name}\n\n{listing}\n\nSave as a new setup in\n{folder}?"):
            return
        p = E.save(new, folder, base_name)
        self.app.log(f"[ENGINEER] saved {p}")
        messagebox.showinfo("Setup engineer", f"Saved: {p.name}\n\nIn the game: Garage → Setup → Load. "
                            "Drive a few laps with it and come back here - the history table compares "
                            "the balance before / after.")

    # ------------------------------------------------------------ deszcz
    def _rain(self):
        if not getattr(self, "base", None):
            messagebox.showinfo("Rain versions", "Pick a setup first.")
            return
        text, base_name = self.base
        folder = lmu_setup.track_folder(self.loaded_for or "")
        if not folder:
            messagebox.showerror("Rain versions", "LMU Settings folder not found.")
            return
        win = tk.Toplevel(self.app.root)
        win.title(f"Rain versions of {base_name}")
        win.geometry("980x640")
        win.configure(background=C_BG)
        tk.Label(win, text=f"Base: {base_name}", background=C_BG, foreground=C_TEXT,
                 font=(FONT, 11, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(win, text="No wet setups exist for this car, so these are built from your dry setup with "
                           "standard wet-weather rules. DAMP = wet patches / drying track, WET = full rain. "
                           "Values marked ≈ are not in any saved setup - check them in the garage.",
                 background=C_BG, foreground=C_MUTED, font=(FONT, 9), wraplength=940,
                 justify="left").pack(anchor="w", padx=14, pady=(0, 8))
        box = tk.Text(win, font=(lmu_theme.MONO, 9), wrap="word", relief="flat", padx=10, pady=8)
        box.pack(fill="both", expand=True, padx=14)
        variants = {}
        for lvl, title in (("light", "DAMP (light rain / drying)"), ("wet", "WET (full rain)")):
            ch, notes = E.wet_variant(text, lvl, self.backup_dirs)
            variants[lvl] = (ch, notes)
            box.insert("end", f"{title}\n", ("h",))
            for c in ch:
                box.insert("end", f"  {c['why']:<40} {c['label']:<22} {c['old_disp']} → {c['new_disp']}\n")
            box.insert("end", "\n")
        box.insert("end", "Notes\n", ("h",))
        for n in variants["wet"][1]:
            box.insert("end", f"  • {n}\n")
        box.tag_configure("h", font=(FONT, 10, "bold"))
        box.configure(state="disabled")
        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=14, pady=10)

        def save(lvl):
            ch = variants[lvl][0]
            note = (f"LMU Telemetry rain version ({'damp' if lvl == 'light' else 'wet'}) of {base_name}: "
                    + "; ".join(f"{c['label']} {c['old_disp']} -> {c['new_disp']}" for c in ch))
            p = E.save_wet(E.apply(text, ch, note), folder, base_name, lvl)
            self.app.log(f"[ENGINEER] saved {p}")
            messagebox.showinfo("Rain versions", f"Saved: {p.name}\n\nIn the game: Garage → Setup → Load, "
                                "and pick WET tyres.", parent=win)

        ttk.Button(bar, text="Save WET", style="Accent.TButton", command=lambda: save("wet")).pack(side="right")
        ttk.Button(bar, text="Save DAMP", command=lambda: save("light")).pack(side="right", padx=(0, 8))
        ttk.Button(bar, text="Close", command=win.destroy).pack(side="left")

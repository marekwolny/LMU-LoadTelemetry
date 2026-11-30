"""Corner view: one braking zone in telemetry, shared by the co-pilot and brake assist windows.

Speed, brake and throttle around the zone (from ~150 m before the braking point to past the
apex) for the chosen reference lap and your best lap of earlier sessions, boards counted to
the apex, a mini map of the track, hover values, zoom/pan (lmu_chart.DistChart) and line
styles (click a colour in the legend).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import lmu_chart
import lmu_theme
import track_analysis

COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
MUTED = "#898781"
SURFACE = "#fcfcfb"
MAX_SESSIONS = len(COLORS) - 1


class CornerView(ttk.Frame):
    def __init__(self, master, app, prefix, ref_note="chosen lap", brake_label="brake here",
                 **kw):
        kw.setdefault("style", "Card.TFrame")
        kw.setdefault("padding", 8)
        super().__init__(master, **kw)
        self.app = app
        self.prefix = prefix
        self.ref_note = ref_note
        self.brake_label = brake_label
        self.track = ""
        self.track_len = 0.0
        self.zones = []
        self.cur_zone = None
        self.ref_label = ""
        self.ref_key = None
        self.ref_profile = None
        self.sessions = []
        self.sess_vars = {}
        self.extra = []                  # [(label, line options, profile)] drawn after the reference

        self.title = ttk.Label(self, text="Pick a braking zone to see it in telemetry.",
                               style="WMuted.TLabel")
        self.title.pack(anchor="w")
        leg = ttk.Frame(self, style="White.TFrame")
        leg.pack(fill="x", pady=(4, 0))
        self.ref_sw = tk.Label(leg, text="━", foreground=COLORS[0], background=lmu_theme.CARD,
                               font=(None, 12, "bold"), cursor="hand2")
        self.ref_sw.pack(side="left")
        self.ref_sw.bind("<Button-1>", lambda e: self._edit_style(self._key("ref"), ref_note,
                                                                 COLORS[0]))
        self.ref_legend = ttk.Label(leg, text=ref_note, style="WMuted.TLabel")
        self.ref_legend.pack(side="left", padx=(2, 14))
        ttk.Label(leg, text="compare with my best lap of (click a colour = line style):",
                  style="WMuted.TLabel").pack(side="left")
        self.sess_box = ttk.Frame(self, style="White.TFrame")
        self.sess_box.pack(fill="x", pady=(2, 4))
        self.hover_lbl = ttk.Label(self, text="", style="WMuted.TLabel")
        self.hover_lbl.pack(side="bottom", anchor="w")
        cf = ttk.Frame(self, style="White.TFrame")
        cf.pack(fill="both", expand=True, pady=(2, 2))
        self.mapcv = tk.Canvas(cf, background=SURFACE, highlightthickness=0, width=150)
        self.mapcv.pack(side="right", fill="y", padx=(6, 0))
        self.mapcv.bind("<Configure>", lambda e: self._minimap())
        self.chart = lmu_chart.DistChart(cf, on_hover=self._hover, height=280)
        self.chart.pack(side="left", fill="both", expand=True)
        self._fill_sessions()

    # ------------------------------------------------------------ data in
    def _key(self, what):
        return f"{self.prefix}:{what}"

    def set_track(self, track):
        self.track = track
        self.zones, self.cur_zone, self.ref_profile, self.sessions = [], None, None, []
        self.ref_key = None
        self._fill_sessions()
        self.redraw()

    def set_sessions(self, sessions):
        self.sessions = sessions or []
        self._fill_sessions()
        self.redraw(keep_zoom=True)

    def set_reference(self, label, key, profile, track_len):
        self.ref_label, self.ref_key, self.ref_profile = label, key, profile
        self.track_len = track_len
        self.ref_legend.configure(text=f"{label} ({self.ref_note})")

    def set_zones(self, zones):
        self.zones = zones or []
        if not any(z["n"] == self.cur_zone for z in self.zones):
            self.cur_zone = self.zones[0]["n"] if self.zones else None
        self.redraw()

    def show_zone(self, n):
        self.cur_zone = n
        self.redraw()

    # ------------------------------------------------------------ sessions / styles
    def _store(self):
        return self.app.settings.setdefault("corner_sessions", {}).setdefault(self.prefix, {})

    def _fill_sessions(self):
        for c in self.sess_box.winfo_children():
            c.destroy()
        self.sess_vars = {}
        if not self.sessions:
            ttk.Label(self.sess_box, style="WMuted.TLabel",
                      text="(no earlier sessions)" if self.track else "").pack(anchor="w")
            return
        on = self._store().get(self.track)
        for i, s in enumerate(self.sessions[:MAX_SESSIONS]):
            v = tk.BooleanVar(value=(s["file"] in on) if on is not None else i < 3)
            self.sess_vars[s["file"]] = v
            row = ttk.Frame(self.sess_box, style="White.TFrame")
            row.grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 12))
            key, base = self._key(s["file"]), COLORS[(i + 1) % len(COLORS)]
            sw = tk.Label(row, text="■", background=lmu_theme.CARD, font=(None, 11),
                          cursor="hand2",
                          foreground=lmu_chart.style_of(self.app.settings, key)["color"] or base)
            sw.pack(side="left")
            sw.bind("<Button-1>", lambda e, k=key, t=s["session"], b=base: self._edit_style(k, t, b))
            ttk.Checkbutton(row, style="Card.TCheckbutton", variable=v,
                            command=self._sess_changed,
                            text=f"{s['session']}  {track_analysis.fmt_lap(s['lap_time'])}"
                            ).pack(side="left")

    def _sess_changed(self):
        self._store()[self.track] = [f for f, v in self.sess_vars.items() if v.get()]
        self._save()
        self.redraw(keep_zoom=True)

    def _save(self):
        try:
            self.app.save_settings()
        except Exception:
            pass

    def _edit_style(self, key, title, base):
        def changed(style):
            lmu_chart.set_style(self.app.settings, key, style)
            self._save()
            self.ref_sw.configure(
                foreground=lmu_chart.style_of(self.app.settings, self._key("ref"))["color"] or COLORS[0])
            self._fill_sessions()
            self.redraw(keep_zoom=True)

        lmu_chart.StyleEditor(self.winfo_toplevel(), title,
                              lmu_chart.style_of(self.app.settings, key), base, changed)

    def series(self):
        """[(label, line options, profile)] — the reference first; user line styles applied."""
        out = []
        st = lambda k: lmu_chart.style_of(self.app.settings, k)
        out += list(self.extra)          # first = drawn on top (e.g. brake assist output)
        if self.ref_profile:
            out.append((self.ref_label, lmu_chart.line_kw(st(self._key("ref")), COLORS[0], 3),
                        self.ref_profile))
        for i, s in enumerate(self.sessions[:MAX_SESSIONS]):
            v = self.sess_vars.get(s["file"])
            if v is not None and v.get() and s["key"] != self.ref_key:
                out.append((f"{s['session']} {track_analysis.fmt_lap(s['lap_time'])}",
                            lmu_chart.line_kw(st(self._key(s["file"])),
                                              COLORS[(i + 1) % len(COLORS)], 2), s["profile"]))
        return out

    # ------------------------------------------------------------ drawing
    def window(self, z):
        L = self.track_len
        a = z["brake_d"] - 150
        b = z["apex_d"] + 130
        if b < z["brake_d"]:
            b += L                       # zone across the start/finish line
        return a, b

    @staticmethod
    def at(prof, key, d, L):
        vals = prof.get(key) or []
        if not vals or vals[0] is None:
            return None
        x = (d % L) / prof["step"]
        k = int(x)
        f = x - k
        a, b = vals[k % len(vals)], vals[(k + 1) % len(vals)]
        if a is None or b is None:
            return a if b is None else b
        return a + (b - a) * f

    def _zone(self):
        return next((z for z in self.zones if z["n"] == self.cur_zone), None)

    def redraw(self, keep_zoom=False):
        z = self._zone()
        if not z or not self.ref_profile or not self.track_len:
            self.title.configure(text="Pick a braking zone to see it in telemetry.")
            self.chart.clear("Pick a braking zone.")
            self._minimap()
            return
        L = self.track_len
        a, b = self.window(z)
        ser = []
        for label, kw, prof in self.series():
            ser.append({"label": label, "color": kw["fill"], "width": kw["width"],
                        "dash": kw.get("dash"), "alpha": kw.get("alpha"), "thin": {},
                        "value": (lambda key, d, prof=prof: self.at(prof, key, d, L))})
        apex = z["apex_d"] if z["apex_d"] >= a else z["apex_d"] + L
        ticks = [(apex - m, str(m)) for m in (50, 100, 150, 200, 250, 300) if a <= apex - m <= b]
        label = self.brake_label + (f" · “{z['phrase']}”" if z.get("phrase") else "")
        markers = [{"d": apex, "color": AXIS, "label": "apex", "text_color": MUTED, "inside": True},
                   {"d": z["brake_d"], "color": COLORS[0], "width": 2, "bold": True,
                    "label": label}]
        panels = [{"title": "SPEED [km/h]", "key": "v", "kind": "speed", "weight": 1.7},
                  {"title": "BRAKE (solid) · THROTTLE (dashed)", "key": "b", "kind": "pct",
                   "weight": 1.0, "also": ["t"]}]
        self.chart.set_data(panels, ser, markers, ticks, a, b,
                            note="boards: metres to the apex", keep_zoom=keep_zoom)
        n_cmp = len(ser) - 1
        sparse = not (self.ref_profile.get("b") and self.ref_profile["b"][0] is not None)
        self.title.configure(
            text=f"H{z['n']}: brake at {z['brake_d']:.0f} m, apex {z['apex_d']:.0f} m, "
                 f"{z['v_entry']:.0f} → {z['v_min']:.0f} km/h, {z.get('force', '')}"
                 + (f" · comparing {n_cmp} session(s)" if n_cmp else "")
                 + (" · reference has speed only" if sparse else ""))
        self._minimap()

    def _minimap(self):
        cv = self.mapcv
        cv.delete("all")
        prof = self.ref_profile
        z = self._zone()
        if not prof or not z:
            return
        xs, zs = prof.get("x") or [], prof.get("z") or []
        if len(xs) < 20 or (max(xs) - min(xs)) < 1:
            cv.create_text(75, 40, text="no map\nposition", fill=MUTED, font=(None, 8))
            return
        W = max(cv.winfo_width(), 60)
        size = W - 8
        x0, y0 = 4, 22
        mnx, mxx, mnz, mxz = min(xs), max(xs), min(zs), max(zs)
        sc = (size - 12) / max(mxx - mnx, mxz - mnz, 1)
        P = lambda i: (x0 + 6 + (xs[i] - mnx) * sc, y0 + 6 + (mxz - zs[i]) * sc)
        aa = lmu_chart.AACanvas(cv)
        aa.create_rectangle(x0, y0, x0 + size, y0 + size, fill=SURFACE, outline=GRID)
        n = len(xs)
        aa.create_line(*[c for i in range(0, n, 2) for c in P(i)], P(0), fill=AXIS, width=2)
        st = prof["step"]
        a, b = self.window(z)
        seg = [c for k in range(int(a / st), int(b / st) + 1) for c in P(k % n)]
        if len(seg) > 3:
            aa.create_line(*seg, fill=COLORS[0], width=4)
        bx, by = P(int(z["brake_d"] / st) % n)
        aa.create_oval(bx - 4, by - 4, bx + 4, by + 4, fill=COLORS[1], outline=SURFACE, width=2)
        aa.create_text(x0, 6, anchor="nw", text=f"H{z['n']} on the track", fill=MUTED, font=(None, 8))
        aa.create_text(x0 + size / 2, y0 + size + 12, text="● braking point", fill=MUTED,
                       font=(None, 8))
        aa.finish()

    def _hover(self, d):
        z = self._zone()
        if d is None or not z:
            self.hover_lbl.configure(text="")
            return
        L = self.track_len
        to_apex = (z["apex_d"] - d) % L
        if to_apex > L / 2:
            to_apex -= L                  # past the apex: negative
        parts = [f"{d % L:.0f} m ({to_apex:+.0f} m to apex)" if to_apex < 0
                 else f"{d % L:.0f} m ({to_apex:.0f} m to apex)"]
        for label, _kw, prof in self.series():
            v = self.at(prof, "v", d, L)
            bk = self.at(prof, "b", d, L)
            if v is not None:
                parts.append(f"{label}: {v:.0f} km/h"
                             + (f", brake {bk * 100:.0f}%" if bk is not None else ""))
            elif bk is not None:
                parts.append(f"{label}: brake {bk * 100:.0f}%")
        self.hover_lbl.configure(text="   ·   ".join(parts))

"""Chart helpers for the tkinter app: anti-aliased drawing and a reusable distance chart.

* AACanvas  — drop-in stand-in for a tk.Canvas during a redraw: untagged lines, polygons,
              rectangles and ovals are drawn with Pillow at 2x and downscaled (smooth edges),
              everything else (text, tagged/clickable items, hover) stays a normal Tk item.
              Without Pillow it simply forwards to the canvas.
* DistChart — panels over lap distance (speed, brake/throttle, ...): series, markers,
              hover with values, zoom (wheel or drag a range), pan (right button), double
              click = whole range. Used by the co-pilot corner view.
"""

from __future__ import annotations

import math
import time
import tkinter as tk

import lmu_theme

try:
    from PIL import Image, ImageDraw, ImageTk
    HAVE_PIL = True
except Exception:                       # Pillow missing: plain Tk drawing
    HAVE_PIL = False

SCALE = 2


def available() -> bool:
    return HAVE_PIL


def _flat(args):
    out = []
    for a in args:
        if isinstance(a, (list, tuple)):
            out.extend(_flat(a))
        else:
            out.append(float(a))
    return out


def _smooth_closed(pts):
    """Tk's smooth polygon: quadratic splines through the midpoints of the edges."""
    n = len(pts)
    if n < 3:
        return pts
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        a = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        b = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        for k in range(6):
            t = k / 6
            out.append(((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * p1[0] + t * t * b[0],
                        (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * p1[1] + t * t * b[1]))
    return out


def _dashed(pts, dash):
    """Split a polyline into dash segments (pattern in pixels, already scaled)."""
    segs, cur = [], []
    pat = [max(1.0, d) for d in dash] or [1.0]
    k, left, on = 0, pat[0], True
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        pos = 0.0
        while L - pos > 1e-6:
            step = min(left, L - pos)
            f0, f1 = pos / L, (pos + step) / L
            a = (x0 + (x1 - x0) * f0, y0 + (y1 - y0) * f0)
            b = (x0 + (x1 - x0) * f1, y0 + (y1 - y0) * f1)
            if on:
                if not cur:
                    cur.append(a)
                cur.append(b)
            pos += step
            left -= step
            if left <= 1e-6:
                if on and len(cur) > 1:
                    segs.append(cur)
                cur = []
                k = (k + 1) % len(pat)
                left, on = pat[k], not on
    if on and len(cur) > 1:
        segs.append(cur)
    return segs


class AACanvas:
    """Use instead of a canvas while redrawing; call finish() at the end."""

    PRIMS = ("create_line", "create_polygon", "create_rectangle", "create_oval")

    def __init__(self, cv: tk.Canvas, scale=SCALE):
        self.cv = cv
        self.scale = scale
        self.ops = []
        self._rgb = {}

    def __getattr__(self, name):
        if name in self.PRIMS:
            kind = name[7:]

            def rec(*args, **kw):
                if not HAVE_PIL or kw.get("tags") or kw.get("stipple"):
                    return getattr(self.cv, name)(*args, **self._plain(kw))
                self.ops.append((kind, _flat(args), kw))
                return 0
            return rec
        return getattr(self.cv, name)

    def _plain(self, kw):
        """Options for a real Tk item: no alpha (Tk has none) - blend the colour instead."""
        kw = dict(kw)
        a = kw.pop("alpha", None)
        if kw.get("dash") is None:
            kw.pop("dash", None)
        if a is not None and a < 0.999:
            bg = self._color(self.cv.cget("background")) or (255, 255, 255)
            for k in ("fill", "outline"):
                c = self._color(kw.get(k))
                if c:
                    kw[k] = "#%02x%02x%02x" % tuple(round(c[i] * a + bg[i] * (1 - a)) for i in range(3))
        return kw

    # Shapes drawn into the image have id 0. Raising text above such a shape is already true
    # (the image is the bottom layer), so these calls are skipped for id 0.
    def tag_raise(self, *args):
        if 0 in args:
            return None
        return self.cv.tag_raise(*args)

    lift = tag_raise

    def tag_lower(self, *args):
        if 0 in args:
            return None
        return self.cv.tag_lower(*args)

    def itemconfigure(self, item, *a, **kw):
        if item == 0:
            return None
        return self.cv.itemconfigure(item, *a, **kw)

    itemconfig = itemconfigure

    def delete(self, *tags):
        if "all" in tags:
            self.ops.clear()
        return self.cv.delete(*tags)

    def _color(self, c):
        if not c:
            return None
        if c not in self._rgb:
            try:
                r, g, b = self.cv.winfo_rgb(c)
                self._rgb[c] = (r // 256, g // 256, b // 256)
            except tk.TclError:
                self._rgb[c] = None
        return self._rgb[c]

    def finish(self):
        cv = self.cv
        cv.delete("aa_bg")
        if not HAVE_PIL or not self.ops:
            return
        w, h = max(cv.winfo_width(), 1), max(cv.winfo_height(), 1)
        S = self.scale
        bg = self._color(cv.cget("background")) or (255, 255, 255)
        img = Image.new("RGBA", (w * S, h * S), bg + (255,))
        base = ImageDraw.Draw(img)
        for kind, c, kw in self.ops:
            pts = [(c[i] * S, c[i + 1] * S) for i in range(0, len(c) - 1, 2)]
            alpha = kw.get("alpha")
            layer = None
            dr = base
            if alpha is not None and alpha < 0.999 and pts:
                pad = int(float(kw.get("width", 1) or 1) * S) + 4
                x0 = max(0, int(min(p[0] for p in pts)) - pad)
                y0 = max(0, int(min(p[1] for p in pts)) - pad)
                x1 = min(w * S, int(max(p[0] for p in pts)) + pad)
                y1 = min(h * S, int(max(p[1] for p in pts)) + pad)
                if x1 <= x0 or y1 <= y0:
                    continue
                layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
                dr = ImageDraw.Draw(layer)
                pts = [(x - x0, y - y0) for x, y in pts]
            fill = self._color(kw.get("fill", "black" if kind == "line" else ""))
            outline = self._color(kw.get("outline", "black" if kind in ("rectangle", "oval") else ""))
            width = float(kw.get("width", 1) or 1)
            ow = max(1, round(width * S))
            if kind == "line":
                if len(pts) < 2 or fill is None:
                    continue
                dash = kw.get("dash")
                if dash:
                    for seg in _dashed(pts, [d * S for d in dash]):
                        dr.line(seg, fill=fill, width=ow)
                else:
                    dr.line(pts, fill=fill, width=ow, joint="curve" if ow > 2 else None)
                if kw.get("capstyle") == "round" and ow > 2:
                    r = ow / 2
                    for x, y in (pts[0], pts[-1]):
                        dr.ellipse([x - r, y - r, x + r, y + r], fill=fill)
            elif kind == "polygon":
                if len(pts) < 3:
                    continue
                if kw.get("smooth"):
                    pts = _smooth_closed(pts)
                if fill is not None:
                    dr.polygon(pts, fill=fill)
                if outline is not None:
                    dr.line(pts + [pts[0]], fill=outline, width=ow)
            elif kind in ("rectangle", "oval") and len(pts) >= 2:
                (bx0, by0), (bx1, by1) = pts[0], pts[1]
                box = [min(bx0, bx1), min(by0, by1), max(bx0, bx1), max(by0, by1)]
                f = dr.rectangle if kind == "rectangle" else dr.ellipse
                f(box, fill=fill, outline=outline, width=ow if outline is not None else 0)
            if layer is not None:
                if alpha < 1:
                    a = layer.getchannel("A").point(lambda v, k=alpha: int(v * k))
                    layer.putalpha(a)
                img.alpha_composite(layer, dest=(x0, y0))
        img = img.reduce(S).convert("RGB")
        photo = ImageTk.PhotoImage(img)
        cv._aa_photo = photo            # keep a reference, Tk does not
        iid = cv.create_image(0, 0, image=photo, anchor="nw", tags="aa_bg")
        cv.tag_lower(iid)
        self.ops.clear()


# ------------------------------------------------------------------ line styles
DASHES = {"solid": None, "dashed": (8, 4), "long dash": (14, 5), "dotted": (2, 3)}
STYLE_DEFAULT = {"color": None, "dash": "solid", "alpha": 1.0, "width": 1.0}


def style_of(settings: dict, key: str) -> dict:
    st = dict(STYLE_DEFAULT)
    st.update((settings.get("line_styles") or {}).get(key) or {})
    return st


def set_style(settings: dict, key: str, style: dict | None):
    allst = dict(settings.get("line_styles") or {})
    if not style or style == STYLE_DEFAULT:
        allst.pop(key, None)
    else:
        allst[key] = {k: v for k, v in style.items() if STYLE_DEFAULT.get(k) != v}
    settings["line_styles"] = allst


def line_kw(style: dict, color: str, width: float, dash=None) -> dict:
    """create_line options for a styled series (style overrides colour, dash, alpha, width)."""
    st = style or STYLE_DEFAULT
    kw = {"fill": st.get("color") or color,
          "width": max(0.6, width * float(st.get("width") or 1.0))}
    d = DASHES.get(st.get("dash") or "solid")
    kw["dash"] = d if d else dash
    a = float(st.get("alpha") if st.get("alpha") is not None else 1.0)
    if a < 0.999:
        kw["alpha"] = max(0.1, a)
    return kw


class StyleEditor:
    """Small window: colour, line type, opacity, width - applied live through on_change."""

    def __init__(self, parent, title, style, base_color, on_change):
        from tkinter import colorchooser, ttk
        self.on_change = on_change
        self.base = base_color
        self.st = dict(STYLE_DEFAULT)
        self.st.update(style or {})
        w = self.win = tk.Toplevel(parent)
        w.title(f"Line style — {title}")
        w.resizable(False, False)
        w.transient(parent)
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both")
        ttk.Label(f, text=title, font=(None, 10, "bold")).grid(row=0, column=0, columnspan=3,
                                                               sticky="w", pady=(0, 8))
        ttk.Label(f, text="Colour:").grid(row=1, column=0, sticky="w")
        self.sw = tk.Label(f, text="      ", background=self.st["color"] or base_color,
                           relief="solid", borderwidth=1, cursor="hand2")
        self.sw.grid(row=1, column=1, sticky="w", padx=(6, 0))

        def pick(_e=None):
            c = colorchooser.askcolor(color=self.st["color"] or base_color, parent=w,
                                      title="Line colour")[1]
            if c:
                self.st["color"] = c
                self._apply()
        self.sw.bind("<Button-1>", pick)
        ttk.Button(f, text="Choose…", command=pick).grid(row=1, column=2, sticky="w", padx=(6, 0))
        ttk.Label(f, text="Line:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.dash = tk.StringVar(value=self.st["dash"])
        cb = ttk.Combobox(f, textvariable=self.dash, values=list(DASHES), state="readonly", width=12)
        cb.grid(row=2, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(8, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._apply())
        ttk.Label(f, text="Opacity:").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.alpha = tk.DoubleVar(value=round(float(self.st["alpha"]) * 100))
        ttk.Scale(f, from_=10, to=100, variable=self.alpha, length=160,
                  command=lambda v: self._apply()).grid(row=3, column=1, columnspan=2, sticky="w",
                                                        padx=(6, 0), pady=(8, 0))
        ttk.Label(f, text="Width:").grid(row=4, column=0, sticky="w", pady=(8, 0))
        self.width = tk.DoubleVar(value=float(self.st["width"]))
        ttk.Scale(f, from_=0.4, to=3.0, variable=self.width, length=160,
                  command=lambda v: self._apply()).grid(row=4, column=1, columnspan=2, sticky="w",
                                                        padx=(6, 0), pady=(8, 0))
        self.prev = tk.Canvas(f, width=220, height=34, background=lmu_theme.SURFACE, highlightthickness=0)
        self.prev.grid(row=5, column=0, columnspan=3, pady=(10, 4))
        bar = ttk.Frame(f)
        bar.grid(row=6, column=0, columnspan=3, sticky="e", pady=(6, 0))
        ttk.Button(bar, text="Reset", command=self._reset).pack(side="left")
        ttk.Button(bar, text="Close", command=w.destroy).pack(side="left", padx=(6, 0))
        if not HAVE_PIL:
            ttk.Label(f, text="(opacity is simulated - install Pillow for real transparency)",
                      foreground=lmu_theme.MUTED).grid(row=7, column=0, columnspan=3, sticky="w")
        self._preview()

    def _collect(self):
        self.st["dash"] = self.dash.get()
        self.st["alpha"] = round(self.alpha.get() / 100.0, 2)
        self.st["width"] = round(self.width.get(), 2)

    def _apply(self):
        self._collect()
        self.sw.configure(background=self.st["color"] or self.base)
        self._preview()
        self.on_change(dict(self.st))

    def _reset(self):
        self.st = dict(STYLE_DEFAULT)
        self.dash.set("solid")
        self.alpha.set(100)
        self.width.set(1.0)
        self.sw.configure(background=self.base)
        self._preview()
        self.on_change(None)

    def _preview(self):
        aa = AACanvas(self.prev)
        aa.delete("all")
        aa.create_line(10, 22, 210, 22, fill=lmu_theme.AXIS, width=6)      # something to see through
        aa.create_line(10, 10, 60, 28, 110, 10, 160, 28, 210, 12,
                       **line_kw(self.st, self.base, 2.4))
        aa.finish()


def nice_step(span, n):
    if span <= 0:
        return 1
    raw = span / max(n, 1)
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


class DistChart(tk.Canvas):
    """Stacked panels over a distance range with zoom, pan and hover.

    panels : [{"title", "key", "kind": "speed"|"pct", "weight"}]
    series : [{"label", "color", "width", "value": fn(key, d) -> float|None, "thin": {key: True}}]
    markers: [{"d", "color", "width", "label", "dash"}]   (vertical lines, label at the top)
    ticks  : [(d, text)]                                   (labels under the last panel)
    """

    ML, MR, MT, MB = 52, 12, 22, 40
    GRID, AXIS, MUTED, INK = lmu_theme.GRID, lmu_theme.AXIS, lmu_theme.MUTED, lmu_theme.INK

    def __init__(self, master, on_hover=None, **kw):
        kw.setdefault("background", lmu_theme.SURFACE)
        kw.setdefault("highlightthickness", 0)
        super().__init__(master, cursor="crosshair", **kw)
        self.on_hover = on_hover
        self.panels, self.series, self.markers, self.ticks = [], [], [], []
        self.lo, self.hi = 0.0, 1.0           # full range
        self.x0, self.x1 = 0.0, 1.0           # visible range
        self.note = ""
        self._geo = []
        self._drag = None
        self._pan = None
        self._job = None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._cursor(None))
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag_move)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<ButtonPress-3>", lambda e: setattr(self, "_pan", (e.x, self.x0, self.x1)))
        self.bind("<B3-Motion>", self._pan_move)
        self.bind("<Double-1>", lambda e: self.reset_zoom())

    # ------------------------------------------------------------ data
    def set_data(self, panels, series, markers, ticks, lo, hi, note="", keep_zoom=False):
        self.panels, self.series, self.markers, self.ticks = panels, series, markers, ticks
        if not keep_zoom or not (lo <= self.x0 < self.x1 <= hi):
            self.x0, self.x1 = lo, hi
        self.lo, self.hi, self.note = lo, hi, note
        self.redraw()

    def clear(self, text=""):
        self.panels, self.series = [], []
        self.redraw(text)

    def reset_zoom(self):
        self.x0, self.x1 = self.lo, self.hi
        self.redraw()

    def _schedule(self):
        if self._job is None:
            self._job = self.after_idle(self._flush)

    def _flush(self):
        self._job = None
        self.redraw()

    # ------------------------------------------------------------ geometry
    def _xpix(self, d):
        w = self.winfo_width()
        return self.ML + (d - self.x0) / max(self.x1 - self.x0, 1e-9) * (w - self.ML - self.MR)

    def _xdist(self, px):
        w = self.winfo_width()
        return self.x0 + (px - self.ML) / max(w - self.ML - self.MR, 1) * (self.x1 - self.x0)

    def _layout(self):
        h = self.winfo_height()
        tot = sum(p.get("weight", 1) for p in self.panels) or 1
        avail = h - self.MT - self.MB - 14 * (len(self.panels) - 1)
        out, y = [], self.MT
        for p in self.panels:
            ph = avail * p.get("weight", 1) / tot
            out.append((p, y, y + ph))
            y += ph + 14
        return out

    def _range(self, p):
        if p["kind"] == "pct":
            return 0.0, 1.0
        vals = []
        n = max(80, int(self.winfo_width() - self.ML - self.MR))   # the same points as drawn
        for s in self.series:
            for i in range(n + 1):
                v = s["value"](p["key"], self.x0 + (self.x1 - self.x0) * i / n)
                if v is not None:
                    vals.append(v)
        if not vals:
            return 0.0, 1.0
        lo, hi = min(vals), max(vals)
        st = nice_step(hi - lo or 1, 5)
        return math.floor(lo / st) * st, math.ceil(hi / st) * st + (st if hi == lo else 0)

    # ------------------------------------------------------------ draw
    def redraw(self, empty_text=""):
        w, h = self.winfo_width(), self.winfo_height()
        cv = AACanvas(self)
        cv.delete("all")
        if w < 80 or h < 80:
            return
        if not self.panels or not self.series:
            cv.create_text(w / 2, h / 2, text=empty_text or "Click a braking zone on the left.",
                           fill=self.MUTED)
            self._geo = []
            return
        geo = self._layout()
        self._geo = []
        L, R = self.ML, w - self.MR
        n = max(80, int(R - L))
        xs = [self.x0 + (self.x1 - self.x0) * i / n for i in range(n + 1)]
        for p, t, b in geo:
            lo, hi = self._range(p)
            Y = (lambda lo, hi, t, b: (lambda v: b - (v - lo) / max(hi - lo, 1e-9) * (b - t)))(lo, hi, t, b)
            self._geo.append((p, t, b, Y))
            st = 0.5 if p["kind"] == "pct" else nice_step(hi - lo, max(4, int((b - t) // 26)))
            v = lo
            while v <= hi + 1e-9:
                cv.create_line(L, Y(v), R, Y(v), fill=self.GRID)
                cv.create_text(L - 6, Y(v), anchor="e", fill=self.MUTED, font=(None, 8),
                               text=f"{v * 100:.0f}%" if p["kind"] == "pct" else f"{v:.0f}")
                v += st
            for s in reversed(self.series):
                pts = []
                for d, px in zip(xs, range(n + 1)):
                    val = s["value"](p["key"], d)
                    if val is None:
                        if len(pts) >= 4:
                            cv.create_line(*pts, fill=s["color"], width=s.get("width", 2))
                        pts = []
                        continue
                    pts += [L + px * (R - L) / n, Y(min(max(val, lo), hi))]
                if len(pts) >= 4:
                    thin = (s.get("thin") or {}).get(p["key"])
                    if thin:
                        cv.create_line(*pts, fill=s["color"], width=1, dash=(3, 2),
                                       alpha=s.get("alpha"))
                    else:
                        cv.create_line(*pts, fill=s["color"], width=s.get("width", 2),
                                       dash=s.get("dash"), alpha=s.get("alpha"))
                for k2 in (p.get("also") or []):
                    pts = []
                    for d, px in zip(xs, range(n + 1)):
                        val = s["value"](k2, d)
                        if val is not None:
                            pts += [L + px * (R - L) / n, Y(min(max(val, lo), hi))]
                    if len(pts) >= 4:
                        cv.create_line(*pts, fill=s["color"], width=1, dash=(3, 2),
                                       alpha=s.get("alpha"))
            tid = cv.create_text(L + 6, t + 3, anchor="nw", text=p["title"], fill=self.MUTED,
                                 font=(None, 8, "bold"))
            bx = self.bbox(tid)
            if bx:                    # label background, drawn into the image above the lines
                cv.create_rectangle(bx[0] - 4, bx[1] - 1, bx[2] + 4, bx[3] + 1,
                                    fill=self.cget("background"), outline="")
        top, bottom = geo[0][1], geo[-1][2]
        for d, txt in self.ticks:
            if self.x0 <= d <= self.x1:
                x = self._xpix(d)
                cv.create_line(x, top, x, bottom, fill=self.GRID, dash=(2, 3))
                cv.create_text(x, bottom + 9, text=txt, fill=self.MUTED, font=(None, 8))
        for m in self.markers:
            if self.x0 <= m["d"] <= self.x1:
                x = self._xpix(m["d"])
                cv.create_line(x, top, x, bottom, fill=m.get("color", self.AXIS),
                               width=m.get("width", 1), dash=m.get("dash"))
                if m.get("label"):
                    cv.create_text(x + 4, (top + 2) if m.get("inside") else (top - 14),
                                   anchor="nw", text=m["label"],
                                   fill=m.get("text_color", self.INK),
                                   font=(None, 9, "bold") if m.get("bold") else (None, 8))
        zoom = self.x0 > self.lo + 0.5 or self.x1 < self.hi - 0.5
        cv.create_text(R, h - 3, anchor="se", fill=self.MUTED, font=(None, 8),
                       text=("double-click = whole zone  ·  " if zoom else
                             "wheel / drag = zoom  ·  right drag = pan  ·  ") + self.note)
        cv.finish()

    # ------------------------------------------------------------ hover
    def _cursor(self, x):
        self.delete("cursor")
        if x is None or not self._geo:
            if self.on_hover:
                self.on_hover(None)
            return
        d = self._xdist(x)
        top, bottom = self._geo[0][1], self._geo[-1][2]
        self.create_line(x, top, x, bottom, fill=self.INK, tags="cursor")
        for p, t, b, Y in self._geo:
            for s in self.series:
                v = s["value"](p["key"], d)
                if v is None:
                    continue
                y = Y(v)
                if t - 2 <= y <= b + 2:
                    self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=s["color"],
                                     outline=lmu_theme.SURFACE, tags="cursor")
        if self.on_hover:
            self.on_hover(d)

    def _motion(self, e):
        if self._drag:
            return
        self._cursor(e.x if self.ML <= e.x <= self.winfo_width() - self.MR else None)

    # ------------------------------------------------------------ zoom / pan
    def _clamp(self, a, b):
        span = max(b - a, 10.0)
        span = min(span, self.hi - self.lo)
        a = min(max(a, self.lo), self.hi - span)
        return a, a + span

    def _wheel(self, e):
        if not self._geo:
            return
        f = 0.8 if e.delta > 0 else 1.25
        d = self._xdist(e.x)
        self.x0, self.x1 = self._clamp(d - (d - self.x0) * f, d + (self.x1 - d) * f)
        self._schedule()

    def _press(self, e):
        self._drag = (e.x, time.time())

    def _drag_move(self, e):
        if not self._drag or not self._geo:
            return
        self.delete("sel")
        top, bottom = self._geo[0][1], self._geo[-1][2]
        self.create_rectangle(min(self._drag[0], e.x), top, max(self._drag[0], e.x), bottom,
                              fill=lmu_theme.ACCENT, stipple="gray25", outline=lmu_theme.ACCENT, tags="sel")

    def _release(self, e):
        self.delete("sel")
        if self._drag and abs(e.x - self._drag[0]) > 8:
            a, b = sorted((self._xdist(self._drag[0]), self._xdist(e.x)))
            self.x0, self.x1 = self._clamp(a, b)
            self._schedule()
        self._drag = None

    def _pan_move(self, e):
        if not self._pan:
            return
        x, a, b = self._pan
        dd = (x - e.x) / max(self.winfo_width() - self.ML - self.MR, 1) * (b - a)
        self.x0, self.x1 = self._clamp(a + dd, b + dd)
        self._schedule()

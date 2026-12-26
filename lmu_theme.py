"""Wyglad aplikacji dla ttk (bez dodatkowych bibliotek): ciemny motyw "pro" albo jasny.

Tk nie umie zaokraglonych rogow, wiec ksztalty (karty, kapsulowe przyciski, pola,
przelaczniki, zakladki-segmenty, suwaki) sa generowane jako PNG z kanalem alfa
(zlib + struct) i podpinane jako elementy obrazkowe ttk ("9-slice").
"""

from __future__ import annotations

import base64
import json
import math
import struct
import tkinter as tk
import zlib
from tkinter import ttk

import lmu_paths


def saved(key, default, allowed):
    """Ustawienie potrzebne, zanim powstanie okno (motyw, jezyk)."""
    try:
        v = json.loads((lmu_paths.DATA / "lmu_app_settings.json").read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError, AttributeError):
        v = None
    return v if v in allowed else default


# ---------------------------------------------------------------- palety
# "dark" (domyslny, styl narzedzi telemetrycznych) albo "light" (stary, jasny).
# Wybor: klucz "theme" w lmu_app_settings.json (przycisk w naglowku otwiera okno od nowa).
PALETTES = {
    "dark": dict(
        BG="#0d1015", CARD="#151920", RAISED="#1d222b", HOVER="#262c37", LINE="#2a303b",
        GRID="#222833", TEXT="#e7eaf0", MUTED="#8b93a3", AXIS="#5e6676",
        ACCENT="#3d9bff", ON_ACCENT="#ffffff", GREEN="#3ddc84", RED="#ff4d4f",
        ORANGE="#ffa53d", PURPLE="#b57bff", DARK="#2b313c",
        GAIN="#3ddc84", LOSS="#ff5a5a", WARN="#ffa53d", ERR="#ff5a5a", OK="#3ddc84",
        DRIVERS=["#3d9bff", "#ff5c5c", "#3ddc84", "#c084fc", "#ffa53d",
                 "#22d3ee", "#f472b6", "#a1a8b5", "#d6a77a", "#818cf8"],
        INK="#f2f4f8",        # linie "czarne" na wykresach (kursor, optimum)
        SURFACE="#151920",    # tlo wykresow
        ME="#2b2613", GROUP="#1a1f27", DIFF="#2c2614", ERR_BG="#3a1b1e",
        WARN_BG="#2e2716", WARN_FG="#ffcf7a", US_BG="#33241a", OS_BG="#172840",
        SERIES=["#3d9bff", "#ff7a45", "#3ddc84", "#ffc53d", "#f472b6", "#22d3ee",
                "#a78bfa", "#ff5a5a"],
    ),
    "light": dict(
        BG="#f2f2f7", CARD="#ffffff", RAISED="#e3e3e8", HOVER="#d8d8de", LINE="#e5e5ea",
        GRID="#ececf0", TEXT="#1c1c1e", MUTED="#6e6e73", AXIS="#8e8e93",
        ACCENT="#007aff", ON_ACCENT="#ffffff", GREEN="#34c759", RED="#ff3b30",
        ORANGE="#ff9500", PURPLE="#af52de", DARK="#1c1c1e",
        GAIN="#248a3d", LOSS="#e0291e", WARN="#c93400", ERR="#d70015", OK="#248a3d",
        DRIVERS=["#007aff", "#ff3b30", "#28b14c", "#af52de", "#ff9500",
                 "#0fa5c2", "#d63a9e", "#8e8e93", "#a2845e", "#5856d6"],
        INK="#1c1c1e",
        SURFACE="#fcfcfb",
        ME="#fff5d6", GROUP="#f7f7fa", DIFF="#fff1d6", ERR_BG="#ffe5e3",
        WARN_BG="#fff4d6", WARN_FG="#5c4400", US_BG="#fff0e0", OS_BG="#e6f0ff",
        SERIES=["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300",
                "#6250d6", "#e34948"],
    ),
}

# Kolory sa stale przez caly czas dzialania programu: zmiana motywu uruchamia okno od nowa.
MODE = saved("theme", "dark", ("light", "dark"))
IS_DARK = MODE == "dark"

# jasny kolor -> jego odpowiednik w ciemnym motywie
_DARK = {
    # tla
    "#f2f2f7": "#0d1015", "#ffffff": "#151920", "#f7f7fa": "#1a1f27", "#f5f5f8": "#1d222b",
    "#e3e3e8": "#1d222b", "#dcdce2": "#262c37", "#dfdfe5": "#262d38", "#efeff4": "#1d222b",
    # linie, siatki, suwaki
    "#e5e5ea": "#2a303b", "#ececf0": "#222833", "#c7c7cc": "#39414f", "#aeaeb2": "#5e6676",
    "#a39bb8": "#6c5590", "#e9e3ec": "#1f242d", "#d8d2e0": "#303743", "#636366": "#8b93a3",
    # teksty i stany
    "#1c1c1e": "#e7eaf0", "#6e6e73": "#8b93a3", "#007aff": "#3d9bff", "#3a3a3c": "#39414f",
    "#248a3d": "#3ddc84", "#1a6e30": "#a9f2c9", "#c93400": "#ffa53d", "#c25e00": "#ffa53d",
    "#d70015": "#ff5a5a", "#e0291e": "#ff5a5a", "#c4170c": "#ffb4ae",
    # wiersze tabel i kafelki
    "#fff5d6": "#2b2613", "#dcebff": "#20405f", "#ffe5e3": "#3a1b1e", "#fff1d6": "#2c2614",
    "#fff0e0": "#33241a", "#e6f0ff": "#172840", "#c9efd3": "#1b4a31", "#ffb3ad": "#7a2f2a",
    "#ffefee": "#2c1d22", "#ff9b94": "#7d2f29", "#eaf8ee": "#182a24", "#8ddca5": "#23704a",
    "#bdeac9": "#1f5139", "#ffc9c5": "#5b2a2e", "#9ccaff": "#23476d",
    # tla wykresow
    "#f7f5fc": "#1b1c28", "#f3f7fe": "#161e28", "#f2fbf4": "#162024", "#fef4f3": "#1d1b22",
    "#f7f7f9": "#191d25", "#eef5ea": "#161f23",
    # serie wykresow
    "#ff3b30": "#ff4d4f", "#28b14c": "#3ddc84", "#af52de": "#c084fc", "#ff9500": "#ffa53d",
    "#0fa5c2": "#22d3ee", "#d63a9e": "#f472b6", "#8e8e93": "#8b93a3", "#a2845e": "#d6a77a",
    "#5856d6": "#818cf8", "#34c759": "#3ddc84",
}


def tone(light):
    """Kolor w biezacym motywie; w kodzie podajemy zawsze wersje jasna."""
    return _DARK.get(light, light) if IS_DARK else light


globals().update(PALETTES[MODE])     # BG, CARD, TEXT, MUTED, LINE, ACCENT, GREEN, RED, ...
FILL = RAISED              # pola / przyciski szare
ON = "#1f7ae0" if IS_DARK else ACCENT       # tlo pod bialym tekstem

# czcionki: tresc + "wyscigowa" (DIN-podobna) do naglowkow, czasow i liczb
FONT = "Segoe UI Variable Text"
HEAD = "Bahnschrift"
MONO = "Cascadia Mono"


def mix(a, b, f):
    """Kolor posredni: f=0 -> a, f=1 -> b."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * f), round(ga + (gb - ga) * f),
                              round(ba + (bb - ba) * f))


def tint(col, f=0.16, base=None):
    """Delikatne tlo w kolorze `col` (na karcie albo na `base`)."""
    return mix(base or CARD, col, f)


_keep: list = []        # referencje do obrazkow (inaczej Tk je zwolni)


def _rgb(c):
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def shade(c, f):
    """f < 0 = ciemniej, f > 0 = jasniej."""
    r, g, b = _rgb(c)
    if f < 0:
        r, g, b = (int(v * (1 + f)) for v in (r, g, b))
    else:
        r, g, b = (int(v + (255 - v) * f) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _png(w, h, px):
    raw = b"".join(b"\x00" + bytes(px[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def _sdf_box(x, y, x0, y0, x1, y1, r):
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hx, hy = (x1 - x0) / 2 - r, (y1 - y0) / 2 - r
    qx, qy = abs(x - cx) - hx, abs(y - cy) - hy
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r


def _pixel(layers, x, y):
    r = g = b = 0.0
    a = 0.0
    for sdf, col, alpha, soft in layers:
        d = sdf(x + 0.5, y + 0.5)
        if soft:
            cov = max(0.0, min(1.0, 1 - d / soft)) ** 2 if d > 0 else 1.0
        else:
            cov = max(0.0, min(1.0, 0.5 - d))
        la = cov * alpha
        if la <= 0:
            continue
        cr, cg, cb = _rgb(col)
        na = la + a * (1 - la)
        r = (cr * la + r * a * (1 - la)) / na
        g = (cg * la + g * a * (1 - la)) / na
        b = (cb * la + b * a * (1 - la)) / na
        a = na
    return bytes((int(r + .5), int(g + .5), int(b + .5), int(a * 255 + .5)))


def image(w, h, layers, margin=None, mirror=False, flip=False):
    """layers: lista (sdf(x, y) -> float, kolor, alfa, miekkosc) od spodu do gory.
    margin: ksztalt jest staly dalej niz `margin` px od krawedzi - liczymy tylko brzegi,
    a srodek powielamy (duze obrazki generuja sie wtedy w milisekundach).
    mirror / flip: prawa strona / dol to odbicie lewej / gory - liczymy je raz."""
    m = margin
    cols = m is not None and 2 * m + 1 < w      # srodkowe kolumny takie same
    rows = m is not None and 2 * m + 1 < h      # srodkowe wiersze takie same

    def row(y):
        if not cols:
            return b"".join(_pixel(layers, x, y) for x in range(w))
        left = [_pixel(layers, x, y) for x in range(m)]
        right = left[::-1] if mirror else [_pixel(layers, x, y) for x in range(w - m, w)]
        return b"".join(left) + _pixel(layers, m, y) * (w - 2 * m) + b"".join(right)

    if rows:
        top = [row(y) for y in range(m)]
        px = b"".join(top + [row(m)] * (h - 2 * m) + (top[::-1] if flip else [row(y) for y in range(h - m, h)]))
    elif flip:
        top = [row(y) for y in range((h + 1) // 2)]
        px = b"".join(top + top[:h // 2][::-1])
    else:
        px = b"".join(row(y) for y in range(h))
    img = tk.PhotoImage(data=base64.b64encode(_png(w, h, px)), format="png")
    _keep.append(img)
    return img


def rounded(w, h, r, fill, alpha=1.0, border=None, shadow=0, pad=0):
    x0, y0, x1, y1 = pad, pad, w - pad, h - pad
    layers = []
    if shadow:
        layers.append((lambda x, y: _sdf_box(x, y - 1, x0, y0, x1, y1, r), "#000000", shadow, pad))
    if border:
        layers.append((lambda x, y: _sdf_box(x, y, x0, y0, x1, y1, r), border, alpha, 0))
        layers.append((lambda x, y: _sdf_box(x, y, x0 + 1, y0 + 1, x1 - 1, y1 - 1, r - 1),
                       fill, alpha, 0))
    else:
        layers.append((lambda x, y: _sdf_box(x, y, x0, y0, x1, y1, r), fill, alpha, 0))
    return image(w, h, layers, margin=r + pad + 3, mirror=True, flip=not shadow)


def switch(on, k=1.0):
    w, h, r = round(40 * k), round(24 * k), 12 * k
    track = (ACCENT if IS_DARK else GREEN) if on else tone("#dcdce2" if IS_DARK else "#e3e3e8")
    kx = w - r if on else r
    return image(w + round(7 * k), h, [            # odstep od podpisu
        (lambda x, y: _sdf_box(x, y, 1, 1, w - 1, h - 1, r - 1), track, 1.0, 0),
        (lambda x, y: math.hypot(x - kx, y - r - 0.8 * k) - r * 0.8, "#000000", 0.18, 3),
        (lambda x, y: math.hypot(x - kx, y - r) - r * 0.8, "#ffffff", 1.0, 0),
    ])


def stroke(w, h, pts, color, width):
    """Lamana o okraglych koncach (strzalki, ptaszek) na przezroczystym tle."""
    def sdf(x, y):
        best = 1e9
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
            best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
        return best - width / 2
    return [(sdf, color, 1.0, 0)]


def chevron(k, way, color, w=12, h=12, size=3.6):
    """Strzalka "v" (down), "^" (up) albo ">" (right) w obrazku w x h (przed skalowaniem)."""
    w, h, s = round(w * k), round(h * k), size * k
    cx, cy = w / 2, h / 2
    pts = {"down": [(-s, -s / 2), (0, s / 2), (s, -s / 2)], "up": [(-s, s / 2), (0, -s / 2), (s, s / 2)],
           "right": [(-s / 2, -s), (s / 2, 0), (-s / 2, s)]}[way]
    return image(w, h, stroke(w, h, [(cx + x, cy + y) for x, y in pts], color, 1.7 * k))


_marks: dict = {}


def mark(color, on, k=1.0):
    """Kwadracik w kolorze kierowcy: pelny z ptaszkiem = na wykresie, sam obrys = ukryty."""
    if (color, on) not in _marks:
        n = round(16 * k)
        layers = [(lambda x, y: _sdf_box(x, y, 0.5, 0.5, n - 0.5, n - 0.5, 4.5 * k), color, 1.0, 0)]
        if on:
            layers += stroke(n, n, [(n * a, n * b) for a, b in ((0.27, 0.52), (0.44, 0.69), (0.74, 0.34))],
                             "#ffffff", 1.8 * k)
        else:
            t = 1.6 * k
            layers.append((lambda x, y: _sdf_box(x, y, 0.5 + t, 0.5 + t, n - 0.5 - t, n - 0.5 - t, 4.5 * k - t),
                           CARD, 1.0, 0))
        _marks[color, on] = image(n, n, layers)
    return _marks[color, on]


def _button(style, name, fill, fg, font, padding, r=6, h=26, border=None):
    W = 320   # ttk kafelkuje srodek obrazka - szeroki obrazek = malo kafelkow = szybko
    h0, h = h, 3 * h            # ttk powiela srodek: wysoki obrazek = bez widocznych szwow
    imgs = {
        "": rounded(W, h, r, fill, border=border),
        "active": rounded(W, h, r, shade(fill, 0.08 if IS_DARK else -0.07 if fill != FILL else -0.05), border=border),
        "pressed": rounded(W, h, r, shade(fill, 0.16 if IS_DARK else -0.16 if fill != FILL else -0.10), border=border),
        "disabled": rounded(W, h, r, fill, alpha=0.35, border=border),
    }
    el = f"{name}.ios"
    style.element_create(el, "image", imgs[""], ("disabled", imgs["disabled"]),
                         ("pressed", imgs["pressed"]), ("active", imgs["active"]),
                         border=r, padding=0, width=2 * r + 4, height=h0, sticky="nsew")
    style.layout(name, [(el, {"sticky": "nswe", "children": [
        ("Button.padding", {"sticky": "nswe", "children": [
            ("Button.label", {"sticky": "nswe"})]})]})])
    style.configure(name, foreground=fg, font=font, padding=padding, anchor="center", width=-6)
    style.map(name, background=[("disabled", BG)], foreground=[("disabled", shade(fg, -0.4 if IS_DARK else 0.45) if fg != "#ffffff" else "#ffffff")])


def _on_card(w):
    try:
        p = w.nametowidget(w.winfo_parent())
        bg = p.cget("background") if not isinstance(p, ttk.Widget) else (
            CARD if str(p.cget("style")) in ("Card.TFrame", "White.TFrame") else BG)
    except (KeyError, tk.TclError):
        return False
    return str(bg) == CARD


def _shown(e):
    """Widget pojawia sie na ekranie: rogi przycisku i pola maja kolor tego, na czym leza."""
    w = e.widget
    if not isinstance(w, tk.Misc):
        return
    if w.winfo_class() == "Treeview":       # naglowek nad swoja kolumna, a nie zawsze na srodku
        for c in ("#0", *w["columns"]):
            w.heading(c, anchor=str(w.column(c, "anchor")))
        return
    name = str(w.cget("style")) or w.winfo_class()
    if not name.startswith("Card.") and _on_card(w):
        w.configure(style="Card." + name)


def apply(root, font):
    """Ustawia caly motyw. `font` = rodzina czcionki."""
    style = ttk.Style(root)
    k = scale(root)
    for cls in ("TButton", "TCombobox", "TEntry", "TSpinbox", "Treeview"):
        root.bind_class(cls, "<Map>", _shown, add="+")
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    base = (font, 10)
    semi = (font, 10, "bold")
    root.option_add("*Font", base)
    # domyslne kolory dla zwyklych widgetow tk (gdy kod nie poda wlasnych)
    for cls in ("Frame", "Label", "Canvas", "Toplevel", "Message"):
        root.option_add(f"*{cls}.background", BG)
    root.option_add("*Label.foreground", TEXT)
    root.option_add("*Message.foreground", TEXT)
    root.option_add("*Text.background", CARD)
    root.option_add("*Text.foreground", TEXT)
    root.option_add("*Text.highlightThickness", 0)
    root.option_add("*Text.insertBackground", TEXT)
    root.option_add("*Text.selectBackground", mix(CARD, ACCENT, 0.45))
    root.option_add("*Text.selectForeground", TEXT)
    root.option_add("*Text.inactiveSelectBackground", mix(CARD, ACCENT, 0.3))
    root.option_add("*Listbox.background", RAISED)
    root.option_add("*Listbox.foreground", TEXT)
    root.option_add("*Entry.background", RAISED)
    root.option_add("*Entry.foreground", TEXT)
    root.option_add("*Entry.insertBackground", TEXT)
    root.option_add("*TCombobox*Listbox.font", base)
    root.option_add("*TCombobox*Listbox.background", CARD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ON)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.borderWidth", 0)
    root.option_add("*Menu.background", CARD)
    root.option_add("*Menu.foreground", TEXT)
    root.option_add("*Menu.selectColor", TEXT)
    root.option_add("*Menu.activeBackground", ON)
    root.option_add("*Menu.activeForeground", "#ffffff")
    root.option_add("*Menu.relief", "flat")
    root.configure(background=BG)
    root.bind_class("Toplevel", "<Map>", lambda e: title_bar(e.widget), add="+")
    # po wyborze z listy ttk zostawia tekst zaznaczony (wyglada na wyszarzony) - czyscimy
    root.bind_class("TCombobox", "<<ComboboxSelected>>",
                    lambda e: e.widget.selection_clear(), add="+")

    style.configure(".", font=base, background=BG, foreground=TEXT, bordercolor=LINE,
                    lightcolor=BG, darkcolor=BG, troughcolor=BG, focuscolor=ACCENT,
                    selectbackground=ON, selectforeground="#ffffff",
                    fieldbackground=RAISED, insertcolor=TEXT)
    style.configure("TFrame", background=BG)
    style.configure("White.TFrame", background=CARD)
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("WMuted.TLabel", background=CARD, foreground=MUTED)

    style.configure("TLabelframe", background=CARD, bordercolor=LINE, lightcolor=CARD,
                    darkcolor=CARD)
    style.configure("TLabelframe.Label", background=CARD, foreground=MUTED, font=semi)
    style.configure("TRadiobutton", background=BG, foreground=TEXT, indicatorbackground=RAISED,
                    indicatorforeground=ACCENT, bordercolor=LINE, lightcolor=RAISED,
                    darkcolor=RAISED, focuscolor=BG)
    style.map("TRadiobutton", background=[("active", BG)],
              indicatorbackground=[("selected", RAISED), ("active", HOVER)])
    style.configure("TSeparator", background=LINE)

    # karta: biala, zaokraglona, z delikatnym cieniem
    card = (rounded(640, 640, 8, CARD, border=LINE) if IS_DARK else rounded(640, 640, 12, CARD, shadow=0.10, pad=4))
    b = 10 if IS_DARK else 16
    style.element_create("Card.ios", "image", card, border=b, padding=0, width=2 * b + 4, height=2 * b + 4,
                         sticky="nsew")
    style.layout("Card.TFrame", [("Card.ios", {"sticky": "nswe"})])
    style.configure("Card.TFrame", background=BG)

    # przyciski-kapsuly
    _button(style, "TButton", FILL, TEXT, semi, (14, 6), border=LINE if IS_DARK else None)
    _button(style, "Accent.TButton", ON, "#ffffff", semi, (18, 7))
    _button(style, "Rec.TButton", RED, "#ffffff", (HEAD, 12, "bold"), (22, 8), h=30)
    _button(style, "Stop.TButton", DARK, "#ffffff", (HEAD, 12, "bold"), (22, 8), h=30,
            border=RED if IS_DARK else None)
    for name in ("TButton", "Accent.TButton", "Rec.TButton", "Stop.TButton", "Link.TButton", "TCombobox", "TEntry",
                 "TSpinbox"):
        style.configure("Card." + name, background=CARD)
        style.map("Card." + name, background=[("disabled", CARD)])
    link = rounded(240, 26, 6, FILL)
    clear = rounded(240, 26, 6, BG, alpha=0.0)
    style.element_create("Link.ios", "image", clear, ("active", link), border=10, padding=0, width=24, height=26,
                         sticky="nsew")
    style.layout("Link.TButton", [("Link.ios", {"sticky": "nswe", "children": [
        ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
    style.configure("Link.TButton", foreground=ACCENT, padding=(8, 3), font=base)

    # przelacznik zamiast checkboxa
    off, on = switch(False, k), switch(True, k)
    style.element_create("Switch.ios", "image", off, ("selected", on),
                         ("disabled", off), padding=(0, 0, 8, 0), sticky="w")
    for name in ("TCheckbutton", "Card.TCheckbutton"):
        style.layout(name, [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Switch.ios", {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                ("Checkbutton.label", {"sticky": "w"})]})]})])
        style.configure(name, padding=(0, 2, 6, 2), indicatormargin=0)
    style.configure("TCheckbutton", background=BG)
    # suwak odtwarzania
    n = round(18 * k)
    knob = [(lambda x, y: math.hypot(x - n / 2, y - n / 2 - 0.6) - n * 0.42, "#000000", 0.25, 2),
            (lambda x, y: math.hypot(x - n / 2, y - n / 2) - n * 0.4, ACCENT, 1.0, 0)]
    style.element_create("Line.trough", "image", rounded(60, 6, 3, FILL), border=3, sticky="ew", padding=0)
    style.element_create("Knob.slider", "image", image(n, n, knob), sticky="")
    style.layout("Horizontal.TScale", [("Line.trough", {"sticky": "nswe", "children": [
        ("Knob.slider", {"side": "left", "sticky": ""})]})])
    style.configure("Card.TCheckbutton", background=CARD)
    style.map("TCheckbutton", background=[("active", BG)])
    style.map("Card.TCheckbutton", background=[("active", CARD)])

    # pola tekstowe i listy rozwijane
    field = rounded(480, 24, 6, FILL, alpha=1.0 if IS_DARK else 0.85, border=LINE if IS_DARK else None)
    ffocus = rounded(480, 24, 6, tone("#dcdce2"), border=ACCENT)
    style.element_create("Field.ios", "image", field, ("focus", ffocus), border=9, padding=0, width=22, height=24,
                         sticky="nsew")
    style.layout("TEntry", [("Field.ios", {"sticky": "nswe", "children": [
        ("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TEntry", padding=(10, 5), foreground=TEXT, insertcolor=ACCENT)
    style.element_create("Chev.downarrow", "image", chevron(k, "down", ACCENT, 24, 14, 4), sticky="")
    style.element_create("Combo.ios", "image", field, ("focus", field), border=9, padding=0, width=22, height=24,
                         sticky="nsew")
    style.layout("TCombobox", [("Combo.ios", {"sticky": "nswe", "children": [
        ("Chev.downarrow", {"side": "right", "sticky": ""}),
        ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [
            ("Combobox.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TCombobox", padding=(10, 5, 2, 5), background=BG, fieldbackground=FILL, foreground=TEXT)
    style.map("TCombobox", fieldbackground=[("readonly", FILL)],
              selectbackground=[("readonly", "focus", FILL), ("readonly", FILL)],
              selectforeground=[("readonly", "focus", TEXT), ("readonly", TEXT)],
              foreground=[("disabled", MUTED), ("readonly", TEXT)])

    # nazwy musza konczyc sie na uparrow / downarrow: po nich Tk rozpoznaje klikniecie
    style.element_create("Spin.uparrow", "image", chevron(k, "up", ACCENT, 22, 12, 3.2), sticky="s")
    style.element_create("Spin.downarrow", "image", chevron(k, "down", ACCENT, 22, 12, 3.2), sticky="n")
    style.layout("TSpinbox", [("Field.ios", {"sticky": "nswe", "children": [
        ("null", {"side": "right", "sticky": "", "children": [
            ("Spin.uparrow", {"side": "top", "sticky": "e"}), ("Spin.downarrow", {"side": "bottom", "sticky": "e"})]}),
        ("Spinbox.padding", {"sticky": "nswe", "children": [("Spinbox.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TSpinbox", foreground=TEXT, insertcolor=ACCENT, padding=(10, 5, 2, 5))
    style.map("TSpinbox", foreground=[("disabled", MUTED)])

    # zakladki = segmenty (wybrana: biala kapsula z cieniem)
    seg_on = rounded(320, 60, 6, RAISED if IS_DARK else CARD, shadow=0.12, pad=2)
    seg_hover = rounded(320, 60, 6, tone("#e5e5ea"), pad=2)
    seg_off = rounded(320, 60, 6, BG, alpha=0.0, pad=2)
    style.element_create("Seg.ios", "image", seg_off, ("selected", seg_on),
                         ("active", seg_hover), border=14, padding=0, width=30, height=28,
                         sticky="nsew")
    style.layout("TNotebook.Tab", [("Seg.ios", {"sticky": "nswe", "children": [
        ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
            ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 6),
                    bordercolor=BG, lightcolor=BG, darkcolor=BG)
    style.configure("TNotebook.Tab", padding=(9, 6), foreground=MUTED, font=semi,
                    background=BG, borderwidth=0)
    style.map("TNotebook.Tab", foreground=[("selected", TEXT)], expand=[("selected", (0, 0, 0, 0))],
              background=[("selected", BG)])

    # nawigacja podgladu (lmu_nav): grupa = kapsula, ekran w grupie = sam niebieski tekst
    for name, fg in (("Group", TEXT), ("Page", ACCENT)):
        inner = [("Radiobutton.padding", {"sticky": "nswe", "children": [
            ("Radiobutton.label", {"sticky": ""})]})]
        style.layout(f"{name}.TRadiobutton", [("Seg.ios", {"sticky": "nswe", "children": inner})]
                     if name == "Group" else inner)
        style.configure(f"{name}.TRadiobutton", padding=(14, 6) if name == "Group" else (10, 6),
                        foreground=MUTED, font=semi, background=BG)
        style.map(f"{name}.TRadiobutton", foreground=[("disabled", shade(MUTED, -0.5 if IS_DARK else 0.5)), ("selected", fg), ("active", TEXT)],
                  background=[("active", BG)])

    # listy (Treeview)
    style.configure("Treeview", indent=round(6 * k), rowheight=round(30 * scale(root)), font=base, background=CARD, fieldbackground=CARD,
                    foreground=TEXT, borderwidth=0, relief="flat")
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    # strzalka grupy: user1 = rozwinieta, user2 = wiersz bez podrzednych
    style.element_create("Chev.indicator", "image", chevron(k, "right", MUTED, 18, 14),
                         ("user2", chevron(k, "down", CARD, 1, 1, 0.1)), ("user1", chevron(k, "down", MUTED, 18, 14)),
                         sticky="w")
    style.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
        ("Chev.indicator", {"side": "left", "sticky": ""}), ("Treeitem.image", {"side": "left", "sticky": ""}),
        ("Treeitem.text", {"side": "left", "sticky": ""})]})])
    style.configure("Treeview.Heading", font=(HEAD, 9), background=CARD,
                    foreground=MUTED, relief="flat", borderwidth=0, padding=(6, 6),
                    lightcolor=CARD, darkcolor=CARD, bordercolor=LINE)
    style.map("Treeview.Heading", background=[("active", tone("#f5f5f8"))])
    style.map("Treeview", background=[("selected", tone("#dcebff"))],
              foreground=[("selected", TEXT)])

    # cienkie paski przewijania z zaokraglonym suwakiem
    thumb = rounded(10, 400, 4, tone("#c7c7cc"), pad=1)
    thumb_a = rounded(10, 400, 4, tone("#aeaeb2"), pad=1)
    none = rounded(10, 40, 4, CARD, alpha=0.0, pad=1)
    style.element_create("VThumb.ios", "image", thumb, ("disabled", none), ("active", thumb_a), ("pressed", thumb_a),
                         border=5, width=10, height=30, sticky="nsew")
    style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("VThumb.ios", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Vertical.TScrollbar", troughcolor=CARD, background=CARD, bordercolor=CARD,
                    lightcolor=CARD, darkcolor=CARD, arrowsize=10, width=10)
    hthumb = rounded(400, 10, 4, tone("#c7c7cc"), pad=1)
    style.element_create("HThumb.ios", "image", hthumb, ("disabled", rounded(40, 10, 4, CARD, alpha=0.0, pad=1)), border=5, width=30, height=10, sticky="nsew")
    style.layout("Horizontal.TScrollbar", [("Horizontal.Scrollbar.trough", {"sticky": "ew", "children": [
        ("HThumb.ios", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Horizontal.TScrollbar", troughcolor=CARD, bordercolor=CARD,
                    lightcolor=CARD, darkcolor=CARD)

    style.configure("TProgressbar", background=ACCENT, troughcolor=LINE, bordercolor=LINE,
                    lightcolor=ACCENT, darkcolor=ACCENT, thickness=6)
    style.configure("TPanedwindow", background=BG)
    style.configure("Sash", sashthickness=10, gripcount=0, background=BG,
                    lightcolor=BG, darkcolor=BG, bordercolor=BG)

    # "pigulki" statusu w naglowku
    for name, col in (("Ok", GREEN), ("Rec", RED), ("Warn", ORANGE)):
        img = rounded(240, 48, 5, shade(col, -0.72 if IS_DARK else 0.82))
        style.element_create(f"Pill{name}.ios", "image", img, border=11, padding=0, width=26, height=22,
                             sticky="nsew")
        style.layout(f"Pill{name}.TLabel", [(f"Pill{name}.ios", {"sticky": "nswe", "children": [
            ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})]})])
        style.configure(f"Pill{name}.TLabel", foreground=shade(col, 0.35) if IS_DARK else
                        shade(col, -0.35) if name != "Rec" else "#d70015",
                        font=semi, padding=(12, 3), background=BG)
    return style


def title_bar(win):
    """Ciemny pasek tytulu okna (Windows 10 20H1+/11)."""
    if not IS_DARK:
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4) == 0:
                break
        cap = ctypes.c_int(int(BG[5:7] + BG[3:5] + BG[1:3], 16))   # COLORREF = 0x00BBGGRR
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap), 4)
    except Exception:
        pass


def round_rect(cv, x0, y0, x1, y1, r, **kw):
    """Zaokraglony prostokat na Canvas (wielokat z wygladzaniem)."""
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(*pts, smooth=True, **kw)


# ------------------------------------------------------------------ uklad dopasowany do szerokosci
def scale(root):
    """1.0 przy 96 dpi, 1.5 przy skalowaniu Windows 150% itd. (czcionki rosna, piksele nie)."""
    return max(1.0, root.winfo_fpixels("1i") / 96.0)


def autowrap(label):
    """Tekst zawija sie do biezacej szerokosci etykiety, zamiast byc ucinany."""
    def fit(e):
        w = max(80, e.width - 6)
        if abs(int(str(label.cget("wraplength")) or 0) - w) > 1:
            label.configure(wraplength=w)
    label.bind("<Configure>", fit, add="+")
    return label


def _text(w):
    return w.cget("text") if w.winfo_class() in ("TLabel", "Label") else ""


def flow(bar, gap=6):
    """Pasek narzedzi z .pack(side=left/right): gdy brakuje miejsca, elementy przechodza do kolejnego wiersza.

    Elementy schowane pack_forget() sa pomijane; mozna je pozniej normalnie spakowac z powrotem.
    """
    items = [(w, w.pack_info()) for w in bar.pack_slaves()]
    lefts = [w for w, i in items if i["side"] != "right"]
    order = lefts + [w for w, i in reversed(items) if i["side"] == "right"]
    opts = {w: {"side": i["side"], "padx": i["padx"]} for w, i in items}
    decl = [w for w, _ in items]
    rows, state = [], {"key": None, "job": None}
    bg = ttk.Style(bar).lookup(bar.winfo_class() if not bar.cget("style") else bar.cget("style"), "background")

    def width(w):
        px = opts[w]["padx"]
        return w.winfo_reqwidth() + (sum(px) if isinstance(px, tuple) else 2 * int(str(px)))

    def layout():
        state["job"] = None
        if not bar.winfo_exists():
            return
        have = bar.winfo_width()
        shown = [w for w in order if w.winfo_manager() == "pack"]
        if have < 50 or not shown:
            return
        lines = [[]]
        if sum(map(width, shown)) <= have:
            lines = [[w for w in decl if w in shown]]
            sides = {w: opts[w]["side"] for w in shown}
        else:
            groups = []                     # podpis "Setup:" zostaje przy swoim polu
            for w in shown:
                if groups and w.winfo_class() != "TButton" and str(_text(groups[-1][-1])).endswith(":"):
                    groups[-1].append(w)
                else:
                    groups.append([w])
            used = 0
            for g in groups:
                need = sum(map(width, g))
                if lines[-1] and used + need > have:
                    lines.append([])
                    used = 0
                lines[-1] += g
                used += need
            sides = dict.fromkeys(shown, "left")
        key = [(w, sides[w], n) for n, line in enumerate(lines) for w in line]
        if key == state["key"]:
            return
        state["key"] = key
        while len(rows) < len(lines):
            rows.append(tk.Frame(bar, background=bg))
            rows[-1].lower()
        for r in rows:
            r.pack_forget()
        for n, line in enumerate(lines):
            rows[n].pack(fill="x", pady=(gap if n else 0, 0))
            for w in line:
                w.pack_forget()
                w.pack(in_=rows[n], side=sides[w], padx=opts[w]["padx"])

    def later(_=None):
        if state["job"] is None:
            state["job"] = bar.after_idle(layout)

    def changed(_):
        if {w for w, *_ in state["key"] or ()} != {w for w in order if w.winfo_manager() == "pack"}:
            state["key"] = None         # cos schowano albo pokazano
        later()

    bar.bind("<Configure>", later, add="+")
    for w in decl:
        for ev in ("<Configure>", "<Map>", "<Unmap>"):
            w.bind(ev, changed, add="+")
    return bar


def hscroll(tree):
    """Poziomy pasek pod tabela, widoczny tylko wtedy, gdy kolumny sie nie mieszcza."""
    bar = ttk.Scrollbar(tree.master, orient="horizontal", command=tree.xview)

    def moved(lo, hi):
        if float(lo) <= 0 and float(hi) >= 1:
            bar.pack_forget()
        elif not bar.winfo_manager():
            bar.pack(side="bottom", fill="x", before=tree)
        bar.set(lo, hi)

    tree.configure(xscrollcommand=moved)
    for c in ("#0", *tree["columns"]):
        w = int(tree.column(c, "width"))
        tree.column(c, minwidth=int(w * 0.6) if tree.column(c, "stretch") else w)

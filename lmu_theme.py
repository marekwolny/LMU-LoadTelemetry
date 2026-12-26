"""Wyglad aplikacji dla ttk (bez dodatkowych bibliotek): ciemny motyw "pro" albo jasny.

Tk nie umie zaokraglonych rogow, wiec ksztalty (karty, kapsulowe przyciski, pola,
przelaczniki, zakladki-segmenty, suwaki) sa generowane jako PNG z kanalem alfa
(zlib + struct) i podpinane jako elementy obrazkowe ttk ("9-slice").
"""

from __future__ import annotations

import base64
import math
import struct
import tkinter as tk
import zlib
from tkinter import ttk

# ---------------------------------------------------------------- palety
# "dark" (domyslny, styl narzedzi telemetrycznych) albo "light" (stary, jasny).
# Wybor: klucz "theme" w lmu_app_settings.json (zmiana wymaga restartu aplikacji).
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


def _mode():
    import json
    from pathlib import Path
    try:
        m = json.loads((Path(__file__).resolve().parent / "lmu_app_settings.json")
                       .read_text(encoding="utf-8")).get("theme", "dark")
    except Exception:
        m = "dark"
    return m if m in PALETTES else "dark"


MODE = _mode()
IS_DARK = MODE == "dark"
globals().update(PALETTES[MODE])
FILL = RAISED           # zgodnosc wstecz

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


def image(w, h, layers, margin=None):
    """layers: lista (sdf(x, y) -> float, kolor, alfa, miekkosc) od spodu do gory.
    margin: ksztalt jest staly dalej niz `margin` px od krawedzi - liczymy tylko brzegi,
    a srodek powielamy (duze obrazki generuja sie wtedy w milisekundach)."""
    m = margin
    cols = m is not None and 2 * m + 1 < w      # srodkowe kolumny takie same
    rows = m is not None and 2 * m + 1 < h      # srodkowe wiersze takie same

    def row(y):
        if not cols:
            return b"".join(_pixel(layers, x, y) for x in range(w))
        return (b"".join(_pixel(layers, x, y) for x in range(m))
                + _pixel(layers, m, y) * (w - 2 * m)
                + b"".join(_pixel(layers, x, y) for x in range(w - m, w)))

    if rows:
        px = b"".join([row(y) for y in range(m)] + [row(m)] * (h - 2 * m)
                      + [row(y) for y in range(h - m, h)])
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
    return image(w, h, layers, margin=r + pad + 3)


def switch(on):
    w, h = 36, 20
    track = ACCENT if on else (HOVER if IS_DARK else "#e3e3e8")
    knob = "#ffffff" if (on or not IS_DARK) else "#aab1bf"
    kx = w - 10 if on else 10
    return image(w, h, [
        (lambda x, y: _sdf_box(x, y, 1, 1, w - 1, h - 1, 9), track, 1.0, 0),
        (lambda x, y: math.hypot(x - kx, y - 10) - 7, knob, 1.0, 0),
    ])


def _underline(w, h, col, alpha=1.0, thick=2):
    """Zakladka: przezroczyste tlo + pasek na dole."""
    return image(w, h, [
        (lambda x, y: _sdf_box(x, y, 2, h - thick, w - 2, h, 0.5), col, alpha, 0),
    ], margin=4)


def _button(style, name, fill, fg, font, padding, r=6, h=28, border=None):
    W = 320   # ttk kafelkuje srodek obrazka - szeroki obrazek = malo kafelkow = szybko
    act = shade(fill, 0.10) if IS_DARK else shade(fill, -0.07)
    prs = shade(fill, -0.12) if IS_DARK else shade(fill, -0.16)
    bact = ACCENT if border else None
    imgs = {
        "": rounded(W, h, r, fill, border=border),
        "active": rounded(W, h, r, act, border=border and shade(border, 0.25)),
        "pressed": rounded(W, h, r, prs, border=bact),
        "disabled": rounded(W, h, r, mix(fill, CARD, 0.5), border=border and mix(border, CARD, 0.4)),
    }
    el = f"{name}.pro"
    style.element_create(el, "image", imgs[""], ("disabled", imgs["disabled"]),
                         ("pressed", imgs["pressed"]), ("active", imgs["active"]),
                         border=r + 1, padding=0, width=2 * r + 6, height=h, sticky="nsew")
    style.layout(name, [(el, {"sticky": "nswe", "children": [
        ("Button.padding", {"sticky": "nswe", "children": [
            ("Button.label", {"sticky": "nswe"})]})]})])
    style.configure(name, foreground=fg, font=font, padding=padding, anchor="center")
    style.map(name, foreground=[("disabled", mix(fg, fill, 0.55))],
              # tlo pod przezroczystymi rogami: bez tego "clam" daje jasnoszare rogi
              background=[("disabled", BG), ("pressed", BG), ("active", BG)])


def apply(root, font):
    """Ustawia caly motyw. `font` = rodzina czcionki."""
    style = ttk.Style(root)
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
    root.option_add("*TCombobox*Listbox.background", RAISED)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", ON_ACCENT)
    root.option_add("*TCombobox*Listbox.borderWidth", 0)
    root.option_add("*Menu.background", RAISED)
    root.option_add("*Menu.foreground", TEXT)
    root.option_add("*Menu.activeBackground", ACCENT)
    root.option_add("*Menu.activeForeground", ON_ACCENT)
    root.option_add("*Menu.relief", "flat")
    root.option_add("*Menu.borderWidth", 1)
    root.configure(background=BG)
    _dark_titlebar(root)
    root.bind_class("Toplevel", "<Map>", lambda e: _dark_titlebar(e.widget), add="+")
    # po wyborze z listy ttk zostawia tekst zaznaczony (wyglada na wyszarzony) - czyscimy
    root.bind_class("TCombobox", "<<ComboboxSelected>>",
                    lambda e: e.widget.selection_clear(), add="+")

    style.configure(".", font=base, background=BG, foreground=TEXT, bordercolor=LINE,
                    lightcolor=BG, darkcolor=BG, troughcolor=BG, focuscolor=ACCENT,
                    selectbackground=ACCENT, selectforeground=ON_ACCENT,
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
    style.configure("TScale", background=ACCENT, troughcolor=RAISED, bordercolor=LINE,
                    lightcolor=ACCENT, darkcolor=ACCENT)
    style.configure("TSpinbox", fieldbackground=RAISED, foreground=TEXT, background=RAISED,
                    arrowcolor=MUTED, bordercolor=LINE, lightcolor=RAISED, darkcolor=RAISED)

    # karta: plaski panel z cienka ramka (ciemny) / bialy z cieniem (jasny)
    if IS_DARK:
        card = rounded(640, 640, 8, CARD, border=LINE)
        style.element_create("Card.pro", "image", card, border=10, padding=0, width=24,
                             height=24, sticky="nsew")
    else:
        card = rounded(640, 640, 12, CARD, shadow=0.10, pad=4)
        style.element_create("Card.pro", "image", card, border=16, padding=0, width=40,
                             height=40, sticky="nsew")
    style.layout("Card.TFrame", [("Card.pro", {"sticky": "nswe"})])
    style.configure("Card.TFrame", background=BG)

    # przyciski
    _button(style, "TButton", RAISED, TEXT, semi, (14, 5), border=LINE if IS_DARK else None)
    _button(style, "Accent.TButton", ACCENT, ON_ACCENT, semi, (18, 5))
    _button(style, "Rec.TButton", RED, "#ffffff", (HEAD, 12, "bold"), (22, 8), r=6, h=34)
    _button(style, "Stop.TButton", DARK, "#ffffff", (HEAD, 12, "bold"), (22, 8), r=6, h=34,
            border=RED if IS_DARK else None)
    link = rounded(240, 26, 6, HOVER if IS_DARK else RAISED)
    clear = rounded(240, 26, 6, BG, alpha=0.0)
    style.element_create("Link.pro", "image", clear, ("active", link), border=6, padding=0,
                         width=16, height=26, sticky="nsew")
    style.layout("Link.TButton", [("Link.pro", {"sticky": "nswe", "children": [
        ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
    style.configure("Link.TButton", foreground=ACCENT, padding=(8, 3), font=base)

    # przelacznik zamiast checkboxa
    off, on = switch(False), switch(True)
    style.element_create("Switch.pro", "image", off, ("selected", on),
                         ("disabled", off), padding=(0, 0, 8, 0), sticky="w")
    for name in ("TCheckbutton", "Card.TCheckbutton"):
        style.layout(name, [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Switch.pro", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "w"})]})])
        style.configure(name, padding=(0, 2), indicatormargin=0, foreground=TEXT)
    style.configure("TCheckbutton", background=BG)
    style.configure("Card.TCheckbutton", background=CARD)
    style.map("TCheckbutton", background=[("active", BG)])
    style.map("Card.TCheckbutton", background=[("active", CARD)])

    # pola tekstowe i listy rozwijane
    fb = LINE if IS_DARK else None
    field = rounded(480, 26, 6, RAISED, alpha=1.0 if IS_DARK else 0.85, border=fb)
    fhover = rounded(480, 26, 6, RAISED, border=shade(LINE, 0.25) if IS_DARK else None)
    ffocus = rounded(480, 26, 6, RAISED if IS_DARK else "#dcdce2", border=ACCENT)
    style.element_create("Field.pro", "image", field, ("focus", ffocus), ("hover", fhover),
                         border=7, padding=0, width=16, height=26, sticky="nsew")
    style.layout("TEntry", [("Field.pro", {"sticky": "nswe", "children": [
        ("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TEntry", padding=(10, 5), foreground=TEXT, insertcolor=TEXT,
                    fieldbackground=RAISED)
    style.element_create("Combo.pro", "image", field, ("hover", fhover), border=7, padding=0,
                         width=16, height=26, sticky="nsew")
    style.layout("TCombobox", [("Combo.pro", {"sticky": "nswe", "children": [
        ("Combobox.downarrow", {"side": "right", "sticky": "ns"}),
        ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [
            ("Combobox.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TCombobox", padding=(10, 4, 4, 4), arrowcolor=MUTED, arrowsize=10,
                    background=RAISED, bordercolor=RAISED, lightcolor=RAISED, darkcolor=RAISED,
                    fieldbackground=RAISED, foreground=TEXT, insertcolor=TEXT)
    style.map("TCombobox", fieldbackground=[("readonly", RAISED)],
              selectbackground=[("readonly", "focus", RAISED), ("readonly", RAISED),
                                ("focus", mix(RAISED, ACCENT, 0.5))],
              selectforeground=[("readonly", "focus", TEXT), ("readonly", TEXT)],
              foreground=[("disabled", MUTED), ("readonly", TEXT)],
              background=[("active", RAISED), ("pressed", RAISED)],
              bordercolor=[("focus", RAISED)], lightcolor=[("focus", RAISED)],
              darkcolor=[("focus", RAISED)], arrowcolor=[("disabled", AXIS), ("active", TEXT)])

    # zakladki: tekst + akcentowy pasek pod wybrana (jak w narzedziach telemetrycznych)
    tab_on = _underline(200, 32, ACCENT)
    tab_hover = _underline(200, 32, MUTED, alpha=0.5)
    tab_off = _underline(200, 32, LINE, alpha=1.0, thick=1)
    style.element_create("Tab.pro", "image", tab_off, ("selected", tab_on),
                         ("active", tab_hover), border=(4, 4, 4, 3), padding=0, width=16,
                         height=32, sticky="nsew")
    style.layout("TNotebook.Tab", [("Tab.pro", {"sticky": "nswe", "children": [
        ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
            ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 8),
                    bordercolor=BG, lightcolor=BG, darkcolor=BG)
    style.configure("TNotebook.Tab", padding=(14, 6, 14, 8), foreground=MUTED, font=semi,
                    background=BG, borderwidth=0)
    style.map("TNotebook.Tab", foreground=[("selected", TEXT), ("active", TEXT)],
              expand=[("selected", (0, 0, 0, 0))], background=[("selected", BG)])

    # listy (Treeview)
    sel = mix(CARD, ACCENT, 0.28) if IS_DARK else "#dcebff"
    style.configure("Treeview", rowheight=28, font=base, background=CARD, fieldbackground=CARD,
                    foreground=TEXT, borderwidth=0, relief="flat")
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure("Treeview.Heading", font=(HEAD, 9), background=CARD,
                    foreground=MUTED, relief="flat", borderwidth=0, padding=(6, 6),
                    lightcolor=CARD, darkcolor=CARD, bordercolor=LINE)
    style.map("Treeview.Heading", background=[("active", HOVER if IS_DARK else "#f5f5f8")],
              foreground=[("active", TEXT)])
    style.map("Treeview", background=[("selected", sel)], foreground=[("selected", TEXT)])
    style.configure("Treeview.Item", indicatorsize=10, foreground=TEXT)
    style.configure("Item", foreground=MUTED)

    # cienkie paski przewijania z zaokraglonym suwakiem
    tc, tca = (HOVER, shade(HOVER, 0.25)) if IS_DARK else ("#c7c7cc", "#aeaeb2")
    thumb = rounded(10, 400, 4, tc, pad=2)
    thumb_a = rounded(10, 400, 4, tca, pad=2)
    style.element_create("VThumb.pro", "image", thumb, ("active", thumb_a), ("pressed", thumb_a),
                         border=5, width=10, height=30, sticky="nsew")
    style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("VThumb.pro", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Vertical.TScrollbar", troughcolor=CARD, background=CARD, bordercolor=CARD,
                    lightcolor=CARD, darkcolor=CARD, arrowsize=10, width=10)
    hthumb = rounded(400, 10, 4, tc, pad=2)
    hthumb_a = rounded(400, 10, 4, tca, pad=2)
    style.element_create("HThumb.pro", "image", hthumb, ("active", hthumb_a), border=5, width=30,
                         height=10, sticky="nsew")
    style.layout("Horizontal.TScrollbar", [("Horizontal.Scrollbar.trough", {"sticky": "ew", "children": [
        ("HThumb.pro", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Horizontal.TScrollbar", troughcolor=CARD, bordercolor=CARD,
                    lightcolor=CARD, darkcolor=CARD)

    style.configure("TProgressbar", background=ACCENT, troughcolor=RAISED, bordercolor=RAISED,
                    lightcolor=ACCENT, darkcolor=ACCENT, thickness=4)
    style.configure("TPanedwindow", background=BG)
    style.configure("Sash", sashthickness=10, gripcount=0, background=BG,
                    lightcolor=BG, darkcolor=BG, bordercolor=BG)

    # "pigulki" statusu w naglowku
    for name, col in (("Ok", GREEN), ("Rec", RED), ("Warn", ORANGE)):
        img = rounded(240, 22, 4, mix(BG, col, 0.16) if IS_DARK else shade(col, 0.82),
                      border=mix(BG, col, 0.45) if IS_DARK else None)
        style.element_create(f"Pill{name}.pro", "image", img, border=5, padding=0, width=12,
                             height=22, sticky="nsew")
        style.layout(f"Pill{name}.TLabel", [(f"Pill{name}.pro", {"sticky": "nswe", "children": [
            ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})]})])
        fg = col if IS_DARK else (shade(col, -0.35) if name != "Rec" else "#d70015")
        style.configure(f"Pill{name}.TLabel", foreground=fg, font=(HEAD, 9, "bold"),
                        padding=(10, 3), background=BG)
    return style


def _dark_titlebar(win):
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

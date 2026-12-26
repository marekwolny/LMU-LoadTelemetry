"""Polski interfejs: tlumaczenie tekstow w chwili, gdy trafiaja do okna.

W kodzie wszystkie teksty zostaja angielskie (takze wartosci list i zapisane ustawienia). install()
podpina sie pod tkinter i podmienia to, co widac: podpisy, przyciski, naglowki i wiersze tabel, napisy
na wykresach, menu i okna komunikatow. Tekst bez tlumaczenia zostaje po angielsku.

Zapis w slowniku (PL):
    {}      dowolny fragment (sam tez jest tlumaczony), {#} liczba, (s) koncowka liczby mnogiej
    {1}     fragment nr 1 w innym miejscu zdania; {} w tlumaczeniu = kolejne fragmenty
    {1|okrążenie|okrążenia|okrążeń}  odmiana wedlug liczby z fragmentu nr 1
"""

from __future__ import annotations

import re
import tkinter as tk
import tkinter.font as tkfont
from functools import lru_cache
from tkinter import ttk

from lmu_i18n_pl import PL
from lmu_theme import saved

LANG = saved("lang", "en", ("en", "pl"))

NUM = r"[-+−±]?\d[\d.,:]*"
_EDGE = re.compile(r"^([\s•→★⚠✓✕●■◀▶❚⟳⛶↔⇄·—,;]*)(.*?)([\s▾▴:.…,;·]*)$", re.S)
_SPLITS = [re.compile(rx) for rx in (r"(\n+)", r"(\s{2,}[·⇄]?\s*)", r"(\s+·\s+)", r"((?<=[.!]) (?=[A-Z★]))", r"(\s—\s)")]
_TOKEN = re.compile(r"(\{\}|\{#\}|\(s\))")
_SLOT = re.compile(r"\{(\d*)((?:\|[^{}|]*){3})?\}")


def _core(s):
    return _EDGE.match(s).group(2)


def _compile():
    exact, patterns = {}, []
    for en, pl in PL.items():
        en, pl = _core(en), pl.strip()
        if not _TOKEN.search(en):
            exact[en] = pl
            continue
        parts = _TOKEN.split(en)
        rx = "".join("(.+?)" if p == "{}" else f"({NUM})" if p == "{#}" else "s?" if p == "(s)"
                     else re.escape(p) for p in parts)
        fixed = [p for p in parts if not _TOKEN.fullmatch(p)]
        patterns.append((-sum(map(len, fixed)), max(fixed, key=len), rx, pl))
    return exact, sorted(patterns, key=lambda p: p[0])      # najpierw najdokladniejsze


EXACT, PATTERNS = _compile()
_regex = lru_cache(maxsize=None)(lambda rx: re.compile(rx, re.S))      # kompilowane dopiero, gdy potrzebne


def _form(n, forms):
    """1 okrazenie, 2-4 okrazenia, 5 okrazen; ulamek jak 2-4 ("1,5 okrazenia")."""
    try:
        v = abs(float(n.replace(",", ".").replace("−", "-")))
    except ValueError:
        return forms[2]
    if v == 1:
        return forms[0]
    if v != int(v) or (v % 10 in (2, 3, 4) and v % 100 not in (12, 13, 14)):
        return forms[1]
    return forms[2]


def _fill(pl, groups):
    count = iter(range(len(groups)))

    def slot(m):
        k = int(m[1]) - 1 if m[1] else next(count)
        return _form(groups[k], m[2][1:].split("|")) if m[2] else polish(groups[k])
    return _SLOT.sub(slot, pl)


def _join(lead, pl, trail):
    return lead + pl + (trail[1:] if pl.endswith(".") and trail.startswith(".") else trail)   # "okr." + "."


def tr(s: str) -> str:
    """Tekst z interfejsu w wybranym jezyku; bez tlumaczenia zostaje angielski."""
    return polish(s) if LANG == "pl" else s


@lru_cache(maxsize=20000)
def polish(s: str) -> str:
    if not re.search(r"[A-Za-z]", s):
        return s
    lead, core, trail = _EDGE.match(s).groups()
    if core in EXACT:
        return _join(lead, EXACT[core], trail)
    for _, word, rx, pl in PATTERNS:
        if word in core:
            m = _regex(rx).fullmatch(core)
            if m:
                return _join(lead, _fill(pl, m.groups()), trail)
    for rx in _SPLITS:                      # opis sklejony z kawalkow: kazdy osobno
        parts = rx.split(core)
        if len(parts) > 1:
            return lead + "".join(p if i % 2 else polish(p) for i, p in enumerate(parts)) + trail
    return s


# ------------------------------------------------------------------ podpiecie pod tkinter
_TEXT_KEYS = ("text", "label", "title", "message", "detail")


def install():
    """Od tej chwili kazdy tekst trafiajacy do okna jest tlumaczony (jesli wybrano polski)."""
    if LANG != "pl" or getattr(tk.Misc, "_i18n", False):
        return
    tk.Misc._i18n = True
    options, set_title = tk.Misc._options, tk.Wm.wm_title
    tree_insert, tree_item, tree_heading, tree_set, tree_column = (
        ttk.Treeview.insert, ttk.Treeview.item, ttk.Treeview.heading, ttk.Treeview.set, ttk.Treeview.column)
    text_insert, combo_init = tk.Text.insert, ttk.Combobox.__init__

    def _options(self, cnf, kw=None):
        cnf = dict(tk._cnfmerge((cnf, kw) if kw else cnf) or {})
        for k in _TEXT_KEYS:
            if isinstance(cnf.get(k), str):
                cnf[k] = tr(cnf[k])
        shown = self.__dict__.get("_i18n_shown")
        if shown is not None and isinstance(cnf.get("values"), (list, tuple)):
            shown.clear()
            shown.update((tr(str(v)), str(v)) for v in cnf["values"])
            cnf["values"] = list(shown)
        return options(self, cnf)

    def cells(kw):
        if isinstance(kw.get("text"), str):
            kw["text"] = tr(kw["text"])
        if isinstance(kw.get("values"), (list, tuple)):
            kw["values"] = tuple(tr(v) if isinstance(v, str) else v for v in kw["values"])
        return kw

    def _column(self, column, option=None, **kw):
        """Polskie naglowki bywaja dluzsze: kolumna nie bywa wezsza od swojego naglowka."""
        if isinstance(kw.get("width"), int) and column != "#0":
            font = tkfont.Font(self, ttk.Style(self).lookup("Treeview.Heading", "font"))
            kw["width"] = max(kw["width"], font.measure(tree_heading(self, column, "text")) + 16)
        return tree_column(self, column, option, **kw)

    def _set(self, item, column=None, value=None):
        return tree_set(self, item, column, tr(value) if isinstance(value, str) else value)

    def _insert(self, index, chars, *args):
        # raport dla AI jest wstawiany od "1.0" i zostaje w oryginale
        return text_insert(self, index, tr(chars) if index == "end" else chars, *args)

    def _combo(self, master=None, **kw):
        """Lista tylko do wyboru pokazuje polskie nazwy, a jej zmienna w programie trzyma angielskie."""
        var = kw.get("textvariable")
        if str(kw.get("state")) == "readonly" and isinstance(var, tk.Variable):
            shown = self._i18n_shown = {}
            face = self._i18n_face = tk.StringVar(master, tr(var.get()))
            kw["textvariable"] = face
            if kw.get("values"):
                kw["width"] = max(int(kw.get("width", 20)), max(len(tr(str(v))) for v in kw["values"]) + 1)

            def to_face(*_):
                if face.get() != tr(var.get()):
                    face.set(tr(var.get()))

            def to_var(*_):
                v = shown.get(face.get(), face.get())
                if face.get() != tr(var.get()):
                    var.set(v)
            var.trace_add("write", to_face)
            face.trace_add("write", to_var)
        combo_init(self, master, **kw)

    tk.Misc._options = _options
    tk.Wm.wm_title = tk.Wm.title = lambda self, string=None: set_title(self, tr(string) if string else string)
    ttk.Treeview.insert = lambda self, parent, index, iid=None, **kw: tree_insert(self, parent, index, iid, **cells(kw))
    ttk.Treeview.item = lambda self, item, option=None, **kw: tree_item(self, item, option, **cells(kw))
    ttk.Treeview.heading = lambda self, column, option=None, **kw: tree_heading(self, column, option, **cells(kw))
    ttk.Treeview.set = _set
    ttk.Treeview.column = _column
    tk.Text.insert = _insert
    ttk.Combobox.__init__ = _combo

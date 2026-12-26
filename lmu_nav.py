"""Nawigacja podgladu: 5 grup, a obok ekrany wybranej grupy (zamiast 10 zakladek w rzedzie).

Strony nadal trzyma ttk.Notebook (jego wlasny pasek zakladek jest ukryty), wiec numery stron
i vnb.select(i) w reszcie programu dzialaja bez zmian.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import lmu_theme

GROUPS = (("Results", ("Results", "Progress", "Classes & cars")),
          ("Driving", ("Charts & map", "Braking zones", "Training plan", "AI brief")),
          ("Car", ("Setup", "Setup engineer", "Handling", "Fuel")),
          ("Laps", ("Laps & tyres",)),
          ("Race", ("Race plan", "Pit stops", "Fuel saving")))
RENAMED = {"Results": "Ranking"}        # w grupie "Results" ekran nazywa sie inaczej niz grupa


class NavBar(ttk.Frame):
    def __init__(self, master, nb, laps):
        super().__init__(master)
        self.nb, self.laps = nb, laps       # laps: LapsTab - jego widoki sa ekranami grupy "Laps"
        pages = {nb.tab(t, "text").strip(): t for t in nb.tabs()}
        self.groups = {g: [(RENAMED.get(n, n), pages.pop(n)) for n in names if n in pages] for g, names in GROUPS}
        self.groups["Driving"] += pages.items()         # strona dodana gdzie indziej nie moze zniknac
        self.groups = {g: items for g, items in self.groups.items() if items}
        self.last = {g: items[0][1] for g, items in self.groups.items()}
        self.group, self.page = tk.StringVar(self), tk.StringVar(self)
        for g in self.groups:
            ttk.Radiobutton(self, text=g, value=g, variable=self.group, style="Group.TRadiobutton",
                            command=lambda g=g: nb.select(self._target(g))).pack(side="left")
        tk.Frame(self, background=lmu_theme.LINE, width=2, height=18).pack(side="left", padx=8)
        self.buttons = {}
        for g, items in self.groups.items():
            self.buttons[g] = [ttk.Radiobutton(self, text=text, value=page, variable=self.page,
                                               style="Page.TRadiobutton", command=lambda p=page: nb.select(p))
                               for text, page in items if page != str(laps.frame)]
        laps.view_buttons = self.buttons["Laps"] = [
            ttk.Radiobutton(self, text=v[0].upper() + v[1:], value=v, variable=laps.view,
                            style="Page.TRadiobutton", command=laps._changed) for v in laps.views]
        for b in sum(self.buttons.values(), []):
            b.pack(side="left")
        lmu_theme.flow(self, gap=2)
        nb.configure(style="Full.TNotebook")
        nb.bind("<<NotebookTabChanged>>", lambda e: self.sync(), add="+")
        self.sync()

    def _shown(self, page):
        """Czesc stron jest tylko dla niektorych wierszy listy (Progress: tylko klasa na torze)."""
        return str(self.nb.tab(page, "state")) != "hidden"

    def _target(self, g):
        """Ostatnio otwarty ekran grupy, a gdy jest teraz ukryty - pierwszy widoczny."""
        if self._shown(self.last[g]):
            return self.last[g]
        return next((p for _, p in self.groups[g] if self._shown(p)), self.last[g])

    def sync(self):
        """Pokazuje przyciski grupy, do ktorej nalezy otwarta strona (takze po vnb.select z kodu)."""
        page = self.nb.select()
        g = next((g for g, items in self.groups.items() if page in (p for _, p in items)), None)
        if g is None:
            return
        self.last[g] = page
        self.page.set(page)
        self.group.set(g)
        for name, bs in self.buttons.items():
            for b in bs:
                if name == g and (name == "Laps" or self._shown(b.cget("value"))):
                    b.pack(side="left")
                else:
                    b.pack_forget()

"""Tests of the layout helpers; skipped when there is no display.

Run:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    import tkinter as tk
    from tkinter import ttk

    import lmu_theme
    tk.Tk().destroy()
    REASON = ""
except Exception as e:
    REASON = f"no display: {e}"


@unittest.skipIf(REASON, REASON)
class Flow(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        lmu_theme.apply(self.root, "Segoe UI")
        bar = ttk.Frame(self.root)
        bar.pack(fill="x")
        self.a, self.label, self.b, self.c = (ttk.Button(bar, text="First button"), ttk.Label(bar, text="Field:"),
                                              ttk.Combobox(bar, width=20), ttk.Button(bar, text="On the right"))
        for w in (self.a, self.label, self.b):
            w.pack(side="left")
        self.c.pack(side="right")
        lmu_theme.flow(bar)
        self.bar = bar

    def show(self, width):
        self.root.geometry(f"{width}x300")
        for _ in range(5):
            self.root.update()

    def test_wide_window_keeps_one_row(self):
        self.show(900)
        self.assertLess(self.bar.winfo_height(), 45)
        self.assertGreater(self.c.winfo_rootx() + self.c.winfo_width() - self.root.winfo_rootx(), 890)

    def test_narrow_window_wraps_and_nothing_is_cut(self):
        self.show(260)
        edge = self.root.winfo_rootx() + 260
        for w in (self.a, self.label, self.b, self.c):
            self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), edge)
            self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth())
        self.assertGreater(self.label.winfo_rooty(), self.a.winfo_rooty() + 15)      # the caption moved ...
        self.assertLess(abs(self.label.winfo_rooty() - self.b.winfo_rooty()), 15)    # ... with its field

    def test_hidden_button_can_come_back(self):
        self.show(900)
        self.a.pack_forget()
        self.show(900)
        self.assertFalse(self.a.winfo_ismapped())
        self.a.pack(side="left", before=self.label)
        self.show(900)
        self.assertTrue(self.a.winfo_ismapped())
        self.assertLess(self.a.winfo_rootx(), self.label.winfo_rootx())


if __name__ == "__main__":
    unittest.main()

"""Polski interfejs i motyw: kompletnosc slownika, odmiana, listy z angielska wartoscia w srodku."""

import ast
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import lmu_i18n as I
from lmu_i18n_pl import PL

ROOT = Path(__file__).resolve().parent.parent
UI = ("lmu_app.py", "lmu_view.py", "lmu_laps_ui.py", "lmu_replay.py", "lmu_nav.py", "lmu_update_ui.py",
      "lmu_strategy_ui.py", "lmu_vr_ui.py", "lmu_briefing_ui.py", "vr_panel.py", "copilot_ui.py", "brakeassist_ui.py", "corner_view.py", "lmu_stats_ui.py",
      "setup_engineer_ui.py", "progress_ui.py", "lmu_chart.py")
SAME = {"LMU Telemetry", "TinyPedal", "MoTeC", "Setup", "Folder", "Ranking", "English", "Polski", "All", "HB", "vs",
        "Markdown", "JSON", "Stop", "■  Stop", "rpm", "ABS", "migr", "LMU TELEMETRY", "■  STOP", "STOP"}
# tu liczba 7 wstawiona zamiast pola nie pasuje do wzoru, a prawdziwy tekst tak (sprawdzany nizej)
INSERTED = {"Track analysis 7 (7)…", "Fuel 77  ·  for 7 laps", "stint 7: start 7 L", "  Laps & tyres  ",
            "7, 77.  Blue = not analyzed.  Track row = analysis across all sessions."}


def template(node):
    """Tekst z kodu; {pola} f-stringa zastapione liczba."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "7" for v in node.values)
    return None


def shown(path):
    """Wszystkie stale text= / label= oraz teksty okien komunikatow i paska stanu."""
    out = []
    for n in ast.walk(ast.parse((ROOT / path).read_text(encoding="utf-8"))):
        if not isinstance(n, ast.Call):
            continue
        args = [k.value for k in n.keywords if k.arg in ("text", "label")]
        name = getattr(n.func, "attr", "")
        if name in ("showinfo", "showerror", "askyesno", "set_status", "_show_empty", "_set_busy"):
            args += n.args
        if path == "vr_panel.py" and name in ("label", "cell"):         # podpisy na panelach
            args += n.args[2:3] if name == "label" else n.args[3:4]
        for a in args:
            t = template(a)
            if t and re.search(r"[A-Za-z]{3}", t):
                out.append((n.lineno, t))
    return out


class Polish(unittest.TestCase):
    def test_every_label_in_the_code_has_a_translation(self):
        missing = [f"{f}:{line} {t!r}" for f in UI for line, t in shown(f)
                   if I.polish(t) == t and t not in INSERTED and not {x.strip(" :.…★●✕") for x in re.split(r"[:·]", t) if x.strip()} <= SAME]
        self.assertEqual(missing, [])

    def test_plural_forms(self):
        for n, word in (("1", "nagranie"), ("3", "nagrania"), ("5", "nagrań"), ("12", "nagrań"), ("22", "nagrania")):
            self.assertEqual(I.polish(f"{n} recordings"), f"{n} {word}")

    def test_glued_sentences_and_fragments(self):
        self.assertEqual(I.polish("  Conditions: track 20–24°C, air 18°C, wet track up to 30%, rain up to 5%."),
                         "  Warunki: tor 20–24°C, powietrze 18°C, mokry tor do 30%, deszcz do 5%.")
        self.assertEqual(I.polish("Track analysis Spa (3 recordings)…"), "Analiza toru Spa (3 nagrania)…")
        self.assertEqual(I.polish("3 recordings, 1 track.  Blue = not analyzed.  Track row = analysis across all "
                                  "sessions."),
                         "3 nagrania, 1 tor.  Niebieskie = bez analizy.  Wiersz toru = analiza ze wszystkich sesji.")
        self.assertEqual(I.polish("race 24.12 18:30"), "wyścig 24.12 18:30")
        self.assertEqual(I.polish("you brake 12 m earlier than Jan K."), "hamujesz 12 m wcześniej niż Jan K.")
        self.assertEqual(I.polish("Fuel 3.2 L  ·  for 1.4 laps"), "Paliwo 3.2 L  ·  na 1.4 okr.")

    def test_unknown_text_and_names_stay(self):
        for s in ("Jan Kowalski", "Spa-Francorchamps", "1:47.443", "", "→"):
            self.assertEqual(I.polish(s), s)

    def test_slots_match(self):
        for en, pl in PL.items():
            n = len(re.findall(r"\{#?\}", en))
            used = {int(k) for k in re.findall(r"\{(\d+)", pl)} or set(range(1, len(re.findall(r"\{\}", pl)) + 1))
            self.assertEqual(used, set(range(1, n + 1)), en)


GUI = r"""
import sys, json
import tkinter as tk
from tkinter import ttk
import lmu_theme, lmu_i18n, lmu_view
assert lmu_theme.IS_DARK and lmu_view.C_CARD == lmu_theme.CARD != "#ffffff"
root = tk.Tk(); lmu_i18n.install(); lmu_theme.apply(root, "Arial")
var = tk.StringVar(value="my class")
cb = ttk.Combobox(root, textvariable=var, values=["my class", "all classes"], state="readonly")
seen = [cb.get(), cb["values"]]
cb.set("wszystkie klasy"); seen.append(var.get())
var.set("my class"); seen.append(cb.get())
cb["values"] = ["(none)", "quali 24.12 10:00"]; cb.current(1); seen.append(var.get())
tree = ttk.Treeview(root, columns=("a",)); tree.heading("a", text="Driver")
row = tree.insert("", "end", text="race", values=("in lap",))
seen += [tree.heading("a", "text"), tree.item(row, "text"), tree.set(row, "a"), ttk.Label(root, text="Ready.")["text"]]
root.destroy()
print(json.dumps([str(s) if not isinstance(s, tuple) else list(s) for s in seen]))
"""


class Window(unittest.TestCase):
    def test_dark_polish_window(self):
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception:
            self.skipTest("no display")
        with tempfile.TemporaryDirectory() as d:
            for f in ROOT.glob("lmu_*.py"):
                Path(d, f.name).write_bytes(f.read_bytes())
            Path(d, "lmu_app_settings.json").write_text('{"theme": "dark", "lang": "pl"}', encoding="utf-8")
            p = subprocess.run([sys.executable, "-c", GUI], cwd=d, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), [
            "moja klasa", ["moja klasa", "wszystkie klasy"], "all classes", "moja klasa", "quali 24.12 10:00",
            "Kierowca", "wyścig", "zjazdowe", "Gotowe."])


if __name__ == "__main__":
    unittest.main()

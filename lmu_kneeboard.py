"""Ustawia OpenKneeboard tak, zeby w goglach pokazywal panele tej aplikacji zamiast okien TinyPedala.

OpenKneeboard trzyma karty (Tabs.json) i widoki w goglach (Views.json) w folderze profilu i zapisuje je,
gdy dziala, wiec zmieniamy je tylko wtedy, gdy jest zamkniety. Przed pierwsza zmiana powstaje kopia obu
plikow; restore() do niej wraca.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import vr_panel

FILES = ("Tabs.json", "Views.json")
BACKUP = ".przed-lmu"
MAX_VIEWS = 16              # Config::MaxViewCount w OpenKneeboard
# stale identyfikatory: ponowne ustawienie nie tworzy drugiego kompletu
TAB = {k: "{5b0d6a10-3c41-4a52-9d7e-1f6c0a7e10%02x}" % i for i, k in enumerate(vr_panel.TITLES)}
VIEW = {k: "{5b0d6a10-3c41-4a52-9d7e-1f6c0a7e20%02x}" % i for i, k in enumerate(vr_panel.TITLES)}
# szerokosc [m], X, EyeY, pochylenie: pod linia wzroku licznik, po bokach opony i auto, nad nia delta
PLACE = {"dash": (0.25, -0.04, -0.15, 0.0), "delta": (0.20, 0.0, 0.29, -0.21),
         "tyres": (0.11, 0.155, -0.15, 0.0), "car": (0.11, -0.235, -0.15, 0.0)}


def settings_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "OpenKneeboard" / "Settings"


def profile_dir(root: Path) -> Path:
    """Folder czynnego profilu."""
    d = json.loads((root / "Profiles.json").read_text(encoding="utf-8"))
    return root / "Profiles" / (d.get("ActiveProfile") or d["DefaultProfile"]).strip("{}")


def running() -> bool:
    if os.name != "nt":
        return False
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OpenKneeboardApp.exe", "/NH"], capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return b"openkneeboardapp" in out.lower()


def switched(root: Path) -> bool:
    try:
        return any((profile_dir(root) / f"{f}{BACKUP}").is_file() for f in FILES)
    except (OSError, ValueError, KeyError):
        return False


def _tab(key):
    return {"ID": TAB[key], "Title": vr_panel.TITLES[key], "Type": "WindowCapture", "Settings": {
        "CaptureOptions": {"CaptureArea": "ClientArea"},
        # sam tytul: program i klasa okna sa inne ze zrodel i w wersji zainstalowanej
        "Spec": {"MatchExecutable": False, "MatchWindowClass": False, "MatchTitle": "Exact",
                 "Title": vr_panel.TITLES[key]}}}


def _view(key):
    width, x, y, rx = PLACE[key]
    w, h = vr_panel.SIZES[key]
    return {"DefaultTabID": TAB[key], "Guid": VIEW[key], "Name": vr_panel.TITLES[key], "VR": {
        "Enabled": True, "Type": "Independent", "Config": {
            "DisplayArea": "ContentOnly", "EnableGazeZoom": False, "Opacity": {"Normal": 0.9},
            "MaximumPhysicalSize": {"Width": width, "Height": round(width * h / w, 4)},
            "Pose": {"X": x, "EyeY": y, "Z": -0.85, "RX": rx, "RY": 0.0}}}}


def _title(tab) -> str:
    """Tytul okna przechwytywanego przez karte."""
    if tab.get("Type") != "WindowCapture":
        return ""
    return str(((tab.get("Settings") or {}).get("Spec") or {}).get("Title", ""))


def plan(tabs: list, views: dict, keys) -> tuple[list, dict]:
    """Nowe karty i widoki. Widoki TinyPedala zostaja, ale wylaczone. Panele juz dodane (tu albo recznie
    w OpenKneeboard) zostaja takie, jakie sa."""
    guid = lambda x: str(x or "").lower()
    old = {guid(t["ID"]) for t in tabs if _title(t).startswith("TinyPedal")}
    have = {_title(t): guid(t["ID"]) for t in tabs}
    tabs = tabs + [_tab(k) for k in keys if vr_panel.TITLES[k] not in have]
    out = []
    for v in views.get("Views") or []:
        if guid(v.get("DefaultTabID")) in old and v.get("VR"):
            v = dict(v, VR=dict(v["VR"], Enabled=False))
        out.append(v)
    shown = {guid(v.get("DefaultTabID")) for v in out}
    for k in keys:
        tab = have.get(vr_panel.TITLES[k], TAB[k])
        if tab not in shown:
            out.append(dict(_view(k), DefaultTabID=tab))
    if len(out) > MAX_VIEWS:
        raise ValueError(f"OpenKneeboard can show {MAX_VIEWS} views at most. Remove some of them there first.")
    return tabs, dict(views, Views=out)


def _check(root: Path) -> Path:
    if not (root / "Profiles.json").is_file():
        raise ValueError("OpenKneeboard settings not found. Install it and start it once.")
    if running():
        raise ValueError("Close OpenKneeboard first, it overwrites its settings while running.")
    return profile_dir(root)


def _save(path: Path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def switch(root: Path, keys):
    folder = _check(root)
    tabs, views = (json.loads((folder / f).read_text(encoding="utf-8")) for f in FILES)
    new = plan(tabs, views, keys)
    for f in FILES:
        if not (folder / f"{f}{BACKUP}").exists():
            shutil.copy2(folder / f, folder / f"{f}{BACKUP}")
    for f, data in zip(FILES, new):
        _save(folder / f, data)


def restore(root: Path):
    folder = _check(root)
    for f in FILES:
        if (folder / f"{f}{BACKUP}").is_file():
            os.replace(folder / f"{f}{BACKUP}", folder / f)

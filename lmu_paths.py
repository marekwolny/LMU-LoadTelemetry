"""Gdzie lezy program, a gdzie dane uzytkownika.

  * uruchomienie ze zrodel: jedno i drugie w folderze z plikami .py (tak jak dotad),
  * aplikacja zainstalowana: program w %LOCALAPPDATA%/Programs (podmieniany przy aktualizacji), a dane
    w %LOCALAPPDATA%/LMU LoadTelemetry albo w folderze wskazanym w data_folder.txt. Aktualizacja
    nigdy nie dotyka folderu danych.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
CODE = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent
HOME = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LMU LoadTelemetry"
POINTER = HOME / "data_folder.txt"


def chosen() -> Path | None:
    """Folder danych wybrany przez uzytkownika (None = jeszcze nie pytalismy)."""
    try:
        text = POINTER.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return Path(text) if text else None


def choose(folder: Path):
    HOME.mkdir(parents=True, exist_ok=True)
    POINTER.write_text(str(folder), encoding="utf-8")


def as_data_folder(picked: str | Path) -> Path:
    """Wskazano sam podfolder records: dane to folder nad nim."""
    p = Path(picked)
    return p.parent if p.name.lower() == "records" else p


def data_dir() -> Path:
    if not FROZEN:
        return CODE
    folder = chosen()
    if folder and folder.is_dir():
        return folder
    HOME.mkdir(parents=True, exist_ok=True)     # np. odlaczony dysk: nagrania ida do folderu domyslnego
    return HOME


DATA = data_dir()

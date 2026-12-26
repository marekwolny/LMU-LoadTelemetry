"""Start zainstalowanej aplikacji (LMU LoadTelemetry.exe).

Program uruchamia sam siebie takze do pracy w tle: tak jak `python -u record.py --out ...` ze zrodel,
tak tutaj `LMU LoadTelemetry.exe -u record.py --out ...` wykonuje wbudowany modul record.
"""

from __future__ import annotations

import multiprocessing
import os
import runpy
import sys
from pathlib import Path

import lmu_paths

APP_MUTEX = "LMULoadTelemetry"              # te same nazwy sa w packaging/installer.iss
SETUP_MUTEX = "LMULoadTelemetrySetup"
RELAUNCH = lmu_paths.HOME / "updates" / "relaunch"
_held = []


def _hold_mutex():
    """Instalator czeka, az zniknie ostatni proces z ta blokada (takze trwajace nagrywanie)."""
    if os.name == "nt":
        import ctypes
        _held.append(ctypes.windll.kernel32.CreateMutexW(None, False, APP_MUTEX))


def _setup_running() -> bool:
    if os.name != "nt":
        return False
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenMutexW.restype = ctypes.c_void_p
    h = k.OpenMutexW(0x00100000, False, SETUP_MUTEX)        # SYNCHRONIZE
    if h:
        k.CloseHandle(ctypes.c_void_p(h))
    return bool(h)


def _streams():
    """Okienkowy exe bez konsoli nie ma stdout; proces w tle pisze przez potok, od razu i w UTF-8."""
    for name in ("stdout", "stderr"):
        f = getattr(sys, name)
        if f is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
        else:
            f.reconfigure(encoding="utf-8", errors="replace", write_through=True)


def parse(args: list[str]) -> tuple[str, list[str]]:
    """Argumenty jak dla pythona -> (modul, jego argumenty); bez pliku .py startuje okno."""
    if args[:1] == ["-u"]:
        args = args[1:]
    if args and args[0].lower().endswith(".py"):
        return Path(args[0].replace("\\", "/")).stem, args[1:]
    return "lmu_app", args


def main():
    # proces liczacy z ProcessPoolExecutor to ten sam exe: bez tego otworzylby drugie okno
    multiprocessing.freeze_support()
    module, args = parse(sys.argv[1:])
    if module == "lmu_app":
        if "--updated" not in args and _setup_running():
            # trwa aktualizacja: nie blokujemy jej plikow, instalator otworzy okno po skonczeniu
            RELAUNCH.parent.mkdir(parents=True, exist_ok=True)
            RELAUNCH.touch()
            return
        RELAUNCH.unlink(missing_ok=True)
    _hold_mutex()
    _streams()
    sys.argv = [module + ".py", *args]
    runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()

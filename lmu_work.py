"""Liczenie w osobnych procesach: okno nie zacina sie, gdy w tle czytane sa duze nagrania.

Watek w tym samym procesie co okno dzieli z nim jeden procesor (GIL), wiec czytanie nagran zatrzymywalo
rysowanie na sekundy. Tutaj watek tylko czeka na wynik z procesu o obnizonym priorytecie:

    lmu_work.call("lmu_fuel", "cached", path, player, folder)

Najpierw liczone jest to, o co poproszono na koncu (czyli to, na co uzytkownik teraz patrzy).
"""

from __future__ import annotations

import importlib
import os
import pickle
import subprocess
import sys
import threading

import lmu_paths

WORKERS = 2 if (os.cpu_count() or 1) >= 4 else 1
FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0

_turn = threading.Condition()
_waiting: list = []         # prosby w kolejnosci zgloszenia
_free: list = []            # wolne procesy
_all: list = []             # wszystkie uruchomione
_busy = 0
_closed = False


class Stopped(RuntimeError):
    """Aplikacja sie zamyka."""


def _start():
    return subprocess.Popen([sys.executable, "-u", str(lmu_paths.CODE / "lmu_work.py")], cwd=str(lmu_paths.DATA),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=FLAGS)


def _here(module, name, args):
    return getattr(importlib.import_module(module), name)(*args)


def call(module: str, name: str, *args):
    """Wynik module.name(*args); wolac z watku w tle. Blad z procesu jest rzucany tutaj."""
    global _busy
    me = object()
    with _turn:
        _waiting.append(me)
        _turn.wait_for(lambda: _closed or (_busy < WORKERS and _waiting[-1] is me))
        _waiting.remove(me)
        if _closed:
            raise Stopped("closing")
        _busy += 1
        proc = _free.pop() if _free else None
        _turn.notify_all()
    try:
        if proc is None:
            try:
                proc = _start()
            except OSError:
                return _here(module, name, args)
            with _turn:
                _all.append(proc)
                if _closed:
                    proc.kill()
        try:
            pickle.dump((module, name, args), proc.stdin)
            proc.stdin.flush()
            ok, out = pickle.load(proc.stdout)
        except (OSError, EOFError, pickle.UnpicklingError):     # proces zniknal
            with _turn:
                if proc in _all:
                    _all.remove(proc)
            proc.kill()
            proc = None
            if _closed:
                raise Stopped("closing") from None
            return _here(module, name, args)
        if not ok:
            raise out
        return out
    finally:
        with _turn:
            _busy -= 1
            if proc is not None and proc in _all:
                _free.append(proc)
            _turn.notify_all()


def stop():
    """Zamyka procesy (takze te w trakcie liczenia: wyniki sa zapisywane na dysk dopiero, gdy sa gotowe)."""
    global _closed
    with _turn:
        _closed = True
        procs = list(_all)
        _all.clear()
        _free.clear()
        _turn.notify_all()
    for p in procs:
        p.kill()
    for p in procs:
        p.wait()


def main():
    jobs, results = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr             # print() z modulu nie moze trafic miedzy wyniki
    while True:
        try:
            module, name, args = pickle.load(jobs)
        except EOFError:                # aplikacja zamknieta
            return
        try:
            out = True, _here(module, name, args)
        except Exception as e:
            out = False, e
        try:
            data = pickle.dumps(out)
        except Exception:
            data = pickle.dumps((False, RuntimeError(f"{type(out[1]).__name__}: {out[1]}")))
        results.write(data)
        results.flush()


if __name__ == "__main__":
    main()

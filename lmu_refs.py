"""Najszybsze okrazenia: Twoje rekordy, historia i okrazenie, do ktorego liczy sie delta na zywo.

Folder best_laps w danych, jeden plik na tor i klase auta:
    ref      wczytane okrazenie odniesienia (null = Twoje najszybsze),
    own      Twoje najszybsze okrazenia z pelnym zapisem jazdy, od najszybszego,
    history  wszystkie Twoje ukonczone okrazenia (sam czas), od najnowszego.
Okrazenie: time, driver, vehicle, date, source, delta [[m, s]], telemetry [[m, gaz, hamulec, m/s, skret, bieg]].

    python lmu_refs.py --scan records        # rekordy ze wszystkich Twoich nagran
"""

from __future__ import annotations

import argparse
import bisect
import contextlib
import io
import json
import math
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import lmu_paths

FOLDER = lmu_paths.DATA / "best_laps"
KEEP_OWN = 10
KEEP_HISTORY = 500


def file_for(track: str, cls: str, folder: Path | None = None) -> Path:
    name = re.sub(r'[\\/:*?"<>|\0]', "", f"{track} - {cls}").strip()
    return Path(folder or FOLDER) / f"{name}.json"


def load(path: Path) -> dict | None:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("track") else None
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def _locked(path: Path):
    """Panel VR i okno aplikacji pisza do tych samych plikow."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(".lock")
    for _ in range(100):
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 10:     # zostal po przerwanym programie
                    lock.unlink(missing_ok=True)
            except OSError:
                pass
            time.sleep(0.05)
        except PermissionError:                     # Windows: plik wlasnie znika
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink(missing_ok=True)


def _save(path: Path, d: dict):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for n in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:                     # Windows: drugi proces akurat czyta
            if n == 19:
                raise
            time.sleep(0.05)


def change(track: str, cls: str, edit, folder: Path | None = None) -> dict:
    """Czyta plik toru i klasy, wykonuje edit(d) i zapisuje."""
    path = file_for(track, cls, folder)
    with _locked(path):
        d = load(path) or {"track": track, "cls": cls, "ref": None, "own": [], "history": []}
        edit(d)
        _save(path, d)
    return d


def same_lap(a, b) -> bool:
    return bool(a and b) and abs(a["time"] - b["time"]) < 5e-4 and a.get("driver") == b.get("driver")


def add_own(track: str, cls: str, lap: dict, folder: Path | None = None, history=True) -> dict:
    """Twoje nowe okrazenie. Szybsze niz wczytane odniesienie zastepuje je."""
    def edit(d):
        if history:
            d["history"].insert(0, {k: v for k, v in lap.items() if k not in ("delta", "telemetry")})
            del d["history"][KEEP_HISTORY:]
        if lap.get("delta") and not any(same_lap(lap, o) for o in d["own"]):
            d["own"] = sorted(d["own"] + [lap], key=lambda o: o["time"])[:KEEP_OWN]
        if d["ref"] and lap.get("delta") and lap["time"] < d["ref"]["time"]:
            d["ref"] = None
    return change(track, cls, edit, folder)


def add_history(track: str, cls: str, entry: dict, folder: Path | None = None) -> dict:
    return add_own(track, cls, {k: v for k, v in entry.items() if k not in ("delta", "telemetry")}, folder)


def set_ref(track: str, cls: str, lap: dict | None, folder: Path | None = None) -> dict:
    return change(track, cls, lambda d: d.update(ref=lap), folder)


def reference(d: dict | None) -> dict | None:
    """Okrazenie, do ktorego liczy sie delta."""
    return d and (d.get("ref") or (d["own"][0] if d.get("own") else None))


def everything(folder: Path | None = None) -> list[dict]:
    return [d for d in map(load, sorted(Path(folder or FOLDER).glob("*.json"))) if d]


# ------------------------------------------------------------------ odczyt okrazenia w danym miejscu toru
class Trace:
    """Czas i pedaly okrazenia odniesienia w dowolnym miejscu toru."""

    def __init__(self, delta, telemetry=(), time=None):
        self.d = [p[0] for p in delta]
        self.t = [p[1] for p in delta]
        self.td = [p[0] for p in telemetry]
        self.tel = telemetry
        self.time = time if time is not None else (self.t[-1] if self.t else None)

    def at(self, dist: float) -> float | None:
        if len(self.d) < 2 or dist > self.d[-1] + 50:
            return None
        i = min(max(bisect.bisect_right(self.d, dist), 1), len(self.d) - 1)
        d0, d1 = self.d[i - 1], self.d[i]
        f = min(max((dist - d0) / (d1 - d0), 0.0), 1.0) if d1 > d0 else 0.0
        return self.t[i - 1] + (self.t[i] - self.t[i - 1]) * f

    def inputs(self, dist: float):
        """(gaz, hamulec, m/s) albo None."""
        if not self.td:
            return None
        i = min(max(bisect.bisect_left(self.td, dist), 0), len(self.td) - 1)
        if abs(self.td[i] - dist) > 60:
            return None
        return self.tel[i][1], self.tel[i][2], self.tel[i][3]


# ------------------------------------------------------------------ pliki .tplap i TinyPedal
def _pairs(rows, width):
    """Sprawdzone wiersze liczb z rosnaca odlegloscia."""
    out = []
    for r in rows:
        v = [float(x) for x in r[:width]]
        if len(v) != width or not all(map(math.isfinite, v)):
            raise ValueError("bad row")
        if out and v[0] <= out[-1][0]:
            raise ValueError("distance goes back")
        out.append(v)
    return out


def read_tplap(path: Path) -> tuple[str, str, dict]:
    """(tor, klasa, okrazenie) z pliku TinyPedal Best Lap; ValueError, gdy plik jest zly."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if d.get("format") != "tinypedal-best-lap":
            raise ValueError("not a TinyPedal Best Lap file")
        lap = {"time": float(d["lap_time"]), "driver": str(d.get("driver_name") or ""),
               "vehicle": str(d.get("vehicle_name") or ""), "date": str(d.get("recorded_date") or ""),
               "source": "import", "delta": _pairs(d["delta_best"], 2),
               "telemetry": _pairs(d.get("telemetry") or [], 6)}
        track, cls = str(d["track_name"]), str(d["class_name"])
    except (KeyError, TypeError, AttributeError, OSError) as e:
        raise ValueError(f"cannot read the file: {e}") from e
    if not track or not 10 < lap["time"] < 3600 or len(lap["delta"]) < 10:
        raise ValueError("no complete lap in the file")
    return track, cls, lap


def write_tplap(path: Path, track: str, cls: str, lap: dict):
    Path(path).write_text(json.dumps({
        "format": "tinypedal-best-lap", "format_version": 1, "app_version": "LMU-LoadTelemetry",
        "combo_name": f"{track} - {cls}", "track_name": track, "class_name": cls, "lap_time": lap["time"],
        "recorded_date": lap.get("date", ""), "exported_date": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
        "driver_name": lap.get("driver", ""), "vehicle_name": lap.get("vehicle", ""),
        "delta_best": lap["delta"], "telemetry": lap.get("telemetry") or []}), encoding="utf-8")


def _csv(path: Path, width: int):
    rows = [line.split(",") for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return _pairs(rows, width)


def from_tinypedal(source: Path, driver: str, folder: Path | None = None) -> int:
    """Rekordy z folderu deltabest programu TinyPedal: "<tor> - <klasa>.csv" i ".telemetry"."""
    n = 0
    source = Path(source)
    if (source / "deltabest").is_dir():
        source = source / "deltabest"
    for p in sorted(source.glob("*.csv")):
        track, sep, cls = p.stem.rpartition(" - ")
        own = source / "personal_best" / p.name         # wczytane cudze okrazenie: rekord lezy tutaj
        p = own if own.exists() else p
        try:
            delta = _csv(p, 2)
        except (OSError, ValueError):
            continue
        if not sep or len(delta) < 10 or not 10 < delta[-1][1] < 3600:
            continue
        try:
            telemetry = _csv(p.with_suffix(".telemetry"), 6)
        except (OSError, ValueError):
            telemetry = []
        add_own(track, cls, {"time": delta[-1][1], "driver": driver, "vehicle": "", "source": "tinypedal",
                             "date": f"{datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%d %H:%M}",
                             "delta": delta, "telemetry": telemetry}, folder, history=False)
        n += 1
    return n


# ------------------------------------------------------------------ nagrania
def from_recording(path: Path, driver: str | None = None) -> tuple[str, str, dict] | None:
    """Najszybsze okrazenie kierowcy (domyslnie gracza) z nagrania."""
    import to_tinypedal
    with tempfile.TemporaryDirectory() as tmp:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = to_tinypedal.main([str(path), "--out", tmp] + (["--driver", driver] if driver else []))
        made = sorted(Path(tmp).glob("*.tplap"))
        if rc or not made:
            return None
        track, cls, lap = read_tplap(made[0])
        return track, cls, dict(lap, source="recording")


def scan(records: Path, cache: Path, log=print, folder: Path | None = None) -> int:
    """Rekordy gracza ze wszystkich nagran: z kazdego toru i klasy tylko najszybsza sesja."""
    import lmu_classes
    best = {}
    files = sorted(Path(records).glob("*.metadata.json"))
    for n, p in enumerate(files, 1):
        rec = p.with_name(p.name.replace(".metadata.json", ".csv.gz"))
        try:
            meta = json.loads(p.read_text(encoding="utf-8"))
            if n % 20 == 0:
                log(f"[LAPS] {n}/{len(files)}")
            if not rec.exists():
                continue
            rows = lmu_classes.best_laps(rec, cache)
        except (OSError, ValueError, EOFError):
            continue
        for e in rows:
            key = meta.get("track"), e["cls"]
            if e["player"] and all(key) and (key not in best or e["best"] < best[key][0]):
                best[key] = e["best"], rec, e["driver"]
    n = 0
    for (track, cls), (t, rec, driver) in sorted(best.items()):
        got = None
        with contextlib.suppress(ValueError, OSError, EOFError):
            got = from_recording(rec, driver)
        if got:
            add_own(got[0], got[1] or cls, got[2], folder, history=False)
            n += 1
        log(f"[LAPS] {track} | {cls} | {t:.3f}" + ("" if got else " | no complete lap in the recording"))
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Your fastest laps from recordings")
    ap.add_argument("--scan", default=str(lmu_paths.DATA / "records"))
    a = ap.parse_args(argv)
    n = scan(Path(a.scan), lmu_paths.DATA / "analysis" / "_best", log=lambda s: print(s, flush=True))
    print(f"[OK] {n} laps")
    return 0


if __name__ == "__main__":
    sys.exit(main())

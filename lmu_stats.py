"""Game statistics and disk usage for the Stats tab.

* races / personal bests from the game's result files (UserData/Log/Results/*.xml) - the same
  numbers as the "LMU — my races" dashboard: class position, start -> finish, gap of the best
  lap to the fastest in class, sectors, clean-lap average, incidents, penalties,
* where telemetry takes space: the app folder (records/, analysis/, caches) and the game
  folder (UserData/Telemetry/*.duckdb, results, replays),
* what can be removed because it is already analysed / imported, and removing it
  (to the Recycle Bin).

Parsing ~1600 result files takes a while the first time; per-file results are cached in
analysis/_stats_cache.json (keyed by file size and mtime).
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import statistics
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import lmu_paths
import lmu_gamerec
import lmu_results
import lmu_setup

BASE = lmu_paths.DATA
RECORDS = BASE / "records"
ANALYSIS = BASE / "analysis"
CACHE = ANALYSIS / "_stats_cache.json"
IMPORTED = ANALYSIS / "_imported.json"
CACHE_VERSION = 4
CLEAN_PCT = 1.07                      # clean lap: not lap 1, no pit, within 107 % of the best
BUSY_S = 15 * 60                      # a game file touched this recently may still be written

STATUS = {"Finished Normally": "Finished", "DNF": "DNF", "DQ": "DQ", "Disqualified": "DQ",
          "None": "DNF"}


# ====================================================================== result files
def _num(x, positive=True):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if (v > 0 or not positive) else None


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def base_name(n):
    return (n or "").split("#")[0].strip().lower()


def _laps(drv):
    out = []
    for lap in drv.findall("Lap"):
        out.append([_int(lap.get("num")) or 0, _num((lap.text or "").strip()),
                    _num(lap.get("s1")), _num(lap.get("s2")), _num(lap.get("s3")),
                    1 if lap.get("pit") == "1" else 0, _int(lap.get("p")),
                    _num(lap.get("topspeed"))])
    return out


def _best(laps, drv=None):
    b = _num(drv.findtext("BestLapTime")) if drv is not None else None
    t = [l[1] for l in laps if l[1]]
    return b or (min(t) if t else None)


def _clean(laps, best):
    if not best:
        return []
    return [l[1] for l in laps if l[1] and l[0] > 1 and not l[5] and l[1] <= best * CLEAN_PCT]


_PLAYER_RE = re.compile(r"<Name>([^<]*)</Name>(?:(?!</Driver>).)*?<isPlayer>1</isPlayer>", re.S)


def player_candidates(path: Path) -> list:
    """Names flagged isPlayer=1 - online that is every human driver, offline only you."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    return sorted({m.group(1).strip() for m in _PLAYER_RE.finditer(text)})


def who_am_i(cands_per_file) -> list:
    """Your name(s): flagged as player in most files (other humans only appear now and then)."""
    cnt = defaultdict(int)
    for cands in cands_per_file:
        for n in {base_name(c) for c in cands}:
            cnt[n] += 1
    if not cnt:
        return []
    top = max(cnt.values())
    return sorted(n for n, c in cnt.items() if c >= 0.5 * top)


def parse_file(path: Path, me=()) -> list:
    """One entry per session block in which the player drove; [] when none.
    me = your base names (who_am_i); used when several drivers are flagged as player."""
    root = ET.parse(path).getroot()
    rr = root.find("RaceResults")
    if rr is None:
        return []
    track = (rr.findtext("TrackVenue") or "").strip() or "?"
    course = (rr.findtext("TrackCourse") or "").strip()
    setting = (rr.findtext("Setting") or "").strip()
    mode = "Online" if setting.lower() == "multiplayer" else "Offline"
    me_set = set(me)
    out = []
    for node in rr:
        kind = lmu_results.SESSION_TAGS.get(node.tag)
        if not kind:
            continue
        ep = _int(node.findtext("DateTime")) or _int(rr.findtext("DateTime")) or 0
        drivers = node.findall("Driver")
        flagged = [d for d in drivers if (d.findtext("isPlayer") or "0") == "1"]
        me = next((d for d in flagged if base_name(d.findtext("Name")) in me_set), None)
        if me is None and len(flagged) == 1 and not me_set:
            me = flagged[0]
        if me is None:
            continue
        laps = _laps(me)
        if not laps:
            continue
        name = (me.findtext("Name") or "").strip()
        cls = (me.findtext("CarClass") or "").strip()
        best = _best(laps, me)
        bl = min((l for l in laps if l[1] and l[2] and l[3] and l[4]), key=lambda l: l[1],
                 default=None)
        smin = [min((l[k] for l in laps if l[k]), default=None) for k in (2, 3, 4)]
        e = {"file": path.name, "tag": node.tag, "kind": kind, "epoch": ep,
             "date": datetime.fromtimestamp(ep).strftime("%Y-%m-%d %H:%M:%S") if ep else "",
             "track": course or track, "venue": track, "mode": mode, "driver": name,
             "minutes": _int(node.findtext("Minutes")),
             "car": (me.findtext("VehName") or "").strip(), "model": (me.findtext("CarType") or "").strip(),
             "cls": cls, "best": best, "best_lap_s": bl[2:5] if bl else None, "best_s": smin,
             "laps": laps, "top_speed": max((l[7] for l in laps if l[7]), default=None)}
        e.update(_class_ref(drivers, cls, name))
        if kind == "race":
            e.update(_race(node, drivers, me, name, cls, laps, best))
        out.append(e)
    return out


def _class_ref(drivers, cls, name):
    """Najszybsi w Twojej klasie w tej sesji (kazdy rodzaj sesji, nie tylko wyscig)."""
    bests, cls_s = [], [None, None, None]
    for d in drivers:
        if (d.findtext("CarClass") or "").strip() != cls:
            continue
        dl = _laps(d)
        b = _best(dl, d)
        if b:
            bests.append((b, (d.findtext("Name") or "").strip()))
        for i, k in enumerate((2, 3, 4)):
            v = [l[k] for l in dl if l[k]]
            if v and (cls_s[i] is None or min(v) < cls_s[i]):
                cls_s[i] = min(v)
    bests.sort()
    return {"ref_best": bests[0][0] if bests else None,
            "ref_by": bests[0][1] if bests else "",
            "ref_n": len(bests), "ref_s": cls_s,
            "ref_rank": next((i for i, (b, n) in enumerate(bests, 1) if n == name), None)}


def _race(node, drivers, me, name, cls, laps, best):
    same = [d for d in drivers if (d.findtext("CarClass") or "").strip() == cls]
    bests = []
    cls_s = [None, None, None]
    for d in same:
        dl = _laps(d)
        b = _best(dl, d)
        if b:
            bests.append((b, (d.findtext("Name") or "").strip()))
        for i, k in enumerate((2, 3, 4)):
            v = [l[k] for l in dl if l[k]]
            if v and (cls_s[i] is None or min(v) < cls_s[i]):
                cls_s[i] = min(v)
    bests.sort()
    rank = next((i for i, (b, n) in enumerate(bests, 1) if n == name), None)
    winner = next((d for d in same if _int(d.findtext("ClassPosition")) == 1), None)
    status = (me.findtext("FinishStatus") or "").strip()
    fin = status == "Finished Normally"
    if not fin and (me.findtext("Connected") or "1") == "0":
        status = "Left"
    cpos = _int(me.findtext("ClassPosition"))
    cgrid = _int(me.findtext("ClassGridPos"))
    stream = node.find("Stream")
    bn = base_name(name)
    inc = pen = tl = 0
    if stream is not None:
        for it in stream:
            if it.tag == "Incident":
                t = (it.text or "").strip()
                if base_name(t.split("(")[0]) == bn and "reported contact" in t:
                    inc += 1
            elif it.tag == "Penalty" and base_name(it.get("Driver")) == bn:
                pen += 1
            elif it.tag == "TrackLimits" and base_name(it.get("Driver")) == bn:
                if (it.text or "").strip() not in ("", "No Further Action"):
                    tl += 1
    clean = _clean(laps, best)
    smin = [min((l[k] for l in laps if l[k]), default=None) for k in (2, 3, 4)]
    cb = bests[0] if bests else (None, "")
    return {
        "field": len(drivers), "class_field": len(same), "grid": _int(me.findtext("GridPos")),
        "overall_pos": _int(me.findtext("Position")), "class_grid": cgrid, "class_pos": cpos,
        "status": STATUS.get(status, status or "?"), "finished": 1 if fin else 0,
        "pits": _int(me.findtext("Pitstops")) or 0,
        "class_best": cb[0], "class_best_by": cb[1], "best_rank": rank, "class_ranked": len(bests),
        "cls_s": cls_s,
        "gap_s": [round(smin[i] - cls_s[i], 3) if smin[i] and cls_s[i] else None for i in range(3)],
        "avg_clean": statistics.mean(clean) if clean else None,
        "stdev_clean": statistics.stdev(clean) if len(clean) > 1 else None,
        "clean_laps": len(clean), "incidents": inc, "penalties": pen, "track_limits": tl,
        "winner": (winner.findtext("Name") or "").strip() if winner is not None else "",
    }


def load(progress=None) -> dict:
    """{'sessions': [...], 'files': n, 'errors': [...], 'dir': str}; uses and updates the cache."""
    d = lmu_results.results_dir()
    if not d:
        return {"sessions": [], "files": 0, "errors": [], "dir": None}
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
        if cache.get("v") != CACHE_VERSION:
            cache = {}
    except Exception:
        cache = {}
    old = cache.get("files") or {}
    files = sorted(d.glob("*.xml"))
    # pass 1: who is "me" (cheap, cached per file)
    sigs, cands = {}, {}
    for i, p in enumerate(files):
        try:
            st = p.stat()
        except OSError:
            continue
        sig = sigs[p.name] = [st.st_size, int(st.st_mtime)]
        hit = old.get(p.name)
        if hit and hit[0] == sig:
            cands[p.name] = hit[1]
        else:
            try:
                cands[p.name] = player_candidates(p)
            except OSError:
                cands[p.name] = []
            if progress and i % 50 == 0:
                progress(i, len(files) * 2)
    me = who_am_i(cands.values())
    if cache.get("me") != me:
        old = {}                                   # identity changed: parse everything again
    new, sessions, errors = {}, [], []
    t_save = time.time()
    for i, p in enumerate(files):
        sig = sigs.get(p.name)
        if not sig:
            continue
        hit = old.get(p.name)
        if hit and hit[0] == sig and len(hit) == 3:
            ent = hit[2]
        else:
            try:
                ent = parse_file(p, me)
            except (ET.ParseError, OSError, ValueError) as e:
                ent = {"error": str(e)[:120]}
            if progress and (i % 25 == 0):
                progress(len(files) + i, len(files) * 2)
        new[p.name] = [sig, cands[p.name], ent]
        if isinstance(ent, dict):
            errors.append((p.name, ent["error"]))
        else:
            sessions.extend(ent)
        if time.time() - t_save > 20:          # first run: keep what is done so far
            _save_cache(new, me, old)
            t_save = time.time()
    _save_cache(new, me)
    sessions.sort(key=lambda s: s["epoch"])
    return {"sessions": sessions, "files": len(files), "errors": errors, "dir": str(d), "me": me}


def _save_cache(files, me, rest=None):
    data = dict(rest or {})
    data.update(files)
    try:
        ANALYSIS.mkdir(exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"v": CACHE_VERSION, "me": me, "files": data}, separators=(",", ":")),
                       encoding="utf-8")
        os.replace(tmp, CACHE)
    except OSError:
        pass


# ====================================================================== derived tables
def races(sessions, mode="", cls="", track=""):
    """Race sessions after filters, newest first, with the dashboard's derived fields."""
    out = []
    for s in sessions:
        if s["kind"] != "race":
            continue
        if (mode and s["mode"] != mode) or (cls and s["cls"] != cls) or (track and s["track"] != track):
            continue
        r = dict(s)
        cp = r.get("class_pos")
        r["win"] = 1 if r["finished"] and cp == 1 else 0
        r["podium"] = 1 if r["finished"] and cp and cp <= 3 else 0
        r["top5"] = 1 if r["finished"] and cp and cp <= 5 else 0
        r["gained"] = (r["class_grid"] - cp) if (r["finished"] and cp and r.get("class_grid")) else None
        # a best lap only from the standing start (or a pit lap) says nothing about pace
        flying = any(l[1] and l[0] > 1 and not l[5] for l in r["laps"])
        r["gap_pct"] = ((r["best"] / r["class_best"] - 1) * 100
                        if flying and r.get("best") and r.get("class_best") else None)
        if not flying:
            r["gap_s"] = [None] * 3
        bs = r.get("best_s") or [None] * 3
        r["theo"] = sum(bs) if None not in bs else None
        r["month"] = r["date"][:7]
        r["nlaps"] = sum(1 for l in r["laps"] if l[1])
        out.append(r)
    out.sort(key=lambda r: r["epoch"], reverse=True)
    return out


def _mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def kpi(rows):
    fin = [r for r in rows if r["finished"]]
    return {"races": len(rows), "finished": len(fin), "wins": sum(r["win"] for r in rows),
            "podiums": sum(r["podium"] for r in rows), "top5": sum(r["top5"] for r in rows),
            "laps": sum(r["nlaps"] for r in rows),
            "avg_pos": _mean([r["class_pos"] for r in fin]),
            "avg_gained": _mean([r["gained"] for r in fin]),
            "avg_gap_pct": _mean([r["gap_pct"] for r in rows])}


def pace(rows):
    """Gap % per race (fields of >= 3 timed cars in class), oldest first, with a 10-race mean."""
    a = sorted((r for r in rows if r["gap_pct"] is not None and (r.get("class_ranked") or 0) >= 3),
               key=lambda r: r["epoch"])
    out = []
    for i, r in enumerate(a):
        w = a[max(0, i - 9):i + 1]
        out.append((r, sum(x["gap_pct"] for x in w) / len(w)))
    return out


def by_month(rows):
    m = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        m[r["month"]][0] += 1
        m[r["month"]][1] += r["win"]
        m[r["month"]][2] += r["podium"]
    return sorted((k, *v) for k, v in m.items())


def sectors(rows):
    out = []
    for i in range(3):
        v = [r["gap_s"][i] for r in rows if r.get("gap_s") and r["gap_s"][i] is not None
             and 0 <= r["gap_s"][i] < 10]
        out.append((f"S{i + 1}", _mean(v), len(v)))
    return out


def personal_bests(sessions, cls="", track=""):
    """Best lap and best sectors per (track, class) from every session type."""
    g = {}
    for s in sessions:
        if (cls and s["cls"] != cls) or (track and s["track"] != track):
            continue
        k = (s["track"], s["cls"])
        p = g.setdefault(k, {"track": k[0], "cls": k[1], "best": None, "s": [None] * 3,
                             "laps": 0, "sessions": 0, "races": 0})
        p["sessions"] += 1
        p["races"] += s["kind"] == "race"
        p["laps"] += sum(1 for l in s["laps"] if l[1])
        if s["best"] and (p["best"] is None or s["best"] < p["best"]):
            p.update(best=s["best"], when=s["date"][:16], session=s["kind"], car=s["car"])
        for i in range(3):
            v = (s.get("best_s") or [None] * 3)[i]
            if v and (p["s"][i] is None or v < p["s"][i]):
                p["s"][i] = v
    out = []
    for p in g.values():
        p["theo"] = sum(p["s"]) if None not in p["s"] else None
        p["gain"] = p["best"] - p["theo"] if p["best"] and p["theo"] else None
        out.append(p)
    out.sort(key=lambda p: p["laps"], reverse=True)
    return out


def by_track(rows, pbs):
    pb = {(p["track"], p["cls"]): p["best"] for p in pbs}
    g = defaultdict(list)
    for r in rows:
        g[(r["track"], r["cls"])].append(r)
    out = []
    for (track, cls), v in g.items():
        fin = [r for r in v if r["finished"] and r["class_pos"]]
        out.append({"track": track, "cls": cls, "races": len(v), "wins": sum(r["win"] for r in v),
                    "podiums": sum(r["podium"] for r in v),
                    "best_finish": min((r["class_pos"] for r in fin), default=None),
                    "avg_pos": _mean([r["class_pos"] for r in fin]),
                    "avg_gap_pct": _mean([r["gap_pct"] for r in v]),
                    "pb": pb.get((track, cls))})
    out.sort(key=lambda r: r["races"], reverse=True)
    return out


# ====================================================================== disk usage
def _size(path: Path, pattern="*", recursive=True):
    n = b = 0
    if not path or not path.exists():
        return 0, 0
    it = path.rglob(pattern) if recursive else path.glob(pattern)
    for f in it:
        try:
            if f.is_file():
                n += 1
                b += f.stat().st_size
        except OSError:
            pass
    return n, b


def _sum(files):
    b = 0
    for f in files:
        try:
            b += f.stat().st_size
        except OSError:
            pass
    return len(files), b


def game_userdata() -> Path | None:
    d = lmu_setup.player_dir()
    return d.parent if d else None


def usage() -> list:
    """[(location, folder, [(label, files, bytes, folder_to_open)])]"""
    rec = list(RECORDS.glob("*")) if RECORDS.exists() else []
    game_csv = [f for f in rec if f.name.endswith("_game.csv.gz")]
    chassis = [f for f in rec if f.name.endswith(".chassis.csv.gz")]
    app_csv = [f for f in rec if f.name.endswith(".csv.gz") and f not in game_csv and f not in chassis]
    other = [f for f in rec if f.is_file() and f not in game_csv and f not in chassis and f not in app_csv]
    an = [p for p in ANALYSIS.iterdir()] if ANALYSIS.exists() else []
    sess_dirs = [p for p in an if p.is_dir() and not p.name.startswith(("track_", "_"))]
    track_dirs = [p for p in an if p.is_dir() and p.name.startswith("track_")]
    caches = [p for p in an if p not in sess_dirs and p not in track_dirs]

    def dirs(ds):
        n = b = 0
        for d in ds:
            if d.is_dir():
                x, y = _size(d)
            else:
                x, y = _sum([d])
            n += x
            b += y
        return n, b

    app = [("App recordings (all cars)", *_sum(app_csv), RECORDS),
           ("Game telemetry imports", *_sum(game_csv), RECORDS),
           ("Chassis / wheel data", *_sum(chassis), RECORDS),
           ("Metadata and setups", *_sum(other), RECORDS),
           ("Session analyses", *dirs(sess_dirs), ANALYSIS),
           ("Track analyses", *dirs(track_dirs), ANALYSIS),
           ("Caches (fuel, classes, stats)", *dirs(caches), ANALYSIS),
           ("Co-pilot voice / assist cache", *_size(BASE / "copilot_audio"), BASE / "copilot_audio"),
           ("TinyPedal exports", *_size(BASE / "tinypedal_laps"), BASE / "tinypedal_laps")]
    out = [("App folder", BASE, app)]
    ud = game_userdata()
    if ud:
        tel = lmu_gamerec.telemetry_dir() or ud / "Telemetry"
        game = [("Telemetry recordings (.duckdb)", *_size(tel, "*.duckdb", False), tel),
                ("Telemetry in progress (.wal)", *_size(tel, "*.wal", False), tel),
                ("Result files (.xml)", *_size(ud / "Log" / "Results", "*.xml", False),
                 ud / "Log" / "Results"),
                ("Replays", *_size(ud / "Replays"), ud / "Replays"),
                ("Saved setups", *_size(ud / "player" / "Settings"), ud / "player" / "Settings")]
        out.append(("Game folder (UserData)", ud, game))
    return out


# ====================================================================== cleanup
def _imported() -> dict:
    try:
        return json.loads(IMPORTED.read_text(encoding="utf-8"))
    except Exception:
        return {}


def cleanup_candidates() -> dict:
    """What is safe to remove, by group: {key: [dict(path, size, label, extra=[paths])]}.

    game_imported  .duckdb already converted to records/*_game.csv.gz (the app has the laps)
    game_empty     .duckdb the import skipped (no complete lap - nothing to analyse)
    app_analyzed   app recordings that have a finished analysis; the analysis (results,
                   charts, report) stays, the raw file goes - track analysis and the
                   co-pilot then no longer see those laps.
    """
    out = {"game_imported": [], "game_empty": [], "app_analyzed": []}
    now = time.time()
    tel = lmu_gamerec.telemetry_dir()
    reg = _imported()
    if tel and tel.exists():
        for f in tel.glob("*.duckdb"):
            try:
                st = f.stat()
            except OSError:
                continue
            if now - st.st_mtime < BUSY_S or f.with_name(f.name + ".wal").exists():
                continue                                    # possibly still being written
            r = reg.get(f.name)
            if not r:
                continue
            if r.get("stem") and (RECORDS / (r["stem"] + ".csv.gz")).exists():
                out["game_imported"].append({"path": f, "size": st.st_size, "label": f.name,
                                             "when": st.st_mtime})
            elif r.get("skip"):
                out["game_empty"].append({"path": f, "size": st.st_size, "label": f.name,
                                          "when": st.st_mtime, "why": r.get("error", "")})
    if RECORDS.exists():
        for p in RECORDS.glob("*.csv.gz"):
            n = p.name
            if n.endswith(".chassis.csv.gz") or n.endswith("_game.csv.gz"):
                continue
            stem = n[:-7]
            if not (ANALYSIS / stem / "summary.json").exists():
                continue
            st = p.stat()
            if now - st.st_mtime < BUSY_S:
                continue
            extra = [x for x in (RECORDS / f"{stem}.chassis.csv.gz",) if x.exists()]
            out["app_analyzed"].append({"path": p, "size": st.st_size + sum(x.stat().st_size for x in extra),
                                        "label": stem, "when": st.st_mtime, "extra": extra})
    for v in out.values():
        v.sort(key=lambda c: c["when"])
    return out


FO_DELETE = 3
FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 0x4, 0x10, 0x40, 0x400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint),
                ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]


def to_recycle_bin(paths) -> tuple[int, list]:
    """Move files to the Recycle Bin (restorable). Returns (moved, [(path, error)])."""
    done, errors = 0, []
    for p in paths:
        p = Path(p)
        if not p.exists():
            continue
        if os.name != "nt":
            errors.append((p, "Recycle Bin is only supported on Windows"))
            continue
        op = _SHFILEOPSTRUCTW(wFunc=FO_DELETE, pFrom=str(p.resolve()) + "\0\0", pTo=None,
                              fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI)
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if rc == 0 and not op.fAnyOperationsAborted and not p.exists():
            done += 1
        else:
            errors.append((p, f"error {rc:#x}"))
    return done, errors


def fmt_bytes(b):
    for unit, k in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if b >= k:
            return f"{b / k:.1f} {unit}" if b < 100 * k else f"{b / k:.0f} {unit}"
    return f"{b} B"


if __name__ == "__main__":
    import sys
    t = time.time()
    data = load(lambda i, n: print(f"\r{i}/{n}", end="", file=sys.stderr))
    print(f"\n{data['files']} files, {len(data['sessions'])} sessions, "
          f"{len(data['errors'])} errors, {time.time() - t:.1f} s")
    rows = races(data["sessions"])
    print("kpi", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in kpi(rows).items()})
    print("sectors", sectors(rows))
    for loc, folder, items in usage():
        print(loc, folder)
        for lab, n, b, _ in items:
            print(f"   {lab:34s} {n:6d}  {fmt_bytes(b)}")
    for k, v in cleanup_candidates().items():
        print(k, len(v), fmt_bytes(sum(c["size"] for c in v)))

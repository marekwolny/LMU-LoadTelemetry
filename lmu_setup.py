"""Setupy LMU (.svm): odnalezienie, rozpoznanie nazwy, porownanie.

LMU zapisuje setup auta, ktorym aktualnie jedziesz, do UserData/player/TempModFile.svm
(nadpisywany przy wyjezdzie z garazu / zmianie setupu). Zapisane setupy leza w
UserData/player/Settings/<tor>/<nazwa>.svm. Rejestrator kopiuje TempModFile do nagrania
przy kazdej zmianie (z czasem sesji), wiec kazde okrazenie ma przypisany setup.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_player_dir = None
_lib_cache: dict = {}

SECTION_NAMES = {
    "GENERAL": "General", "FRONTWING": "Aero", "REARWING": "Aero", "BODYAERO": "Aero / cooling",
    "SUSPENSION": "Suspension", "CONTROLS": "Brakes and electronics", "ENGINE": "Engine",
    "DRIVELINE": "Gearbox and differential", "LEFTFENDER": "Aero", "RIGHTFENDER": "Aero",
}
WHEELS = ("FRONTLEFT", "FRONTRIGHT", "REARLEFT", "REARRIGHT")
LABELS = {
    "FuelSetting": "Fuel (multiplier)", "VirtualEnergySetting": "Virtual energy",
    "NumPitstopsSetting": "Number of pit stops", "FWSetting": "Front wing",
    "RWSetting": "Rear wing", "WaterRadiatorSetting": "Water radiator",
    "OilRadiatorSetting": "Oil radiator", "BrakeDuctSetting": "Front brake duct",
    "BrakeDuctRearSetting": "Rear brake duct", "FrontAntiSwaySetting": "Front anti-roll bar",
    "RearAntiSwaySetting": "Rear anti-roll bar", "FrontToeInSetting": "Front toe",
    "RearToeInSetting": "Rear toe", "Front3rdSpringSetting": "Front 3rd spring",
    "Rear3rdSpringSetting": "Rear 3rd spring", "Front3rdPackerSetting": "Front 3rd packer",
    "Rear3rdPackerSetting": "Rear 3rd packer", "SteerLockSetting": "Steering lock",
    "RearBrakeSetting": "Brake bias (F:R)", "BrakeMigrationSetting": "Brake migration",
    "BrakePressureSetting": "Brake pressure", "ABSSetting": "ABS (available)",
    "TractionControlMapSetting": "TC map", "TCPowerCutMapSetting": "TC cut",
    "TCSlipAngleMapSetting": "TC slip", "AntilockBrakeSystemMapSetting": "ABS map",
    "RevLimitSetting": "Rev limiter", "EngineMixtureSetting": "Engine map",
    "RegenerationMapSetting": "Regen", "ElectricMotorMapSetting": "Electric motor map",
    "EngineBrakingMapSetting": "Engine braking", "FinalDriveSetting": "Final drive",
    "RatioSetSetting": "Gear ratio set", "DiffPreloadSetting": "Diff: preload",
    "DiffPowerSetting": "Diff: power", "DiffCoastSetting": "Diff: coast",
    "DiffPumpSetting": "Diff: pump", "RearSplitSetting": "Torque split",
    "CamberSetting": "Camber", "PressureSetting": "Tyre pressure",
    "PackerSetting": "Packer", "SpringSetting": "Spring", "RideHeightSetting": "Ride height",
    "SlowBumpSetting": "Slow bump", "FastBumpSetting": "Fast bump",
    "SlowReboundSetting": "Slow rebound", "FastReboundSetting": "Fast rebound",
    "BrakeDiscSetting": "Brake disc", "BrakePadSetting": "Brake pads",
    "CompoundSetting": "Tyre compound", "TenderSpringSetting": "Tender spring",
    "TenderTravelSetting": "Tender spring travel", "TractionControlSetting": "TC (available)",
    "FuelCapacitySetting": "Fuel capacity", "ReverseSetting": "Reverse",
    "GearAutoUpShiftSetting": "Auto upshift", "GearAutoDownShiftSetting": "Auto downshift",
}
LABELS.update({f"Gear{i}Setting": f"Gear {i}" for i in range(1, 9)})
HIDDEN = {"N/A", "Non-adjustable", "", "Fixed", "Detached"}
SKIP = {"Symmetric"}


def player_dir() -> Path | None:
    """UserData/player gry (LMU_USERDATA albo biblioteki Steam z rejestru)."""
    global _player_dir
    if _player_dir is not None:
        return _player_dir or None
    cands = []
    if os.environ.get("LMU_USERDATA"):
        cands.append(Path(os.environ["LMU_USERDATA"]))
    libs = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = Path(winreg.QueryValueEx(k, "SteamPath")[0])
        libs.append(steam)
        vdf = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf)]
    except (OSError, ImportError):
        pass
    for d in "CDEFGH":
        libs.append(Path(f"{d}:/SteamLibrary"))
    for lib in libs:
        cands.append(lib / "steamapps" / "common" / "Le Mans Ultimate" / "UserData" / "player")
    for c in cands:
        if (c / "Settings").is_dir() or (c / "TempModFile.svm").exists():
            _player_dir = c
            return c
    _player_dir = False
    return None


def temp_setup_path() -> Path | None:
    d = player_dir()
    return d / "TempModFile.svm" if d else None


def parse(text: str) -> dict:
    """{"vehicle": ..., "values": {"SEKCJA.Klucz": opis}, "sections": [(sekcja, [(klucz, opis)])]}"""
    vehicle, sec, sections, values, raw = "", "", [], {}, {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1]
            sections.append((sec, []))
            continue
        if "=" not in line:
            continue
        key, rest = line.split("=", 1)
        if key == "VehicleClassSetting":
            vehicle = rest.strip('"')
            continue
        if not sec or key == "Notes":
            continue
        raw_v, _, disp = rest.partition("//")
        disp = disp.strip() or raw_v.strip()
        values[f"{sec}.{key}"] = disp
        raw[f"{sec}.{key}"] = raw_v.strip()
        sections[-1][1].append((key, disp))
    return {"vehicle": vehicle, "values": values, "sections": sections, "raw": raw}


def read(path) -> dict | None:
    try:
        return parse(Path(path).read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return None


def diff(va: dict, vb: dict) -> list[str]:
    return [k for k in sorted(set(va) | set(vb)) if va.get(k) != vb.get(k)
            and not k.startswith("BASIC.")]


# klucze, ktore nie sa ustawieniem auta (paliwo/energia zmieniaja sie z sesja, reszta to stale)
NOT_SETUP = ("GENERAL.FuelSetting", "GENERAL.VirtualEnergySetting", "GENERAL.NumPitstopsSetting",
             "GENERAL.Pitstop1Setting", "GENERAL.Pitstop2Setting", "GENERAL.Pitstop3Setting")


def same_vehicle(a: str, b: str) -> bool:
    """Setupy z garazu maja "ELMS2025 LMP2_ELMS Oreca_07", plik gry tylko "LMP2_ELMS"."""
    if a == b:
        return True
    ta, tb = set((a or "").split()), set((b or "").split())
    return bool(ta and tb) and (ta <= tb or tb <= ta)


def diff_raw(ra: dict, rb: dict) -> list[str]:
    """Roznice po indeksach ustawien (opis po // bywa rozny albo go nie ma, np. w IQ)."""
    out = []
    for k in sorted(set(ra) & set(rb)):
        if k.startswith("BASIC.") or k in NOT_SETUP or k.endswith("CompoundSetting"):
            continue
        a, b = ra[k], rb[k]
        if a != b and not (a in ("", "0") and b in ("", "0")):
            out.append(k)
    return out


_lib_list: tuple = (0.0, [])


def library(max_age: float = 30.0) -> list[dict]:
    """Wszystkie zapisane setupy z Settings/** (cache po czasie modyfikacji; lista
    odswiezana najwyzej co `max_age` s - folder ma ~1000+ plikow)."""
    global _lib_list
    import time
    if time.time() - _lib_list[0] < max_age:
        return _lib_list[1]
    d = player_dir()
    if not d:
        return []
    out = []
    for p in (d / "Settings").glob("*/*.svm"):
        try:
            mt = p.stat().st_mtime
        except OSError:
            continue
        hit = _lib_cache.get(str(p))
        if not hit or hit["mtime"] != mt:
            ps = read(p)
            if not ps:
                continue
            hit = _lib_cache[str(p)] = dict(path=str(p), name=p.stem, folder=p.parent.name,
                                            mtime=mt, vehicle=ps["vehicle"], values=ps["values"],
                                            raw=ps["raw"])
        out.append(hit)
    _lib_list = (time.time(), out)
    return out


def preload(entries: list[dict]) -> None:
    """Wynik library() policzony w innym procesie."""
    global _lib_list
    import time
    _lib_cache.update((e["path"], e) for e in entries)
    _lib_list = (time.time(), entries)


def identify(parsed: dict) -> tuple[str, int, str]:
    """(nazwa najblizszego zapisanego setupu, liczba roznic, folder toru); ("", -1, "")."""
    best = ("", -1, "")
    for e in library():
        if not same_vehicle(e["vehicle"], parsed["vehicle"]):
            continue
        n = len(diff_raw(parsed.get("raw") or {}, e.get("raw") or {}))
        if best[1] < 0 or n < best[1] or (n == best[1] and e["mtime"] > 0):
            best = (e["name"], n, e["folder"])
            if n == 0:
                break
    return best


def describe(parsed: dict) -> str:
    name, n, _ = identify(parsed)
    if not name:
        return "custom (not saved)"
    return name if n == 0 else f"{name} + {n} changes"


def track_folder(track: str) -> Path | None:
    """Folder Settings/<tor> pasujacy do nazwy toru z gry (najlepiej jak sie da)."""
    d = player_dir()
    if not d or not (d / "Settings").is_dir():
        return None
    t = _norm_track(track)
    dirs = {_norm_track(f.name): f for f in (d / "Settings").iterdir() if f.is_dir()}
    for keys, folders in TRACK_FOLDERS:
        if any(all(part in t for part in k.split("+")) for k in keys):
            for name in folders:
                if _norm_track(name) in dirs:
                    return dirs[_norm_track(name)]
            break
    # tor spoza tabeli: folder, ktorego nazwa w calosci wystepuje w nazwie toru (najdluzszy)
    best = None
    for n, f in dirs.items():
        if len(n) >= 3 and n in t and (best is None or len(n) > len(_norm_track(best.name))):
            best = f
    return best or (d / "Settings")


def _norm_track(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def track_id(track: str) -> str:
    """Staly identyfikator toru/wariantu (pierwszy folder z TRACK_FOLDERS) albo znormalizowana nazwa."""
    t = _norm_track(track)
    for keys, folders in TRACK_FOLDERS:
        if any(all(part in t for part in k.split("+")) for k in keys):
            return _norm_track(folders[0])
    return t


# Nazwa toru z gry (fragment po normalizacji) -> foldery UserData/player/Settings, w kolejnosci.
# "a+b" = oba fragmenty. Kolejnosc wpisow ma znaczenie: warianty przed torem glownym, "carlospace" przed "spa".
TRACK_FOLDERS = [
    (("silverstonenational",), ("Silverstone_National", "Silverstone")),
    (("silverstoneinternational",), ("Silverstone_International", "Silverstone")),
    (("silverstone",), ("Silverstone", "Silverstonewec")),
    (("watkinsglen+short",),
     ("Watkinsglen Short", "Watkins Glen International")),
    (("watkinsglen",), ("Watkins Glen International",)),
    (("americas", "cota"), ("Circuit Of The Americas",)),
    (("barcelona", "catalunya"), ("Circuit De Barcelona",)),
    (("algarve", "portimao"), ("Portimao",)),
    (("sarthe", "lemans"), ("Lemans",)),
    (("carlospace", "interlagos", "saopaulo"), ("Interlagos",)),
    (("sebring",), ("Sebring",)),
    (("lusail", "qatar"), ("Qatar",)),
    (("monza",), ("Monza",)),
    (("enzoedino", "imola"), ("Imola",)),
    (("fuji",), ("Fuji",)),
    (("bahrain",), ("Bahrain",)),
    (("francorchamps", "spa"), ("Spa",)),
    (("paulricard", "castellet"), ("Paulricard",)),
    (("daytona",), ("Daytonarc", "Daytona")),
    (("indianapolis",), ("Indianapolis Road Course",)),
    (("lagunaseca",), ("Lagunaseca",)),
    (("longbeach",), ("Longbeach",)),
    (("roadatlanta",), ("Road Atlanta",)),
    (("showroom",), ("Showroom",)),
]


def label(key: str) -> str:
    if key in LABELS:
        return LABELS[key]
    k = key[:-7] if key.endswith("Setting") else key
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", k)


def rows(parsed: dict, other: dict | None = None):
    """Wiersze do tabeli: (grupa, etykieta, wartosc, wartosc_porownania, zmienione).
    Kola sa skladane w jeden wiersz (przod / tyl, L=P gdy symetryczne)."""
    v = parsed["values"]
    ov = other["values"] if other else {}
    out = []
    seen_wheel = False
    for sec, items in parsed["sections"]:
        if sec == "BASIC":
            continue
        if sec in WHEELS:
            if seen_wheel:
                continue
            seen_wheel = True
            keys = []
            for s in WHEELS:
                for k, _ in dict(parsed["sections"]).get(s, []):
                    if k not in keys:
                        keys.append(k)
            for k in keys:
                vals = [v.get(f"{s}.{k}", "") for s in WHEELS]
                if all(x in HIDDEN or x == "Standard" for x in vals):
                    continue
                ovals = [ov.get(f"{s}.{k}", "") for s in WHEELS] if other else None
                out.append(("Wheels", label(k), _wheels(vals),
                            _wheels(ovals) if ovals else "", bool(other) and vals != ovals))
            continue
        for k, disp in items:
            if disp in HIDDEN or k in SKIP:
                continue
            o = ov.get(f"{sec}.{k}", "") if other else ""
            out.append((SECTION_NAMES.get(sec, sec.title()), label(k), disp, o,
                        bool(other) and o != disp))
    return out


def _wheels(vals):
    fl, fr, rl, rr = vals
    f = fl if fl == fr else f"{fl} | {fr}"
    r = rl if rl == rr else f"{rl} | {rr}"
    return f"F: {f}   ·   R: {r}"


def setup_for_lap(setups: list[dict], lap_start_et) -> dict | None:
    """Ktory snapshot setupu obowiazywal na okrazeniu zaczetym w lap_start_et (ET sesji)."""
    if not setups:
        return None
    if lap_start_et is None:
        return setups[-1]
    cur = setups[0]
    for s in setups:
        et = s.get("session_et")
        if et is not None and et <= lap_start_et + 0.5:
            cur = s
    return cur


# ---------------------------------------------------------------- paliwo w setupie
_RE_FUEL = re.compile(r"^(FuelSetting)=(\d+)//\s*([\d.]+)\s*L.*$", re.M)
_RE_VE = re.compile(r"^(VirtualEnergySetting)=(\d+)//\s*(\d+)\s*%.*$", re.M)


def fuel_kind(text: str) -> str | None:
    """'ve' = auto z energia wirtualna (Hypercar/GT3), 'liters' = paliwo w litrach (LMP2/LMP3)."""
    if _RE_VE.search(text):
        return "ve"
    if _RE_FUEL.search(text):
        return "liters"
    return None


def fuel_mapping(vehicle: str) -> tuple[float, float]:
    """litry = a * indeks + b dla danego auta (z zapisanych setupow; domyslnie 1 L/krok, +5 L)."""
    pts = set()
    for e in library():
        if not same_vehicle(e["vehicle"], vehicle):
            continue
        try:
            text = Path(e["path"]).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        m = _RE_FUEL.search(text)
        if m:
            pts.add((int(m.group(2)), float(m.group(3))))
        if len(pts) >= 6:
            break
    pts = sorted(pts)
    if len(pts) >= 2 and pts[-1][0] != pts[0][0]:
        a = (pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0])
        return a, pts[0][1] - a * pts[0][0]
    if pts:
        return 1.0, pts[0][1] - pts[0][0]
    return 1.0, 5.0


def with_fuel(text: str, liters: float | None = None, ve_pct: float | None = None):
    """Kopia setupu z ustawionym paliwem. Zaokragla W GORE do kroku gry.
    Zwraca (nowy_tekst, opis_ustawienia) albo (None, powod)."""
    kind = fuel_kind(text)
    if kind == "ve":
        if ve_pct is None:
            return None, "this car is fuelled with virtual energy [%], but there is no energy usage data"
        pct = max(1, min(100, int(-(-ve_pct // 1))))
        new = _RE_VE.sub(lambda m: f"{m.group(1)}={pct}//{pct}%", text, count=1)
        return new, f"virtual energy {pct}%"
    if kind == "liters":
        if liters is None:
            return None, "no fuel usage data"
        veh = parse(text)["vehicle"]
        a, b = fuel_mapping(veh)
        idx = max(0, int(-(-(liters - b) // a)))
        val = a * idx + b
        new = _RE_FUEL.sub(lambda m: f"{m.group(1)}={idx}//{val:.1f}L", text, count=1)
        return new, f"fuel {val:.1f} L"
    return None, "no fuel setting found in this setup"

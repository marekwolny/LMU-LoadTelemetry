"""Inzynier setupu: profil prowadzenia + stylu jazdy z telemetrii -> propozycja zmian setupu.

Wejscie: wyniki lmu_handling (balans opon na kazdym zakrecie: wejscie / srodek / wyjscie) z sesji
jechanych tym samym setupem na danym torze, oraz sam setup (.svm).

1. Profil auta: balans (poslizg przod - tyl [deg], + podsterowanie, - nadsterowanie) w siatce
   typ zakretu (wolny / sredni / szybki) x faza; waga = czas spedzony w zakrecie.
2. Profil kierowcy: trail braking (hamulec w srodku zakretu), gaz w srodku, praca TC na wyjsciu.
3. Reguly: objaw (faza + typ zakretu + kierunek) -> dzialania (np. "miekszy przedni stabilizator")
   z waga. Wynik netto (przeciwne dzialania sie znosza), max kilka zmian po 1 kliku.
4. Dzialanie -> klucz .svm i kierunek indeksu. Kierunek "fizyczny" (wiecej balansu hamulcy na przod,
   wiecej blokady dyfra) uczony z par indeks -> opis ze wszystkich setupow tego auta.
5. Zapis: kopia bazowego setupu (najlepiej oryginalny plik z Settings) ze zmienionymi indeksami.

To heurystyki inzyniera wyscigowego, nie model fizyczny auta: zmiany sa male (1 klik) i trzeba
je sprawdzic na torze - porownanie przed / po jest w historii setupow.
"""

from __future__ import annotations

import re
import statistics
from datetime import datetime
from pathlib import Path

import lmu_setup

PHASES = ("entry", "mid", "exit")
CLASSES = ("slow", "medium", "fast")
CLASS_LABEL = {"slow": "slow (<120 km/h)", "medium": "medium (120-175)", "fast": "fast (>175 km/h)"}
PHASE_LABEL = {"entry": "entry", "mid": "mid-corner", "exit": "exit"}
# docelowy balans [deg]: lekko podsterowne auto jest szybkie i przewidywalne
TARGET = {"entry": (-0.3, 0.8), "mid": (-0.3, 1.0), "exit": (-0.5, 0.8)}
MAX_CHANGES = 4
MIN_SCORE = 0.12


def speed_class(vmin_kmh: float) -> str:
    if vmin_kmh < 120:
        return "slow"
    return "medium" if vmin_kmh < 175 else "fast"


def _wmedian(pairs):
    """Mediana wazona: pairs = [(wartosc, waga)]."""
    pairs = sorted((v, w) for v, w in pairs if v is not None and w > 0)
    if not pairs:
        return None
    half, acc = sum(w for _, w in pairs) / 2, 0.0
    for v, w in pairs:
        acc += w
        if acc >= half:
            return v
    return pairs[-1][0]


# ---------------------------------------------------------------- profil
def profile(datas: list[dict]) -> dict:
    """Profil z wynikow lmu_handling (jednej lub kilku sesji z tym samym setupem)."""
    cells = {(c, p): [] for c in CLASSES for p in PHASES}
    trail, thr_mid, tc_exit, n_corners = [], [], [], 0
    tyres, ride = [], []
    for d in datas:
        if not d or d.get("error"):
            continue
        tyres.append(d.get("tyres") or {})
        ride.append(d.get("ride") or {})
        for c in d.get("corners") or []:
            ph = c.get("phases") or {}
            vmin = c.get("vmin")
            if vmin is None or vmin > 900:
                continue
            n_corners += 1
            cls = speed_class(vmin)
            w = max(0.3, c.get("time") or 1.0)
            for p in PHASES:
                bal = (ph.get(p) or {}).get("bal")
                if bal is not None:
                    cells[(cls, p)].append((bal, w))
            en, mid, ex = ph.get("entry") or {}, ph.get("mid") or {}, ph.get("exit") or {}
            if cls != "fast":
                # hamulec przy szczycie (srodek zakretu), nie samo dohamowanie w skrecie
                if mid.get("trail") is not None:
                    trail.append((mid["trail"], w))
                if mid.get("thr") is not None:
                    thr_mid.append((mid["thr"], w))
                if ex.get("tc") is not None:
                    tc_exit.append((ex["tc"], w))
    grid = {}
    total_w = sum(w for v in cells.values() for _, w in v) or 1.0
    for k, v in cells.items():
        grid[k] = {"bal": _wmedian(v), "w": sum(w for _, w in v) / total_w * len(PHASES),
                   "n": len(v)}
    style = {"trail": _wmedian(trail), "thr_mid": _wmedian(thr_mid), "tc_exit": _wmedian(tc_exit)}
    return {"grid": grid, "style": style, "corners": n_corners, "tyres": _avg_tyres(tyres),
            "ride": _avg_ride(ride), "sessions": len([d for d in datas if d and not d.get("error")])}


def _avg_tyres(ts):
    out = {}
    for w in ("fl", "fr", "rl", "rr"):
        rows = [t[w] for t in ts if t.get(w)]
        if rows:
            out[w] = {k: statistics.fmean(r[k] for r in rows if r.get(k) is not None)
                      for k in rows[0] if any(r.get(k) is not None for r in rows)}
    return out


def _avg_ride(rs):
    rs = [r for r in rs if r]
    if not rs:
        return {}
    return {"min_f": min(r.get("min_f", 99) for r in rs), "min_r": min(r.get("min_r", 99) for r in rs),
            "bottom": statistics.fmean(r.get("bottom", 0) for r in rs)}


def describe_style(st: dict) -> list[str]:
    out = []
    tr, th, tc = st.get("trail"), st.get("thr_mid"), st.get("tc_exit")
    if tr is not None:
        if tr > 0.3:
            out.append(f"Deep trail braking: still on the brake for {tr:.0%} of the apex in slow/medium "
                       "corners - you rotate the car on the brakes.")
        elif tr > 0.12:
            out.append(f"Moderate trail braking: on the brake for {tr:.0%} of the apex in slow/medium corners.")
        elif tr > 0.04:
            out.append(f"Light trail braking: on the brake for {tr:.0%} of the apex in slow/medium corners.")
        else:
            out.append("Brake released before the apex (V-style: brake straight, then turn).")
    if th is not None:
        out.append(f"Throttle mid-corner: {th:.0%} on average"
                   + (" - early on the power." if th > 0.35 else "."))
    if tc is not None:
        if tc > 0.15:
            out.append(f"TC works {tc:.0%} of the exit phase - aggressive on the throttle / car lacks traction.")
        elif tc > 0.05:
            out.append(f"TC works {tc:.0%} of the exit phase.")
        else:
            out.append("TC barely works on exit - traction is fine.")
    return out


# ---------------------------------------------------------------- dzialania
# dzialanie: [(klucz, wielkosc, kierunek)], opis
#   wielkosc "index" = +1 indeksu to wiecej (sztywniej / wiecej TC / wiecej skrzydla),
#   "front_bias" = % hamowania na przod, "lock" = blokada dyfra, "value" = liczba z opisu.
_W = ("LEFT", "RIGHT")
ACTIONS = {
    "brake_bias_rear": ([("CONTROLS.RearBrakeSetting", "front_bias", -1)], "brake bias 1 step rearward"),
    "brake_bias_front": ([("CONTROLS.RearBrakeSetting", "front_bias", +1)], "brake bias 1 step forward"),
    "coast_lock_less": ([("DRIVELINE.DiffCoastSetting", "lock", -1)], "less diff coast lock"),
    "coast_lock_more": ([("DRIVELINE.DiffCoastSetting", "lock", +1)], "more diff coast lock"),
    "power_lock_less": ([("DRIVELINE.DiffPowerSetting", "lock", -1)], "less diff power lock"),
    "power_lock_more": ([("DRIVELINE.DiffPowerSetting", "lock", +1)], "more diff power lock"),
    "preload_less": ([("DRIVELINE.DiffPreloadSetting", "value", -1)], "less diff preload"),
    "preload_more": ([("DRIVELINE.DiffPreloadSetting", "value", +1)], "more diff preload"),
    "front_arb_softer": ([("SUSPENSION.FrontAntiSwaySetting", "index", -1)], "softer front anti-roll bar"),
    "front_arb_stiffer": ([("SUSPENSION.FrontAntiSwaySetting", "index", +1)], "stiffer front anti-roll bar"),
    "rear_arb_softer": ([("SUSPENSION.RearAntiSwaySetting", "index", -1)], "softer rear anti-roll bar"),
    "rear_arb_stiffer": ([("SUSPENSION.RearAntiSwaySetting", "index", +1)], "stiffer rear anti-roll bar"),
    "rear_wing_more": ([("REARWING.RWSetting", "index", +1)], "+1 rear wing"),
    "rear_wing_less": ([("REARWING.RWSetting", "index", -1)], "-1 rear wing"),
    "rake_more": ([(f"REAR{s}.RideHeightSetting", "value", +1) for s in _W], "rear ride height +1 (more rake)"),
    "rake_less": ([(f"REAR{s}.RideHeightSetting", "value", -1) for s in _W], "rear ride height -1 (less rake)"),
    "tc_more": ([("CONTROLS.TractionControlMapSetting", "index", +1)], "TC +1"),
    "front_rh_up": ([(f"FRONT{s}.RideHeightSetting", "value", +1) for s in _W], "front ride height +1"),
}
_PAIRS = [("brake_bias_rear", "brake_bias_front"), ("coast_lock_less", "coast_lock_more"),
          ("power_lock_less", "power_lock_more"), ("preload_less", "preload_more"),
          ("front_arb_softer", "front_arb_stiffer"), ("rear_arb_softer", "rear_arb_stiffer"),
          ("rear_wing_more", "rear_wing_less"), ("rake_more", "rake_less")]
OPPOSITE = {a: b for a, b in _PAIRS} | {b: a for a, b in _PAIRS}

# objaw -> dzialania z waga (klasyka strojenia; srodek zakretu zalezy od typu zakretu:
# wolne = mechanika (stabilizatory), szybkie = aero (skrzydlo, rake))
RULES = {
    ("entry", "US", "any"): [("brake_bias_rear", 1.0), ("coast_lock_less", 0.7), ("front_arb_softer", 0.4)],
    ("entry", "OS", "any"): [("brake_bias_front", 1.0), ("coast_lock_more", 0.8), ("preload_more", 0.4)],
    ("mid", "US", "slow"): [("front_arb_softer", 1.0), ("rear_arb_stiffer", 0.9)],
    ("mid", "US", "medium"): [("front_arb_softer", 0.8), ("rear_arb_stiffer", 0.8), ("rake_more", 0.4)],
    ("mid", "US", "fast"): [("rake_more", 0.9), ("rear_wing_less", 0.6)],
    ("mid", "OS", "slow"): [("rear_arb_softer", 1.0), ("front_arb_stiffer", 0.8)],
    ("mid", "OS", "medium"): [("rear_arb_softer", 0.8), ("front_arb_stiffer", 0.7), ("rear_wing_more", 0.4)],
    ("mid", "OS", "fast"): [("rear_wing_more", 1.0), ("rake_less", 0.7)],
    ("exit", "US", "any"): [("power_lock_less", 0.9), ("preload_less", 0.5), ("rear_arb_stiffer", 0.3)],
    ("exit", "OS", "any"): [("tc_more", 0.8), ("rear_arb_softer", 0.7), ("power_lock_more", 0.5)],
}


def _severity(phase, bal):
    lo, hi = TARGET[phase]
    if bal is None:
        return None, 0.0
    if bal > hi:
        return "US", bal - hi
    if bal < lo:
        return "OS", lo - bal
    return None, 0.0


def diagnose(prof: dict) -> list[dict]:
    """Objawy: komorki siatki poza docelowym balansem."""
    out = []
    for (cls, ph), cell in prof["grid"].items():
        kind, sev = _severity(ph, cell["bal"])
        if kind and cell["n"] >= 2:
            out.append({"class": cls, "phase": ph, "kind": kind, "bal": cell["bal"], "sev": sev,
                        "w": cell["w"], "n": cell["n"]})
    out.sort(key=lambda s: -s["sev"] * s["w"])
    return out


def _style_weights(style: dict) -> dict:
    """Styl jazdy przesuwa wagi: trail-braker obraca auto hamulcem (balans hamulcy zostawiamy,
    stabilizujemy dyfrem), duzo TC na wyjsciu = najpierw trakcja."""
    adj = {}
    tr, tc = style.get("trail") or 0, style.get("tc_exit") or 0
    if tr > 0.3:
        adj["brake_bias_front"] = 0.6
        adj["coast_lock_more"] = 1.3
        adj["brake_bias_rear"] = 1.2
    if tc > 0.15:
        adj["tc_more"] = 1.4
        adj["rear_arb_softer"] = 1.2
        adj["power_lock_less"] = 0.8
    return adj


# ---------------------------------------------------------------- znajomosc klucza (indeks -> opis)
def _num(key: str, disp: str, qty: str):
    if disp is None:
        return None
    if qty == "front_bias":
        m = re.match(r"\s*([\d.]+)\s*:", disp)
        return float(m.group(1)) if m else None
    if qty == "lock":
        if "deg" in disp:            # rampa dyfra: mniejszy kat = wiecej blokady
            m = re.findall(r"([\d.]+)\s*deg", disp)
            return -float(m[-1]) if m else None
    m = re.search(r"-?\d+(?:\.\d+)?", disp)
    return float(m.group(0)) if m else None


class KeyTable:
    """Pary indeks -> opis z wszystkich setupow tego auta (Settings + kopie + nagrania)."""

    def __init__(self, vehicle: str, extra_dirs=()):
        self.map: dict[str, dict[int, str]] = {}
        files = [Path(e["path"]) for e in lmu_setup.library()
                 if lmu_setup.same_vehicle(e["vehicle"], vehicle)]
        for d in extra_dirs:
            files += list(Path(d).glob("**/*.svm"))
        seen = set()
        for f in files:
            if f in seen:
                continue
            seen.add(f)
            ps = lmu_setup.read(f)
            if not ps or not lmu_setup.same_vehicle(ps["vehicle"], vehicle):
                continue
            for k, raw in ps["raw"].items():
                disp = ps["values"].get(k)
                if raw.lstrip("-").isdigit() and disp and disp != raw:
                    self.map.setdefault(k, {})[int(raw)] = disp

    def disp(self, key, idx):
        return self.map.get(key, {}).get(idx)

    def approx(self, key, idx):
        """Opis dla indeksu, ktorego nie ma w zadnym setupie: interpolacja liczby z sasiadow."""
        m = self.map.get(key, {})
        lo = max((i for i in m if i < idx), default=None)
        hi = min((i for i in m if i > idx), default=None)
        num = lambda d: re.match(r"\s*(-?[\d.]+)(.*)", d or "")
        if lo is None or hi is None or not num(m[lo]) or not num(m[hi]):
            return None
        (a, unit), (b, _) = num(m[lo]).groups(), num(m[hi]).groups()
        unit = re.sub(r"\s*\(.*?\)", "", unit)
        v = float(a) + (float(b) - float(a)) * (idx - lo) / (hi - lo)
        nd = len(a.split(".")[1]) if "." in a else 0
        return f"≈{v:.{nd}f}{unit}"

    def known(self, key):
        return sorted(self.map.get(key, {}))

    def sign(self, key, qty):
        """+1: indeks w gore = wielkosc w gore, -1: odwrotnie, None: nie wiadomo."""
        if qty == "index":
            return 1
        pts = [(i, _num(key, d, qty)) for i, d in self.map.get(key, {}).items()]
        pts = sorted((i, v) for i, v in pts if v is not None)
        if len(pts) < 2:
            return None
        up = sum(1 for a, b in zip(pts, pts[1:]) if b[1] > a[1])
        dn = sum(1 for a, b in zip(pts, pts[1:]) if b[1] < a[1])
        if up == dn:
            return None
        return 1 if up > dn else -1


def _disabled(key, disp_now):
    return disp_now in lmu_setup.HIDDEN or disp_now in ("Non-adjustable", "N/A")


# ---------------------------------------------------------------- os CDA Safe -> Aggressive
def cda_axis(vehicle: str, folder: str | None, race: bool) -> dict:
    """Kierunek indeksu Safe -> Aggressive dla kluczy, ktore CDA zmienia (ten tor, to auto)."""
    lib = [e for e in lmu_setup.library() if lmu_setup.same_vehicle(e["vehicle"], vehicle)
           and (not folder or e["folder"].lower() == folder.lower())]
    kind = "Race" if race else "Quali"

    def pick(word):
        c = [e for e in lib if re.search(rf"\b{kind}\b.*\b{word}\b", e["name"], re.I)
             and e["name"].upper().startswith("CDA")]
        return c[0] if c else None
    safe, agg = pick("Safe") or pick("Balanced"), pick("Aggressive")
    if not safe or not agg:
        return {}
    out = {}
    for k in lmu_setup.diff_raw(safe["raw"], agg["raw"]):
        try:
            out[k] = 1 if int(agg["raw"][k]) > int(safe["raw"][k]) else -1
        except ValueError:
            pass
    return out


# ---------------------------------------------------------------- propozycja
def recommend(prof: dict, setup_text: str, extra_dirs=(), folder=None, base_name: str = "") -> dict:
    ps = lmu_setup.parse(setup_text)
    vehicle = ps["vehicle"]
    table = KeyTable(vehicle, extra_dirs)
    symptoms = diagnose(prof)
    adj = _style_weights(prof["style"])
    score, why = {}, {}
    for s in symptoms:
        rules = RULES.get((s["phase"], s["kind"], s["class"])) or RULES.get((s["phase"], s["kind"], "any"), [])
        for act, w in rules:
            v = s["sev"] * s["w"] * w * adj.get(act, 1.0)
            score[act] = score.get(act, 0.0) + v
            why.setdefault(act, []).append(
                f"{'understeer' if s['kind'] == 'US' else 'oversteer'} {abs(s['bal']):.1f}° "
                f"{PHASE_LABEL[s['phase']]} of {s['class']} corners")
    # przeciwne dzialania sie znosza
    net = {}
    for a, v in score.items():
        o = OPPOSITE.get(a)
        net[a] = v - score.get(o, 0.0) if o else v
    race = not re.search(r"quali", base_name, re.I)
    axis = cda_axis(vehicle, folder, race)
    recs, used_keys = [], set()
    for act, v in sorted(net.items(), key=lambda kv: -kv[1]):
        if v < MIN_SCORE or len(recs) >= MAX_CHANGES:
            continue
        keys, label = ACTIONS[act]
        changes, problem = [], None
        for key, qty, direction in keys:
            raw = ps["raw"].get(key)
            disp_now = ps["values"].get(key)
            if raw is None or not raw.lstrip("-").isdigit():
                problem = "not in this setup"
                break
            if _disabled(key, disp_now):
                problem = f"not adjustable ({disp_now})"
                break
            sg = table.sign(key, qty)
            if sg is None:
                problem = "direction unknown for this car (too few saved setups)"
                break
            cur = int(raw)
            new = cur + direction * sg
            known = table.known(key)
            if new < 0:
                problem = "already at the limit"
                break
            sec = key.split(".", 1)[0]
            wheel = {"FRONTLEFT": " FL", "FRONTRIGHT": " FR", "REARLEFT": " RL", "REARRIGHT": " RR"}.get(sec, "")
            changes.append({"key": key, "label": lmu_setup.label(key.split(".", 1)[1]) + wheel,
                            "old": cur, "new": new, "old_disp": table.disp(key, cur) or disp_now,
                            "new_disp": table.disp(key, new) or table.approx(key, new) or f"index {new}",
                            "seen": new in known})
        if problem:
            recs.append({"action": act, "label": label, "score": v, "why": why.get(act, []),
                         "skip": problem, "changes": []})
            continue
        if any(c["key"] in used_keys for c in changes):
            continue
        used_keys.update(c["key"] for c in changes)
        cda = None
        for c in changes:
            if c["key"] in axis:
                cda = "same as CDA Safe→Aggressive" if (c["new"] - c["old"]) * axis[c["key"]] > 0 \
                    else "same as CDA Aggressive→Safe"
        recs.append({"action": act, "label": label, "score": v, "why": why.get(act, []),
                     "changes": changes, "cda": cda, "skip": None,
                     "confidence": "high" if v > 0.6 else ("medium" if v > 0.3 else "low")})
    return {"vehicle": vehicle, "symptoms": symptoms, "recs": recs,
            "notes": driver_notes(prof, symptoms) + tyre_notes(prof) + ride_notes(prof)}


def driver_notes(prof, symptoms) -> list[str]:
    out = []
    st = prof["style"]
    ex_os = any(s["phase"] == "exit" and s["kind"] == "OS" for s in symptoms)
    if (st.get("tc_exit") or 0) > 0.15:
        out.append("Driving: TC is busy on exit"
                   + (" and the rear steps out" if ex_os else "")
                   + " - try a later, more progressive throttle ramp before adding TC.")
    if (st.get("trail") or 0) < 0.05 and any(s["phase"] == "entry" and s["kind"] == "US" for s in symptoms):
        out.append("Driving: entry understeer with no trail braking - carry a little brake to the apex "
                   "to load the front; this may fix it without a setup change.")
    return out


def tyre_notes(prof) -> list[str]:
    out = []
    for w, name in (("fl", "front left"), ("fr", "front right"), ("rl", "rear left"), ("rr", "rear right")):
        t = prof["tyres"].get(w)
        if not t or t.get("t_in") is None:
            continue
        k = lambda x: x - 273.15 if x > 200 else x
        ti, tm, to = k(t["t_in"]), k(t["t_mid"]), k(t["t_out"])
        spread = ti - to
        if spread > 12:
            out.append(f"Tyres {name}: inner {spread:.0f}°C hotter than outer - camber could come down 1 step.")
        elif spread < 2:
            out.append(f"Tyres {name}: inner only {spread:.0f}°C hotter than outer - more negative camber may help.")
        mid_dev = tm - (ti + to) / 2
        if mid_dev > 8:
            out.append(f"Tyres {name}: centre {mid_dev:.0f}°C hotter than edges - pressure may be too high.")
        elif mid_dev < -8:
            out.append(f"Tyres {name}: centre {-mid_dev:.0f}°C cooler than edges - pressure may be too low.")
    return out


def ride_notes(prof) -> list[str]:
    r = prof.get("ride") or {}
    out = []
    if r.get("bottom", 0) > 10:
        out.append(f"Ride: the floor touches the track (front min {r.get('min_f', 0):.1f} cm, "
                   f"~{r.get('bottom', 0):.0f} samples/lap near 0) - consider front ride height +1 "
                   "or a stiffer 3rd spring.")
    return out


# ---------------------------------------------------------------- zapis
def apply(setup_text: str, changes: list[dict], note: str = "") -> str:
    """Nowy tekst .svm: zmienione indeksy (sekcja + klucz), opis po // z tabeli, gdy znany."""
    want = {c["key"]: c for c in changes}
    out, sec = [], ""
    for line in setup_text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s[1:-1]
        elif "=" in s and not s.startswith("//"):
            k = s.split("=", 1)[0]
            c = want.get(f"{sec}.{k}")
            if c:
                disp = c["new_disp"] if c.get("seen") else ""
                line = f"{k}={c['new']}" + (f"//{disp}" if disp else "")
        out.append(line)
    if note:
        # komentarz pod naglowkiem (VehicleClassSetting / UpgradeSetting musza zostac na gorze)
        i = next((n for n, l in enumerate(out) if l.startswith("[")), len(out))
        out.insert(i, "// " + note.replace("≈", "~").replace("→", "->").encode("ascii", "replace").decode())
    return "\n".join(out) + ("\n" if setup_text.endswith("\n") else "")


def base_text(session_setup: Path) -> tuple[str, str]:
    """Tekst bazowy do modyfikacji + jego nazwa. Setup z pliku gry (online) nie ma ulepszen auta
    ani sciezki VEH - wtedy bierzemy oryginalny plik z Settings, jesli to ten sam setup."""
    text = Path(session_setup).read_text(encoding="utf-8", errors="ignore")
    ps = lmu_setup.parse(text)
    name, n, folder = lmu_setup.identify(ps)
    if name:
        for e in lmu_setup.library():
            if e["name"] == name and e["folder"] == folder:
                lib_text = Path(e["path"]).read_text(encoding="utf-8", errors="ignore")
                if n == 0:
                    return lib_text, name
                # ten sam setup z kilkoma zmianami: plik z Settings + indeksy z sesji
                diffs = lmu_setup.diff_raw(ps["raw"], e["raw"])
                ch = [{"key": k, "new": ps["raw"][k], "new_disp": ps["values"].get(k, ""), "seen": True}
                      for k in diffs]
                return apply(lib_text, ch), f"{name} + {n} changes"
    return text, "custom setup"


def save(text: str, track_folder: Path, base_name: str) -> Path:
    base = re.sub(r"^ENG\d+\s+", "", base_name).replace(" + ", " ")
    base = re.sub(r"\s+\d+ changes$", "", base)
    base = re.sub(r'[<>:"/\\|?*]', "_", base)[:80]
    n = 1
    while (Path(track_folder) / f"ENG{n} {base}.svm").exists():
        n += 1
    p = Path(track_folder) / f"ENG{n} {base}.svm"
    p.write_bytes(text.encode("utf-8"))   # LF jak pliki z gry
    lmu_setup._lib_list = (0.0, [])
    return p


def note_for(recs) -> str:
    ch = "; ".join(f"{c['label']} {c['old_disp']} -> {c['new_disp']}" for r in recs for c in r["changes"])
    return f"LMU Telemetry setup engineer {datetime.now():%Y-%m-%d %H:%M}: {ch}"


# ---------------------------------------------------------------- wariant na deszcz
# Brak gotowych setupow na mokro: wariant budowany z suchego setupu wedlug klasycznych zasad
# (mniej sztywnosci = wiecej mechanicznej przyczepnosci, wiecej docisku i stabilnosci, wiecej TC,
# mniejsze cisnienie hamowania - LMP2 nie ma ABS, wyzsze zawieszenie na kaluze). Z internetu
# (Coach Dave Academy, LMP2): cisnienie na goraco na deszczowkach 29.5-30.5 psi (sucho 27.5-28) -
# indeksow cisnienia nie znamy (wszystkie setupy maja minimum), wiec to idzie do uwag.
# "light" = mokro / przesychajacy tor (tylko elektronika, hamulce, skrzydlo),
# "wet" = pelny deszcz.
#   (dzialanie, klucze, wielkosc, kierunek, krokow light, krokow wet)
WET_RULES = [
    ("more rear wing", ["REARWING.RWSetting"], "index", +1, 1, 2),
    ("more TC", ["CONTROLS.TractionControlMapSetting"], "index", +1, 1, 2),
    ("more TC power cut", ["CONTROLS.TCPowerCutMapSetting"], "index", +1, 1, 2),
    ("less brake pressure (no lock-ups)", ["CONTROLS.BrakePressureSetting"], "value", -1, 3, 6),
    ("brake ducts more closed", ["BODYAERO.BrakeDuctSetting", "BODYAERO.BrakeDuctRearSetting"], "index", +1, 1, 2),
    ("softer front anti-roll bar", ["SUSPENSION.FrontAntiSwaySetting"], "index", -1, 0, 1),
    ("softer rear anti-roll bar", ["SUSPENSION.RearAntiSwaySetting"], "index", -1, 0, 1),
    ("softer springs", [f"{w}.SpringSetting" for w in ("FRONTLEFT", "FRONTRIGHT", "REARLEFT", "REARRIGHT")],
     "index", -1, 0, 1),
    ("softer slow bump", [f"{w}.SlowBumpSetting" for w in ("FRONTLEFT", "FRONTRIGHT", "REARLEFT", "REARRIGHT")],
     "index", -1, 0, 1),
    ("softer slow rebound", [f"{w}.SlowReboundSetting" for w in ("FRONTLEFT", "FRONTRIGHT", "REARLEFT", "REARRIGHT")],
     "index", -1, 0, 1),
    ("higher ride height (standing water)", [f"{w}.RideHeightSetting" for w in ("FRONTLEFT", "FRONTRIGHT", "REARLEFT", "REARRIGHT")],
     "value", +1, 0, 2),
    ("more diff preload (stability)", ["DRIVELINE.DiffPreloadSetting"], "value", +1, 0, 2),
    ("less diff power lock (smoother on throttle)", ["DRIVELINE.DiffPowerSetting"], "lock", -1, 0, 1),
]
WET_NOTES = [
    "Tyres: pick WET in the garage / pit menu (the setup file keeps the dry compound).",
    "Pressures: wet tyres run cooler - aim for about 29.5-30.5 psi (203-210 kPa) hot, vs 27.5-28 psi in "
    "the dry (Coach Dave Academy, LMP2). Check hot pressures after 3-4 laps and raise cold pressure if low.",
    "Drying track: wet tyres overheat fast - switch to slicks early, or run through puddles to cool them.",
    "Driving: smooth inputs, brake in a straight line, avoid the dry racing line (rubber is slippery when "
    "wet) - take a wider line where the grip is.",
]


def _closest_known(table, key, cur, want_step, qty):
    """Indeks o `want_step` krokow w strone wielkosci, przyciety do zakresu widzianego w setupach
    tego auta (poza nim gra i tak by przycinala, a my nie znamy opisu)."""
    sg = table.sign(key, qty)
    if sg is None:
        return None
    target = cur + want_step * sg
    known = table.known(key)
    if len(known) >= 2:
        target = max(min(known), min(max(known), target))
    return target if target >= 0 else None


def wet_variant(setup_text: str, level: str = "wet", extra_dirs=()) -> tuple[list[dict], list[str]]:
    """Zmiany dla wariantu deszczowego (level: 'light' / 'wet') + uwagi."""
    ps = lmu_setup.parse(setup_text)
    table = KeyTable(ps["vehicle"], extra_dirs)
    changes, skipped = [], []
    for label, keys, qty, direction, n_light, n_wet in WET_RULES:
        n = n_light if level == "light" else n_wet
        if not n:
            continue
        for key in keys:
            raw, disp = ps["raw"].get(key), ps["values"].get(key)
            if raw is None or not raw.lstrip("-").isdigit() or _disabled(key, disp):
                continue
            cur = int(raw)
            new = _closest_known(table, key, cur, direction * n, qty)
            if new is None or new == cur:
                skipped.append(f"{label}: {lmu_setup.label(key.split('.', 1)[1])} already at the limit")
                continue
            sec = key.split(".", 1)[0]
            wheel = {"FRONTLEFT": " FL", "FRONTRIGHT": " FR", "REARLEFT": " RL", "REARRIGHT": " RR"}.get(sec, "")
            same = disp == raw and not table.known(key)         # opis = indeks (np. mapa TC)
            changes.append({"key": key, "why": label, "label": lmu_setup.label(key.split(".", 1)[1]) + wheel,
                            "old": cur, "new": new, "old_disp": table.disp(key, cur) or disp,
                            "new_disp": str(new) if same else
                            (table.disp(key, new) or table.approx(key, new) or f"index {new}"),
                            "seen": new in table.known(key)})
    return changes, WET_NOTES + sorted(set(skipped))


def save_wet(text: str, track_folder: Path, base_name: str, level: str) -> Path:
    base = re.sub(r"^(ENG\d+|WET|DAMP)\s+", "", base_name)
    base = re.sub(r"\s*\+\s*\d+ changes$", "", base)
    base = re.sub(r'[<>:"/\|?*]', "_", base)[:80]
    p = Path(track_folder) / f"{'DAMP' if level == 'light' else 'WET'} {base}.svm"
    p.write_bytes(text.encode("utf-8"))
    lmu_setup._lib_list = (0.0, [])
    return p

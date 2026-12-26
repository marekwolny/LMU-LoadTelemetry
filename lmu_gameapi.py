"""Dane, ktore gra podaje sama: prognoza czasu postoju, pogoda, zapas opon i uszkodzenia zawieszenia.

Le Mans Ultimate ma na Twoim komputerze lokalna strone (127.0.0.1:6397), z ktorej korzysta jej wlasny
interfejs. To nieoficjalne zrodlo: po aktualizacji gry pola moga zniknac, wiec kazde jest opcjonalne.
Tylko odczyt (GET) i tylko adresy z PATHS. Inny projekt opisal zawieszenie gry przy probach zapisu.
Nic nie wychodzi poza ten komputer.
"""

from __future__ import annotations

import json
import urllib.request

BASE = "http://127.0.0.1:6397"
PATHS = {"stop": "/rest/strategy/pitstop-estimate",
         "weather": "/rest/sessions/weather",
         "tyres": "/rest/garage/UIScreen/TireManagement",
         # to samo jest w RepairAndRefuel, ale odczyt tamtego adresu odswieza w grze menu postoju
         "wear": "/rest/garage/UIScreen/DriverHandOffStintEnd"}
NODES = ("START", "NODE_25", "NODE_50", "NODE_75", "FINISH")
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def get(what: str, timeout=1.5):
    """Odpowiedz gry albo None (gra wylaczona, inny format, brak odpowiedzi)."""
    try:
        with _open(BASE + PATHS[what], timeout=timeout) as r:
            return json.loads(r.read(4_000_000).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None


def _num(d, *keys):
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return float(d) if isinstance(d, (int, float)) and not isinstance(d, bool) else None


def stop(data) -> dict | None:
    """Sekundy: {"total", "fuel", "tyres", "damage", "swap"}; fuel = dluzsze z paliwa i energii."""
    total = _num(data, "total")
    if total is None:
        return None
    n = lambda k: _num(data, k) or 0.0
    return {"total": total, "fuel": max(n("fuel"), n("ve")), "tyres": n("tires"), "damage": n("damage"),
            "swap": n("driverSwap")}


def weather(data, session="RACE") -> list[dict]:
    """[{"at": 0..1 czesc sesji, "rain": 0..100 %, "temp": C}]"""
    out = []
    for i, node in enumerate(NODES):
        rain = _num(data, session, node, "WNV_RAIN_CHANCE", "currentValue")
        if rain is not None:
            out.append({"at": i / 4, "rain": rain, "temp": _num(data, session, node, "WNV_TEMPERATURE", "currentValue")})
    return out


def tyres(data) -> dict | None:
    """{"new": nowe opony, "max": wszystkie, "tank": bak [L]}; brak pola = None."""
    if not isinstance(data, dict):
        return None
    use, part = _num(data, "expectedUsage", "fuelConsumption"), _num(data, "expectedUsage", "fuelFractionPerLap")
    out = {"new": _num(data, "tireInventory", "newTires"), "max": _num(data, "tireInventory", "maxAvailableTires"),
           "tank": use / part if use and part else None}
    return out if any(v is not None for v in out.values()) else None


def suspension(data) -> list[float] | None:
    """Uszkodzenie zawieszenia kazdego kola (LP, PP, LT, PT): 0 = cale, 1 = zniszczone."""
    w = data.get("wearables") if isinstance(data, dict) else None
    v = w.get("suspension") if isinstance(w, dict) else None
    if not isinstance(v, list) or len(v) != 4:
        return None
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1 for x in v):
        return None
    return [float(x) for x in v]


def read() -> dict:
    return {"stop": stop(get("stop")), "weather": weather(get("weather")), "tyres": tyres(get("tyres"))}

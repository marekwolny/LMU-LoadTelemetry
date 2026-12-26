"""Aktualizacje zainstalowanej aplikacji z GitHub Releases.

Sprawdza najnowsze wydanie, pobiera instalator w tle, porownuje SHA-256 z podanym przez GitHub
i uruchamia go po zamknieciu programu. Do sieci idzie tylko pytanie o wydanie i pobranie pliku.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

import lmu_paths
from lmu_version import VERSION

PAGE = "https://github.com/marekwolny/LMU-LoadTelemetry/releases/latest"
FEED = "https://api.github.com/repos/marekwolny/LMU-LoadTelemetry/releases/latest"
FOLDER = lmu_paths.HOME / "updates"
ASSET = re.compile(r"LMU-LoadTelemetry-Setup-[\d.]+\.exe")
TIMEOUT = 20


class Stopped(Exception):
    """Pobieranie przerwane (np. zaczelo sie nagrywanie)."""


def parse(version: str) -> tuple[int, ...]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version.strip())
    if not m:
        raise ValueError(f"unexpected version: {version!r}")
    return tuple(map(int, m.groups()))


def _open(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": f"LMU-LoadTelemetry/{VERSION}"})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def check(current: str = VERSION) -> dict | None:
    """Nowsze wydanie: {version, name, url, sha256}; None = mamy najnowsze."""
    feed = os.environ.get("LMU_UPDATE_FEED") or FEED        # zmienna tylko do testow
    with _open(feed) as r:
        rel = json.load(r)
    if parse(rel["tag_name"]) <= parse(current):
        return None
    for a in rel.get("assets", []):
        if ASSET.fullmatch(a["name"]):
            algo, _, digest = (a.get("digest") or "").partition(":")
            if algo != "sha256" or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                raise ValueError("the release has no checksum")
            url = a["browser_download_url"]
            if feed == FEED and not url.startswith("https://github.com/"):
                raise ValueError(f"unexpected download address: {url}")
            return {"version": rel["tag_name"].lstrip("v"), "name": a["name"], "url": url,
                    "sha256": digest.lower()}
    raise ValueError("the release has no installer")


def _sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(new: dict, stop=lambda: False) -> Path:
    """Sprawdzony instalator na dysku; niepelny albo zmieniony plik nigdy nie dostaje nazwy .exe."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    target = FOLDER / new["name"]
    if target.exists() and _sha256(target) == new["sha256"]:
        return target
    part = target.with_suffix(".part")
    try:
        with _open(new["url"]) as r, open(part, "wb") as f:
            while chunk := r.read(1 << 18):
                if stop():
                    raise Stopped
                f.write(chunk)
        if _sha256(part) != new["sha256"]:
            raise ValueError("the downloaded file has a wrong checksum")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


def clean(current: str = VERSION):
    """Usuwa instalatory, ktore juz nie beda potrzebne."""
    for p in FOLDER.glob("LMU-LoadTelemetry-Setup-*.exe"):
        try:
            if parse(p.stem.rsplit("-", 1)[1]) <= parse(current):
                p.unlink()
        except (ValueError, OSError):
            pass


def install(setup: Path, relaunch: bool):
    """Instalator czeka na zamkniecie programu; gdy sie nie doczeka, niczego nie zmienia."""
    subprocess.Popen([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
                      f"/RELAUNCH={int(relaunch)}", f"/LOG={FOLDER / 'install.log'}"],
                     cwd=str(FOLDER), close_fds=True)

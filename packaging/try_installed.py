"""Proba zainstalowanej aplikacji na Windows (CI): instalacja, praca w tle, automatyczna aktualizacja.

Oczekuje w dist/ instalatora biezacej wersji, w dist/newer/ instalatora "99.0.0" z dodatkowym plikiem,
a w dist/published/ instalatora z ostatniego wydania.
UWAGA: instaluje i odinstalowuje aplikacje na tym komputerze.
"""

from __future__ import annotations

import ctypes
import functools
import hashlib
import http.server
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lmu_version import VERSION

if not os.environ.get("CI"):
    sys.exit("This script installs and removes the app: run it in CI only.")

NAME = "LMU LoadTelemetry"
LOCAL = Path(os.environ["LOCALAPPDATA"])
APP = LOCAL / "Programs" / NAME
EXE = APP / f"{NAME}.exe"
HOME = LOCAL / NAME
NEW_FILE = APP / "_internal" / "update_test.txt"
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER"]
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E0A3C52-7B1D-4E57-9C41-2F4B7D8A9E10}_is1"
user32 = ctypes.windll.user32


def installed_version():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL) as k:
            return winreg.QueryValueEx(k, "DisplayVersion")[0]
    except OSError:
        return None


def wait(what, check, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            print("ok:", what, flush=True)
            return
        time.sleep(0.3)
    for log in (HOME / "updates" / "install.log", data / "lmu_app_error.log"):
        if log.exists():
            print(f"--- {log}\n{log.read_text(encoding='utf-8', errors='replace')[-4000:]}")
    sys.exit(f"FAILED: {what}")


def window():
    return user32.FindWindowW("TkTopLevel", "LMU Telemetry")


def setup_running():
    """Uchwyt trzeba zamknac: otwarty sam podtrzymuje blokade i instalator "nigdy sie nie konczy"."""
    k = ctypes.windll.kernel32
    k.OpenMutexW.restype = ctypes.c_void_p
    h = k.OpenMutexW(0x00100000, False, "LMULoadTelemetrySetup")
    if h:
        k.CloseHandle(ctypes.c_void_p(h))
    return bool(h)


def close_window():
    user32.PostMessageW(window(), 0x0010, 0, 0)     # WM_CLOSE, jak klikniecie X


def run(*args):
    p = subprocess.run([EXE, "-u", *map(str, args)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    print(f"--- {args[0]} rc={p.returncode}\n{p.stdout[-1500:]}{p.stderr[-1500:]}", flush=True)
    return p


# --- dane z "wczesniejszej wersji" w osobnym folderze
data = Path(tempfile.mkdtemp()) / "Stare nagrania ąę"
shutil.copytree(ROOT / "records_demo", data / "records")
for f in list((data / "records").iterdir()):        # drugie nagranie z tego samego toru
    shutil.copy(f, f.with_name(f.name.replace("20261103", "20261104")))
(data / "lmu_app_settings.json").write_text('{"player": "Tester"}', encoding="utf-8")
HOME.mkdir(parents=True, exist_ok=True)
(HOME / "data_folder.txt").write_text(str(data), encoding="utf-8")
before = {p.name: p.read_bytes() for p in (data / "records").iterdir()}
rec = next((data / "records").glob("*.csv.gz"))

setup = ROOT / "dist" / f"LMU-LoadTelemetry-Setup-{VERSION}.exe"
built = (ROOT / "dist" / NAME / f"{NAME}.exe").read_bytes()
# najpierw opublikowane wydanie, na nie ta wersja: tak instaluje ja uzytkownik, takze przy tym samym numerze
for old in (ROOT / "dist" / "published").glob("LMU-LoadTelemetry-Setup-*.exe"):
    subprocess.run([old, *SILENT], check=True, timeout=180)
    wait(f"published {old.name} installed", lambda: EXE.exists() and EXE.read_bytes() != built, 5)
subprocess.run([setup, *SILENT], check=True, timeout=180)
wait("installed", lambda: installed_version() == VERSION and EXE.read_bytes() == built and not NEW_FILE.exists(), 5)
for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "python/LICENSE.txt"):
    assert (EXE.parent / "_internal" / "licenses" / name).exists(), name

# --- praca w tle: te same polecenia, ktore wydaje okno
p = run("analyze.py", rec, "--out", data / "analysis" / "x")
assert p.returncode == 0 and p.stdout.strip(), "analysis"
assert (data / "analysis" / "x" / "report.html").exists(), "HTML report"
# analiza toru: kilka nagran liczy sie w kilku procesach tego samego exe, zaden nie moze otworzyc okna
p = run("track_analysis.py", "--track", "Demo Raceway (SYNTHETIC)", "--player", "Demo_Mid", "--out", data / "analysis" / "t")
assert p.returncode == 0 and (data / "analysis" / "t" / "summary.json").exists(), "track analysis"
assert not window(), "a background process opened a window"
# proces liczacy w tle: tak okno czyta nagrania
p = subprocess.run([EXE, "-u", "lmu_work.py"], capture_output=True, timeout=120, input=pickle.dumps(
    ("lmu_laps", "cached", (str(rec), str(data / "analysis" / "_laps"), 4000.0))))
print("--- lmu_work.py", p.returncode, len(p.stdout), p.stderr[-1500:], flush=True)
ok, laps = pickle.loads(p.stdout)
assert ok and laps, "background reader"
p = run("to_motec.py", rec, "--out", data / "motec")
assert p.returncode == 0 and "[OK]" in p.stdout, "MoTeC"
p = run("record.py", "--probe-seconds", "1")
assert "LMU" in p.stdout, "recorder output"
# panele VR: okna sie otwieraja, a zamykaja same, gdy zniknie aplikacja (koniec wejscia)
vr = subprocess.Popen([EXE, "-u", "vr_panel.py", "--demo", "--parent"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
for title in ("LMU VR Dash", "LMU VR Delta", "LMU VR Tyres", "LMU VR Car"):
    wait(title, lambda: user32.FindWindowW("TkTopLevel", title), 20)
vr.stdin.close()
assert vr.wait(15) == 0, "VR panels"
p = run("lmu_gamerec.py")
assert "duckdb: ok" in p.stdout, "duckdb"

# --- automatyczna aktualizacja: okno samo pobiera, instaluje sie po zamknieciu
newer = ROOT / "dist" / "newer"
new = newer / "LMU-LoadTelemetry-Setup-99.0.0.exe"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(newer)))
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}/"
(newer / "latest.json").write_text(json.dumps({"tag_name": "v99.0.0", "assets": [{
    "name": new.name, "browser_download_url": url + new.name,
    "digest": "sha256:" + hashlib.sha256(new.read_bytes()).hexdigest()}]}))
env = dict(os.environ, LMU_UPDATE_FEED=url + "latest.json")
subprocess.Popen([EXE], env=env)
wait("window opened", window)
wait("update downloaded", (HOME / "updates" / new.name).exists)
time.sleep(2)
assert not NEW_FILE.exists(), "nothing may change while the app is open"
close_window()
wait("updated after closing", lambda: installed_version() == "99.0.0" and NEW_FILE.exists(), 90)
wait("installer finished", lambda: not setup_running(), 30)
assert not window(), "closing the app must not reopen it"

# --- "Uruchom ponownie i zaktualizuj": instalator czeka na zamkniecie i otwiera okno
NEW_FILE.unlink()
quiet = dict(os.environ, LMU_UPDATE_FEED="http://127.0.0.1:9/none")
subprocess.Popen([EXE, "--updated"], env=quiet)
wait("window opened again", window)
upd = subprocess.Popen([new, *SILENT, "/RELAUNCH=1"], env=quiet)
time.sleep(6)
assert upd.poll() is None and not NEW_FILE.exists(), "the installer must wait for the app"
close_window()
upd.wait(90)
assert NEW_FILE.exists(), "updated after waiting"
wait("window reopened by the installer", window)
close_window()
wait("window closed", lambda: not window(), 15)
time.sleep(2)

# --- dane nietkniete, takze po odinstalowaniu
subprocess.run([APP / "unins000.exe", *SILENT[:3]], check=True, timeout=120)
wait("uninstalled", lambda: installed_version() is None and not EXE.exists(), 60)
after = {p.name: p.read_bytes() for p in (data / "records").iterdir() if p.name in before}
assert after == before, "recordings changed"
assert json.loads((data / "lmu_app_settings.json").read_text(encoding="utf-8"))["player"] == "Tester", "settings"
assert not (data / "lmu_app_error.log").exists(), "the app logged an error"
print("all good")

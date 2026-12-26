# Budowanie:  python -m PyInstaller packaging/app.spec --noconfirm   ->  dist/LMU LoadTelemetry/
import sys
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from lmu_version import VERSION

NAME = "LMU LoadTelemetry"
numbers = (*map(int, VERSION.split(".")), 0)
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("ProductName", NAME), StringStruct("FileDescription", NAME),
        StringStruct("FileVersion", VERSION), StringStruct("ProductVersion", VERSION)])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])])])

# wszystkie moduly z folderu glownego: czesc z nich lmu_start.py uruchamia po nazwie
modules = [p.stem for p in ROOT.glob("*.py")]
a = Analysis(
    [str(ROOT / "lmu_start.py")],
    pathex=[str(ROOT)],
    hiddenimports=[*modules, "duckdb"],
    datas=[(str(ROOT / "report_template.html"), "."), (str(ROOT / "packaging" / "app.ico"), "."),
           (str(ROOT / "LICENSE"), "licenses"), (str(ROOT / "THIRD_PARTY_NOTICES.md"), "licenses"),
           (str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/python"),
           *copy_metadata("duckdb")],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name=NAME, console=False, upx=False,
          icon=str(ROOT / "packaging" / "app.ico"), version=info)
COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)

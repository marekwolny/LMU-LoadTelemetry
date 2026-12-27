"""Virtual brake output (vJoy) and physical pedal input (Windows joystick API).

No extra Python packages: vJoyInterface.dll and winmm.dll through ctypes.

vJoy (driver, install yourself): https://github.com/BrunnerInnovation/vJoy/releases (2.2.2.0, signed)
After installing, device 1 must have the chosen axis enabled (vJoyConf, default: all axes on).
"""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from pathlib import Path

AXES = {"X": 0x30, "Y": 0x31, "Z": 0x32, "RX": 0x33, "RY": 0x34, "RZ": 0x35,
        "SL0": 0x36, "SL1": 0x37}
VJD_STAT = {0: "owned by this program", 1: "free", 2: "busy (used by another program)",
            3: "missing (not configured in vJoyConf)", 4: "unknown"}
DLL_PATHS = [
    r"C:\Program Files\vJoy\x64\vJoyInterface.dll",
    r"C:\Program Files\vJoy\vJoyInterface.dll",
    r"C:\Program Files (x86)\vJoy\x64\vJoyInterface.dll",
]


class VJoyError(RuntimeError):
    pass


def find_dll() -> Path | None:
    env = os.environ.get("VJOY_DLL")
    for p in ([env] if env else []) + DLL_PATHS:
        if p and Path(p).exists():
            return Path(p)
    return None


class VJoy:
    """One axis of one vJoy device, value 0..1."""

    def __init__(self, device=1, axis="Z"):
        self.device = int(device)
        self.usage = AXES[axis.upper()]
        self.axis = axis.upper()
        p = find_dll()
        if not p:
            raise VJoyError("vJoy is not installed (vJoyInterface.dll not found). Install "
                            "vJoy 2.2.2.0 from github.com/BrunnerInnovation/vJoy/releases")
        self.dll = ctypes.WinDLL(str(p))
        d = self.dll
        d.vJoyEnabled.restype = wintypes.BOOL
        d.GetVJDStatus.argtypes = [wintypes.UINT]
        d.GetVJDStatus.restype = ctypes.c_int
        d.AcquireVJD.argtypes = [wintypes.UINT]
        d.AcquireVJD.restype = wintypes.BOOL
        d.RelinquishVJD.argtypes = [wintypes.UINT]
        d.GetVJDAxisExist.argtypes = [wintypes.UINT, wintypes.UINT]
        d.GetVJDAxisExist.restype = wintypes.BOOL
        d.GetVJDAxisMax.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_long)]
        d.GetVJDAxisMin.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_long)]
        d.SetAxis.argtypes = [ctypes.c_long, wintypes.UINT, wintypes.UINT]
        d.SetAxis.restype = wintypes.BOOL
        if not d.vJoyEnabled():
            raise VJoyError("vJoy driver is installed but not enabled (run vJoyConf → Enable vJoy)")
        self.acquired = False
        lo, hi = ctypes.c_long(0), ctypes.c_long(0)
        self.lo, self.hi = 0, 32767
        if d.GetVJDAxisMin(self.device, self.usage, ctypes.byref(lo)):
            self.lo = lo.value
        if d.GetVJDAxisMax(self.device, self.usage, ctypes.byref(hi)) and hi.value > self.lo:
            self.hi = hi.value

    def status(self) -> str:
        return VJD_STAT.get(self.dll.GetVJDStatus(self.device), "unknown")

    def acquire(self):
        st = self.dll.GetVJDStatus(self.device)
        if st not in (0, 1):
            raise VJoyError(f"vJoy device {self.device}: {VJD_STAT.get(st, st)}")
        if not self.dll.GetVJDAxisExist(self.device, self.usage):
            raise VJoyError(f"vJoy device {self.device} has no {self.axis} axis (enable it in vJoyConf)")
        if st == 1 and not self.dll.AcquireVJD(self.device):
            raise VJoyError(f"could not acquire vJoy device {self.device}")
        self.acquired = True
        self.set(0.0)
        return self

    def set(self, x: float):
        x = 0.0 if x != x else max(0.0, min(1.0, x))
        self.dll.SetAxis(int(self.lo + x * (self.hi - self.lo)), self.device, self.usage)

    def release(self):
        if self.acquired:
            try:
                self.set(0.0)
            finally:
                self.dll.RelinquishVJD(self.device)
                self.acquired = False

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *e):
        self.release()


def reset_axis(device=1, axis="Z"):
    """Put the brake axis back to 0 (after a crash or a killed process)."""
    try:
        v = VJoy(device, axis)
        if v.dll.GetVJDStatus(v.device) == 1:
            v.acquire()
            v.release()
            return True
    except Exception:
        pass
    return False


# ------------------------------------------------------------------ physical pedal (winmm)
class _JOYCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("szPname", ctypes.c_wchar * 32),
                ("wXmin", wintypes.UINT), ("wXmax", wintypes.UINT), ("wYmin", wintypes.UINT),
                ("wYmax", wintypes.UINT), ("wZmin", wintypes.UINT), ("wZmax", wintypes.UINT),
                ("wNumButtons", wintypes.UINT), ("wPeriodMin", wintypes.UINT),
                ("wPeriodMax", wintypes.UINT), ("wRmin", wintypes.UINT), ("wRmax", wintypes.UINT),
                ("wUmin", wintypes.UINT), ("wUmax", wintypes.UINT), ("wVmin", wintypes.UINT),
                ("wVmax", wintypes.UINT), ("wCaps", wintypes.UINT), ("wMaxAxes", wintypes.UINT),
                ("wNumAxes", wintypes.UINT), ("wMaxButtons", wintypes.UINT),
                ("szRegKey", ctypes.c_wchar * 32), ("szOEMVxD", ctypes.c_wchar * 260)]


class _JOYINFOEX(ctypes.Structure):
    _fields_ = [(n, wintypes.DWORD) for n in (
        "dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos", "dwVpos",
        "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1", "dwReserved2")]


PEDAL_AXES = ("X", "Y", "Z", "R", "U", "V")
_winmm = ctypes.WinDLL("winmm") if os.name == "nt" else None


VJOY_VID_PID = (0x1234, 0xBEAD)


def _oem_name(vid, pid):
    """Product name Windows stores for a USB game controller (winmm only says
    'Microsoft PC-joystick driver' for every device)."""
    import winreg
    key = (r"System\CurrentControlSet\Control\MediaProperties\PrivateProperties\Joystick\OEM"
           rf"\VID_{vid:04X}&PID_{pid:04X}")
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key) as k:
                name = winreg.QueryValueEx(k, "OEMName")[0]
                if name:
                    return str(name)
        except OSError:
            continue
    return ""


def list_devices(include_vjoy=True):
    """[(index, name, axes)] of connected game controllers."""
    out = []
    if not _winmm:
        return out
    for i in range(16):
        c = _JOYCAPSW()
        if _winmm.joyGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)) != 0:
            continue
        if not include_vjoy and (c.wMid, c.wPid) == VJOY_VID_PID:
            continue
        j = _JOYINFOEX()
        j.dwSize, j.dwFlags = ctypes.sizeof(j), 0xFF
        if _winmm.joyGetPosEx(i, ctypes.byref(j)) == 0:
            name = _oem_name(c.wMid, c.wPid) or f"{c.szPname} (VID {c.wMid:04X} PID {c.wPid:04X})"
            out.append((i, name, c.wNumAxes))
    return out


def read_raw(index):
    j = _JOYINFOEX()
    j.dwSize, j.dwFlags = ctypes.sizeof(j), 0xFF
    if _winmm.joyGetPosEx(index, ctypes.byref(j)) != 0:
        return None
    return {"X": j.dwXpos, "Y": j.dwYpos, "Z": j.dwZpos, "R": j.dwRpos,
            "U": j.dwUpos, "V": j.dwVpos}


def read_buttons(index) -> int | None:
    """Pressed buttons as a bit mask (bit 0 = button 1); Windows reports the first 32 here."""
    j = _JOYINFOEX()
    j.dwSize, j.dwFlags = ctypes.sizeof(j), 0xFF
    if not _winmm or _winmm.joyGetPosEx(index, ctypes.byref(j)) != 0:
        return None
    return int(j.dwButtons)


class Pedal:
    """One axis of a physical controller, normalized with a calibration (rest, full)."""

    def __init__(self, index, axis, rest, full):
        self.index, self.axis = int(index), axis
        self.rest, self.full = float(rest), float(full)

    def read(self) -> float | None:
        r = read_raw(self.index)
        if r is None or self.full == self.rest:
            return None
        x = (r[self.axis] - self.rest) / (self.full - self.rest)
        return max(0.0, min(1.0, x))


def detect_axis(index, seconds=4.0, on_tick=None):
    """Press and release the brake pedal while this runs: returns (axis, rest, full)."""
    _i, axis, rest, full = detect_pedal([index], seconds, on_tick)
    return axis, rest, full


def detect_pedal(indices, seconds=4.0, on_tick=None):
    """Watch all given controllers at once for the whole time (press and release the brake):
    returns (index, axis, rest, full) of the axis that moved the most."""
    first = {i: read_raw(i) for i in indices}
    first = {i: r for i, r in first.items() if r is not None}
    if not first:
        raise RuntimeError("controller not readable")
    lo = {i: dict(r) for i, r in first.items()}
    hi = {i: dict(r) for i, r in first.items()}
    t = time.time()
    while time.time() - t < seconds:
        for i in first:
            r = read_raw(i)
            if r:
                for k, v in r.items():
                    lo[i][k], hi[i][k] = min(lo[i][k], v), max(hi[i][k], v)
        if on_tick:
            on_tick(time.time() - t)
        time.sleep(0.01)
    i, axis = max(((i, k) for i in first for k in PEDAL_AXES), key=lambda ik: hi[ik[0]][ik[1]] - lo[ik[0]][ik[1]])
    if hi[i][axis] - lo[i][axis] < 3000:
        raise RuntimeError("no axis moved — press the brake fully while detecting")
    rest = first[i][axis]
    full = lo[i][axis] if abs(lo[i][axis] - rest) > abs(hi[i][axis] - rest) else hi[i][axis]
    return i, axis, rest, full

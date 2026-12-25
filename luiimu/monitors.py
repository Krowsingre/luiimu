"""Per-monitor wallpapers through IDesktopWallpaper (documented, Windows 8 and later).

A thin ctypes adapter: no extra packages. Each call creates the COM object on the
calling thread (initialising COM as single-threaded there once), so it works from
each monitor's desktop worker thread.

Identity is the monitor's device path, never its number or model (plan v2 §7.2): two
identical screens stay separate, and a screen seen under a new path is new.

`MonitorBackend(path)` gives luiimu.desktop.Desktop the same small interface as
luiimu.windows, scoped to one monitor, so every monitor gets the same tested state
machine (backup, crash recovery, pausing after your own change) with its own record.
"""
from __future__ import annotations

import hashlib
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from .core import log

IS_WINDOWS = sys.platform == "win32"
DWPOS_FILL, DWPOS_SPAN = 4, 5


@dataclass(frozen=True)
class Monitor:
    path: str               # device path: the identity
    connected: bool         # GetMonitorRECT gave a non-empty rectangle
    left: int = 0
    top: int = 0
    width: int = 0
    height: int = 0


def folder_name(path: str) -> str:
    """A stable, file-system-safe folder name for a monitor's record."""
    return hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- the COM object

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                    ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]

        @classmethod
        def parse(cls, text: str) -> "_GUID":
            import uuid
            u = uuid.UUID(text)
            g = cls()
            g.Data1, g.Data2, g.Data3 = u.fields[0], u.fields[1], u.fields[2]
            g.Data4[:] = list(u.bytes[8:])
            return g

    CLSID_DesktopWallpaper = _GUID.parse("{C2CF3110-460E-4fc1-B9D0-8A1C0C9CC4BD}")
    IID_IDesktopWallpaper = _GUID.parse("{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}")
    _ole32 = ctypes.WinDLL("ole32")
    _ole32.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p, ctypes.c_uint32,
                                        ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
    _ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    _ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    HRESULT = ctypes.c_long
    # IDesktopWallpaper's methods in vtable order, after IUnknown's three.
    _METHODS = {
        "SetWallpaper": (3, [wintypes.LPCWSTR, wintypes.LPCWSTR]),
        "GetWallpaper": (4, [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]),
        "GetMonitorDevicePathAt": (5, [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]),
        "GetMonitorDevicePathCount": (6, [ctypes.POINTER(ctypes.c_uint)]),
        "GetMonitorRECT": (7, [wintypes.LPCWSTR, ctypes.POINTER(wintypes.RECT)]),
        "SetPosition": (10, [ctypes.c_int]),
        "GetPosition": (11, [ctypes.POINTER(ctypes.c_int)]),
        "GetStatus": (17, [ctypes.POINTER(ctypes.c_int)]),
    }


_local = threading.local()


class DesktopWallpaper:
    """IDesktopWallpaper, created on first use on this thread."""

    def __init__(self):
        if not getattr(_local, "com", False):
            _ole32.CoInitializeEx(None, 0x2)              # COINIT_APARTMENTTHREADED
            _local.com = True
        ptr = ctypes.c_void_p()
        hr = _ole32.CoCreateInstance(ctypes.byref(CLSID_DesktopWallpaper), None, 0x4,  # LOCAL
                                     ctypes.byref(IID_IDesktopWallpaper), ctypes.byref(ptr))
        if hr < 0 or not ptr.value:
            raise OSError(hr, "CoCreateInstance(DesktopWallpaper)")
        self._ptr = ptr
        vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                           ctypes.POINTER(ctypes.c_void_p))
        self._fn = {}
        for name, (index, args) in _METHODS.items():
            proto = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *args)
            self._fn[name] = proto(vtbl[index])
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        self._release = release

    def __del__(self):
        try:
            self._release(self._ptr)
        except Exception:                                  # noqa: BLE001
            pass

    def _call(self, name, *args):
        hr = self._fn[name](self._ptr, *args)
        if hr < 0:
            raise OSError(hr & 0xFFFFFFFF, f"IDesktopWallpaper.{name}")

    def _string(self, name, *args) -> str:
        out = ctypes.c_void_p()
        self._call(name, *args, ctypes.byref(out))
        try:
            return ctypes.wstring_at(out.value) if out.value else ""
        finally:
            _ole32.CoTaskMemFree(out)

    def monitors(self) -> list[Monitor]:
        count = ctypes.c_uint()
        self._call("GetMonitorDevicePathCount", ctypes.byref(count))
        out = []
        for i in range(count.value):
            path = self._string("GetMonitorDevicePathAt", i)
            rect = wintypes.RECT()
            try:
                self._call("GetMonitorRECT", path, ctypes.byref(rect))
                w, h = rect.right - rect.left, rect.bottom - rect.top
                out.append(Monitor(path, w > 0 and h > 0, rect.left, rect.top, w, h))
            except OSError:
                out.append(Monitor(path, False))             # detached
        return out

    def get(self, path: str) -> str:
        return self._string("GetWallpaper", path)

    def set(self, path: str, picture: str) -> None:
        self._call("SetWallpaper", path, picture)

    def position(self) -> int:
        v = ctypes.c_int()
        self._call("GetPosition", ctypes.byref(v))
        return v.value

    def set_position(self, value: int) -> None:
        self._call("SetPosition", value)


# ---------------------------------------------------------------- services

class Monitors:
    """What luiimu asks about screens. Off Windows there are none."""

    def list(self) -> list[Monitor]:
        if not IS_WINDOWS:
            return []
        try:
            return DesktopWallpaper().monitors()
        except OSError:
            log.exception("Could not list monitors")
            return []

    def backend(self, path: str) -> "MonitorBackend":
        return MonitorBackend(path)

    def position(self) -> int | None:
        if not IS_WINDOWS:
            return None
        try:
            return DesktopWallpaper().position()
        except OSError:
            log.exception("Could not read the wallpaper position")
            return None

    def set_position(self, value: int) -> None:
        if IS_WINDOWS:
            DesktopWallpaper().set_position(value)


class MonitorBackend:
    """luiimu.windows' wallpaper interface, for one monitor (see luiimu.desktop)."""

    def __init__(self, path: str):
        self.path = path

    def current_wallpaper(self) -> str:
        return DesktopWallpaper().get(self.path)

    def set_wallpaper(self, picture: str) -> None:
        DesktopWallpaper().set(self.path, picture)

    def read_style(self) -> dict:
        return {}            # the position is shared by all screens: handled by the app

    def write_style(self, style: dict) -> None:
        pass

    def transcoded_wallpaper(self):
        return None          # Windows' per-monitor cache isn't documented: use the backup

    @staticmethod
    def same_path(a: str, b: str) -> bool:
        from . import windows
        return windows.same_path(a, b)

    @staticmethod
    def image_suffix(data: bytes) -> str:
        from . import windows
        return windows.image_suffix(data)


class FakeMonitors:
    """Pretend screens for the controller tests and the self-test."""

    def __init__(self, paths=("\\\\?\\DISPLAY#A#1", "\\\\?\\DISPLAY#B#2")):
        self.connected = {p: True for p in paths}
        self.pictures = {p: "" for p in paths}
        self.pos = DWPOS_FILL
        self.lock = threading.Lock()
        self.fail: set[str] = set()

    def list(self) -> list[Monitor]:
        return [Monitor(p, c, i * 1920, 0, 1920 if c else 0, 1080 if c else 0)
                for i, (p, c) in enumerate(self.connected.items())]

    def backend(self, path: str) -> "FakeMonitorBackend":
        return FakeMonitorBackend(self, path)

    def position(self) -> int:
        return self.pos

    def set_position(self, value: int) -> None:
        self.pos = value


class FakeMonitorBackend(MonitorBackend):
    def __init__(self, monitors: FakeMonitors, path: str):
        super().__init__(path)
        self.m = monitors

    def current_wallpaper(self) -> str:
        with self.m.lock:
            return self.m.pictures.get(self.path, "")

    def set_wallpaper(self, picture: str) -> None:
        if self.path in self.m.fail or not self.m.connected.get(self.path):
            raise OSError(5, "monitor unavailable")
        with self.m.lock:
            self.m.pictures[self.path] = picture

    @staticmethod
    def same_path(a: str, b: str) -> bool:
        import os
        if not a or not b:
            return a == b
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))

    @staticmethod
    def image_suffix(data: bytes) -> str:
        return ".png" if data[:4] == b"\x89PNG" else ".jpg"


def records_folder(data: Path, path: str) -> Path:
    return data / "monitors" / folder_name(path)

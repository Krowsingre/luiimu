"""Everything that talks to Windows: the theme switch, wallpaper and start-with-Windows.

There are several switch methods (see METHODS). `py -m luiimu.bench` measures
them on the real screen against Windows Settings; see SWITCHING.md.

On other platforms an in-memory stand-in is used so the UI can be developed
and tested; it never pretends to change anything real.
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
from pathlib import Path

from .core import APP_NAME, DARK, LIGHT, app_dir, log

IS_WINDOWS = sys.platform == "win32"

PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUES = ("AppsUseLightTheme", "SystemUsesLightTheme")

if IS_WINDOWS:
    import ctypes
    import winreg

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SendNotifyMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                           ctypes.c_size_t, ctypes.c_void_p]
    _user32.SendNotifyMessageW.restype = ctypes.c_bool
    # Must outlive the asynchronous broadcast, so it lives for the whole process.
    _IMMERSIVE = ctypes.create_unicode_buffer("ImmersiveColorSet")
    HWND_BROADCAST, WM_SETTINGCHANGE = 0xFFFF, 0x001A
else:
    _fake = {name: 1 for name in VALUES}


def _read_values() -> dict[str, int]:
    if not IS_WINDOWS:
        return dict(_fake)
    out = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE) as key:
        for name in VALUES:
            try:
                out[name] = winreg.QueryValueEx(key, name)[0]
            except FileNotFoundError:
                out[name] = 1   # Windows treats a missing value as light
    return out


def current_theme() -> str:
    """'light', 'dark', 'mixed' (apps and system differ) or 'unknown'."""
    try:
        v = _read_values()
    except OSError:
        return "unknown"
    apps, system = v["AppsUseLightTheme"], v["SystemUsesLightTheme"]
    if apps and system:
        return LIGHT
    if not apps and not system:
        return DARK
    return "mixed"


# ---------------------------------------------------------------- switch methods
#
# Each method is a different idea about why Windows repaints in stages. The
# benchmark (py -m luiimu.bench) measures them on the real screen; the
# `switch_method` setting picks one. All of them fall back to "classic" if a
# Windows call fails, so a bad method can never leave the theme unchanged.

METHODS = {
    "atomic": "Both values in one registry transaction, then one broadcast. Nothing ever "
              "sees the half-switched state, so nothing repaints twice.",
    "system-first": "Shell value first, then apps, then the broadcast: the taskbar starts "
                    "before app windows compete for the GPU.",
    "classic": "The v1.0.5 method: apps value, system value, then one broadcast.",
}
# Measured and dropped: skipping the broadcast looked fastest only because File Explorer
# never switched at all. Explorer redraws only when it receives the broadcast.
DEFAULT_METHOD = "classic"   # measured 2026-10-13: as fast as Windows Settings

if IS_WINDOWS:
    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _ktm = ctypes.WinDLL("ktmw32", use_last_error=True)
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    HKEY = ctypes.c_void_p
    _ktm.CreateTransaction.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                                       ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                       ctypes.c_wchar_p]
    _ktm.CreateTransaction.restype = ctypes.c_void_p
    _ktm.CommitTransaction.argtypes = [ctypes.c_void_p]
    _ktm.CommitTransaction.restype = ctypes.c_bool
    _kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    _advapi.RegOpenKeyTransactedW.argtypes = [HKEY, ctypes.c_wchar_p, ctypes.c_uint32,
                                              ctypes.c_uint32, ctypes.POINTER(HKEY),
                                              ctypes.c_void_p, ctypes.c_void_p]
    _advapi.RegOpenKeyTransactedW.restype = ctypes.c_long
    _advapi.RegSetValueExW.argtypes = [HKEY, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                       ctypes.c_void_p, ctypes.c_uint32]
    _advapi.RegSetValueExW.restype = ctypes.c_long
    _advapi.RegCloseKey.argtypes = [HKEY]
    # Predefined keys are sign-extended on 64-bit Windows.
    _HKCU = HKEY(ctypes.c_long(0x80000001).value)
    _INVALID_HANDLE = ctypes.c_void_p(-1).value
    KEY_SET_VALUE, REG_DWORD = 0x0002, 4


def _write_plain(names: list[str], want: int) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PERSONALIZE, 0, winreg.KEY_SET_VALUE) as key:
        for name in names:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, want)


def _write_transacted(names: list[str], want: int) -> None:
    """All values become visible together when the transaction commits."""
    trans = _ktm.CreateTransaction(None, None, 0, 0, 0, 0, "luiimu theme switch")
    if not trans or trans == _INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    key = HKEY()
    try:
        rc = _advapi.RegOpenKeyTransactedW(_HKCU, PERSONALIZE, 0, KEY_SET_VALUE,
                                           ctypes.byref(key), trans, None)
        if rc:
            raise ctypes.WinError(rc)
        try:
            value = ctypes.c_uint32(want)
            for name in names:
                rc = _advapi.RegSetValueExW(key, name, 0, REG_DWORD, ctypes.byref(value), 4)
                if rc:
                    raise ctypes.WinError(rc)
            if not _ktm.CommitTransaction(trans):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            _advapi.RegCloseKey(key)
    finally:
        _kernel.CloseHandle(trans)


def _broadcast() -> tuple[bool, int]:
    ctypes.set_last_error(0)
    ok = _user32.SendNotifyMessageW(ctypes.c_void_p(HWND_BROADCAST), WM_SETTINGCHANGE, 0,
                                    ctypes.cast(_IMMERSIVE, ctypes.c_void_p))
    return bool(ok), 0 if ok else ctypes.get_last_error()


def set_theme(theme: str, method: str = DEFAULT_METHOD) -> None:
    """Switch Windows to `theme` using `method`. Raises OSError if every write fails."""
    if theme not in (LIGHT, DARK):
        raise ValueError(theme)
    if method not in METHODS:
        method = DEFAULT_METHOD
    started = time.perf_counter()
    want = 1 if theme == LIGHT else 0
    before = _read_values()
    todo = [name for name in VALUES if before[name] != want]
    if not todo:
        log.info("Switch to %s skipped: already set", theme)
        return
    if not IS_WINDOWS:
        _fake.update({name: want for name in todo})
        log.info("Switch to %s via %s (simulated, not Windows)", theme, method)
        return

    used = method
    if method == "atomic":
        try:
            _write_transacted(todo, want)
        except OSError as exc:
            log.warning("Registry transaction failed (%s); falling back to classic", exc)
            used = "classic"
            _write_plain(todo, want)
    elif method == "system-first":
        _write_plain(sorted(todo, key=lambda n: n != "SystemUsesLightTheme"), want)
    else:
        _write_plain(todo, want)
    wrote = time.perf_counter()

    ok, err = _broadcast()
    done = time.perf_counter()
    log.info("Switch to %s via %s: wrote %s in %.1f ms; broadcast %s in %.1f ms; total %.1f ms",
             theme, used, "+".join(todo), (wrote - started) * 1000,
             f"ok={ok} err={err}",
             (done - wrote) * 1000, (done - started) * 1000)


# ---------------------------------------------------------------- start with Windows

def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    script = app_dir() / "run.py"
    return f'"{sys.executable}" "{script}" --background'


def set_start_with_windows(enabled: bool) -> None:
    """Add or remove the per-user Run entry. Raises OSError on failure."""
    if not IS_WINDOWS:
        log.info("Start with Windows=%s (simulated)", enabled)
        return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
    log.info("Start with Windows=%s (%s)", enabled, launch_command() if enabled else "removed")


def start_with_windows_registered() -> bool:
    """True when the Run entry exists and points at this copy of luiimu."""
    if not IS_WINDOWS:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, APP_NAME)[0] == launch_command()
    except OSError:
        return False


def animations_enabled() -> bool:
    """Windows Settings > Accessibility > Visual effects > Animation effects."""
    if not IS_WINDOWS:
        return True
    SPI_GETCLIENTAREAANIMATION = 0x1042
    value = ctypes.c_int(1)
    if not _user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(value), 0):
        return True
    return bool(value.value)


def open_folder(path) -> None:
    if IS_WINDOWS:
        os.startfile(str(path))
    else:
        log.info("Would open %s", path)


def describe_platform() -> str:
    import platform
    return f"{platform.platform()} from {app_dir()}"


# ---------------------------------------------------------------- wallpaper
#
# Documented SystemParametersInfo calls only. Setting a wallpaper can take a moment
# (Windows re-encodes the image) and broadcasts a setting change synchronously, so
# apply and restore run on one background thread, in order.

DESKTOP = r"Control Panel\Desktop"
STYLE_VALUES = ("WallpaperStyle", "TileWallpaper")      # fill / fit / tile, kept as found
SPI_GETDESKWALLPAPER, SPI_SETDESKWALLPAPER = 0x0073, 0x0014
SPIF_UPDATEINIFILE, SPIF_SENDCHANGE = 0x01, 0x02

if not IS_WINDOWS:
    _fake_wallpaper = {"path": "", "WallpaperStyle": "10", "TileWallpaper": "0"}

_wallpaper_jobs: queue.Queue | None = None


def _run_in_background(fn, *args) -> None:
    global _wallpaper_jobs
    if _wallpaper_jobs is None:
        _wallpaper_jobs = queue.Queue()

        def worker():
            while True:
                job, job_args = _wallpaper_jobs.get()
                try:
                    job(*job_args)
                except Exception:      # a failed wallpaper must never take the app down
                    log.exception("Wallpaper job failed")
        threading.Thread(target=worker, name="wallpaper", daemon=True).start()
    _wallpaper_jobs.put((fn, args))


def wait_for_wallpaper(timeout: float = 5.0) -> None:
    """Tests and shutdown: let queued wallpaper jobs finish."""
    if _wallpaper_jobs is None:
        return
    done = threading.Event()
    _wallpaper_jobs.put((done.set, ()))
    done.wait(timeout)


def current_wallpaper() -> str:
    """Path of the desktop picture; '' for a solid colour."""
    if not IS_WINDOWS:
        return _fake_wallpaper["path"]
    buf = ctypes.create_unicode_buffer(1024)
    if not _user32.SystemParametersInfoW(SPI_GETDESKWALLPAPER, len(buf), buf, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return buf.value


def _set_wallpaper_now(path: str) -> None:
    started = time.perf_counter()
    if not IS_WINDOWS:
        _fake_wallpaper["path"] = path
    elif not _user32.SystemParametersInfoW(SPI_SETDESKWALLPAPER, 0, path,
                                           SPIF_UPDATEINIFILE | SPIF_SENDCHANGE):
        raise ctypes.WinError(ctypes.get_last_error())
    log.info("Wallpaper set to %s in %.0f ms", path or "(solid colour)",
             (time.perf_counter() - started) * 1000)


def same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)) \
        if a and b else a == b


def apply_wallpaper_now(path: str) -> None:
    """Show `path` unless it already is. Blocks; call from a background job."""
    if not Path(path).is_file():
        log.warning("Wallpaper %s not found; leaving the desktop as it is", path)
        return
    if same_path(current_wallpaper(), path):
        return
    _set_wallpaper_now(path)


def apply_wallpaper(path: str) -> None:
    """Show `path` on the desktop, unless it already is. Runs in the background."""
    _run_in_background(apply_wallpaper_now, path)


def run_in_background(fn, *args) -> None:
    """Queue `fn` behind any pending wallpaper changes."""
    _run_in_background(fn, *args)


def _read_style() -> dict[str, str]:
    if not IS_WINDOWS:
        return {k: _fake_wallpaper[k] for k in STYLE_VALUES}
    out = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DESKTOP) as key:
        for name in STYLE_VALUES:
            try:
                out[name] = str(winreg.QueryValueEx(key, name)[0])
            except FileNotFoundError:
                pass
    return out


def _write_style(style: dict) -> None:
    if not IS_WINDOWS:
        _fake_wallpaper.update(style)
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DESKTOP, 0, winreg.KEY_SET_VALUE) as key:
        for name, value in style.items():
            if name in STYLE_VALUES:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))


def _transcoded_wallpaper():
    """Windows' own copy of the current picture, which survives the original being deleted."""
    appdata = os.environ.get("APPDATA")
    return Path(appdata) / "Microsoft" / "Windows" / "Themes" / "TranscodedWallpaper" \
        if appdata else None


def _image_suffix(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"BM"):
        return ".bmp"
    return ".jpg"     # Windows re-encodes most pictures to JPEG


def capture_wallpaper(folder) -> dict:
    """Remember the desktop as it is now, so restore_wallpaper can put it back.

    Keeps the path, the fit/fill style, and a private copy of the picture: the original
    may be deleted later, and Windows' own copy is overwritten by the next wallpaper.
    """
    path = current_wallpaper()
    saved = {"path": path, "style": _read_style(), "copy": ""}
    source = Path(path) if path and Path(path).is_file() else None
    transcoded = _transcoded_wallpaper()
    if path and (source is None or (transcoded and same_path(path, str(transcoded)))) and \
            transcoded and transcoded.is_file():
        source = transcoded                     # a solid colour ('' path) needs no copy
    if source is not None:
        try:
            data = source.read_bytes()
            folder = Path(folder)
            folder.mkdir(parents=True, exist_ok=True)
            for old in folder.glob("wallpaper-before.*"):
                old.unlink()
            copy = folder / ("wallpaper-before" + _image_suffix(data))
            copy.write_bytes(data)
            saved["copy"] = str(copy)
        except OSError:
            log.warning("Could not keep a copy of the current wallpaper", exc_info=True)
    log.info("Remembered wallpaper %s (style %s, copy %s)", path or "(solid colour)",
             saved["style"], saved["copy"] or "none")
    return saved


def restore_wallpaper(saved: dict, is_ours=None) -> None:
    """Put back what capture_wallpaper saw. Runs in the background, after any pending apply.

    is_ours(path) tells luiimu's own pictures apart. If the desktop shows something that
    is neither luiimu's nor the remembered wallpaper, you changed it yourself while
    luiimu's picture was up; that choice is kept.
    """
    def job():
        path, copy = saved.get("path", ""), saved.get("copy", "")
        if is_ours is not None:
            now = current_wallpaper()
            if now and not is_ours(now) and not same_path(now, path) and \
                    not (copy and same_path(now, copy)):
                log.info("Desktop changed to %s while luiimu's picture was up; keeping it", now)
                return
        transcoded = _transcoded_wallpaper()
        original_ok = path and Path(path).is_file() and \
            not (transcoded and same_path(path, str(transcoded)))
        if not path:
            target = ""                         # it was a solid colour
        elif original_ok:
            target = path
        elif copy and Path(copy).is_file():
            target = copy
        else:
            log.warning("Previous wallpaper %s is gone and no copy was kept", path)
            return
        _write_style(saved.get("style", {}))
        _set_wallpaper_now(target)
    _run_in_background(job)


# ---------------------------------------------------------------- power, full screen, light

class PowerStatus:
    def __init__(self, on_battery: bool = False, saver: bool = False, percent: int | None = None):
        self.on_battery, self.saver, self.percent = on_battery, saver, percent

    def __eq__(self, other):
        return isinstance(other, PowerStatus) and vars(self) == vars(other)

    def __repr__(self):
        return (f"PowerStatus(on_battery={self.on_battery}, saver={self.saver}, "
                f"percent={self.percent})")


_fake_power = PowerStatus()
_fake_fullscreen = False


def power_status() -> PowerStatus:
    """GetSystemPowerStatus: plugged in or not, and whether battery saver is on."""
    if not IS_WINDOWS:
        return PowerStatus(_fake_power.on_battery, _fake_power.saver, _fake_power.percent)

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    st = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return PowerStatus()
    percent = None if st.BatteryLifePercent == 255 else st.BatteryLifePercent
    return PowerStatus(on_battery=st.ACLineStatus == 0, saver=bool(st.SystemStatusFlag & 1),
                       percent=percent)


def fullscreen_busy() -> bool:
    """True while a full-screen app, a game or a presentation is in front.

    SHQueryUserNotificationState is the documented signal Windows itself uses to hold
    back notifications: 2 = busy (full screen), 3 = Direct3D full screen,
    4 = presentation mode.
    """
    if not IS_WINDOWS:
        return _fake_fullscreen
    state = ctypes.c_int(0)
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return False
    return state.value in (2, 3, 4)


class LightSensor:
    """The PC's ambient light sensor, through the documented WinRT LightSensor API.

    `available` is False on PCs without a sensor, or when the winrt packages are missing.
    """

    def __init__(self):
        self._sensor = None
        if not IS_WINDOWS:
            return
        try:
            from winrt.windows.devices.sensors import LightSensor as WinRTLightSensor
            self._sensor = WinRTLightSensor.get_default()
        except Exception:                        # missing package, no sensor service
            log.info("Light sensor API unavailable", exc_info=True)
            self._sensor = None
        log.info("Light sensor: %s", "found" if self._sensor else "none")

    @property
    def available(self) -> bool:
        return self._sensor is not None

    def lux(self) -> float | None:
        if self._sensor is None:
            return None
        try:
            reading = self._sensor.get_current_reading()
            return None if reading is None else float(reading.illuminance_in_lux)
        except Exception:
            log.warning("Light sensor read failed", exc_info=True)
            return None

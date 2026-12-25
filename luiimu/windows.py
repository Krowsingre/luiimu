"""Everything that talks to Windows: the theme switch, wallpaper and start-with-Windows.

There are several switch methods (see METHODS). `py -m luiimu.bench` measures
them on the real screen against Windows Settings; see SWITCHING.md.

On other platforms an in-memory stand-in is used so the UI can be developed
and tested; it never pretends to change anything real.
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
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


@dataclass(frozen=True)
class SwitchResult:
    """What a theme switch actually achieved, read back from the registry.

    apps_theme / system_theme: LIGHT, DARK, or None if unreadable.
    registry_ok: both values now equal the request.
    broadcast_ok: the change was announced to running apps.
    """
    requested: str
    apps_theme: str | None
    system_theme: str | None
    registry_ok: bool
    broadcast_ok: bool
    error: str | None = None

    @property
    def confirmed(self) -> str:
        """'light', 'dark', 'mixed' or 'unknown'."""
        return confirmed_theme(self.apps_theme, self.system_theme)


def confirmed_theme(apps: str | None, system: str | None) -> str:
    if apps is None or system is None:
        return "unknown"
    return apps if apps == system else "mixed"


def _read_back() -> tuple[str | None, str | None]:
    try:
        v = _read_values()
    except OSError:
        return None, None
    as_theme = lambda x: LIGHT if x else DARK  # noqa: E731
    return as_theme(v["AppsUseLightTheme"]), as_theme(v["SystemUsesLightTheme"])


def broadcast() -> bool:
    """Tell running apps the theme changed, without writing anything."""
    if not IS_WINDOWS:
        return True
    ok, err = _broadcast()
    log.info("Broadcast: ok=%s err=%s", ok, err)
    return ok


def set_theme(theme: str, method: str = DEFAULT_METHOD) -> SwitchResult:
    """Switch Windows to `theme` using `method`, then read the registry back.

    Never raises for a Windows failure: the result says what happened.
    """
    if theme not in (LIGHT, DARK):
        raise ValueError(theme)
    if method not in METHODS:
        method = DEFAULT_METHOD
    started = time.perf_counter()
    want = 1 if theme == LIGHT else 0
    try:
        before = _read_values()
    except OSError as exc:
        log.warning("Could not read the theme before switching: %s", exc)
        return SwitchResult(theme, None, None, False, False, str(exc))
    todo = [name for name in VALUES if before[name] != want]
    if not todo:
        log.info("Switch to %s skipped: already set", theme)
        apps, system = _read_back()
        return SwitchResult(theme, apps, system, apps == system == theme, True)
    if not IS_WINDOWS:
        _fake.update({name: want for name in todo})
        log.info("Switch to %s via %s (simulated, not Windows)", theme, method)
        return SwitchResult(theme, theme, theme, True, True)

    used, error = method, None
    try:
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
    except OSError as exc:
        error = str(exc)
        log.warning("Writing the theme failed: %s", exc)
    wrote = time.perf_counter()

    ok, err = _broadcast()
    done = time.perf_counter()
    apps, system = _read_back()
    registry_ok = apps == system == theme
    log.info("Switch to %s via %s: wrote %s in %.1f ms; broadcast %s in %.1f ms; total %.1f ms; "
             "now apps=%s system=%s", theme, used, "+".join(todo), (wrote - started) * 1000,
             f"ok={ok} err={err}", (done - wrote) * 1000, (done - started) * 1000, apps, system)
    if not registry_ok and error is None:
        error = f"Windows reports apps={apps}, system={system}"
    return SwitchResult(theme, apps, system, registry_ok, ok, error)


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
# Documented SystemParametersInfo calls only. These block (Windows re-encodes the
# picture and broadcasts the change), so luiimu calls them only from desktop.py's
# worker thread, never from the UI thread.

DESKTOP = r"Control Panel\Desktop"
STYLE_VALUES = ("WallpaperStyle", "TileWallpaper")      # fill / fit / tile, kept as found
SPI_GETDESKWALLPAPER, SPI_SETDESKWALLPAPER = 0x0073, 0x0014
SPIF_UPDATEINIFILE, SPIF_SENDCHANGE = 0x01, 0x02

if not IS_WINDOWS:
    _fake_wallpaper = {"path": "", "WallpaperStyle": "10", "TileWallpaper": "0"}


def current_wallpaper() -> str:
    """Path of the desktop picture; '' for a solid colour. Raises OSError."""
    if not IS_WINDOWS:
        return _fake_wallpaper["path"]
    buf = ctypes.create_unicode_buffer(1024)
    if not _user32.SystemParametersInfoW(SPI_GETDESKWALLPAPER, len(buf), buf, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return buf.value


def set_wallpaper(path: str) -> None:
    """Show `path` ('' = solid colour) on the desktop. Blocks. Raises OSError."""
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


def read_style() -> dict[str, str]:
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


def write_style(style: dict) -> None:
    if not IS_WINDOWS:
        _fake_wallpaper.update({k: v for k, v in style.items() if k in STYLE_VALUES})
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DESKTOP, 0, winreg.KEY_SET_VALUE) as key:
        for name, value in style.items():
            if name in STYLE_VALUES:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))


def transcoded_wallpaper() -> Path | None:
    """Windows' own copy of the current picture, which survives the original being deleted."""
    appdata = os.environ.get("APPDATA")
    return Path(appdata) / "Microsoft" / "Windows" / "Themes" / "TranscodedWallpaper" \
        if appdata and IS_WINDOWS else None


def image_suffix(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"BM"):
        return ".bmp"
    return ".jpg"     # Windows re-encodes most pictures to JPEG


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


# ---------------------------------------------------------------- time zone

class _SYSTEMTIME(ctypes.Structure if IS_WINDOWS else object):
    if IS_WINDOWS:
        _fields_ = [(n, ctypes.c_uint16) for n in ("wYear", "wMonth", "wDayOfWeek", "wDay",
                                                   "wHour", "wMinute", "wSecond",
                                                   "wMilliseconds")]


class _DYNAMIC_TIME_ZONE_INFORMATION(ctypes.Structure if IS_WINDOWS else object):
    if IS_WINDOWS:
        _fields_ = [("Bias", ctypes.c_long),
                    ("StandardName", ctypes.c_wchar * 32),
                    ("StandardDate", _SYSTEMTIME),
                    ("StandardBias", ctypes.c_long),
                    ("DaylightName", ctypes.c_wchar * 32),
                    ("DaylightDate", _SYSTEMTIME),
                    ("DaylightBias", ctypes.c_long),
                    ("TimeZoneKeyName", ctypes.c_wchar * 128),
                    ("DynamicDaylightTimeDisabled", ctypes.c_ubyte)]


class WindowsZone:
    """The PC's time zone, read from Windows on every question.

    Python's own local time comes from the C runtime, which reads the zone once at
    start, so a zone change would go unnoticed until a restart. This asks Windows:
    GetDynamicTimeZoneInformation for the zone, SystemTimeToTzSpecificLocalTimeEx for
    the offset at an instant (documented Win32, both)."""

    def __init__(self):
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._get = k.GetDynamicTimeZoneInformation
        self._get.argtypes = [ctypes.POINTER(_DYNAMIC_TIME_ZONE_INFORMATION)]
        self._get.restype = ctypes.c_uint32
        self._to_local = k.SystemTimeToTzSpecificLocalTimeEx
        self._to_local.argtypes = [ctypes.POINTER(_DYNAMIC_TIME_ZONE_INFORMATION),
                                   ctypes.POINTER(_SYSTEMTIME), ctypes.POINTER(_SYSTEMTIME)]
        self._to_local.restype = ctypes.c_bool
        self._info = None
        self._info_at = 0.0

    def _zone(self) -> "_DYNAMIC_TIME_ZONE_INFORMATION":
        # Asked once a second at most: a schedule rebuild makes ~100 offset calls.
        now = time.monotonic()
        if self._info is None or now - self._info_at > 1.0:
            info = _DYNAMIC_TIME_ZONE_INFORMATION()
            if self._get(ctypes.byref(info)) == 0xFFFFFFFF:
                raise OSError(ctypes.get_last_error(), "GetDynamicTimeZoneInformation")
            self._info, self._info_at = info, now
        return self._info

    def key(self):
        z = self._zone()
        return (z.TimeZoneKeyName, z.Bias, z.StandardBias, z.DaylightBias,
                bool(z.DynamicDaylightTimeDisabled),
                bytes(z.StandardDate), bytes(z.DaylightDate))

    def offset(self, instant):
        from datetime import datetime, timezone
        u = instant.astimezone(timezone.utc)
        st = _SYSTEMTIME(u.year, u.month, 0, u.day, u.hour, u.minute, u.second, 0)
        out = _SYSTEMTIME()
        if not self._to_local(ctypes.byref(self._zone()), ctypes.byref(st), ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), "SystemTimeToTzSpecificLocalTimeEx")
        local = datetime(out.wYear, out.wMonth, out.wDay, out.wHour, out.wMinute, out.wSecond)
        return local - u.replace(tzinfo=None, microsecond=0)


def local_zone():
    """A zone that follows Windows' own setting, or None (Python's) elsewhere or if
    Windows refuses."""
    if not IS_WINDOWS:
        return None
    try:
        zone = WindowsZone()
        from datetime import datetime, timezone
        zone.offset(datetime.now(timezone.utc))
        return zone
    except (OSError, AttributeError):
        log.exception("Windows time zone unavailable; using Python's")
        return None


def region_code() -> str:
    """The Windows Region setting's two-letter country code ("US"), or "". This reads
    Settings > Time & language > Region, not location services."""
    if not IS_WINDOWS:
        return ""
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetUserGeoID.argtypes = [ctypes.c_uint32]
        k.GetUserGeoID.restype = ctypes.c_long
        k.GetGeoInfoW.argtypes = [ctypes.c_long, ctypes.c_uint32, ctypes.c_wchar_p,
                                  ctypes.c_int, ctypes.c_uint16]
        k.GetGeoInfoW.restype = ctypes.c_int
        geo = k.GetUserGeoID(16)                      # GEOCLASS_NATION
        buf = ctypes.create_unicode_buffer(8)
        if geo == -1 or not k.GetGeoInfoW(geo, 4, buf, len(buf), 0):     # GEO_ISO2
            return ""
        return buf.value
    except (OSError, AttributeError):
        return ""

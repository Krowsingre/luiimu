"""In-memory stand-ins for everything luiimu asks Windows to do.

Used by the controller tests on every OS (including Windows) and by --self-test,
so neither touches the real theme, wallpaper or startup entry. The attribute names
match the parts of luiimu.windows that the controller uses.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from .core import DARK, LIGHT
from .windows import METHODS, PowerStatus, SwitchResult, confirmed_theme, image_suffix  # noqa: F401


class FakeLightSensor:
    def __init__(self, lux: float | None = None):
        self.value = lux

    @property
    def available(self) -> bool:
        return self.value is not None

    def lux(self):
        return self.value


class FakeWindows:
    """A pretend Windows. Flip the fail_* flags to simulate failures."""

    IS_WINDOWS = False
    METHODS = METHODS

    def __init__(self, theme: str = LIGHT):
        self.apps = self.system = theme
        self.fail_apps = self.fail_system = self.fail_broadcast = False
        self.broadcasts = 0
        self.wallpaper = ""
        self.style = {"WallpaperStyle": "10", "TileWallpaper": "0"}
        self.fail_set_wallpaper = False
        self.fail_read_wallpaper = False
        self.set_wallpaper_delay = 0.0
        self.set_wallpaper_calls: list[str] = []
        self.transcoded: Path | None = None
        self.power = PowerStatus()
        self.fullscreen = False
        self.animations = True
        self.startup = False
        self.sensor = FakeLightSensor()
        self.opened: list = []
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- theme

    def current_theme(self) -> str:
        return confirmed_theme(self.apps, self.system)

    def set_theme(self, theme: str, method: str = "classic") -> SwitchResult:
        if theme not in (LIGHT, DARK):
            raise ValueError(theme)
        error = None
        if self.fail_apps:
            error = "apps value refused"
        else:
            self.apps = theme
        if self.fail_system:
            error = "system value refused"
        else:
            self.system = theme
        ok = self.broadcast()
        return SwitchResult(theme, self.apps, self.system, self.apps == self.system == theme,
                            ok, error)

    def broadcast(self) -> bool:
        self.broadcasts += 1
        return not self.fail_broadcast

    # ---------------------------------------------------------------- wallpaper

    def current_wallpaper(self) -> str:
        if self.fail_read_wallpaper:
            raise OSError("cannot read the wallpaper")
        return self.wallpaper

    def set_wallpaper(self, path: str) -> None:
        if self.set_wallpaper_delay:
            time.sleep(self.set_wallpaper_delay)
        if self.fail_set_wallpaper:
            raise OSError("Windows refused the wallpaper")
        if path and not Path(path).is_file():
            raise OSError(f"{path} not found")
        with self._lock:
            self.wallpaper = path
            self.set_wallpaper_calls.append(path)

    def read_style(self) -> dict:
        return dict(self.style)

    def write_style(self, style: dict) -> None:
        self.style.update(style)

    def transcoded_wallpaper(self):
        return self.transcoded

    @staticmethod
    def same_path(a: str, b: str) -> bool:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)) \
            if a and b else a == b

    image_suffix = staticmethod(image_suffix)

    # ---------------------------------------------------------------- the rest

    def power_status(self) -> PowerStatus:
        p = self.power
        return PowerStatus(p.on_battery, p.saver, p.percent)

    def fullscreen_busy(self) -> bool:
        return self.fullscreen

    def animations_enabled(self) -> bool:
        return self.animations

    def LightSensor(self):          # noqa: N802 - mirrors windows.LightSensor
        return self.sensor

    def set_start_with_windows(self, enabled: bool) -> None:
        self.startup = enabled

    def start_with_windows_registered(self) -> bool:
        return self.startup

    def open_folder(self, path) -> None:
        self.opened.append(path)

    def describe_platform(self) -> str:
        return "fake Windows"

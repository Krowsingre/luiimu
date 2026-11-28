"""Pure logic: paths, logging, settings and the schedule.

Nothing here touches Qt or the Windows registry, so it can be tested anywhere.
"""
from __future__ import annotations

import faulthandler
import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "luiimu"
APP_VERSION = "2.8.0"

LIGHT, DARK = "light", "dark"
# Glass colours: mono plus the rainbow. Each is drawn brighter in light mode, deeper in dark.
GLASS_COLORS = ("mono", "red", "orange", "yellow", "green", "blue", "indigo", "violet")

log = logging.getLogger(APP_NAME)
_crash_file = None


# ---------------------------------------------------------------- paths

def app_dir() -> Path:
    """Folder holding luiimu.exe (or this source tree when run from Python)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / "assets" / name


def data_dir() -> Path:
    root = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(root) / APP_NAME


# ---------------------------------------------------------------- logging

def setup_logging() -> Path:
    """Log beside the exe; fall back to LOCALAPPDATA if that folder is read-only."""
    for folder in (app_dir() / "Logs", data_dir() / "Logs"):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            break
        except OSError:
            continue
    handler = RotatingFileHandler(folder / "luiimu.log", maxBytes=1_000_000,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(message)s",
                                           "%Y-%m-%d %H:%M:%S"))
    log.handlers[:] = [handler]
    # Native crashes (Qt, drivers) bypass sys.excepthook; faulthandler writes their
    # stack here instead. The file must stay open for the life of the process.
    global _crash_file
    try:
        crash = folder / "crash.log"
        mode = "w" if crash.exists() and crash.stat().st_size > 1_000_000 else "a"
        _crash_file = open(crash, mode, encoding="utf-8")
        # One line per launch, so a dump below it can be dated.
        _crash_file.write(f"--- started {datetime.now():%Y-%m-%d %H:%M:%S} pid {os.getpid()}\n")
        _crash_file.flush()
        faulthandler.enable(_crash_file, all_threads=True)
    except OSError:
        log.warning("Crash log unavailable", exc_info=True)
    log.setLevel(logging.INFO)

    def unhandled(kind, exc, tb):
        log.critical("Unhandled exception", exc_info=(kind, exc, tb))
        sys.__excepthook__(kind, exc, tb)
    sys.excepthook = unhandled
    return folder


# ---------------------------------------------------------------- settings

@dataclass
class Settings:
    light_at: str = "07:00"          # HH:MM, 24-hour
    dark_at: str = "19:00"
    start_with_windows: bool = False
    switch_method: str = "classic"   # see windows.METHODS
    glass_motion: bool = True        # animated glass; also off when Windows animations are off
    # Wallpaper per mode. The two pictures stay saved while the switcher is off.
    wallpaper_switch: bool = False
    light_wallpaper: str = ""
    dark_wallpaper: str = ""
    # Dark mode can show a dimmed copy of your own wallpaper (0 = off), while the
    # per-mode switcher is off.
    dim_dark_wallpaper: int = 0
    # Your own desktop, remembered before luiimu first replaces it, and put back when
    # luiimu stops replacing it. wallpaper_active: luiimu's picture is showing now.
    wallpaper_before: dict | None = field(default=None)
    wallpaper_active: bool = False
    # Room light (needs an ambient light sensor): Auto follows it instead of the clock.
    follow_light: bool = False
    light_dark_below_lux: float = 40.0   # settings.json only
    light_light_above_lux: float = 150.0
    light_wait_seconds: int = 120        # how long the room must stay dark / bright
    # Tray > Options
    hold_fullscreen: bool = True         # wait while a full-screen app or presentation runs
    pause_glass_on_battery: bool = True
    dark_in_battery_saver: bool = False
    glass_color: str = "mono"
    # Theme pack (Themes folder): its slug, or "" for none. Applying one equips its
    # wallpapers; the wallpaper setup from before is kept here and put back when the
    # theme is removed.
    theme: str = ""
    theme_saved_wallpapers: dict | None = field(default=None)
    # Auto-scroll preferences. A running session is never persisted.
    scroll_enabled: bool = False
    scroll_shortcut: str = "Ctrl+Space"
    scroll_speed: int = 2
    scroll_up: bool = False
    scroll_stop_on_manual: bool = True
    # Widget layout
    widget_visible: bool = True
    widget_collapsed: bool = False
    widget_pinned: bool = False
    widget_x: int | None = None
    widget_y: int | None = None
    # Manual override survives restarts: {"theme": "dark", "until": ISO time}
    override: dict | None = field(default=None)

    @property
    def light_time(self) -> time:
        return parse_hhmm(self.light_at)

    @property
    def dark_time(self) -> time:
        return parse_hhmm(self.dark_at)


def parse_hhmm(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def settings_path() -> Path:
    return data_dir() / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    path = path or settings_path()
    s = Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return s
    except (OSError, ValueError) as exc:
        log.warning("Settings unreadable (%s); using defaults", exc)
        return s
    if not isinstance(raw, dict):
        return s
    for key, default in asdict(Settings()).items():
        value = raw.get(key, default)
        if key in ("widget_x", "widget_y"):
            ok = value is None or isinstance(value, int)
        elif key == "override":
            ok = value is None or _valid_override(value)
        elif isinstance(default, float):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
            value = float(value) if ok else value
        elif key == "theme_saved_wallpapers":
            ok = value is None or isinstance(value, dict)
        elif key == "wallpaper_before":
            ok = value is None or (isinstance(value, dict) and isinstance(value.get("path"), str))
        else:
            ok = isinstance(value, type(default))
        if ok:
            setattr(s, key, value)
    for key, default in (("light_at", "07:00"), ("dark_at", "19:00")):
        try:
            parse_hhmm(getattr(s, key))
        except ValueError:
            setattr(s, key, default)
    if type(s.scroll_speed) is not int or not 1 <= s.scroll_speed <= 5:
        s.scroll_speed = Settings().scroll_speed
    if "wallpaper_active" not in raw:          # settings from 2.4: the switcher implied it
        s.wallpaper_active = s.wallpaper_switch
    if s.wallpaper_active and s.wallpaper_before is None:
        s.wallpaper_active = False             # nothing to put back
    s.dim_dark_wallpaper = max(0, min(90, round(s.dim_dark_wallpaper / 10) * 10))
    if s.glass_color not in GLASS_COLORS:
        s.glass_color = "mono"
    if s.switch_method not in ("classic", "atomic", "system-first"):
        s.switch_method = "classic"
    if s.light_at == s.dark_at:
        s.light_at, s.dark_at = "07:00", "19:00"
    return s


def _valid_override(value) -> bool:
    try:
        return value["theme"] in (LIGHT, DARK) and bool(datetime.fromisoformat(value["until"]))
    except (TypeError, KeyError, ValueError):
        return False


def save_settings(s: Settings, path: Path | None = None) -> None:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- schedule

def scheduled_theme(now: datetime, light_at: time, dark_at: time) -> str:
    """Theme the schedule wants at `now`. Works when either time is first."""
    t = now.time()
    if light_at < dark_at:
        return LIGHT if light_at <= t < dark_at else DARK
    return DARK if dark_at <= t < light_at else LIGHT


def next_transition(now: datetime, light_at: time, dark_at: time) -> tuple[datetime, str]:
    """The first scheduled boundary strictly after `now`, and the theme it brings."""
    candidates = []
    for days in (0, 1):
        day = now.date() + timedelta(days=days)
        candidates.append((datetime.combine(day, light_at), LIGHT))
        candidates.append((datetime.combine(day, dark_at), DARK))
    return min(c for c in candidates if c[0] > now)


@dataclass
class Decision:
    theme: str              # what Windows should be now
    auto: bool              # False while a manual override is active
    next_at: datetime       # next scheduled boundary
    next_theme: str
    override_expired: bool  # the stored override should be cleared


def decide(now: datetime, s: Settings) -> Decision:
    """Single source of truth for what luiimu wants right now."""
    nxt, nxt_theme = next_transition(now, s.light_time, s.dark_time)
    ov = s.override
    if ov and now < datetime.fromisoformat(ov["until"]):
        return Decision(ov["theme"], False, nxt, nxt_theme, False)
    return Decision(scheduled_theme(now, s.light_time, s.dark_time), True,
                    nxt, nxt_theme, override_expired=ov is not None)


def make_override(now: datetime, s: Settings, theme: str) -> dict:
    """A manual choice lasts until the next scheduled transition."""
    until, _ = next_transition(now, s.light_time, s.dark_time)
    return {"theme": theme, "until": until.isoformat(timespec="minutes")}


def wallpaper_for(s: Settings, theme: str) -> tuple[str, str | int | None]:
    """What the desktop should show for `theme`:

    ("picture", path)  a per-mode picture (switcher on)
    ("leave", None)    switcher on, but no picture for this mode: leave the desktop alone
    ("dim", percent)   dark mode, switcher off, dimming on: a dimmed copy of yours
    ("own", None)      your own wallpaper
    """
    if s.wallpaper_switch:
        picture = s.light_wallpaper if theme == LIGHT else s.dark_wallpaper
        return ("picture", picture) if picture else ("leave", None)
    if theme == DARK and s.dim_dark_wallpaper > 0:
        return ("dim", s.dim_dark_wallpaper)
    return ("own", None)


class RoomLight:
    """Turns lux readings into light or dark, without flickering.

    The first reading decides at once. After that the room must stay below
    `dark_below` (or above `light_above`) for `wait_s` seconds before the answer
    changes; readings in between keep the current answer.
    """

    def __init__(self, dark_below: float, light_above: float, wait_s: float):
        self.dark_below, self.light_above, self.wait_s = dark_below, light_above, wait_s
        self.theme: str | None = None
        self._since: float | None = None

    def update(self, lux: float | None, now: float) -> str | None:
        if lux is None:
            return self.theme
        if self.theme is None:
            self.theme = DARK if lux < (self.dark_below + self.light_above) / 2 else LIGHT
            return self.theme
        want = DARK if lux < self.dark_below else LIGHT if lux > self.light_above else self.theme
        if want == self.theme:
            self._since = None
        elif self._since is None:
            self._since = now
        elif now - self._since >= self.wait_s:
            self.theme, self._since = want, None
        return self.theme


def format_clock(when: datetime | time) -> str:
    return f"{when.hour % 12 or 12}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"

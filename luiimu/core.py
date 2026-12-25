"""Pure logic: paths, logging, settings and the schedule.

Nothing here touches Qt or the Windows registry, so it can be tested anywhere.
"""
from __future__ import annotations

import faulthandler
import json
import logging
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "luiimu"
APP_VERSION = "2.13.1"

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
    # Different times on some days (0 = Monday .. 6 = Sunday).
    alt_enabled: bool = False
    alt_days: list = field(default_factory=lambda: [5, 6])
    alt_light_at: str = "09:00"
    alt_dark_at: str = "20:00"
    # Follow sunrise and sunset (main-schedule days). The place is kept by its GeoNames
    # id and label for display; only the coordinates are used for the maths. Offsets
    # move each edge, -120..120 minutes in steps of 5.
    sun_enabled: bool = False
    sun_place_id: int | None = None
    sun_place_label: str = ""
    sun_lat: float | None = None
    sun_lon: float | None = None
    sun_light_offset_min: int = 0
    sun_dark_offset_min: int = 0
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
    # Wait until I stop typing (Settings): automatic switches wait for a pause in typing.
    # Off until you turn it on; luiimu then notes only the time of each key press.
    wait_typing: bool = False
    pause_glass_on_battery: bool = True
    dark_in_battery_saver: bool = False
    glass_color: str = "mono"
    # Per-screen pictures, by device path: {"light": ref, "dark": ref, "label": "screen 2"}.
    # A screen not listed (or a mode left empty) uses light_wallpaper / dark_wallpaper.
    monitor_wallpapers: dict = field(default_factory=dict)
    span_restore: bool = False           # luiimu changed Span to Fill; put Span back after
    # Theme pack (Themes folder): its slug, or "" for none. Applying one equips its
    # wallpapers; the wallpaper setup from before is kept here and put back when the
    # theme is removed.
    theme: str = ""
    theme_saved_wallpapers: dict | None = field(default=None)
    # Widget layout
    widget_visible: bool = True
    widget_collapsed: bool = False
    widget_pinned: bool = False
    widget_x: int | None = None
    widget_y: int | None = None
    # Manual override survives restarts: {"theme": "dark", "until_utc": "...Z"}.
    # The end is a UTC instant, so it never compares local and UTC times.
    override: dict | None = field(default=None)
    # The note shown once before luiimu first replaces the desktop picture.
    wallpaper_notice_seen: bool = False
    # Updates (luiimu.updater). On by default: at launch luiimu checks GitHub and installs
    # a newer release. update_available remembers one that was found but not installed,
    # so "update now" survives a restart. update_attempted: the version last handed to the
    # installer, so a failed install is not retried at every launch.
    update_on_launch: bool = True
    update_available: dict | None = field(default=None)
    update_attempted: str = ""

def parse_hhmm(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def settings_path() -> Path:
    return data_dir() / "settings.json"


def backup_path(path: Path) -> Path:
    """The last good copy of settings.json, written after every successful save."""
    return path.with_name(path.name + ".bak")


# ------------------------------------------------ validation, one rule per field

def _is_int(v) -> bool:
    return type(v) is int                       # bool is a subclass of int: not allowed


def _is_number(v) -> bool:
    return (type(v) in (int, float)) and math.isfinite(v)


def _is_hhmm(v) -> bool:
    if not isinstance(v, str):
        return False
    try:
        parse_hhmm(v)
        return True
    except ValueError:
        return False


def _str_dict(v) -> bool:
    return isinstance(v, dict) and all(isinstance(k, str) for k in v)


def _valid_wallpaper_before(v) -> bool:
    return v is None or (_str_dict(v) and isinstance(v.get("path"), str))


def _valid_theme_saved(v) -> bool:
    if v is None:
        return True
    if not _str_dict(v):
        return False
    return all((k == "wallpaper_switch" and isinstance(x, bool)) or
               (k in ("light_wallpaper", "dark_wallpaper") and isinstance(x, str))
               for k, x in v.items())


def _optional_int(v) -> bool:
    return v is None or _is_int(v)


# Fields not listed here are plain scalars: the value must have the default's exact type.
_RULES = {
    "light_at": _is_hhmm,
    "dark_at": _is_hhmm,
    "alt_days": lambda v: isinstance(v, list) and
    all(_is_int(d) and 0 <= d <= 6 for d in v) and len(set(v)) == len(v),
    "alt_light_at": _is_hhmm,
    "sun_place_id": _optional_int,
    "sun_lat": lambda v: v is None or (_is_number(v) and -90 <= v <= 90),
    "sun_lon": lambda v: v is None or (_is_number(v) and -180 <= v <= 180),
    "sun_light_offset_min": lambda v: _is_int(v) and -120 <= v <= 120 and v % 5 == 0,
    "sun_dark_offset_min": lambda v: _is_int(v) and -120 <= v <= 120 and v % 5 == 0,
    "alt_dark_at": _is_hhmm,
    "switch_method": lambda v: v in ("classic", "atomic", "system-first"),
    "dim_dark_wallpaper": lambda v: _is_int(v) and 0 <= v <= 100,
    "wallpaper_before": _valid_wallpaper_before,
    "light_dark_below_lux": lambda v: _is_number(v) and 0 <= v <= 100_000,
    "light_light_above_lux": lambda v: _is_number(v) and 0 <= v <= 100_000,
    "light_wait_seconds": lambda v: _is_int(v) and 0 <= v <= 86_400,
    "glass_color": lambda v: v in GLASS_COLORS,
    "theme": lambda v: isinstance(v, str),
    "theme_saved_wallpapers": _valid_theme_saved,
    "monitor_wallpapers": lambda v: _str_dict(v) and all(
        _str_dict(e) and all(k in ("light", "dark", "label") and isinstance(x, str)
                             for k, x in e.items()) for e in v.values()),
    "widget_x": _optional_int,
    "widget_y": _optional_int,
    "override": lambda v: v is None or _valid_override(v),
    "update_available": lambda v: _valid_update(v),
}


def _valid_update(v) -> bool:
    from .updater import valid_saved
    return valid_saved(v)


def _valid(key: str, value, default) -> bool:
    rule = _RULES.get(key)
    if rule is not None:
        return bool(rule(value))
    return type(value) is type(default)


def _read_json(path: Path):
    """The parsed file, or None if it is missing or unreadable."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("Settings file %s unreadable (%s)", path, exc)
        return None
    if not isinstance(raw, dict):
        log.warning("Settings file %s is not an object", path)
        return None
    return raw


def load_settings(path: Path | None = None) -> Settings:
    """Settings from `path`, falling back to its last good copy, then to defaults.

    Each field is checked on its own: a bad value falls back to its default and is
    logged; the other fields are kept.
    """
    path = path or settings_path()
    raw = _read_json(path)
    if raw is None:
        raw = _read_json(backup_path(path))
        if raw is not None:
            log.warning("Using the last good copy of the settings (%s)", backup_path(path))
    s = Settings()
    if raw is None:
        return s
    raw = dict(raw)
    if "override" in raw:
        raw["override"] = migrate_override(raw["override"])
    defaults = asdict(Settings())
    for key, default in defaults.items():
        if key not in raw:
            continue
        value = raw[key]
        if (isinstance(default, float) or key in ("sun_lat", "sun_lon")) and \
                _is_number(value):
            value = float(value)
        if _valid(key, value, default):
            setattr(s, key, value)
        else:
            log.warning("Setting %s=%r is invalid; using %r", key, value, default)
    if "wallpaper_active" not in raw:          # settings from 2.4: the switcher implied it
        s.wallpaper_active = s.wallpaper_switch
    if s.wallpaper_active and s.wallpaper_before is None:
        s.wallpaper_active = False             # nothing to put back
    s.dim_dark_wallpaper = max(0, min(90, round(s.dim_dark_wallpaper / 10) * 10))
    if s.light_at == s.dark_at:
        s.light_at, s.dark_at = "07:00", "19:00"
    if s.alt_light_at == s.alt_dark_at:
        s.alt_light_at, s.alt_dark_at = "09:00", "20:00"
    if not s.alt_days:
        s.alt_enabled = False
    if s.sun_lat is None or s.sun_lon is None:
        s.sun_enabled = False                  # no place: nothing to follow
    return s


def to_utc(local: datetime) -> datetime:
    """A naive local time as an aware UTC instant."""
    return local.astimezone(timezone.utc)


def to_local(instant: datetime) -> datetime:
    """An aware instant as naive local time, for comparing with datetime.now()."""
    return instant.astimezone().replace(tzinfo=None)


def utc_text(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> datetime:
    """An ISO time with an offset or Z, as an aware datetime. ValueError otherwise."""
    if not isinstance(text, str):
        raise ValueError(text)
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError(f"{text} has no UTC offset")
    return when


def migrate_override(value):
    """2.8.2 stored {"theme", "until"} with a naive local time (or, hand-edited, an
    offset). 2.8.3 stores {"theme", "until_utc"}. Anything else is dropped."""
    if not isinstance(value, dict) or "until_utc" in value or "until" not in value:
        return value
    try:
        until = datetime.fromisoformat(value["until"])
        instant = to_utc(until) if until.tzinfo is None else until
        return {"theme": value.get("theme"), "until_utc": utc_text(instant)}
    except (TypeError, ValueError, OverflowError, OSError):
        log.warning("Dropping unreadable override %r", value)
        return None


def _valid_override(value) -> bool:
    try:
        return set(value) == {"theme", "until_utc"} and value["theme"] in (LIGHT, DARK) and \
            bool(parse_utc(value["until_utc"]))
    except (TypeError, KeyError, ValueError):
        return False


def save_settings(s: Settings, path: Path | None = None) -> None:
    """Write atomically, then refresh the last good copy. Raises OSError on failure."""
    from . import faults
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(s), indent=2)
    tmp = path.with_suffix(".tmp")
    faults.point("before:settings.json")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)
    faults.point("after:settings.json")
    bak = backup_path(path)
    tmp_bak = bak.with_name(bak.name + ".tmp")
    tmp_bak.write_text(text, encoding="utf-8")
    tmp_bak.replace(bak)


# ---------------------------------------------------------------- schedule

@dataclass
class Decision:
    theme: str              # what Windows should be now
    auto: bool              # False while a manual override is active
    next_at: datetime | None    # next transition, as naive local wall time
    next_theme: str | None
    override_expired: bool  # the stored override should be cleared
    next_text: str = ""     # "at 7:00pm", "tomorrow at 9:00am", "monday at 7:00am"
    next_short: str = ""    # for mini mode: "mon 7:00am"


_schedule = None


def schedule():
    """The Schedule that decide() uses. The app swaps in one with Windows' own zone."""
    global _schedule
    if _schedule is None:
        from .schedule import Schedule
        _schedule = Schedule()
    return _schedule


def set_schedule(value) -> None:
    global _schedule
    _schedule = value


def as_utc(now: datetime) -> datetime:
    """An instant in UTC. A naive time is read as the PC's local time."""
    return now.astimezone(timezone.utc)


def decide(now: datetime, s: Settings) -> Decision:
    """Single source of truth for what luiimu wants right now. `now` should be an
    aware instant (a naive one is read as local time)."""
    from .schedule import Plan, to_wall
    sched = schedule()
    now = as_utc(now)
    plan = Plan.from_settings(s)
    nxt = sched.next_transition(plan, now)
    if nxt is not None:
        next_at, next_theme = to_wall(sched.zone, nxt.instant_utc), nxt.theme
        text, short = sched.when_text(nxt, now), sched.when_text(nxt, now, short=True)
    else:
        next_at = next_theme = None
        text = short = ""
    ov = s.override
    if ov and now < parse_utc(ov["until_utc"]):
        return Decision(ov["theme"], False, next_at, next_theme, False, text, short)
    return Decision(sched.theme_at(plan, now), True, next_at, next_theme,
                    override_expired=ov is not None, next_text=text, next_short=short)


def override_end(ov: dict) -> datetime:
    """When an override ends, as naive local time (like datetime.now())."""
    return to_local(parse_utc(ov["until_utc"]))


def make_override(now: datetime, s: Settings, theme: str) -> dict:
    """A manual choice lasts until the next scheduled transition."""
    from .schedule import Plan
    now = as_utc(now)
    nxt = schedule().next_transition(Plan.from_settings(s), now)
    if nxt is None:                            # polar day or night: until you choose auto
        return {"theme": theme, "until_utc": FOREVER}
    return {"theme": theme, "until_utc": utc_text(nxt.instant_utc)}


FOREVER = "2999-01-01T00:00:00Z"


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

"""Theme packs: a folder per theme beside luiimu.exe, each with a theme.json, a light
and a dark wallpaper, and the glass colours. No Qt, no Windows calls.

    Themes/
      Winter/
        theme.json          name, wallpapers {light, dark}, ui_style.palette {...}
        winter-light.png
        winter-dark.png

Themes are read afresh whenever the theme list opens, so a pack dropped into the
folder (or a wallpaper swapped inside one) needs no restart.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import DARK, LIGHT, app_dir, log

PREFIX = "theme:"                 # a theme's wallpaper, saved as "theme:winter:dark"
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
# The palette keys luiimu uses; any of them may be missing (luiimu falls back).
PALETTE_KEYS = ("panel_fill_top", "panel_fill_bottom", "panel_glow", "panel_border",
                "text_primary", "text_secondary", "button_light_fill", "button_light_text",
                "button_auto_fill", "button_auto_glow", "button_dark_fill", "button_dark_text",
                "toggle_track", "toggle_knob", "input_fill", "save_button_fill",
                "save_button_text", "secondary_button_fill", "secondary_button_text")


def folder() -> Path:
    return app_dir() / "Themes"


@dataclass
class Theme:
    slug: str
    name: str
    path: Path
    wallpapers: dict[str, str] = field(default_factory=dict)    # theme -> file name
    palette: dict[str, str] = field(default_factory=dict)
    style_name: str = ""

    def wallpaper(self, theme: str) -> Path | None:
        name = self.wallpapers.get(theme)
        return self.path / name if name else None

    def ref(self, theme: str) -> str:
        return f"{PREFIX}{self.slug}:{theme}"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def load(path: Path) -> Theme | None:
    """One theme folder, or None (and a log line) if its theme.json is unusable."""
    try:
        raw = json.loads((path / "theme.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("Theme %s skipped: %s", path.name, exc)
        return None
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("theme_name") or path.name)
    slug = _slug(str(raw.get("theme_slug") or name)) or _slug(path.name)
    walls = raw.get("wallpapers") if isinstance(raw.get("wallpapers"), dict) else {}
    wallpapers = {}
    for theme in (LIGHT, DARK):
        file = walls.get(theme)
        # A plain file name inside the theme's own folder; nothing else is followed.
        if isinstance(file, str) and file and Path(file).name == file:
            wallpapers[theme] = file
    style = raw.get("ui_style") if isinstance(raw.get("ui_style"), dict) else {}
    colours = style.get("palette") if isinstance(style.get("palette"), dict) else {}
    palette = {k: v for k, v in colours.items()
               if k in PALETTE_KEYS and isinstance(v, str) and COLOR.match(v)}
    return Theme(slug, name, path, wallpapers, palette, str(style.get("style_name") or ""))


def catalog() -> list[Theme]:
    """Every usable theme in the Themes folder, by name."""
    themes: dict[str, Theme] = {}
    try:
        entries = sorted(os.scandir(folder()), key=lambda e: e.name.lower())
    except OSError:
        return []
    for entry in entries:
        if entry.is_dir() and not entry.name.startswith("."):
            theme = load(Path(entry.path))
            if theme is not None:
                themes.setdefault(theme.slug, theme)
    return sorted(themes.values(), key=lambda t: t.name.lower())


def find(slug: str) -> Theme | None:
    return next((t for t in catalog() if t.slug == slug), None) if slug else None


def is_ref(value: str) -> bool:
    return bool(value) and value.startswith(PREFIX)


def split_ref(value: str) -> tuple[str, str] | None:
    if not is_ref(value):
        return None
    slug, _, theme = value[len(PREFIX):].rpartition(":")
    return (slug, theme) if slug and theme in (LIGHT, DARK) else None


def source(value: str) -> Path | None:
    parts = split_ref(value)
    theme = find(parts[0]) if parts else None
    return theme.wallpaper(parts[1]) if theme else None


def label(value: str) -> str:
    parts = split_ref(value)
    theme = find(parts[0]) if parts else None
    return theme.name.lower() if theme else (parts[0] if parts else "")

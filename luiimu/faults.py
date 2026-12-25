"""Named crash points, for testing recovery from an interrupted operation.

Every persistent write and every Windows wallpaper call passes through point(name).
In normal use nothing happens. Tests install a hook that raises at a chosen point,
then check that the next start recovers. Every name is listed in POINTS, so a test
can try them all.
"""
from __future__ import annotations

POINTS = (
    "before:settings.json", "after:settings.json",
    "before:desktop.json", "after:desktop.json",
    "before:backup", "after:backup",
    "before:set_wallpaper", "after:set_wallpaper",
    "before:write_style", "after:write_style",
)

_hook = None


class SimulatedCrash(BaseException):
    """Raised by a test hook. BaseException, so ordinary `except Exception` won't stop it."""


def point(name: str) -> None:
    if _hook is not None:
        _hook(name)


def install(hook) -> None:
    global _hook
    _hook = hook

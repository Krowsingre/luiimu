"""Real Windows calls. Opt-in, because they change the real theme and wallpaper for a
moment: set LUIIMU_INTEGRATION=1 on Windows (ideally in Windows Sandbox or a test
account). Every test puts things back in a finally block, and the last test checks it."""
import os
import time

import pytest

from luiimu import windows

pytestmark = [pytest.mark.win,
              pytest.mark.skipif(not (windows.IS_WINDOWS and os.environ.get("LUIIMU_INTEGRATION")),
                                 reason="real Windows only, with LUIIMU_INTEGRATION=1")]

_before = {}


def test_remember_the_starting_state():
    _before["theme"] = windows.current_theme()
    _before["wallpaper"] = windows.current_wallpaper()
    _before["style"] = windows.read_style()
    assert _before["theme"] in ("light", "dark", "mixed")


def test_theme_switch_reads_back_both_values():
    start = windows.current_theme()
    other = "dark" if start == "light" else "light"
    try:
        result = windows.set_theme(other)
        assert result.registry_ok and result.confirmed == other, result
        again = windows.set_theme(other)                # already set: still ok
        assert again.registry_ok
    finally:
        if start in ("light", "dark"):
            windows.set_theme(start)


def test_wallpaper_round_trip(tmp_path):
    from PySide6.QtGui import QGuiApplication, QImage
    _app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    pic = tmp_path / "luiimu-integration.jpg"
    img = QImage(64, 64, QImage.Format.Format_RGB32)
    img.fill(0xFF336699)
    assert img.save(str(pic))
    original = windows.current_wallpaper()
    style = windows.read_style()
    try:
        windows.set_wallpaper(str(pic))
        shown = windows.current_wallpaper()
        # Windows may report its own transcoded copy; record which, for desktop.py.
        print("Windows reports", shown, "for", pic)
        assert windows.same_path(shown, str(pic)) or "Transcoded" in shown
    finally:
        windows.write_style(style)
        windows.set_wallpaper(original)
        time.sleep(0.5)


def test_everything_was_put_back():
    assert windows.current_theme() == _before["theme"]
    assert windows.same_path(windows.current_wallpaper(), _before["wallpaper"])
    assert windows.read_style() == _before["style"]

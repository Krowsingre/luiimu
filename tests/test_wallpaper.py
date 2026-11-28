"""Wallpaper remember / apply / restore, on the in-memory stand-in (any OS)."""
import pytest

from luiimu import windows

pytestmark = pytest.mark.skipif(windows.IS_WINDOWS, reason="uses the in-memory stand-in")


def pic(tmp_path, name, data=b"\xff\xd8 jpeg"):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def settle():
    windows.wait_for_wallpaper()


def test_apply_then_restore_puts_back_the_original(tmp_path):
    original = pic(tmp_path, "mine.jpg")
    windows._fake_wallpaper.update(path=original, WallpaperStyle="6")
    saved = windows.capture_wallpaper(tmp_path / "data")
    windows._fake_wallpaper["WallpaperStyle"] = "10"
    windows.apply_wallpaper(pic(tmp_path, "night.jpg"))
    settle()
    assert windows.current_wallpaper().endswith("night.jpg")
    windows.restore_wallpaper(saved)
    settle()
    assert windows.current_wallpaper() == original
    assert windows._fake_wallpaper["WallpaperStyle"] == "6"


def test_restore_uses_the_copy_when_the_original_was_deleted(tmp_path):
    original = pic(tmp_path, "mine.png", b"\x89PNG data")
    windows._fake_wallpaper["path"] = original
    saved = windows.capture_wallpaper(tmp_path / "data")
    assert saved["copy"].endswith("wallpaper-before.png")
    (tmp_path / "mine.png").unlink()
    windows.restore_wallpaper(saved)
    settle()
    assert windows.current_wallpaper() == saved["copy"]


def test_solid_colour_is_restored_as_solid_colour(tmp_path):
    windows._fake_wallpaper["path"] = ""
    saved = windows.capture_wallpaper(tmp_path / "data")
    windows.apply_wallpaper(pic(tmp_path, "day.jpg"))
    windows.restore_wallpaper(saved)
    settle()
    assert windows.current_wallpaper() == ""


def test_missing_picture_leaves_the_desktop_alone(tmp_path):
    windows._fake_wallpaper["path"] = "keep.jpg"
    windows.apply_wallpaper(str(tmp_path / "nope.jpg"))
    settle()
    assert windows.current_wallpaper() == "keep.jpg"

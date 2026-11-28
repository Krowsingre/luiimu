"""The controller with the in-memory Windows stand-in: the wallpaper switcher end to end."""
import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from luiimu import app as luiimu_app, ui, windows  # noqa: E402
from luiimu.core import load_settings  # noqa: E402

pytestmark = pytest.mark.skipif(windows.IS_WINDOWS, reason="uses the in-memory stand-in")


@pytest.fixture
def controller(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    qa = QApplication.instance() or QApplication([])
    c = luiimu_app.Luiimu(qa, True, tmp_path)
    yield c
    c.beat.stop()
    c.tray.hide()
    c.widget.close()


def saved_values(c, **changes):
    s = c.s
    v = {"light_at": s.light_at, "dark_at": s.dark_at, "startup": s.start_with_windows,
         "wallpaper_switch": s.wallpaper_switch,
         "light_wallpaper": s.light_wallpaper, "dark_wallpaper": s.dark_wallpaper,
         "dim": s.dim_dark_wallpaper, "follow_light": s.follow_light}
    v.update(changes)
    return v


def test_switcher_on_applies_and_off_restores_the_earlier_wallpaper(controller, tmp_path):
    mine, day, night = (tmp_path / n for n in ("mine.jpg", "day.jpg", "night.jpg"))
    for f in (mine, day, night):
        f.write_bytes(b"\xff\xd8")
    windows._fake_wallpaper["path"] = str(mine)
    theme = windows.current_theme()
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    windows.wait_for_wallpaper()
    expected = day if theme == "light" else night
    assert windows.current_wallpaper() == str(expected)
    assert load_settings().wallpaper_before["path"] == str(mine)

    controller.choose("dark" if theme == "light" else "light")    # follows the theme
    windows.wait_for_wallpaper()
    assert windows.current_wallpaper() == str(night if theme == "light" else day)

    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    windows.wait_for_wallpaper()
    assert windows.current_wallpaper() == str(mine)
    s = load_settings()
    assert s.wallpaper_switch is False and s.light_wallpaper == str(day)   # presets kept


def test_quick_off_then_on_still_remembers_your_wallpaper(controller, tmp_path, monkeypatch):
    """Windows takes a moment to set a wallpaper. Turning the switcher back on while the
    restore is still pending must not remember luiimu's picture as yours."""
    import time
    mine, day, night = (tmp_path / n for n in ("mine.jpg", "day.jpg", "night.jpg"))
    for f in (mine, day, night):
        f.write_bytes(b"\xff\xd8")
    windows._fake_wallpaper["path"] = str(mine)
    slow = windows._set_wallpaper_now

    def slow_set(path):
        time.sleep(0.3)
        slow(path)
    monkeypatch.setattr(windows, "_set_wallpaper_now", slow_set)
    on = dict(wallpaper_switch=True, light_wallpaper=str(day), dark_wallpaper=str(night))
    controller._settings_saved(saved_values(controller, **on))
    windows.wait_for_wallpaper()
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    controller._settings_saved(saved_values(controller, **on))       # restore still pending
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    windows.wait_for_wallpaper()
    assert windows.current_wallpaper() == str(mine)


def test_reuses_memory_when_your_wallpaper_never_came_back(controller, tmp_path):
    mine, day, night = (tmp_path / n for n in ("mine.jpg", "day.jpg", "night.jpg"))
    for f in (mine, day, night):
        f.write_bytes(b"\xff\xd8")
    windows._fake_wallpaper["path"] = str(mine)
    on = dict(wallpaper_switch=True, light_wallpaper=str(day), dark_wallpaper=str(night))
    controller._settings_saved(saved_values(controller, **on))
    windows.wait_for_wallpaper()
    controller.s.wallpaper_switch = False        # as if the restore never ran
    controller._settings_saved(saved_values(controller, **on))
    assert controller.s.wallpaper_before["path"] == str(mine)


def image(path, color=0xFF8090A0):
    from PySide6.QtGui import QImage
    img = QImage(64, 40, QImage.Format.Format_RGB32)
    img.fill(color)
    assert img.save(str(path))
    return str(path)


def test_dark_mode_dims_your_wallpaper_and_light_puts_it_back(controller, tmp_path):
    from PySide6.QtGui import QColor, QImage
    mine = image(tmp_path / "mine.png", 0xFFC8C8C8)
    windows._fake_wallpaper["path"] = mine
    controller._settings_saved(saved_values(controller, dim=50))
    controller.choose("dark")
    windows.wait_for_wallpaper()
    shown = windows.current_wallpaper()
    assert "wallpaper-dim-50-" in shown
    assert QColor(QImage(shown).pixel(5, 5)).red() < 120          # about half of 200
    controller.choose("light")
    windows.wait_for_wallpaper()
    assert windows.current_wallpaper() == mine
    assert controller.s.wallpaper_active is False


def test_a_wallpaper_you_set_yourself_is_kept(controller, tmp_path):
    mine = image(tmp_path / "mine.png")
    newer = image(tmp_path / "newer.png")
    windows._fake_wallpaper["path"] = mine
    controller._settings_saved(saved_values(controller, dim=30))
    controller.choose("dark")
    windows.wait_for_wallpaper()
    windows._fake_wallpaper["path"] = newer          # you change it in Windows Settings
    controller.choose("light")
    windows.wait_for_wallpaper()
    assert windows.current_wallpaper() == newer


def test_switch_waits_for_full_screen_but_a_click_does_not(controller, monkeypatch):
    controller.choose("light")
    monkeypatch.setattr(windows, "_fake_fullscreen", True)
    controller.s.override = {"theme": "dark", "until": "2999-01-01T00:00"}   # as if scheduled
    controller.heartbeat()
    assert windows.current_theme() == "light" and controller.held == "dark"
    assert "after full screen" in controller.widget.info["status"]
    monkeypatch.setattr(windows, "_fake_fullscreen", False)
    controller.heartbeat()
    assert windows.current_theme() == "dark" and controller.held is None
    monkeypatch.setattr(windows, "_fake_fullscreen", True)
    controller.choose("light")                       # you clicked: no waiting
    assert windows.current_theme() == "light"


def test_battery_saver_can_force_dark_in_auto(controller, monkeypatch):
    controller.choose("auto")
    monkeypatch.setattr(windows, "_fake_power", windows.PowerStatus(True, True, 15))
    controller.set_option("dark_in_battery_saver", True)
    assert windows.current_theme() == "dark"
    assert controller.widget.info["status"] == "auto mode: dark for battery saver"
    controller.choose("light")                       # a hand-picked mode still wins
    assert windows.current_theme() == "light"


def test_glass_pauses_on_battery(controller, monkeypatch):
    monkeypatch.setattr(windows, "_fake_power", windows.PowerStatus(True, False, 80))
    controller.heartbeat()
    assert controller.widget.motion_enabled is False
    controller.set_option("pause_glass_on_battery", False)
    assert controller.widget.motion_enabled is True


class FakeSensor:
    available = True

    def __init__(self, lux):
        self.value = lux

    def lux(self):
        return self.value


def test_auto_follows_room_light(controller):
    controller.sensor = FakeSensor(5)
    controller._settings_saved(saved_values(controller, follow_light=True))
    controller.choose("auto")
    assert windows.current_theme() == "dark"
    assert controller.widget.info["status"] == "auto mode: following room light"
    controller.sensor.value = 800                    # lights on: waits before switching
    controller.heartbeat()
    assert windows.current_theme() == "dark"
    controller.room.wait_s = 0
    controller.heartbeat()
    controller.heartbeat()
    assert windows.current_theme() == "light"


def test_a_builtin_picture_is_copied_and_counts_as_luiimus(controller, tmp_path):
    mine = tmp_path / "mine.jpg"
    mine.write_bytes(b"\xff\xd8")
    windows._fake_wallpaper["path"] = str(mine)
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper="luiimu:definition-light",
                                            dark_wallpaper="luiimu:definition-dark"))
    windows.wait_for_wallpaper()
    shown = windows.current_wallpaper()
    assert shown.endswith(f"definition-{windows.current_theme()}.jpg")
    assert str(tmp_path / "appdata") in shown and controller._is_ours(shown)
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    windows.wait_for_wallpaper()
    assert windows.current_wallpaper() == str(mine)


def test_colour_panel_choice_is_saved(controller):
    controller.widget.color_chosen.emit("green")
    assert load_settings().glass_color == "green" and controller.widget.pal.color == "green"


def test_a_theme_equips_its_wallpapers_and_removing_it_restores_yours(controller, tmp_path):
    mine, day = tmp_path / "mine.jpg", tmp_path / "day.jpg"
    for f in (mine, day):
        f.write_bytes(b"\xff\xd8")
    windows._fake_wallpaper["path"] = str(mine)
    controller._settings_saved(saved_values(controller, light_wallpaper=str(day)))
    controller.set_theme_pack("winter")
    windows.wait_for_wallpaper()
    s = load_settings()
    assert s.theme == "winter" and s.wallpaper_switch
    assert (s.light_wallpaper, s.dark_wallpaper) == ("theme:winter:light", "theme:winter:dark")
    shown = windows.current_wallpaper()
    assert shown.endswith(f"theme-winter-{windows.current_theme()}.png")
    assert controller.widget.theme == "winter" and isinstance(controller.widget.pal, ui.ThemeGlass)

    controller.set_theme_pack("summer")                  # switching themes keeps your setup
    controller.set_theme_pack("")
    windows.wait_for_wallpaper()
    s = load_settings()
    assert s.theme == "" and not s.wallpaper_switch and s.light_wallpaper == str(day)
    assert windows.current_wallpaper() == str(mine)
    assert type(controller.widget.pal) is ui.Mono


def test_the_widgets_theme_list_applies_a_theme(controller):
    controller.widget.theme_chosen.emit("summer")
    assert load_settings().theme == "summer"
    assert ("summer", "Summer") in controller.widget.theme_names

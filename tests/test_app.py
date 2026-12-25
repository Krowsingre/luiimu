"""The controller with luiimu.fakes standing in for Windows, so these run on every OS,
Windows included: the switch, its retries, and the wallpaper switcher end to end."""
import json
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from luiimu import app as luiimu_app, ui  # noqa: E402
from luiimu.core import load_settings  # noqa: E402
from luiimu.fakes import FakeLightSensor, FakeUpdates, FakeWindows  # noqa: E402
from luiimu.windows import PowerStatus  # noqa: E402

pytestmark = pytest.mark.controller


class Harness:
    def __init__(self, tmp_path, monkeypatch):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
        self.qa = QApplication.instance() or QApplication([])
        self.tmp = tmp_path
        self.win = FakeWindows()
        self.updates = FakeUpdates()
        self.asked = []
        self.answer = True
        self.c = None

    def confirm(self, text):
        self.asked.append(text)
        return self.answer

    def start(self):
        self.c = luiimu_app.Luiimu(self.qa, True, self.tmp, services=self.win,
                                   confirm=self.confirm, updates=self.updates)
        settle(self.c)
        return self.c

    def stop(self):
        if self.c is not None:
            self.c.beat.stop()
            self.c.tray.hide()
            self.c.widget.close()
            self.c.desktop_event.disconnect()
            self.c.monitor_event.disconnect()
            self.c.update_event.disconnect()


def settle(c, timeout=10):
    """Let the desktop worker finish, then deliver its results to the Qt thread."""
    for _ in range(4):
        assert c.desktop.wait_idle(timeout)
        for d in list(c.monitor_desktops.values()):
            assert d.wait_idle(timeout)
        if c.update_thread is not None:
            c.update_thread.join(timeout)
        c.app.processEvents()


@pytest.fixture
def harness(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    yield h
    h.stop()


@pytest.fixture
def controller(harness):
    return harness.start()


def saved_values(c, **changes):
    s = c.s
    v = {"light_at": s.light_at, "dark_at": s.dark_at, "startup": s.start_with_windows,
         "wallpaper_switch": s.wallpaper_switch,
         "light_wallpaper": s.light_wallpaper, "dark_wallpaper": s.dark_wallpaper,
         "dim": s.dim_dark_wallpaper, "follow_light": s.follow_light,
         "update_on_launch": s.update_on_launch}
    v.update(changes)
    return v


def test_switcher_on_applies_and_off_restores_the_earlier_wallpaper(controller, tmp_path):
    mine, day, night = (tmp_path / n for n in ("mine.jpg", "day.jpg", "night.jpg"))
    for f in (mine, day, night):
        f.write_bytes(b"\xff\xd8")
    controller.w.wallpaper = str(mine)
    theme = controller.w.current_theme()
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    settle(controller)
    expected = day if theme == "light" else night
    assert controller.w.wallpaper == str(expected)
    assert load_settings().wallpaper_before["path"] == str(mine)

    controller.choose("dark" if theme == "light" else "light")    # follows the theme
    settle(controller)
    assert controller.w.wallpaper == str(night if theme == "light" else day)

    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    settle(controller)
    assert controller.w.wallpaper == str(mine)
    s = load_settings()
    assert s.wallpaper_switch is False and s.light_wallpaper == str(day)   # presets kept


def test_quick_off_then_on_still_remembers_your_wallpaper(controller, tmp_path):
    """Windows takes a moment to set a wallpaper. Turning the switcher back on while the
    restore is still pending must not remember luiimu's picture as yours."""
    mine, day, night = (tmp_path / n for n in ("mine.jpg", "day.jpg", "night.jpg"))
    for f in (mine, day, night):
        f.write_bytes(b"\xff\xd8")
    controller.w.wallpaper = str(mine)
    controller.w.set_wallpaper_delay = 0.3
    on = dict(wallpaper_switch=True, light_wallpaper=str(day), dark_wallpaper=str(night))
    controller._settings_saved(saved_values(controller, **on))
    settle(controller)
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    controller._settings_saved(saved_values(controller, **on))       # restore still pending
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    settle(controller)
    assert controller.w.wallpaper == str(mine)


def test_turning_back_on_during_a_failed_restore_keeps_your_original(controller, tmp_path):
    mine, day, night = (tmp_path / n for n in ("mine.jpg", "day.jpg", "night.jpg"))
    for f in (mine, day, night):
        f.write_bytes(b"\xff\xd8")
    controller.w.wallpaper = str(mine)
    on = dict(wallpaper_switch=True, light_wallpaper=str(day), dark_wallpaper=str(night))
    controller._settings_saved(saved_values(controller, **on))
    settle(controller)
    controller.w.fail_set_wallpaper = True
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    settle(controller)
    assert controller.desktop.snapshot()["state"] == "failed"
    controller.w.fail_set_wallpaper = False
    controller._settings_saved(saved_values(controller, **on))       # on again
    settle(controller)
    assert controller.desktop.snapshot()["original"]["path"] == str(mine)
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    settle(controller)
    assert controller.w.wallpaper == str(mine)


def image(path, color=0xFF8090A0):
    from PySide6.QtGui import QImage
    img = QImage(64, 40, QImage.Format.Format_RGB32)
    img.fill(color)
    assert img.save(str(path))
    return str(path)


def test_dark_mode_dims_your_wallpaper_and_light_puts_it_back(controller, tmp_path):
    from PySide6.QtGui import QColor, QImage
    mine = image(tmp_path / "mine.png", 0xFFC8C8C8)
    controller.w.wallpaper = mine
    controller._settings_saved(saved_values(controller, dim=50))
    controller.choose("dark")
    settle(controller)
    shown = controller.w.wallpaper
    assert "wallpaper-dim-50-" in shown
    assert QColor(QImage(shown).pixel(5, 5)).red() < 120          # about half of 200
    controller.choose("light")
    settle(controller)
    assert controller.w.wallpaper == mine
    assert controller.s.wallpaper_active is False


def test_a_wallpaper_you_set_yourself_is_kept(controller, tmp_path):
    mine = image(tmp_path / "mine.png")
    newer = image(tmp_path / "newer.png")
    controller.w.wallpaper = mine
    controller._settings_saved(saved_values(controller, dim=30))
    controller.choose("dark")
    settle(controller)
    controller.w.wallpaper = newer          # you change it in Windows Settings
    controller.choose("light")
    settle(controller)
    assert controller.w.wallpaper == newer


def test_switch_waits_for_full_screen_but_a_click_does_not(controller):
    controller.choose("light")
    controller.w.fullscreen = True
    controller.s.override = {"theme": "dark", "until_utc": "2099-01-01T00:00:00Z"}  # scheduled
    controller.heartbeat()
    assert controller.w.current_theme() == "light" and controller.held == "dark"
    assert "after full screen" in controller.widget.info["status"]
    controller.w.fullscreen = False
    controller.heartbeat()
    assert controller.w.current_theme() == "dark" and controller.held is None
    controller.w.fullscreen = True
    controller.choose("light")                       # you clicked: no waiting
    assert controller.w.current_theme() == "light"


def test_battery_saver_can_force_dark_in_auto(controller):
    controller.choose("auto")
    controller.w.power = PowerStatus(True, True, 15)
    controller.set_option("dark_in_battery_saver", True)
    assert controller.w.current_theme() == "dark"
    assert controller.widget.info["status"] == "auto mode: dark for battery saver"
    controller.choose("light")                       # a hand-picked mode still wins
    assert controller.w.current_theme() == "light"


def test_glass_pauses_on_battery(controller):
    controller.w.power = PowerStatus(True, False, 80)
    controller.heartbeat()
    assert controller.widget.motion_enabled is False
    controller.set_option("pause_glass_on_battery", False)
    assert controller.widget.motion_enabled is True


def test_auto_follows_room_light(controller):
    controller.sensor = FakeLightSensor(5)
    controller._settings_saved(saved_values(controller, follow_light=True))
    controller.choose("auto")
    assert controller.w.current_theme() == "dark"
    assert controller.widget.info["status"] == "auto mode: following room light"
    controller.sensor.value = 800                    # lights on: waits before switching
    controller.heartbeat()
    assert controller.w.current_theme() == "dark"
    controller.room.wait_s = 0
    controller.heartbeat()
    controller.heartbeat()
    assert controller.w.current_theme() == "light"


def test_a_builtin_picture_is_copied_and_counts_as_luiimus(controller, tmp_path):
    mine = tmp_path / "mine.jpg"
    mine.write_bytes(b"\xff\xd8")
    controller.w.wallpaper = str(mine)
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper="luiimu:definition-light",
                                            dark_wallpaper="luiimu:definition-dark"))
    settle(controller)
    shown = controller.w.wallpaper
    assert shown.endswith(f"definition-{controller.w.current_theme()}.jpg")
    assert str(tmp_path / "appdata") in shown
    assert controller.desktop.snapshot()["last_applied"]["set"] == shown
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    settle(controller)
    assert controller.w.wallpaper == str(mine)


def test_colour_panel_choice_is_saved(controller):
    controller.widget.color_chosen.emit("green")
    assert load_settings().glass_color == "green" and controller.widget.pal.color == "green"


def test_a_theme_equips_its_wallpapers_and_removing_it_restores_yours(controller, tmp_path):
    mine, day = tmp_path / "mine.jpg", tmp_path / "day.jpg"
    for f in (mine, day):
        f.write_bytes(b"\xff\xd8")
    controller.w.wallpaper = str(mine)
    controller._settings_saved(saved_values(controller, light_wallpaper=str(day)))
    controller.set_theme_pack("winter")
    settle(controller)
    s = load_settings()
    assert s.theme == "winter" and s.wallpaper_switch
    assert (s.light_wallpaper, s.dark_wallpaper) == ("theme:winter:light", "theme:winter:dark")
    shown = controller.w.wallpaper
    assert shown.endswith(f"theme-winter-{controller.w.current_theme()}.png")
    assert controller.widget.theme == "winter" and isinstance(controller.widget.pal, ui.ThemeGlass)

    controller.set_theme_pack("summer")                  # switching themes keeps your setup
    controller.set_theme_pack("")
    settle(controller)
    s = load_settings()
    assert s.theme == "" and not s.wallpaper_switch and s.light_wallpaper == str(day)
    assert controller.w.wallpaper == str(mine)
    assert type(controller.widget.pal) is ui.Mono


def test_the_widgets_theme_list_applies_a_theme(controller):
    controller.widget.theme_chosen.emit("summer")
    assert load_settings().theme == "summer"
    assert ("summer", "Summer") in controller.widget.theme_names


# ---------------------------------------------------------------- 2.8.3: switch results

def messages(c):
    sent = []
    c.tray.showMessage = lambda title, text, *a: sent.append(text)
    return sent


def test_a_failed_switch_is_not_counted_as_done_and_is_retried(controller, tmp_path):
    controller.choose("light")
    day, night = tmp_path / "day.jpg", tmp_path / "night.jpg"
    for f in (day, night):
        f.write_bytes(b"\xff\xd8")
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    settle(controller)
    assert controller.w.wallpaper == str(day)
    sent = messages(controller)
    controller.w.fail_system = True                  # Windows takes half the change
    controller.choose("dark")
    settle(controller)
    assert controller.w.current_theme() == "mixed" and controller.applied != "dark"
    assert controller.w.wallpaper == str(day)        # wallpaper waits for a confirmed theme
    assert controller.widget.info["status"] == "couldn't switch to dark · retrying"
    controller.heartbeat()
    controller.heartbeat()                           # still waiting: no second write, no spam
    assert len(sent) == 1
    controller.w.fail_system = False
    controller.retry_at = 0                          # the retry is due
    controller.heartbeat()
    settle(controller)
    assert controller.applied == "dark" and controller.w.current_theme() == "dark"
    assert controller.w.wallpaper == str(night)
    assert controller.failed is None and "retrying" not in controller.widget.info["status"]


def test_going_back_after_a_half_switch_repairs_it(controller):
    controller.choose("light")
    want = ["light"]
    controller._effective = lambda d: (want[0], None)  # Auto asks for what `want` says
    controller.heartbeat()
    assert controller.applied == "light"
    controller.w.fail_system = True                   # dark only half lands
    want[0] = "dark"
    controller.heartbeat()
    assert controller.w.current_theme() == "mixed"
    controller.w.fail_system = False
    want[0] = "light"                                 # the reason for dark went away
    controller.heartbeat()
    assert controller.w.current_theme() == "light" and controller.applied == "light"


def test_retries_back_off(controller):
    controller.choose("light")
    controller.w.fail_apps = True
    controller.choose("dark")
    controller.retry_at = 0
    controller.heartbeat()
    assert controller.failures == 2 and controller.retry_at - time.monotonic() > 10


def test_a_failed_broadcast_is_retried_without_rewriting(controller, monkeypatch):
    monkeypatch.setattr(luiimu_app, "BROADCAST_RETRY_MS", (0, 0, 0))
    controller.choose("light")
    controller.w.fail_broadcast = True
    controller.choose("dark")
    assert controller.applied == "dark"              # the registry is the source of truth
    before = controller.w.broadcasts
    for _ in range(5):
        controller.app.processEvents()
        time.sleep(0.01)
    assert controller.w.broadcasts > before


def test_a_mixed_theme_you_set_later_is_left_alone(controller):
    controller.choose("light")
    controller.choose("dark")
    controller.w.apps = "light"                      # you changed apps in Windows Settings
    controller.heartbeat()
    assert controller.w.current_theme() == "mixed"


def test_a_crash_inside_set_theme_is_a_failed_switch(controller):
    controller.choose("light")

    def boom(*a):
        raise RuntimeError("bug")
    controller.w.set_theme = boom
    controller.choose("dark")
    assert controller.failed == "dark" and controller.applied != "dark"


# ---------------------------------------------------------------- 2.8.3: the desktop

def pictures(tmp_path):
    out = []
    for n in ("mine.jpg", "day.jpg", "night.jpg"):
        (tmp_path / n).write_bytes(b"\xff\xd8 " + n.encode())
        out.append(tmp_path / n)
    return out


def test_the_first_time_asks_and_cancel_leaves_the_desktop_alone(harness, tmp_path):
    mine, day, night = pictures(tmp_path)
    harness.win.wallpaper = str(mine)
    harness.answer = False
    c = harness.start()
    c.choose("light")
    c._settings_saved(saved_values(c, wallpaper_switch=True, light_wallpaper=str(day),
                                   dark_wallpaper=str(night)))
    settle(c)
    assert len(harness.asked) == 1 and "slideshow" in harness.asked[0]
    assert c.w.wallpaper == str(mine) and not load_settings().wallpaper_switch
    harness.answer = True
    c._settings_saved(saved_values(c, wallpaper_switch=True, light_wallpaper=str(day),
                                   dark_wallpaper=str(night)))
    settle(c)
    assert c.w.wallpaper == str(day) and load_settings().wallpaper_notice_seen
    c._settings_saved(saved_values(c, wallpaper_switch=False))
    c._settings_saved(saved_values(c, wallpaper_switch=True))
    settle(c)
    assert len(harness.asked) == 2                   # only until you said yes once


def test_a_wallpaper_you_change_pauses_switching_until_you_resume(controller, tmp_path):
    mine, day, night = pictures(tmp_path)
    newer = tmp_path / "newer.jpg"
    newer.write_bytes(b"\xff\xd8 newer")
    controller.choose("light")
    controller.w.wallpaper = str(mine)
    sent = messages(controller)
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    settle(controller)
    controller.w.wallpaper = str(newer)              # you, in Windows Settings
    controller.choose("dark")
    settle(controller)
    assert controller.w.wallpaper == str(newer)      # kept
    assert controller.desktop_state == "suspended" and controller.widget.wallpaper_paused
    assert any("paused" in m for m in sent)
    controller.choose("light")
    settle(controller)
    assert controller.w.wallpaper == str(newer)      # still paused
    controller.resume_wallpaper()
    settle(controller)
    assert controller.w.wallpaper == str(day)
    assert controller.desktop.snapshot()["original"]["path"] == str(newer)
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    settle(controller)
    assert controller.w.wallpaper == str(newer)      # your newer choice comes back


def test_a_luiimu_picture_you_pick_yourself_is_still_your_choice(controller, tmp_path):
    mine, day, night = pictures(tmp_path)
    controller.choose("light")
    controller.w.wallpaper = str(mine)
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    settle(controller)
    controller.w.wallpaper = str(night)              # one of luiimu's presets, chosen by you
    controller.choose("light")                       # still light: luiimu would show day
    settle(controller)
    assert controller.desktop_state == "suspended" and controller.w.wallpaper == str(night)


def test_missing_settings_while_active_puts_your_wallpaper_back(harness, tmp_path):
    mine, day, night = pictures(tmp_path)
    harness.win.wallpaper = str(mine)
    c = harness.start()
    c._settings_saved(saved_values(c, wallpaper_switch=True, light_wallpaper=str(day),
                                   dark_wallpaper=str(night)))
    settle(c)
    harness.stop()
    appdata = tmp_path / "appdata" / "luiimu"
    (appdata / "settings.json").unlink()
    (appdata / "settings.json.bak").unlink()          # both gone
    harness.c = None
    c = harness.start()
    assert c.w.wallpaper == str(mine)
    assert json.loads((appdata / "desktop.json").read_text())["state"] == "inactive"


def test_a_2_8_2_setup_is_migrated(harness, tmp_path):
    mine, day, night = pictures(tmp_path)
    appdata = tmp_path / "appdata" / "luiimu"
    appdata.mkdir(parents=True)
    copy = appdata / "wallpaper-before.jpg"
    copy.write_bytes(mine.read_bytes())
    (appdata / "settings.json").write_text(json.dumps({
        "wallpaper_switch": True, "light_wallpaper": str(day), "dark_wallpaper": str(night),
        "wallpaper_active": True,
        "wallpaper_before": {"path": str(mine), "style": {"WallpaperStyle": "6"},
                             "copy": str(copy)},
        "override": {"theme": "light", "until": "2099-01-01T07:00"}}))
    harness.win.wallpaper = str(day)                  # 2.8.2's preset is showing
    c = harness.start()
    rec = c.desktop.snapshot()
    assert rec["state"] == "active" and rec["original"]["path"] == str(mine)
    assert rec["original"]["backup"] == "wallpaper-before.jpg"
    c._settings_saved(saved_values(c, wallpaper_switch=False))
    settle(c)
    assert c.w.wallpaper == str(mine) and c.w.style["WallpaperStyle"] == "6"


def test_a_damaged_desktop_record_changes_nothing(harness, tmp_path):
    mine, day, night = pictures(tmp_path)
    appdata = tmp_path / "appdata" / "luiimu"
    appdata.mkdir(parents=True)
    (appdata / "desktop.json").write_text("{ nope")
    (appdata / "settings.json").write_text(json.dumps({
        "wallpaper_switch": True, "light_wallpaper": str(day), "dark_wallpaper": str(night),
        "wallpaper_notice_seen": True}))
    harness.win.wallpaper = str(mine)
    c = harness.start()
    assert c.w.wallpaper == str(mine)
    assert list(appdata.glob("desktop.json.corrupt-*"))
    assert json.loads((appdata / "desktop.json").read_text())["error"] == "unreadable"


def test_the_ui_thread_never_waits_for_a_slow_wallpaper(controller, tmp_path):
    mine, day, night = pictures(tmp_path)
    controller.w.wallpaper = str(mine)
    controller.w.set_wallpaper_delay = 1.0
    started = time.monotonic()
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    controller.choose("dark")
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    assert time.monotonic() - started < 0.5
    settle(controller)
    assert controller.w.wallpaper == str(mine)


def test_quitting_does_not_wait(controller, tmp_path):
    controller.w.set_wallpaper_delay = 2.0
    mine, day, night = pictures(tmp_path)
    controller.w.wallpaper = str(mine)
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    started = time.monotonic()
    controller.quit()
    assert time.monotonic() - started < 0.5
    controller.w.set_wallpaper_delay = 0
    settle(controller)


def test_resume_in_the_tray_only_when_paused(controller):
    controller._populate_tray_menu()
    labels = [a.text() for a in controller.menu.actions()]
    assert "Resume wallpaper switching" not in labels
    controller.desktop_state = "suspended"
    controller._populate_tray_menu()
    assert "Resume wallpaper switching" in [a.text() for a in controller.menu.actions()]


def test_a_failed_restore_warns_once_and_keeps_the_record(controller, tmp_path):
    mine, day, night = pictures(tmp_path)
    controller.w.wallpaper = str(mine)
    controller._settings_saved(saved_values(controller, wallpaper_switch=True,
                                            light_wallpaper=str(day), dark_wallpaper=str(night)))
    settle(controller)
    sent = messages(controller)
    mine.unlink()
    for f in (tmp_path / "appdata" / "luiimu").glob("wallpaper-before-*"):
        f.unlink()                                    # original and backup both gone
    controller._settings_saved(saved_values(controller, wallpaper_switch=False))
    settle(controller)
    assert controller.desktop_state == "failed" and len(sent) == 1
    assert load_settings().wallpaper_active is True   # 2.8.2's keys still say so


# ---------------------------------------------------------------- updates

from luiimu.updater import Update  # noqa: E402

NEWER = Update("99.0.0", "https://github.com/x/luiimu-setup-99.0.0.exe", "b" * 64, 10)


def start_with(harness, **settings):
    """Start with these settings already saved, as after an earlier run."""
    from luiimu.core import Settings, save_settings
    s = Settings(**settings)
    save_settings(s)
    return harness.start()


def test_update_on_launch_is_on_by_default_and_installs_a_newer_release(harness):
    harness.updates.latest = NEWER
    c = harness.start()
    assert c.s.update_on_launch
    assert harness.updates.downloads == ["99.0.0"]
    assert harness.updates.installs == ["luiimu-setup-99.0.0.exe"]
    assert c.update_state == "installing" and load_settings().update_attempted == "99.0.0"


def test_no_update_means_no_install_and_nothing_remembered(harness):
    c = harness.start()
    assert harness.updates.checks == 1 and not harness.updates.installs
    assert c.update_state == "idle" and c.s.update_available is None


def test_with_update_on_launch_off_the_button_finds_and_remembers_an_update(harness):
    harness.updates.latest = NEWER
    c = start_with(harness, update_on_launch=False)
    assert harness.updates.checks == 0                       # no network at launch
    assert c.widget.update_button_text() == "check for updates"
    c.update_clicked()
    settle(c)
    assert c.update_state == "available" and c.widget.update_button_text() == "update now"
    assert not harness.updates.installs                      # pressing check only checks
    assert load_settings().update_available["version"] == "99.0.0"

    # Closed without updating: the next launch still says "update now", with no check.
    harness.stop()
    harness.updates.checks = 0
    c = harness.start()
    assert harness.updates.checks == 0
    assert c.update_state == "available" and c.widget.update_button_text() == "update now"
    assert c.widget.update_version == "99.0.0"
    c.update_clicked()
    settle(c)
    assert harness.updates.installs == ["luiimu-setup-99.0.0.exe"]


def test_update_now_uses_the_saved_update_when_offline(harness):
    c = start_with(harness, update_on_launch=False, update_available=NEWER.as_dict())
    harness.updates.fail_check = True
    c.update_clicked()
    settle(c)
    assert harness.updates.installs == ["luiimu-setup-99.0.0.exe"]


def test_a_saved_update_that_is_already_installed_is_forgotten(harness):
    old = Update("1.0.0", NEWER.url, NEWER.sha256, 10).as_dict()
    c = start_with(harness, update_on_launch=False, update_available=old,
                   update_attempted="1.0.0")
    assert c.update_state == "idle" and c.s.update_available is None
    assert load_settings().update_attempted == ""


def test_a_failed_install_is_not_retried_at_every_launch(harness):
    harness.updates.latest = NEWER
    c = start_with(harness, update_attempted="99.0.0")
    assert harness.updates.checks == 1 and not harness.updates.installs
    assert c.update_state == "available"                     # you can still press update now
    c.update_clicked()
    settle(c)
    assert harness.updates.installs == ["luiimu-setup-99.0.0.exe"]


def test_manual_check_reports_up_to_date_and_failure(harness):
    c = start_with(harness, update_on_launch=False)
    c.update_clicked()
    settle(c)
    assert c.update_state == "current" and c.widget.update_note() == "you're up to date"
    c._update_note_over()
    assert c.update_state == "idle"
    harness.updates.fail_check = True
    c.update_clicked()
    settle(c)
    assert c.update_state == "failed" and c.widget.update_note() == "couldn't check"


def test_a_failed_download_keeps_update_now(harness):
    harness.updates.latest = NEWER
    harness.updates.fail_download = True
    c = harness.start()
    assert not harness.updates.installs
    assert c.update_state == "available" and not c.update_busy


def test_update_on_launch_is_saved_from_settings(harness):
    c = harness.start()
    c._settings_saved(saved_values(c, update_on_launch=False))
    assert load_settings().update_on_launch is False


# ---------------------------------------------------------------- wait while typing

def scheduled(c, theme):
    """Make the schedule (not a click) want `theme`."""
    c.s.override = {"theme": theme, "until_utc": "2099-01-01T00:00:00Z"}


def typing_on(c):
    c._settings_saved(saved_values(c, wait_typing=True))
    assert c.activity.active


def test_typing_detection_is_off_until_turned_on(controller):
    assert controller.s.wait_typing is False and not controller.activity.active
    typing_on(controller)
    controller._settings_saved(saved_values(controller, wait_typing=False))
    assert not controller.activity.active and controller.activity.last_key is None


def test_a_scheduled_switch_waits_for_a_pause_in_typing(controller):
    controller.choose("light")
    typing_on(controller)
    controller.activity.key_pressed()
    scheduled(controller, "dark")
    controller.heartbeat()
    assert controller.w.current_theme() == "light"
    assert controller.held == "dark" and controller.widget.info["status"] == "dark after typing"
    controller.activity.last_key -= luiimu_app.TYPING_QUIET_S   # a pause
    controller.heartbeat()
    assert controller.w.current_theme() == "dark" and controller.held is None


def test_typing_holds_for_two_minutes_at_most(controller, monkeypatch):
    controller.choose("light")
    typing_on(controller)
    scheduled(controller, "dark")
    clock = [1000.0]
    monkeypatch.setattr(luiimu_app.time, "monotonic", lambda: clock[0])
    controller.last_beat_mono = clock[0]
    for _ in range(59):                      # 59 beats of 2 s, typing all the time
        controller.activity.last_key = clock[0]
        controller.heartbeat()
        clock[0] += 2
    assert controller.w.current_theme() == "light"
    for _ in range(3):
        controller.activity.last_key = clock[0]
        controller.heartbeat()
        clock[0] += 2
    assert controller.w.current_theme() == "dark"


def test_the_allowance_pauses_while_full_screen_also_holds(controller, monkeypatch):
    controller.choose("light")
    typing_on(controller)
    scheduled(controller, "dark")
    clock = [1000.0]
    monkeypatch.setattr(luiimu_app.time, "monotonic", lambda: clock[0])
    controller.last_beat_mono = clock[0]
    controller.w.fullscreen = True
    for _ in range(100):                     # 200 s of full screen while typing
        controller.activity.last_key = clock[0]
        controller.heartbeat()
        clock[0] += 2
    assert controller.held_for == "full screen" and controller.typing_held_s == 0
    controller.w.fullscreen = False
    controller.activity.last_key = clock[0]
    controller.heartbeat()                   # typing takes over with its full allowance
    assert controller.held_for == "typing" and controller.w.current_theme() == "light"


def test_a_click_and_waking_from_sleep_never_wait_for_typing(controller):
    controller.choose("light")
    typing_on(controller)
    controller.activity.key_pressed()
    controller.choose("dark")                # you asked
    assert controller.w.current_theme() == "dark"
    scheduled(controller, "light")
    controller.activity.key_pressed()
    controller.last_beat = controller.last_beat.replace(year=2000)   # a long sleep
    controller.heartbeat()
    assert controller.w.current_theme() == "light"


def test_an_overtaken_request_gets_a_fresh_allowance(controller):
    controller.choose("light")
    typing_on(controller)
    scheduled(controller, "dark")
    controller.activity.key_pressed()
    controller.heartbeat()
    controller.typing_held_s = 100
    scheduled(controller, "light")           # the schedule no longer wants dark
    controller.heartbeat()
    assert controller.held is None and controller.w.current_theme() == "light"
    assert controller.typing_held_s == 0



# ---------------------------------------------------------------- per-screen pictures

from luiimu.monitors import DWPOS_FILL, DWPOS_SPAN, FakeMonitors  # noqa: E402

A, B = "\\\\?\\DISPLAY#A#1", "\\\\?\\DISPLAY#B#2"


@pytest.fixture
def two_screens(harness, tmp_path):
    harness.win.monitors = FakeMonitors((A, B))
    pics = {}
    for n in ("mineA", "mineB", "day", "night", "nightB"):
        (tmp_path / f"{n}.jpg").write_bytes(b"\xff\xd8 " + n.encode() * 20)
        pics[n] = str(tmp_path / f"{n}.jpg")
    harness.win.monitors.pictures = {A: pics["mineA"], B: pics["mineB"]}
    c = harness.start()
    c.choose("light")
    return c, harness.win.monitors, pics


def per_screen(c, pics, **extra):
    v = saved_values(c, wallpaper_switch=True, light_wallpaper=pics["day"],
                     dark_wallpaper=pics["night"],
                     monitor_wallpapers={B: {"dark": pics["nightB"], "label": "screen 2"}},
                     **extra)
    c._settings_saved(v)
    settle(c)


def test_each_screen_gets_its_own_picture_and_comes_back(two_screens):
    c, m, pics = two_screens
    assert c.widget.screens == [(A, "screen 1"), (B, "screen 2")]
    per_screen(c, pics)
    assert m.pictures == {A: pics["day"], B: pics["day"]}     # B has no light picture of its own
    c.choose("dark")
    settle(c)
    assert m.pictures == {A: pics["night"], B: pics["nightB"]}
    c._settings_saved(saved_values(c, wallpaper_switch=False))
    settle(c)
    assert m.pictures == {A: pics["mineA"], B: pics["mineB"]}


def test_the_whole_desktop_gives_way_to_per_screen_pictures(two_screens, tmp_path):
    c, m, pics = two_screens
    c.w.wallpaper = pics["mineA"]
    c._settings_saved(saved_values(c, wallpaper_switch=True, light_wallpaper=pics["day"],
                                   dark_wallpaper=pics["night"]))
    settle(c)
    assert c.w.wallpaper == pics["day"] and c.desktop.snapshot()["state"] == "active"
    per_screen(c, pics)
    assert c.desktop.snapshot()["state"] == "inactive" and c.w.wallpaper == pics["mineA"]
    assert m.pictures[A] == pics["day"]
    # and back: the screens let go before the whole desktop takes over again
    c._settings_saved(saved_values(c, monitor_wallpapers={}))
    settle(c)
    assert m.pictures == {A: pics["mineA"], B: pics["mineB"]}
    assert c.w.wallpaper == pics["day"]


def test_your_change_on_one_screen_pauses_only_that_screen(two_screens):
    c, m, pics = two_screens
    per_screen(c, pics)
    m.pictures[B] = pics["mineA"]                 # you set screen 2 yourself
    c.choose("dark")
    settle(c)
    assert m.pictures == {A: pics["night"], B: pics["mineA"]}
    assert c.widget.wallpaper_paused
    c.resume_wallpaper()
    settle(c)
    assert m.pictures[B] == pics["nightB"] and not c.widget.wallpaper_paused


def test_span_becomes_fill_and_comes_back(two_screens, harness):
    c, m, pics = two_screens
    m.pos = DWPOS_SPAN
    per_screen(c, pics)
    assert any("Span" in q for q in harness.asked) and m.pos == DWPOS_FILL
    assert c.s.span_restore
    c._settings_saved(saved_values(c, monitor_wallpapers={}))
    settle(c)
    assert m.pos == DWPOS_SPAN and not c.s.span_restore


def test_declining_fill_keeps_span_and_one_picture(two_screens, harness):
    c, m, pics = two_screens
    m.pos = DWPOS_SPAN
    harness.answer = True
    c.s.wallpaper_notice_seen = True
    harness.answer = False
    per_screen(c, pics)
    assert m.pos == DWPOS_SPAN and not c.monitor_desktops


def test_an_unplugged_screen_keeps_its_record_until_it_returns(two_screens):
    c, m, pics = two_screens
    per_screen(c, pics)
    m.connected[B] = False
    c._screens_changed()
    settle(c)
    assert c.widget.screens == []                  # one screen: no chips
    assert c.monitor_desktops[B].snapshot()["state"] == "active"   # waiting for B
    m.connected[B] = True
    c._screens_changed()
    settle(c)
    assert m.pictures[B] == pics["day"]


def test_a_theme_pack_shows_its_pair_on_every_screen(two_screens):
    c, m, pics = two_screens
    per_screen(c, pics)
    assert c._per_screen(c._connected_screens())
    c.s.theme = "winter"
    assert not c._per_screen(c._connected_screens())   # the theme is a layer on top
    assert B in c.s.monitor_wallpapers                 # your choices stay saved


def test_per_screen_waits_for_a_capture_still_under_way(two_screens):
    import threading
    c, m, pics = two_screens
    c.w.wallpaper = pics["mineA"]
    gate, started = threading.Event(), threading.Event()
    real = c.w.read_style

    def slow_style():
        started.set()
        gate.wait(5)
        return real()
    c.w.read_style = slow_style
    c._settings_saved(saved_values(c, wallpaper_switch=True, light_wallpaper=pics["day"],
                                   dark_wallpaper=pics["night"]))
    assert started.wait(5)                     # the whole desktop is backing up yours
    per_screen_values = saved_values(
        c, wallpaper_switch=True, light_wallpaper=pics["day"], dark_wallpaper=pics["night"],
        monitor_wallpapers={B: {"dark": pics["nightB"], "label": "screen 2"}})
    c._settings_saved(per_screen_values)
    assert m.pictures == {A: pics["mineA"], B: pics["mineB"]}   # screens wait their turn
    gate.set()
    c.w.read_style = real
    settle(c)
    assert c.desktop.snapshot()["state"] == "inactive" and c.w.wallpaper == pics["mineA"]
    assert m.pictures == {A: pics["day"], B: pics["day"]}

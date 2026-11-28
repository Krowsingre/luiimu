"""Run with:  py -m pytest tests   (works on any OS; no Windows calls)."""
from datetime import datetime, time

from luiimu.core import (DARK, LIGHT, Settings, decide, format_clock, load_settings,
                         make_override, next_transition, save_settings, scheduled_theme)

L, D = time(7, 0), time(19, 0)


def at(h, m=0, day=13):
    return datetime(2026, 10, day, h, m)


def test_default_schedule():
    assert scheduled_theme(at(6, 59), L, D) == DARK
    assert scheduled_theme(at(7, 0), L, D) == LIGHT
    assert scheduled_theme(at(18, 59), L, D) == LIGHT
    assert scheduled_theme(at(19, 0), L, D) == DARK
    assert scheduled_theme(at(0, 0), L, D) == DARK


def test_dark_before_light_in_the_day():
    # e.g. a night-shift schedule: dark 05:00, light 13:00
    assert scheduled_theme(at(4), time(13), time(5)) == LIGHT
    assert scheduled_theme(at(6), time(13), time(5)) == DARK
    assert scheduled_theme(at(14), time(13), time(5)) == LIGHT


def test_next_transition_rolls_to_tomorrow():
    assert next_transition(at(20), L, D) == (at(7, day=14), LIGHT)
    assert next_transition(at(7), L, D) == (at(19), DARK)       # strictly after now
    assert next_transition(at(6, 59), L, D) == (at(7), LIGHT)


def test_override_lasts_until_next_transition_then_expires():
    s = Settings()
    s.override = make_override(at(10), s, DARK)      # dark during the day
    assert s.override["until"] == "2026-10-13T19:00"
    d = decide(at(18, 59), s)
    assert (d.theme, d.auto, d.override_expired) == (DARK, False, False)
    d = decide(at(19, 0), s)
    assert (d.theme, d.auto, d.override_expired) == (DARK, True, True)


def test_override_survives_sleep_past_its_end():
    s = Settings()
    s.override = make_override(at(20), s, LIGHT)     # light in the evening, until 07:00
    d = decide(at(8, day=14), s)                     # machine woke next morning
    assert (d.theme, d.auto, d.override_expired) == (LIGHT, True, True)


def test_settings_round_trip_and_bad_values(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings(light_at="06:30", dark_at="20:15", widget_x=40, widget_y=50, widget_pinned=True)
    s.override = {"theme": DARK, "until": "2026-10-13T20:15"}
    save_settings(s, path)
    assert load_settings(path) == s

    path.write_text('{"light_at": "25:99", "dark_at": 7, "widget_x": "x", '
                    '"override": {"theme": "blue"}}', encoding="utf-8")
    loaded = load_settings(path)
    assert (loaded.light_at, loaded.dark_at, loaded.widget_x, loaded.override) == \
        ("07:00", "19:00", None, None)

    path.write_text("not json", encoding="utf-8")
    assert load_settings(path) == Settings()


def test_clock_format():
    assert format_clock(at(0, 5)) == "12:05 AM"
    assert format_clock(at(19)) == "7:00 PM"
    assert format_clock(time(12, 30)) == "12:30 PM"


def test_wallpaper_for_each_setup():
    from luiimu.core import wallpaper_for
    s = Settings(light_wallpaper="a.jpg")
    assert wallpaper_for(s, LIGHT) == ("own", None) == wallpaper_for(s, DARK)
    s.dim_dark_wallpaper = 40
    assert wallpaper_for(s, DARK) == ("dim", 40) and wallpaper_for(s, LIGHT) == ("own", None)
    s.wallpaper_switch = True                    # pictures win over dimming
    assert wallpaper_for(s, LIGHT) == ("picture", "a.jpg")
    assert wallpaper_for(s, DARK) == ("leave", None)


def test_room_light_waits_before_changing_its_mind():
    from luiimu.core import RoomLight
    r = RoomLight(40, 150, wait_s=120)
    assert r.update(500, 0) == LIGHT             # first reading decides at once
    assert r.update(10, 10) == LIGHT             # dark, but not for long enough yet
    assert r.update(90, 60) == LIGHT             # in between: keeps the answer, resets wait
    assert r.update(10, 70) == LIGHT
    assert r.update(10, 189) == LIGHT
    assert r.update(10, 190) == DARK             # dark for the full 120 s
    assert r.update(None, 200) == DARK           # no reading: no change
    assert RoomLight(40, 150, 120).update(60, 0) == DARK   # below the midpoint


def test_new_settings_are_validated(tmp_path):
    import json
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"dim_dark_wallpaper": 47, "glass_color": "plaid",
                                "light_dark_below_lux": 25, "hold_fullscreen": "yes"}))
    s = load_settings(path)
    assert s.dim_dark_wallpaper == 50 and s.glass_color == "mono"
    assert s.light_dark_below_lux == 25.0 and s.hold_fullscreen is True


def test_settings_from_2_4_carry_over(tmp_path):
    import json
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"wallpaper_switch": True, "light_wallpaper": "a.jpg"}))
    s = load_settings(path)
    assert s.wallpaper_switch is True and s.wallpaper_active is False   # nothing to restore
    path.write_text(json.dumps({"wallpaper_switch": True,
                                "wallpaper_before": {"path": "x.jpg", "style": {}, "copy": ""}}))
    assert load_settings(path).wallpaper_active is True     # 2.4 had replaced the desktop

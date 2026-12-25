"""Run with:  py -m pytest tests   (works on any OS; no Windows calls)."""
import json
from datetime import datetime, time, timezone

import pytest

from luiimu.core import (DARK, LIGHT, Settings, backup_path, decide, format_clock,
                         load_settings, make_override, override_end, save_settings)

pytestmark = pytest.mark.unit

L, D = time(7, 0), time(19, 0)


def at(h, m=0, day=13):
    return datetime(2026, 10, day, h, m)


def theme(now, light="07:00", dark="19:00"):
    return decide(now, Settings(light_at=light, dark_at=dark)).theme


def test_default_schedule():
    assert theme(at(6, 59)) == DARK
    assert theme(at(7, 0)) == LIGHT
    assert theme(at(18, 59)) == LIGHT
    assert theme(at(19, 0)) == DARK
    assert theme(at(0, 0)) == DARK


def test_dark_before_light_in_the_day():
    # e.g. a night-shift schedule: dark 05:00, light 13:00
    assert theme(at(4), "13:00", "05:00") == LIGHT
    assert theme(at(6), "13:00", "05:00") == DARK
    assert theme(at(14), "13:00", "05:00") == LIGHT


def test_next_transition_rolls_to_tomorrow():
    s = Settings()
    d = decide(at(20), s)
    assert (d.next_at, d.next_theme, d.next_text) == (at(7, day=14), LIGHT, "tomorrow at 7:00am")
    d = decide(at(7), s)
    assert (d.next_at, d.next_theme, d.next_text) == (at(19), DARK, "at 7:00pm")
    assert decide(at(6, 59), s).next_at == at(7)


def test_override_lasts_until_next_transition_then_expires():
    s = Settings()
    s.override = make_override(at(10), s, DARK)      # dark during the day
    assert s.override["until_utc"].endswith("Z")
    assert override_end(s.override) == at(19)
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
    s.override = {"theme": DARK, "until_utc": "2026-10-13T20:15:00Z"}
    save_settings(s, path)
    assert load_settings(path) == s

    path.write_text('{"light_at": "25:99", "dark_at": 7, "widget_x": "x", '
                    '"override": {"theme": "blue"}}', encoding="utf-8")
    loaded = load_settings(path)
    assert (loaded.light_at, loaded.dark_at, loaded.widget_x, loaded.override) == \
        ("07:00", "19:00", None, None)

    path.write_text("not json", encoding="utf-8")
    backup_path(path).unlink()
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
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"dim_dark_wallpaper": 47, "glass_color": "plaid",
                                "light_dark_below_lux": 25, "hold_fullscreen": "yes"}))
    s = load_settings(path)
    assert s.dim_dark_wallpaper == 50 and s.glass_color == "mono"
    assert s.light_dark_below_lux == 25.0 and s.hold_fullscreen is True


def test_settings_from_2_4_carry_over(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"wallpaper_switch": True, "light_wallpaper": "a.jpg"}))
    s = load_settings(path)
    assert s.wallpaper_switch is True and s.wallpaper_active is False   # nothing to restore
    path.write_text(json.dumps({"wallpaper_switch": True,
                                "wallpaper_before": {"path": "x.jpg", "style": {}, "copy": ""}}))
    assert load_settings(path).wallpaper_active is True     # 2.4 had replaced the desktop


# ---------------------------------------------------------------- 2.8.3: settings and time

def test_a_2_8_2_override_is_migrated_to_utc(tmp_path):
    path = tmp_path / "settings.json"
    local = datetime(2026, 12, 25, 19, 0)
    path.write_text(json.dumps({"override": {"theme": "dark", "until": "2026-12-25T19:00"}}))
    ov = load_settings(path).override
    assert set(ov) == {"theme", "until_utc"} and ov["until_utc"].endswith("Z")
    assert override_end(ov) == local


def test_an_override_with_an_offset_no_longer_crashes_the_schedule(tmp_path):
    """Reproduced in the audit: 2.8.2 accepted this, then raised TypeError every beat."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"override": {"theme": "dark",
                                             "until": "2099-01-01T10:00+02:00"}}))
    s = load_settings(path)
    assert s.override == {"theme": "dark", "until_utc": "2099-01-01T08:00:00Z"}
    d = decide(datetime(2098, 6, 1, 12), s)
    assert (d.theme, d.auto) == (DARK, False)


@pytest.mark.parametrize("override", [
    {"theme": "dark", "until": "soon"},
    {"theme": "dark", "until_utc": "2099-01-01T10:00"},        # no offset
    {"theme": "dark", "until_utc": "2099-01-01T10:00Z", "extra": 1},
    {"theme": "purple", "until_utc": "2099-01-01T10:00Z"},
    "dark", 7, None,
])
def test_bad_overrides_are_dropped(tmp_path, override):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"override": override, "light_at": "06:00"}))
    s = load_settings(path)
    assert s.override is None and s.light_at == "06:00"     # the rest is kept


@pytest.mark.parametrize("key, value", [
    ("dim_dark_wallpaper", True),                 # bool is not an int here
    ("light_wait_seconds", False),
    ("widget_x", True),
    ("light_dark_below_lux", float("nan")),
    ("light_light_above_lux", float("inf")),
    ("light_dark_below_lux", True),
    ("light_dark_below_lux", -5),
    ("theme_saved_wallpapers", {"light_wallpaper": 3}),
    ("theme_saved_wallpapers", [1, 2]),
    ("wallpaper_before", {"path": 4}),
    ("switch_method", "turbo"),
    ("glass_motion", 1),
    ("theme", None),
])
def test_each_bad_value_falls_back_to_its_default(tmp_path, key, value):
    path = tmp_path / "settings.json"
    text = json.dumps({key: value, "dark_at": "21:00"}).replace("NaN", "NaN")
    path.write_text(text)
    s = load_settings(path)
    assert getattr(s, key) == getattr(Settings(), key)
    assert s.dark_at == "21:00"


def test_a_damaged_settings_file_falls_back_to_the_last_good_copy(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings(light_at="05:30", wallpaper_switch=True)
    save_settings(s, path)
    assert backup_path(path).is_file()
    path.write_text("{ half a file", encoding="utf-8")
    assert load_settings(path) == s
    path.unlink()                                  # missing: the copy is used too
    assert load_settings(path) == s


def test_override_end_is_local_time():
    ov = {"theme": "dark", "until_utc": "2099-06-01T12:00:00Z"}
    expected = datetime(2099, 6, 1, 12, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    assert override_end(ov) == expected


@pytest.mark.parametrize("point", ["before:settings.json", "after:settings.json"])
def test_a_crash_while_saving_leaves_a_readable_file(tmp_path, point):
    from luiimu import faults
    path = tmp_path / "settings.json"
    old, new = Settings(light_at="06:00"), Settings(light_at="08:00")
    save_settings(old, path)

    def hook(name):
        if name == point:
            raise faults.SimulatedCrash(name)
    faults.install(hook)
    try:
        with pytest.raises(faults.SimulatedCrash):
            save_settings(new, path)
    finally:
        faults.install(None)
    assert load_settings(path) in (old, new)


@pytest.mark.parametrize("days", [[[1]], [{}], [1, [2]]])
def test_nested_alt_days_fall_back_instead_of_crashing(tmp_path, days):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"alt_days": days, "alt_enabled": False}), encoding="utf-8")
    assert load_settings(path).alt_days == [5, 6]

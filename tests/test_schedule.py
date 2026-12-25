"""The schedule engine (luiimu.schedule): wall times to UTC instants, clock changes,
weekday schedules and the status text. Fixed zones, so it runs the same everywhere."""
from datetime import date, datetime, time, timedelta, timezone

import pytest

from luiimu import core
from luiimu.core import DARK, LIGHT, Settings, decide, make_override
from luiimu.schedule import FixedZone, Plan, Schedule, build, to_instant, to_wall

pytestmark = pytest.mark.unit
UTC = timezone.utc


def utc(*a):
    return datetime(*a, tzinfo=UTC)


@pytest.fixture
def zone_ny(monkeypatch):
    sched = Schedule(FixedZone("America/New_York"))
    monkeypatch.setattr(core, "_schedule", sched)
    return sched


def local(sched, *a):
    """Wall time in the schedule's zone as an instant (first occurrence)."""
    d = datetime(*a)
    return to_instant(sched.zone, d.date(), d.time())


# ---------------------------------------------------------------- wall time to instant

@pytest.mark.parametrize("zone, day, at, expected", [
    ("America/New_York", date(2026, 3, 8), time(2, 30), utc(2026, 3, 8, 7, 0)),     # gap
    ("America/New_York", date(2026, 11, 1), time(1, 30), utc(2026, 11, 1, 5, 30)),  # twice
    ("America/New_York", date(2026, 7, 1), time(7, 0), utc(2026, 7, 1, 11, 0)),
    ("Europe/London", date(2026, 3, 29), time(1, 15), utc(2026, 3, 29, 1, 0)),      # gap
    ("Europe/London", date(2026, 10, 25), time(1, 15), utc(2026, 10, 25, 0, 15)),   # twice
    ("Australia/Lord_Howe", date(2026, 10, 4), time(2, 15), utc(2026, 10, 3, 15, 30)),
    ("Australia/Lord_Howe", date(2026, 4, 5), time(1, 45), utc(2026, 4, 4, 14, 45)),
    ("Asia/Tokyo", date(2026, 1, 1), time(7, 0), utc(2025, 12, 31, 22, 0)),         # no DST
])
def test_wall_times_become_instants(zone, day, at, expected):
    assert to_instant(FixedZone(zone), day, at) == expected


def test_the_repeated_hour_does_not_switch_back(zone_ny):
    """2.8.2 compared wall times, so 1:00 in the repeated hour after a 1:30 dark
    went back to light. Instants only move forward."""
    s = Settings(light_at="07:00", dark_at="01:30")
    first = local(zone_ny, 2026, 11, 1, 1, 30)
    assert decide(first + timedelta(minutes=1), s).theme == DARK
    # 01:00 again, in standard time: 30 minutes later in UTC
    again = utc(2026, 11, 1, 6, 0)
    assert to_wall(zone_ny.zone, again) == datetime(2026, 11, 1, 1, 0)
    assert decide(again, s).theme == DARK


def test_a_time_in_the_gap_happens_when_the_gap_ends(zone_ny):
    s = Settings(light_at="02:30", dark_at="19:00")
    assert decide(utc(2026, 3, 8, 6, 59), s).theme == DARK
    assert decide(utc(2026, 3, 8, 7, 0), s).theme == LIGHT


def test_two_times_in_one_gap_become_one_transition():
    # Sunday 8 March: dark at 02:15 and light at 02:45, both inside the skipped hour.
    # The later one on the wall clock wins, once, when the gap ends.
    plan = Plan(time(7), time(19), True, (6,), time(2, 45), time(2, 15))
    zone = FixedZone("America/New_York")
    ts = [t for t in build(plan, zone, date(2026, 3, 7), date(2026, 3, 9))
          if t.local_date == date(2026, 3, 8)]
    assert [(t.instant_utc, t.theme) for t in ts] == [(utc(2026, 3, 8, 7, 0), LIGHT)]


def test_each_transition_happens_once_and_themes_alternate():
    zone = FixedZone("Australia/Lord_Howe")
    plan = Plan(time(7), time(19), True, (5, 6), time(9), time(1, 30))
    ts = build(plan, zone, date(2026, 3, 1), date(2026, 11, 30))
    instants = [t.instant_utc for t in ts]
    assert instants == sorted(set(instants))
    assert all(a.theme != b.theme for a, b in zip(ts, ts[1:]))


# ---------------------------------------------------------------- weekday schedules

def weekend(**kw):
    return Settings(light_at="07:00", dark_at="19:00", alt_enabled=True, alt_days=[5, 6],
                    alt_light_at="09:00", alt_dark_at="21:00", **kw)


def test_a_week_with_a_weekend_schedule(zone_ny):
    s = weekend()
    # 2026-12-25 is a Friday
    fri = lambda h, m=0: local(zone_ny, 2026, 12, 25, h, m)          # noqa: E731
    sat = lambda h, m=0: local(zone_ny, 2026, 12, 26, h, m)          # noqa: E731
    mon = lambda h, m=0: local(zone_ny, 2026, 12, 28, h, m)          # noqa: E731
    assert decide(fri(7), s).theme == LIGHT
    assert decide(fri(20), s).theme == DARK
    assert decide(sat(8), s).theme == DARK                            # weekend: light at 9
    assert decide(sat(9), s).theme == LIGHT
    assert decide(sat(20), s).theme == LIGHT                          # weekend: dark at 21
    assert decide(sat(21), s).theme == DARK
    assert decide(mon(7), s).theme == LIGHT


def test_an_overnight_alternate_schedule(zone_ny):
    # Saturday: light at 10:00, dark at 02:00 (both on Saturday's date)
    s = Settings(alt_enabled=True, alt_days=[5], alt_light_at="10:00", alt_dark_at="02:00")
    sat = lambda h: local(zone_ny, 2026, 12, 26, h)                   # noqa: E731
    assert decide(sat(1), s).theme == DARK          # Friday's 19:00 dark still holds
    assert decide(sat(3), s).theme == DARK
    assert decide(sat(11), s).theme == LIGHT
    assert decide(sat(23), s).theme == LIGHT        # no dark on Saturday evening
    # Saturday's last transition was light at 10:00, so it stays light past midnight
    # (the times belong to Saturday's date, as in 2.8.2), until Sunday's 19:00 dark.
    assert decide(local(zone_ny, 2026, 12, 27, 6), s).theme == LIGHT
    assert decide(local(zone_ny, 2026, 12, 27, 19), s).theme == DARK


def test_status_text_names_the_day(zone_ny):
    s = weekend()
    d = decide(local(zone_ny, 2026, 12, 25, 10), s)                   # Friday morning
    assert (d.next_theme, d.next_text, d.next_short) == (DARK, "at 7:00pm", "at 7:00pm")
    d = decide(local(zone_ny, 2026, 12, 25, 20), s)                   # Friday evening
    assert (d.next_theme, d.next_text, d.next_short) == \
        (LIGHT, "tomorrow at 9:00am", "tomorrow 9:00am")
    s = Settings(alt_enabled=True, alt_days=[5, 6], alt_light_at="12:00", alt_dark_at="11:00")
    d = decide(local(zone_ny, 2026, 12, 25, 20), s)                   # Fri: next light Sat 12
    assert d.next_text == "tomorrow at 12:00pm"


def test_a_manual_choice_lasts_until_the_next_weekday_transition(zone_ny):
    s = weekend()
    s.override = make_override(local(zone_ny, 2026, 12, 25, 20), s, LIGHT)   # Fri evening
    assert core.parse_utc(s.override["until_utc"]) == local(zone_ny, 2026, 12, 26, 9)


def test_weekday_settings_are_validated(tmp_path):
    import json
    path = tmp_path / "settings.json"
    for bad in ([7], [True], [1, 1], "sat", [0.5]):
        path.write_text(json.dumps({"alt_enabled": True, "alt_days": bad}))
        s = core.load_settings(path)
        assert s.alt_days == [5, 6], bad
    path.write_text(json.dumps({"alt_enabled": True, "alt_days": []}))
    assert core.load_settings(path).alt_enabled is False
    path.write_text(json.dumps({"alt_light_at": "08:00", "alt_dark_at": "08:00"}))
    s = core.load_settings(path)
    assert (s.alt_light_at, s.alt_dark_at) == ("09:00", "20:00")


def test_a_time_zone_change_rebuilds_the_transitions(monkeypatch):
    class Switchable(FixedZone):
        def key(self):
            return self.name

    zone = Switchable("America/New_York")
    sched = Schedule(zone)
    monkeypatch.setattr(core, "_schedule", sched)
    s = Settings()
    now = utc(2026, 7, 1, 12, 0)                    # 08:00 in New York, 21:00 in Tokyo
    assert decide(now, s).theme == LIGHT
    zone.__init__("Asia/Tokyo")
    assert decide(now, s).theme == DARK


# ---------------------------------------------------------------- sunrise and sunset

def sun_settings(lat, lon, **kw):
    return Settings(sun_enabled=True, sun_lat=lat, sun_lon=lon, **kw)


def edges_on(sched, s, day):
    plan = Plan.from_settings(s)
    now = to_instant(sched.zone, day, time(12))
    return [(t.theme, to_wall(sched.zone, t.instant_utc).strftime("%H:%M"))
            for t in sched.transitions(plan, now) if t.local_date == day and
            t.source in ("sunrise", "sunset")]


def test_new_york_sunrise_and_sunset(zone_ny):
    s = sun_settings(40.7128, -74.006)
    assert edges_on(zone_ny, s, date(2026, 6, 21)) == [(LIGHT, "05:25"), (DARK, "20:30")]
    assert edges_on(zone_ny, s, date(2026, 12, 21)) == [(LIGHT, "07:16"), (DARK, "16:31")]
    assert decide(local(zone_ny, 2026, 12, 21, 7, 0), s).theme == DARK
    assert decide(local(zone_ny, 2026, 12, 21, 8, 0), s).theme == LIGHT
    assert decide(local(zone_ny, 2026, 12, 21, 17, 0), s).theme == DARK


def test_offsets_move_each_edge(zone_ny):
    s = sun_settings(40.7128, -74.006, sun_light_offset_min=30, sun_dark_offset_min=-60)
    assert edges_on(zone_ny, s, date(2026, 12, 21)) == [(LIGHT, "07:46"), (DARK, "15:31")]


def test_a_new_york_pc_following_tokyo(zone_ny):
    """Events happen at Tokyo's sunrise and sunset, shown in New York time and filed
    under the New York date they fall on."""
    s = sun_settings(35.6895, 139.6917)
    got = edges_on(zone_ny, s, date(2026, 6, 21))
    # Tokyo: sunrise 04:25 JST (15:25 NY, the day before) and sunset 19:00 JST (06:00 NY)
    assert got == [(DARK, "06:00"), (LIGHT, "15:25")]


def test_offsets_that_empty_a_short_day_keep_it_dark():
    zone = FixedZone("Europe/Oslo")
    sched = Schedule(zone)
    s = sun_settings(69.0, 18.0, sun_light_offset_min=120, sun_dark_offset_min=-120)
    plan = Plan.from_settings(s)
    # 20 January near Tromsø: 3 h 15 min of daylight, emptied by the offsets.
    noon = to_instant(zone, date(2027, 1, 20), time(12))
    assert sched.theme_at(plan, noon) == DARK
    ts = sched.transitions(plan, noon)
    assert all(a.theme != b.theme for a, b in zip(ts, ts[1:]))


def test_polar_night_has_no_next_switch_until_the_sun_returns(monkeypatch):
    zone = FixedZone("Europe/Oslo")
    sched = Schedule(zone)
    monkeypatch.setattr(core, "_schedule", sched)
    s = sun_settings(78.22, 15.65)                        # Longyearbyen
    d = decide(to_instant(zone, date(2026, 12, 20), time(12)), s)
    assert d.theme == DARK and d.next_theme == LIGHT
    assert d.next_at.date() > date(2027, 1, 20)           # the sun comes back in February
    s.override = make_override(to_instant(zone, date(2026, 12, 20), time(12)), s, LIGHT)
    assert core.parse_utc(s.override["until_utc"]).year == 2027


def test_alternate_days_keep_fixed_times_in_sun_mode(zone_ny):
    s = sun_settings(40.7128, -74.006, alt_enabled=True, alt_days=[5], alt_light_at="10:00",
                     alt_dark_at="22:00")
    sat = date(2026, 12, 26)
    plan = Plan.from_settings(s)
    ts = [(t.theme, to_wall(zone_ny.zone, t.instant_utc).strftime("%H:%M"), t.source)
          for t in zone_ny.transitions(plan, local(zone_ny, 2026, 12, 26, 12))
          if t.local_date == sat]
    assert ts == [(LIGHT, "10:00", "alternate"), (DARK, "22:00", "alternate")]
    # Sunday is solar again and starts from the sun's state at midnight: dark.
    assert decide(local(zone_ny, 2026, 12, 27, 0, 30), s).theme == DARK


def test_the_day_after_an_alternate_day_starts_from_the_sun():
    """Saturday (alternate) ends light at 23:59; Sunday in sun mode is dark at its
    midnight, whatever Saturday did (amendment item 15)."""
    zone = FixedZone("America/New_York")
    sched = Schedule(zone)
    s = sun_settings(40.7128, -74.006, alt_enabled=True, alt_days=[5], alt_light_at="23:59",
                     alt_dark_at="01:00")
    plan = Plan.from_settings(s)
    assert sched.theme_at(plan, to_instant(zone, date(2026, 12, 27), time(0, 30))) == DARK


def test_the_status_line_and_today_text(zone_ny):
    s = sun_settings(40.7128, -74.006)
    now = local(zone_ny, 2026, 12, 21, 12)
    assert zone_ny.today_text(Plan.from_settings(s), now) == "light 7:16am · dark 4:31pm"
    assert decide(now, s).next_text == "at 4:31pm"


def test_sun_settings_are_validated(tmp_path):
    import json
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"sun_enabled": True, "sun_lat": 95, "sun_lon": 10}))
    s = core.load_settings(path)
    assert s.sun_lat is None and s.sun_enabled is False
    path.write_text(json.dumps({"sun_enabled": True, "sun_lat": 40, "sun_lon": -74,
                                "sun_light_offset_min": 7}))
    s = core.load_settings(path)
    assert s.sun_enabled and s.sun_lat == 40.0 and s.sun_light_offset_min == 0


def test_places_search_is_offline(monkeypatch):
    import socket
    from luiimu import places

    def refuse(*a, **k):
        raise AssertionError("places opened a socket")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert places.search("zur")[0].label == "Zürich, Switzerland"
    assert places.search("sao paulo")[0].label == "São Paulo, Brazil"
    assert places.search("40.5, -74.25")[0].lat == 40.5
    assert places.search("", country="JP")[0].name == "Tokyo"
    assert places.search("91, 0") == []

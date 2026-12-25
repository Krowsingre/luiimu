"""The schedule as a list of transitions at UTC instants.

The theme at instant t is the theme of the latest transition at or before t. Wall
times ("07:00") belong to a PC-local date and are turned into instants once, by a
LocalZone, so a repeated hour (clocks going back) can't undo a switch: UTC keeps moving
forward. Each date's times come from the main schedule, or from the alternate one on
the weekdays you ticked.

Wall time to instant (plan v2.1, item 11):
- one instant shows that wall time: that one;
- two do (clocks went back): the earlier;
- none do (clocks went forward over it): the instant the gap ends.
Transitions that land on the same instant collapse to the last one in wall-clock order,
and a transition to the theme already showing is dropped.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

LIGHT, DARK = "light", "dark"
UTC = timezone.utc
HORIZON_DAYS = 14          # fixed schedules always have a transition within this
DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class Transition:
    instant_utc: datetime      # aware, UTC
    theme: str
    source: str                # "main" or "alternate"
    local_date: date           # the PC-local date the time belongs to
    wall: time                 # the wall time it was set for


# ---------------------------------------------------------------- time zones

class LocalZone:
    """The PC's own time zone, as Python sees it. luiimu.windows provides one that asks
    Windows directly, so a time-zone change is noticed without a restart."""

    def offset(self, instant: datetime) -> timedelta:
        return instant.astimezone().utcoffset() or timedelta(0)

    def key(self):
        """Changes when the zone (or its rules) change: cached transitions are rebuilt."""
        import time as _time
        return (_time.tzname, _time.timezone, _time.altzone)


class FixedZone(LocalZone):
    """A zoneinfo zone (tests, and a fallback)."""

    def __init__(self, name: str):
        from zoneinfo import ZoneInfo
        self.name, self.tz = name, ZoneInfo(name)

    def offset(self, instant: datetime) -> timedelta:
        return instant.astimezone(self.tz).utcoffset() or timedelta(0)

    def key(self):
        return self.name


def to_wall(zone: LocalZone, instant: datetime) -> datetime:
    """An instant as naive local wall time."""
    instant = instant.astimezone(UTC)
    return (instant + zone.offset(instant)).replace(tzinfo=None)


def to_instant(zone: LocalZone, day: date, at: time) -> datetime:
    """Wall time `at` on `day` as an aware UTC instant (see the module notes)."""
    wall = datetime.combine(day, at)
    guess = wall.replace(tzinfo=UTC)
    offsets = sorted({zone.offset(guess + timedelta(hours=h)) for h in (-30, -12, 0, 12, 30)})
    matches = sorted(c for c in (guess - off for off in offsets)
                     if to_wall(zone, c) == wall)
    if matches:
        return matches[0]
    # A gap: the clocks jumped from before `wall` to after it. Find the jump.
    lo, hi = guess - offsets[-1], guess - offsets[0]
    if to_wall(zone, lo) >= wall or to_wall(zone, hi) <= wall:
        return guess - offsets[0]            # not a simple gap; never happens in practice
    while hi - lo > timedelta(seconds=1):    # local time before the jump is < wall
        mid = lo + timedelta(seconds=(hi - lo).total_seconds() // 2)
        if to_wall(zone, mid) < wall:
            lo = mid
        else:
            hi = mid
    return hi


# ---------------------------------------------------------------- the schedule

@dataclass(frozen=True)
class Plan:
    """The schedule settings that shape transitions."""
    light_at: time
    dark_at: time
    alt_enabled: bool = False
    alt_days: tuple[int, ...] = ()
    alt_light_at: time | None = None
    alt_dark_at: time | None = None

    @classmethod
    def from_settings(cls, s) -> "Plan":
        from .core import parse_hhmm
        alt = bool(getattr(s, "alt_enabled", False) and getattr(s, "alt_days", None))
        return cls(parse_hhmm(s.light_at), parse_hhmm(s.dark_at), alt,
                   tuple(sorted(set(s.alt_days))) if alt else (),
                   parse_hhmm(s.alt_light_at) if alt else None,
                   parse_hhmm(s.alt_dark_at) if alt else None)

    def times_for(self, day: date) -> tuple[time, time, str]:
        if self.alt_enabled and day.weekday() in self.alt_days:
            return self.alt_light_at, self.alt_dark_at, "alternate"
        return self.light_at, self.dark_at, "main"


def day_transitions(plan: Plan, zone: LocalZone, day: date) -> list[Transition]:
    light_at, dark_at, source = plan.times_for(day)
    out = [Transition(to_instant(zone, day, light_at), LIGHT, source, day, light_at),
           Transition(to_instant(zone, day, dark_at), DARK, source, day, dark_at)]
    return out


def build(plan: Plan, zone: LocalZone, first: date, last: date) -> list[Transition]:
    """Every transition for the local dates first..last, in order, cleaned up."""
    raw = []
    day = first
    while day <= last:
        raw.extend(day_transitions(plan, zone, day))
        day += timedelta(days=1)
    raw.sort(key=lambda t: (t.instant_utc, t.local_date, t.wall))
    # Same instant: the last in wall-clock order wins.
    collapsed: list[Transition] = []
    for t in raw:
        if collapsed and collapsed[-1].instant_utc == t.instant_utc:
            collapsed[-1] = t
        else:
            collapsed.append(t)
    out: list[Transition] = []
    for t in collapsed:
        if not out or out[-1].theme != t.theme:
            out.append(t)
    return out


class Schedule:
    """Answers "which theme now?" and "what's next?" for a Plan, caching the
    transitions until the plan, the zone or the local date changes."""

    def __init__(self, zone: LocalZone | None = None):
        self.zone = zone or LocalZone()
        self._key = None
        self._list: list[Transition] = []

    def transitions(self, plan: Plan, now: datetime) -> list[Transition]:
        today = to_wall(self.zone, now).date()
        key = (plan, self.zone.key(), today)
        if key != self._key:
            self._list = build(plan, self.zone, today - timedelta(days=8),
                               today + timedelta(days=HORIZON_DAYS + 1))
            self._key = key
        return self._list

    def theme_at(self, plan: Plan, now: datetime) -> str:
        current = None
        for t in self.transitions(plan, now):
            if t.instant_utc > now:
                break
            current = t
        if current is None:               # only before the list starts; can't happen
            return DARK
        return current.theme

    def next_transition(self, plan: Plan, now: datetime) -> Transition | None:
        """The first transition after `now` to a theme other than the current one."""
        current = self.theme_at(plan, now)
        limit = now + timedelta(days=HORIZON_DAYS)
        for t in self.transitions(plan, now):
            if t.instant_utc > now and t.theme != current:
                return t if t.instant_utc <= limit else None
        return None

    def when_text(self, t: Transition, now: datetime, short: bool = False) -> str:
        """"at 7:00pm", "tomorrow at 9:00am", "monday at 7:00am" (short: "mon 7:00am")."""
        from .core import format_clock
        wall = to_wall(self.zone, t.instant_utc)
        clock = format_clock(wall).lower().replace(" ", "")
        days = (wall.date() - to_wall(self.zone, now).date()).days
        if days <= 0:
            return f"at {clock}"
        if days == 1:
            return f"tomorrow {clock}" if short else f"tomorrow at {clock}"
        name = DAY_NAMES[wall.weekday()]
        if days >= 7:                       # a week or more away: say the date too
            return f"{name[:3]} {wall.day} {clock}" if short else \
                f"{name} {wall.day} at {clock}"
        return f"{name[:3]} {clock}" if short else f"{name} at {clock}"

"""Sunrise and sunset, offline (NOAA's solar position equations, zenith 90.833°).

The sun is "up" while its elevation is above -0.833° (the edge of the disc, with
refraction). Instead of a sunrise and a sunset per date, which breaks down near the
poles, luiimu builds one alternating timeline of light and dark intervals for a place:
the elevation is sampled every few minutes and each crossing is found exactly. Days with
no crossing (polar day or night) simply have no edge, so the timeline stays in the state
the sun's height gives it.

Offsets move the edges: sunrise + light offset, sunset + dark offset. An interval that
offsets empty (a short day with late sunrise and early sunset offsets, or a short night)
is removed and its neighbours merge, so what is left still alternates (plan v2 §5.3,
amendment items 14 to 16).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
LIGHT, DARK = "light", "dark"
HORIZON_DEG = -0.833
STEP_S = 600          # sampling step; a day or night shorter than this may be missed
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def elevation(lat: float, lon: float, when: datetime) -> float:
    """The sun's elevation in degrees at `when` (aware), NOAA's equations."""
    t = (when - _EPOCH).total_seconds()
    jd = t / 86400.0 + 2440587.5
    jc = (jd - 2451545.0) / 36525.0
    rad, deg = math.radians, math.degrees
    mean_long = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360
    mean_anom = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    ecc = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)
    m = rad(mean_anom)
    center = (math.sin(m) * (1.914602 - jc * (0.004817 + 0.000014 * jc)) +
              math.sin(2 * m) * (0.019993 - 0.000101 * jc) + math.sin(3 * m) * 0.000289)
    omega = rad(125.04 - 1934.136 * jc)
    app_long = rad(mean_long + center - 0.00569 - 0.00478 * math.sin(omega))
    mean_obl = 23 + (26 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60) / 60
    obl = rad(mean_obl + 0.00256 * math.cos(omega))
    decl = math.asin(math.sin(obl) * math.sin(app_long))
    y = math.tan(obl / 2) ** 2
    l0 = rad(mean_long)
    eq_time = 4 * deg(y * math.sin(2 * l0) - 2 * ecc * math.sin(m) +
                      4 * ecc * y * math.sin(m) * math.cos(2 * l0) -
                      0.5 * y * y * math.sin(4 * l0) - 1.25 * ecc * ecc * math.sin(2 * m))
    minutes = (t % 86400) / 60.0
    solar_time = (minutes + eq_time + 4 * lon) % 1440
    hour_angle = rad(solar_time / 4 - 180)
    la = rad(lat)
    cos_zenith = (math.sin(la) * math.sin(decl) +
                  math.cos(la) * math.cos(decl) * math.cos(hour_angle))
    return 90 - deg(math.acos(max(-1.0, min(1.0, cos_zenith))))


def is_up(lat: float, lon: float, when: datetime) -> bool:
    return elevation(lat, lon, when) > HORIZON_DEG


@dataclass(frozen=True)
class Edge:
    instant: datetime      # aware UTC
    theme: str             # LIGHT at a sunrise, DARK at a sunset


def edges(lat: float, lon: float, start: datetime, end: datetime) -> list[Edge]:
    """Every sunrise and sunset between start and end, exact to a second."""
    out = []
    t = start.replace(microsecond=0)
    up = is_up(lat, lon, t)
    step = timedelta(seconds=STEP_S)
    while t < end:
        n = t + step
        n_up = is_up(lat, lon, n)
        if n_up != up:
            lo, hi = t, n
            while hi - lo > timedelta(seconds=1):
                mid = lo + (hi - lo) / 2
                if is_up(lat, lon, mid) == up:
                    lo = mid
                else:
                    hi = mid
            out.append(Edge(hi.replace(microsecond=0), LIGHT if n_up else DARK))
        t, up = n, n_up
    return out


@dataclass(frozen=True)
class Interval:
    start: datetime | None     # None: began before the window
    end: datetime | None       # None: goes on after it
    theme: str


def timeline(lat: float, lon: float, start: datetime, end: datetime,
             light_offset_min: int = 0, dark_offset_min: int = 0) -> list[Interval]:
    """Alternating light/dark intervals covering start..end, offsets applied and
    emptied intervals merged away. The first starts at None and the last ends at None."""
    pad = timedelta(days=2)
    raw = edges(lat, lon, start - pad, end + pad)
    first = LIGHT if is_up(lat, lon, start - pad) else DARK
    lo, do = timedelta(minutes=light_offset_min), timedelta(minutes=dark_offset_min)
    moved = [e.instant + (lo if e.theme == LIGHT else do) for e in raw]
    intervals: list[Interval] = []
    theme = first
    prev = None
    for e, at in zip(raw, moved):
        intervals.append(Interval(prev, at, theme))
        theme, prev = e.theme, at
    intervals.append(Interval(prev, None, theme))
    return _merge_empty(intervals)


def _merge_empty(intervals: list[Interval]) -> list[Interval]:
    """Drop intervals that offsets made empty or backwards, then merge neighbours of the
    same theme. Repeats until nothing changes."""
    changed = True
    while changed:
        changed = False
        out: list[Interval] = []
        for iv in intervals:
            if iv.start is not None and iv.end is not None and iv.end <= iv.start:
                changed = True
                continue
            if out and out[-1].theme == iv.theme:
                out[-1] = Interval(out[-1].start, iv.end, iv.theme)
                changed = True
                continue
            if out and out[-1].end is not None and iv.start is not None and \
                    iv.start != out[-1].end:
                # The dropped interval left a gap or an overlap: meet in the middle of
                # what was removed (the later edge wins, so the result alternates).
                out[-1] = Interval(out[-1].start, iv.start, out[-1].theme)
            out.append(iv)
        intervals = out
    return intervals


def theme_at(intervals: list[Interval], when: datetime) -> str:
    for iv in intervals:
        if (iv.start is None or iv.start <= when) and (iv.end is None or when < iv.end):
            return iv.theme
    return intervals[-1].theme


def today(lat: float, lon: float, day_start: datetime, day_end: datetime,
          light_offset_min: int = 0, dark_offset_min: int = 0) -> list[Edge]:
    """The adjusted edges inside one local day (for "today light 7:18am · dark 4:36pm")."""
    ivs = timeline(lat, lon, day_start, day_end, light_offset_min, dark_offset_min)
    return [Edge(iv.start, iv.theme) for iv in ivs
            if iv.start is not None and day_start <= iv.start < day_end]

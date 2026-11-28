"""Pure mathematical model for the glass animation, independent of Qt."""
from __future__ import annotations
from dataclasses import dataclass
from math import cos, pi, sin


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def smoothstep(value: float) -> float:
    x = clamp(value)
    return x * x * (3 - 2 * x)


@dataclass(frozen=True)
class GlassFrame:
    drift: float
    breath: float
    frost_x: float
    frost_y: float
    reactive: float
    edge: float
    edge_position: float


EDGE_S = 0.9                 # the edge glint's trip around the card


def frame_at(t: float, transition_age: float | None = None,
             edge_age: float | None = None) -> GlassFrame:
    """Stable low-amplitude values; interactions fade without independent loops."""
    reactive = 0.0 if transition_age is None else 1.0 - smoothstep(transition_age / 1.0)
    edge = 0.0 if edge_age is None else 1.0 - smoothstep(edge_age / EDGE_S)
    # Suppress ambient reflections briefly during interactions.
    ambient = 1.0 - 0.55 * max(reactive, edge)
    return GlassFrame(
        drift=(0.5 + 0.5 * sin(2 * pi * t / 12.0)) * ambient,     # light sweeps across
        breath=(0.5 + 0.5 * sin(2 * pi * t / 7.0 + 0.9)) * ambient,
        frost_x=sin(2 * pi * t / 19.0) * 0.12,
        frost_y=cos(2 * pi * t / 23.0) * 0.10,
        reactive=reactive,
        edge=edge,
        edge_position=0.0 if edge_age is None else smoothstep(edge_age / EDGE_S),
    )

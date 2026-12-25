import pytest

from luiimu.glass_motion import frame_at, smoothstep

pytestmark = pytest.mark.unit


def test_smoothstep_bounds():
    assert smoothstep(-10) == 0
    assert smoothstep(0) == 0
    assert smoothstep(1) == 1
    assert smoothstep(10) == 1

def test_motion_is_bounded():
    for i in range(500):
        f = frame_at(i / 10)
        assert 0 <= f.drift <= 1
        assert 0 <= f.breath <= 1
        assert abs(f.frost_x) <= 0.12001
        assert abs(f.frost_y) <= 0.10001
        assert f.edge == 0 and f.reactive == 0

def test_interactions_decay():
    assert frame_at(0, 0, 0).reactive == 1
    assert frame_at(0, 0, 0).edge == 1
    assert frame_at(1, 1, .9).reactive == 0
    assert frame_at(1, 1, .9).edge == 0

def test_animation_is_deterministic():
    assert frame_at(1.5, .4, .3) == frame_at(1.5, .4, .3)

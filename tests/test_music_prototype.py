"""The music engine prototype (prototypes/music): the properties the plan requires
before any music goes into luiimu. Synthetic stems only."""
import sys
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.unit
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prototypes" / "music"))
import engine  # noqa: E402
import make_stems  # noqa: E402


@pytest.fixture(scope="module")
def stems(tmp_path_factory):
    return make_stems.main(tmp_path_factory.mktemp("stems"), 2.0)


def sets(stems):
    return sorted(stems.glob("day-*.wav")), sorted(stems.glob("night-*.wav"))


def test_layers_loop_without_a_click(stems):
    layer = engine.Layer(stems / "day-1.wav")
    out = np.zeros((4, 2), np.float32)
    layer.read(layer.frames - 2, 4, out)              # across the loop point
    steps = np.abs(np.diff(out[:, 0]))
    ordinary = np.abs(np.diff(layer._data[:200, 0] * layer._scale)).max()
    assert steps.max() <= ordinary * 1.5


def test_every_layer_of_a_set_stays_in_lockstep(stems):
    e = engine.Engine(*sets(stems))
    e.set_intensity(3)
    for _ in range(500):                              # several loops
        e._next_block()
    s = e.sets["light"]
    assert s.position == (500 * engine.BLOCK) % s.frames
    assert e.sets["dark"].position == (500 * engine.BLOCK) % e.sets["dark"].frames


def test_full_scale_layers_in_a_crossfade_stay_under_minus_1_dbfs(stems):
    e = engine.Engine(*sets(stems))
    for s in e.sets.values():
        s.gains[:] = 1.0
        s.targets[:] = 1.0
        for layer in s.layers:
            layer._scale *= 4                       # far louder than any real pack
    e.set_theme("dark")
    peak = 0.0
    for _ in range(int(engine.CROSSFADE_S * engine.RATE / engine.BLOCK) + 5):
        peak = max(peak, float(np.abs(e._next_block()).max()))
    assert peak < engine.CEILING


def test_mute_and_volume_act_within_one_device_buffer(stems):
    e = engine.Engine(*sets(stems))
    e.start()
    try:
        for _ in range(20):
            e.fill(960)
        e.mute(True)
        out = e.fill(960)                           # 20 ms later: already silent at the end
        assert abs(out[-1]).max() == 0 and "mute" in e.events
        e.mute(False)
        e.set_volume(25)
        e.fill(960)
        assert "volume" in e.events
    finally:
        e.stop()


def test_stopping_leaves_no_thread(stems):
    import threading
    before = threading.active_count()
    for _ in range(20):
        e = engine.Engine(*sets(stems))
        e.start()
        e.fill(480)
        e.stop()
    assert threading.active_count() == before


def test_layers_of_different_lengths_fall_back_to_the_base_layer(stems, tmp_path):
    short = tmp_path / "short.wav"
    make_stems.write(short, make_stems.tone((440.0,), 1.0, 0.5))
    s = engine.LayerSet.load([stems / "day-1.wav", short])
    assert len(s.layers) == 1

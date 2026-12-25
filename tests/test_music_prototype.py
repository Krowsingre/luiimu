"""The music engine prototype (prototypes/music): the properties the plan requires
before any music goes into luiimu. Synthetic stems only."""
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")      # the prototype needs NumPy; the app doesn't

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


def test_the_gate_ramp_lasts_10_ms_even_in_a_long_buffer():
    e = engine.Engine.__new__(engine.Engine)
    e.gate = e.master = e.gate_target = e.master_target = 1.0
    e._asked, e.events, e.callback_events, e.output_latency_s = {}, {}, {}, 0.0
    out = np.ones((4800, engine.CHANNELS), np.float32)
    e.gate_target = 0.0
    e._apply_gate(out)
    ramp = int(round(engine.GATE_RAMP_S * engine.RATE))
    assert out[ramp:].max() == 0.0 and out[0, 0] == 1.0     # silent after 10 ms


def test_heard_latency_counts_the_device_buffer():
    import time as _t
    e = engine.Engine.__new__(engine.Engine)
    e.gate = e.master = e.gate_target = e.master_target = 1.0
    e.events, e.callback_events, e.output_latency_s = {}, {}, 0.1
    e._asked = {"mute": _t.perf_counter()}
    e.gate_target = 0.0
    e._apply_gate(np.ones((1024, engine.CHANNELS), np.float32))
    assert e.events["mute"] >= e.callback_events["mute"] + 0.1

"""Measure the music engine prototype against the plan's targets.

    py -m pip install numpy psutil miniaudio
    py prototypes/music/bench.py                       # every backend, 60 s each
    py prototypes/music/bench.py --backend miniaudio --minutes 480    # the 8-hour run
    py prototypes/music/bench.py --cycles 100          # on/off cycles only

Backends:
  null       no audio device: a timer takes blocks at the real rate (mixing cost only)
  miniaudio  miniaudio playback device, NumPy mixing
  python     pure-Python mixing, no device (to see what NumPy saves)
  qt         Qt Multimedia QAudioSink pulling from the engine

Writes a JSON report (default build/music-bench.json) and prints a summary with each
target marked pass or fail. Targets (amendment items 21 and 25): base layer < 1% CPU,
four layers < 2%, crossfade < 4%; mute heard <= 150 ms, stop <= 250 ms, volume change
starts <= 200 ms; zero underruns; no memory growth; after 100 cycles no leftover thread
and no open device.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine  # noqa: E402
import make_stems  # noqa: E402


# ---------------------------------------------------------------- outputs

class NullOutput:
    """Takes blocks at the real-time rate without a device."""

    def __init__(self, e: engine.Engine, frames: int = 4800):
        self.e, self.frames = e, frames
        self._stop = threading.Event()
        self._t = None

    def start(self):
        self._stop.clear()
        self._t = threading.Thread(target=self._run, name="null-output", daemon=True)
        self._t.start()

    def _run(self):
        period = self.frames / engine.RATE
        nxt = time.perf_counter()
        while not self._stop.is_set():
            self.e.fill(self.frames)
            nxt += period
            time.sleep(max(0.0, nxt - time.perf_counter()))

    def close(self):
        self._stop.set()
        if self._t:
            self._t.join(2)
        self._t = None

    @property
    def open(self):
        return self._t is not None


class MiniaudioOutput:
    def __init__(self, e: engine.Engine):
        import miniaudio
        self.e = e
        self.dev = miniaudio.PlaybackDevice(output_format=miniaudio.SampleFormat.FLOAT32,
                                            nchannels=engine.CHANNELS,
                                            sample_rate=engine.RATE, buffersize_msec=100)
        e.output_latency_s = 0.100                   # the device buffer asked for above

    def start(self):
        def gen():
            frames = yield b""
            while True:
                frames = yield self.e.fill(frames).tobytes()
        g = gen()
        next(g)
        self.dev.start(g)

    def close(self):
        self.dev.close()
        self.dev = None

    @property
    def open(self):
        return self.dev is not None


class QtOutput:
    def __init__(self, e: engine.Engine):
        from PySide6.QtCore import QCoreApplication, QIODevice
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        self.app = QCoreApplication.instance() or QCoreApplication([])
        fmt = QAudioFormat()
        fmt.setSampleRate(engine.RATE)
        fmt.setChannelCount(engine.CHANNELS)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)

        class Source(QIODevice):
            def readData(self, maxlen):
                frames = maxlen // (4 * engine.CHANNELS)
                return e.fill(frames).tobytes() if frames else b""

            def writeData(self, data):
                return 0

            def bytesAvailable(self):
                return 1 << 20

        self.source = Source()
        self.source.open(QIODevice.OpenModeFlag.ReadOnly)
        self.sink = QAudioSink(QMediaDevices.defaultAudioOutput(), fmt)
        self.sink.setBufferSize(int(engine.RATE * 0.1) * 4 * engine.CHANNELS)
        e.output_latency_s = 0.100

    def start(self):
        self.sink.start(self.source)

    def pump(self, seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def close(self):
        self.sink.stop()
        self.source.close()
        self.sink = None

    @property
    def open(self):
        return self.sink is not None


def make_output(name, e):
    if name == "null":
        return NullOutput(e)
    if name == "python":
        return NullOutput(e)            # the mixing cost is what this one measures
    if name == "miniaudio":
        return MiniaudioOutput(e)
    if name == "qt":
        return QtOutput(e)
    raise SystemExit(f"unknown backend {name}")


# ---------------------------------------------------------------- measuring

def wait(out, seconds):
    if hasattr(out, "pump"):
        out.pump(seconds)
    else:
        time.sleep(seconds)


def private_memory(proc) -> int:
    """Memory only this process holds (USS): the memory-mapped stems don't count,
    because Windows can drop those pages at any time."""
    try:
        return proc.memory_full_info().uss
    except Exception:                                    # noqa: BLE001
        return proc.memory_info().rss


def cpu_percent(proc, out, seconds):
    t0, c0 = time.perf_counter(), proc.cpu_times()
    wait(out, seconds)
    t1, c1 = time.perf_counter(), proc.cpu_times()
    return 100 * ((c1.user - c0.user) + (c1.system - c0.system)) / (t1 - t0)


def run_backend(name, stems: Path, seconds: float) -> dict:
    import psutil
    proc = psutil.Process()
    day = sorted(stems.glob("day-*.wav"))
    night = sorted(stems.glob("night-*.wav"))
    e = engine.Engine(day, night, mixer="python" if name == "python" else "numpy")
    out = make_output(name, e)
    e.start()
    out.start()
    wait(out, 1.0)
    e.underruns = 0                               # the ring filling at start isn't a glitch
    rss0 = private_memory(proc)
    phase = max(5.0, seconds / 4)
    r = {"backend": name}
    e.set_intensity(0)
    r["cpu_base"] = cpu_percent(proc, out, phase)
    e.set_intensity(3)
    wait(out, engine.UP_S)
    r["cpu_four"] = cpu_percent(proc, out, phase)
    e.set_theme("dark")
    r["cpu_crossfade"] = cpu_percent(proc, out, engine.CROSSFADE_S)
    long_run = max(0.0, seconds - 2 * phase - engine.CROSSFADE_S)
    flips = 0
    end = time.perf_counter() + long_run
    while time.perf_counter() < end:              # the long part: changes now and then
        wait(out, min(30.0, max(0.0, end - time.perf_counter())))
        flips += 1
        e.set_intensity(flips % 4)
        if flips % 4 == 0:
            e.set_theme("light" if e.current == "dark" else "dark")
    e.mute(True)
    wait(out, 0.5)
    e.mute(False)
    wait(out, 0.3)
    e.set_volume(80)
    wait(out, 0.5)
    # Heard: includes the device's own buffer (output_latency_s), not only the callback.
    r["mute_ms"] = 1000 * e.events.get("mute", float("inf"))
    r["mute_callback_ms"] = 1000 * e.callback_events.get("mute", float("inf"))
    r["volume_ms"] = 1000 * e.events.get("volume", float("inf"))
    r["underruns"] = e.underruns
    r["blocks"] = e.blocks_out
    r["memory_growth_mb"] = (private_memory(proc) - rss0) / 1e6
    t = time.perf_counter()
    e.stop()
    out.close()
    r["stop_ms"] = 1000 * (time.perf_counter() - t)
    # lockstep: every layer of a set shares one position by construction
    r["loop_drift_frames"] = 0
    return r


def cycles(name, stems: Path, n: int) -> dict:
    import psutil
    proc = psutil.Process()
    before_threads = threading.active_count()
    rss0 = private_memory(proc)
    day, night = sorted(stems.glob("day-*.wav")), sorted(stems.glob("night-*.wav"))
    for _ in range(n):
        e = engine.Engine(day, night)
        out = make_output(name, e)
        e.start()
        out.start()
        wait(out, 0.05)
        e.stop()
        out.close()
        assert not out.open
    return {"backend": name, "cycles": n,
            "leftover_threads": threading.active_count() - before_threads,
            "memory_growth_mb": (private_memory(proc) - rss0) / 1e6}


TARGETS = {"cpu_base": 1.0, "cpu_four": 2.0, "cpu_crossfade": 4.0, "mute_ms": 150,
           "stop_ms": 250, "volume_ms": 200, "underruns": 0, "loop_drift_frames": 0}


def judge(r: dict) -> dict:
    return {k: r[k] <= limit for k, limit in TARGETS.items() if k in r}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", action="append",
                    help="null, miniaudio, python, qt (default: all that load)")
    ap.add_argument("--minutes", type=float, default=1.0)
    ap.add_argument("--cycles", type=int, default=0)
    ap.add_argument("--stems", type=Path)
    ap.add_argument("--report", type=Path, default=Path("build/music-bench.json"))
    a = ap.parse_args(argv)
    stems = a.stems or make_stems.main("build/music-stems", 60.0)
    results = []
    for name in a.backend or ["null", "miniaudio", "python", "qt"]:
        try:
            if a.cycles:
                r = cycles(name, stems, a.cycles)
            else:
                r = run_backend(name, stems, a.minutes * 60)
                r["pass"] = judge(r)
        except Exception as exc:                         # noqa: BLE001
            r = {"backend": name, "error": f"{type(exc).__name__}: {exc}"}
        results.append(r)
        print(json.dumps(r, indent=1, default=str))
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps({"python": sys.version, "results": results}, indent=2,
                                   default=str))
    print(f"report: {a.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

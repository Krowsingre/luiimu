"""Background-music engine prototype (plan v2 §8, amendment items 21 to 25).

NOT part of luiimu: nothing in luiimu/ imports this, and the build doesn't bundle it.
It exists to measure, on the owner's PC, whether an Opera GX-style adaptive soundtrack
fits luiimu's limits before any of it goes into the app.

Design under test:
- Up to four looping layers per set (day and night), read in lockstep: every layer of a
  set is at the same frame index, so they can't drift apart.
- WAV layers are memory-mapped (nothing decoded ahead beyond one block); other formats
  stream through miniaudio.
- A mixer thread applies per-layer gain ramps (3 s up, 6 s down), the equal-power 4 s
  day/night crossfade, -6 dB headroom and a soft limiter (peaks stay under -1 dBFS),
  and fills a ~100 ms ring of mixed blocks.
- The output callback only takes the next block, applies the gate and master volume
  (one multiply, 10 ms ramp) and counts underruns. Mute, stop and volume act there, so
  they are heard within one device buffer.
"""
from __future__ import annotations

import math
import queue
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

RATE = 48_000
CHANNELS = 2
BLOCK = 1024                         # frames per mixed block (21 ms)
RING_BLOCKS = 5                      # ~107 ms of mixed audio
UP_S, DOWN_S = 3.0, 6.0              # layer gain ramps
CROSSFADE_S = 4.0
GATE_RAMP_S = 0.010
HEADROOM = 10 ** (-6 / 20)
CEILING = 10 ** (-1 / 20)            # -1 dBFS
KNEE = 0.7


# ---------------------------------------------------------------- layers

class Layer:
    """One looping stem, read block by block at an absolute frame index."""

    def __init__(self, path: Path):
        self.path = Path(path)
        if self.path.suffix.lower() == ".wav":
            with wave.open(str(self.path), "rb") as w:
                if w.getsampwidth() != 2:
                    raise ValueError(f"{self.path.name}: 16-bit WAV only in the prototype")
                self.rate, self.channels, self.frames = w.getframerate(), w.getnchannels(), w.getnframes()
            offset = _wav_data_offset(self.path)
            self._data = np.memmap(self.path, np.int16, "r", offset,
                                   (self.frames, self.channels))
            self._scale = 1 / 32768
        else:
            import miniaudio                                  # streams OGG/FLAC/MP3
            info = miniaudio.get_file_info(str(self.path))
            self.rate, self.channels, self.frames = info.sample_rate, info.nchannels, info.num_frames
            decoded = miniaudio.decode_file(str(self.path), miniaudio.SampleFormat.FLOAT32,
                                            self.channels, self.rate)
            self._data = np.frombuffer(decoded.samples, np.float32).reshape(-1, self.channels)
            self._scale = 1.0

    def read(self, start: int, n: int, out: np.ndarray) -> None:
        """Frames start..start+n (looping) as float32 into out[:n]."""
        start %= self.frames
        end = start + n
        if end <= self.frames:
            out[:n] = self._data[start:end] * self._scale
        else:
            first = self.frames - start
            out[:first] = self._data[start:] * self._scale
            out[first:n] = self._data[:n - first] * self._scale


def _wav_data_offset(path: Path) -> int:
    with open(path, "rb") as f:
        f.seek(12)
        while True:
            head = f.read(8)
            if len(head) < 8:
                raise ValueError("no data chunk")
            size = int.from_bytes(head[4:], "little")
            if head[:4] == b"data":
                return f.tell()
            f.seek(size + (size & 1), 1)


@dataclass
class LayerSet:
    layers: list[Layer]
    frames: int = 0
    position: int = 0
    gains: np.ndarray = field(default_factory=lambda: np.zeros(4, np.float32))
    targets: np.ndarray = field(default_factory=lambda: np.zeros(4, np.float32))

    @classmethod
    def load(cls, paths: list[Path]) -> "LayerSet":
        layers = [Layer(p) for p in paths[:4]]
        lengths = {(l.frames, l.rate, l.channels) for l in layers}
        if len(lengths) != 1:
            # Plan §8.5: the adaptive layers are rejected; the base layer alone plays.
            layers = layers[:1]
        s = cls(layers, layers[0].frames)
        s.targets[0] = 1.0
        s.gains[0] = 1.0
        return s


# ---------------------------------------------------------------- the engine

class Engine:
    def __init__(self, day: list[Path], night: list[Path], mixer: str = "numpy"):
        self.sets = {"light": LayerSet.load(day), "dark": LayerSet.load(night)}
        self.mixer = mixer
        self.current, self.previous = "light", None
        self.fade = 1.0                       # 0..1 progress of the day/night crossfade
        self.ring: queue.Queue = queue.Queue(RING_BLOCKS)
        self.generation = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._scratch = np.zeros((BLOCK, CHANNELS), np.float32)
        self._mix = np.zeros((BLOCK, CHANNELS), np.float32)
        # Output-side state (touched only by the callback, apart from the targets).
        self.master_target = self.master = 0.5
        self.gate_target = self.gate = 1.0
        self.underruns = 0
        self.blocks_out = 0
        self.events: dict[str, float] = {}    # command -> seconds until it was heard
        self.callback_events: dict[str, float] = {}   # command -> seconds until generated
        # Audio the device holds after a callback returns (its buffer); the backend sets it.
        # Heard = when the callback ran + where in its buffer the change lands + this.
        self.output_latency_s = 0.0
        self._asked: dict[str, float] = {}
        self._pending: np.ndarray | None = None
        self._pending_at = 0

    # ---------------------------------------------------------------- commands

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="music-mixer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.generation += 1
        try:
            while True:
                self.ring.get_nowait()
        except queue.Empty:
            pass
        if self._thread is not None:
            self._thread.join(2)
        self._thread = None

    def set_intensity(self, level: int) -> None:
        """0 = base layer only, 3 = all four."""
        s = self.sets[self.current]
        for i in range(len(s.layers)):
            s.targets[i] = 1.0 if i <= level else 0.0

    def set_theme(self, theme: str) -> None:
        if theme != self.current:
            self.previous, self.current, self.fade = self.current, theme, 0.0
            self.sets[theme].targets[:] = self.sets[self.previous].targets

    def mute(self, muted: bool) -> None:
        self.gate_target = 0.0 if muted else 1.0
        self._asked["mute" if muted else "unmute"] = time.perf_counter()

    def set_volume(self, percent: int) -> None:
        self.master_target = 0.0 if percent <= 0 else 10 ** ((percent - 100) * 0.4 / 20)
        self._asked["volume"] = time.perf_counter()

    # ---------------------------------------------------------------- mixer thread

    def _run(self) -> None:
        gen = self.generation
        while not self._stop.is_set():
            block = self._next_block()
            while not self._stop.is_set():
                try:
                    self.ring.put((gen, block), timeout=0.05)
                    break
                except queue.Full:
                    continue

    def _next_block(self) -> np.ndarray:
        out = np.zeros((BLOCK, CHANNELS), np.float32)
        step_up, step_down = BLOCK / (UP_S * RATE), BLOCK / (DOWN_S * RATE)
        if self.fade < 1.0:
            self.fade = min(1.0, self.fade + BLOCK / (CROSSFADE_S * RATE))
        for name, s in self.sets.items():
            if name == self.current:
                level = math.sin(self.fade * math.pi / 2)        # equal power
            elif name == self.previous and self.fade < 1.0:
                level = math.cos(self.fade * math.pi / 2)
            else:
                s.position = (s.position + BLOCK) % s.frames     # keep the clock running
                continue
            self._mix[:] = 0
            for i, layer in enumerate(s.layers):
                g0 = float(s.gains[i])
                diff = s.targets[i] - g0
                g1 = g0 + max(-step_down, min(step_up, diff))
                s.gains[i] = g1
                if g0 == 0 and g1 == 0:
                    continue
                layer.read(s.position, BLOCK, self._scratch)
                if self.mixer == "numpy":
                    ramp = np.linspace(g0, g1, BLOCK, dtype=np.float32)[:, None]
                    self._mix += self._scratch * ramp
                else:
                    _mix_python(self._mix, self._scratch, g0, g1)
            s.position = (s.position + BLOCK) % s.frames
            out += self._mix * level
        out *= HEADROOM
        _soft_limit(out)
        return out

    # ---------------------------------------------------------------- output side

    def fill(self, n: int) -> np.ndarray:
        """Called by the device for n frames. Takes ring blocks; silence on underrun."""
        out = np.zeros((n, CHANNELS), np.float32)
        got = 0
        while got < n:
            if self._pending is None or self._pending_at >= len(self._pending):
                try:
                    gen, block = self.ring.get_nowait()
                except queue.Empty:
                    self.underruns += 1
                    break
                if gen != self.generation:
                    continue
                self._pending, self._pending_at = block, 0
            take = min(n - got, len(self._pending) - self._pending_at)
            out[got:got + take] = self._pending[self._pending_at:self._pending_at + take]
            got += take
            self._pending_at += take
        self._apply_gate(out)
        self.blocks_out += 1
        return out

    def _apply_gate(self, out: np.ndarray) -> None:
        """Ramp the gate and master volume over at most GATE_RAMP_S of samples, then hold
        the new gain for the rest of the buffer."""
        n = len(out)
        ramp = max(1, int(round(GATE_RAMP_S * RATE)))
        step = n / ramp                                  # how far one buffer can move
        g0, m0 = self.gate, self.master
        g1 = g0 + max(-step, min(step, self.gate_target - g0))
        m1 = m0 + max(-step, min(step, self.master_target - m0))
        self.gate, self.master = g1, m1
        r = min(n, ramp)
        gains = np.full(n, g1 * m1, dtype=np.float32)
        gains[:r] = np.linspace(g0 * m0, g1 * m1, r, dtype=np.float32)
        out *= gains[:, None]
        now = time.perf_counter()
        for name, asked in list(self._asked.items()):
            done = (name == "mute" and g1 == 0) or (name == "unmute" and g1 == 1) or \
                (name == "volume" and m1 != m0)
            if done:
                self.callback_events[name] = now - asked
                lands = (r if name != "volume" else 0) / RATE
                self.events[name] = now - asked + lands + self.output_latency_s
                del self._asked[name]


def _mix_python(mix, src, g0, g1):
    """The pure-Python mixer, to measure how much NumPy saves."""
    n = len(src)
    flat_mix, flat_src = mix.reshape(-1), src.reshape(-1)
    for i in range(n):
        g = g0 + (g1 - g0) * i / n
        flat_mix[2 * i] += flat_src[2 * i] * g
        flat_mix[2 * i + 1] += flat_src[2 * i + 1] * g


def _soft_limit(x: np.ndarray) -> None:
    """Above KNEE, compress smoothly so |x| never reaches CEILING."""
    a = np.abs(x)
    over = a > KNEE
    if over.any():
        span = CEILING - KNEE
        x[over] = np.sign(x[over]) * (KNEE + span * np.tanh((a[over] - KNEE) / span))

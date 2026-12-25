"""Synthetic test stems: four looping layers per set, 48 kHz stereo 16-bit WAV.

    py prototypes/music/make_stems.py [folder] [seconds]

Each layer is a whole number of cycles of its tones over the loop, so it loops with
no click. They're only for measuring the engine; they aren't music.
"""
import sys
import wave
from pathlib import Path

import numpy as np

RATE = 48_000


def tone(freqs, seconds, amp):
    n = int(RATE * seconds)
    t = np.arange(n) / RATE
    # Round each frequency so it fits a whole number of cycles in the loop.
    out = sum(np.sin(2 * np.pi * (round(f * seconds) / seconds) * t) for f in freqs)
    out = out / len(freqs) * amp
    return np.stack([out, np.roll(out, 37)], axis=1)


def write(path: Path, data: np.ndarray):
    pcm = np.clip(data * 32767, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())


def main(folder="build/music-stems", seconds=60.0):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    sets = {"day": [(261.6, 329.6, 392.0), (523.3,), (659.3, 784.0), (1046.5,)],
            "night": [(220.0, 261.6, 329.6), (440.0,), (523.3, 659.3), (880.0,)]}
    for name, layers in sets.items():
        for i, freqs in enumerate(layers, 1):
            write(folder / f"{name}-{i}.wav", tone(freqs, seconds, 0.6))
    print(f"8 stems of {seconds:.0f} s in {folder}")
    return folder


if __name__ == "__main__":
    main(*(sys.argv[1:2] or []), *(float(a) for a in sys.argv[2:3]))

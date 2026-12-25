# Background music: engine prototype

This folder is **not part of luiimu**. Nothing in `luiimu/` imports it and the build doesn't
bundle it. It exists to measure, on your PC, whether an Opera GX-style adaptive
soundtrack fits luiimu's limits *before* any of it goes into the app (plan v2 §8.1,
amendment item 25). Music goes into luiimu only if this passes.

## What it does

Up to four looping layers per set (a day set and a night set), mixed in lockstep so they
can't drift apart. More layers fade in as you get busier (3 s up, 6 s down), the sets
crossfade over 4 s when the theme changes, and a soft limiter keeps the output under
-1 dBFS. Mute, stop and volume act in the output callback, so they're heard within one
device buffer.

## Run it on your PC

```
py -m pip install numpy psutil miniaudio
py prototypes\music\bench.py                                   # every backend, 1 min each
py prototypes\music\bench.py --backend miniaudio --minutes 480 # the 8-hour run
py prototypes\music\bench.py --backend miniaudio --cycles 100  # on/off 100 times
```

It makes synthetic test stems in `build\music-stems` (tones, not music) and writes a
report to `build\music-bench.json`. To try your own stems, put `day-1.wav`…`day-4.wav`
and `night-1.wav`…`night-4.wav` (48 kHz, 16-bit stereo, all the same length) in a
folder and add `--stems <folder>`.

## Targets

| What | Target |
|---|---|
| CPU, base layer | under 1% |
| CPU, four layers | under 2% |
| CPU, during a crossfade | under 4% |
| Underruns (audible glitches) | 0 over 8 hours |
| Loop drift | 0 frames |
| Memory | no growth over 8 hours (judge after the first full loop: the stems are memory-mapped) |
| Mute heard | within 150 ms |
| Stop | within 250 ms |
| Volume change starts | within 200 ms |
| After 100 on/off cycles | no leftover threads, no open device |

## First results (cloud container, no sound card, 2026-12-25)

Only the `null` (no device) and `python` backends could run there:

| Backend | Base | Four layers | Crossfade | Mute | Stop | Underruns |
|---|---|---|---|---|---|---|
| NumPy mixing | 1.2% | 1.5% | 1.8% | 97 ms | 95 ms | 0 |
| Pure-Python mixing | 4.8% | 15.2% | 26.9% | 75 ms | 73 ms | 0 |

100 on/off cycles: 0 leftover threads, 0.6 MB memory growth.

So pure-Python mixing is ruled out. NumPy mixing meets every target there except
the base-layer CPU (1.2% against 1%) on a slow shared CPU. Your PC is likely faster, but
only a run there with a real device (`miniaudio` and `qt`) decides it, together with the
8-hour glitch count.

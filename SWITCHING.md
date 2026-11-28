# The theme switch: what was measured

## Answer

On your PC, **luiimu already switches as fast as Windows Settings**, and with slightly
less stagger. Both are limited by the same thing: **File Explorer takes about 1.2 to 1.5
seconds to redraw itself**, while everything else changes within about half a second.
That is the stagger you see, and Windows Settings has it too.

## The measurement (13 Oct 2026, run 3: 19 fps, 5 trials each)

| Switch | Everything settled by | Stagger (first to last change) | Slowest surface |
| --- | --- | --- | --- |
| Windows Settings | 1.5 – 1.7 s | 1.5 – 1.7 s | File Explorer |
| luiimu classic (v1.0.5 method) | 1.2 – 1.5 s | 1.0 – 1.3 s | File Explorer |
| luiimu system-first | 1.3 – 1.5 s | 1.0 – 1.4 s | File Explorer |

One of the five Settings switches to dark took 8.4 s, so Settings is not always quick
either.

The heatmaps show it directly: the File Explorer window is yellow (about 1.3 s) in every
picture, Settings included, while the browser, the Claude app and the taskbar are green
(under half a second).

### A wrong turn, corrected

Run 2 suggested two faster methods, and 2.1.1 made a `tuned` default from them. Run 3
showed why one of them looked fast: **atomic-quiet**, which skips the broadcast, never
switched File Explorer at all. With the slowest window left out, it seemed quick. The
heatmaps show Explorer untinted (unchanged) in every atomic-quiet picture. Explorer only
redraws when it gets the broadcast.

2.1.2 removes atomic-quiet and `tuned`, and goes back to classic as the default. The
benchmark now flags any method that leaves part of the screen unswitched (`!` in the
table), and never recommends it.

## What this means for making it faster

The remaining time is spent inside File Explorer, after it has been told to switch. No
change to how luiimu writes the setting or sends the notification can shorten that,
because Windows Settings sends the same notification and waits just as long. The
switching question is closed: luiimu matches the native behaviour.

## The methods that remain

| Method | What it does |
| --- | --- |
| `classic` (default) | Apps value, system value, then one non-blocking broadcast. |
| `atomic` | Both values in one registry transaction, then the broadcast. |
| `system-first` | System value first, then apps, then the broadcast. |

Measured differences between them are within the noise. Pick one with `switch_method` in
`%LOCALAPPDATA%\luiimu\settings.json`, or `luiimu.exe --switch dark --method atomic`.

## Running the benchmark again

`py -m luiimu.bench` (exit luiimu first; Settings must not be maximized). It saves a
table, a CSV and one heatmap picture per method in `Logs\`. Green settled first; red
settled last (3 s or more); untinted areas did not change.

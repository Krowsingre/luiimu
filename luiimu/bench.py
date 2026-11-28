"""Measure how fast the *screen* finishes switching, for each method and for Windows Settings.

    py -m pip install mss numpy
    py -m luiimu.bench                 # all methods, then Windows Settings for reference
    py -m luiimu.bench --no-settings   # methods only, fully automatic

Exit luiimu first. Don't touch the mouse or keyboard while it runs, except when
it asks you to switch in Settings. Takes about three minutes.

How it works: the primary screen is captured continuously and reduced to a
grid of cells. For each switch, every cell that ends up a different brightness
is timed: when it got halfway, and when it stopped changing. The Settings
window is left out of the grid, because Settings repaints itself instantly and
would hide what the rest of Windows is doing; every other surface (taskbar,
Explorer, other apps, this console) counts the same for every method.
"""
from __future__ import annotations

import argparse
import csv
import os
import statistics
import subprocess
import sys
import threading
import time
import warnings
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from .core import DARK, LIGHT, app_dir, load_settings, save_settings

COLS, ROWS = 48, 27       # grid cells across the screen
THRESHOLD = 12.0          # brightness levels (0-255) a cell must move to count as changed
PRE, POST = 0.8, 4.0      # seconds captured before and after each switch
MIN_CELLS = 12            # fewer changed cells than this = something went wrong


# ---------------------------------------------------------------- analysis (pure, tested)

@dataclass
class Timing:
    first_ms: float      # first cell halfway switched
    half_ms: float       # half of the changing cells halfway switched
    p95_ms: float        # 95% of changing cells settled
    last_ms: float       # last cell settled
    cells: int           # how many cells changed
    last_region: str     # where the last cell to settle was
    cell_ms: np.ndarray | None = None   # settle time per cell (nan = unchanged); for heatmaps


def region(row: int, col: int) -> str:
    v = "top" if row < ROWS / 3 else "bottom" if row >= ROWS * 2 / 3 else "middle"
    if row >= ROWS - 2:
        v = "bottom edge (taskbar)"
        return v
    h = "left" if col < COLS / 3 else "right" if col >= COLS * 2 / 3 else "centre"
    return f"{v} {h}"


def analyse(times: np.ndarray, grids: np.ndarray, t0: float, exclude: np.ndarray,
            end: float | None = None, base_window: tuple[float, float] | None = None
            ) -> Timing | None:
    """times: (n,), grids: (n, ROWS, COLS). Times in ms are relative to t0."""
    end = times[-1] if end is None else end
    lo, hi = base_window or (t0 - PRE, t0 - 0.05)
    pre = (times >= lo) & (times < hi)
    tail = times >= end - 0.6
    if pre.sum() < 2 or tail.sum() < 2:
        return None
    base = np.median(grids[pre], axis=0)
    final = np.median(grids[tail], axis=0)
    delta = final - base
    changed = (np.abs(delta) > THRESHOLD) & ~exclude
    if changed.sum() < MIN_CELLS:
        return None
    after = times >= min(t0 - 0.05, hi)
    t, g = times[after], grids[after]
    rows, cols = np.nonzero(changed)
    progress = (g[:, rows, cols] - base[rows, cols]) / delta[rows, cols]   # (frames, cells)

    halfway = progress > 0.5
    first_idx = np.where(halfway.any(axis=0), halfway.argmax(axis=0), len(t) - 1)
    first = t[first_idx]
    off = np.abs(progress - 1.0) > 0.2
    # settled = the frame after the last frame that was still off its final value
    last_off = np.where(off.any(axis=0), len(t) - 1 - off[::-1].argmax(axis=0), -1)
    settle_idx = np.minimum(last_off + 1, len(t) - 1)
    settle = t[settle_idx]

    k = int(np.argmax(settle))
    ms = lambda x: float((x - t0) * 1000)
    cell_ms = np.full((ROWS, COLS), np.nan)
    cell_ms[rows, cols] = (settle - t0) * 1000
    return Timing(first_ms=ms(first.min()), half_ms=ms(np.median(first)),
                  p95_ms=ms(np.percentile(settle, 95)), last_ms=ms(settle.max()),
                  cells=int(changed.sum()), last_region=region(int(rows[k]), int(cols[k])),
                  cell_ms=cell_ms)


def detect_start(times: np.ndarray, grids: np.ndarray, exclude: np.ndarray,
                 after: float) -> float | None:
    """First moment many cells jump at once (a theme switch, not a focus change)."""
    for i in range(1, len(times)):
        if times[i] < after:
            continue
        j = np.searchsorted(times, times[i] - 0.3)
        jump = (np.abs(grids[i] - grids[j]) > THRESHOLD) & ~exclude
        if jump.sum() >= MIN_CELLS:
            return float(times[i - 1])
    return None


# ---------------------------------------------------------------- capture

def _mss():
    import mss
    return mss.MSS() if hasattr(mss, "MSS") else mss.mss()   # newer mss renamed the class

class Recorder(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.times: list[float] = []
        self.grids: list[np.ndarray] = []
        self.running = True
        self.size = (0, 0)

    def run(self):
        import mss
        with _mss() as sct:
            mon = sct.monitors[1]
            self.size = (mon["width"], mon["height"])
            while self.running:
                a = time.perf_counter()
                shot = sct.grab(mon)
                b = time.perf_counter()
                px = np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4)
                g = px[::4, ::4, 1].astype(np.float32)    # green tracks brightness well
                ch, cw = g.shape[0] // ROWS, g.shape[1] // COLS
                grid = g[:ch * ROWS, :cw * COLS].reshape(ROWS, ch, COLS, cw).mean(axis=(1, 3))
                with self.lock:
                    self.times.append((a + b) / 2)
                    self.grids.append(grid)
                    if len(self.times) > 4000:
                        del self.times[:1000], self.grids[:1000]

    def window(self, start: float, end: float):
        with self.lock:
            t = np.array(self.times)
            keep = (t >= start) & (t <= end)
            return t[keep], np.array([g for g, k in zip(self.grids, keep) if k])

    def fps(self) -> float:
        with self.lock:
            t = self.times[-200:]
        return (len(t) - 1) / (t[-1] - t[0]) if len(t) > 2 else 0.0


def settings_exclusion(screen_w: int, screen_h: int) -> np.ndarray:
    """Grid mask covering the Windows Settings window, if it is open."""
    import ctypes
    from ctypes import wintypes
    mask = np.zeros((ROWS, COLS), bool)
    hwnd = ctypes.windll.user32.FindWindowW(None, "Settings")
    if not hwnd:
        return mask
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
    c0, c1 = max(0, r.left * COLS // screen_w), min(COLS, -(-r.right * COLS // screen_w))
    r0, r1 = max(0, r.top * ROWS // screen_h), min(ROWS, -(-r.bottom * ROWS // screen_h))
    mask[r0:r1, c0:c1] = True
    return mask


# ---------------------------------------------------------------- the run

@dataclass
class Trial:
    method: str
    to: str
    rep: int
    first_ms: float | None = None
    half_ms: float | None = None
    p95_ms: float | None = None
    last_ms: float | None = None
    spread_ms: float | None = None
    cells: int | None = None
    last_region: str = ""
    note: str = ""
    cell_ms: object = None      # not saved to the CSV


def run_method_trial(rec: Recorder, exclude, method: str, to: str, rep: int) -> Trial:
    from . import windows
    time.sleep(PRE + 0.4)
    t0 = time.perf_counter()
    windows.set_theme(to, method)
    time.sleep(POST)
    times, grids = rec.window(t0 - PRE - 0.2, t0 + POST)
    return finish(Trial(method, to, rep), analyse(times, grids, t0, exclude))


def run_settings_trial(rec: Recorder, exclude, to: str, rep: int) -> Trial:
    word = "Dark" if to == DARK else "Light"
    print(f"\n  >>> In Settings, set 'Choose your mode' to {word} now (you have 30 s).")
    asked = time.perf_counter()
    start = None
    while time.perf_counter() - asked < 30 and start is None:
        time.sleep(0.5)
        times, grids = rec.window(asked - 1, time.perf_counter())
        start = detect_start(times, grids, exclude, asked + 0.6)
    if start is None:
        return Trial("Windows Settings", to, rep, note="no switch seen")
    time.sleep(max(0.0, start + POST - time.perf_counter()))
    times, grids = rec.window(asked, start + POST)
    print("      seen, thanks.")
    # The screen is still untouched just after the prompt, so that is the "before" picture.
    # Small early changes can slip under detect_start, so look from 1 s before it, then
    # count every time from the first change actually seen.
    timing = analyse(times, grids, start - 1.0, exclude, base_window=(asked, asked + 0.5))
    if timing:
        shift = timing.first_ms
        for f in ("first_ms", "half_ms", "p95_ms", "last_ms"):
            setattr(timing, f, getattr(timing, f) - shift)
        timing.cell_ms = timing.cell_ms - shift
    return finish(Trial("Windows Settings", to, rep), timing)


def finish(trial: Trial, timing: Timing | None) -> Trial:
    if timing is None:
        trial.note = "too little changed on screen to measure"
        return trial
    for k, v in asdict(timing).items():
        if k == "cell_ms":
            trial.cell_ms = v
            continue
        setattr(trial, k, round(v) if isinstance(v, float) else v)
    trial.spread_ms = round(timing.last_ms - timing.first_ms)
    return trial


def summarise(trials: list[Trial]) -> tuple[str, str | None]:
    lines = [f"{'method':<17}{'to':<6}{'n':>3}{'first':>8}{'half':>8}{'95% done':>10}"
             f"{'last':>8}{'spread':>8}   last to settle",
             "-" * 92]
    scores = {}
    # A method that leaves part of the screen unswitched looks fast. Compare how much of
    # the screen each method changed with the most any trial changed.
    full = max((t.cells for t in trials if t.cells), default=0)
    partial = set()
    for name in dict.fromkeys(t.method for t in trials):
        for to in (DARK, LIGHT):
            ok = [t for t in trials if t.method == name and t.to == to and t.last_ms is not None]
            if not ok:
                lines.append(f"{name:<17}{to:<6}{0:>3}   no valid trials")
                continue
            med = lambda f: round(statistics.median(getattr(t, f) for t in ok))
            regions = statistics.mode(t.last_region for t in ok)
            if med("cells") < 0.9 * full:
                partial.add(name)
                regions += f"   ! only {med('cells')} of {full} cells switched"
            lines.append(f"{name:<17}{to:<6}{len(ok):>3}{med('first_ms'):>8}{med('half_ms'):>8}"
                         f"{med('p95_ms'):>10}{med('last_ms'):>8}{med('spread_ms'):>8}   {regions}")
            if name != "Windows Settings":
                scores.setdefault(name, []).append(med("p95_ms"))
    lines.append("")
    lines.append("All times in ms. For luiimu methods they count from the moment luiimu switched;")
    lines.append("for Windows Settings, from the first change seen on screen (so 'first' is ~0).")
    lines.append("'spread' = first change to last change, the stagger you see. Compare it across rows.")
    if partial:
        lines.append("'!' = part of the screen did not switch, so that row's times look better than")
        lines.append("they are. It is never picked as the fastest.")
    scores = {m: v for m, v in scores.items() if m not in partial}
    best = min(scores, key=lambda m: sum(scores[m])) if scores else None
    return "\n".join(lines), best


def heat_colour(ms: np.ndarray) -> np.ndarray:
    """0 ms green, 1.5 s yellow, 3 s+ red."""
    x = np.clip(ms / 3000.0, 0, 1)[..., None]
    green, yellow, red = (np.array(c, float) for c in ((40, 200, 90), (250, 210, 40), (230, 50, 50)))
    return np.where(x < 0.5, green + (yellow - green) * (x * 2), yellow + (red - yellow) * (x * 2 - 1))


def save_heatmaps(trials: list[Trial], screenshot: np.ndarray, out: Path, stamp: str) -> int:
    """One picture per method and direction: the screen, tinted by when each part settled."""
    import mss.tools
    h, w, _ = screenshot.shape
    saved = 0
    for name in dict.fromkeys(t.method for t in trials):
        for to in (DARK, LIGHT):
            grids = [t.cell_ms for t in trials
                     if t.method == name and t.to == to and t.cell_ms is not None]
            if not grids:
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)   # all-nan cells are expected
                ms = np.nanmedian(np.stack(grids), axis=0)
            ys = np.minimum(np.arange(h) * ROWS // h, ROWS - 1)
            xs = np.minimum(np.arange(w) * COLS // w, COLS - 1)
            full = ms[ys][:, xs]
            img = screenshot.astype(float) * 0.6
            tint = ~np.isnan(full)
            img[tint] = img[tint] * 0.55 + heat_colour(full[tint]) * 0.55
            data = np.clip(img, 0, 255).astype(np.uint8).tobytes()
            slug = name.lower().replace(" ", "-")
            mss.tools.to_png(data, (w, h), output=str(out / f"bench-{stamp}-{slug}-{to}.png"))
            saved += 1
    return saved


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="py -m luiimu.bench")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--methods", default="classic,atomic,system-first")
    ap.add_argument("--no-settings", action="store_true", help="skip the Windows Settings reference")
    args = ap.parse_args(argv)
    if sys.platform != "win32":
        print("The benchmark measures the Windows screen; run it on Windows.")
        return 2
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # physical pixels, same as the capture
    from . import windows

    running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq luiimu.exe"],
                             capture_output=True, text=True).stdout
    if "luiimu.exe" in running:
        print("Please exit luiimu from its tray first, then run this again.")
        return 2

    original = windows.current_theme()
    methods = [m for m in args.methods.split(",") if m in windows.METHODS]
    os.startfile("ms-settings:colors")
    print("\nSet up: keep Settings (Personalization > Colors) open where it is, and leave")
    print("a File Explorer window and anything else you normally see visible. Starting in 8 s.")
    time.sleep(8)

    rec = Recorder()
    rec.start()
    time.sleep(1.5)
    exclude = settings_exclusion(*rec.size)
    if exclude.mean() > 0.4:
        rec.running = False
        print("\nThe Settings window covers most of the screen, so there is too little left to")
        print("measure. Make Settings smaller (not maximized, about a third of the screen),")
        print("leave it open, and run this again.")
        return 2
    import mss
    with _mss() as sct:
        shot = sct.grab(sct.monitors[1])
        screenshot = np.frombuffer(shot.rgb, np.uint8).reshape(shot.height, shot.width, 3)
    print(f"Capturing at {rec.fps():.0f} frames/s (each timing is accurate to about "
          f"{1000 / max(rec.fps(), 1):.0f} ms). Settings window excluded: {exclude.any()}.")

    windows.set_theme(LIGHT, "classic")
    time.sleep(3)
    trials: list[Trial] = []
    for rep in range(1, args.reps + 1):
        for m in methods:
            for to in (DARK, LIGHT):
                t = run_method_trial(rec, exclude, m, to, rep)
                trials.append(t)
                print(f"  {m:<14} -> {to:<5} " + (f"spread {t.spread_ms} ms, last {t.last_ms} ms"
                                                  if t.last_ms is not None else t.note))
    if not args.no_settings:
        print("\nNow the same switch through Windows Settings, for comparison.")
        for rep in range(1, args.reps + 1):
            for to in (DARK, LIGHT):
                trials.append(run_settings_trial(rec, exclude, to, rep))
    rec.running = False

    if original in (LIGHT, DARK):
        windows.set_theme(original, "classic")
    table, best = summarise(trials)
    out = app_dir() / "Logs"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    with open(out / f"bench-{stamp}.csv", "w", newline="", encoding="utf-8") as f:
        fields = [k for k in asdict(trials[0]) if k != "cell_ms"]
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(asdict(t) for t in trials)
    maps = save_heatmaps(trials, screenshot, out, stamp)
    header = (f"luiimu bench {stamp}  screen {rec.size[0]}x{rec.size[1]}  "
              f"{rec.fps():.0f} fps  {sys.getwindowsversion()}\n\n")
    (out / f"bench-{stamp}.txt").write_text(header + table + "\n", encoding="utf-8")
    print("\n" + table)
    print(f"\nSaved in {out}: bench-{stamp}.txt, .csv and {maps} heatmap pictures (.png).")
    print("Send them all back to Claude. In each picture, green settled fast and red settled")
    print("last (red = 3 s or more); untinted areas did not change.")

    if best:
        answer = input(f"\nFastest luiimu method here: {best}. Make it luiimu's method? [y/N] ")
        if answer.strip().lower().startswith("y"):
            s = load_settings()
            s.switch_method = best
            save_settings(s)
            print("Saved. Start luiimu again to use it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Measure a packaged luiimu, and compare it with earlier releases. Development only
(needs psutil); not part of the app.

    py tools\\perf.py measure dist\\luiimu\\luiimu.exe --out perf\\baseline-2.8.3.json
    py tools\\perf.py compare perf\\baseline-2.8.2.json perf\\baseline-2.8.3.json

Measure 2.8.2 first (build it from the 2.8.2 tag), then each release. Exit luiimu from
its tray before measuring. The measured copy gets its own empty settings folder, so
your settings are untouched, but it does follow its default schedule while it runs.
Switch speed is measured separately with `py -m luiimu.bench`.

Limits (with the five new features off), from the 2.8.3 plan:
- against 2.8.2, in total: idle CPU +0.1 percentage points, memory +10 MB,
  startup +100 ms, build size +3 MB;
- each release may use at most half of what is left of each total.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LIMITS = {"idle_cpu_pp": 0.1, "memory_mb": 10.0, "startup_ms": 100.0, "build_mb": 3.0}


def folder_mb(folder: Path) -> float:
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6


def measure(exe: Path, idle_s: float) -> dict:
    import psutil
    log = exe.parent / "Logs" / "luiimu.log"
    offset = log.stat().st_size if log.exists() else 0
    with tempfile.TemporaryDirectory(prefix="luiimu-perf-") as tmp:
        env = dict(os.environ, LOCALAPPDATA=tmp)
        started = time.perf_counter()
        proc = subprocess.Popen([str(exe), "--background"], env=env)
        try:
            ready_ms = None
            while time.perf_counter() - started < 60:
                if log.exists() and log.stat().st_size > offset:
                    with open(log, encoding="utf-8", errors="replace") as f:
                        f.seek(offset)
                        if "Ready." in f.read():
                            ready_ms = (time.perf_counter() - started) * 1000
                            break
                time.sleep(0.01)
            if ready_ms is None:
                raise SystemExit("luiimu never logged Ready. (is another copy running?)")
            p = psutil.Process(proc.pid)
            time.sleep(5)                                   # let startup work settle
            cpu0, t0 = sum(p.cpu_times()[:2]), time.perf_counter()
            time.sleep(idle_s)
            cpu1, t1 = sum(p.cpu_times()[:2]), time.perf_counter()
            idle_pp = (cpu1 - cpu0) / (t1 - t0) / psutil.cpu_count() * 100
            out = {"exe": str(exe), "startup_ms": round(ready_ms, 1),
                   "idle_cpu_pp": round(idle_pp, 4),
                   "memory_mb": round(p.memory_info().rss / 1e6, 2),
                   "threads": p.num_threads(), "idle_s": idle_s,
                   "build_mb": round(folder_mb(exe.parent), 2),
                   "measured": time.strftime("%Y-%m-%d %H:%M:%S")}
        finally:
            proc.terminate()
            proc.wait(10)
    return out


def compare(baseline: dict, current: dict, previous: dict | None = None) -> list[str]:
    """Problems with `current`: over the total limits against the 2.8.2 baseline, or
    using more than half of what was left after `previous`."""
    problems = []
    for key, limit in LIMITS.items():
        used = current[key] - baseline[key]
        if used > limit:
            problems.append(f"{key}: +{used:.3g} over 2.8.2 (limit +{limit})")
        if previous is not None:
            left = limit - (previous[key] - baseline[key])
            step = current[key] - previous[key]
            if step > max(left, 0) / 2:
                problems.append(f"{key}: +{step:.3g} in this release (limit +{left / 2:.3g})")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("exe", type=Path)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--idle", type=float, default=600.0, help="seconds of idle CPU sampling")
    c = sub.add_parser("compare")
    c.add_argument("baseline", type=Path, help="2.8.2's measurement")
    c.add_argument("current", type=Path)
    c.add_argument("--previous", type=Path, help="the release before current")
    args = ap.parse_args(argv)
    if args.cmd == "measure":
        out = measure(args.exe, args.idle)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(json.dumps(out, indent=2))
        return 0
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))  # noqa: E731
    problems = compare(load(args.baseline), load(args.current),
                       load(args.previous) if args.previous else None)
    print("\n".join(problems) if problems else "Within the limits.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

"""The desktop ownership state machine (luiimu.desktop) with a fake Windows.

Includes the crash sweep: the scenario is run once to list every persistence and
Windows boundary it crosses, then again crashing at each one in turn, and each time
the next start must recover to a safe desktop.
"""
import json
import threading
from pathlib import Path

import pytest

from luiimu import desktop, faults
from luiimu.desktop import Desktop, Target
from luiimu.fakes import FakeWindows

pytestmark = pytest.mark.unit


@pytest.fixture
def files(tmp_path):
    out = {}
    for name in ("mine", "day", "night"):
        p = tmp_path / f"{name}.jpg"
        p.write_bytes(b"\xff\xd8 " + name.encode() * 50)
        out[name] = str(p)
    return out


def picture(path):
    return Target("picture", True, lambda source: path)


OWN = Target("own", False)


def run(d, *targets):
    for t in targets:
        d.request(t)
    assert d.wait_idle(10)
    return d.snapshot()


def make(tmp_path, files, wallpaper="mine"):
    w = FakeWindows()
    w.wallpaper = files[wallpaper] if wallpaper else ""
    return w, Desktop(w, tmp_path / "data")


def backups(tmp_path):
    return sorted(p.name for p in (tmp_path / "data").glob("wallpaper-before*"))


def test_apply_switch_and_restore(tmp_path, files):
    w, d = make(tmp_path, files)
    w.style["WallpaperStyle"] = "6"
    rec = run(d, picture(files["day"]))
    assert w.wallpaper == files["day"] and rec["state"] == "active"
    o = rec["original"]
    assert o["type"] == "picture" and o["path"] == files["mine"] and o["style"]["WallpaperStyle"] == "6"
    assert len(backups(tmp_path)) == 1
    w.style["WallpaperStyle"] = "10"
    run(d, picture(files["night"]))
    assert w.wallpaper == files["night"]
    rec = run(d, OWN)
    assert w.wallpaper == files["mine"] and rec["state"] == "inactive"
    assert w.style["WallpaperStyle"] == "6" and backups(tmp_path) == []


def test_solid_colour_needs_no_backup_and_comes_back(tmp_path, files):
    w, d = make(tmp_path, files, wallpaper=None)
    rec = run(d, picture(files["day"]))
    assert rec["original"] == {"type": "solid", "path": "", "style": w.style}
    assert backups(tmp_path) == []
    run(d, OWN)
    assert w.wallpaper == ""


def test_the_backup_is_used_when_the_original_was_deleted(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    (tmp_path / "mine.jpg").unlink()
    rec = run(d, OWN)
    assert w.wallpaper.endswith(".jpg") and "wallpaper-before" in w.wallpaper
    assert rec["state"] == "inactive"
    assert backups(tmp_path) == [Path(w.wallpaper).name]   # kept: it is on screen


def test_windows_own_copy_is_backed_up_when_the_original_is_gone(tmp_path, files):
    w, d = make(tmp_path, files)
    transcoded = tmp_path / "TranscodedWallpaper"
    transcoded.write_bytes(b"\x89PNG copy")
    w.transcoded = transcoded
    w.wallpaper = str(tmp_path / "deleted-long-ago.jpg")
    rec = run(d, picture(files["day"]))
    assert rec["original"]["backup"].endswith(".png")


def test_no_backup_means_no_change(tmp_path, files):
    w, d = make(tmp_path, files)
    w.wallpaper = str(tmp_path / "gone.jpg")         # unreadable, and no Windows copy
    events = []
    d.notify = events.append
    rec = run(d, picture(files["day"]))
    assert w.wallpaper == str(tmp_path / "gone.jpg") and rec["state"] == "inactive"
    assert events[-1]["event"] == "error" and "backup" in events[-1]["message"]


def test_a_record_that_cannot_be_saved_means_no_change(tmp_path, files, monkeypatch):
    w, d = make(tmp_path, files)

    def refuse(*a, **k):
        raise PermissionError("disk full")
    monkeypatch.setattr(desktop.os, "fsync", refuse)
    rec = run(d, picture(files["day"]))
    assert w.wallpaper == files["mine"] and rec["state"] == "inactive"


def test_a_corrupt_backup_is_not_used(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    (tmp_path / "mine.jpg").unlink()
    (tmp_path / "data" / backups(tmp_path)[0]).write_bytes(b"something else")
    rec = run(d, OWN)
    assert rec["state"] == "failed" and w.wallpaper == files["day"]
    assert rec["original"]["path"] == files["mine"]          # kept for another try


def test_turning_on_again_while_restoring_keeps_the_original(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    w.fail_set_wallpaper = True
    rec = run(d, OWN)
    assert rec["state"] == "failed"
    w.fail_set_wallpaper = False
    rec = run(d, picture(files["night"]))
    assert rec["state"] == "active" and rec["original"]["path"] == files["mine"]
    run(d, OWN)
    assert w.wallpaper == files["mine"]


def test_a_change_made_outside_luiimu_suspends_then_resume_captures_it(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    w.wallpaper = files["night"]                       # you, even with luiimu's picture
    rec = run(d, picture(files["day"]))
    assert rec["state"] == "suspended" and w.wallpaper == files["night"]
    d.resume()
    rec = run(d, picture(files["day"]))
    assert rec["state"] == "active" and rec["original"]["path"] == files["night"]


def test_reselecting_your_original_while_luiimu_is_up_suspends(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    w.wallpaper = files["mine"]                        # you put your own picture back
    rec = run(d, picture(files["night"]))
    assert rec["state"] == "suspended" and w.wallpaper == files["mine"]


def test_a_corrupt_record_stays_paused_after_a_restart(tmp_path, files):
    data = tmp_path / "data"
    data.mkdir()
    (data / "desktop.json").write_text("{ nope")
    w, d = make(tmp_path, files)
    assert run(d, picture(files["day"]))["error"] == "unreadable"
    d2 = Desktop(w, data)                              # next launch
    rec = run(d2, picture(files["day"]))
    assert rec["error"] == "unreadable" and w.wallpaper == files["mine"]
    d2.resume()
    rec = run(d2, picture(files["day"]))
    assert rec["state"] == "active" and rec["original"]["path"] == files["mine"]


def test_turning_the_feature_off_ends_a_suspension(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    w.wallpaper = files["night"]
    run(d, picture(files["day"]))
    rec = run(d, OWN)
    assert rec["state"] == "inactive" and w.wallpaper == files["night"]


def test_light_mode_with_dimming_on_does_not_end_a_suspension(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, Target("dim", True, lambda source: files["day"]))
    w.wallpaper = files["night"]
    run(d, Target("dim", True, lambda source: files["day"]))
    rec = run(d, Target("own", True))                   # light mode, dimming still on
    assert rec["state"] == "suspended"


def test_dim_is_made_from_the_original(tmp_path, files):
    w, d = make(tmp_path, files)
    seen = []
    run(d, Target("dim", True, lambda source: seen.append(source) or files["night"]))
    assert seen == [files["mine"]] and w.wallpaper == files["night"]


def test_nothing_to_show_lets_go(tmp_path, files):
    w, d = make(tmp_path, files, wallpaper=None)
    rec = run(d, Target("dim", True, lambda source: ""))   # a solid colour can't be dimmed
    assert rec["state"] == "inactive" and w.wallpaper == ""


def test_superseded_requests_never_apply(tmp_path, files):
    w, d = make(tmp_path, files)
    w.set_wallpaper_delay = 0.2
    gate = threading.Event()
    slow_calls = []

    def slow_make(path):
        def inner(source):
            slow_calls.append(path)
            gate.wait(2)
            return path
        return inner
    d.request(Target("picture", True, slow_make(files["day"])))
    d.request(Target("picture", True, slow_make(files["night"])))
    d.request(OWN)
    gate.set()
    assert d.wait_idle(10)
    assert w.wallpaper == files["mine"]
    assert files["day"] not in w.set_wallpaper_calls


def test_rapid_toggles_end_where_the_last_one_says(tmp_path, files):
    w, d = make(tmp_path, files)
    w.set_wallpaper_delay = 0.01
    for i in range(20):
        d.request(picture(files["day"] if i % 2 else files["night"]))
        d.request(OWN)
    d.request(picture(files["day"]))
    assert d.wait_idle(10)
    rec = d.snapshot()
    assert w.wallpaper == files["day"] and rec["original"]["path"] == files["mine"]
    run(d, OWN)
    assert w.wallpaper == files["mine"]


def test_a_restore_after_a_restart_uses_the_saved_record(tmp_path, files):
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    d2 = Desktop(w, tmp_path / "data")                 # a new run
    run(d2, OWN)
    assert w.wallpaper == files["mine"]


def test_a_failed_restore_is_retried(tmp_path, files, monkeypatch):
    monkeypatch.setattr(desktop, "RETRY_DELAYS", (0.05, 0.05, 0.05))
    w, d = make(tmp_path, files)
    run(d, picture(files["day"]))
    w.fail_set_wallpaper = True
    run(d, OWN)
    w.fail_set_wallpaper = False
    assert desktop.wait_until(lambda: w.wallpaper == files["mine"], 3)


def test_migrating_2_8_2_when_your_picture_was_back_already(tmp_path, files):
    w = FakeWindows()
    w.wallpaper = files["mine"]
    rec = desktop.migrate_from_settings(tmp_path / "data", w,
                                        {"path": files["mine"], "style": {}, "copy": ""},
                                        True, lambda p: False)
    assert rec["state"] == "suspended"
    assert desktop.migrate_from_settings(tmp_path / "data", w, {"path": "x"}, True,
                                         lambda p: True) is None     # only once


# ---------------------------------------------------------------- crash sweep

def _scenario_targets(files):
    """Turn switching on, switch mode, turn it off, one step at a time."""
    return [picture(files["day"]), picture(files["night"]), OWN]


def _record_points(tmp_path, files):
    seen = []
    faults.install(seen.append)
    try:
        w, d = make(tmp_path / "probe", files)
        for t in _scenario_targets(files):
            run(d, t)
    finally:
        faults.install(None)
    return seen


@pytest.fixture(scope="module")
def boundary_count(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("probe")
    files = {}
    for name in ("mine", "day", "night"):
        p = tmp / f"{name}.jpg"
        p.write_bytes(b"\xff\xd8 " + name.encode())
        files[name] = str(p)
    seen = _record_points(tmp, files)
    assert {"before:desktop.json", "after:desktop.json", "before:backup", "after:backup",
            "before:set_wallpaper", "after:set_wallpaper", "before:write_style",
            "after:write_style"} <= set(seen)
    assert set(seen) <= set(faults.POINTS)
    return len(seen)


def idle_or_dead(d) -> bool:
    """True once the worker is idle; False as soon as it has died."""
    done = threading.Event()
    d._jobs.put(("barrier", done))
    while not done.wait(0.005):
        if not d._thread.is_alive():
            return False
    return True


@pytest.mark.parametrize("final", ["off", "on"])
def test_crash_at_every_boundary_recovers(tmp_path, files, boundary_count, final):
    for crash_at in range(boundary_count):
        folder = tmp_path / f"run-{final}-{crash_at}"
        folder.mkdir()
        w = FakeWindows()
        w.wallpaper = files["mine"]
        calls = {"n": 0}

        def hook(name):
            if calls["n"] == crash_at:
                calls["n"] += 1
                raise faults.SimulatedCrash(name)
            calls["n"] += 1
        faults.install(hook)
        try:
            d = Desktop(w, folder)
            for t in _scenario_targets(files):
                d.request(t)
                if not idle_or_dead(d):              # the worker died at the crash point
                    break
            assert not d._thread.is_alive(), crash_at
        finally:
            faults.install(None)
        # Right after the crash: luiimu's picture is never up without a record of yours.
        if w.wallpaper != files["mine"]:
            rec = json.loads((folder / "desktop.json").read_text())
            assert rec["original"] and rec["original"]["path"] == files["mine"], (crash_at, rec)
        d2 = Desktop(w, folder)                     # the next start
        if final == "on":
            rec = run(d2, picture(files["night"]))
            assert w.wallpaper == files["night"] and rec["state"] == "active", crash_at
            assert rec["original"]["path"] == files["mine"], crash_at
        rec = run(d2, OWN)
        assert w.wallpaper == files["mine"], (crash_at, w.wallpaper, rec)
        assert rec["state"] == "inactive", (crash_at, rec)
        assert list(folder.glob("wallpaper-before*")) == [], crash_at

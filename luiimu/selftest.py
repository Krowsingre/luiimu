"""`luiimu.exe --self-test --report <file>`: checks a packaged build, and changes nothing.

It runs before logging and the single-instance check. Settings and data go to a
temporary folder, and Windows is replaced by luiimu.fakes, so it never changes the real
theme, wallpaper, startup entry or a running copy of luiimu.

The report is JSON: {"version", "ok", "expected_count", "checks": [{"name", "ok",
"detail"}]}. The build trusts it only if every check ran and passed, not because the
exit code was 0.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path


def _check_assets():
    from .core import resource
    names = ["icon.ico", "icon.png"] + [f"fonts/Echolume-{w}.ttf"
                                        for w in ("Light", "Regular", "Medium", "SemiBold")]
    missing = [n for n in names if not resource(n).is_file()]
    assert not missing, f"missing assets: {missing}"
    return f"{len(names)} files"


def _check_fonts():
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    from .core import resource
    if QApplication.instance() is None:
        _check_fonts.app = QApplication(["luiimu-selftest"])
    loaded = [QFontDatabase.addApplicationFont(str(f))
              for f in sorted(resource("fonts").glob("*.ttf"))]
    assert loaded and all(i >= 0 for i in loaded), f"font ids {loaded}"
    return f"{len(loaded)} fonts"


def _check_themes():
    from . import themes
    found = themes.catalog()
    assert found, f"no theme packs in {themes.folder()}"
    assert all(t.palette for t in found), "a theme has no palette"
    return ", ".join(t.slug for t in found)


def _check_wallpapers():
    from . import wallpapers
    found = wallpapers.catalog()
    assert found, f"no pictures in {wallpapers.folder()}"
    return f"{len(found)} entries"


def _check_settings(tmp: Path):
    from .core import Settings, backup_path, load_settings, save_settings
    path = tmp / "settings.json"
    s = Settings(light_at="06:45", dim_dark_wallpaper=30)
    save_settings(s, path)
    assert load_settings(path) == s, "round trip"
    path.write_text("broken", encoding="utf-8")
    assert load_settings(path) == s, "the last good copy was not used"
    assert backup_path(path).is_file()
    return "round trip and last good copy"


def _check_override_migration(tmp: Path):
    from .core import load_settings
    path = tmp / "old.json"
    path.write_text(json.dumps({"override": {"theme": "dark",
                                             "until": "2099-01-01T07:00+00:00"}}))
    ov = load_settings(path).override
    assert ov == {"theme": "dark", "until_utc": "2099-01-01T07:00:00Z"}, ov
    return "2.8.2 override migrated"


def _check_desktop(tmp: Path):
    from .desktop import Desktop, Target
    from .fakes import FakeWindows
    w = FakeWindows()
    mine, day = tmp / "mine.jpg", tmp / "day.jpg"
    mine.write_bytes(b"\xff\xd8 mine")
    day.write_bytes(b"\xff\xd8 day")
    w.wallpaper = str(mine)
    d = Desktop(w, tmp / "desk")
    d.request(Target("picture", True, lambda src: str(day)))
    assert d.wait_idle(10) and w.wallpaper == str(day), w.wallpaper
    assert d.snapshot()["state"] == "active"
    d.request(Target("own", False))
    assert d.wait_idle(10) and w.wallpaper == str(mine), w.wallpaper
    assert d.snapshot()["state"] == "inactive"
    return "apply and restore"


def _check_theme_result():
    from .fakes import FakeWindows
    w = FakeWindows()
    w.fail_system = True
    r = w.set_theme("dark")
    assert not r.registry_ok and r.confirmed == "mixed", r
    return "mixed result detected"


def _check_updater():
    """The packaged exe can verify HTTPS (Windows' certificates) and read a release.
    Nothing goes over the network."""
    import ssl
    from . import updater
    ctx = ssl.create_default_context()
    if sys.platform == "win32":
        certs = ctx.cert_store_stats().get("x509_ca", 0)
        assert certs > 0, "no trusted certificates loaded"
    sha = "c" * 64
    release = {"tag_name": "v99.0.0", "assets": [
        {"name": "luiimu-setup-99.0.0.exe", "size": 1, "digest": "sha256:" + sha,
         "browser_download_url": "https://github.com/x/luiimu-setup-99.0.0.exe"}]}
    found = updater.check("1.0.0", lambda url: release, None)
    assert found is not None and found.sha256 == sha, found
    return "https ready, release parsed"


def _check_schedule():
    """Wall times become instants correctly, and on Windows the zone luiimu reads from
    Windows agrees with Python's for a year of instants (both are documented sources)."""
    from datetime import date, datetime, time, timedelta, timezone
    from . import schedule, windows
    ny = schedule.FixedZone("America/New_York")
    assert schedule.to_instant(ny, date(2026, 3, 8), time(2, 30)) == \
        datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc), "gap"
    assert schedule.to_instant(ny, date(2026, 11, 1), time(1, 30)) == \
        datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc), "repeated hour"
    zone = windows.local_zone()
    if zone is None:
        assert sys.platform != "win32", "Windows time zone unavailable"
        return "zoneinfo rules ok"
    start = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    python = schedule.LocalZone()
    bad = [t for t in (start + timedelta(hours=h) for h in range(0, 24 * 366, 7))
           if zone.offset(t) != python.offset(t)]
    assert not bad, f"Windows and Python disagree at {bad[:3]}"
    return f"zoneinfo rules ok; Windows zone {zone.key()[0]} matches"


def _check_places():
    """The bundled places list is readable and searchable (no network)."""
    from . import places
    found = places.search("tokyo")
    assert found and found[0].cc == "JP", found[:1]
    return f"{len(places.load())} places"


def _check_typing():
    """Keyboard Raw Input can be registered and removed (key times only; no key is
    read). Needs the QApplication made by the fonts check."""
    from PySide6.QtWidgets import QApplication
    from .activity import ActivityService
    if QApplication.instance() is None:
        _check_typing.app = QApplication(["luiimu-selftest"])
    a = ActivityService()
    assert a.subscribe("selftest"), "RegisterRawInputDevices failed"
    a.unsubscribe("selftest")
    assert not a.active and a._window is None
    return "registered and removed"


def _check_monitors():
    """IDesktopWallpaper answers (read-only): lists the screens and reads a picture."""
    from . import monitors
    if sys.platform != "win32":
        return "not Windows"
    found = monitors.Monitors().list()
    assert found, "no monitors listed"
    connected = [m for m in found if m.connected]
    assert connected, f"none connected of {len(found)}"
    monitors.MonitorBackend(connected[0].path).current_wallpaper()
    return f"{len(connected)} connected of {len(found)}"


CHECKS = (
    ("assets", lambda tmp: _check_assets()),
    ("fonts", lambda tmp: _check_fonts()),
    ("themes", lambda tmp: _check_themes()),
    ("wallpapers", lambda tmp: _check_wallpapers()),
    ("settings", _check_settings),
    ("override-migration", _check_override_migration),
    ("desktop-state-machine", _check_desktop),
    ("theme-result", lambda tmp: _check_theme_result()),
    ("updater", lambda tmp: _check_updater()),
    ("schedule", lambda tmp: _check_schedule()),
    ("places", lambda tmp: _check_places()),
    ("typing-detection", lambda tmp: _check_typing()),
    ("monitors", lambda tmp: _check_monitors()),
)


def _run_checks(tmp: Path, results: list) -> None:
    for name, check in CHECKS:
        folder = tmp / name
        folder.mkdir()
        try:
            detail = check(folder)
            results.append({"name": name, "ok": True, "detail": detail})
        except Exception as exc:                         # report every failure
            results.append({"name": name, "ok": False,
                            "detail": f"{type(exc).__name__}: {exc}",
                            "trace": traceback.format_exc(limit=5)})


def run(report: str | None) -> int:
    from .core import APP_VERSION
    results = []
    saved_env = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "APPDATA")}
    with tempfile.TemporaryDirectory(prefix="luiimu-selftest-",
                                     ignore_cleanup_errors=True) as tmp_name:
        tmp = Path(tmp_name)
        os.environ["LOCALAPPDATA"] = str(tmp / "appdata")     # nothing real is touched
        os.environ["APPDATA"] = str(tmp / "roaming")
        try:
            _run_checks(tmp, results)
        finally:
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    ok = len(results) == len(CHECKS) and all(r["ok"] for r in results)

    out = {"version": APP_VERSION, "ok": ok, "expected_count": len(CHECKS),
           "checks": results}
    text = json.dumps(out, indent=2)
    if report:
        Path(report).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")
    return 0 if ok else 1

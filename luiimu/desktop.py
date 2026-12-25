"""Desktop wallpaper ownership: what luiimu has replaced, and how to put it back.

Three sources, each authoritative for one thing:

- settings.json: what the user *wants* (the switcher, presets, dimming). The
  controller turns that into a Target and calls Desktop.request().
- desktop.json (this module): what luiimu *owns* and must put back: the user's
  original desktop, a verified backup of the picture, and the picture luiimu
  last applied.
- Windows: what is *actually showing*, read back before every decision.

Every step runs on one worker thread, so the UI never waits for Windows. Before
Windows is changed, the intended change is written to desktop.json, so a crash at any
point can be recovered at the next start (see the State table in the docs below).

States:
    inactive    luiimu owns nothing.
    capturing   taking the backup; Windows untouched by luiimu.
    applying    original and backup saved, the next picture recorded; Windows may
                or may not show it yet.
    active      luiimu's picture is up.
    suspended   the user changed the desktop outside luiimu; nothing is switched
                until resume() (or until the user turns the feature off).
    restoring   putting the original back.
    failed      a restore failed; the record is kept and retried.
    ("partial" is reserved for per-monitor restores.)
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import faults
from .core import log

STATES = ("inactive", "capturing", "applying", "active", "suspended", "restoring",
          "partial", "failed")
OWNING = ("applying", "active", "restoring", "failed", "partial")   # luiimu holds a backup
BACKUP_PREFIX = "wallpaper-before"
RECORD_NAME = "desktop.json"
RETRY_DELAYS = (5 * 60, 15 * 60, 60 * 60)          # restore retries, then hourly
SUSPENDED_KEEP_S = 7 * 24 * 3600                   # the old backup, after a user change


class PersistError(OSError):
    """desktop.json could not be written and read back."""


@dataclass(frozen=True)
class Target:
    """What the user wants on the desktop right now.

    kind: "own"      the user's own desktop (luiimu lets go)
          "leave"    don't touch it
          "picture"  luiimu shows make(source)
          "dim"      luiimu shows make(source), a dimmed copy of the original
    feature_on: a wallpaper feature (switching or dimming) is on. When the user turns
          every feature off, a suspension ends.
    make: called on the worker with the original picture's file (or None for a
          solid colour); returns the file to show, or '' / None for nothing.
    """
    kind: str
    feature_on: bool
    make: Callable[[str | None], str | None] | None = None


def empty_record() -> dict:
    return {"version": 1, "state": "inactive", "revision": 0, "original": None,
            "intended": None, "last_applied": None, "suspended_at": None,
            "failures": 0, "error": None}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Desktop:
    """Owns the desktop picture on behalf of the controller.

    backend: luiimu.windows or luiimu.fakes.FakeWindows (current_wallpaper,
    set_wallpaper, read_style, write_style, transcoded_wallpaper, same_path,
    image_suffix). notify(event: dict) is called on the worker after every job; the
    controller forwards it to the Qt thread.
    """

    def __init__(self, backend, folder: Path, notify: Callable[[dict], None] | None = None):
        self.w = backend
        self.folder = Path(folder)
        self.path = self.folder / RECORD_NAME
        self.notify = notify or (lambda event: None)
        self._lock = threading.Lock()
        self._latest = 0                 # newest revision requested
        self._done = 0                   # newest revision the worker has finished
        self._target: Target | None = None
        self._resume = False             # resume() was asked for; the next job handles it
        self._jobs: queue.Queue = queue.Queue()
        self._retry: threading.Timer | None = None
        self.unreadable = False
        self.rec = self._load()
        if self.unreadable:
            # Keep the pause on disk too, so a restart doesn't quietly resume switching
            # (and capture luiimu's own picture as yours).
            try:
                self._persist()
            except PersistError:
                log.exception("Could not save the paused desktop record")
        self._thread = threading.Thread(target=self._run, name="desktop", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ controller side

    def request(self, target: Target) -> int:
        """Make the desktop match `target` (in the background). Returns its revision."""
        with self._lock:
            self._latest += 1
            revision = self._latest
            self._target = target
        self._jobs.put(("reconcile", revision))
        return revision

    def resume(self) -> None:
        """Resume switching after the user changed the desktop: their current picture
        becomes the new original."""
        with self._lock:
            self._latest += 1
            revision = self._latest
            self._resume = True
        self._jobs.put(("reconcile", revision))

    def busy(self) -> bool:
        """True while a request is queued or running (a capture may be under way)."""
        with self._lock:
            return self._done < self._latest

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self.rec))

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """Tests and shutdown only: True when every queued job has finished."""
        done = threading.Event()
        self._jobs.put(("barrier", done))
        return done.wait(timeout)

    # ------------------------------------------------------------ persistence

    def _load(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return empty_record()
        except (OSError, ValueError) as exc:
            # Never guess: keep the file for a person to look at, and own nothing.
            self.unreadable = True
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            keep = self.path.with_name(f"{RECORD_NAME}.corrupt-{stamp}")
            try:
                self.path.replace(keep)
            except OSError:
                pass
            log.error("desktop.json unreadable (%s); kept as %s. luiimu won't change the "
                      "wallpaper until it is turned off and on again.", exc, keep.name)
            rec = empty_record()
            rec["state"] = "suspended"
            rec["error"] = "unreadable"
            return rec
        rec = empty_record()
        if isinstance(raw, dict):
            rec.update({k: raw[k] for k in rec if k in raw})
        if rec["state"] not in STATES:
            rec["state"] = "failed" if rec.get("original") else "inactive"
        return rec

    def _persist(self, **changes) -> None:
        """Write the record atomically and read it back. Raises PersistError."""
        new = dict(self.rec)
        new.update(changes)
        text = json.dumps(new, indent=2)
        tmp = self.path.with_suffix(".tmp")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            faults.point("before:desktop.json")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            faults.point("after:desktop.json")
            if json.loads(self.path.read_text(encoding="utf-8")) != json.loads(text):
                raise PersistError("desktop.json read back differently")
        except PersistError:
            raise
        except OSError as exc:
            raise PersistError(f"could not save desktop.json: {exc}") from exc
        with self._lock:
            self.rec = new

    # ------------------------------------------------------------ worker

    def _run(self):
        while True:
            kind, arg = self._jobs.get()
            if kind == "barrier":
                arg.set()
                continue
            event = {"event": "idle"}
            try:
                with self._lock:
                    current = arg >= self._latest
                    target = self._target
                if not current:
                    continue                     # a newer request is queued behind this
                if target is not None:
                    event = self._reconcile(arg, target)
            except faults.SimulatedCrash:
                # Tests: the "process" died here. Stop the worker like a real crash.
                log.info("Simulated crash in the desktop worker")
                return
            except Exception as exc:              # never take the app down
                log.exception("Desktop job failed")
                event = {"event": "error", "message": str(exc)}
            with self._lock:
                self._done = max(self._done, arg)
            event.setdefault("revision", arg)
            event["state"] = self.rec["state"]
            event["record"] = self.snapshot()
            try:
                self.notify(event)
            except Exception:
                log.exception("Desktop notify failed")

    def _stale(self, revision: int) -> bool:
        with self._lock:
            return revision < self._latest

    def _observed(self) -> str:
        return self.w.current_wallpaper()

    def _matches(self, observed: str, record: dict | None) -> bool:
        """Is `observed` exactly the picture in `record` (set or as Windows reported it)?"""
        if not record:
            return False
        return any(self.w.same_path(observed, p) for p in (record.get("set"),
                                                            record.get("reported"))
                   if p is not None)

    def _is_original(self, observed: str) -> bool:
        o = self.rec.get("original")
        if not o:
            return False
        if o["type"] == "solid":
            return observed == ""
        backup = self._backup_path()
        return self.w.same_path(observed, o.get("path", "")) or \
            (backup is not None and self.w.same_path(observed, str(backup)))

    def _backup_path(self) -> Path | None:
        o = self.rec.get("original") or {}
        name = o.get("backup")
        return self.folder / name if name else None

    def _source(self) -> str | None:
        """The original picture's file, for dimming: the original if it is still there,
        else the verified backup. None for a solid colour."""
        o = self.rec.get("original") or {}
        if o.get("type") != "picture":
            return None
        path = o.get("path", "")
        transcoded = self.w.transcoded_wallpaper()
        if path and Path(path).is_file() and not (transcoded and
                                                  self.w.same_path(path, str(transcoded))):
            return path
        backup = self._backup_path()
        return str(backup) if backup is not None and backup.is_file() else None

    # ------------------------------------------------------------ recovery

    def _recover(self) -> None:
        """Finish or undo whatever an interrupted run left behind."""
        st = self.rec["state"]
        if st == "capturing":
            log.info("Desktop: discarding an unfinished capture")
            self._drop_original("inactive")
        elif st == "applying":
            observed = self._observed()
            intended = self.rec.get("intended")
            if intended and self._matches(observed, {"set": intended}):
                self._persist(state="active", intended=None,
                              last_applied={"set": intended, "reported": observed})
            elif self._matches(observed, self.rec.get("last_applied")):
                # Interrupted before the next picture went up: the previous one is showing.
                self._persist(state="active", intended=None)
            elif self.rec.get("last_applied") is None and self._is_original(observed):
                # Interrupted before luiimu's first picture went up.
                self._persist(state="active", intended=None, last_applied=None)
            else:
                log.info("Desktop: %s is showing, neither luiimu's nor yours; you changed it",
                         observed or "(solid colour)")
                self._user_changed()

    def _user_changed(self) -> dict:
        target = self._target
        if target is not None and not target.feature_on:
            self._drop_original("inactive")
            return {"event": "kept-yours"}
        self._persist(state="suspended", intended=None, suspended_at=_now())
        return {"event": "suspended"}

    def _drop_original(self, state: str) -> None:
        """Forget the original and its backup (not while it is the wallpaper)."""
        self._persist(state=state, original=None, intended=None, last_applied=None,
                      suspended_at=None, failures=0, error=None)
        self._cleanup()

    def _cleanup(self) -> None:
        """Delete backups the record no longer names, except the one on screen."""
        keep = self._backup_path()
        try:
            shown = self._observed()
        except OSError:
            return                               # unsure what is showing: keep everything
        for f in self.folder.glob(BACKUP_PREFIX + "*"):
            if keep is not None and f.name == keep.name:
                continue
            if shown and self.w.same_path(shown, str(f)):
                continue
            try:
                f.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------ reconcile

    def _reconcile(self, revision: int, t: Target) -> dict:
        self._cancel_retry()
        with self._lock:
            resume, self._resume = self._resume, False
        if resume and (self.rec["state"] == "suspended" or self.rec.get("error") == "unreadable"):
            log.info("Desktop: resuming; your current wallpaper becomes the one to put back")
            self._drop_original("inactive")
        if self.rec.get("error") == "unreadable":
            if t.feature_on:
                return {"event": "unreadable"}
            self._drop_original("inactive")      # turned off: start clean next time
            return {"event": "idle"}
        self._recover()
        st = self.rec["state"]
        if st == "suspended":
            if not t.feature_on:
                self._drop_original("inactive")
                return {"event": "idle"}
            self._expire_suspended()
            return {"event": "suspended"}
        if t.kind == "leave":
            return {"event": "idle"}
        if t.kind == "own":
            if st in OWNING:
                return self._restore(revision)
            if st == "inactive":
                self._cleanup()
            return {"event": "idle"}
        return self._apply(revision, t)

    def _expire_suspended(self) -> None:
        at = self.rec.get("suspended_at")
        if not at or not self.rec.get("original"):
            return
        try:
            since = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError:
            return
        if (datetime.now(timezone.utc) - since).total_seconds() > SUSPENDED_KEEP_S:
            self._persist(original=None)
            self._cleanup()

    def _apply(self, revision: int, t: Target) -> dict:
        st = self.rec["state"]
        observed = self._observed()
        if st in ("active",) and self.rec.get("last_applied") and \
                not self._matches(observed, self.rec["last_applied"]):
            # Any other picture is your choice, even your original: pause, don't overwrite.
            log.info("Desktop: you changed the wallpaper to %s; switching paused",
                     observed or "(solid colour)")
            return self._user_changed()
        if st in ("restoring", "failed"):
            # Turned back on before the restore finished: keep the original we hold.
            # Capturing now would record luiimu's own picture as yours.
            self._persist(state="active", failures=0, error=None)
        elif st == "inactive":
            if self._stale(revision):
                return {"event": "superseded"}
            event = self._capture()
            if event is not None:
                return event
        path = t.make(self._source()) if t.make else None
        if not path:
            if self.rec["state"] == "capturing" or (self.rec["state"] == "active" and
                                                    self.rec.get("last_applied") is None):
                # Nothing to show and nothing of ours on screen: let go again.
                self._drop_original("inactive")
            return {"event": "nothing"}
        if self._matches(observed, {"set": path}):
            if not self.rec.get("last_applied"):
                self._persist(state="active", last_applied={"set": path, "reported": observed})
            return {"event": "applied"}
        if self._stale(revision):
            return {"event": "superseded"}
        self._persist(state="applying", intended=path)
        try:
            faults.point("before:set_wallpaper")
            self.w.set_wallpaper(path)
            faults.point("after:set_wallpaper")
            reported = self._observed()
        except OSError as exc:
            log.warning("Could not set the wallpaper %s: %s", path, exc)
            self._recover()
            return {"event": "error", "message": f"Could not set the wallpaper: {exc}"}
        self._persist(state="active", intended=None,
                      last_applied={"set": path, "reported": reported})
        self._cleanup()
        return {"event": "applied"}

    def _capture(self) -> dict | None:
        """Remember the desktop before luiimu first replaces it. None on success, or an
        error event (the desktop is left unchanged)."""
        try:
            self._persist(state="capturing", original=None, intended=None, last_applied=None,
                          failures=0, error=None, suspended_at=None)
            observed = self._observed()
            style = self.w.read_style()
            if not observed:
                original = {"type": "solid", "path": "", "style": style}
            else:
                original = self._backup(observed, style)
            self._persist(original=original)
            if original["type"] == "picture":
                backup = self._backup_path()
                if backup is None or _sha256(backup) != original["sha256"]:
                    raise PersistError("the backup no longer matches")
            return None
        except (OSError, ValueError) as exc:
            log.warning("Could not back up the wallpaper (%s); leaving the desktop alone", exc)
            try:
                self._drop_original("inactive")
            except OSError:
                log.exception("Could not reset desktop.json either")
            return {"event": "error",
                    "message": "luiimu couldn't save a backup of your wallpaper, so it left "
                               "it alone."}

    def _backup(self, observed: str, style: dict) -> dict:
        src = Path(observed)
        transcoded = self.w.transcoded_wallpaper()
        if not src.is_file() or (transcoded and self.w.same_path(observed, str(transcoded))):
            if transcoded and Path(transcoded).is_file():
                src = Path(transcoded)
            else:
                raise OSError(f"{observed} is not readable, so it can't be backed up")
        faults.point("before:backup")
        data = src.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = self.folder / f"{BACKUP_PREFIX}-{stamp}{self.w.image_suffix(data)}"
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(backup, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        faults.point("after:backup")
        if backup.stat().st_size != len(data) or _sha256(backup) != digest:
            raise OSError("the backup copy doesn't match the original")
        log.info("Remembered wallpaper %s (style %s, backup %s)", observed, style, backup.name)
        return {"type": "picture", "path": observed, "style": style, "backup": backup.name,
                "sha256": digest, "size": len(data)}

    def _restore(self, revision: int) -> dict:
        o = self.rec.get("original")
        if not o:
            self._drop_original("inactive")
            return {"event": "idle"}
        self._persist(state="restoring")
        observed = self._observed()
        last = self.rec.get("last_applied")
        if last and not self._matches(observed, last) and not self._is_original(observed):
            log.info("Desktop changed to %s while luiimu's picture was up; keeping it",
                     observed or "(solid colour)")
            self._drop_original("inactive")
            return {"event": "kept-yours"}
        if o["type"] == "solid":
            target = ""
        else:
            path = o.get("path", "")
            transcoded = self.w.transcoded_wallpaper()
            backup = self._backup_path()
            if path and Path(path).is_file() and not (transcoded and
                                                      self.w.same_path(path, str(transcoded))):
                target = path
            elif backup is not None and backup.is_file() and _sha256(backup) == o.get("sha256"):
                target = str(backup)
            else:
                return self._restore_failed("your previous wallpaper and its backup are gone")
        if self._stale(revision):
            return {"event": "superseded"}
        try:
            faults.point("before:write_style")
            self.w.write_style(o.get("style") or {})
            faults.point("after:write_style")
            if not self._is_original(observed) or not self.w.same_path(observed, target):
                faults.point("before:set_wallpaper")
                self.w.set_wallpaper(target)
                faults.point("after:set_wallpaper")
            shown = self._observed()
        except OSError as exc:
            return self._restore_failed(str(exc))
        if not (self.w.same_path(shown, target) or (target == "" and shown == "")):
            return self._restore_failed(f"Windows shows {shown or '(solid colour)'}")
        self._drop_original("inactive")
        log.info("Desktop restored to %s", target or "(solid colour)")
        return {"event": "restored"}

    def _restore_failed(self, why: str) -> dict:
        failures = int(self.rec.get("failures") or 0) + 1
        self._persist(state="failed", failures=failures, error=why)
        delay = RETRY_DELAYS[min(failures - 1, len(RETRY_DELAYS) - 1)]
        log.warning("Restoring the wallpaper failed (%s); retrying in %d min", why, delay // 60)
        self._schedule_retry(delay)
        return {"event": "restore-failed", "message": why, "first": failures == 1}

    def _schedule_retry(self, delay: float) -> None:
        self._cancel_retry()
        with self._lock:
            revision = self._latest
        timer = threading.Timer(delay, lambda: self._jobs.put(("reconcile", revision)))
        timer.daemon = True
        self._retry = timer
        timer.start()

    def _cancel_retry(self) -> None:
        if self._retry is not None:
            self._retry.cancel()
            self._retry = None


def migrate_from_settings(folder: Path, backend, before: dict | None, active: bool,
                          is_ours: Callable[[str], bool]) -> dict | None:
    """Turn 2.8.2's settings (wallpaper_before + wallpaper_active) into a desktop.json
    record, once, when there is no desktop.json yet. Returns the record or None."""
    folder = Path(folder)
    if (folder / RECORD_NAME).exists() or not active or not before:
        return None
    rec = empty_record()
    path = before.get("path", "")
    copy = before.get("copy", "")
    if not path:
        original = {"type": "solid", "path": "", "style": before.get("style") or {}}
    else:
        original = {"type": "picture", "path": path, "style": before.get("style") or {},
                    "backup": None, "sha256": None, "size": None}
        if copy and Path(copy).is_file() and Path(copy).parent.resolve() == folder.resolve():
            original.update(backup=Path(copy).name, sha256=_sha256(Path(copy)),
                            size=Path(copy).stat().st_size)
    try:
        observed = backend.current_wallpaper()
    except OSError:
        observed = ""
    rec["original"] = original
    if observed and is_ours(observed):
        rec["state"] = "active"
        rec["last_applied"] = {"set": observed, "reported": observed}
    else:
        rec["state"] = "suspended"               # not luiimu's picture: yours wins
        rec["suspended_at"] = _now()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / (RECORD_NAME + ".tmp")
    tmp.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    os.replace(tmp, folder / RECORD_NAME)
    log.info("Moved 2.8.2's wallpaper memory into desktop.json (%s)", rec["state"])
    return rec


def wait_until(predicate, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()

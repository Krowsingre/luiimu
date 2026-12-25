"""The controller: one heartbeat, one decision function, one place that switches."""
from __future__ import annotations

import getpass
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import (QEvent, QObject, Qt, QtMsgType, QTimer, QUrl, Signal,
                            qInstallMessageHandler)
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon, QMenu

from . import activity, desktop, imaging, monitors, themes, updater, wallpapers, windows
from .schedule import Schedule
from .core import (APP_VERSION, DARK, GLASS_COLORS, LIGHT, RoomLight, data_dir, decide,
                   load_settings, log, make_override, resource, save_settings,
                   set_schedule, setup_logging, wallpaper_for)
from .ui import FlowWidget, load_fonts, tray_icon

HEARTBEAT_MS = 2000          # cheap: one registry read and some date maths
TYPING_QUIET_S = 3            # wait while typing: this long without a key press releases
TYPING_CAP_S = 120            # and typing alone never holds a switch longer than this
SWITCH_RETRY_S = (5, 15, 60, 300)       # a failed theme write, then every 5 minutes
BROADCAST_RETRY_MS = (1000, 5000, 30000)  # registry written, but the announcement failed
WALLPAPER_NOTICE = ("luiimu will replace your desktop picture and put yours back when you "
                    "turn this off.\n\nIf your desktop is a slideshow or Windows Spotlight, "
                    "luiimu may put back a still picture instead.")
SPAN_NOTICE = ("Different pictures on each screen need the Fill position instead of Span. "
               "Your Span setting comes back when you turn per-screen pictures off.")
SCREENS_SETTLE_MS = 2000     # wait this long after a screen is plugged in or out
ESCAPE_WINDOW_MS = 450       # second Escape within this exits
INSTANCE_NAME = f"luiimu-{getpass.getuser()}"
UPDATE_NOTE_MS = 4000       # "up to date" / "couldn't check" shows this long


class EscapeKeys(QObject):
    """Escape once hides to the tray (or cancels Settings); twice quickly exits.

    A single press has to wait out the double-press window, otherwise the
    window would vanish and could not receive the second press.
    """

    def __init__(self, on_single, on_double):
        super().__init__()
        self.on_single, self.on_double = on_single, on_double
        self.timer = QTimer(self, singleShot=True, interval=ESCAPE_WINDOW_MS)
        self.timer.timeout.connect(self.on_single)

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.KeyPress or event.key() != Qt.Key.Key_Escape:
            return False
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return False                        # let Escape close a menu or file dialog
        if event.isAutoRepeat():
            return True
        if self.timer.isActive():
            self.timer.stop()
            self.on_double()
        else:
            self.timer.start()
        return True


class Luiimu(QObject):
    desktop_event = Signal(object)
    monitor_event = Signal(object)          # (device path, event) from a screen's worker         # from the desktop worker, delivered on the Qt thread
    update_event = Signal(object)          # from the update worker, likewise

    def __init__(self, app: QApplication, start_hidden: bool, log_dir, services=None,
                 confirm=None, updates=None):
        """services: luiimu.windows (the default) or a stand-in such as
        luiimu.fakes.FakeWindows. confirm(text) -> bool asks before luiimu first
        replaces the desktop picture. updates: luiimu.updater or luiimu.fakes.FakeUpdates."""
        super().__init__()
        self.app, self.log_dir = app, log_dir
        self.w = services or windows
        self.activity = getattr(self.w, "keyboard_activity", activity.service)()
        # The schedule reads the time zone from Windows itself, so a zone change is
        # picked up without a restart.
        set_schedule(Schedule(getattr(self.w, "local_zone", lambda: None)()))
        self.updates = updates or updater
        self.confirm = confirm or self._ask
        self.s = load_settings()
        # requested: what the schedule or you want. applied: the last request Windows
        # confirmed. A failed switch is retried; it is never counted as done.
        self.applied: str | None = None
        self.failed: str | None = None     # request that failed, waiting to retry
        self.failures = 0
        self.retry_at = 0.0                # time.monotonic() of the next retry
        self.warned_for: str | None = None
        self.broadcast_tries = 0
        self.shown: tuple | None = None    # last state drawn, to avoid needless repaints
        self.last_beat = datetime.now(timezone.utc)
        self.force_next = False            # a click switches even during full screen
        self.held: str | None = None       # theme waiting for a hold to end
        self.held_for = ""                 # "full screen" or "typing"
        # Wait while typing: the time typing alone has held the current request.
        self.typing_theme: str | None = None
        self.typing_held_s = 0.0
        self.last_beat_mono = time.monotonic()
        self.power = self.w.power_status()
        self.sensor = self.w.LightSensor()
        self.room = RoomLight(self.s.light_dark_below_lux, self.s.light_light_above_lux,
                              self.s.light_wait_seconds)
        self.animations = self.w.animations_enabled()
        self.desktop_state = "inactive"
        self.desktop_event.connect(self._on_desktop_event)
        self.desktop = self._start_desktop()
        # Per-screen pictures: one desktop worker per screen, made when first needed.
        self.monitors = getattr(self.w, "monitors", None) or monitors.Monitors()
        self.monitor_desktops: dict[str, desktop.Desktop] = {}
        self.monitor_states: dict[str, str] = {}
        self.monitor_event.connect(self._on_monitor_event)
        self._waiting_for = None          # "main" or "screens": a hand-over in progress
        self._span_declined = False
        self._screens_timer = QTimer(self, singleShot=True, interval=SCREENS_SETTLE_MS)
        self._screens_timer.timeout.connect(self._screens_changed)
        app.screenAdded.connect(lambda *_: self._screens_timer.start())
        app.screenRemoved.connect(lambda *_: self._screens_timer.start())

        self._sync_startup_entry()

        self.widget = FlowWidget(self.s.widget_collapsed, self.s.widget_pinned)
        self.widget.set_glass_color(self.s.glass_color)
        self.widget.sun_preview = self._sun_preview
        self.widget.region_code = getattr(self.w, "region_code", lambda: "")()
        self.widget.set_values(self._widget_values())
        self._load_themes()
        self._update_motion()
        self.widget.mode_chosen.connect(self.choose)
        self.widget.settings_requested.connect(self.open_settings)
        self.widget.hide_requested.connect(lambda: self.set_widget_visible(False))
        self.widget.layout_changed.connect(self._remember_layout)
        self.widget.settings_saved.connect(self._settings_saved)
        self.widget.color_chosen.connect(self.set_glass_color)
        self.widget.theme_chosen.connect(self.set_theme_pack)
        self.widget.themes_requested.connect(self._load_themes)
        self.widget.wallpaper_resume_requested.connect(self.resume_wallpaper)
        self.widget.update_requested.connect(self.update_clicked)

        self.tray = QSystemTrayIcon(tray_icon(self.w.current_theme() != LIGHT), app)
        self.tray.activated.connect(self._tray_clicked)
        # QSystemTrayIcon owns the native-style menu and its focus/lifetime.
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._populate_tray_menu)
        self.tray.setContextMenu(self.menu)
        self.tray.show()

        self.escape = EscapeKeys(self._escape_once, self.quit)
        app.installEventFilter(self.escape)

        self.beat = QTimer(self, interval=HEARTBEAT_MS)
        self.beat.timeout.connect(self.heartbeat)
        self.beat.start()
        self._update_typing()
        self.widget.set_screens(self._screen_labels(self._connected_screens()))
        self._sync_wallpaper(None)         # finish anything an earlier run left undone
        self.heartbeat()
        self._start_updates()

        self.widget.place(self.s.widget_x, self.s.widget_y)
        if self.s.widget_visible and not start_hidden:
            self.set_widget_visible(True)
        log.info("Ready. light=%s dark=%s windows=%s", self.s.light_at, self.s.dark_at,
                 self.w.current_theme())

    # ------------------------------------------------------------ the loop

    def heartbeat(self):
        now = datetime.now(timezone.utc)
        gap = (now - self.last_beat).total_seconds()
        resumed = gap > 30 or gap < -5
        if resumed:
            log.info("Clock jumped %.0f s (sleep, resume or time change); re-evaluating", gap)
        self.last_beat = now
        mono = time.monotonic()
        beat_s, self.last_beat_mono = min(mono - self.last_beat_mono, 5.0), mono

        d = decide(now, self.s)
        if d.override_expired:
            log.info("Manual %s ended at %s; back to the schedule",
                     self.s.override["theme"], self.s.override["until_utc"])
            self.s.override = None
            self._save()
        self._check_power()
        theme, why = self._effective(d)
        if theme != self.applied:
            # Only act when what we *want* changes. If someone flips the theme in
            # Windows Settings, luiimu leaves it alone until the next transition.
            if self.failed != theme:
                self.failed, self.failures = None, 0     # a new request starts afresh
            if (self.failed == theme and not self.force_next and
                    time.monotonic() < self.retry_at):
                pass                                     # waiting to retry
            elif (self.s.hold_fullscreen and not self.force_next and self.applied is not None
                    and self.w.fullscreen_busy()):
                if self.held != theme:
                    log.info("Holding the switch to %s while a full-screen app runs", theme)
                self.held, self.held_for = theme, "full screen"
            elif self._typing_holds(theme, resumed, beat_s):
                if self.held != theme or self.held_for != "typing":
                    log.info("Holding the switch to %s until typing stops", theme)
                self.held, self.held_for = theme, "typing"
            else:
                log.info("Want %s (%s)", theme, why or ("schedule" if d.auto else "manual"))
                self.held = None
                self.typing_theme, self.typing_held_s = None, 0.0
                self._switch(theme)
        else:
            self.held = None
            self.failed = None
            self.typing_theme, self.typing_held_s = None, 0.0
        self.force_next = False
        self._show(d, theme, why)

    def _typing_holds(self, theme: str, resumed: bool, beat_s: float) -> bool:
        """Wait while typing: hold an automatic switch until TYPING_QUIET_S without a key
        press, for at most TYPING_CAP_S counted only while typing alone holds it. A
        manual choice, a Settings save and waking from sleep never wait."""
        if not self.s.wait_typing or self.force_next or resumed or self.applied is None:
            return False
        if self.typing_theme != theme:            # a new request: a fresh allowance
            self.typing_theme, self.typing_held_s = theme, 0.0
        if not self.activity.typed_within(TYPING_QUIET_S):
            return False
        if self.held == theme and self.held_for == "typing":
            self.typing_held_s += beat_s
        if self.typing_held_s >= TYPING_CAP_S:
            log.info("Typing has held the switch to %s for %d s; switching", theme,
                     TYPING_CAP_S)
            return False
        return True

    def _update_typing(self):
        """Count key presses only while the setting is on."""
        if self.s.wait_typing:
            if not self.activity.subscribe(self):
                log.warning("Wait while typing isn't available on this PC")
        else:
            self.activity.unsubscribe(self)

    def _effective(self, d) -> tuple[str, str | None]:
        """The theme to show now, and why when it is not the plain schedule or choice.

        A hand-picked Light or Dark always wins. In Auto, room light replaces the clock
        (while the sensor answers), and battery saver can force dark.
        """
        if not d.auto:
            return d.theme, None
        theme, why = d.theme, None
        if self.s.follow_light and self.sensor.available:
            room = self.room.update(self.sensor.lux(), time.monotonic())
            if room is not None:
                theme, why = room, "room light"
        if self.s.dark_in_battery_saver and self.power.saver:
            theme, why = DARK, "battery saver"
        return theme, why

    def _check_power(self):
        power = self.w.power_status()
        if power != self.power:
            log.info("Power: %s", power)
            self.power = power
            self._update_motion()

    def _update_motion(self):
        on_battery = self.s.pause_glass_on_battery and self.power.on_battery
        self.widget.set_motion(self.s.glass_motion and self.animations and not on_battery)

    def _switch(self, theme: str):
        try:
            result = self.w.set_theme(theme, self.s.switch_method)
        except Exception as exc:                # a bug, not a Windows refusal
            log.exception("Switch to %s failed", theme)
            result = windows.SwitchResult(theme, None, None, False, False, str(exc))
        if not result.registry_ok:
            self._switch_failed(theme, result)
            return
        self.applied, self.failed, self.failures, self.warned_for = theme, None, 0, None
        if not result.broadcast_ok:
            self.broadcast_tries = 0
            self._retry_broadcast()
        # Wallpaper follows only a theme Windows confirmed; it runs in the background,
        # so it never slows the switch itself.
        if result.confirmed == theme:
            self._sync_wallpaper(theme)

    def _switch_failed(self, theme: str, result):
        delay = SWITCH_RETRY_S[min(self.failures, len(SWITCH_RETRY_S) - 1)]
        self.failed, self.failures = theme, self.failures + 1
        # Windows may now be half switched, so the last confirmed theme no longer
        # describes it: if the request goes back to that theme, write it again.
        self.applied = None
        self.retry_at = time.monotonic() + delay
        log.warning("Switch to %s failed (%s; Windows shows %s); retrying in %d s",
                    theme, result.error, result.confirmed, delay)
        if self.warned_for != theme:             # one warning per request, not per retry
            self.warned_for = theme
            self.tray.showMessage("luiimu", f"Could not switch to {theme} mode. luiimu will "
                                  "keep trying.", QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _retry_broadcast(self):
        """The registry changed but running apps weren't told: tell them again, without
        writing the registry."""
        if self.broadcast_tries >= len(BROADCAST_RETRY_MS):
            log.warning("Theme announcement still failing; apps update when they next look")
            return
        delay = BROADCAST_RETRY_MS[self.broadcast_tries]
        self.broadcast_tries += 1

        def again():
            if not self.w.broadcast():
                self._retry_broadcast()
        QTimer.singleShot(delay, again)

    # ------------------------------------------------------------ wallpaper

    def _start_desktop(self) -> desktop.Desktop:
        folder = data_dir()
        try:
            desktop.migrate_from_settings(folder, self.w, self.s.wallpaper_before,
                                          self.s.wallpaper_active, self._was_ours_in_2_8)
        except OSError:
            log.exception("Could not move 2.8.2's wallpaper memory; it stays in settings")
        return desktop.Desktop(self.w, folder, notify=self.desktop_event.emit)

    def _was_ours_in_2_8(self, path: str) -> bool:
        """2.8.2's idea of luiimu's pictures (the presets, installed copies and the dimmed
        copy), used only to migrate its settings once. Ownership is otherwise decided by
        the exact picture luiimu last applied."""
        if not path:
            return False
        presets = (self.s.light_wallpaper, self.s.dark_wallpaper)
        return any(p and not wallpapers.is_builtin(p) and self.w.same_path(path, p)
                   for p in presets) or \
            wallpapers.is_installed_copy(path, data_dir()) or \
            imaging.is_dimmed_copy(path, data_dir())

    def _sync_wallpaper(self, theme: str | None):
        """Ask the desktop workers to match what the settings want for `theme`.
        None (Windows mixed or unknown) leaves the desktop as it is, but still lets
        the workers finish anything an interrupted run left behind.

        One screen, or the same pictures everywhere: the whole-desktop worker, as
        before. Different pictures per screen: one worker per screen. Only one side
        owns the desktop at a time; the other gives it back first."""
        connected = self._connected_screens()
        if self._per_screen(connected):
            # Busy covers a capture or a picture still queued: wait for the hand-back,
            # or both workers could write the desktop.
            if self.desktop.busy() or self.desktop.snapshot()["state"] in desktop.OWNING:
                self._waiting_for = "main"
                self.desktop.request(desktop.Target("own", False))
                return
            if not self._span_ok():
                self._sync_whole_desktop(theme)
                return
            self._waiting_for = None
            for m in connected:
                self._sync_screen(m.path, theme)
            return
        # A screen that is unplugged keeps its record until it comes back.
        here = {m.path for m in connected}
        busy = [d for path, d in self.monitor_desktops.items()
                if path in here and (d.busy() or d.snapshot()["state"] != "inactive")]
        if busy:
            self._waiting_for = "screens"
            for d in busy:
                d.request(desktop.Target("own", False))
            return
        self._waiting_for = None
        self._restore_span()
        self._sync_whole_desktop(theme)

    # ------------------------------------------------------------ per screen

    def _connected_screens(self) -> list:
        """Connected screens, left to right, with workers for any that have a record."""
        screens = sorted((m for m in self.monitors.list() if m.connected),
                         key=lambda m: (m.left, m.top))
        for m in screens:
            if m.path not in self.monitor_desktops and \
                    monitors.records_folder(data_dir(), m.path).is_dir():
                self._screen_desktop(m.path)
        return screens

    def _per_screen(self, connected: list) -> bool:
        s = self.s
        return (s.wallpaper_switch and not s.theme and len(connected) >= 2 and
                not self._span_declined and
                any(m.path in s.monitor_wallpapers for m in connected))

    def _screen_desktop(self, path: str) -> desktop.Desktop:
        d = self.monitor_desktops.get(path)
        if d is None:
            folder = monitors.records_folder(data_dir(), path)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "monitor.txt").write_text(path, encoding="utf-8")
            d = desktop.Desktop(self.monitors.backend(path), folder,
                                notify=lambda event, p=path: self.monitor_event.emit((p, event)))
            self.monitor_desktops[path] = d
        return d

    def _sync_screen(self, path: str, theme: str | None):
        s = self.s
        if theme not in (LIGHT, DARK):
            self._screen_desktop(path).request(desktop.Target("leave", True))
            return
        own = s.monitor_wallpapers.get(path, {})
        ref = own.get(theme) or (s.light_wallpaper if theme == LIGHT else s.dark_wallpaper)
        if not ref:
            self._screen_desktop(path).request(desktop.Target("leave", True))
            return
        folder = data_dir()
        self._screen_desktop(path).request(desktop.Target(
            "picture", True, lambda source, r=ref: wallpapers.resolve(r, folder)))

    def _span_ok(self) -> bool:
        """Different pictures can't Span: offer Fill once, and remember Span."""
        if self.s.span_restore or self.monitors.position() != monitors.DWPOS_SPAN:
            return True
        if not self.confirm(SPAN_NOTICE):
            log.info("Per-screen pictures cancelled: the desktop stays on Span")
            self._span_declined = True
            return False
        try:
            self.monitors.set_position(monitors.DWPOS_FILL)
        except OSError:
            log.exception("Could not change Span to Fill")
            self._span_declined = True
            return False
        self.s.span_restore = True
        self._save()
        return True

    def _restore_span(self):
        if not self.s.span_restore:
            return
        try:
            if self.monitors.position() == monitors.DWPOS_FILL:   # unless you changed it
                self.monitors.set_position(monitors.DWPOS_SPAN)
        except OSError:
            log.exception("Could not put Span back")
            return
        self.s.span_restore = False
        self._save()

    def _on_monitor_event(self, item):
        path, event = item
        self.monitor_states[path] = event.get("state")
        self.widget.set_wallpaper_paused(self._wallpaper_paused())
        if event.get("event") == "error":
            log.warning("Screen %s: %s", path, event.get("message"))
        here = {m.path for m in self.monitors.list() if m.connected}
        if self._waiting_for == "screens" and all(
                not d.busy() and d.snapshot()["state"] == "inactive"
                for p, d in self.monitor_desktops.items() if p in here):
            self._resync_wallpaper()

    def _wallpaper_paused(self) -> bool:
        return self.desktop_state == "suspended" or \
            any(st == "suspended" for st in self.monitor_states.values())

    def _resync_wallpaper(self):
        current = self.w.current_theme()
        self._sync_wallpaper(current if current in (LIGHT, DARK) else None)

    def _screens_changed(self):
        connected = self._connected_screens()
        log.info("Screens: %d connected", len(connected))
        self.widget.set_screens(self._screen_labels(connected))
        self._resync_wallpaper()

    @staticmethod
    def _screen_labels(connected: list) -> list[tuple[str, str]]:
        return [(m.path, f"screen {i + 1}") for i, m in enumerate(connected)]

    def _sync_whole_desktop(self, theme: str | None):
        s = self.s
        feature_on = s.wallpaper_switch or s.dim_dark_wallpaper > 0
        if theme not in (LIGHT, DARK):
            self.desktop.request(desktop.Target("leave", feature_on))
            return
        kind, arg = wallpaper_for(s, theme)
        folder = data_dir()
        if kind == "picture":
            value = arg
            make = lambda source: wallpapers.resolve(value, folder)  # noqa: E731
        elif kind == "dim":
            percent = arg

            def make(source):
                if not source:
                    log.info("Your desktop is a solid colour; nothing to dim")
                    return ""
                return imaging.dimmed_copy(source, percent, folder)
        else:
            make = None
        self.desktop.request(desktop.Target(kind, feature_on, make))

    def _on_desktop_event(self, event: dict):
        """A desktop job finished (on the Qt thread)."""
        state, rec, kind = event.get("state"), event.get("record") or {}, event.get("event")
        was = self.desktop_state
        self.desktop_state = state
        self.widget.set_wallpaper_paused(self._wallpaper_paused())
        if self._waiting_for == "main" and state not in desktop.OWNING and \
                not self.desktop.busy():
            QTimer.singleShot(0, self._resync_wallpaper)
        # Mirror into 2.8.2's keys, so going back to 2.8.2 still finds your wallpaper.
        original = rec.get("original")
        active = state in desktop.OWNING
        before = None
        if original:
            backup = original.get("backup")
            before = {"path": original.get("path", ""), "style": original.get("style") or {},
                      "copy": str(data_dir() / backup) if backup else ""}
        if (self.s.wallpaper_active, self.s.wallpaper_before) != (active, before):
            self.s.wallpaper_active, self.s.wallpaper_before = active, before
            self._save()
        message = None
        if kind == "error":
            message = event.get("message") or "luiimu couldn't change the wallpaper."
        elif kind == "restore-failed" and event.get("first"):
            message = ("luiimu couldn't put your wallpaper back yet (" +
                       event.get("message", "") + "). It will keep trying.")
        elif kind == "suspended" and was != "suspended":
            message = ("Wallpaper switching paused: your wallpaper was changed outside "
                       "luiimu. Resume it from the tray or the theme panel.")
        elif kind == "unreadable" and was != "suspended":
            message = ("luiimu's wallpaper record was damaged, so it won't change your "
                       "wallpaper. Turn wallpaper switching off and on to start again.")
        if message:
            self.tray.showMessage("luiimu", message, QSystemTrayIcon.MessageIcon.Warning, 6000)

    def resume_wallpaper(self):
        log.info("Resume wallpaper switching")
        self.desktop.resume()
        for path, d in self.monitor_desktops.items():
            if self.monitor_states.get(path) == "suspended":
                d.resume()
        current = self.w.current_theme()
        self._sync_wallpaper(current if current in (LIGHT, DARK) else None)

    def _ask(self, text: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Information, "luiimu", text)
        go = box.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is go

    def _may_take_desktop(self) -> bool:
        """The note before luiimu first replaces the desktop picture. True to go ahead."""
        if self.s.wallpaper_notice_seen:
            return True
        if not self.confirm(WALLPAPER_NOTICE):
            log.info("Wallpaper switching cancelled at the first-use note")
            return False
        self.s.wallpaper_notice_seen = True
        return True

    # ------------------------------------------------------------ display

    def _show(self, d, theme: str | None = None, why: str | None = None):
        if theme is None:
            theme, why = self._effective(d)
        actual = self.w.current_theme()
        current = {LIGHT: "light", DARK: "dark", "mixed": "mixed"}.get(actual, "unknown")
        then = "light" if d.next_theme == LIGHT else "dark"
        when, when_short = d.next_text, d.next_short
        if self.failed:
            mode = "auto" if d.auto else d.theme
            info = {
                "selected": mode,
                "status": f"couldn't switch to {self.failed} · retrying",
                "mini_top": f"{mode} mode",
                "mini_bottom": "retrying",
            }
        elif self.held:
            info = {
                "selected": "auto" if d.auto else d.theme,
                "status": f"{self.held} after {self.held_for}",
                "mini_top": ("auto" if d.auto else d.theme) + " mode",
                "mini_bottom": f"{self.held} after {self.held_for}",
            }
        elif d.auto and why == "room light":
            info = {"selected": "auto", "status": "auto mode: following room light",
                    "mini_top": "auto mode", "mini_bottom": "room light"}
        elif d.auto and why == "battery saver":
            info = {"selected": "auto", "status": "auto mode: dark for battery saver",
                    "mini_top": "auto mode", "mini_bottom": "battery saver"}
        elif d.auto:
            info = {
                "selected": "auto",
                "status": f"auto mode: {then} {when}" if when else f"auto mode: {d.theme}",
                "mini_top": "auto mode",
                "mini_bottom": f"{then} {when_short}" if when else d.theme,
            }
        else:
            info = {
                "selected": d.theme,
                "status": f"{d.theme} mode: auto {when}" if when else
                f"{d.theme} mode: until you choose auto",
                "mini_top": f"{d.theme} mode",
                "mini_bottom": f"auto {when_short}" if when else "until you choose auto",
            }
        state = (actual, tuple(sorted(info.items())))
        if state != self.shown:
            night = actual != LIGHT
            if self.shown is None or self.shown[0] != actual:
                self.tray.setIcon(tray_icon(night))
            self.shown = state
            self.widget.show_state(night, info)
            self.tray.setToolTip(f"luiimu · {current} · {info['status']}")

    # ------------------------------------------------------------ user intents

    def choose(self, mode: str):
        log.info("User chose %s (Windows is %s)", mode, self.w.current_theme())
        if mode == "auto":
            self.s.override = None
        else:
            self.s.override = make_override(datetime.now(timezone.utc), self.s, mode)
        self._save()
        self.applied = None      # apply now, even if it matches the last decision
        self.force_next = True   # and even during full screen: you asked for it
        self.heartbeat()

    def open_settings(self):
        if not self.widget.isVisible():
            self.set_widget_visible(True)
        self.widget.begin_settings(self._widget_values())

    def _widget_values(self) -> dict:
        s = self.s
        return {"light_at": s.light_at, "dark_at": s.dark_at, "startup": s.start_with_windows,
                "wallpaper_switch": s.wallpaper_switch,
                "light_wallpaper": s.light_wallpaper, "dark_wallpaper": s.dark_wallpaper,
                "dim": s.dim_dark_wallpaper,
                "light_sensor": self.sensor.available, "follow_light": s.follow_light,
                "update_on_launch": s.update_on_launch,
                "alt_enabled": s.alt_enabled, "alt_days": list(s.alt_days),
                "alt_light_at": s.alt_light_at, "alt_dark_at": s.alt_dark_at,
                "sun_enabled": s.sun_enabled, "sun_place_id": s.sun_place_id,
                "sun_place_label": s.sun_place_label, "sun_lat": s.sun_lat,
                "sun_lon": s.sun_lon, "sun_light_offset_min": s.sun_light_offset_min,
                "sun_dark_offset_min": s.sun_dark_offset_min,
                "wait_typing": s.wait_typing, "typing_available": self.activity.available,
                "monitor_wallpapers": {k: dict(v) for k, v in s.monitor_wallpapers.items()}}

    def _sun_preview(self, lat: float, lon: float, light_offset: int, dark_offset: int) -> str:
        """Today's adjusted times for the Settings panel, before anything is saved."""
        from dataclasses import replace
        from .core import schedule
        from .schedule import Plan
        s = replace(self.s, sun_enabled=True, sun_lat=lat, sun_lon=lon, alt_enabled=False,
                    sun_light_offset_min=light_offset, sun_dark_offset_min=dark_offset)
        try:
            return schedule().today_text(Plan.from_settings(s), datetime.now(timezone.utc))
        except (ValueError, OverflowError):
            log.exception("Sun preview failed")
            return ""

    def _settings_saved(self, v: dict):
        light_at, dark_at, startup = v["light_at"], v["dark_at"], v["startup"]
        log.info("Settings saved: light=%s dark=%s start_with_windows=%s wallpaper=%s (%s / %s) "
                 "dim=%s%% follow_light=%s", light_at, dark_at, startup, v["wallpaper_switch"],
                 v["light_wallpaper"] or "-", v["dark_wallpaper"] or "-", v["dim"],
                 v["follow_light"])
        taking = (v["wallpaper_switch"] and not self.s.wallpaper_switch) or \
            (v["dim"] > 0 and self.s.dim_dark_wallpaper == 0)
        if taking and not self._may_take_desktop():
            v = dict(v, wallpaper_switch=self.s.wallpaper_switch, dim=self.s.dim_dark_wallpaper)
        self.s.light_at, self.s.dark_at = light_at, dark_at
        if v.get("wait_typing", self.s.wait_typing) != self.s.wait_typing:
            self.s.wait_typing = v["wait_typing"]
            log.info("Wait until I stop typing = %s", self.s.wait_typing)
            self._update_typing()
        if "sun_enabled" in v:
            for key in ("sun_place_id", "sun_place_label", "sun_lat", "sun_lon",
                        "sun_light_offset_min", "sun_dark_offset_min"):
                if key in v:
                    setattr(self.s, key, v[key])
            self.s.sun_enabled = v["sun_enabled"] and self.s.sun_lat is not None
            log.info("Sunrise and sunset: %s at %s (%s, %s) offsets %+d/%+d min",
                     self.s.sun_enabled, self.s.sun_place_label or "-", self.s.sun_lat,
                     self.s.sun_lon, self.s.sun_light_offset_min, self.s.sun_dark_offset_min)
        if "alt_enabled" in v:
            self.s.alt_enabled, self.s.alt_days = v["alt_enabled"], list(v["alt_days"])
            self.s.alt_light_at, self.s.alt_dark_at = v["alt_light_at"], v["alt_dark_at"]
            log.info("Different times on some days: %s %s light=%s dark=%s",
                     self.s.alt_enabled, self.s.alt_days, self.s.alt_light_at,
                     self.s.alt_dark_at)
        self.s.light_wallpaper, self.s.dark_wallpaper = v["light_wallpaper"], v["dark_wallpaper"]
        self.s.wallpaper_switch = v["wallpaper_switch"]    # the switch below applies it
        if "monitor_wallpapers" in v and v["monitor_wallpapers"] != self.s.monitor_wallpapers:
            self.s.monitor_wallpapers = {k: dict(e) for k, e in v["monitor_wallpapers"].items()}
            log.info("Per-screen pictures for %d screen(s)", len(self.s.monitor_wallpapers))
        self.s.dim_dark_wallpaper = v["dim"]
        if v["follow_light"] != self.s.follow_light:
            self.s.follow_light = v["follow_light"]
            self.room.theme = None                         # decide afresh from the next reading
        if v.get("update_on_launch", self.s.update_on_launch) != self.s.update_on_launch:
            self.s.update_on_launch = v["update_on_launch"]
            log.info("Update on launch = %s", self.s.update_on_launch)
        if self.s.override:
            self.s.override = make_override(datetime.now(timezone.utc), self.s, self.s.override["theme"])
        if startup != self.s.start_with_windows:
            try:
                self.w.set_start_with_windows(startup)
                self.s.start_with_windows = startup
            except OSError as exc:
                log.exception("Start with Windows change failed")
                QMessageBox.warning(None, "luiimu", f"Could not change start with Windows:\n{exc}")
        self._save()
        self.widget.set_values(self._widget_values())
        self.applied = None
        self.force_next = True
        self.heartbeat()

    # ------------------------------------------------------------ updates

    def _start_updates(self):
        """At launch: forget a saved update that is already installed, then check (and
        install) if update on launch is on. With it off, nothing touches the network
        until you press "check for updates"; a saved update still shows "update now"."""
        self.update_event.connect(self._on_update_event)
        self.update_busy = False
        self.update_state = "idle"
        self.update_thread: threading.Thread | None = None
        self._update_note = QTimer(self, singleShot=True, interval=UPDATE_NOTE_MS)
        self._update_note.timeout.connect(self._update_note_over)
        saved = self.updates.Update.from_dict(self.s.update_available) \
            if self.s.update_available else None
        if self.s.update_available and (saved is None or not self.updates.is_newer(saved.version)):
            log.info("Saved update %s is installed or invalid; forgetting it",
                     (self.s.update_available or {}).get("version"))
            self.s.update_available = None
            self._save()
        if self.s.update_attempted and not self.updates.is_newer(self.s.update_attempted):
            self.s.update_attempted = ""           # that install worked
            self._save()
        self._set_update_state("available" if self.s.update_available else "idle")
        if self.s.update_on_launch:
            self._run_update_job(self._job_check, auto=True)

    def pending_update(self):
        if not self.s.update_available:
            return None
        return self.updates.Update.from_dict(self.s.update_available)

    def update_clicked(self):
        """The Settings button: "check for updates", or "update now" once one is found."""
        if self.update_busy:
            return
        if self.update_state == "available" and self.pending_update() is not None:
            self.install_update()
        else:
            self._run_update_job(self._job_check, auto=False)

    def install_update(self):
        if self.update_busy:
            return
        if not self.updates.can_install():
            # Running from source: there is no installed copy to replace.
            QDesktopServices.openUrl(QUrl(self.updates.RELEASES_PAGE))
            return
        self._run_update_job(self._job_install, auto=False)

    def _run_update_job(self, job, auto: bool):
        self.update_busy = True
        self._update_note.stop()
        self._set_update_state("checking" if job == self._job_check else "downloading")
        saved = self.pending_update()
        self.update_thread = threading.Thread(target=job, args=(auto, saved),
                                              name="luiimu-update", daemon=True)
        self.update_thread.start()

    # These two run on the worker thread and only report back through update_event.

    def _job_check(self, auto: bool, saved):
        try:
            found = self.updates.check()
            self.update_event.emit({"kind": "checked", "update": found, "auto": auto})
        except Exception as exc:              # noqa: BLE001 (any failure: couldn't check)
            self.update_event.emit({"kind": "error", "what": "check", "error": str(exc),
                                    "auto": auto})

    def _job_install(self, auto: bool, saved):
        try:
            try:
                latest = self.updates.check() or saved
            except Exception as exc:          # offline now: the one found earlier will do
                log.warning("Update re-check failed (%s); using the saved update", exc)
                latest = saved
            if latest is None:
                self.update_event.emit({"kind": "checked", "update": None, "auto": auto})
                return
            self.update_event.emit({"kind": "found", "update": latest})
            path = self.updates.download(
                latest, progress=lambda f: self.update_event.emit({"kind": "progress",
                                                                   "fraction": f}))
            self.update_event.emit({"kind": "downloaded", "update": latest, "path": path})
        except Exception as exc:              # noqa: BLE001
            self.update_event.emit({"kind": "error", "what": "download", "error": str(exc),
                                    "auto": auto})

    def _on_update_event(self, e: dict):
        kind = e["kind"]
        if kind == "progress":
            self._set_update_state("downloading", e["fraction"])
            return
        if kind == "found":
            self._remember_update(e["update"])
            return
        if kind == "error":
            self.update_busy = False
            log.warning("Update %s failed: %s", e["what"], e["error"])
            if self.pending_update() is not None:
                self._set_update_state("available")
            else:
                self._set_update_state("idle" if e["auto"] else "failed")
                if not e["auto"]:
                    self._update_note.start()
            return
        if kind == "checked":
            self.update_busy = False
            found = e["update"]
            if found is None:
                if self.s.update_available:
                    self.s.update_available = None
                    self._save()
                self._set_update_state("idle" if e["auto"] else "current")
                if not e["auto"]:
                    self._update_note.start()
                return
            self._remember_update(found)
            self._set_update_state("available")
            if e["auto"] and self.s.update_on_launch:
                if found.version == self.s.update_attempted:
                    log.info("Update %s was tried before and didn't install; waiting for "
                             "update now", found.version)
                elif self.updates.can_install():
                    self.install_update()
            return
        if kind == "downloaded":
            self.update_busy = False
            self._begin_install(e["update"], e["path"])

    def _remember_update(self, found):
        data = found.as_dict()
        if self.s.update_available != data:
            self.s.update_available = data
            self._save()

    def _begin_install(self, found, path):
        self.s.update_attempted = found.version
        self._save()
        self._set_update_state("installing")
        try:
            self.updates.install(path)
        except OSError as exc:
            log.exception("Could not start the installer")
            self._set_update_state("available")
            QMessageBox.warning(None, "luiimu", f"Could not start the update:\n{exc}")
            return
        log.info("Quitting so the installer can update luiimu to %s", found.version)
        self.quit()

    def _update_note_over(self):
        if self.update_state in ("current", "failed"):
            self._set_update_state("available" if self.pending_update() else "idle")

    def _set_update_state(self, state: str, fraction: float = 0.0):
        self.update_state = state
        pending = self.pending_update()
        self.widget.set_update_state(state, pending.version if pending else "", fraction)

    def set_widget_visible(self, visible: bool):
        if visible:
            self.widget.show()
            self.widget.raise_()
            self.widget.activateWindow()
        else:
            if self.widget.settings_open:
                self.widget.close_settings(immediate=True)
            self.widget.hide()
        if self.s.widget_visible != visible:
            self.s.widget_visible = visible
            self._save()

    def _escape_once(self):
        if self.widget.settings_open:
            self.widget.close_settings()
        else:
            log.info("Escape: hiding to tray")
            self.set_widget_visible(False)

    def _tray_clicked(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.set_widget_visible(not self.widget.isVisible())

    def _populate_tray_menu(self):
        """Populate actions before showing the platform-sized tray context menu."""
        d = decide(datetime.now(timezone.utc), self.s)
        selected = 'auto' if d.auto else d.theme
        self.menu.clear()
        for mode, label in ((LIGHT, 'Light mode'), ('auto', 'Auto mode'), (DARK, 'Dark mode')):
            action = self.menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(selected == mode)
            action.triggered.connect(lambda checked=False, value=mode: self.choose(value))
        self.menu.addSeparator()
        widget_menu = self.menu.addMenu('Widget')
        visibility = widget_menu.addAction('Hide widget' if self.widget.isVisible() else 'Show widget')
        visibility.triggered.connect(lambda checked=False: self.set_widget_visible(not self.widget.isVisible()))
        collapsed = widget_menu.addAction('Mini mode')
        collapsed.setCheckable(True)
        collapsed.setChecked(self.widget.collapsed)
        collapsed.triggered.connect(lambda checked=False: self.widget.toggle_collapsed())
        pinned = widget_menu.addAction('Keep on top')
        pinned.setCheckable(True)
        pinned.setChecked(self.widget.pinned)
        pinned.triggered.connect(lambda checked=False: self.widget.toggle_pin())
        options = self.menu.addMenu('Options')
        for label, key in (('Glass animation', 'glass_motion'),
                           ('Wait for full-screen apps', 'hold_fullscreen'),
                           ('Pause glass on battery', 'pause_glass_on_battery'),
                           ('Dark mode in battery saver', 'dark_in_battery_saver')):
            item = options.addAction(label)
            item.setCheckable(True)
            item.setChecked(getattr(self.s, key))
            item.triggered.connect(lambda checked, k=key: self.set_option(k, checked))
        colours = self.menu.addMenu('Glass colour')
        colours.setEnabled(not self.s.theme)          # a theme sets its own colours
        for name in GLASS_COLORS:
            item = colours.addAction(name.capitalize())
            item.setCheckable(True)
            item.setChecked(self.s.glass_color == name)
            item.triggered.connect(lambda checked=False, n=name: self.set_glass_color(n))
        theme_menu = self.menu.addMenu('Theme')
        for slug, name in [("", "None")] + [(t.slug, t.name) for t in self._load_themes()]:
            item = theme_menu.addAction(name)
            item.setCheckable(True)
            item.setChecked(self.s.theme == slug)
            item.triggered.connect(lambda checked=False, v=slug: self.set_theme_pack(v))
        theme_menu.addSeparator()
        theme_menu.addAction('Open Themes folder', lambda: self._open_folder(themes.folder()))
        if self.desktop_state == "suspended":
            self.menu.addAction('Resume wallpaper switching', self.resume_wallpaper)
        self.menu.addAction('Open logs folder', lambda: self.w.open_folder(self.log_dir))
        self.menu.addAction('Settings...', self.open_settings)
        self.menu.addSeparator()
        pending = self.pending_update()
        label = f'Update now ({pending.version})' if self.update_state == "available" and \
            pending else 'Check for updates'
        updates = self.menu.addAction(label, self.update_clicked)
        updates.setEnabled(not self.update_busy)
        self.menu.addAction('Exit', self.quit)

    def _open_folder(self, path: Path):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.exception("Could not create %s", path)
        self.w.open_folder(path)

    def set_option(self, key: str, value: bool):
        log.info("Option %s = %s", key, value)
        setattr(self.s, key, value)
        self._save()
        self._update_motion()
        self.heartbeat()           # battery saver may change the theme at once

    # ------------------------------------------------------------ theme packs

    def _load_themes(self) -> list:
        """Re-read the Themes folder; keep the widget's list and look current."""
        found = themes.catalog()
        self.widget.theme_names = [(t.slug, t.name) for t in found]
        current = next((t for t in found if t.slug == self.s.theme), None)
        if self.s.theme and current is None:
            log.warning("Theme %s is no longer in %s; showing the glass colour", self.s.theme,
                        themes.folder())
        palette = current.palette if current else None
        if palette != self.widget.theme_palette or (current and current.slug != self.widget.theme):
            self.widget.set_theme(current.slug if current else "", palette)
        return found

    def set_theme_pack(self, slug: str):
        """Apply a theme: its look, and its light and dark wallpapers with switching on.
        "" removes it and puts back the wallpaper setup from before. Choosing a theme
        again re-equips its wallpapers, even if you changed them meanwhile."""
        found = {t.slug: t for t in self._load_themes()}
        theme = found.get(slug)
        if slug and theme is None:
            return
        s = self.s
        log.info("Theme %s (was %s)", slug or "none", s.theme or "none")
        if theme is not None and theme.wallpapers and not s.wallpaper_switch and \
                not self._may_take_desktop():
            return
        if theme is not None:
            if not s.theme:                       # remember your own setup once
                s.theme_saved_wallpapers = {"wallpaper_switch": s.wallpaper_switch,
                                            "light_wallpaper": s.light_wallpaper,
                                            "dark_wallpaper": s.dark_wallpaper}
            s.theme = theme.slug
            if theme.wallpapers:
                s.light_wallpaper = theme.ref(LIGHT) if LIGHT in theme.wallpapers else s.light_wallpaper
                s.dark_wallpaper = theme.ref(DARK) if DARK in theme.wallpapers else s.dark_wallpaper
                s.wallpaper_switch = True
        else:
            saved = s.theme_saved_wallpapers or {}
            s.theme = ""
            s.wallpaper_switch = bool(saved.get("wallpaper_switch", False))
            s.light_wallpaper = str(saved.get("light_wallpaper", ""))
            s.dark_wallpaper = str(saved.get("dark_wallpaper", ""))
            s.theme_saved_wallpapers = None
        self.widget.set_theme(s.theme, theme.palette if theme else None)
        self._save()
        self.widget.set_values(self._widget_values())
        if self.widget.settings_open and self.widget.panel == "colors":
            # The panel shows the theme's wallpapers straight away.
            self.widget.settings_wallpaper_switch = s.wallpaper_switch
            self.widget.settings_wallpapers = {LIGHT: s.light_wallpaper, DARK: s.dark_wallpaper}
            self.widget.update()
        current = self.w.current_theme()
        self._sync_wallpaper(current if current in (LIGHT, DARK) else None)

    def set_glass_color(self, name: str):
        log.info("Glass colour %s", name)
        self.s.glass_color = name
        self.widget.set_glass_color(name)
        self._save()

    # ------------------------------------------------------------ housekeeping

    def _remember_layout(self):
        self.s.widget_x, self.s.widget_y = self.widget.x(), self.widget.y()
        self.s.widget_collapsed, self.s.widget_pinned = self.widget.collapsed, self.widget.pinned
        self.shown = None    # repaint with the restored layout
        self._show(decide(datetime.now(timezone.utc), self.s))
        self._save()

    def _sync_startup_entry(self):
        """If the exe moved, the Run entry points at the old place; repair it."""
        if self.s.start_with_windows and not self.w.start_with_windows_registered():
            try:
                self.w.set_start_with_windows(True)
                log.info("Start with Windows entry repaired")
            except OSError:
                log.exception("Could not repair start with Windows entry")

    def _save(self) -> bool:
        """True if the settings reached the disk."""
        try:
            save_settings(self.s)
            return True
        except OSError:
            log.exception("Saving settings failed")
            return False

    def quit(self):
        # No waiting for the wallpaper: anything unfinished is recorded in desktop.json
        # and finished at the next start.
        log.info("Exit")
        self.activity.unsubscribe(self)
        self.tray.hide()
        self.app.quit()


# ---------------------------------------------------------------- entry point

def _already_running() -> bool:
    """Ask a running copy to show its widget. True if one answered."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(b"show")
    sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


_QT_LEVELS = {QtMsgType.QtDebugMsg: 10, QtMsgType.QtInfoMsg: 20, QtMsgType.QtWarningMsg: 30,
              QtMsgType.QtCriticalMsg: 40, QtMsgType.QtFatalMsg: 50}


def _qt_message(kind, context, message):
    """Qt's own warnings would go to a console the windowed exe does not have."""
    level = _QT_LEVELS.get(kind, 30)
    if level >= 30:
        log.log(level, "Qt: %s", message)


def main(argv: list[str]) -> int:
    if "--version" in argv:
        print(f"luiimu {APP_VERSION}")
        return 0
    if "--self-test" in argv:
        # Before logging and the single-instance check: it must never touch the real
        # settings, logs, desktop, theme or startup entry, nor a running copy.
        from . import selftest
        report = argv[argv.index("--report") + 1] if "--report" in argv and \
            argv.index("--report") + 1 < len(argv) else None
        return selftest.run(report)
    log_dir = setup_logging()

    # Scriptable switch for measurements: `luiimu.exe --switch dark`, no UI.
    if "--switch" in argv:
        i = argv.index("--switch")
        theme = argv[i + 1] if i + 1 < len(argv) else ""
        if theme not in (LIGHT, DARK):
            print("usage: luiimu --switch light|dark [--method name]")
            return 2
        method = load_settings().switch_method
        if "--method" in argv and argv.index("--method") + 1 < len(argv):
            method = argv[argv.index("--method") + 1]
        if method not in windows.METHODS:
            print("methods: " + ", ".join(windows.METHODS))
            return 2
        log.info("Command-line switch to %s via %s", theme, method)
        result = windows.set_theme(theme, method)
        return 0 if result.registry_ok else 1

    qInstallMessageHandler(_qt_message)
    app = QApplication(argv)
    app.setApplicationName("luiimu")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QIcon(str(resource("icon.ico"))))
    load_fonts()
    if _already_running():
        log.info("Second launch handed off to the running copy")
        return 0

    log.info("Start luiimu %s on %s", APP_VERSION, windows.describe_platform())
    controller = Luiimu(app, "--background" in argv, log_dir)

    server = QLocalServer()
    QLocalServer.removeServer(INSTANCE_NAME)
    server.listen(INSTANCE_NAME)

    def handoff():
        conn = server.nextPendingConnection()
        conn.readyRead.connect(lambda: controller.set_widget_visible(True))
    server.newConnection.connect(handoff)

    code = app.exec()
    log.info("Stopped (code %s)", code)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))

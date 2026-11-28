"""The controller: one heartbeat, one decision function, one place that switches."""
from __future__ import annotations

import getpass
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QtMsgType, QTimer, qInstallMessageHandler
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon, QMenu

from . import imaging, themes, wallpapers, windows
from .core import (APP_VERSION, DARK, GLASS_COLORS, LIGHT, RoomLight, data_dir, decide,
                   format_clock, load_settings, log, make_override, resource, save_settings,
                   setup_logging, wallpaper_for)
from .ui import FlowWidget, load_fonts, tray_icon

HEARTBEAT_MS = 2000          # cheap: one registry read and some date maths
ESCAPE_WINDOW_MS = 450       # second Escape within this exits
INSTANCE_NAME = f"luiimu-{getpass.getuser()}"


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
    def __init__(self, app: QApplication, start_hidden: bool, log_dir):
        super().__init__()
        self.app, self.log_dir = app, log_dir
        self.s = load_settings()
        self.acted_on: str | None = None   # last theme the schedule/override asked for
        self.shown: tuple | None = None    # last state drawn, to avoid needless repaints
        self.last_beat = datetime.now()
        self.force_next = False            # a click switches even during full screen
        self.held: str | None = None       # theme waiting for full screen to end
        self.power = windows.power_status()
        self.sensor = windows.LightSensor()
        self.room = RoomLight(self.s.light_dark_below_lux, self.s.light_light_above_lux,
                              self.s.light_wait_seconds)
        self.animations = windows.animations_enabled()

        self._sync_startup_entry()

        self.widget = FlowWidget(self.s.widget_collapsed, self.s.widget_pinned)
        self.widget.set_glass_color(self.s.glass_color)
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

        self.tray = QSystemTrayIcon(tray_icon(windows.current_theme() != LIGHT), app)
        self.tray.activated.connect(self._tray_clicked)
        # QSystemTrayIcon owns the native-style menu and its focus/lifetime.
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._populate_tray_menu)
        self.tray.setContextMenu(self.menu)
        self.tray.show()
        self.scroll = None
        if windows.IS_WINDOWS:
            from .autoscroll import AutoScroll
            from .scroll_windows import SHORTCUTS, WindowsScroll

            if self.s.scroll_shortcut not in SHORTCUTS:
                self.s.scroll_shortcut = "Ctrl+Space"
            self.scroll = AutoScroll(app, self.s, WindowsScroll(), self._scroll_notice, self._save)

        self.escape = EscapeKeys(self._escape_once, self.quit)
        app.installEventFilter(self.escape)

        self.beat = QTimer(self, interval=HEARTBEAT_MS)
        self.beat.timeout.connect(self.heartbeat)
        self.beat.start()
        self.heartbeat()

        self.widget.place(self.s.widget_x, self.s.widget_y)
        if self.s.widget_visible and not start_hidden:
            self.set_widget_visible(True)
        log.info("Ready. light=%s dark=%s windows=%s", self.s.light_at, self.s.dark_at,
                 windows.current_theme())

    # ------------------------------------------------------------ the loop

    def heartbeat(self):
        now = datetime.now()
        gap = (now - self.last_beat).total_seconds()
        if gap > 30 or gap < -5:
            log.info("Clock jumped %.0f s (sleep, resume or time change); re-evaluating", gap)
        self.last_beat = now

        d = decide(now, self.s)
        if d.override_expired:
            log.info("Manual %s ended at %s; back to the schedule",
                     self.s.override["theme"], self.s.override["until"])
            self.s.override = None
            self._save()
        self._check_power()
        theme, why = self._effective(d)
        if theme != self.acted_on:
            # Only act when what we *want* changes. If someone flips the theme in
            # Windows Settings, luiimu leaves it alone until the next transition.
            if (self.s.hold_fullscreen and not self.force_next and self.acted_on is not None
                    and windows.fullscreen_busy()):
                if self.held != theme:
                    log.info("Holding the switch to %s while a full-screen app runs", theme)
                self.held = theme
            else:
                log.info("Want %s (%s)", theme, why or ("schedule" if d.auto else "manual"))
                self.held = None
                self._switch(theme)
                self.acted_on = theme
        else:
            self.held = None
        self.force_next = False
        self._show(d, theme, why)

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
        power = windows.power_status()
        if power != self.power:
            log.info("Power: %s", power)
            self.power = power
            self._update_motion()

    def _update_motion(self):
        on_battery = self.s.pause_glass_on_battery and self.power.on_battery
        self.widget.set_motion(self.s.glass_motion and self.animations and not on_battery)

    def _switch(self, theme: str):
        try:
            windows.set_theme(theme, self.s.switch_method)
        except OSError as exc:
            log.exception("Switch to %s failed", theme)
            self.tray.showMessage("luiimu", f"Could not change the theme: {exc}",
                                  QSystemTrayIcon.MessageIcon.Warning, 5000)
        # After the theme, and in the background, so it never slows the switch itself.
        self._sync_wallpaper(theme)

    # ------------------------------------------------------------ wallpaper

    def _is_ours(self, path: str) -> bool:
        """luiimu's own pictures: the per-mode presets and the dimmed copy."""
        if not path:
            return False
        presets = (self.s.light_wallpaper, self.s.dark_wallpaper)
        return any(p and not wallpapers.is_builtin(p) and windows.same_path(path, p)
                   for p in presets) or \
            wallpapers.is_installed_copy(path, data_dir()) or \
            imaging.is_dimmed_copy(path, data_dir())

    def _sync_wallpaper(self, theme: str):
        kind, arg = wallpaper_for(self.s, theme)
        if kind == "leave":
            return
        if kind == "own":
            if self.s.wallpaper_active:
                windows.restore_wallpaper(self.s.wallpaper_before, self._is_ours)
                self.s.wallpaper_active = False
                self._save()
            return
        if not self._borrow_desktop():
            return
        if kind == "picture":
            folder, value = data_dir(), arg

            def resolve_and_apply():
                path = wallpapers.resolve(value, folder)   # copies a built-in picture once
                if path:
                    windows.apply_wallpaper_now(path)
            windows.run_in_background(resolve_and_apply)
            return
        before = self.s.wallpaper_before
        original = before.get("path", "")
        source = original if original and not self._is_ours(original) and \
            Path(original).is_file() else before.get("copy", "")
        if not source:
            log.info("Your desktop is a solid colour; nothing to dim")
            return
        folder, percent = data_dir(), arg

        def dim_and_apply():
            path = imaging.dimmed_copy(source, percent, folder)
            if path:
                windows.apply_wallpaper_now(path)
        windows.run_in_background(dim_and_apply)

    def _borrow_desktop(self) -> bool:
        """Remember your desktop before luiimu first replaces it.

        If luiimu's own picture is somehow still showing (a restore was pending or
        failed), the earlier memory is reused instead of remembering luiimu's picture
        as yours.
        """
        if self.s.wallpaper_active:
            return True
        try:
            windows.wait_for_wallpaper(10)            # finish any pending apply / restore
            current = windows.current_wallpaper()
            before = self.s.wallpaper_before
            if before and not self._is_ours(before.get("path", "")) and self._is_ours(current):
                log.info("Desktop shows luiimu's %s; keeping the remembered %s", current,
                         before.get("path") or "(solid colour)")
            else:
                self.s.wallpaper_before = windows.capture_wallpaper(data_dir())
        except OSError:
            log.exception("Could not read the current wallpaper; not replacing it")
            self.tray.showMessage("luiimu", "Could not read the current wallpaper, so luiimu "
                                  "left it alone.", QSystemTrayIcon.MessageIcon.Warning, 5000)
            return False
        self.s.wallpaper_active = True
        self._save()
        return True

    # ------------------------------------------------------------ display

    def _show(self, d, theme: str | None = None, why: str | None = None):
        if theme is None:
            theme, why = self._effective(d)
        actual = windows.current_theme()
        current = {LIGHT: "light", DARK: "dark", "mixed": "mixed"}.get(actual, "unknown")
        nxt = format_clock(d.next_at).lower().replace(" ", "")
        then = "light" if d.next_theme == LIGHT else "dark"
        if self.held:
            info = {
                "selected": "auto" if d.auto else d.theme,
                "status": f"{self.held} after full screen",
                "mini_top": ("auto" if d.auto else d.theme) + " mode",
                "mini_bottom": f"{self.held} after full screen",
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
                "status": f"auto mode: {then} at {nxt}",
                "mini_top": "auto mode",
                "mini_bottom": f"{then} at {nxt}",
            }
        else:
            info = {
                "selected": d.theme,
                "status": f"{d.theme} mode: auto at {nxt}",
                "mini_top": f"{d.theme} mode",
                "mini_bottom": f"auto at {nxt}",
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
        log.info("User chose %s (Windows is %s)", mode, windows.current_theme())
        if mode == "auto":
            self.s.override = None
        else:
            self.s.override = make_override(datetime.now(), self.s, mode)
        self._save()
        self.acted_on = None     # apply now, even if it matches the last decision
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
                "light_sensor": self.sensor.available, "follow_light": s.follow_light}

    def _settings_saved(self, v: dict):
        light_at, dark_at, startup = v["light_at"], v["dark_at"], v["startup"]
        log.info("Settings saved: light=%s dark=%s start_with_windows=%s wallpaper=%s (%s / %s) "
                 "dim=%s%% follow_light=%s", light_at, dark_at, startup, v["wallpaper_switch"],
                 v["light_wallpaper"] or "-", v["dark_wallpaper"] or "-", v["dim"],
                 v["follow_light"])
        self.s.light_at, self.s.dark_at = light_at, dark_at
        self.s.light_wallpaper, self.s.dark_wallpaper = v["light_wallpaper"], v["dark_wallpaper"]
        self.s.wallpaper_switch = v["wallpaper_switch"]    # the switch below applies it
        self.s.dim_dark_wallpaper = v["dim"]
        if v["follow_light"] != self.s.follow_light:
            self.s.follow_light = v["follow_light"]
            self.room.theme = None                         # decide afresh from the next reading
        if self.s.override:
            self.s.override = make_override(datetime.now(), self.s, self.s.override["theme"])
        if startup != self.s.start_with_windows:
            try:
                windows.set_start_with_windows(startup)
                self.s.start_with_windows = startup
            except OSError as exc:
                log.exception("Start with Windows change failed")
                QMessageBox.warning(None, "luiimu", f"Could not change start with Windows:\n{exc}")
        self._save()
        self.widget.set_values(self._widget_values())
        self.acted_on = None
        self.force_next = True
        self.heartbeat()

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
        d = decide(datetime.now(), self.s)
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
        if self.scroll is not None:
            scroll_menu = self.menu.addMenu('Auto-scroll')
            if self.scroll.running:
                scroll_menu.addAction('Stop', self.scroll.stop)
            elif self.s.scroll_enabled:
                scroll_menu.addAction('Start', self.scroll.choose_target)
            scroll_menu.addAction('Auto-scroll settings...', self.scroll.open_settings)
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
        self.menu.addAction('Open logs folder', lambda: windows.open_folder(self.log_dir))
        self.menu.addAction('Settings...', self.open_settings)
        self.menu.addSeparator()
        self.menu.addAction('Exit', self.quit)

    def _scroll_notice(self, message: str):
        self.tray.showMessage("Luiimu auto-scroll", message)

    def _open_folder(self, path: Path):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.exception("Could not create %s", path)
        windows.open_folder(path)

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
        self._sync_wallpaper(windows.current_theme())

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
        self._show(decide(datetime.now(), self.s))
        self._save()

    def _sync_startup_entry(self):
        """If the exe moved, the Run entry points at the old place; repair it."""
        if self.s.start_with_windows and not windows.start_with_windows_registered():
            try:
                windows.set_start_with_windows(True)
                log.info("Start with Windows entry repaired")
            except OSError:
                log.exception("Could not repair start with Windows entry")

    def _save(self):
        try:
            save_settings(self.s)
        except OSError:
            log.exception("Saving settings failed")

    def quit(self):
        log.info("Exit")
        if self.scroll is not None:
            self.scroll.stop()
        self.tray.hide()
        windows.wait_for_wallpaper(3)     # let a pending restore finish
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
        windows.set_theme(theme, method)
        return 0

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

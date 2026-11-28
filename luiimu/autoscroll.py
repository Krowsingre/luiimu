"""Auto-scroll controls and the lifetime of one wheel session."""
from __future__ import annotations

from time import monotonic
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel

from .core import log
from .scroll_windows import HOTKEY_ID, SHORTCUTS, WM_HOTKEY

# High-resolution wheel units per second (120 units equal one wheel notch).
RATES = (60, 120, 240, 480, 960)
TICK_MS = 16


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, scroll):
        super().__init__()
        self.scroll = scroll

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in (b"windows_dispatcher_MSG", b"windows_generic_MSG"):
            event = wintypes.MSG.from_address(int(message))
            if event.message == WM_HOTKEY and event.wParam == self.scroll.hotkey_id:
                self.scroll.toggle()
                return True, 0
        return False, 0


class AutoScroll(QObject):
    def __init__(self, app, settings, backend, notify, save):
        super().__init__()
        self.app, self.settings, self.backend = app, settings, backend
        self.notify, self.save = notify, save
        self.target = None
        self.manual = False
        self.hotkey_id = None
        self.filter = HotkeyFilter(self)
        self.tick = QTimer(self, interval=TICK_MS, timerType=Qt.TimerType.PreciseTimer)
        self.tick.timeout.connect(self._advance)
        self.selection = QTimer(self, singleShot=True, interval=3000,
                                timerType=Qt.TimerType.PreciseTimer)
        self.selection.timeout.connect(self._finish_selection)
        app.installNativeEventFilter(self.filter)
        app.aboutToQuit.connect(self.close)
        if settings.scroll_enabled and not self._register(settings.scroll_shortcut):
            log.warning("Could not register auto-scroll shortcut %s", settings.scroll_shortcut)
            self.notify(f"{settings.scroll_shortcut} is unavailable. Choose another shortcut in Auto-scroll settings.")

    @property
    def running(self):
        return self.target is not None or self.selection.isActive()

    def _register(self, shortcut):
        identifier = HOTKEY_ID + (self.hotkey_id == HOTKEY_ID)
        if not self.backend.register(shortcut, identifier):
            return False
        if self.hotkey_id is not None:
            self.backend.unregister(self.hotkey_id)
        self.hotkey_id = identifier
        return True

    def _unregister(self):
        if self.hotkey_id is not None:
            self.backend.unregister(self.hotkey_id)
            self.hotkey_id = None

    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def choose_target(self):
        if self.settings.scroll_enabled and not self.running:
            self.notify("Within 3 seconds, select the window and leave the pointer over the pane to scroll.")
            self.selection_deadline = monotonic() + 3
            self.selection.start()

    def _finish_selection(self):
        if monotonic() <= self.selection_deadline + 0.25:
            self.start()

    def start(self):
        if not self.settings.scroll_enabled or self.target is not None:
            return
        target = self.backend.target() if self.backend.input_desktop_active() else None
        if target is None:
            self.notify("Focus a window, point at the pane you want to scroll, and try again.")
            return
        if not self.backend.watch(self._manual_scroll, self._may_deliver):
            self.notify("Windows could not start auto-scroll input.")
            return
        self.target = target
        self.last_tick = monotonic()
        self.credit = 0.0
        self.manual = False
        self.tick.start()

    def _manual_scroll(self):
        if self.target is not None and self.settings.scroll_stop_on_manual:
            self.manual = True

    def _may_deliver(self):
        # Recheck at the low-level hook as well as before queueing the wheel event.
        return (self.target is not None and not self.manual and
                not self.backend.unsafe_keys_down() and self.backend.target() == self.target)

    def _advance(self):
        if self.target is None:
            return
        now = monotonic()
        elapsed = now - self.last_tick
        self.last_tick = now
        if (elapsed > 0.5 or self.manual or not self.backend.input_desktop_active()
                or self.backend.target() != self.target):
            self.stop()
            return
        if self.backend.unsafe_keys_down():
            self.credit = 0.0
            return
        # Discard time beyond two ticks so an event-loop delay cannot cause a jump.
        self.credit += min(elapsed, 2 * TICK_MS / 1000) * RATES[self.settings.scroll_speed - 1]
        delta = int(self.credit)
        if delta:
            self.credit -= delta
            if not self.backend.wheel(delta if self.settings.scroll_up else -delta):
                self.stop()
                self.notify("Windows could not scroll this window.")

    def stop(self):
        self.selection.stop()
        self.tick.stop()
        self.target = None

    def close(self):
        self.stop()
        self.backend.unwatch()
        self._unregister()
        self.app.removeNativeEventFilter(self.filter)

    def open_settings(self):
        dialog = QDialog()
        dialog.setWindowTitle("Auto-scroll settings")
        form = QFormLayout(dialog)
        enabled = QCheckBox("Enable auto-scroll")
        enabled.setChecked(self.settings.scroll_enabled)
        shortcut = QComboBox()
        shortcut.addItems(list(SHORTCUTS))
        shortcut.setCurrentText(self.settings.scroll_shortcut)
        speed = QComboBox()
        speed.addItems(["Very slow", "Slow", "Medium", "Fast", "Very fast"])
        speed.setCurrentIndex(self.settings.scroll_speed - 1)
        direction = QComboBox()
        direction.addItems(["Down", "Up"])
        direction.setCurrentIndex(int(self.settings.scroll_up))
        manual = QCheckBox("Stop when I scroll manually")
        manual.setChecked(self.settings.scroll_stop_on_manual)
        status = QLabel()
        status.setWordWrap(True)
        if self.settings.scroll_enabled and self.hotkey_id is None:
            status.setText("Shortcut unavailable. Choose another, or start from the tray.")
        form.addRow(enabled)
        form.addRow("Start or stop shortcut", shortcut)
        form.addRow("Speed", speed)
        form.addRow("Direction", direction)
        form.addRow(manual)
        form.addRow(status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        form.addRow(buttons)

        def apply():
            choice = shortcut.currentText()
            if enabled.isChecked():
                if self.hotkey_id is None or choice != self.settings.scroll_shortcut:
                    if not self._register(choice):
                        status.setText(f"{choice} is unavailable. Choose another shortcut.")
                        return
            else:
                self.stop()
                self.backend.unwatch()
                self._unregister()
            self.settings.scroll_enabled = enabled.isChecked()
            self.settings.scroll_shortcut = choice
            self.settings.scroll_speed = speed.currentIndex() + 1
            self.settings.scroll_up = direction.currentIndex() == 1
            self.settings.scroll_stop_on_manual = manual.isChecked()
            self.save()
            dialog.accept()

        buttons.accepted.connect(apply)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()

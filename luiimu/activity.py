"""Keyboard activity, for "wait until I stop typing" (plan v2 §6).

One ActivityService serves the whole process: Windows allows one raw-input target
window per device class per process. Features subscribe; keyboard Raw Input is
registered only while someone is subscribed, and removed when the last one leaves, so
with the setting off nothing is registered at all.

Only the time of the last key press is kept. luiimu never calls GetRawInputData, so it
never learns which key was pressed, and nothing about keys is logged. Key presses in an
app running as administrator may not reach luiimu (Windows' UIPI); then luiimu simply
doesn't wait.
"""
from __future__ import annotations

import sys
import time

from .core import log

IS_WINDOWS = sys.platform == "win32"
WM_INPUT = 0x00FF
RIDEV_INPUTSINK, RIDEV_REMOVE = 0x00000100, 0x00000001


class ActivityService:
    def __init__(self):
        self._subscribers: set = set()
        self.last_key: float | None = None     # time.monotonic() of the last key press
        self.available = True                  # False once registration has failed
        self._window = None
        self._filter = None

    # ---------------------------------------------------------------- subscribers

    def subscribe(self, who) -> bool:
        """Start counting key presses for `who`. False if this PC can't."""
        if not self._subscribers:
            if not self._register():
                self.available = False
                return False
        self._subscribers.add(who)
        return True

    def unsubscribe(self, who) -> None:
        self._subscribers.discard(who)
        if not self._subscribers:
            self._unregister()
            self.last_key = None

    @property
    def active(self) -> bool:
        return bool(self._subscribers)

    def typed_within(self, seconds: float) -> bool:
        return self.last_key is not None and time.monotonic() - self.last_key < seconds

    def key_pressed(self) -> None:
        self.last_key = time.monotonic()

    # ---------------------------------------------------------------- Windows

    def _register(self) -> bool:
        if not IS_WINDOWS:
            return True                         # tests drive key_pressed() themselves
        try:
            from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication
            from PySide6.QtWidgets import QWidget
            import ctypes
            from ctypes import wintypes

            class _Filter(QAbstractNativeEventFilter):
                def __init__(self, service, hwnd):
                    super().__init__()
                    self.service, self.hwnd = service, hwnd

                def nativeEventFilter(self, event_type, message):
                    if event_type == b"windows_generic_MSG" or event_type == "windows_generic_MSG":
                        msg = wintypes.MSG.from_address(int(message))
                        if msg.message == WM_INPUT and msg.hWnd == self.hwnd:
                            self.service.key_pressed()
                    return False, 0             # Windows still does its own clean-up

            self._window = QWidget()            # never shown; only its handle is used
            hwnd = int(self._window.winId())
            if not self._raw_input(hwnd, RIDEV_INPUTSINK):
                raise OSError(ctypes.get_last_error(), "RegisterRawInputDevices")
            self._filter = _Filter(self, hwnd)
            QCoreApplication.instance().installNativeEventFilter(self._filter)
            log.info("Typing detection on (key times only)")
            return True
        except Exception:                       # noqa: BLE001 - any failure: no waiting
            log.exception("Typing detection unavailable")
            self._window = None
            return False

    def _unregister(self) -> None:
        if not IS_WINDOWS or self._window is None:
            return
        try:
            from PySide6.QtCore import QCoreApplication
            self._raw_input(None, RIDEV_REMOVE)
            QCoreApplication.instance().removeNativeEventFilter(self._filter)
            log.info("Typing detection off")
        except Exception:                       # noqa: BLE001
            log.exception("Could not remove typing detection")
        self._window, self._filter = None, None

    @staticmethod
    def _raw_input(hwnd, flags: int) -> bool:
        import ctypes
        from ctypes import wintypes

        class RAWINPUTDEVICE(ctypes.Structure):
            _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT),
                        ("dwFlags", wintypes.DWORD), ("hwndTarget", wintypes.HWND)]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE),
                                                   wintypes.UINT, wintypes.UINT]
        user32.RegisterRawInputDevices.restype = wintypes.BOOL
        dev = RAWINPUTDEVICE(0x01, 0x06, flags, hwnd)     # generic desktop, keyboard
        return bool(user32.RegisterRawInputDevices(ctypes.byref(dev), 1,
                                                   ctypes.sizeof(RAWINPUTDEVICE)))


_service: ActivityService | None = None


def service() -> ActivityService:
    global _service
    if _service is None:
        _service = ActivityService()
    return _service

"""Windows wheel delivery for Luiimu's auto-scroll."""
from __future__ import annotations

import ctypes as c
import os
from ctypes import wintypes as w
from typing import NamedTuple

from .windows import IS_WINDOWS

HOTKEY_ID = 0x4C53
WM_HOTKEY = 0x0312
WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E
WHEEL_MARKER = 0x4C554953
SHORTCUTS = {
    "Ctrl+Space": (0x0002, 0x20),
    "Ctrl+Alt+Space": (0x0003, 0x20),
    "Ctrl+Shift+Space": (0x0006, 0x20),
    "Ctrl+Alt+S": (0x0003, 0x53),
}


class ScrollTarget(NamedTuple):
    window: int
    pane: int
    thread: int
    focus: int
    routing: int
    position: tuple[int, int]


class MouseInput(c.Structure):
    _fields_ = [
        ("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD),
        ("dwFlags", w.DWORD), ("time", w.DWORD), ("extra", c.c_size_t),
    ]


class Input(c.Structure):
    # The mouse member is the largest member of the Win32 INPUT union.
    _fields_ = [("type", w.DWORD), ("mouse", MouseInput)]


class MouseHookData(c.Structure):
    _fields_ = [
        ("position", w.POINT), ("mouseData", w.DWORD), ("flags", w.DWORD),
        ("time", w.DWORD), ("extra", c.c_size_t),
    ]


class GuiThreadInfo(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("flags", w.DWORD), ("active", w.HWND),
        ("focus", w.HWND), ("capture", w.HWND), ("menu", w.HWND),
        ("move_size", w.HWND), ("caret", w.HWND), ("caret_rect", w.RECT),
    ]


if IS_WINDOWS:
    _user = c.WinDLL("user32", use_last_error=True)
    _kernel = c.WinDLL("kernel32", use_last_error=True)
    HookProc = c.WINFUNCTYPE(c.c_ssize_t, c.c_int, w.WPARAM, w.LPARAM)

    def _bind(dll, name, result, *args):
        proc = getattr(dll, name)
        proc.restype = result
        proc.argtypes = args
        return proc

    _register = _bind(_user, "RegisterHotKey", w.BOOL, w.HWND, c.c_int, w.UINT, w.UINT)
    _unregister = _bind(_user, "UnregisterHotKey", w.BOOL, w.HWND, c.c_int)
    _foreground = _bind(_user, "GetForegroundWindow", w.HWND)
    _minimized = _bind(_user, "IsIconic", w.BOOL, w.HWND)
    _cursor = _bind(_user, "GetCursorPos", w.BOOL, c.POINTER(w.POINT))
    _under_pointer = _bind(_user, "WindowFromPoint", w.HWND, w.POINT)
    _ancestor = _bind(_user, "GetAncestor", w.HWND, w.HWND, w.UINT)
    _thread = _bind(_user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    _gui = _bind(_user, "GetGUIThreadInfo", w.BOOL, w.DWORD, c.POINTER(GuiThreadInfo))
    _parameters = _bind(_user, "SystemParametersInfoW", w.BOOL, w.UINT, w.UINT, w.LPVOID, w.UINT)
    _key = _bind(_user, "GetAsyncKeyState", c.c_short, c.c_int)
    _open_desktop = _bind(_user, "OpenInputDesktop", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    _close_desktop = _bind(_user, "CloseDesktop", w.BOOL, w.HANDLE)
    _desktop_name = _bind(_user, "GetUserObjectInformationW", w.BOOL, w.HANDLE, c.c_int,
                          w.LPVOID, w.DWORD, c.POINTER(w.DWORD))
    _thread_desktop = _bind(_user, "GetThreadDesktop", w.HANDLE, w.DWORD)
    _current_thread = _bind(_kernel, "GetCurrentThreadId", w.DWORD)
    _module = _bind(_kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
    _hook = _bind(_user, "SetWindowsHookExW", w.HANDLE, c.c_int, HookProc, w.HINSTANCE, w.DWORD)
    _unhook = _bind(_user, "UnhookWindowsHookEx", w.BOOL, w.HANDLE)
    _next_hook = _bind(_user, "CallNextHookEx", c.c_ssize_t, w.HANDLE, c.c_int, w.WPARAM, w.LPARAM)
    _send = _bind(_user, "SendInput", w.UINT, w.UINT, c.POINTER(Input), c.c_int)


def _name(desktop):
    buffer = c.create_unicode_buffer(256)
    needed = w.DWORD()
    if desktop and _desktop_name(desktop, 2, buffer, c.sizeof(buffer), c.byref(needed)):
        return buffer.value
    return None


class WindowsScroll:
    def __init__(self):
        self.hook = None
        self.callback = None
        self.desktop = _name(_thread_desktop(_current_thread()))

    def register(self, shortcut, identifier):
        modifiers, key = SHORTCUTS[shortcut]
        return bool(_register(None, identifier, modifiers | 0x4000, key))  # MOD_NOREPEAT

    def unregister(self, identifier):
        _unregister(None, identifier)

    def input_desktop_active(self):
        desktop = _open_desktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
        if not desktop:
            return False
        try:
            return self.desktop is not None and _name(desktop) == self.desktop
        finally:
            _close_desktop(desktop)

    def target(self):
        window = _foreground()
        point = w.POINT()
        if not window or _minimized(window) or not _cursor(c.byref(point)):
            return None
        pane = _under_pointer(point)
        if not pane or _ancestor(pane, 2) != window:  # GA_ROOT
            return None
        pid = w.DWORD()
        thread = _thread(window, c.byref(pid))
        if not thread or pid.value == os.getpid():
            return None
        info = GuiThreadInfo(size=c.sizeof(GuiThreadInfo))
        if not _gui(thread, c.byref(info)) or not info.focus or info.capture or info.flags & 0x1E:
            return None
        routing = w.DWORD()
        if not _parameters(0x201C, 0, c.byref(routing), 0):  # SPI_GETMOUSEWHEELROUTING
            return None
        if routing.value == 0 and info.focus != pane:
            return None
        if routing.value not in (0, 2):
            return None
        return ScrollTarget(window, pane, thread, info.focus, routing.value, (point.x, point.y))

    def unsafe_keys_down(self):
        # A wheel event combined with Ctrl/Shift/Alt/Win or a drag can have another meaning.
        return any(_key(key) & 0x8000 for key in (1, 2, 4, 5, 6, 0x10, 0x11, 0x12, 0x5B, 0x5C))

    def watch(self, manual_scroll, may_deliver):
        # Keep watching between sessions so a queued wheel can still be rejected after Stop.
        if self.hook:
            return True

        @HookProc
        def callback(code, event, pointer):
            if code == 0 and event in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                data = MouseHookData.from_address(pointer)
                if data.flags & 1 and data.extra == WHEEL_MARKER:
                    if not may_deliver():
                        return 1
                else:
                    manual_scroll()
            return _next_hook(None, code, event, pointer)

        self.callback = callback
        self.hook = _hook(14, callback, _module(None), 0)  # WH_MOUSE_LL
        if not self.hook:
            self.callback = None
        return bool(self.hook)

    def unwatch(self):
        if self.hook and _unhook(self.hook):
            self.hook = self.callback = None

    def wheel(self, delta):
        packet = Input(0, MouseInput(0, 0, delta, 0x0800, 0, WHEEL_MARKER))
        return _send(1, c.byref(packet), c.sizeof(Input)) == 1

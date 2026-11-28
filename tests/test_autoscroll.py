from ctypes import addressof, wintypes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QByteArray
from PySide6.QtWidgets import QApplication

from luiimu import autoscroll
from luiimu.autoscroll import AutoScroll
from luiimu.core import Settings, load_settings, save_settings


@pytest.fixture
def session(monkeypatch):
    app = QApplication.instance() or QApplication([])
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(autoscroll, "monotonic", lambda: clock.now)
    backend = Mock()
    backend.target.return_value = "document"
    backend.input_desktop_active.return_value = True
    backend.unsafe_keys_down.return_value = False
    controller = AutoScroll(app, Settings(scroll_enabled=True, scroll_speed=5),
                            backend, Mock(), Mock())
    yield controller, backend, clock
    controller.close()


def advance(controller, clock, ticks=6):
    for _ in range(ticks):
        clock.now += autoscroll.TICK_MS / 1000
        controller._advance()


def test_toggle_starts_and_stops_without_resuming_old_target(session):
    controller, backend, clock = session
    assert not controller.running
    backend.register.assert_called_once_with("Ctrl+Space", controller.hotkey_id)
    controller.toggle()
    advance(controller, clock)
    deltas = [call.args[0] for call in backend.wheel.call_args_list]
    assert len(deltas) == 6
    assert all(-16 <= delta <= -15 for delta in deltas)
    assert sum(deltas) == -92
    controller.toggle()
    advance(controller, clock)
    assert not controller.running
    assert not controller._may_deliver()
    assert backend.wheel.call_count == len(deltas)
    backend.target.return_value = "other document"
    controller.toggle()
    assert controller.target == "other document"


@pytest.mark.parametrize("interruption", ["manual", "pointer", "desktop", "stall", "failed_input"])
def test_interruptions_end_the_session(session, interruption):
    controller, backend, clock = session
    controller.start()
    if interruption == "manual":
        controller._manual_scroll()
        assert not controller._may_deliver()
    elif interruption == "pointer":
        backend.target.return_value = "different pane"
        assert not controller._may_deliver()
    elif interruption == "desktop":
        backend.input_desktop_active.return_value = False
    elif interruption == "stall":
        clock.now += 5
    else:
        backend.wheel.return_value = False
    advance(controller, clock)
    assert not controller.running
    if interruption != "failed_input":
        backend.wheel.assert_not_called()


def test_held_hotkey_cannot_zoom_and_up_scroll_uses_positive_delta(session):
    controller, backend, clock = session
    controller.settings.scroll_up = True
    backend.unsafe_keys_down.return_value = True
    controller.start()
    advance(controller, clock, 20)
    backend.wheel.assert_not_called()
    assert not controller._may_deliver()
    backend.unsafe_keys_down.return_value = False
    advance(controller, clock)
    assert all(0 < call.args[0] < 120 for call in backend.wheel.call_args_list)
    assert backend.wheel.call_count == 6


def test_conflicting_shortcut_keeps_previous_registration(session):
    controller, backend, _ = session
    old = controller.hotkey_id
    backend.register.return_value = False
    assert not controller._register("Ctrl+Alt+S")
    assert controller.hotkey_id == old
    backend.unregister.assert_not_called()


def test_tray_start_can_be_canceled(session):
    controller, backend, _ = session
    controller.choose_target()
    assert controller.running
    controller.toggle()
    assert not controller.selection.isActive()
    backend.watch.assert_not_called()


def test_settings_roundtrip_and_older_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"scroll_speed": true}', encoding="utf-8")
    settings = load_settings(path)
    assert not settings.scroll_enabled
    assert settings.scroll_shortcut == "Ctrl+Space"
    assert settings.scroll_speed == 2
    settings.scroll_enabled = True
    settings.scroll_shortcut = "Ctrl+Alt+S"
    settings.scroll_speed = 4
    settings.scroll_up = True
    settings.scroll_stop_on_manual = False
    save_settings(settings, path)
    assert load_settings(path) == settings


@pytest.mark.parametrize("channel", [b"windows_dispatcher_MSG", b"windows_generic_MSG"])
def test_native_hotkey_channels(session, channel):
    controller, _, _ = session
    message = wintypes.MSG()
    message.message = autoscroll.WM_HOTKEY
    message.wParam = controller.hotkey_id
    assert controller.filter.nativeEventFilter(QByteArray(channel), addressof(message)) == (True, 0)
    assert controller.running


def test_reading_speed_sends_sub_notch_input_from_the_first_few_ticks(session):
    controller, backend, clock = session
    controller.settings.scroll_speed = 1
    controller.start()
    advance(controller, clock, 60)
    deltas = [call.args[0] for call in backend.wheel.call_args_list]
    assert len(deltas) > 50
    assert deltas == [-1] * 57


def test_delayed_tick_does_not_send_a_full_wheel_notch(session):
    controller, backend, clock = session
    controller.start()
    clock.now = 0.4
    controller._advance()
    backend.wheel.assert_called_once_with(-30)

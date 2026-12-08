from __future__ import annotations

import subprocess
import sys

from astrakeys_app.playback_service import TimedPlaybackService


class FakePlaybackHost:
    def __init__(self):
        self.playback_events = [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.002, "key": "q", "action": "release"},
        ]
        self.playback_stop = False
        self.playback_paused = False
        self.playback_pause_time = 0.0
        self.playback_elapsed = 0.0
        self.playback_limit = 0.0
        self.playback_start_index = 0
        self.speed = 1.0
        self.keyboard = None
        self.is_playback = True
        self._preview_active = True
        self.auto_play_no_pedal = True
        self.hold_star = False
        self.freeze_note = False
        self.pressed = []
        self.released = []
        self.release_all_calls = 0
        self.gui_updates = 0

    def press_key(self, key):
        self.pressed.append(key)

    def release_key(self, key):
        self.released.append(key)

    def release_all(self):
        self.release_all_calls += 1

    def _release_ctrl(self):
        return None

    def _gui_update(self):
        self.gui_updates += 1


def test_timed_playback_service_dispatches_events_and_resets_transport_state():
    host = FakePlaybackHost()

    TimedPlaybackService.run(host)

    assert host.pressed == ["q"]
    assert host.released == ["q"]
    assert host.release_all_calls == 1
    assert host.is_playback is False
    assert host.playback_paused is False
    assert host.playback_start_index == 0
    assert host.playback_limit == 0
    assert host._preview_active is False
    assert host.gui_updates == 1


def test_timer_close_failure_does_not_skip_playback_cleanup(monkeypatch):
    class FailingCloseWaiter:
        def wait(self, _seconds):
            return None

        def close(self):
            raise OSError("native timer close failed")

    monkeypatch.setattr(
        "astrakeys_app.playback_service.PrecisionWaiter",
        FailingCloseWaiter,
    )
    host = FakePlaybackHost()

    TimedPlaybackService.run(host)

    assert host.pressed == ["q"]
    assert host.released == ["q"]
    assert host.release_all_calls == 1
    assert host.is_playback is False
    assert host.playback_paused is False
    assert host.playback_start_index == 0
    assert host.playback_limit == 0
    assert host._preview_active is False
    assert host.gui_updates == 1


def test_timed_playback_service_can_be_imported_without_qt_or_main_module():
    script = (
        "import sys; "
        "import astrakeys_app.playback_service; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert not any(name == 'PyQt6' or name.startswith('PyQt6.') "
        "for name in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", script], check=True)

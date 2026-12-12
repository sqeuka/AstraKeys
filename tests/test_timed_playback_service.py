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
        self.restart_requested = False
        self.request_restart_on_first_press = False

    def _consume_restart_request(self):
        requested, self.restart_requested = self.restart_requested, False
        return requested

    def press_key(self, key):
        self.pressed.append(key)
        if self.request_restart_on_first_press and len(self.pressed) == 1:
            self.restart_requested = True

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


def test_timed_playback_service_can_be_imported_without_qt_or_main_module():
    script = (
        "import sys; "
        "import astrakeys_app.playback_service; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert not any(name == 'PyQt6' or name.startswith('PyQt6.') "
        "for name in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", script], check=True)



def test_timed_playback_ignores_absolute_timestamps_when_pedal_controls_events(monkeypatch):
    import astrakeys_app.playback_service as playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = False
    host.hold_star = True
    host.playback_events = [
        {"time": 45.0, "key": "q", "action": "press"},
        {"time": 90.0, "key": "q", "action": "release"},
    ]
    sleeps = []

    def pedal_up(_seconds):
        sleeps.append(True)
        host.hold_star = False

    monkeypatch.setattr(playback_service.time, "sleep", pedal_up)

    TimedPlaybackService.run(host)

    assert host.pressed == ["q"]
    assert host.released == ["q"]
    assert sleeps
    assert host.is_playback is False


def test_timed_playback_f2_request_restarts_the_selected_event_sequence():
    host = FakePlaybackHost()
    host.playback_events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.002, "key": "q", "action": "release"},
    ]
    host.request_restart_on_first_press = True

    TimedPlaybackService.run(host)

    assert host.pressed == ["q", "q"]
    assert host.released == ["q"]
    assert host.release_all_calls == 2
    assert host.is_playback is False

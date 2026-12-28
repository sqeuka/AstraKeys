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
        self.mode = 0
        self.min_note_delay = 0
        self.max_note_delay = 0
        self.delay_calls = []

    def _press_chord_with_delays(
        self, no_ctrl, with_ctrl, *, pedal_bound, press_origin, cancel_fn
    ):
        self.delay_calls.append(
            (tuple(no_ctrl), tuple(with_ctrl), pedal_bound, press_origin)
        )
        if not cancel_fn():
            for key in (*no_ctrl, *with_ctrl):
                self.press_key(key)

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
    from astrakeys_app import playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = False
    host.hold_star = True
    host.speed = float("nan")
    host.playback_limit = 0.001
    host.playback_events = [
        {"time": "invalid", "key": "q", "action": "press"},
        {"time": -90.0, "key": "q", "action": "release"},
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



def test_timed_pedal_mode_keeps_randomized_note_starts_without_using_recorded_times(
    monkeypatch,
):
    from astrakeys_app import playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = False
    host.hold_star = True
    host.mode = 2
    host.min_note_delay = 12
    host.max_note_delay = 35
    host.playback_events = [
        {"time": 70.0, "key": "qw", "action": "press"},
        {"time": 120.0, "key": "qw", "action": "release"},
    ]

    def pedal_up(_seconds):
        host.hold_star = False

    monkeypatch.setattr(playback_service.time, "sleep", pedal_up)

    TimedPlaybackService.run(host)

    assert host.delay_calls
    notes, ctrl_notes, pedal_bound, press_origin = host.delay_calls[0]
    assert notes == ("q", "w")
    assert ctrl_notes == ()
    assert pedal_bound is True
    assert isinstance(press_origin, float)
    assert host.pressed == ["q", "w"]
    assert host.released == ["q", "w"]

def test_no_pedal_timed_stream_follows_dense_recorded_deadlines_without_bpm_gaps(
    monkeypatch,
):
    from astrakeys_app import playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = True
    host.speed = 2.0
    host.bpm = 60
    host.playback_events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.040, "key": "q", "action": "release"},
        {"time": 0.041, "key": "w", "action": "press"},
        {"time": 0.080, "key": "w", "action": "release"},
        {"time": 0.082, "key": "e", "action": "press"},
        {"time": 0.120, "key": "e", "action": "release"},
    ]
    clock = {"now": 100.0}
    deadlines = []
    sleep_calls = []

    class RecordingWaiter:
        def wait_until(self, deadline, *, cancel_fn=None):
            deadlines.append(float(deadline))
            if cancel_fn is not None and cancel_fn():
                return False
            clock["now"] = max(clock["now"], float(deadline))
            return True

        def close(self):
            return True

    monkeypatch.setattr(
        playback_service, "PrecisionWaiter", RecordingWaiter
    )
    monkeypatch.setattr(
        playback_service.time, "perf_counter", lambda: clock["now"]
    )
    monkeypatch.setattr(
        playback_service.time, "sleep", lambda seconds: sleep_calls.append(seconds)
    )

    TimedPlaybackService.run(host)

    # The timed stream is driven only by its recorded timestamps and speed.
    # A 60 BPM setting must not insert the ordinary 1-second note interval.
    assert [round(deadline - 100.0, 6) for deadline in deadlines] == [
        0.0,
        0.020,
        0.0205,
        0.040,
        0.041,
        0.060,
    ]
    assert host.pressed == ["q", "w", "e"]
    assert host.released == ["q", "w", "e"]
    assert sleep_calls == []
    assert host.is_playback is False


from __future__ import annotations

import subprocess
import sys
from threading import Lock

from astrakeys_app.playback_service import TimedPlaybackService
from astrakeys_core.converter import ConversionOptions, convert_notes
from astrakeys_core.notes import (
    TIMED_MARKER,
    parse_timed_note_text,
    sanitize_note_text,
)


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
        self._pedal_generation = 0
        self._pedal_state_lock = Lock()
        self.freeze_note = False
        self.pressed = []
        self.press_pedal_generations = []
        self.released = []
        self.release_all_calls = 0
        self.gui_updates = 0
        self.restart_requested = False
        self.request_restart_on_first_press = False
        self.mode = 0
        self.min_note_delay = 0
        self.max_note_delay = 0
        self.delay_calls = []
        self.active_keys = set()
        self.force_released = []
        self.switch_to_pedal_after_first_press = False
        self.switch_to_auto_after_first_press = False

    def _press_chord_with_delays(
        self, no_ctrl, with_ctrl, *, pedal_bound, press_origin, cancel_fn,
        expected_pedal_generation=None,
    ):
        self.delay_calls.append(
            (tuple(no_ctrl), tuple(with_ctrl), pedal_bound, press_origin)
        )
        active = {}
        if (
            pedal_bound
            and expected_pedal_generation is not None
            and self._pedal_generation != expected_pedal_generation
        ):
            return {}
        if not cancel_fn():
            for key in (*no_ctrl, *with_ctrl):
                self.press_key(key)
                active[key] = 0.0
        return active

    def _consume_restart_request(self):
        requested, self.restart_requested = self.restart_requested, False
        return requested

    def press_key(self, key):
        self.pressed.append(key)
        self.press_pedal_generations.append(self._pedal_generation)
        self.active_keys.add(key)
        if self.request_restart_on_first_press and len(self.pressed) == 1:
            self.restart_requested = True
        if len(self.pressed) == 1 and self.switch_to_pedal_after_first_press:
            self.auto_play_no_pedal = False
        if len(self.pressed) == 1 and self.switch_to_auto_after_first_press:
            self.auto_play_no_pedal = True

    def release_key(self, key):
        self.released.append(key)
        self.active_keys.discard(key)

    def release_all(self):
        self.release_all_calls += 1
        self.force_released.extend(sorted(self.active_keys))
        self.active_keys.clear()

    def _release_ctrl(self):
        return None

    def _gui_update(self):
        self.gui_updates += 1


def test_pedal_group_dispatch_rejects_a_stale_pedal_cycle():
    from astrakeys_app.playback_service import _dispatch_pedal_key_group
    from astrakeys_core.playback import ScheduledPlaybackEvent

    host = FakePlaybackHost()
    host.hold_star = True
    host._pedal_generation = 3
    event_group = [
        ScheduledPlaybackEvent(
            deadline_seconds=0.0,
            key="q",
            action="press",
            source_time_seconds=0.0,
        )
    ]

    assert _dispatch_pedal_key_group(host, event_group, expected_generation=2) is False
    assert host.pressed == []

    assert _dispatch_pedal_key_group(host, event_group, expected_generation=3) is True
    assert host.pressed == ["q"]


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



def test_timed_pedal_mode_ignores_note_off_and_later_overlapping_onsets_wait_for_next_pedal_cycle(
    monkeypatch,
):
    from astrakeys_app import playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = False
    host.hold_star = True
    host.playback_events = [
        {"time": 0.0, "key": "q", "action": "press"},
        # The second onset precedes the first note-off. It must still be a
        # separate pedal-driven note, not overlap under the same pedal press.
        {"time": 0.1, "key": "w", "action": "press"},
        {"time": 100.0, "key": "q", "action": "release"},
        {"time": 100.1, "key": "w", "action": "release"},
    ]
    pedal_states = iter((False, True, False))
    sleep_calls = []

    def advance_pedal(seconds):
        sleep_calls.append(seconds)
        host.hold_star = next(pedal_states)
        host._pedal_generation += 1

    monkeypatch.setattr(playback_service.time, "sleep", advance_pedal)

    TimedPlaybackService.run(host)

    assert host.pressed == ["q", "w"]
    assert host.released == ["q", "w"]
    assert host.press_pedal_generations[0] != host.press_pedal_generations[1]
    assert sleep_calls == [0.002, 0.002, 0.002]


def test_timed_pedal_mode_dispatches_chords_without_random_start_delays(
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

    assert host.delay_calls == []
    assert host.pressed == ["q", "w"]
    assert host.released == ["q", "w"]


def test_timed_pedal_mode_groups_simultaneous_notes_but_keeps_later_notes_separate(
    monkeypatch,
):
    from astrakeys_app import playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = False
    host.hold_star = True
    host.mode = 2
    host.playback_events = [
        {"time": 1.0, "key": "q", "action": "press"},
        {"time": 1.0, "key": "e", "action": "press"},
        {"time": 1.0, "key": "w", "action": "press", "ctrl": True},
        {"time": 1.05, "key": "r", "action": "press"},
        {"time": 1.2, "key": "qewr", "action": "release"},
    ]

    pedal_states = iter((False, True, False))

    def advance_pedal(_seconds):
        host.hold_star = next(pedal_states)
        host._pedal_generation += 1

    monkeypatch.setattr(playback_service.time, "sleep", advance_pedal)

    TimedPlaybackService.run(host)

    # Pedal mode sends each simultaneous group immediately, without a
    # staggered per-key delay queue. Later note groups still require a new
    # pedal-down edge.
    assert host.delay_calls == []
    assert host.pressed == ["q", "e", "w", "r"]
    assert host.press_pedal_generations[:3] == [0, 0, 0]
    assert host.press_pedal_generations[3] == 2
    assert host.released == ["q", "e", "w", "r"]


def test_timed_no_pedal_mode_dispatches_simultaneous_keys_as_chord_groups():
    host = FakePlaybackHost()
    host.playback_events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.0, "key": "e", "action": "press"},
        {"time": 0.0, "key": "w", "action": "press", "ctrl": True},
        {"time": 0.02, "key": "qew", "action": "release"},
    ]
    groups = []

    def press_chord(keys):
        groups.append(tuple(keys))
        for key in keys:
            host.press_key(key)

    host._press_chord = press_chord

    TimedPlaybackService.run(host)

    assert groups == [("q", "e"), ("w",)]
    assert host.pressed == ["q", "e", "w"]
    assert host.released == ["q", "e", "w"]


def test_converted_midi_notes_reach_autoplayer_as_the_original_chord_groups():
    converted = convert_notes(
        [
            (0.0, 0.004, 60, 100),
            (0.0, 0.006, 64, 95),
            (0.002, 0.008, 67, 90),
        ],
        ConversionOptions(timing_mode="pedal_grid"),
    )
    sanitized = sanitize_note_text(converted.text)

    assert sanitized.startswith(TIMED_MARKER)
    host = FakePlaybackHost()
    host.playback_events = parse_timed_note_text(
        sanitized[len(TIMED_MARKER):]
    )
    assert host.playback_events is not None

    dispatched_chords = []

    def press_chord(keys):
        dispatched_chords.append(tuple(keys))
        for key in keys:
            host.press_key(key)

    host._press_chord = press_chord

    TimedPlaybackService.run(host)

    # MIDI pitches 60 and 64 started together; pitch 67 is intentionally later.
    assert dispatched_chords == [("t", "u"), ("o",)]
    assert host.pressed == ["t", "u", "o"]
    assert host.released == ["t", "u", "o"]
    assert host.release_all_calls == 1
    assert host.is_playback is False



def test_timed_playback_switches_from_pedal_to_no_pedal_without_staying_latched(
    monkeypatch,
):
    from astrakeys_app import playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = False
    host.hold_star = True
    host.switch_to_auto_after_first_press = True
    host.playback_events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.05, "key": "q", "action": "release"},
        {"time": 0.1, "key": "w", "action": "press"},
        {"time": 0.15, "key": "w", "action": "release"},
    ]
    monkeypatch.setattr(
        playback_service.time,
        "sleep",
        lambda _seconds: None,
    )

    TimedPlaybackService.run(host)

    assert host.auto_play_no_pedal is True
    assert host.pressed == ["q", "w"]
    assert host.force_released.count("q") == 1
    assert host.released.count("w") == 1
    assert host.active_keys == set()
    assert host.release_all_calls >= 2


def test_timed_playback_switches_from_no_pedal_to_pedal_and_waits_for_next_press(
    monkeypatch,
):
    from astrakeys_app import playback_service

    host = FakePlaybackHost()
    host.auto_play_no_pedal = True
    host.hold_star = False
    host.switch_to_pedal_after_first_press = True
    host.playback_events = [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.01, "key": "q", "action": "release"},
        {"time": 0.02, "key": "w", "action": "press"},
        {"time": 0.03, "key": "w", "action": "release"},
    ]
    pedal_edges = iter((True, False))
    sleep_calls = []

    def press_and_release_pedal(_seconds):
        sleep_calls.append(True)
        host.hold_star = next(pedal_edges)
        host._pedal_generation += 1

    monkeypatch.setattr(
        playback_service.time,
        "sleep",
        press_and_release_pedal,
    )

    TimedPlaybackService.run(host)

    assert host.auto_play_no_pedal is False
    assert host.pressed == ["q", "w"]
    assert host.force_released.count("q") == 1
    assert host.released.count("w") == 1
    assert host.press_pedal_generations[0] == 0
    assert host.press_pedal_generations[1] > 0
    assert len(sleep_calls) == 2
    assert host.active_keys == set()
    assert host.release_all_calls >= 2


def test_timed_chord_does_not_send_unmodified_notes_when_ctrl_press_fails():
    from types import SimpleNamespace

    import pytest

    from astrakeys_app.playback_service import _dispatch_key_group
    from astrakeys_platform.keyboard import PlaybackOutputError

    events = []

    class FailingKeyboard:
        def press(self, key):
            events.append(("press", key))
            raise OSError("Ctrl injection failed")

        def release(self, key):
            events.append(("release", key))

    host = FakePlaybackHost()
    host.keyboard = FailingKeyboard()
    host.keyboard_backend = SimpleNamespace(
        key=SimpleNamespace(ctrl_l="ctrl")
    )
    host._ctrl_active = False
    host._press_chord = lambda keys: host.pressed.extend(keys)

    with pytest.raises(PlaybackOutputError, match="Ctrl injection failed"):
        _dispatch_key_group(host, [], ["w"])

    assert host.pressed == []
    assert events == [("press", "ctrl"), ("release", "ctrl")]
    assert host._ctrl_active is False


def test_timed_playback_releases_keys_when_precision_waiter_close_fails(
    monkeypatch,
    caplog,
):
    from astrakeys_app import playback_service

    class BrokenCloseWaiter:
        def wait_until(self, *_args, **_kwargs):
            return True

        def close(self):
            raise OSError("simulated CloseHandle failure")

    monkeypatch.setattr(
        playback_service,
        "PrecisionWaiter",
        BrokenCloseWaiter,
    )
    host = FakePlaybackHost()

    TimedPlaybackService.run(host)

    assert host.pressed == ["q"]
    assert host.released == ["q"]
    assert host.active_keys == set()
    assert host.release_all_calls == 1
    assert host.is_playback is False
    assert host.playback_paused is False
    assert host._preview_active is False
    assert host.gui_updates == 1
    assert "Could not close the timed playback precision waiter" in caplog.text

def test_no_pedal_timed_stream_follows_dense_recorded_deadlines_without_bpm_gaps(
    monkeypatch,
):
    from astrakeys_app import playback_service
    from astrakeys_core.notes import parse_timed_note_text

    host = FakePlaybackHost()
    host.auto_play_no_pedal = True
    host.speed = 2.0
    host.bpm = 60
    host.playback_events = parse_timed_note_text(
        "q {0g press} q {400g release} "
        "w {410g press} w {800g release} "
        "e {820g press} e {1200g release}"
    )
    assert [event["time"] for event in host.playback_events] == [
        0.0, 0.04, 0.041, 0.08, 0.082, 0.12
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

    # Timed recordings use only recorded timestamps and speed. A 60 BPM
    # setting must not insert the ordinary one-second note interval.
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

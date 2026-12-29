from __future__ import annotations

from threading import Event

import pytest

from astrakeys_app import song_playback_service as playback
from astrakeys_core.notes import TIMED_MARKER, TRANSPOSE_END, TRANSPOSE_START


class FakeHost:
    def __init__(self, *, song="q", stop_event=None):
        self.song = song
        self.is_playback = False
        self.restart = False
        self.note_index = 0
        self.frozen_note_index = 0
        self.progress = 0
        self.current_transpose = 0
        self.initial_transpose = 0
        self.playing = True
        self.skip_notes = 0
        self._ctrl_pending = False
        self.freeze_note = False
        self.hold_star = True
        self._pedal_generation = 0
        self._pedal_pressed_generation = 1
        self._pedal_released_at = None
        self.auto_play_no_pedal = False
        self.bpm = 120
        self.speed = 1.0
        self._current_chord_ctrl = False
        self.mode = 0
        self._force_release_all = False
        self.restart_request = False
        self.skip_request = 0
        self.press_result = {"q": {"delay": 0}}
        self.calls = []
        self.stop_event = stop_event
        self.stop_on_gui = False
        self.stop_on_frozen = True
        self.stop_on_pedal_wait = False
        self.stop_on_wait_until = False
        self.raise_on_overlay = False

    def _consume_restart_request(self):
        value, self.restart_request = self.restart_request, False
        return value

    def _consume_skip_request(self):
        value, self.skip_request = self.skip_request, 0
        return value

    def _update_overlay_notes(self):
        self.calls.append(("overlay",))
        if self.raise_on_overlay:
            self.raise_on_overlay = False
            raise RuntimeError("overlay failure")

    def _release_active_chord(self, chord, *, ctrl):
        self.calls.append(("release_chord", tuple(chord), ctrl))

    def _release_ctrl(self):
        self.calls.append(("release_ctrl",))

    def release_all(self):
        self.calls.append(("release_all",))

    def _handle_transpose(self, target):
        self.calls.append(("transpose", target))
        if target is not None:
            self.current_transpose = target

    def _gui_update(self):
        self.calls.append(("gui",))
        if self.stop_on_gui and self.stop_event is not None:
            self.stop_event.set()

    def _log_play_end(self):
        self.calls.append(("play_end",))

    def _frozen_loop(self, chord, no_ctrl, with_ctrl):
        self.calls.append(("frozen", tuple(chord), tuple(no_ctrl), tuple(with_ctrl)))
        if self.stop_on_frozen and self.stop_event is not None:
            self.stop_event.set()

    def _get_pedal_release_time(self, generation):
        self.calls.append(("pedal_release_time", generation))

    def _record_event(self, chord, action, ctrl=False):
        self.calls.append(("record", tuple(chord), action, ctrl))

    def _press_chord_groups(self, no_ctrl, with_ctrl, *, pedal_bound, cancel_fn=None):
        self.calls.append(("press", tuple(no_ctrl), tuple(with_ctrl), pedal_bound))
        return self.press_result

    def _wait_pedal_release(self, timeout=10.0, cancel_fn=None):
        self.calls.append(("wait_pedal", timeout))
        if self.stop_on_pedal_wait and self.stop_event is not None:
            self.stop_event.set()
        if cancel_fn is None or not cancel_fn():
            self.hold_star = False
            self._pedal_generation += 1

    def _wait_until(self, deadline, cancelled):
        self.calls.append(("wait_until", deadline, cancelled()))
        if self.stop_on_wait_until and self.stop_event is not None:
            self.stop_event.set()

    def _release_chord_with_delays(self, delays, *, release_origin, cancel_fn=None):
        self.calls.append(("release_delays", tuple(delays), release_origin))


def _event():
    return Event()


def _sleep_until_requested(monkeypatch, stop_event, *, trigger_seconds):
    def fake_sleep(seconds):
        if seconds == trigger_seconds:
            stop_event.set()

    monkeypatch.setattr(playback.time, "sleep", fake_sleep)


def test_timed_notation_is_delegated_without_entering_character_playback(monkeypatch):
    stop_event = _event()
    host = FakeHost(song=f"{TIMED_MARKER}q", stop_event=stop_event)
    _sleep_until_requested(monkeypatch, stop_event, trigger_seconds=0.1)

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert not any(call[0] == "overlay" for call in host.calls)
    assert host.calls.count(("release_ctrl",)) == 1
    assert host.calls.count(("release_all",)) == 1


def test_playback_mode_releases_ctrl_and_waits_for_playback_owner(monkeypatch):
    stop_event = _event()
    host = FakeHost(stop_event=stop_event)
    host.is_playback = True
    _sleep_until_requested(monkeypatch, stop_event, trigger_seconds=0.05)

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert host.calls.count(("release_ctrl",)) == 2
    assert ("overlay",) not in host.calls


def test_restart_resets_position_progress_and_transpose(monkeypatch):
    stop_event = _event()
    host = FakeHost(stop_event=stop_event)
    host.note_index = 7
    host.frozen_note_index = 5
    host.progress = 72
    host.current_transpose = 4
    host.restart_request = True

    def consume_restart():
        stop_event.set()
        return True

    host._consume_restart_request = consume_restart

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert (host.note_index, host.frozen_note_index, host.progress) == (0, 0, 0)
    assert ("transpose", 0) in host.calls
    assert ("release_all",) in host.calls


def test_end_of_song_sets_full_progress_restores_transpose_and_logs(monkeypatch):
    stop_event = _event()
    host = FakeHost(song="q", stop_event=stop_event)
    host.note_index = len(host.song)
    host.current_transpose = 3
    _sleep_until_requested(monkeypatch, stop_event, trigger_seconds=0.3)

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert host.playing is False
    assert host.progress == 100
    assert ("play_end",) in host.calls
    assert ("transpose", 0) in host.calls
    assert ("release_ctrl",) in host.calls


def test_skip_request_moves_to_a_valid_note_and_refreshes_the_ui(monkeypatch):
    stop_event = _event()
    host = FakeHost(song="q w e", stop_event=stop_event)
    host.skip_request = 2
    host.stop_on_gui = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert host.note_index > 0
    assert host.song[host.note_index] == "w"
    assert ("gui",) in host.calls


def test_ctrl_marker_is_consumed_before_the_next_note(monkeypatch):
    stop_event = _event()
    host = FakeHost(song="~", stop_event=stop_event)
    host.stop_on_gui = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert host._ctrl_pending is True
    assert host.note_index == 1


def test_transpose_marker_applies_target_and_advances_past_marker(monkeypatch):
    stop_event = _event()
    song = f"{TRANSPOSE_START}5{TRANSPOSE_END}"
    host = FakeHost(song=song, stop_event=stop_event)
    host.stop_on_gui = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert ("transpose", 5) in host.calls
    assert host.current_transpose == 5
    assert host.note_index == len(song)
    assert host.progress == 100


def test_freeze_mode_enters_manual_chord_loop_without_pressing_automatically(monkeypatch):
    stop_event = _event()
    host = FakeHost(stop_event=stop_event)
    host.freeze_note = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert ("frozen", ("q",), ("q",), ()) in host.calls
    assert not any(call[0] == "press" for call in host.calls)


def test_pedal_bound_chord_uses_pedal_release_instead_of_bpm_timer(monkeypatch):
    stop_event = _event()
    host = FakeHost(stop_event=stop_event)
    host.stop_on_pedal_wait = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert ("press", ("q",), (), True) in host.calls
    assert any(call[0] == "wait_pedal" for call in host.calls)
    assert any(call[0] == "release_chord" for call in host.calls)
    assert not any(call[0] == "wait_until" for call in host.calls)


def test_no_pedal_mode_separates_note_tap_from_the_remaining_beat(monkeypatch):
    stop_event = _event()
    host = FakeHost(stop_event=stop_event)
    host.hold_star = False
    host.auto_play_no_pedal = True
    host.stop_on_wait_until = True
    monkeypatch.setattr(playback, "no_pedal_timing", lambda _bpm, _speed: (1.0, 0.1))
    monkeypatch.setattr(playback.time, "perf_counter", lambda: 10.0)

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    deadlines = [call[1] for call in host.calls if call[0] == "wait_until"]
    assert deadlines == pytest.approx([10.1, 11.0])
    assert any(call[0] == "release_chord" for call in host.calls)
    assert not any(call[0] == "wait_pedal" for call in host.calls)


def test_playback_loop_recovers_from_overlay_error_and_releases_controls(monkeypatch):
    stop_event = _event()
    host = FakeHost(stop_event=stop_event)
    host.raise_on_overlay = True
    _sleep_until_requested(monkeypatch, stop_event, trigger_seconds=0.05)

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert host.calls.count(("release_ctrl",)) >= 2
    assert ("release_all",) in host.calls


def test_delayed_mode_pedal_release_ignores_randomized_key_up_timing(monkeypatch):
    stop_event = _event()
    host = FakeHost(stop_event=stop_event)
    host.mode = 2
    host.stop_on_pedal_wait = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert ("press", ("q",), (), True) in host.calls
    assert any(call[0] == "wait_pedal" for call in host.calls)
    assert any(call[0] == "release_chord" for call in host.calls)
    assert not any(call[0] == "release_delays" for call in host.calls)
    assert not any(call[0] == "wait_until" for call in host.calls)



def test_switching_from_pedal_to_auto_releases_current_chord_and_uses_bpm_for_next():
    stop_event = _event()
    host = FakeHost(song="q w", stop_event=stop_event)
    host.auto_play_no_pedal = False
    host.hold_star = True
    original_press = host._press_chord_groups

    def press_then_switch(no_ctrl, with_ctrl, *, pedal_bound, cancel_fn=None):
        host.press_result = {no_ctrl[0]: {"delay": 0}} if no_ctrl else {}
        result = original_press(
            no_ctrl, with_ctrl, pedal_bound=pedal_bound, cancel_fn=cancel_fn
        )
        if no_ctrl == ["q"]:
            host.auto_play_no_pedal = True
        return result

    host._press_chord_groups = press_then_switch
    host.stop_on_wait_until = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    presses = [call for call in host.calls if call[0] == "press"]
    assert presses[0] == ("press", ("q",), (), True)
    assert presses[1] == ("press", ("w",), (), False)
    assert sum(call[0] == "wait_pedal" for call in host.calls) == 1
    assert any(call[0] == "wait_until" for call in host.calls)


def test_automatic_mode_ignores_a_physically_held_pedal():
    stop_event = _event()
    host = FakeHost(song="q", stop_event=stop_event)
    host.auto_play_no_pedal = True
    host.hold_star = True
    host.stop_on_wait_until = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    presses = [call for call in host.calls if call[0] == "press"]
    assert presses == [("press", ("q",), (), False)]
    assert not any(call[0] == "wait_pedal" for call in host.calls)
    assert any(call[0] == "wait_until" for call in host.calls)


def test_switching_from_auto_to_pedal_during_random_note_start_retries_same_note(
    monkeypatch,
):
    stop_event = _event()
    host = FakeHost(song="q", stop_event=stop_event)
    host.auto_play_no_pedal = True
    host.hold_star = False
    first_attempt = True
    attempts = []

    def press_chord(no_ctrl, with_ctrl, *, pedal_bound, cancel_fn=None):
        nonlocal first_attempt
        attempts.append((tuple(no_ctrl), pedal_bound))
        if first_attempt:
            first_attempt = False
            host.auto_play_no_pedal = False
            return {}
        host.press_result = {no_ctrl[0]: {"delay": 0}}
        return host.press_result

    host._press_chord_groups = press_chord

    def pedal_down(_seconds):
        host.hold_star = True
        host._pedal_generation += 1

    monkeypatch.setattr(playback.time, "sleep", pedal_down)
    host.stop_on_pedal_wait = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert attempts == [(("q",), False), (("q",), True)]
    assert any(call[0] == "wait_pedal" for call in host.calls)



def test_switching_from_pedal_mode_to_auto_mode_unblocks_following_chords():
    stop_event = _event()
    host = FakeHost(song="q w", stop_event=stop_event)
    host.auto_play_no_pedal = False
    host.hold_star = True
    original_press = host._press_chord_groups

    def press_then_switch(no_ctrl, with_ctrl, *, pedal_bound, cancel_fn=None):
        host.press_result = {no_ctrl[0]: {"delay": 0}} if no_ctrl else {}
        result = original_press(
            no_ctrl, with_ctrl, pedal_bound=pedal_bound, cancel_fn=cancel_fn
        )
        if no_ctrl == ["q"]:
            host.auto_play_no_pedal = True
        return result

    host._press_chord_groups = press_then_switch
    host.stop_on_wait_until = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    presses = [call for call in host.calls if call[0] == "press"]
    assert presses[0] == ("press", ("q",), (), True)
    assert presses[1] == ("press", ("w",), (), False)
    assert sum(call[0] == "wait_pedal" for call in host.calls) == 1
    assert any(call[0] == "wait_until" for call in host.calls)


def test_auto_mode_ignores_a_physically_held_pedal():
    stop_event = _event()
    host = FakeHost(song="q", stop_event=stop_event)
    host.auto_play_no_pedal = True
    host.hold_star = True
    host.stop_on_wait_until = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    presses = [call for call in host.calls if call[0] == "press"]
    assert presses == [("press", ("q",), (), False)]
    assert not any(call[0] == "wait_pedal" for call in host.calls)
    assert any(call[0] == "wait_until" for call in host.calls)


def test_switching_from_auto_to_pedal_before_random_chord_starts_retries_same_note(
    monkeypatch,
):
    stop_event = _event()
    host = FakeHost(song="q", stop_event=stop_event)
    host.auto_play_no_pedal = True
    host.hold_star = False
    first_attempt = True
    attempts = []

    def press_chord(no_ctrl, with_ctrl, *, pedal_bound, cancel_fn=None):
        nonlocal first_attempt
        attempts.append((tuple(no_ctrl), pedal_bound))
        if first_attempt:
            first_attempt = False
            host.auto_play_no_pedal = False
            return {}
        host.press_result = {no_ctrl[0]: {"delay": 0}}
        return host.press_result

    host._press_chord_groups = press_chord

    def pedal_down(_seconds):
        host.hold_star = True
        host._pedal_generation += 1

    monkeypatch.setattr(playback.time, "sleep", pedal_down)
    host.stop_on_pedal_wait = True

    playback.SongPlaybackService.run(host, stop_event=stop_event)

    assert attempts == [(("q",), False), (("q",), True)]
    assert any(call[0] == "wait_pedal" for call in host.calls)

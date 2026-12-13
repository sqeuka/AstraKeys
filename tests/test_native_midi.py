from __future__ import annotations

import pytest

from astrakeys_core import native_midi
from astrakeys_core.midi import recording_events_to_midi_notes


def test_native_midi_adapter_falls_back_when_the_library_is_missing(monkeypatch):
    monkeypatch.setattr(native_midi.native_playback, "_NATIVE_LIBRARY", None)

    assert recording_events_to_midi_notes(
        [
            {"time": 3.0, "key": "q", "action": "press"},
            {"time": 3.5, "key": "q", "action": "release"},
        ]
    ) == [(53, 0.0, 0.5, 100)]


def test_native_midi_adapter_converts_press_release_chords_when_available():
    if native_midi._library_function() is None:
        pytest.skip("Rust MIDI conversion function is not built in this environment")

    assert recording_events_to_midi_notes(
        [
            {"time": 5.0, "key": "qw", "action": "press"},
            {"time": 5.2, "key": "qw", "action": "release"},
        ]
    ) == [(53, 0.0, 0.2, 100), (55, 0.0, 0.2, 100)]


def test_native_midi_adapter_keeps_ctrl_pitch_adjustment():
    if native_midi._library_function() is None:
        pytest.skip("Rust MIDI conversion function is not built in this environment")

    assert recording_events_to_midi_notes(
        [
            {"time": 0.0, "key": "Q", "action": "press", "ctrl": True},
            {"time": 0.4, "key": "Q", "action": "release", "ctrl": True},
        ]
    ) == [(55, 0.0, 0.4, 100)]


def test_native_midi_adapter_retains_legacy_release_only_recordings():
    if native_midi._library_function() is None:
        pytest.skip("Rust MIDI conversion function is not built in this environment")

    assert recording_events_to_midi_notes(
        [
            {"time": 1.5, "key": "q", "action": "release", "duration": 0.5},
        ]
    ) == [(53, 0.0, 0.5, 100)]


def test_native_midi_adapter_closes_repeated_presses_and_unreleased_notes():
    if native_midi._library_function() is None:
        pytest.skip("Rust MIDI conversion function is not built in this environment")

    notes = recording_events_to_midi_notes(
        [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.2, "key": "q", "action": "press"},
            {"time": 0.5, "key": "q", "action": "release"},
            {"time": 1.0, "key": "w", "action": "press"},
        ]
    )
    assert notes == [
        (53, 0.0, 0.2, 100),
        (53, 0.2, 0.3, 100),
        (55, 1.0, 0.25, 100),
    ]

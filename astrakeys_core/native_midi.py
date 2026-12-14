"""Recording-event conversion into MIDI note tuples.

The platform-neutral pairing/expansion loop can run in the optional Rust
library. Python still validates and normalizes application event dictionaries,
maps piano keys to MIDI pitches, and remains the full compatibility fallback.
"""

from __future__ import annotations

import ctypes
import math
from typing import Any

from . import native_playback
from .notes import key_to_midi


class _MidiInputEvent(ctypes.Structure):
    _fields_ = [
        ("relative_seconds", ctypes.c_double),
        ("legacy_duration_seconds", ctypes.c_double),
        ("source_order", ctypes.c_uint64),
        ("chord_id", ctypes.c_uint64),
        ("pitch", ctypes.c_int16),
        ("action", ctypes.c_uint8),
    ]


class _MidiOutputNote(ctypes.Structure):
    _fields_ = [
        ("pitch", ctypes.c_int16),
        ("start_seconds", ctypes.c_double),
        ("duration_seconds", ctypes.c_double),
        ("velocity", ctypes.c_uint8),
    ]


def _library_function():
    library = native_playback._NATIVE_LIBRARY
    if library is None:
        return None
    try:
        function = library.astrakeys_convert_recording_midi
        function.argtypes = [
            ctypes.POINTER(_MidiInputEvent),
            ctypes.c_size_t,
            ctypes.c_uint8,
            ctypes.POINTER(_MidiOutputNote),
            ctypes.c_size_t,
        ]
        function.restype = ctypes.c_int64
        return function
    except (AttributeError, OSError, TypeError, ValueError):
        return None



def native_midi_available() -> bool:
    """Return whether the optional Rust MIDI conversion symbol is available."""
    return _library_function() is not None


def convert_recording_events(events) -> list[tuple[int, float, float, int]] | None:
    """Convert supported recording events in Rust, or return None for fallback.

    Input normalization intentionally mirrors the long-standing Python
    converter. Unsupported or unusual payloads select the original code path
    rather than risking a behavior change in old user recordings.
    """
    function = _library_function()
    if function is None:
        return None

    try:
        source_events = list(events)
    except TypeError:
        return None
    if not source_events:
        return []

    valid: list[tuple[float, int, dict[str, Any], str]] = []
    for order, event in enumerate(source_events):
        if not isinstance(event, dict):
            continue
        action = event.get("action")
        if action not in ("press", "release"):
            continue
        try:
            event_time = float(event["time"])
        except (KeyError, TypeError, ValueError):
            continue
        event_time = max(0.0, event_time)
        if not math.isfinite(event_time):
            return None
        valid.append((event_time, order, event, action))

    if not valid:
        return []

    # Match the original converter's stable sort using unrounded timestamps.
    valid.sort(key=lambda item: item[0])
    has_press = any(action == "press" for _, _, _, action in valid)
    chord_ids: dict[str, int] = {}
    prepared: list[_MidiInputEvent] = []

    if has_press:
        min_time = min(
            event_time
            for event_time, _, _, action in valid
            if action == "press"
        )
        for source_order, (event_time, _order, event, action) in enumerate(valid):
            chord = event.get("key", "")
            if not isinstance(chord, str) or not chord:
                continue
            pitches = [
                pitch
                for pitch in (key_to_midi(char) for char in chord)
                if pitch is not None
            ]
            if event.get("ctrl"):
                pitches = [min(127, pitch + 1) for pitch in pitches]
            if not pitches:
                continue
            chord_id = chord_ids.setdefault(chord, len(chord_ids) + 1)
            relative_time = round(max(0.0, event_time - min_time), 4)
            for pitch in pitches:
                prepared.append(
                    _MidiInputEvent(
                        relative_time,
                        0.0,
                        source_order,
                        chord_id,
                        pitch,
                        1 if action == "press" else 2,
                    )
                )
        legacy_mode = 0
    else:
        releases: list[tuple[float, int, dict[str, Any], float]] = []
        for event_time, _order, event, _action in valid:
            try:
                duration = float(event.get("duration", 0.2))
            except (TypeError, ValueError):
                duration = 0.2
            if not math.isfinite(duration):
                return None
            duration = round(max(0.05, duration), 4)
            releases.append((event_time, _order, event, duration))

        min_time = min(
            max(0.0, event_time - duration)
            for event_time, _, _, duration in releases
        )
        for source_order, (event_time, _order, event, duration) in enumerate(releases):
            chord = event.get("key", "")
            if not isinstance(chord, str):
                continue
            start_time = round(max(0.0, event_time - duration - min_time), 4)
            pitches = [
                pitch
                for pitch in (key_to_midi(char) for char in chord)
                if pitch is not None
            ]
            if event.get("ctrl"):
                pitches = [min(127, pitch + 1) for pitch in pitches]
            for pitch in pitches:
                prepared.append(
                    _MidiInputEvent(start_time, duration, source_order, 0, pitch, 2)
                )
        legacy_mode = 1

    if not prepared:
        return []

    input_array = (_MidiInputEvent * len(prepared))(*prepared)
    output_array = (_MidiOutputNote * len(prepared))()
    try:
        count = function(
            input_array,
            len(prepared),
            legacy_mode,
            output_array,
            len(prepared),
        )
        if count < 0 or count > len(prepared):
            return None
        return [
            (
                int(output_array[index].pitch),
                round(float(output_array[index].start_seconds), 4),
                round(float(output_array[index].duration_seconds), 4),
                int(output_array[index].velocity),
            )
            for index in range(count)
        ]
    except (OverflowError, TypeError, ValueError, OSError):
        return None

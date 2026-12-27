"""Composition serialization helpers for the visual piano-roll editor."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

from .notes import (
    SHIFT_SYMBOL_MAP,
    TIMED_MARKER,
    is_valid_key,
    key_to_midi,
)


MAX_COMPOSITION_BEATS = 100_000.0


def validate_no_same_key_overlaps(
    notes: Iterable[Mapping[str, Any]],
) -> None:
    """Reject intervals that overlap on the same physical piano key."""
    intervals: dict[str, list[tuple[float, float, int]]] = {}
    for index, note in enumerate(notes):
        key = note.get("key")
        if not isinstance(key, str):
            continue
        try:
            start = float(note.get("start", 0))
            duration = float(note.get("duration", 1))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("note timing must be numeric") from exc
        end = start + duration
        if (
            not math.isfinite(start)
            or not math.isfinite(duration)
            or not math.isfinite(end)
            or start < 0
            or duration <= 0
            or start > MAX_COMPOSITION_BEATS
            or end > MAX_COMPOSITION_BEATS
        ):
            raise ValueError("note timing is outside the supported range")
        physical_key = SHIFT_SYMBOL_MAP.get(key, key.lower())
        intervals.setdefault(physical_key, []).append((start, end, index))

    for key, key_intervals in intervals.items():
        key_intervals.sort(key=lambda item: (item[0], item[1], item[2]))
        previous_end = -math.inf
        for start, end, _index in key_intervals:
            if start < previous_end - 1e-9:
                raise ValueError(
                    f"note {key!r} overlaps another note on the same key"
                )
            previous_end = max(previous_end, end)


def serialize_composition(
    notes: Iterable[Mapping[str, Any]],
    *,
    bpm: int,
) -> str:
    """Serialize editor note blocks into AstraKeys' timed press/release format."""
    source_notes = list(notes)
    validate_no_same_key_overlaps(source_notes)
    tempo = int(bpm)
    if not 20 <= tempo <= 400:
        raise ValueError("bpm must be between 20 and 400")
    beat_ms = 60_000.0 / tempo
    events: list[tuple[float, int, str]] = []

    for note in source_notes:
        key = note.get("key")
        if not is_valid_key(key) or key_to_midi(key) is None:
            raise ValueError(f"unsupported piano key: {key!r}")
        try:
            start = float(note.get("start", 0))
            duration = float(note.get("duration", 1))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("note timing must be numeric") from exc
        if not math.isfinite(start) or not math.isfinite(duration):
            raise ValueError("note timing must be finite")
        end = start + duration
        if (
            start < 0
            or duration <= 0
            or not math.isfinite(end)
            or start > MAX_COMPOSITION_BEATS
            or end > MAX_COMPOSITION_BEATS
        ):
            raise ValueError("note timing is outside the supported range")

        press_ms = round(start * beat_ms, 1)
        release_ms = round(end * beat_ms, 1)
        # On a shared timestamp, release an old note before starting the next
        # instance of the same key.
        events.append((press_ms, 1, key))
        events.append((release_ms, 0, key))

    events.sort(key=lambda event: (event[0], event[1], event[2]))
    if not events:
        return ""

    # Keep the full tenth-millisecond precision even for long songs.
    # General format (:g) switches to six significant digits and silently
    # rounds large timestamps, which breaks exact timed playback on long pieces.
    tokens = [
        f"{key} {{{time_ms:.1f}ms {'release' if action == 0 else 'press'}}}"
        for time_ms, action, key in events
    ]
    return TIMED_MARKER + " ".join(tokens)



def composition_to_midi_notes(
    notes: Iterable[Mapping[str, Any]],
) -> list[tuple[int, float, float, int]]:
    """Convert editor notes to (pitch, start_beats, duration_beats, velocity)."""
    source_notes = list(notes)
    validate_no_same_key_overlaps(source_notes)
    result: list[tuple[int, float, float, int]] = []
    for note in source_notes:
        key = note.get("key")
        pitch = key_to_midi(key) if isinstance(key, str) else None
        if pitch is None:
            raise ValueError(f"unsupported piano key: {key!r}")
        try:
            start = float(note.get("start", 0))
            duration = float(note.get("duration", 1))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("note timing must be numeric") from exc
        if (
            not math.isfinite(start)
            or not math.isfinite(duration)
            or start < 0
            or duration <= 0
            or start + duration > MAX_COMPOSITION_BEATS
            or not math.isfinite(start + duration)
            or start > MAX_COMPOSITION_BEATS
        ):
            raise ValueError("note timing is outside the supported range")
        result.append((pitch, start, duration, 100))
    return sorted(result, key=lambda item: (item[1], item[0]))

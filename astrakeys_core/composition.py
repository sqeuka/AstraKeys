"""Composition serialization helpers for the visual piano-roll editor."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

from .notes import TIMED_MARKER, is_valid_key, key_to_midi


def serialize_composition(
    notes: Iterable[Mapping[str, Any]],
    *,
    bpm: int,
) -> str:
    """Serialize editor note blocks into AstraKeys' timed press/release format."""
    tempo = int(bpm)
    if not 20 <= tempo <= 400:
        raise ValueError("bpm must be between 20 and 400")
    beat_ms = 60_000.0 / tempo
    events: list[tuple[float, int, str]] = []

    for note in notes:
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
        if start < 0 or duration <= 0 or start > 100_000:
            raise ValueError("note timing is outside the supported range")

        press_ms = round(start * beat_ms, 1)
        release_ms = round((start + duration) * beat_ms, 1)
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
    result: list[tuple[int, float, float, int]] = []
    for note in notes:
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
            or start > 100_000
        ):
            raise ValueError("note timing is outside the supported range")
        result.append((pitch, start, duration, 100))
    return sorted(result, key=lambda item: (item[1], item[0]))

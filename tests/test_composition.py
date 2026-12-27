from __future__ import annotations

import pytest

from astrakeys_core.composition import (
    composition_to_midi_notes,
    serialize_composition,
)
from astrakeys_core.notes import TIMED_MARKER, parse_timed_note_text


def test_serialize_composition_produces_paired_timed_events():
    result = serialize_composition(
        [{"key": "q", "start": 0, "duration": 1}],
        bpm=120,
    )

    assert result.startswith(TIMED_MARKER)
    parsed = parse_timed_note_text(result[len(TIMED_MARKER):])
    assert parsed is not None
    assert parsed == [
        {"time": 0.0, "key": "q", "action": "press", "ctrl": False},
        {"time": 0.5, "key": "q", "action": "release", "ctrl": False},
    ]


def test_serialize_composition_preserves_chords_and_overlapping_notes():
    result = serialize_composition(
        [
            {"key": "q", "start": 0, "duration": 2},
            {"key": "e", "start": 0, "duration": 1},
            {"key": "w", "start": 1, "duration": 1},
        ],
        bpm=120,
    )
    parsed = parse_timed_note_text(result[len(TIMED_MARKER):])

    assert parsed is not None
    assert [(event["time"], event["key"], event["action"]) for event in parsed] == [
        (0.0, "e", "press"),
        (0.0, "q", "press"),
        (0.5, "e", "release"),
        (0.5, "w", "press"),
        (1.0, "q", "release"),
        (1.0, "w", "release"),
    ]


@pytest.mark.parametrize("bpm", [0, 19, 401])
def test_serialize_composition_rejects_invalid_tempo(bpm):
    with pytest.raises(ValueError):
        serialize_composition([{"key": "q", "start": 0, "duration": 1}], bpm=bpm)


def test_serialize_composition_rejects_invalid_note_and_timing():
    with pytest.raises(ValueError):
        serialize_composition([{"key": "?"}], bpm=120)
    with pytest.raises(ValueError):
        serialize_composition([{"key": "q", "start": float("nan")}], bpm=120)


def test_serialize_composition_rejects_overlapping_same_key_notes():
    notes = [
        {"key": "q", "start": 0.0, "duration": 1.0},
        {"key": "q", "start": 0.5, "duration": 1.0},
    ]
    with pytest.raises(ValueError, match="overlaps another note"):
        serialize_composition(notes, bpm=120)


@pytest.mark.parametrize(
    ("first_key", "second_key"),
    [("q", "Q"), ("1", "!"), ("-", "_"), ("/", "?")],
)
def test_serialize_composition_rejects_overlapping_shifted_aliases(
    first_key, second_key
):
    notes = [
        {"key": first_key, "start": 0.0, "duration": 1.0},
        {"key": second_key, "start": 0.5, "duration": 1.0},
    ]
    with pytest.raises(ValueError, match="overlaps another note"):
        serialize_composition(notes, bpm=120)


def test_serialize_composition_allows_adjacent_same_key_notes():
    result = serialize_composition(
        [
            {"key": "q", "start": 0.0, "duration": 1.0},
            {"key": "q", "start": 1.0, "duration": 0.5},
        ],
        bpm=120,
    )
    parsed = parse_timed_note_text(result[len(TIMED_MARKER):])
    assert parsed is not None
    assert [
        (event["time"], event["action"])
        for event in parsed
        if event["key"] == "q"
    ] == [
        (0.0, "press"),
        (0.5, "release"),
        (0.5, "press"),
        (0.75, "release"),
    ]


def test_serialize_composition_returns_empty_text_for_no_notes():
    assert serialize_composition([], bpm=120) == ""


def test_composition_converts_to_midi_note_tuples_in_beat_units():
    result = composition_to_midi_notes([
        {"key": "q", "start": 0.0, "duration": 0.5},
        {"key": "Q", "start": 1.0, "duration": 2.0},
    ])

    assert result == [
        (53, 0.0, 0.5, 100),
        (54, 1.0, 2.0, 100),
    ]


def test_composition_to_midi_notes_rejects_unmapped_keys():
    with pytest.raises(ValueError):
        composition_to_midi_notes([{"key": "?"}])


def test_composition_to_midi_notes_rejects_overlapping_same_physical_key():
    with pytest.raises(ValueError, match="overlaps another note"):
        composition_to_midi_notes(
            [
                {"key": "q", "start": 0.0, "duration": 1.0},
                {"key": "Q", "start": 0.5, "duration": 1.0},
            ]
        )


@pytest.mark.parametrize(
    "notes",
    [
        [{"key": "q", "start": 0.0, "duration": float("inf")}],
        [{"key": "q", "start": 99_999.0, "duration": 2.0}],
        [{"key": "q", "start": 1e308, "duration": 1e308}],
    ],
)
def test_composition_exports_reject_non_finite_or_out_of_range_end_times(notes):
    with pytest.raises(ValueError, match="timing"):
        serialize_composition(notes, bpm=120)
    with pytest.raises(ValueError, match="timing"):
        composition_to_midi_notes(notes)


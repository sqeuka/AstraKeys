from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from astrakeys_core.composition import composition_to_midi_notes, serialize_composition
from astrakeys_core.notes import (
    MAX_TIMED_EVENT_MS,
    ROBLOX_KEYS,
    SHIFT_SYMBOL_MAP,
    TIMED_MARKER,
    key_to_midi,
    parse_timed_note_text,
)

PIANO_KEYS = tuple(
    key for key in ROBLOX_KEYS if key_to_midi(key) is not None
)

NOTE_SPECS = st.lists(
    st.tuples(
        st.sampled_from(PIANO_KEYS),
        st.integers(min_value=0, max_value=10_000),
        st.integers(min_value=1, max_value=1_000),
    ),
    min_size=1,
    max_size=20,
    unique_by=lambda item: SHIFT_SYMBOL_MAP.get(item[0], item[0].lower()),
)


@settings(max_examples=150, deadline=None, derandomize=True)
@given(text=st.text(max_size=300))
def test_timed_parser_never_emits_non_finite_or_out_of_range_times(text: str):
    events = parse_timed_note_text(text)

    if events is None:
        return

    maximum_seconds = MAX_TIMED_EVENT_MS / 1000.0
    for event in events:
        assert math.isfinite(event["time"])
        assert 0.0 <= event["time"] <= maximum_seconds
        assert event["action"] in {"press", "release"}
        assert event["key"]
        assert all(key in ROBLOX_KEYS for key in event["key"])
        assert isinstance(event["ctrl"], bool)


def test_timed_parser_ignores_numeric_overflow_in_one_token():
    huge_timestamp = "9" * 400

    assert parse_timed_note_text(f"q {{{huge_timestamp}ms press}}") is None

    events = parse_timed_note_text(
        f"q {{{huge_timestamp}ms press}} w {{100ms press}}"
    )
    assert events is not None
    assert [(event["key"], event["action"]) for event in events] == [
        ("w", "press"),
        ("w", "release"),
    ]
    assert all(math.isfinite(event["time"]) for event in events)


def test_timed_parser_caps_an_implicit_release_at_the_supported_time_limit():
    events = parse_timed_note_text(
        f"q {{{MAX_TIMED_EVENT_MS}ms press}}"
    )

    assert events is not None
    assert [event["action"] for event in events] == ["press", "release"]
    assert [event["time"] for event in events] == [86_400.0, 86_400.0]


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan"), "invalid", None])
@pytest.mark.parametrize("argument", ["default_gap_ms", "hold_ms"])
def test_timed_parser_rejects_invalid_timing_defaults(argument: str, value):
    kwargs = {argument: value}

    with pytest.raises(ValueError, match="finite positive numbers"):
        parse_timed_note_text("q", **kwargs)


def test_timed_parser_keeps_inferred_pre_anchor_events_non_negative():
    events = parse_timed_note_text("q w e {0ms press}")

    assert events is not None
    assert all(event["time"] >= 0 for event in events)
    assert min(event["time"] for event in events) == 0


def test_timed_parser_bounds_extrapolated_events_after_the_last_anchor():
    events = parse_timed_note_text(
        f"q {{{MAX_TIMED_EVENT_MS}ms press}} w"
    )

    assert events is not None
    assert all(event["time"] <= MAX_TIMED_EVENT_MS / 1000 for event in events)


@pytest.mark.parametrize("value", [None, 42, [], {}])
def test_timed_parser_returns_none_for_non_text_inputs(value):
    assert parse_timed_note_text(value) is None


@settings(max_examples=120, deadline=None, derandomize=True)
@given(
    bpm=st.integers(min_value=20, max_value=400),
    specs=NOTE_SPECS,
)
def test_generated_compositions_round_trip_through_timed_notation(bpm, specs):
    notes = [
        {"key": key, "start": start / 100, "duration": duration / 100}
        for key, start, duration in specs
    ]

    encoded = serialize_composition(notes, bpm=bpm)
    assert encoded.startswith(TIMED_MARKER)

    parsed = parse_timed_note_text(encoded[len(TIMED_MARKER):])
    assert parsed is not None
    assert len(parsed) == len(notes) * 2

    beat_ms = 60_000.0 / bpm
    for key, start, duration in (
        (note["key"], note["start"], note["duration"]) for note in notes
    ):
        key_events = [event for event in parsed if event["key"] == key]
        assert [event["action"] for event in key_events] == ["press", "release"]

        expected_start = round(round(start * beat_ms, 1) / 1000.0, 4)
        expected_end = round(
            round((start + duration) * beat_ms, 1) / 1000.0,
            4,
        )
        assert key_events[0]["time"] == pytest.approx(expected_start, abs=0.00005)
        assert key_events[1]["time"] == pytest.approx(expected_end, abs=0.00005)


@settings(max_examples=100, deadline=None, derandomize=True)
@given(specs=NOTE_SPECS)
def test_composition_midi_conversion_preserves_pitch_and_beat_values(specs):
    notes = [
        {"key": key, "start": start / 100, "duration": duration / 100}
        for key, start, duration in specs
    ]

    converted = composition_to_midi_notes(notes)

    assert len(converted) == len(notes)
    expected = sorted(
        [
            (key_to_midi(note["key"]), note["start"], note["duration"], 100)
            for note in notes
        ],
        key=lambda item: (item[1], item[0]),
    )
    assert converted == expected


@pytest.mark.parametrize("bpm", [float("inf"), float("nan"), "not-a-tempo", None])
def test_composition_serializer_rejects_non_integer_or_non_finite_tempo(bpm):
    with pytest.raises((TypeError, ValueError, OverflowError)):
        serialize_composition([{"key": "q"}], bpm=bpm)

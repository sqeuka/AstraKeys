from __future__ import annotations

import time

import pytest

from astrakeys_core import native_playback


def test_native_library_is_optional_and_reports_its_status(monkeypatch):
    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)

    assert native_playback.native_library_available() is False
    assert native_playback.schedule_timed_events(
        [(0.0, "a", "press", False)],
        speed=1.0,
        limit_seconds=0.0,
    ) is None
    assert native_playback.spin_wait_ns(100_000) is False


def test_rust_scheduler_rebases_events_and_preserves_simultaneous_order():
    if not native_playback.native_library_available():
        pytest.skip("Rust playback library is not built in this environment")

    result = native_playback.schedule_timed_events(
        [
            (4.0, "a", "press", False),
            (4.0, "b", "release", True),
            (5.0, "c", "press", False),
        ],
        speed=2.0,
        limit_seconds=0.0,
    )

    assert result == [
        (0.0, "a", "press", False),
        (0.0, "b", "release", True),
        (0.5, "c", "press", False),
    ]


def test_rust_scheduler_applies_the_playback_limit():
    if not native_playback.native_library_available():
        pytest.skip("Rust playback library is not built in this environment")

    result = native_playback.schedule_timed_events(
        [
            (0.0, "a", "press", False),
            (1.9, "b", "press", False),
            (2.1, "c", "press", False),
        ],
        speed=2.0,
        limit_seconds=1.0,
    )

    assert result == [
        (0.0, "a", "press", False),
        (0.95, "b", "press", False),
    ]


def test_rust_short_wait_returns_after_requested_window():
    if not native_playback.native_library_available():
        pytest.skip("Rust playback library is not built in this environment")

    started = time.perf_counter()
    assert native_playback.spin_wait_ns(100_000) is True
    assert time.perf_counter() - started >= 0.0001


def test_rust_short_wait_refuses_long_uninterruptible_spins():
    assert native_playback.spin_wait_ns(
        native_playback.MAX_NATIVE_SPIN_NS + 1
    ) is False

def test_timed_schedule_remains_functional_when_native_library_is_missing(monkeypatch):
    from astrakeys_core.playback import build_timed_playback_schedule

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    scheduled = build_timed_playback_schedule(
        [
            {"time": 2.0, "key": "q", "action": "press"},
            {"time": 3.0, "key": "q", "action": "release"},
            {"time": 4.0, "key": "w", "action": "press"},
        ],
        speed=2.0,
        limit_seconds=1.5,
    )

    assert [
        (event.deadline_seconds, event.key, event.action)
        for event in scheduled
    ] == [
        (0.0, "q", "press"),
        (0.5, "q", "release"),
    ]




def test_rust_scheduler_applies_limit_relative_to_the_selected_segment_origin():
    if not native_playback.native_library_available():
        pytest.skip("Rust playback library is not built in this environment")

    result = native_playback.schedule_timed_events(
        [
            (1.0, "a", "press", False),
            (10.0, "b", "press", False),
            (14.0, "b", "release", False),
            (16.0, "c", "press", False),
        ],
        speed=1.0,
        limit_seconds=5.0,
    )

    assert result == [
        (0.0, "b", "press", False),
        (4.0, "b", "release", False),
    ]

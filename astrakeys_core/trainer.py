"""Pure practice-session logic for the AstraKeys note trainer."""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass

from .notes import (
    TIMED_MARKER,
    TRANSPOSE_END,
    TRANSPOSE_START,
    is_valid_key,
    parse_timed_note_text,
)


@dataclass(frozen=True)
class PracticeNote:
    """One expected piano input; multiple keys represent a chord."""

    keys: tuple[str, ...]
    time_seconds: float | None = None

    @property
    def label(self) -> str:
        return "".join(self.keys) if len(self.keys) > 1 else self.keys[0]


def extract_practice_notes(
    song: str,
    *,
    start: int = 0,
    count: int | None = None,
) -> list[PracticeNote]:
    """Extract playable note/chord tokens from plain or timed song notation."""
    source = str(song or "").removeprefix(TIMED_MARKER)

    notes: list[PracticeNote] = []
    if str(song or "").startswith(TIMED_MARKER):
        events = parse_timed_note_text(source) or []
        for event in events:
            if event.get("action") != "press":
                continue
            token = event.get("key", "")
            keys = tuple(dict.fromkeys(
                char for char in str(token) if is_valid_key(char)
            ))
            if keys:
                notes.append(
                    PracticeNote(keys=keys, time_seconds=float(event["time"]))
                )
    else:
        # Match the normal playback parser: unbracketed characters are
        # successive notes, while each [ ... ] group is one chord.
        index = 0
        while index < len(source):
            char = source[index]
            if char.isspace() or char == "~":
                index += 1
                continue
            if char == TRANSPOSE_START:
                end = source.find(TRANSPOSE_END, index + 1)
                index = end + 1 if end >= 0 else index + 1
                continue
            if char == "[":
                end = source.find("]", index + 1)
                if end < 0:
                    index += 1
                    continue
                keys = tuple(
                    dict.fromkeys(
                        key for key in source[index + 1:end]
                        if is_valid_key(key) and key != "~"
                    )
                )
                index = end + 1
            else:
                keys = (char,) if is_valid_key(char) else ()
                index += 1
            if keys:
                notes.append(PracticeNote(keys=keys))

    offset = max(0, int(start))
    result = notes[offset:]
    if count is not None:
        result = result[:max(0, int(count))]
    return result


class TrainerSession:
    """Score physical key presses against a short sequence of expected notes."""

    def __init__(
        self,
        notes: Iterable[PracticeNote],
        *,
        timing_tolerance_ms: float = 160.0,
    ):
        self.notes = list(notes)
        self.timing_tolerance_ms = max(1.0, float(timing_tolerance_ms))
        self.restart()

    def restart(self) -> None:
        self.index = 0
        self.correct = 0
        self.wrong = 0
        self._pending: set[str] = set()
        self._pending_started_at: float | None = None
        self._first_actual_time: float | None = None
        self._first_expected_time: float | None = None
        self.timing_errors_ms: list[float] = []
        self.timing_scores: list[int] = []
        self.last_timing_error_ms: float | None = None
        self.last_result = "ready"

    @property
    def current(self) -> PracticeNote | None:
        return self.notes[self.index] if self.index < len(self.notes) else None

    @property
    def upcoming(self) -> list[PracticeNote]:
        return self.notes[self.index:self.index + 6]

    @property
    def pending_keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._pending))

    @property
    def timing_accuracy(self) -> int | None:
        if not self.timing_scores:
            return None
        return round(sum(self.timing_scores) / len(self.timing_scores))

    @property
    def timing_scored(self) -> int:
        return len(self.timing_scores)

    @property
    def completed(self) -> bool:
        return self.index >= len(self.notes)

    @property
    def progress(self) -> int:
        if not self.notes:
            return 0
        return round(self.index * 100 / len(self.notes))

    @property
    def accuracy(self) -> int | None:
        attempts = self.correct + self.wrong
        if not attempts:
            return None
        return round(self.correct * 100 / attempts)

    def press(self, key: str, *, timestamp: float | None = None) -> str:
        """Register a physical key-down and optionally grade its rhythmic timing."""
        if self.completed:
            self.last_result = "completed"
            return self.last_result
        if not isinstance(key, str) or len(key) != 1:
            return "ignored"

        try:
            event_time = time.perf_counter() if timestamp is None else float(timestamp)
        except (TypeError, ValueError, OverflowError):
            return "ignored"
        if not (event_time >= 0 and event_time < float("inf")):
            return "ignored"

        expected = set(self.current.keys)
        if key in self._pending:
            return "duplicate"
        if key not in expected:
            self.wrong += 1
            self._pending.clear()
            self._pending_started_at = None
            self.last_result = "wrong"
            return self.last_result

        if not self._pending:
            self._pending_started_at = event_time
        self._pending.add(key)
        if self._pending == expected:
            note = self.current
            actual_onset = (
                self._pending_started_at
                if self._pending_started_at is not None
                else event_time
            )
            if note.time_seconds is not None:
                if self._first_actual_time is None:
                    # The first note establishes the learner's reaction-time
                    # baseline. It cannot provide an interval measurement and
                    # must not be counted as an automatic perfect rhythm hit.
                    self._first_actual_time = actual_onset
                    self._first_expected_time = note.time_seconds
                elif self._first_expected_time is not None:
                    expected_offset = (
                        note.time_seconds - self._first_expected_time
                    )
                    actual_offset = actual_onset - self._first_actual_time
                    error_ms = (actual_offset - expected_offset) * 1000.0
                    score = max(
                        0,
                        round(
                            100
                            * (1.0 - abs(error_ms) / self.timing_tolerance_ms)
                        ),
                    )
                    self.timing_errors_ms.append(error_ms)
                    self.timing_scores.append(score)
                    self.last_timing_error_ms = error_ms

            self.correct += 1
            self.index += 1
            self._pending.clear()
            self._pending_started_at = None
            self.last_result = "completed" if self.completed else "correct"
            return self.last_result

        self.last_result = "partial"
        return self.last_result

"""Pure practice-session logic for the AstraKeys note trainer."""

from __future__ import annotations

import math
import time
from collections.abc import Iterable
from dataclasses import dataclass

from .notes import (
    SHIFT_SYMBOL_MAP,
    TIMED_MARKER,
    TRANSPOSE_END,
    TRANSPOSE_START,
    is_valid_key,
    parse_timed_note_text,
)


@dataclass(frozen=True)
@dataclass(frozen=True)
class TrainerMistake:
    """One actionable mistake recorded during a practice session."""

    note_number: int
    kind: str
    expected: str
    actual: str
    key: str | None = None
    error_ms: float | None = None
    expected_duration_ms: float | None = None
    actual_duration_ms: float | None = None


def _format_modifier_label(modifiers: Iterable[str], keys: Iterable[str]) -> str:
    """Format a required or observed physical key group for the review report."""
    active = {str(modifier).lower() for modifier in modifiers}
    prefixes = [
        name.title()
        for name in ("ctrl", "shift", "alt")
        if name in active
    ]
    key_label = "".join(str(key) for key in keys)
    return "+".join((*prefixes, key_label)) if prefixes else key_label


class PracticeNote:
    """One expected piano input, with modifier-compatible chord groups."""

    keys: tuple[str, ...]
    time_seconds: float | None = None
    key_modifiers: tuple[frozenset[str], ...] = ()
    duration_seconds: float | None = None

    @property
    def modifier_groups(self) -> tuple[tuple[frozenset[str], tuple[str, ...]], ...]:
        groups: list[tuple[frozenset[str], list[str]]] = []
        for index, key in enumerate(self.keys):
            if index < len(self.key_modifiers):
                modifiers = frozenset(self.key_modifiers[index])
            elif key.isupper() or key in SHIFT_SYMBOL_MAP:
                modifiers = frozenset({"shift"})
            else:
                modifiers = frozenset()
            if groups and groups[-1][0] == modifiers:
                groups[-1][1].append(key)
            else:
                groups.append((modifiers, [key]))
        return tuple((mods, tuple(keys)) for mods, keys in groups)

    @property
    def label(self) -> str:
        # Keep plain legacy labels compact while showing modifiers when needed.
        if not any(modifiers for modifiers, _keys in self.modifier_groups):
            return "".join(self.keys)
        parts = []
        for modifiers, keys in self.modifier_groups:
            label = "".join(keys)
            prefixes = [
                name.title()
                for name in ("ctrl", "shift", "alt")
                if name in modifiers
            ]
            if prefixes:
                label = "+".join((*prefixes, label))
            parts.append(label)
        return "  →  ".join(parts)


def _practice_note_from_token(
    token: str,
    *,
    time_seconds: float | None = None,
    ctrl_all: bool = False,
) -> PracticeNote | None:
    entries: list[tuple[str, frozenset[str]]] = []
    seen: set[str] = set()
    ctrl_pending = False

    for char in str(token or "").replace("[", "").replace("]", ""):
        if char == "~" and not ctrl_all:
            ctrl_pending = True
            continue
        if not is_valid_key(char) or char in seen:
            continue

        modifiers: set[str] = set()
        if ctrl_all or ctrl_pending:
            modifiers.add("ctrl")
        if char.isupper() or char in SHIFT_SYMBOL_MAP:
            modifiers.add("shift")
        entries.append((char, frozenset(modifiers)))
        seen.add(char)
        if not ctrl_all:
            ctrl_pending = False

    # Use the same physical execution order as the player:
    # Ctrl, Ctrl+Shift, Shift-only, then unmodified keys.
    def modifier_rank(item: tuple[str, frozenset[str]]) -> int:
        modifiers = item[1]
        has_ctrl = "ctrl" in modifiers
        has_shift = "shift" in modifiers
        if has_ctrl and not has_shift:
            return 0
        if has_ctrl and has_shift:
            return 1
        if has_shift:
            return 2
        return 3

    entries.sort(key=modifier_rank)
    if not entries:
        return None
    return PracticeNote(
        keys=tuple(key for key, _mods in entries),
        time_seconds=time_seconds,
        key_modifiers=tuple(mods for _key, mods in entries),
    )


def extract_practice_notes(
    song: str,
    *,
    start: int = 0,
    count: int | None = None,
) -> list[PracticeNote]:
    """Extract playable notes/chords and their Ctrl/Shift requirements."""
    source = str(song or "").removeprefix(TIMED_MARKER)
    notes: list[PracticeNote] = []

    if str(song or "").startswith(TIMED_MARKER):
        events = parse_timed_note_text(source) or []
        for event_index, event in enumerate(events):
            if event.get("action") != "press":
                continue
            try:
                event_time = float(event["time"])
            except (KeyError, TypeError, ValueError, OverflowError):
                event_time = None

            expected_duration = None
            event_key = str(event.get("key", ""))
            event_ctrl = bool(event.get("ctrl"))
            if event_time is not None:
                for following in events[event_index + 1:]:
                    same_event = (
                        str(following.get("key", "")) == event_key
                        and bool(following.get("ctrl")) == event_ctrl
                    )
                    if not same_event:
                        continue
                    if following.get("action") == "press":
                        break
                    if following.get("action") == "release":
                        try:
                            duration = float(following["time"]) - event_time
                        except (KeyError, TypeError, ValueError, OverflowError):
                            break
                        if math.isfinite(duration) and duration > 0:
                            expected_duration = round(duration, 4)
                        break

            note = _practice_note_from_token(
                event_key,
                time_seconds=event_time,
                ctrl_all=event_ctrl,
            )
            if note is not None:
                notes.append(
                    PracticeNote(
                        keys=note.keys,
                        time_seconds=note.time_seconds,
                        key_modifiers=note.key_modifiers,
                        duration_seconds=expected_duration,
                    )
                )
    else:
        # Match normal playback's note/chord tokenization and Ctrl markers.
        index = 0
        ctrl_pending = False
        while index < len(source):
            char = source[index]
            if char.isspace():
                index += 1
                continue
            if char == "~":
                ctrl_pending = True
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
                note = _practice_note_from_token(
                    source[index + 1:end],
                    ctrl_all=ctrl_pending,
                )
                ctrl_pending = False
                index = end + 1
            else:
                note = _practice_note_from_token(
                    char,
                    ctrl_all=ctrl_pending,
                )
                ctrl_pending = False
                index += 1
            if note is not None:
                notes.append(note)

    offset = max(0, int(start))
    result = notes[offset:]
    if count is not None:
        result = result[:max(0, int(count))]
    return result

class TrainerSession:
    """Score physical key edges against note, modifier, rhythm and hold targets."""

    def __init__(
        self,
        notes: Iterable[PracticeNote],
        *,
        timing_tolerance_ms: float = 160.0,
        duration_match_threshold: float = 85.0,
        mistake_score_threshold: float = 85.0,
    ):
        self.notes = list(notes)
        self.timing_tolerance_ms = max(1.0, float(timing_tolerance_ms))
        self.duration_match_threshold = max(
            0.0, min(100.0, float(duration_match_threshold))
        )
        self.mistake_score_threshold = max(
            0.0, min(100.0, float(mistake_score_threshold))
        )
        self.restart()

    def restart(self) -> None:
        self.index = 0
        self.correct = 0
        self.wrong = 0
        self._pending: set[str] = set()
        self._group_index = 0
        self._pending_started_at: float | None = None
        self._note_started_at: float | None = None
        self._held_started_at: dict[str, float] = {}
        self._note_key_durations: dict[str, float] = {}
        self._awaiting_release = False
        self._first_actual_time: float | None = None
        self._first_expected_time: float | None = None
        self.timing_errors_ms: list[float] = []
        self.timing_scores: list[int] = []
        self.duration_errors_ms: list[float] = []
        self.duration_scores: list[int] = []
        self.mistakes: list[TrainerMistake] = []
        self.last_timing_error_ms: float | None = None
        self.last_duration_error_ms: float | None = None
        self.last_duration_actual_ms: float | None = None
        self.last_duration_expected_ms: float | None = None
        self.last_result = "ready"

    @property
    def current(self) -> PracticeNote | None:
        return self.notes[self.index] if self.index < len(self.notes) else None

    @property
    def upcoming(self) -> list[PracticeNote]:
        return self.notes[self.index:self.index + 6]

    @property
    def pending_keys(self) -> tuple[str, ...]:
        _modifiers, keys = self.current_group
        return tuple(key for key in keys if key in self._pending)

    @property
    def current_group_index(self) -> int:
        return self._group_index

    @property
    def current_group(self) -> tuple[frozenset[str], tuple[str, ...]]:
        if self.current is None or self._group_index >= len(self.current.modifier_groups):
            return frozenset(), ()
        return self.current.modifier_groups[self._group_index]

    @property
    def timing_accuracy(self) -> int | None:
        if not self.timing_scores:
            return None
        return round(sum(self.timing_scores) / len(self.timing_scores))

    @property
    def timing_scored(self) -> int:
        return len(self.timing_scores)

    @property
    def duration_accuracy(self) -> int | None:
        if not self.duration_scores:
            return None
        return round(sum(self.duration_scores) / len(self.duration_scores))

    @property
    def duration_scored(self) -> int:
        return len(self.duration_scores)

    @property
    def awaiting_release(self) -> bool:
        return self._awaiting_release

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

    def _reset_current_attempt(self) -> None:
        self._pending.clear()
        self._group_index = 0
        self._pending_started_at = None
        self._note_started_at = None
        self._held_started_at.clear()
        self._note_key_durations.clear()
        self._awaiting_release = False

    def cancel_pending(self) -> None:
        """Forget a partially played note when practice is stopped or deactivated."""
        self._reset_current_attempt()

    def _complete_note(self, event_time: float) -> str:
        note = self.current
        if note is None:
            self.last_result = "completed"
            return self.last_result

        actual_onset = (
            self._note_started_at
            if self._note_started_at is not None
            else event_time
        )
        if note.time_seconds is not None:
            if self._first_actual_time is None:
                self._first_actual_time = actual_onset
                self._first_expected_time = note.time_seconds
            elif self._first_expected_time is not None:
                expected_offset = note.time_seconds - self._first_expected_time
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
                if score < self.mistake_score_threshold:
                    self.mistakes.append(
                        TrainerMistake(
                            note_number=self.index + 1,
                            kind="timing",
                            expected=note.label,
                            actual=note.label,
                            error_ms=error_ms,
                        )
                    )

        self.correct += 1
        self.index += 1
        self._reset_current_attempt()
        self.last_result = "completed" if self.completed else "correct"
        return self.last_result

    def _finish_timed_note_if_released(self, event_time: float) -> str:
        note = self.current
        if note is None or note.duration_seconds is None:
            return "ignored"
        if set(self._note_key_durations) != set(note.keys):
            return "awaiting_release"

        expected_ms = note.duration_seconds * 1000.0
        scores = []
        errors = []
        actuals = []
        for key in note.keys:
            actual_ms = self._note_key_durations[key] * 1000.0
            error_ms = actual_ms - expected_ms
            score = max(
                0,
                round(100.0 * (1.0 - abs(error_ms) / max(expected_ms, 0.001))),
            )
            scores.append(score)
            errors.append(error_ms)
            actuals.append(actual_ms)
            if score < self.duration_match_threshold:
                self.mistakes.append(
                    TrainerMistake(
                        note_number=self.index + 1,
                        kind="duration",
                        expected=note.label,
                        actual=note.label,
                        key=key,
                        error_ms=error_ms,
                        expected_duration_ms=expected_ms,
                        actual_duration_ms=actual_ms,
                    )
                )

        note_score = round(sum(scores) / len(scores)) if scores else 0
        worst_index = max(range(len(errors)), key=lambda index: abs(errors[index]))
        self.duration_scores.append(note_score)
        self.duration_errors_ms.extend(errors)
        self.last_duration_error_ms = errors[worst_index]
        self.last_duration_actual_ms = actuals[worst_index]
        self.last_duration_expected_ms = expected_ms

        if any(score < self.duration_match_threshold for score in scores):
            self.wrong += 1
            self._reset_current_attempt()
            self.last_result = "wrong_duration"
            return self.last_result

        return self._complete_note(event_time)

    def press(
        self,
        key: str,
        *,
        timestamp: float | None = None,
        modifiers: Iterable[str] | None = None,
    ) -> str:
        """Register a physical key-down and validate the currently active modifier group."""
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

        required_modifiers, group_keys = self.current_group
        if modifiers is None:
            actual_modifiers = set()
            if key.isupper() or key in SHIFT_SYMBOL_MAP:
                actual_modifiers.add("shift")
        else:
            actual_modifiers = {
                str(modifier).lower()
                for modifier in modifiers
                if str(modifier).lower() in {"ctrl", "shift", "alt"}
            }

        if key in self._held_started_at or key in self._note_key_durations:
            return "duplicate"
        if key not in group_keys or frozenset(actual_modifiers) != required_modifiers:
            expected_label = _format_modifier_label(
                required_modifiers, group_keys
            )
            actual_label = _format_modifier_label(actual_modifiers, (key,))
            self.mistakes.append(
                TrainerMistake(
                    note_number=self.index + 1,
                    kind=(
                        "wrong_modifier"
                        if key in group_keys
                        else "wrong_key"
                    ),
                    expected=expected_label,
                    actual=actual_label,
                    key=key,
                )
            )
            self.wrong += 1
            self._reset_current_attempt()
            self.last_result = "wrong"
            return self.last_result

        if self._note_started_at is None:
            self._note_started_at = event_time
        if not self._pending:
            self._pending_started_at = event_time
        self._held_started_at[key] = event_time
        self._pending.add(key)

        if self._pending == set(group_keys):
            groups = self.current.modifier_groups
            if self._group_index + 1 < len(groups):
                self._group_index += 1
                self._pending.clear()
                self._pending_started_at = None
                self.last_result = "partial"
                return self.last_result

            note = self.current
            if note.duration_seconds is not None:
                self._awaiting_release = True
                self.last_result = self._finish_timed_note_if_released(event_time)
                if self.last_result == "ignored":
                    self.last_result = "awaiting_release"
                return self.last_result

            return self._complete_note(event_time)

        self.last_result = "partial"
        return self.last_result

    def release(
        self,
        key: str,
        *,
        timestamp: float | None = None,
    ) -> str:
        """Register key-up and score held duration when the note has a duration target."""
        if self.completed or not isinstance(key, str) or len(key) != 1:
            return "ignored"
        started_at = self._held_started_at.pop(key, None)
        if started_at is None:
            return "ignored"
        try:
            event_time = time.perf_counter() if timestamp is None else float(timestamp)
        except (TypeError, ValueError, OverflowError):
            self._held_started_at[key] = started_at
            return "ignored"
        if not (event_time >= started_at and event_time < float("inf")):
            self._held_started_at[key] = started_at
            return "ignored"

        note = self.current
        if note is None or note.duration_seconds is None:
            return "released"
        self._note_key_durations[key] = event_time - started_at
        if not self._awaiting_release:
            self.last_result = "released"
            return self.last_result
        self.last_result = self._finish_timed_note_if_released(event_time)
        if self.last_result == "ignored":
            self.last_result = "awaiting_release"
        return self.last_result

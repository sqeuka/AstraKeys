"""Pure practice-session logic for the AstraKeys note trainer."""

from __future__ import annotations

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
class PracticeNote:
    """One expected piano input, with modifier-compatible chord groups."""

    keys: tuple[str, ...]
    time_seconds: float | None = None
    key_modifiers: tuple[frozenset[str], ...] = ()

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

    # Modified notes must be played first. Stable ordering preserves the source
    # order within each modifier group, then lets the player release modifiers.
    entries.sort(key=lambda item: not bool(item[1]))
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
        for event in events:
            if event.get("action") != "press":
                continue
            try:
                event_time = float(event["time"])
            except (KeyError, TypeError, ValueError, OverflowError):
                event_time = None
            note = _practice_note_from_token(
                str(event.get("key", "")),
                time_seconds=event_time,
                ctrl_all=bool(event.get("ctrl")),
            )
            if note is not None:
                notes.append(note)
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
        self._group_index = 0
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

    def press(
        self,
        key: str,
        *,
        timestamp: float | None = None,
        modifiers: Iterable[str] | None = None,
    ) -> str:
        """Register a key-down and require the active modifier group."""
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

        if key in self._pending:
            return "duplicate"
        if key not in group_keys or frozenset(actual_modifiers) != required_modifiers:
            self.wrong += 1
            self._pending.clear()
            self._pending_started_at = None
            self.last_result = "wrong"
            return self.last_result

        if not self._pending:
            self._pending_started_at = event_time
        self._pending.add(key)

        if self._pending == set(group_keys):
            groups = self.current.modifier_groups
            if self._group_index + 1 < len(groups):
                # Complete one modifier state before asking for the next one.
                self._group_index += 1
                self._pending.clear()
                self._pending_started_at = None
                self.last_result = "partial"
                return self.last_result

            note = self.current
            actual_onset = (
                self._pending_started_at
                if self._pending_started_at is not None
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

            self.correct += 1
            self.index += 1
            self._pending.clear()
            self._group_index = 0
            self._pending_started_at = None
            self.last_result = "completed" if self.completed else "correct"
            return self.last_result

        self.last_result = "partial"
        return self.last_result


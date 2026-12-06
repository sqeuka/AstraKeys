"""Pure practice-session logic for the AstraKeys note trainer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .notes import MIXED_TOKEN_RE, ROBLOX_KEYS, TIMED_MARKER


@dataclass(frozen=True)
class PracticeNote:
    """One expected piano input; multiple keys represent a chord."""

    keys: tuple[str, ...]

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
    source = str(song or "")
    if source.startswith(TIMED_MARKER):
        source = source[len(TIMED_MARKER):]

    notes: list[PracticeNote] = []
    for match in MIXED_TOKEN_RE.finditer(source):
        token = match.group(1).strip()
        action = (match.group(4) or "").casefold()
        if not token or action == "release":
            continue
        if token.startswith("[") and token.endswith("]"):
            token = token[1:-1]
        token = token.replace("~", "")
        keys = tuple(dict.fromkeys(char for char in token if char in ROBLOX_KEYS))
        if keys:
            notes.append(PracticeNote(keys=keys))

    offset = max(0, int(start))
    result = notes[offset:]
    if count is not None:
        result = result[:max(0, int(count))]
    return result


class TrainerSession:
    """Score physical key presses against a short sequence of expected notes."""

    def __init__(self, notes: Iterable[PracticeNote]):
        self.notes = list(notes)
        self.restart()

    def restart(self) -> None:
        self.index = 0
        self.correct = 0
        self.wrong = 0
        self._pending: set[str] = set()
        self.last_result = "ready"

    @property
    def current(self) -> PracticeNote | None:
        return self.notes[self.index] if self.index < len(self.notes) else None

    @property
    def upcoming(self) -> list[PracticeNote]:
        return self.notes[self.index:self.index + 6]

    @property
    def completed(self) -> bool:
        return self.index >= len(self.notes)

    @property
    def progress(self) -> int:
        if not self.notes:
            return 0
        return round(self.index * 100 / len(self.notes))

    @property
    def accuracy(self) -> int:
        attempts = self.correct + self.wrong
        return round(self.correct * 100 / attempts) if attempts else 100

    def press(self, key: str) -> str:
        """Register one normalized piano key-down and return its result."""
        if self.completed:
            self.last_result = "completed"
            return self.last_result
        if not isinstance(key, str) or len(key) != 1:
            return "ignored"

        expected = set(self.current.keys)
        if key in self._pending:
            return "duplicate"
        if key not in expected:
            self.wrong += 1
            self._pending.clear()
            self.last_result = "wrong"
            return self.last_result

        self._pending.add(key)
        if self._pending == expected:
            self.correct += 1
            self.index += 1
            self._pending.clear()
            self.last_result = "completed" if self.completed else "correct"
            return self.last_result

        self.last_result = "partial"
        return self.last_result

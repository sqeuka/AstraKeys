"""Thread-safe capture session for timestamped keyboard performance events."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .notes import is_valid_key


@dataclass(frozen=True)
class RecordingCapture:
    """Immutable snapshot returned when an active capture session stops."""

    events: list[dict[str, Any]]
    end_time: float
    song_name: str


class RecordingSession:
    """Capture timestamped key press/release edges without UI or device code.

    Captures are bounded to the same event and duration limits used by the
    recording editor, so a long-running listener cannot grow memory forever.

    Time values are monotonic seconds from the beginning of a recording.
    Event timestamps are rounded to milliseconds to preserve AstraKeys'
    existing recording file format.
    """

    MAX_EVENTS = 2_000_000
    MAX_DURATION_SECONDS = 24 * 60 * 60

    def __init__(self, *, clock: Callable[[], float] | None = None):
        self._clock = clock or time.perf_counter
        self._lock = threading.RLock()
        self._is_recording = False
        self._events: list[dict[str, Any]] = []
        self._start_time: float | None = None
        self._song_name = ""
        self._limit_reached = False

    @property
    def limit_reached(self) -> bool:
        """Whether the current capture stopped accepting events at its bound."""
        with self._lock:
            return self._limit_reached

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._is_recording

    @property
    def events(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(event) for event in self._events]

    @property
    def start_time(self) -> float | None:
        with self._lock:
            return self._start_time

    @property
    def song_name(self) -> str:
        with self._lock:
            return self._song_name

    def start(self, song_name: str) -> bool:
        """Begin a fresh capture; return False if the clock or state is invalid."""
        with self._lock:
            if self._is_recording:
                return False
            try:
                start_time = float(self._clock())
            except (TypeError, ValueError, OverflowError):
                return False
            if not math.isfinite(start_time):
                return False

            self._events = []
            self._start_time = start_time
            self._song_name = str(song_name or "")
            self._limit_reached = False
            self._is_recording = True
            return True

    def append(self, key: str, action: str, *, ctrl: bool = False) -> bool:
        """Append one validated key edge if the capture remains within bounds."""
        if (
            not isinstance(key, str)
            or not key
            or len(key) > 64
            or not all(is_valid_key(char) for char in key)
            or not isinstance(action, str)
            or action not in ("press", "release")
        ):
            return False

        with self._lock:
            if not self._is_recording or self._start_time is None:
                return False
            if len(self._events) >= self.MAX_EVENTS:
                self._limit_reached = True
                return False
            try:
                now = float(self._clock())
            except (TypeError, ValueError, OverflowError):
                return False
            if not math.isfinite(now):
                return False

            elapsed = max(0.0, now - self._start_time)
            if elapsed > self.MAX_DURATION_SECONDS:
                self._limit_reached = True
                return False
            self._events.append(
                {
                    "time": round(elapsed, 3),
                    "key": key,
                    "action": action,
                    "ctrl": bool(ctrl),
                }
            )
            return True

    def stop(self) -> RecordingCapture | None:
        """Finish capture and atomically return its events and duration."""
        with self._lock:
            if not self._is_recording:
                return None

            last_event_time = (
                max((event["time"] for event in self._events), default=0.0)
            )
            end_time = last_event_time
            if self._start_time is not None:
                try:
                    now = float(self._clock())
                except (TypeError, ValueError, OverflowError):
                    now = float("nan")
                if math.isfinite(now):
                    end_time = max(last_event_time, now - self._start_time)
            end_time = min(end_time, self.MAX_DURATION_SECONDS)

            capture = RecordingCapture(
                events=[dict(event) for event in self._events],
                end_time=end_time,
                song_name=self._song_name,
            )
            self._is_recording = False
            self._events = []
            self._start_time = None
            return capture

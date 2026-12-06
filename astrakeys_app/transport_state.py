"""Shared transport state and atomic command requests for playback."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock


@dataclass(slots=True)
class PlaybackTransportState:
    """State shared by the song worker, UI and global hotkey listener.

    Public fields preserve the legacy transport values. Restart and skip
    requests have atomic consume operations so a command arriving while the
    worker is running cannot be lost between reading and clearing the flag.
    """

    playing: bool = False
    restart: bool = False
    skip_notes: int = 0
    note_index: int = 0
    freeze_note: bool = False
    frozen_note_index: int = 0
    progress: int = 0
    _lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def request_restart(self) -> None:
        with self._lock:
            self.restart = True

    def consume_restart(self) -> bool:
        with self._lock:
            requested = self.restart
            self.restart = False
            return requested

    def request_skip(self, delta: int) -> int:
        with self._lock:
            self.skip_notes += int(delta)
            return self.skip_notes

    def consume_skip(self) -> int:
        with self._lock:
            delta = self.skip_notes
            self.skip_notes = 0
            return delta

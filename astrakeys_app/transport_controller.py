"""Engine-agnostic commands shared by every playback mode.

UI controls and global hotkeys target this controller rather than reaching into
one concrete playback implementation. A training transport can be attached
without changing the command sources.
"""

from __future__ import annotations

from threading import Lock
from typing import Protocol


class PlaybackTransport(Protocol):
    """Commands required from an active playback engine."""

    def toggle_play(self) -> None: ...

    def stop_transport(self) -> None: ...

    def request_restart(self) -> None: ...

    def request_skip(self, delta: int) -> None: ...


class TransportController:
    """Dispatch user transport commands to a swappable playback engine."""

    _REQUIRED_COMMANDS = (
        "toggle_play",
        "stop_transport",
        "request_restart",
        "request_skip",
    )

    def __init__(self, transport: PlaybackTransport):
        self._lock = Lock()
        self._transport = self._validate_transport(transport)

    @classmethod
    def _validate_transport(cls, transport: PlaybackTransport) -> PlaybackTransport:
        missing = [
            name for name in cls._REQUIRED_COMMANDS
            if not callable(getattr(transport, name, None))
        ]
        if missing:
            names = ", ".join(missing)
            raise TypeError(f"transport is missing required commands: {names}")
        return transport

    @property
    def transport(self) -> PlaybackTransport:
        """Return the currently attached engine."""
        with self._lock:
            return self._transport

    def attach(self, transport: PlaybackTransport) -> PlaybackTransport:
        """Atomically replace the active engine and return the previous one."""
        validated = self._validate_transport(transport)
        with self._lock:
            previous = self._transport
            self._transport = validated
            return previous

    def _snapshot(self) -> PlaybackTransport:
        with self._lock:
            return self._transport

    def toggle_play(self) -> None:
        self._snapshot().toggle_play()

    def stop(self) -> None:
        self._snapshot().stop_transport()

    def restart(self) -> None:
        self._snapshot().request_restart()

    def skip(self, delta: int) -> None:
        self._snapshot().request_skip(delta)

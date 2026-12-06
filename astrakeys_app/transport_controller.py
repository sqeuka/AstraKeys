"""Engine-agnostic commands shared by every playback mode.

UI controls and global hotkeys target this controller rather than reaching into
one concrete playback implementation. A training transport can implement the
same small port without changing the command sources.
"""

from __future__ import annotations

from typing import Protocol


class PlaybackTransport(Protocol):
    """Commands required from an active playback engine."""

    def toggle_play(self) -> None: ...

    def stop_transport(self) -> None: ...

    def request_restart(self) -> None: ...

    def request_skip(self, delta: int) -> None: ...


class TransportController:
    """Dispatch user transport commands to the currently attached engine."""

    def __init__(self, transport: PlaybackTransport):
        self._transport = transport

    def toggle_play(self) -> None:
        self._transport.toggle_play()

    def stop(self) -> None:
        self._transport.stop_transport()

    def restart(self) -> None:
        self._transport.request_restart()

    def skip(self, delta: int) -> None:
        self._transport.request_skip(delta)

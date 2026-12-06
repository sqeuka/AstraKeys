"""Own the lifetime of application-wide background workers."""

from __future__ import annotations

import logging
from threading import Event, Lock, Thread, current_thread
from typing import Protocol

logger = logging.getLogger("AstraKeys.runtime")


class RuntimeHost(Protocol):
    """Minimal application facade consumed by the runtime owner."""

    keyboard_backend: object
    key_state_backend: object
    playing: bool
    freeze_note: bool

    def play_song(self, *, stop_event: Event | None = None) -> None: ...
    def listen_keys(self) -> None: ...
    def _pedal_watchdog(self, stop_event: Event | None = None) -> None: ...
    def _set_pedal_state(self, is_down: bool) -> None: ...
    def stop_playback(self) -> None: ...
    def release_all(self) -> None: ...


class ApplicationRuntime:
    """Start and stop the app's long-running workers as one lifecycle unit.

    The bot supplies domain operations; this object owns thread creation,
    shutdown signaling, listener teardown and joins. It is intentionally
    independent of Qt so tests and alternate frontends can use it directly.
    """

    def __init__(self, host: RuntimeHost, *, join_timeout: float = 1.0):
        timeout = float(join_timeout)
        if timeout < 0:
            raise ValueError("join_timeout cannot be negative")
        self.host = host
        self.join_timeout = timeout
        self._stop_event = Event()
        self._lock = Lock()
        self._workers: dict[str, Thread] = {}
        self._started = False
        self._stopped = False

    @property
    def stop_event(self) -> Event:
        return self._stop_event

    @property
    def workers(self) -> dict[str, Thread]:
        with self._lock:
            return dict(self._workers)

    def _start_worker(self, name: str, target) -> None:
        def run() -> None:
            try:
                target()
            except Exception:
                logger.exception("Background worker %s failed", name)

        worker = Thread(
            target=run,
            name=f"AstraKeys-{name}",
            daemon=True,
        )
        with self._lock:
            self._workers[name] = worker
        worker.start()

    def start(self) -> bool:
        """Start eligible workers once. Return False for repeated starts."""
        with self._lock:
            if self._started or self._stopped:
                return False
            self._started = True

        try:
            self._start_worker(
                "song-playback",
                lambda: self.host.play_song(stop_event=self._stop_event),
            )

            keyboard_backend = self.host.keyboard_backend
            if bool(getattr(keyboard_backend, "listener_available", False)):
                self._start_worker("keyboard-listener", self.host.listen_keys)

            key_state_backend = self.host.key_state_backend
            if bool(getattr(key_state_backend, "available", False)):
                self._start_worker(
                    "pedal-watchdog",
                    lambda: self.host._pedal_watchdog(self._stop_event),
                )
        except Exception:
            logger.exception("Could not start all AstraKeys background workers")
            self.stop()
            raise

        return True

    def stop(self) -> None:
        """Signal shutdown, release input state, stop listeners and join workers."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True

        self._stop_event.set()

        # Make cooperative playback waits observe cancellation before asking
        # the OS listener to stop.
        for operation, callback in (
            ("pause song playback", lambda: setattr(self.host, "playing", False)),
            ("disable freeze mode", lambda: setattr(self.host, "freeze_note", False)),
            ("release pedal state", lambda: self.host._set_pedal_state(False)),
            ("stop timed playback", self.host.stop_playback),
        ):
            try:
                callback()
            except Exception:
                logger.exception("Could not %s during application shutdown", operation)

        stop_listener = getattr(self.host.keyboard_backend, "stop_listening", None)
        if callable(stop_listener):
            try:
                stop_listener()
            except Exception:
                logger.exception("Could not stop the global keyboard listener")

        current = current_thread()
        with self._lock:
            workers = list(self._workers.values())
        for worker in workers:
            if worker is current:
                continue
            try:
                worker.join(self.join_timeout)
            except RuntimeError:
                # A worker may have been registered immediately before start()
                # failed. Joining a thread that never started is not valid.
                logger.debug("Skipped join for unstarted worker %s", worker.name)

        try:
            self.host.release_all()
        except Exception:
            logger.exception("Could not release all keys during application shutdown")

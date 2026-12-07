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
    def close_runtime_resources(self) -> None: ...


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
        self._stop_lock = Lock()
        self._workers: dict[str, Thread] = {}
        self._started = False
        self._stopped = False
        self._shutdown_steps_completed: set[str] = set()
        self._shutdown_steps_in_progress: set[str] = set()
        self._resources_closed = False
        self._resources_closing = False

    @property
    def stop_event(self) -> Event:
        return self._stop_event

    @property
    def workers(self) -> dict[str, Thread]:
        with self._lock:
            return dict(self._workers)

    def start_task(self, name: str, target) -> Thread | None:
        """Start a transient worker under runtime ownership.

        Repeated starts for a still-running task return the existing worker.
        After shutdown begins, no new worker can be created.
        """
        task_name = str(name).strip()
        if not task_name:
            raise ValueError("task name cannot be empty")
        if not callable(target):
            raise TypeError("task target must be callable")

        def run() -> None:
            try:
                target()
            except Exception:
                logger.exception("Background worker %s failed", task_name)

        with self._lock:
            if self._stopped or self._stop_event.is_set():
                return None

            existing = self._workers.get(task_name)
            if existing is not None and existing.is_alive():
                return existing

            worker = Thread(
                target=run,
                name=f"AstraKeys-{task_name}",
                daemon=True,
            )
            self._workers[task_name] = worker
            try:
                worker.start()
            except Exception:
                if self._workers.get(task_name) is worker:
                    self._workers.pop(task_name, None)
                raise
            return worker

    def stop_task(self, name: str, *, timeout: float | None = None) -> bool:
        """Join a managed transient task after its owner signals cancellation."""
        with self._lock:
            worker = self._workers.get(str(name).strip())
        if worker is None:
            return False
        if worker is current_thread():
            return False

        join_timeout = self.join_timeout if timeout is None else float(timeout)
        if join_timeout < 0:
            raise ValueError("timeout cannot be negative")
        try:
            worker.join(join_timeout)
        except RuntimeError:
            logger.debug("Skipped join for unstarted worker %s", worker.name)
            return True
        return not worker.is_alive()

    def _start_worker(self, name: str, target) -> None:
        worker = self.start_task(name, target)
        if worker is None:
            raise RuntimeError(f"Application runtime cannot start worker {name!r}")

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

    def _run_shutdown_step(self, name: str, callback) -> bool:
        """Run an idempotent shutdown action and allow failed actions to retry."""
        with self._lock:
            if (
                name in self._shutdown_steps_completed
                or name in self._shutdown_steps_in_progress
            ):
                return name in self._shutdown_steps_completed
            self._shutdown_steps_in_progress.add(name)

        succeeded = False
        try:
            callback()
            succeeded = True
        except Exception:
            logger.exception("Could not complete shutdown step: %s", name)
        finally:
            with self._lock:
                self._shutdown_steps_in_progress.discard(name)
                if succeeded:
                    self._shutdown_steps_completed.add(name)
        return succeeded

    def _stop_keyboard_listener(self) -> None:
        backend = getattr(self.host, "keyboard_backend", None)
        stop_listener = getattr(backend, "stop_listening", None)
        if callable(stop_listener):
            stop_listener()

    def stop(self) -> None:
        """Serialize shutdown so cleanup callbacks cannot race one another."""
        with self._stop_lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        """Signal shutdown, retry failed cleanup steps, and join all workers."""
        with self._lock:
            self._stopped = True
        self._stop_event.set()

        # Each successful action is performed once. A failed operation stays
        # eligible for the next stop() call instead of being silently forgotten.
        for operation, callback in (
            ("pause song playback", lambda: setattr(self.host, "playing", False)),
            ("disable freeze mode", lambda: setattr(self.host, "freeze_note", False)),
            ("release pedal state", lambda: self.host._set_pedal_state(False)),
            ("stop timed playback", self.host.stop_playback),
            ("stop keyboard listener", self._stop_keyboard_listener),
        ):
            self._run_shutdown_step(operation, callback)

        current = current_thread()
        with self._lock:
            workers = list(self._workers.values())
        for worker in workers:
            if worker is current:
                continue
            try:
                worker.join(self.join_timeout)
            except RuntimeError:
                logger.debug("Skipped join for unstarted worker %s", worker.name)
            if worker.is_alive():
                logger.warning(
                    "Background worker %s is still running after %.1f seconds",
                    worker.name,
                    self.join_timeout,
                )

        with self._lock:
            workers_stopped = all(
                not worker.is_alive() for worker in self._workers.values()
            )
        if workers_stopped:
            self._run_shutdown_step("release all keys", self.host.release_all)

        # A native timer or other platform resource must not be closed while a
        # managed playback worker can still be using it. stop() is retryable,
        # so a later call performs cleanup after an over-time worker exits.
        with self._lock:
            resources_can_close = (
                not self._resources_closed
                and not self._resources_closing
                and all(not worker.is_alive() for worker in self._workers.values())
            )
            if resources_can_close:
                self._resources_closing = True
        if resources_can_close:
            close_succeeded = False
            try:
                close_resources = getattr(
                    self.host, "close_runtime_resources", None
                )
                if callable(close_resources):
                    close_resources()
                close_succeeded = True
            except Exception:
                logger.exception(
                    "Could not close platform resources during shutdown"
                )
            finally:
                # A failed device close is retryable on the next stop() call.
                # The in-progress flag also prevents concurrent callers from
                # closing the same native resource twice.
                with self._lock:
                    self._resources_closing = False
                    if close_succeeded:
                        self._resources_closed = True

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
        self._stop_in_progress = False
        self._workers: dict[str, Thread] = {}
        self._active_workers: set[Thread] = set()
        self._started = False
        self._stopped = False
        self._shutdown_finalization_ready = False
        # If a worker outlives the first join timeout, it may emit a final
        # output edge after the initial release_all(). Retry release once all
        # managed workers have actually exited, before closing shared devices.
        self._release_after_worker_exit = False
        self._resources_closing = False
        self._resources_closed = False

    @property
    def stop_event(self) -> Event:
        return self._stop_event

    @property
    def workers(self) -> dict[str, Thread]:
        with self._lock:
            return dict(self._workers)

    @property
    def shutdown_complete(self) -> bool:
        """Whether every worker and shared output device has shut down."""
        with self._lock:
            return bool(
                self._stopped
                and self._shutdown_finalization_ready
                and not self._stop_in_progress
                and not self._resources_closing
                and self._resources_closed
                and not self._active_workers
            )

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
            finally:
                # Track completion under the runtime lock so simultaneous worker
                # exits cannot miss the one final resource-cleanup transition.
                self._worker_completed(current_thread())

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
            self._active_workers.add(worker)
            try:
                worker.start()
            except Exception:
                self._active_workers.discard(worker)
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

    def _close_resources_if_stopped(self) -> bool:
        """Close shared resources after workers and output routes have stopped.

        A failed device close remains retryable: later stop() calls, or the
        final worker callback, may retry without losing the underlying handle.
        """
        with self._lock:
            if (
                not self._stopped
                or not self._shutdown_finalization_ready
                or self._stop_in_progress
                or self._resources_closing
                or self._resources_closed
                or self._active_workers
            ):
                return False
            self._resources_closing = True
            retry_output_release = self._release_after_worker_exit

        succeeded = True
        if retry_output_release:
            # At least one managed worker was still alive during the initial
            # shutdown release. Clear any output it may have emitted before
            # allowing the shared MIDI/audio devices to close.
            release_all = getattr(self.host, "release_all", None)
            if callable(release_all):
                try:
                    succeeded = release_all() is not False
                except Exception:
                    succeeded = False
                    logger.exception(
                        "Could not release output after the final worker exited"
                    )
            if not succeeded:
                with self._lock:
                    # A previous shutdown attempt may have succeeded before
                    # this worker emitted a late note. Never reuse that stale
                    # readiness flag after a failed final release.
                    self._shutdown_finalization_ready = False
                logger.warning(
                    "Output routes remain active after worker shutdown; "
                    "platform resources will remain open for retry"
                )
            else:
                with self._lock:
                    self._release_after_worker_exit = False
                    self._shutdown_finalization_ready = True

        close_resources = getattr(
            self.host, "close_runtime_resources", None
        )
        if succeeded and callable(close_resources):
            try:
                result = close_resources()
                succeeded = result is not False
                if not succeeded:
                    logger.warning(
                        "Platform resources remain open; shutdown cleanup can be retried"
                    )
            except Exception:
                succeeded = False
                logger.exception(
                    "Could not close platform resources during application shutdown"
                )

        with self._lock:
            self._resources_closing = False
            if succeeded:
                self._resources_closed = True
        return succeeded

    def _worker_completed(self, worker: Thread) -> None:
        """Remove one completed worker and finish deferred cleanup if it was last."""
        with self._lock:
            self._active_workers.discard(worker)
        self._close_resources_if_stopped()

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

    def stop(self) -> None:
        """Serialize shutdown attempts; repeated calls retry outstanding releases."""
        with self._stop_lock:
            self._stop_impl()

    def _stop_impl(self) -> None:
        with self._lock:
            first_stop = not self._stopped
            self._stopped = True
            self._stop_in_progress = True

        try:
            if first_stop:
                self._stop_event.set()

                # Make cooperative playback waits observe cancellation before
                # asking the OS listener to stop.
                for operation, callback in (
                    ("pause song playback", lambda: setattr(self.host, "playing", False)),
                    ("disable freeze mode", lambda: setattr(self.host, "freeze_note", False)),
                    ("release pedal state", lambda: self.host._set_pedal_state(False)),
                    ("stop timed playback", self.host.stop_playback),
                ):
                    try:
                        callback()
                    except Exception:
                        logger.exception(
                            "Could not %s during application shutdown", operation
                        )

                stop_listener = getattr(
                    self.host.keyboard_backend, "stop_listening", None
                )
                if callable(stop_listener):
                    try:
                        stop_listener()
                    except Exception:
                        logger.exception("Could not stop the global keyboard listener")

            # A second stop() call can retry joins for workers that outlived the
            # first timeout. Calls are serialized so release_all never races
            # another shutdown attempt.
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
                if worker.is_alive():
                    logger.warning(
                        "Background worker %s is still running after %.1f seconds",
                        worker.name,
                        self.join_timeout,
                    )

            # If any managed worker survived its join timeout, it may still
            # produce output. Record that fact before the release attempt; the
            # final worker callback will perform one last release before devices
            # are closed. When no workers remain, this release is already final.
            with self._lock:
                self._release_after_worker_exit = bool(self._active_workers)
                # Readiness belongs to this exact release attempt. A previous
                # successful attempt must not authorize resource closure after
                # a later retry fails.
                self._shutdown_finalization_ready = False

            # Retry every owned output route on each shutdown attempt. The host
            # and platform backends retain state for any release that failed.
            release_succeeded = False
            try:
                release_result = self.host.release_all()
                # Legacy host implementations may return None. Only explicit
                # False means an output route is still owned and needs retry.
                release_succeeded = release_result is not False
            except Exception:
                logger.exception(
                    "Could not release all keys during application shutdown"
                )

            if release_succeeded:
                # Resource closure is allowed only after a confirmed release.
                # A later stop() call may retry when a device rejected key-up.
                with self._lock:
                    self._shutdown_finalization_ready = True
        finally:
            # Worker completion callbacks must wait until the current release
            # attempt has finished before closing shared MIDI/audio resources.
            with self._lock:
                self._stop_in_progress = False
            self._close_resources_if_stopped()

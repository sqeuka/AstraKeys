"""Qt-independent timed playback execution for AstraKeys recordings.

The desktop bot remains the compatibility facade and owns the worker thread.
This service owns event scheduling, pause/pedal/freeze waiting and dispatching
press/release callbacks through a small host protocol.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from astrakeys_core.playback import (
    build_timed_playback_schedule,
    should_wait_for_timed_event,
)
from astrakeys_platform.precision_wait import PrecisionWaiter

logger = logging.getLogger("AstraKeys.playback")


class TimedPlaybackHost(Protocol):
    """Minimal runtime contract required by the timed playback executor."""

    playback_events: Sequence[Mapping[str, Any]]
    playback_stop: bool
    playback_paused: bool
    playback_start_index: int
    playback_elapsed: float
    playback_limit: float
    speed: float
    keyboard: Any | None
    keyboard_backend: Any
    is_playback: bool
    _preview_active: bool

    def press_key(self, key: str) -> None: ...
    def release_key(self, key: str) -> None: ...
    def release_all(self) -> None: ...
    def _release_ctrl(self) -> None: ...
    def _gui_update(self) -> None: ...


class TimedPlaybackService:
    """Execute a recording timeline using injected key and state callbacks.

    This class deliberately has no Qt, pynput, MIDI-device or filesystem
    dependency. A host supplies key dispatch and live transport state.
    """

    @staticmethod
    def run(host: TimedPlaybackHost) -> None:
        def finish_playback() -> None:
            try:
                host.release_all()
            except Exception:
                logger.exception("Could not release all keys after timed playback")

            host.is_playback = False
            host.playback_paused = False
            host.playback_pause_time = 0.0
            host.playback_limit = 0
            host._preview_active = False
            host.playback_start_index = 0
            try:
                host._gui_update()
            except Exception:
                logger.exception("Could not refresh the UI after timed playback")

        try:
            scheduled_events = build_timed_playback_schedule(
                host.playback_events,
                speed=getattr(host, "speed", 1.0),
                start_index=getattr(host, "playback_start_index", 0),
                limit_seconds=getattr(host, "playback_limit", 0),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            logger.warning("Invalid playback event schedule: %s", exc)
            scheduled_events = []

        if not scheduled_events:
            finish_playback()
            return

        # The selected event is rebased to zero by the shared core timeline.
        # perf_counter keeps deadlines monotonic and avoids wall-clock jumps.
        start = time.perf_counter()
        host.playback_elapsed = 0
        waiter = PrecisionWaiter()

        try:
            for scheduled in scheduled_events:
                if host.playback_stop:
                    break

                action = scheduled.action
                target = start + scheduled.deadline_seconds + host.playback_elapsed
                while not host.playback_stop:
                    must_wait = should_wait_for_timed_event(
                        action,
                        auto_play_no_pedal=bool(
                            getattr(host, "auto_play_no_pedal", True)
                        ),
                        pedal_down=bool(getattr(host, "hold_star", False)),
                        playback_paused=bool(
                            getattr(host, "playback_paused", False)
                        ),
                        frozen=bool(getattr(host, "freeze_note", False)),
                    )
                    if must_wait:
                        wait_started = time.perf_counter()
                        while (
                            not host.playback_stop
                            and should_wait_for_timed_event(
                                action,
                                auto_play_no_pedal=bool(
                                    getattr(host, "auto_play_no_pedal", True)
                                ),
                                pedal_down=bool(getattr(host, "hold_star", False)),
                                playback_paused=bool(
                                    getattr(host, "playback_paused", False)
                                ),
                                frozen=bool(getattr(host, "freeze_note", False)),
                            )
                        ):
                            time.sleep(0.01)

                        waited = max(0.0, time.perf_counter() - wait_started)
                        host.playback_elapsed += waited
                        target += waited
                        continue

                    remaining = target - time.perf_counter()
                    if remaining <= 0:
                        break
                    if remaining > 0.003:
                        # Windows' regular sleep can overshoot short note gaps.
                        # Use a high-resolution waitable timer when available,
                        # then spin only for the final 2 ms of each deadline.
                        waiter.wait(min(0.005, remaining - 0.002))
                        continue

                    # Normal sleep granularity can exceed the remaining MIDI event
                    # interval on Windows. Spin only for this short final window
                    # and keep checking pause/pedal/freeze controls.
                    must_wait = should_wait_for_timed_event(
                        action,
                        auto_play_no_pedal=bool(
                            getattr(host, "auto_play_no_pedal", True)
                        ),
                        pedal_down=bool(getattr(host, "hold_star", False)),
                        playback_paused=bool(
                            getattr(host, "playback_paused", False)
                        ),
                        frozen=bool(getattr(host, "freeze_note", False)),
                    )
                    if must_wait:
                        continue
                    if time.perf_counter() >= target:
                        break

                if host.playback_stop:
                    break

                chord_str = scheduled.key
                if action == "press":
                    ctrl_event = scheduled.ctrl
                    if ctrl_event:
                        if host.keyboard:
                            try:
                                host.keyboard.press(host.keyboard_backend.key.ctrl_l)
                                host._ctrl_active = True
                            except Exception as exc:  # noqa: BLE001 - keyboard backend exceptions vary by OS
                                host._ctrl_active = False
                                logger.error("Playback Ctrl press error: %s", exc)
                        else:
                            host._ctrl_active = True

                    try:
                        for key in chord_str:
                            host.press_key(key)
                    finally:
                        # Ctrl modifies the key-down event only and must not
                        # affect later notes in the timeline.
                        if ctrl_event:
                            host._release_ctrl()
                elif action == "release":
                    for key in chord_str:
                        host.release_key(key)

        except Exception:
            logger.exception("Timed playback worker failed while sending a key event")
        finally:
            try:
                waiter.close()
            except Exception:
                # A native timer close failure must not skip the transport
                # reset or key-release path below.
                logger.exception("Could not close the timed playback precision timer")
            finally:
                finish_playback()

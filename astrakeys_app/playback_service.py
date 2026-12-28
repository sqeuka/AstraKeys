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
    build_pedal_playback_schedule,
    build_timed_playback_schedule,
    should_wait_for_timed_event,
)
from astrakeys_platform.precision_wait import PrecisionWaiter

logger = logging.getLogger("AstraKeys.playback")


class TimedPlaybackHost(Protocol):
    """Minimal runtime contract required by the timed playback executor."""

    playback_events: Sequence[Mapping[str, Any]]
    auto_play_no_pedal: bool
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
        # Count only note-on events this timed session actually dispatched.
        # This prevents orphan releases and keeps overlapping same-key events
        # held until their final matching note-off.
        active_note_refs: dict[str, int] = {}
        release_failure_reported = False

        def flush_active_notes() -> bool:
            nonlocal release_failure_reported
            try:
                result = host.release_all()
            except Exception:
                logger.exception("Could not release all keys after timed playback")
                result = False
            if result is False:
                if not release_failure_reported:
                    report_failure = getattr(
                        host, "_report_output_release_failure", None
                    )
                    if callable(report_failure):
                        try:
                            report_failure()
                        except Exception:
                            logger.exception(
                                "Could not report an output release failure"
                            )
                    release_failure_reported = True
                return False
            active_note_refs.clear()
            return True

        def finish_playback() -> None:
            flush_active_notes()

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

        pedal_mode = not bool(getattr(host, "auto_play_no_pedal", True))
        try:
            if pedal_mode:
                scheduled_events = build_pedal_playback_schedule(
                    host.playback_events,
                    start_index=getattr(host, "playback_start_index", 0),
                )
            else:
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
            event_index = 0
            while event_index < len(scheduled_events) and not host.playback_stop:
                consume_restart = getattr(host, "_consume_restart_request", None)
                if callable(consume_restart) and consume_restart():
                    if not flush_active_notes():
                        host.playback_stop = True
                        break
                    host.playback_elapsed = 0.0
                    start = time.perf_counter()
                    event_index = 0
                    continue

                scheduled = scheduled_events[event_index]
                action = scheduled.action
                target = (
                    start + scheduled.deadline_seconds + host.playback_elapsed
                    if not pedal_mode
                    else None
                )
                restarted = False

                while not host.playback_stop:
                    if callable(consume_restart) and consume_restart():
                        if not flush_active_notes():
                            host.playback_stop = True
                            break
                        host.playback_elapsed = 0.0
                        start = time.perf_counter()
                        event_index = 0
                        restarted = True
                        break

                    paused_or_frozen = bool(
                        getattr(host, "playback_paused", False)
                        or getattr(host, "freeze_note", False)
                    )
                    must_wait = should_wait_for_timed_event(
                        action,
                        auto_play_no_pedal=not pedal_mode,
                        pedal_down=bool(getattr(host, "hold_star", False)),
                        playback_paused=paused_or_frozen and (
                            action not in {"press", "release"}
                            or pedal_mode
                        ),
                        frozen=bool(getattr(host, "freeze_note", False)),
                    )
                    # Pedal mode deliberately ignores the recording's timeline:
                    # press events wait only for pedal-down, releases only for
                    # pedal-up. Pause/freeze still suspend the stream.
                    if paused_or_frozen or must_wait:
                        wait_started = time.perf_counter()
                        time.sleep(0.01)
                        waited = max(0.0, time.perf_counter() - wait_started)
                        if target is not None:
                            host.playback_elapsed += waited
                            target += waited
                        continue

                    if target is None:
                        break

                    waited_for_deadline = waiter.wait_until(
                        target,
                        cancel_fn=lambda: (
                            host.playback_stop
                            or bool(getattr(host, "playback_paused", False))
                            or bool(getattr(host, "freeze_note", False))
                            or bool(getattr(host, "restart", False))
                        ),
                    )
                    if waited_for_deadline:
                        interrupted = bool(
                            host.playback_stop
                            or getattr(host, "playback_paused", False)
                            or getattr(host, "freeze_note", False)
                            or getattr(host, "restart", False)
                        )
                        if not interrupted:
                            break
                    # A stop, pause, freeze or restart interrupted the bounded
                    # wait, or arrived at its final sub-millisecond boundary.
                    # Re-enter the transport-state checks before dispatch.
                    continue

                if restarted:
                    continue
                if host.playback_stop:
                    break

                chord_str = scheduled.key
                if action == "press":
                    ctrl_event = scheduled.ctrl
                    delayed_pedal_press = (
                        pedal_mode
                        and getattr(host, "mode", 0) == 2
                        and callable(getattr(host, "_press_chord_with_delays", None))
                    )
                    if delayed_pedal_press:
                        # The recorded event clock is ignored while the pedal
                        # is authoritative. When randomization is enabled,
                        # keep only its per-note start offsets inside this chord.
                        press_with_delays = host._press_chord_with_delays
                        pressed_delays = press_with_delays(
                            [] if ctrl_event else list(chord_str),
                            list(chord_str) if ctrl_event else [],
                            pedal_bound=True,
                            press_origin=time.perf_counter(),
                            cancel_fn=lambda: (
                                host.playback_stop
                                or bool(getattr(host, "restart", False))
                                or not bool(getattr(host, "hold_star", False))
                            ),
                        )
                        if isinstance(pressed_delays, Mapping):
                            pressed_keys = tuple(pressed_delays)
                        elif pressed_delays is not False:
                            # Legacy hosts may successfully inject the chord
                            # without returning the newer per-note delay map.
                            # Only an explicit False is a failed press.
                            pressed_keys = tuple(chord_str)
                        else:
                            pressed_keys = ()
                        for key in pressed_keys:
                            active_note_refs[key] = (
                                active_note_refs.get(key, 0) + 1
                            )
                        if callable(consume_restart) and consume_restart():
                            if not flush_active_notes():
                                host.playback_stop = True
                                continue
                            host.playback_elapsed = 0.0
                            start = time.perf_counter()
                            event_index = 0
                            continue
                    else:
                        modifier_ready = True
                        if ctrl_event:
                            if host.keyboard:
                                try:
                                    host.keyboard.press(host.keyboard_backend.key.ctrl_l)
                                    host._ctrl_active = True
                                except Exception as exc:  # noqa: BLE001 - platform hooks vary
                                    host._ctrl_active = False
                                    modifier_ready = False
                                    logger.error(
                                        "Timed playback Ctrl press failed; skipping chord: %s",
                                        exc,
                                    )
                            else:
                                host._ctrl_active = True

                        if not modifier_ready:
                            # Never reinterpret a Ctrl chord as plain notes.
                            # The modifier may be required to reach a different
                            # physical piano key, so skip this scheduled group.
                            event_index += 1
                            continue

                        try:
                            for key in chord_str:
                                result = host.press_key(key)
                                if result is not False:
                                    active_note_refs[key] = (
                                        active_note_refs.get(key, 0) + 1
                                    )
                        finally:
                            if ctrl_event:
                                host._release_ctrl()
                elif action == "release":
                    for key in chord_str:
                        references = active_note_refs.get(key, 0)
                        if references <= 0:
                            continue
                        if references > 1:
                            active_note_refs[key] = references - 1
                            continue
                        active_note_refs.pop(key, None)
                        host.release_key(key)

                event_index += 1

        except Exception:
            logger.exception("Timed playback worker failed while sending a key event")
        finally:
            waiter.close()
            finish_playback()

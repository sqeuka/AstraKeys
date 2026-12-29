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


def _same_event_group(first, candidate, *, pedal_mode: bool) -> bool:
    """Only combine same-action events that share one original note timestamp."""
    if first.action != candidate.action:
        return False

    if pedal_mode:
        first_time = first.source_time_seconds
        candidate_time = candidate.source_time_seconds
    else:
        first_time = first.deadline_seconds
        candidate_time = candidate.deadline_seconds

    # Pedal mode intentionally ignores malformed / absent source timestamps;
    # without a trustworthy timestamp those events must remain independent.
    return (
        first_time is not None
        and candidate_time is not None
        and abs(first_time - candidate_time) <= 1e-12
    )


def _dispatch_key_group(host, no_ctrl, with_ctrl) -> None:
    """Send a simultaneous note group while holding modifiers only as needed."""
    def dispatch(keys) -> None:
        if not keys:
            return
        press_chord = getattr(host, "_press_chord", None)
        if callable(press_chord):
            press_chord(keys)
        else:
            for key in keys:
                host.press_key(key)

    dispatch(no_ctrl)
    if not with_ctrl:
        return

    keyboard = getattr(host, "keyboard", None)
    backend = getattr(host, "keyboard_backend", None)
    ctrl_key = getattr(getattr(backend, "key", None), "ctrl_l", None)
    if keyboard is not None and ctrl_key is not None:
        try:
            keyboard.press(ctrl_key)
            host._ctrl_active = True
        except Exception as exc:  # noqa: BLE001 - keyboard hooks vary by platform
            host._ctrl_active = False
            logger.error("Playback Ctrl press error: %s", exc)
    else:
        host._ctrl_active = True

    try:
        dispatch(with_ctrl)
    finally:
        release_ctrl = getattr(host, "_release_ctrl", None)
        if callable(release_ctrl):
            release_ctrl()


def _dispatch_ordered_key_group(host, events) -> None:
    """Batch adjacent notes with the same modifier without changing event order."""
    current_ctrl = None
    current_keys = []

    def flush() -> None:
        if current_ctrl is None or not current_keys:
            return
        _dispatch_key_group(
            host,
            [] if current_ctrl else current_keys,
            current_keys if current_ctrl else [],
        )

    for event in events:
        event_ctrl = bool(event.ctrl)
        for key in event.key:
            if current_ctrl is not None and event_ctrl != current_ctrl:
                flush()
                current_keys.clear()
            current_ctrl = event_ctrl
            if key not in current_keys:
                current_keys.append(key)
    flush()


def _dispatch_pedal_key_group(host, events, expected_generation) -> bool:
    """Atomically validate the current pedal cycle and dispatch one note group."""
    pedal_lock = getattr(host, "_pedal_state_lock", None)

    def dispatch_if_current() -> bool:
        if not bool(getattr(host, "hold_star", False)):
            return False
        current_generation = getattr(host, "_pedal_generation", None)
        if (
            expected_generation is not None
            and current_generation != expected_generation
        ):
            return False
        _dispatch_ordered_key_group(host, events)
        return True

    if pedal_lock is None:
        return dispatch_if_current()

    with pedal_lock:
        return dispatch_if_current()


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

        def requested_pedal_mode() -> bool:
            return not bool(getattr(host, "auto_play_no_pedal", True))

        def build_schedule(pedal_mode: bool, start_index: int):
            try:
                if pedal_mode:
                    return build_pedal_playback_schedule(
                        host.playback_events,
                        start_index=start_index,
                    )
                return build_timed_playback_schedule(
                    host.playback_events,
                    speed=getattr(host, "speed", 1.0),
                    start_index=start_index,
                    limit_seconds=getattr(host, "playback_limit", 0),
                )
            except (TypeError, ValueError, OverflowError) as exc:
                logger.warning("Invalid playback event schedule: %s", exc)
                return []

        pedal_mode = requested_pedal_mode()
        next_source_index = max(
            0, int(getattr(host, "playback_start_index", 0) or 0)
        )
        scheduled_events = build_schedule(pedal_mode, next_source_index)
        if not scheduled_events:
            finish_playback()
            return

        # The selected event is rebased to zero by the shared core timeline.
        # perf_counter keeps deadlines monotonic and avoids wall-clock jumps.
        start = time.perf_counter()
        host.playback_elapsed = 0
        waiter = PrecisionWaiter()
        event_index = 0

        def apply_requested_mode(next_index: int) -> bool:
            """Rebuild from the first not-yet-consumed source event on a mode edge."""
            nonlocal pedal_mode, scheduled_events, event_index, next_source_index, start
            desired_mode = requested_pedal_mode()
            if desired_mode == pedal_mode:
                return False

            # Never carry a held chord or a partially delayed chord across
            # playback modes. This also guarantees a stale note-off cannot
            # release a note belonging to the newly built schedule.
            try:
                host.release_all()
            except Exception:
                logger.exception("Could not release keys during playback-mode change")

            pedal_mode = desired_mode
            next_source_index = max(0, int(next_index))
            scheduled_events = build_schedule(pedal_mode, next_source_index)
            event_index = 0
            host.playback_elapsed = 0.0
            start = time.perf_counter()
            return True

        try:
            while event_index < len(scheduled_events) and not host.playback_stop:
                if apply_requested_mode(next_source_index):
                    if not scheduled_events:
                        break
                    continue

                consume_restart = getattr(host, "_consume_restart_request", None)
                if callable(consume_restart) and consume_restart():
                    host.release_all()
                    host.playback_elapsed = 0.0
                    start = time.perf_counter()
                    event_index = 0
                    next_source_index = max(
                        0, int(getattr(host, "playback_start_index", 0) or 0)
                    )
                    continue

                scheduled = scheduled_events[event_index]
                action = scheduled.action
                current_source_index = (
                    scheduled.source_index
                    if scheduled.source_index >= 0
                    else next_source_index
                )
                target = (
                    start + scheduled.deadline_seconds + host.playback_elapsed
                    if not pedal_mode
                    else None
                )
                restarted = False
                mode_changed = False

                while not host.playback_stop:
                    if requested_pedal_mode() != pedal_mode:
                        mode_changed = True
                        break

                    if callable(consume_restart) and consume_restart():
                        host.release_all()
                        host.playback_elapsed = 0.0
                        start = time.perf_counter()
                        event_index = 0
                        next_source_index = max(
                            0, int(getattr(host, "playback_start_index", 0) or 0)
                        )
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
                    # Pedal mode waits for pedal-down. A live mode change breaks
                    # the wait immediately and rebuilds from this same event.
                    if paused_or_frozen or must_wait:
                        wait_started = time.perf_counter()
                        time.sleep(0.01)
                        waited = max(0.0, time.perf_counter() - wait_started)
                        if target is not None:
                            host.playback_elapsed += waited
                            target += waited
                        if requested_pedal_mode() != pedal_mode:
                            mode_changed = True
                            break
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
                            or requested_pedal_mode() != pedal_mode
                        ),
                    )
                    if requested_pedal_mode() != pedal_mode:
                        mode_changed = True
                        break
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
                if (
                    mode_changed
                    and apply_requested_mode(current_source_index)
                    and not scheduled_events
                ):
                    break
                if mode_changed:
                    continue

                # A MIDI chord is represented by several note events with the
                # same timestamp. Dispatch them as one group so random delays
                # share a single origin and normal playback batches the keys.
                group_end = event_index + 1
                while (
                    group_end < len(scheduled_events)
                    and _same_event_group(
                        scheduled,
                        scheduled_events[group_end],
                        pedal_mode=pedal_mode,
                    )
                ):
                    group_end += 1
                event_group = scheduled_events[event_index:group_end]
                group_source_indexes = [
                    event.source_index
                    for event in event_group
                    if event.source_index >= 0
                ]
                group_next_source_index = (
                    max(group_source_indexes) + 1
                    if group_source_indexes
                    else current_source_index + len(event_group)
                )

                active_pedal_keys = []
                pedal_generation = (
                    getattr(host, "_pedal_generation", None) if pedal_mode else None
                )
                if action == "press":
                    active_pedal_keys = list(dict.fromkeys(
                        key for event in event_group for key in event.key
                    ))
                    no_ctrl = list(dict.fromkeys(
                        key
                        for event in event_group if not event.ctrl
                        for key in event.key
                    ))
                    with_ctrl = list(dict.fromkeys(
                        key
                        for event in event_group if event.ctrl
                        for key in event.key
                    ))
                    delayed_pedal_press = (
                        pedal_mode
                        and getattr(host, "mode", 0) == 2
                        and callable(getattr(host, "_press_chord_with_delays", None))
                    )
                    if delayed_pedal_press:
                        # Random staggering changes only note-on offsets inside
                        # this chord. The pedal remains the sole key-up authority.
                        press_origin = time.perf_counter()

                        press_result = host._press_chord_with_delays(
                            no_ctrl,
                            with_ctrl,
                            pedal_bound=True,
                            press_origin=press_origin,
                            expected_pedal_generation=pedal_generation,
                            cancel_fn=lambda: (
                                host.playback_stop
                                or bool(getattr(host, "restart", False))
                                or not bool(getattr(host, "hold_star", False))
                                or requested_pedal_mode() != pedal_mode
                            ),
                        )
                        # The host returns only keys that actually started; a
                        # cancelled random chord may have been only partly sent.
                        if isinstance(press_result, Mapping):
                            active_pedal_keys = list(dict.fromkeys(press_result))
                        if requested_pedal_mode() != pedal_mode:
                            resume_index = (
                                group_next_source_index
                                if active_pedal_keys
                                else current_source_index
                            )
                            if apply_requested_mode(resume_index):
                                if not scheduled_events:
                                    break
                                continue
                    else:
                        if pedal_mode:
                            # Validate and dispatch under the same pedal lock;
                            # if the edge changed, retry this event on the next
                            # active pedal cycle instead of sending a stale note.
                            if not _dispatch_pedal_key_group(
                                host, event_group, pedal_generation
                            ):
                                continue
                        else:
                            _dispatch_ordered_key_group(host, event_group)
                elif action == "release":
                    # Note-off events are meaningful only in no-pedal mode.
                    release_keys = list(dict.fromkeys(
                        key for event in event_group for key in event.key
                    ))
                    for key in release_keys:
                        host.release_key(key)

                # From this point the event group is consumed. If the pedal
                # mode changes while its chord is held, resume after the whole
                # group (not at a note-off already made irrelevant by pedal mode).
                next_source_index = group_next_source_index

                if pedal_mode and action == "press":
                    # Match ordinary pedal-driven playback: hold this note/chord
                    # until pedal-up, then advance to the next note-on group.
                    # MIDI note-off events and their durations never enter this
                    # state machine.
                    if callable(consume_restart) and consume_restart():
                        host.release_all()
                        host.playback_elapsed = 0.0
                        start = time.perf_counter()
                        event_index = 0
                        next_source_index = max(
                            0, int(getattr(host, "playback_start_index", 0) or 0)
                        )
                        continue

                    restarted = False
                    mode_changed = False
                    while not host.playback_stop:
                        if requested_pedal_mode() != pedal_mode:
                            mode_changed = True
                            break
                        if callable(consume_restart) and consume_restart():
                            host.release_all()
                            host.playback_elapsed = 0.0
                            start = time.perf_counter()
                            event_index = 0
                            next_source_index = max(
                                0, int(getattr(host, "playback_start_index", 0) or 0)
                            )
                            restarted = True
                            break

                        current_generation = getattr(
                            host, "_pedal_generation", None
                        )
                        # A generation change means the pedal was released.
                        # If it was pressed again quickly, that new down-edge
                        # may start the next note after this chord is released.
                        if (
                            not bool(getattr(host, "hold_star", False))
                            or (
                                pedal_generation is not None
                                and current_generation != pedal_generation
                            )
                        ):
                            break
                        time.sleep(0.01)

                    if restarted:
                        continue
                    if (
                        mode_changed
                        and apply_requested_mode(next_source_index)
                        and not scheduled_events
                    ):
                        break
                    if mode_changed:
                        continue

                    for key in active_pedal_keys:
                        host.release_key(key)

                event_index = group_end

        except Exception:
            logger.exception("Timed playback worker failed while sending a key event")
        finally:
            waiter.close()
            finish_playback()

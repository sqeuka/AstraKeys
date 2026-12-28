"""Long-running text-song playback engine, isolated from the desktop composition root.

The host owns runtime state and device-specific operations. This service owns
the playback loop and only calls the narrow host contract declared below.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from threading import Event
from typing import Any, Protocol

from astrakeys_core.notes import (
    TIMED_MARKER,
    TRANSPOSE_END,
    TRANSPOSE_START,
    next_note_position,
    parse_playback_chord,
    previous_note_position,
)
from astrakeys_core.playback import no_pedal_timing

logger = logging.getLogger("AstraKeys.song_playback")


class SongPlaybackHost(Protocol):
    """Runtime contract supplied by the playback facade."""

    song: str
    is_playback: bool
    restart: bool
    note_index: int
    frozen_note_index: int
    progress: int
    current_transpose: int
    initial_transpose: int
    playing: bool
    skip_notes: int
    _ctrl_pending: bool
    freeze_note: bool
    hold_star: bool
    _pedal_generation: int
    _pedal_pressed_generation: int
    _pedal_released_at: float | None
    auto_play_no_pedal: bool
    bpm: int
    speed: float
    _current_chord_ctrl: bool
    mode: int
    _force_release_all: bool

    def _consume_restart_request(self) -> bool: ...
    def _consume_skip_request(self) -> int: ...
    def _update_overlay_notes(self) -> None: ...
    def _release_active_chord(self, chord: list[str], *, ctrl: bool) -> None: ...
    def _release_ctrl(self) -> None: ...
    def release_all(self) -> None: ...
    def _handle_transpose(self, target: int | None) -> None: ...
    def _gui_update(self) -> None: ...
    def _log_play_end(self) -> None: ...
    def _frozen_loop(
        self, chord: list[str], no_ctrl: list[str], with_ctrl: list[str]
    ) -> None: ...
    def _get_pedal_release_time(self, generation: int) -> float | None: ...
    def _record_event(
        self, chord: list[str], action: str, ctrl: bool = False
    ) -> None: ...
    def _press_chord_groups(
        self,
        no_ctrl: list[str],
        with_ctrl: list[str],
        *,
        pedal_bound: bool,
        cancel_fn: Callable[[], bool] | None = None,
    ) -> dict[str, Any]: ...
    def _wait_pedal_release(self, timeout: float = 10.0) -> None: ...
    def _wait_until(
        self, deadline: float, cancelled: Callable[[], bool]
    ) -> None: ...
    def _release_chord_with_delays(
        self,
        delays: dict[str, Any],
        *,
        release_origin: float,
        cancel_fn: Callable[[], bool] | None = None,
    ) -> None: ...


class SongPlaybackService:
    """Run the continuous note playback loop against an injected host."""

    @staticmethod
    def run(
        host: SongPlaybackHost,
        *,
        stop_event: Event | None = None,
    ) -> None:
        def should_stop() -> bool:
            return stop_event is not None and stop_event.is_set()

        if should_stop():
            return
        time.sleep(0.5)
        current_chord = None
        current_note_delays = {}
        # Keep the no-pedal beat grid anchored to planned note starts; deriving
        # each deadline from the current clock accumulates host/UI processing
        # time into audible tempo drift over long songs.
        no_pedal_next_start_deadline = None
        while not should_stop():
            try:
                if host.song.startswith(TIMED_MARKER):
                    no_pedal_next_start_deadline = None
                    time.sleep(0.1)
                    continue

                if host.is_playback:
                    no_pedal_next_start_deadline = None
                    if current_chord:
                        host._release_active_chord(
                            current_chord, ctrl=host._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    host._release_ctrl()
                    time.sleep(0.05)
                    continue
                host._update_overlay_notes()
                if host._consume_restart_request():
                    no_pedal_next_start_deadline = None
                    host.note_index = 0
                    host.frozen_note_index = 0
                    host.progress = 0
                    if current_chord:
                        host._release_active_chord(
                            current_chord, ctrl=host._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    host.release_all()
                    if host.current_transpose != host.initial_transpose:
                        host._handle_transpose(host.initial_transpose)
                    host._gui_update()
                    continue
                if not host.playing:
                    no_pedal_next_start_deadline = None
                    if current_chord:
                        host._release_active_chord(
                            current_chord, ctrl=host._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    host._release_ctrl()
                    time.sleep(0.05)
                    continue
                if host.note_index >= len(host.song):
                    no_pedal_next_start_deadline = None
                    host.playing = False
                    host.progress = 100
                    if current_chord:
                        host._release_active_chord(
                            current_chord, ctrl=host._current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}
                    host._release_ctrl()
                    if host.current_transpose != host.initial_transpose:
                        host._handle_transpose(host.initial_transpose)
                    host._log_play_end()
                    host._gui_update()
                    time.sleep(0.3)
                    continue
                char = host.song[host.note_index]
                if char.isspace():
                    host.note_index += 1
                    continue
                delta = host._consume_skip_request()
                if delta != 0:
                    no_pedal_next_start_deadline = None
                    pos = host.note_index
                    if delta > 0:
                        for _ in range(delta):
                            pos = next_note_position(host.song, pos)
                            if pos >= len(host.song):
                                break
                    else:
                        for _ in range(-delta):
                            pos = previous_note_position(host.song, pos)
                            if pos <= 0:
                                break
                    host.note_index = max(0, min(pos, len(host.song)))
                    host._gui_update()
                    continue
                # Ctrl-маркер '~': следующая одиночная нота играется с Ctrl
                if char == '~':
                    host._ctrl_pending = True
                    host.note_index += 1
                    host._gui_update()
                    continue
                if char == TRANSPOSE_START:
                    end = host.song.find(TRANSPOSE_END, host.note_index)
                    if end == -1:
                        host.note_index += 1
                        continue
                    try:
                        target = int(host.song[host.note_index + 1:end])
                    except ValueError:
                        target = None
                    host.note_index = end + 1
                    if host.playing and not host.freeze_note:
                        host._handle_transpose(target)
                    if host.song:
                        host.progress = int(host.note_index * 100 / len(host.song))
                    host._gui_update()
                    continue
                if not (host.hold_star or host.auto_play_no_pedal):
                    no_pedal_next_start_deadline = None
                    time.sleep(0.005)
                    continue
                parsed_chord = parse_playback_chord(
                    host.song,
                    host.note_index,
                    ctrl_pending=host._ctrl_pending,
                )
                host._ctrl_pending = parsed_chord.ctrl_pending
                chord = list(parsed_chord.chord)
                no_ctrl = list(parsed_chord.no_ctrl)
                with_ctrl = list(parsed_chord.with_ctrl)
                next_idx = parsed_chord.next_index

                if not chord:
                    host.note_index = next_idx
                    continue

                # F6: не начинаем новый аккорд автоматически,
                # но даём играть его вручную через педаль.
                if host.freeze_note and host.playing and not host.restart:
                    no_pedal_next_start_deadline = None
                    host._frozen_loop(chord, no_ctrl, with_ctrl)
                    continue

                pedal_was_down = bool(host.hold_star)
                pedal_generation = host._pedal_generation
                no_pedal_deadline = None
                no_pedal_tap_seconds = None
                if pedal_was_down or not host.auto_play_no_pedal:
                    no_pedal_next_start_deadline = None
                if host.auto_play_no_pedal and not pedal_was_down:
                    beat_interval, no_pedal_tap_seconds = no_pedal_timing(
                        host.bpm, host.speed
                    )
                    note_start_deadline = (
                        no_pedal_next_start_deadline
                        if no_pedal_next_start_deadline is not None
                        else time.perf_counter()
                    )
                    no_pedal_deadline = note_start_deadline + beat_interval
                    no_pedal_next_start_deadline = no_pedal_deadline
                host._current_chord_ctrl = bool(with_ctrl)
                if host.mode != 2:
                    host._record_event(chord, "press", ctrl=bool(with_ctrl))

                current_note_delays = host._press_chord_groups(
                    no_ctrl,
                    with_ctrl,
                    pedal_bound=pedal_was_down,
                    cancel_fn=lambda: (
                        should_stop()
                        or not host.playing
                        or host.restart
                        or host.freeze_note
                        or host._force_release_all
                    ),
                )
                if not current_note_delays:
                    no_pedal_next_start_deadline = None
                    if host.freeze_note and host.playing and not host.restart:
                        host._frozen_loop(chord, no_ctrl, with_ctrl)
                        continue
                    host._force_release_all = False
                    host.note_index = next_idx
                    if host.song:
                        host.progress = int(host.note_index * 100 / len(host.song))
                    host._gui_update()
                    continue

                current_chord = list(current_note_delays)
                if host._force_release_all:
                    host._force_release_all = False
                    host._release_active_chord(
                        current_chord, ctrl=host._current_chord_ctrl
                    )
                    current_chord = None
                    current_note_delays = {}
                    host.note_index = next_idx
                    host._gui_update()
                    continue

                host._release_ctrl()
                # Pedal-triggered note timing is independent of the no-pedal BPM timer.
                def wait_cancelled(generation: int = pedal_generation) -> bool:
                    return (
                        should_stop()
                        or (not host.playing) or host.restart
                        or host.freeze_note or host.hold_star
                        or host._force_release_all
                        or host._pedal_generation != generation
                    )
                if host.hold_star and not (
                    pedal_was_down and host._pedal_generation != pedal_generation
                ):
                    pedal_was_down = True
                    no_pedal_next_start_deadline = None
                    host._wait_pedal_release(timeout=10.0)
                elif host.auto_play_no_pedal and not pedal_was_down:
                    if no_pedal_deadline is None:
                        beat_interval, no_pedal_tap_seconds = no_pedal_timing(
                            host.bpm, host.speed
                        )
                        note_start_deadline = (
                            no_pedal_next_start_deadline
                            if no_pedal_next_start_deadline is not None
                            else time.perf_counter()
                        )
                        no_pedal_deadline = note_start_deadline + beat_interval
                        no_pedal_next_start_deadline = no_pedal_deadline

                    # BPM sets the gap between note starts. It must not hold
                    # the keyboard key for the whole beat.
                    tap_deadline = min(
                        no_pedal_deadline,
                        time.perf_counter() + float(no_pedal_tap_seconds or 0.0),
                    )
                    host._wait_until(tap_deadline, wait_cancelled)

                    if host.hold_star:
                        pedal_was_down = True
                        no_pedal_next_start_deadline = None
                        host._wait_pedal_release(timeout=10.0)
                    elif (
                        host._pedal_generation != pedal_generation
                        and host._pedal_released_at is not None
                    ):
                        pedal_was_down = True
                        no_pedal_next_start_deadline = None
                    else:
                        if current_chord:
                            host._release_active_chord(
                                current_chord, ctrl=host._current_chord_ctrl
                            )
                            current_chord = None
                            current_note_delays = {}

                        # Wait the remainder of the beat only after releasing
                        # the note, so the tempo controls rhythm rather than hold.
                        host._wait_until(no_pedal_deadline, wait_cancelled)
                        if host.hold_star:
                            pedal_was_down = True
                            no_pedal_next_start_deadline = None
                            host._wait_pedal_release(timeout=10.0)
                        elif (
                            host._pedal_generation != pedal_generation
                            and host._pedal_released_at is not None
                        ):
                            pedal_was_down = True
                            no_pedal_next_start_deadline = None

                if host._force_release_all:
                    host._force_release_all = False
                    no_pedal_next_start_deadline = None

                if current_chord:
                    if host.mode == 2 and not pedal_was_down:
                        # Randomized key-up offsets belong only to no-pedal mode.
                        # With a pedal, pedal-up is the sole release authority.
                        host._release_chord_with_delays(
                            current_note_delays,
                            release_origin=time.perf_counter(),
                            cancel_fn=wait_cancelled,
                        )
                    else:
                        host._release_active_chord(
                            current_chord, ctrl=host._current_chord_ctrl
                        )
                    current_chord = None
                    current_note_delays = {}
                # F6 нажали посреди аккорда: аккорд доиграл и отпустился,
                # но позицию НЕ двигаем — входим в ручной режим.
                if host.freeze_note and host.playing and not host.restart:
                    no_pedal_next_start_deadline = None
                    host._frozen_loop(chord, no_ctrl, with_ctrl)
                    continue
                host.note_index = next_idx
                    
                if host.song:
                    host.progress = int(host.note_index * 100 / len(host.song))
                host._gui_update()

            except Exception as e:  # noqa: BLE001 - recover playback loop and release active keys
                no_pedal_next_start_deadline = None
                logger.error(f"Main loop error: {e}")
                # Release the known chord first, then flush every tracked
                # output route. A failure can happen midway through chord
                # construction, before current_chord is assigned.
                if current_chord:
                    try:
                        host._release_active_chord(
                            current_chord, ctrl=host._current_chord_ctrl
                        )
                    except Exception:
                        logger.exception(
                            "Could not release active chord during playback recovery"
                        )
                    current_chord = None
                    current_note_delays = {}
                host._release_ctrl()
                try:
                    host.release_all()
                except Exception:
                    logger.exception(
                        "Could not release all output routes during playback recovery"
                    )
                time.sleep(0.05)

        # Cooperative shutdown must release any chord that was active when
        # the worker was asked to stop. This is safe even after a normal stop.
        if current_chord:
            try:
                host._release_active_chord(
                    current_chord, ctrl=host._current_chord_ctrl
                )
            except Exception:
                logger.exception("Could not release active chord during shutdown")
        host._release_ctrl()
        if should_stop():
            try:
                host.release_all()
            except Exception:
                logger.exception("Could not release all keys during shutdown")

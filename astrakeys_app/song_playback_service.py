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
from astrakeys_platform.keyboard import PlaybackOutputError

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
    _song_generation: int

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
        expected_pedal_generation: int | None = None,
    ) -> dict[str, Any]: ...
    def _wait_pedal_release(
        self,
        timeout: float | None = None,
        cancel_fn: Callable[[], bool] | None = None,
    ) -> None: ...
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
        # Start dispatching immediately; focus/target validation happens before
        # the worker is launched, so an arbitrary half-second sleep is harmful.
        current_chord = None
        current_note_delays = {}
        current_chord_ctrl = False
        song_generation = int(getattr(host, "_song_generation", 0) or 0)
        # Anchor automatic BPM playback to planned note starts. Computing each
        # beat from the current clock adds Python/UI work to every interval.
        no_pedal_next_start_deadline = None

        def song_changed() -> bool:
            return int(getattr(host, "_song_generation", 0) or 0) != song_generation

        def sync_song_change() -> bool:
            nonlocal song_generation, current_chord, current_note_delays
            nonlocal current_chord_ctrl, no_pedal_next_start_deadline
            latest_generation = int(getattr(host, "_song_generation", 0) or 0)
            if latest_generation == song_generation:
                return False
            # Selection invalidates the previous chord even when the pedal is
            # still held. Release using the old chord's captured modifier state;
            # UI profile reset may already have changed host._current_chord_ctrl.
            if current_chord:
                host._release_active_chord(
                    current_chord, ctrl=current_chord_ctrl
                )
            current_chord = None
            current_note_delays = {}
            current_chord_ctrl = False
            no_pedal_next_start_deadline = None
            host._release_ctrl()
            host._force_release_all = False
            song_generation = latest_generation
            return True

        while not should_stop():
            try:
                if sync_song_change():
                    continue
                if host.song.startswith(TIMED_MARKER):
                    no_pedal_next_start_deadline = None
                    time.sleep(0.1)
                    continue

                if host.is_playback:
                    no_pedal_next_start_deadline = None
                    if current_chord:
                        host._release_active_chord(
                            current_chord, ctrl=current_chord_ctrl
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
                            current_chord, ctrl=current_chord_ctrl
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
                            current_chord, ctrl=current_chord_ctrl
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
                            current_chord, ctrl=current_chord_ctrl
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
                    no_pedal_next_start_deadline = None
                    host.note_index = next_idx
                    continue

                # F6: не начинаем новый аккорд автоматически,
                # но даём играть его вручную через педаль.
                if host.freeze_note and host.playing and not host.restart:
                    no_pedal_next_start_deadline = None
                    host._frozen_loop(chord, no_ctrl, with_ctrl)
                    continue

                chord_auto_play_no_pedal = bool(host.auto_play_no_pedal)
                chord_randomized_no_pedal = (
                    chord_auto_play_no_pedal and host.mode == 2
                )
                # The selected mode is authoritative. A physically held pedal
                # does not turn automatic playback back into pedal mode.
                pedal_was_down = (
                    bool(host.hold_star) if not chord_auto_play_no_pedal else False
                )
                pedal_generation = host._pedal_generation
                no_pedal_deadline = None
                no_pedal_tap_seconds = None
                if chord_auto_play_no_pedal:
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
                current_chord_ctrl = bool(with_ctrl)
                if host.mode != 2:
                    host._record_event(chord, "press", ctrl=bool(with_ctrl))

                current_note_delays = host._press_chord_groups(
                    no_ctrl,
                    with_ctrl,
                    pedal_bound=pedal_was_down,
                    expected_pedal_generation=(
                        pedal_generation if pedal_was_down else None
                    ),
                    cancel_fn=lambda auto_mode=chord_auto_play_no_pedal: (
                        should_stop()
                        or not host.playing
                        or host.restart
                        or host.freeze_note
                        or host._force_release_all
                        or song_changed()
                        or bool(host.auto_play_no_pedal) != auto_mode
                    ),
                )
                if not current_note_delays:
                    no_pedal_next_start_deadline = None
                    if sync_song_change():
                        continue
                    # If the pedal mode changed while a randomized chord was
                    # waiting to start, keep the same note position and retry
                    # it under the newly selected mode instead of skipping it.
                    if (
                        bool(host.auto_play_no_pedal) != chord_auto_play_no_pedal
                    ):
                        host._release_ctrl()
                        host._force_release_all = False
                        continue
                    # A pedal-up racing the key dispatch means the current
                    # note has not started yet. Keep its index and wait for
                    # the next pedal-down instead of silently skipping it.
                    if (
                        not chord_auto_play_no_pedal
                        and (
                            not host.hold_star
                            or host._pedal_generation != pedal_generation
                        )
                        and host.playing
                        and not host.restart
                        and not should_stop()
                    ):
                        host._release_ctrl()
                        host._force_release_all = False
                        continue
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
                current_chord_ctrl = bool(with_ctrl)
                if sync_song_change():
                    continue
                if host._force_release_all:
                    host._force_release_all = False
                    host._release_active_chord(
                        current_chord, ctrl=current_chord_ctrl
                    )
                    current_chord = None
                    current_note_delays = {}
                    host.note_index = next_idx
                    host._gui_update()
                    continue

                host._release_ctrl()
                # Pedal-triggered note timing is independent of the no-pedal BPM timer.
                def wait_cancelled(
                    generation: int = pedal_generation,
                    auto_mode: bool = chord_auto_play_no_pedal,
                ) -> bool:
                    return (
                        should_stop()
                        or (not host.playing) or host.restart
                        or host.freeze_note
                        or host._force_release_all
                        or song_changed()
                        or (
                            not auto_mode
                            and host._pedal_generation != generation
                        )
                        or bool(host.auto_play_no_pedal) != auto_mode
                    )
                if (
                    not chord_auto_play_no_pedal
                    and host.hold_star
                    and not (
                        pedal_was_down
                        and host._pedal_generation != pedal_generation
                    )
                ):
                    pedal_was_down = True
                    host._wait_pedal_release(cancel_fn=wait_cancelled)
                elif chord_auto_play_no_pedal:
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

                    # In no-pedal mode the physical pedal is deliberately
                    # ignored. It must not turn a BPM-timed song back into
                    # pedal-controlled playback after the user disabled it.
                    if current_chord:
                        host._release_active_chord(
                            current_chord, ctrl=current_chord_ctrl
                        )
                        current_chord = None
                        current_note_delays = {}

                    # Wait the remainder of the beat only after releasing the
                    # note, so tempo controls rhythm rather than key hold.
                    host._wait_until(no_pedal_deadline, wait_cancelled)

                # A pause, restart, freeze, mode switch or forced release breaks
                # the automatic tempo grid; the next automatic section starts
                # with a fresh origin instead of inheriting a stale deadline.
                if (
                    not host.playing
                    or host.restart
                    or host.freeze_note
                    or host._force_release_all
                    or song_changed()
                    or bool(host.auto_play_no_pedal) != chord_auto_play_no_pedal
                ):
                    no_pedal_next_start_deadline = None

                if sync_song_change():
                    continue

                if host._force_release_all:
                    host._force_release_all = False

                if current_chord:
                    mode_changed_during_chord = (
                        bool(host.auto_play_no_pedal)
                        != chord_auto_play_no_pedal
                    )
                    if chord_randomized_no_pedal and not mode_changed_during_chord:
                        # Randomized key-up offsets belong only to chords that
                        # stayed in automatic/no-pedal mode for their lifetime.
                        host._release_chord_with_delays(
                            current_note_delays,
                            release_origin=time.perf_counter(),
                            cancel_fn=wait_cancelled,
                        )
                    else:
                        # Pedal mode and live mode transitions release at once;
                        # the physical pedal remains the hold authority only
                        # while the selected mode has not changed.
                        host._release_active_chord(
                            current_chord, ctrl=current_chord_ctrl
                        )
                    current_chord = None
                    current_note_delays = {}
                if sync_song_change():
                    continue
                # F6 нажали посреди аккорда: аккорд доиграл и отпустился,
                # но позицию НЕ двигаем — входим в ручной режим.
                if host.freeze_note and host.playing and not host.restart:
                    host._frozen_loop(chord, no_ctrl, with_ctrl)
                    continue
                host.note_index = next_idx
                    
                if host.song:
                    host.progress = int(host.note_index * 100 / len(host.song))
                host._gui_update()

            except PlaybackOutputError as exc:
                no_pedal_next_start_deadline = None
                # A failed key/MIDI/audio note-on is not a harmless transient
                # state update. Continuing would advance or retry a song while
                # telling the UI that notes were emitted successfully.
                logger.error("Playback output failed; stopping transport: %s", exc)
                host.playing = False
                if current_chord:
                    try:
                        host._release_active_chord(
                            current_chord, ctrl=current_chord_ctrl
                        )
                    except Exception:
                        logger.exception(
                            "Could not release active chord after output failure"
                        )
                    current_chord = None
                    current_note_delays = {}
                try:
                    host.release_all()
                except Exception:
                    logger.exception("Could not release notes after output failure")
                host._force_release_all = False
                try:
                    host._log_play_end()
                    host._gui_update()
                except Exception:
                    logger.exception(
                        "Could not refresh state after playback output failure"
                    )
                break
            except Exception as e:  # noqa: BLE001 - recover non-output state errors
                no_pedal_next_start_deadline = None
                logger.error(f"Main loop error: {e}")
                # A target-only output failure must stop playback rather than
                # retrying forever against a closed/minimized Roblox window.
                # This also prevents a later foreground app from receiving notes.
                targeted_keyboard = getattr(host, "keyboard", None)
                if getattr(targeted_keyboard, "requires_target_window", False):
                    host.playing = False
                    if current_chord:
                        try:
                            host._release_active_chord(
                                current_chord, ctrl=current_chord_ctrl
                            )
                        except Exception:
                            logger.exception(
                                "Could not release active Roblox chord after target loss"
                            )
                        current_chord = None
                        current_note_delays = {}
                    try:
                        host._release_ctrl()
                    except Exception:
                        logger.exception("Could not release modifiers after Roblox target loss")
                    try:
                        host.release_all()
                    except Exception:
                        logger.exception("Could not release notes after Roblox target loss")
                    try:
                        host._log_play_end()
                        host._gui_update()
                    except Exception:
                        logger.exception("Could not refresh state after Roblox target loss")
                    break

                # Гарантированно отпускаем всё, чтобы не залип ни Ctrl, ни нота
                if current_chord:
                    try:
                        host._release_active_chord(
                            current_chord, ctrl=current_chord_ctrl
                        )
                    except Exception:
                        logger.exception(
                            "Could not release active chord during playback recovery"
                        )
                    current_chord = None
                    current_note_delays = {}
                host._release_ctrl()
                time.sleep(0.05)

        # Cooperative shutdown must release any chord that was active when
        # the worker was asked to stop. This is safe even after a normal stop.
        if current_chord:
            try:
                host._release_active_chord(
                    current_chord, ctrl=current_chord_ctrl
                )
            except Exception:
                logger.exception("Could not release active chord during shutdown")
        host._release_ctrl()
        if should_stop():
            try:
                host.release_all()
            except Exception:
                logger.exception("Could not release all keys during shutdown")

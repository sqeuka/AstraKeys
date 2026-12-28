"""Optional real-time audio output adapter with a NumPy-free runtime."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from astrakeys_core.audio import (
    synthesize_audio_block,
    synthesize_audio_block_into,
)
from astrakeys_core.native_audio import render_native_audio_block
from astrakeys_core.settings_validation import normalize_audio_volume

logger = logging.getLogger("AstraKeys.audio")

try:
    import sounddevice as _sounddevice
except Exception:  # noqa: BLE001 - audio is an optional runtime capability
    _sounddevice = None

# RawOutputStream works with the Python buffer protocol; NumPy is not required.
AUDIO_AVAILABLE = _sounddevice is not None
_DEFAULT = object()


class AudioNotePlayer:
    """Small polyphonic ADSR audio-output service backed by sounddevice.

    Packaged builds render blocks in Rust. A pure-Python buffer renderer keeps
    source checkouts and systems without the native library functional too.
    """

    SAMPLE_RATE = 44100
    BLOCK_SIZE = 256
    MAX_VOICES = 32

    def __init__(
        self,
        volume: float = 0.7,
        *,
        sounddevice_module: Any = _DEFAULT,
        numpy_module: Any = None,
        synthesize_block: Callable[..., Any] = synthesize_audio_block,
    ):
        self._sounddevice = (
            _sounddevice if sounddevice_module is _DEFAULT else sounddevice_module
        )
        self._numpy = numpy_module
        self._synthesize_block = synthesize_block
        self.ok = self._sounddevice is not None
        self.sample_rate = self.SAMPLE_RATE
        self.volume = normalize_audio_volume(volume)
        # Serialize stream creation/teardown with note-on so a concurrent close
        # cannot clear voices and then let a late note-on create orphaned state.
        self._lifecycle_lock = threading.RLock()
        self._voices_lock = threading.Lock()
        self._voices: dict[int, dict[str, Any]] = {}
        self._voice_refs: dict[int, int] = {}
        self._frame = 0
        self._stream = None
        self._stream_close_pending = False
        self._stream_lock = threading.Lock()

    def _ensure_stream(self) -> bool:
        if not self.ok or self._stream_close_pending:
            return False
        if self._stream is not None:
            return True
        with self._stream_lock:
            if self._stream is not None:
                return True

            candidate = None
            try:
                candidate = self._sounddevice.RawOutputStream(
                    samplerate=self.sample_rate,
                    channels=2,
                    dtype="float32",
                    blocksize=self.BLOCK_SIZE,
                    callback=self._callback,
                )
                candidate.start()
            except Exception:
                logger.exception("Audio stream initialization failed")
                if candidate is not None:
                    try:
                        candidate.stop()
                    except Exception:
                        logger.debug(
                            "Failed audio stream stop after start error",
                            exc_info=True,
                        )
                    cleanup_succeeded = True
                    try:
                        close_result = candidate.close()
                        cleanup_succeeded = close_result is not False
                    except Exception:
                        cleanup_succeeded = False
                        logger.exception(
                            "Failed audio stream close after start error; retaining handle"
                        )
                    if not cleanup_succeeded:
                        # Keep ownership so runtime shutdown can retry close().
                        self._stream = candidate
                        self._stream_close_pending = True
                self.ok = False
                return False

            # Publish the stream only after start() has succeeded. Close and
            # note-on are serialized by _lifecycle_lock.
            self._stream = candidate
            return True

    def set_volume(self, volume: float) -> None:
        self.volume = normalize_audio_volume(volume)

    def note_on(self, note: int | None, velocity: int = 100) -> bool:
        """Start or reference an audio voice; return False when output is unavailable."""
        if note is None:
            return False
        try:
            note_number = int(note)
            velocity_number = float(velocity)
        except (TypeError, ValueError, OverflowError):
            return False
        if not 0 <= note_number <= 127:
            return False
        if not (velocity_number > 0.0 and velocity_number < float("inf")):
            return False
        normalized_velocity = min(127.0, velocity_number) / 127.0

        with self._lifecycle_lock:
            if not self.ok or not self._ensure_stream():
                return False

            frequency = 440.0 * (2.0 ** ((note_number - 69) / 12.0))
            with self._voices_lock:
                current_voice = self._voices.get(note_number)
                if current_voice is not None and current_voice["release_frame"] is None:
                    self._voice_refs[note_number] = (
                        self._voice_refs.get(note_number, 1) + 1
                    )
                    return True

                if len(self._voices) >= self.MAX_VOICES and note_number not in self._voices:
                    oldest = min(
                        self._voices.items(),
                        key=lambda item: item[1]["start_frame"],
                    )[0]
                    self._voices.pop(oldest, None)
                    self._voice_refs.pop(oldest, None)
                self._voices[note_number] = {
                    "freq": frequency,
                    "start_frame": self._frame,
                    "release_frame": None,
                    "velocity": normalized_velocity,
                }
                self._voice_refs[note_number] = 1
            return True

    def note_off(self, note: int | None) -> bool:
        if note is None:
            return False
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return False
        with self._voices_lock:
            references = self._voice_refs.get(note_number, 0)
            voice = self._voices.get(note_number)
            if references <= 0 and (
                voice is None or voice["release_frame"] is not None
            ):
                return True
            if not self.ok:
                return False
            if references > 1:
                self._voice_refs[note_number] = references - 1
                return True
            self._voice_refs.pop(note_number, None)
            if voice and voice["release_frame"] is None:
                voice["release_frame"] = self._frame
            return True

    def all_notes_off(self) -> bool:
        with self._voices_lock:
            has_active_voices = any(
                voice["release_frame"] is None
                for voice in self._voices.values()
            )
            if has_active_voices and not self.ok:
                return False
            for voice in self._voices.values():
                if voice["release_frame"] is None:
                    voice["release_frame"] = self._frame
            self._voice_refs.clear()
            return True

    def close(self) -> bool:
        # Keep note_on outside the close window. Retain the stream handle when
        # close fails so a later runtime shutdown attempt can retry it.
        with self._lifecycle_lock:
            with self._stream_lock:
                stream = self._stream
            with self._voices_lock:
                self._voices.clear()
                self._voice_refs.clear()
            if stream is None:
                self._stream_close_pending = False
                return True

            self._stream_close_pending = True
            try:
                stream.stop()
            except Exception:
                # A failed stop does not prevent close() from releasing the
                # underlying device handle.
                logger.debug("Audio stream stop failed", exc_info=True)
            try:
                close_result = stream.close()
                if close_result is False:
                    logger.error(
                        "Audio stream close was rejected; retaining handle for retry"
                    )
                    return False
            except Exception:
                logger.exception(
                    "Audio stream close failed; retaining handle for retry"
                )
                return False

            with self._stream_lock:
                if self._stream is stream:
                    self._stream = None
            self._stream_close_pending = False
            return True

    @staticmethod
    def _clear_output(outdata) -> None:
        view = memoryview(outdata).cast("B")
        view[:] = bytes(view.nbytes)

    def _render_numpy_compatibility_block(
        self, voices_snapshot, current_frame, frames, outdata
    ):
        """Preserve the injectable legacy synthesizer API for custom callers."""
        stereo, remove_notes = self._synthesize_block(
            voices_snapshot,
            current_frame,
            frames,
            self.sample_rate,
            self.volume,
            self._numpy,
        )
        if stereo is None:
            self._clear_output(outdata)
            return remove_notes
        source = memoryview(stereo).cast("B")
        destination = memoryview(outdata).cast("B")
        if source.nbytes != destination.nbytes:
            raise ValueError("audio synthesizer returned a block with the wrong size")
        destination[:] = source
        return remove_notes

    def _callback(self, outdata, frames, time_info, status) -> None:
        del time_info
        if status:
            logger.debug("Audio callback status: %s", status)
        try:
            if not self.ok:
                self._clear_output(outdata)
                return
            with self._voices_lock:
                current_frame = self._frame
                voices_snapshot = dict(self._voices)

            finished_notes = render_native_audio_block(
                voices_snapshot,
                current_frame=current_frame,
                frames=frames,
                sample_rate=self.sample_rate,
                volume=self.volume,
                output_buffer=outdata,
            )
            if finished_notes is None:
                if self._numpy is not None:
                    try:
                        finished_notes = self._render_numpy_compatibility_block(
                            voices_snapshot, current_frame, frames, outdata
                        )
                    except Exception:
                        logger.debug(
                            "Legacy audio renderer failed; using buffer fallback",
                            exc_info=True,
                        )
                        finished_notes = synthesize_audio_block_into(
                            voices_snapshot,
                            current_frame,
                            frames,
                            self.sample_rate,
                            self.volume,
                            outdata,
                        )
                else:
                    finished_notes = synthesize_audio_block_into(
                        voices_snapshot,
                        current_frame,
                        frames,
                        self.sample_rate,
                        self.volume,
                        outdata,
                    )

            with self._voices_lock:
                for note in finished_notes:
                    # A new key-down may have replaced this voice while the
                    # audio callback rendered the previous, released instance.
                    if self._voices.get(note) is voices_snapshot.get(note):
                        self._voices.pop(note, None)
                        self._voice_refs.pop(note, None)
                self._frame += frames
        except Exception:
            logger.exception("Audio callback failed")
            try:
                self._clear_output(outdata)
            except Exception:
                logger.debug("Could not clear audio output buffer", exc_info=True)

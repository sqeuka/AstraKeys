"""Optional real-time audio output adapter for AstraKeys desktop builds."""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from typing import Any

from astrakeys_core.audio import synthesize_audio_block

logger = logging.getLogger("AstraKeys.audio")

try:
    import numpy as _numpy
    import sounddevice as _sounddevice
except Exception:  # noqa: BLE001 - audio is an optional runtime capability
    _numpy = None
    _sounddevice = None

AUDIO_AVAILABLE = _numpy is not None and _sounddevice is not None
_DEFAULT = object()


class AudioNotePlayer:
    """Small polyphonic ADSR audio-output service backed by sounddevice."""

    SAMPLE_RATE = 44100
    BLOCK_SIZE = 256
    MAX_VOICES = 32

    def __init__(
        self,
        volume: float = 0.7,
        *,
        sounddevice_module: Any = _DEFAULT,
        numpy_module: Any = _DEFAULT,
        synthesize_block: Callable[..., Any] = synthesize_audio_block,
    ):
        self._sounddevice = (
            _sounddevice if sounddevice_module is _DEFAULT else sounddevice_module
        )
        self._numpy = _numpy if numpy_module is _DEFAULT else numpy_module
        self._synthesize_block = synthesize_block
        self.ok = self._sounddevice is not None and self._numpy is not None
        self.sample_rate = self.SAMPLE_RATE
        self.volume = self._normalize_volume(volume, default=0.7)
        self._voices_lock = threading.Lock()
        self._voices: dict[int, dict[str, Any]] = {}
        self._voice_press_counts: dict[int, int] = {}
        self._frame = 0
        self._stream = None
        self._stream_lock = threading.Lock()

    def _ensure_stream(self) -> bool:
        if not self.ok:
            return False
        if self._stream is not None:
            return True
        with self._stream_lock:
            if self._stream is not None:
                return True
            stream = None
            try:
                stream = self._sounddevice.OutputStream(
                    samplerate=self.sample_rate,
                    channels=2,
                    dtype="float32",
                    blocksize=self.BLOCK_SIZE,
                    callback=self._callback,
                )
                stream.start()
                self._stream = stream
                return True
            except Exception:
                logger.exception("Audio stream initialization failed")
                if stream is not None:
                    try:
                        stream.stop()
                    except Exception:
                        logger.debug("Failed audio stream stop after startup error", exc_info=True)
                    try:
                        stream.close()
                    except Exception:
                        logger.debug("Failed audio stream close after startup error", exc_info=True)
                self._stream = None
                self.ok = False
                return False

    @staticmethod
    def _normalize_volume(value: object, *, default: float) -> float:
        try:
            numeric = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(numeric):
            return default
        return max(0.0, min(1.0, numeric))

    def set_volume(self, volume: float) -> None:
        self.volume = self._normalize_volume(volume, default=self.volume)

    def note_on(self, note: int | None, velocity: int = 100) -> None:
        if not self.ok or note is None:
            return
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return
        if not 0 <= note_number <= 127:
            return

        try:
            velocity_value = float(velocity)
        except (TypeError, ValueError, OverflowError):
            return
        if not math.isfinite(velocity_value) or velocity_value < 0:
            return
        if velocity_value == 0:
            # Match MIDI semantics: note_on with velocity zero is note_off.
            self.note_off(note_number)
            return
        if not self._ensure_stream():
            return

        frequency = 440.0 * (2.0 ** ((note_number - 69) / 12.0))
        normalized_velocity = max(0.0, min(127.0, velocity_value)) / 127.0
        with self._voices_lock:
            current_voice = self._voices.get(note_number)
            if current_voice is not None and current_voice["release_frame"] is None:
                # The same MIDI pitch can be held by multiple source keys or
                # overlapping tracks. Do not restart or release its voice until
                # every matching key-up has arrived.
                self._voice_press_counts[note_number] = (
                    self._voice_press_counts.get(note_number, 1) + 1
                )
                return

            if len(self._voices) >= self.MAX_VOICES and note_number not in self._voices:
                oldest = min(
                    self._voices.items(),
                    key=lambda item: item[1]["start_frame"],
                )[0]
                self._voices.pop(oldest, None)
                self._voice_press_counts.pop(oldest, None)
            self._voices[note_number] = {
                "freq": frequency,
                "start_frame": self._frame,
                "release_frame": None,
                "velocity": normalized_velocity,
            }
            self._voice_press_counts[note_number] = 1

    def note_off(self, note: int | None) -> None:
        if not self.ok or note is None:
            return
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return
        with self._voices_lock:
            voice = self._voices.get(note_number)
            press_count = self._voice_press_counts.get(note_number, 0)
            if voice and voice["release_frame"] is None and press_count > 0:
                if press_count > 1:
                    self._voice_press_counts[note_number] = press_count - 1
                    return
                self._voice_press_counts.pop(note_number, None)
                voice["release_frame"] = self._frame

    def all_notes_off(self) -> None:
        if not self.ok:
            return
        with self._voices_lock:
            self._voice_press_counts.clear()
            for voice in self._voices.values():
                if voice["release_frame"] is None:
                    voice["release_frame"] = self._frame

    def close(self) -> None:
        with self._stream_lock:
            stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
        except Exception:
            logger.debug("Audio stream stop failed", exc_info=True)
        try:
            stream.close()
        except Exception:
            logger.debug("Audio stream close failed", exc_info=True)

    def _callback(self, outdata, frames, time_info, status) -> None:
        del time_info, status
        try:
            if not self.ok or self._numpy is None:
                outdata.fill(0.0)
                return
            with self._voices_lock:
                current_frame = self._frame
                voices_snapshot = dict(self._voices)

            stereo, remove_notes = self._synthesize_block(
                voices_snapshot,
                current_frame,
                frames,
                self.sample_rate,
                self.volume,
                self._numpy,
            )
            with self._voices_lock:
                for note in remove_notes:
                    self._voices.pop(note, None)
                    self._voice_press_counts.pop(note, None)
                self._frame += frames

            if stereo is None:
                outdata.fill(0.0)
            else:
                outdata[:, :] = stereo
        except Exception:
            logger.exception("Audio callback failed")
            try:
                outdata.fill(0.0)
            except Exception:
                logger.debug("Could not clear audio output buffer", exc_info=True)

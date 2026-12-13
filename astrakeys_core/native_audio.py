"""ctypes adapter for the dependency-free Rust audio synthesizer."""

from __future__ import annotations

import ctypes
import logging
from collections.abc import Mapping
from typing import Any

from . import native_playback

logger = logging.getLogger("AstraKeys.native_audio")
_NO_RELEASE_FRAME = (1 << 64) - 1


class _AudioVoice(ctypes.Structure):
    _fields_ = [
        ("note_id", ctypes.c_uint64),
        ("frequency_hz", ctypes.c_double),
        ("start_frame", ctypes.c_uint64),
        ("release_frame", ctypes.c_uint64),
        ("velocity", ctypes.c_float),
    ]


def _audio_function():
    library = native_playback._NATIVE_LIBRARY
    if library is None:
        return None
    try:
        function = getattr(library, "_astrakeys_audio_synth_function", None)
        if function is not None:
            return function
        function = library.astrakeys_synthesize_audio_block
        function.argtypes = [
            ctypes.POINTER(_AudioVoice),
            ctypes.c_size_t,
            ctypes.c_uint64,
            ctypes.c_size_t,
            ctypes.c_double,
            ctypes.c_float,
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_size_t,
        ]
        function.restype = ctypes.c_int64
        library._astrakeys_audio_synth_function = function
        return function
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def native_audio_available() -> bool:
    """Return whether the currently loaded Rust library exports audio synthesis."""
    return _audio_function() is not None


def render_native_audio_block(
    voices: Mapping[int, Mapping[str, Any]],
    *,
    current_frame: int,
    frames: int,
    sample_rate: float,
    volume: float,
    output_buffer: Any,
) -> list[int] | None:
    """Render into a writable interleaved float32 buffer, or request fallback.

    The output buffer is owned by sounddevice. This bridge never allocates the
    sample buffer; it only creates the small per-voice ABI arrays.
    """
    function = _audio_function()
    if function is None:
        return None

    try:
        frame_count = int(frames)
        frame_origin = int(current_frame)
        rate = float(sample_rate)
        level = float(volume)
        if frame_count < 0 or frame_origin < 0 or frame_count == 0:
            return [] if frame_count == 0 else None

        output_view = memoryview(output_buffer)
        required_bytes = frame_count * 2 * ctypes.sizeof(ctypes.c_float)
        if (
            output_view.readonly
            or not output_view.contiguous
            or output_view.nbytes != required_bytes
        ):
            return None

        output_array_type = ctypes.c_float * (frame_count * 2)
        output_array = output_array_type.from_buffer(output_view)

        note_ids = [int(note) for note in voices]
        if any(note < 0 or note > _NO_RELEASE_FRAME for note in note_ids):
            return None

        voice_array_type = _AudioVoice * len(note_ids)
        voice_array = voice_array_type()
        for index, note in enumerate(note_ids):
            voice = voices[note]
            release_frame = voice.get("release_frame")
            voice_array[index] = _AudioVoice(
                note_id=note,
                frequency_hz=float(voice["freq"]),
                start_frame=int(voice["start_frame"]),
                release_frame=(
                    _NO_RELEASE_FRAME
                    if release_frame is None
                    else int(release_frame)
                ),
                velocity=float(voice["velocity"]),
            )

        finished_array_type = ctypes.c_uint8 * max(1, len(note_ids))
        finished_array = finished_array_type()
        result = function(
            voice_array,
            len(note_ids),
            frame_origin,
            frame_count,
            rate,
            level,
            output_array,
            frame_count * 2,
            finished_array,
            len(note_ids),
        )
        if result < 0 or result != len(note_ids):
            logger.debug(
                "Rust audio synthesizer returned status %s; using Python fallback",
                result,
            )
            return None

        return [
            note_ids[index]
            for index in range(len(note_ids))
            if finished_array[index]
        ]
    except (
        BufferError,
        KeyError,
        OverflowError,
        TypeError,
        ValueError,
        OSError,
        ctypes.ArgumentError,
    ):
        logger.debug(
            "Rust audio synthesizer failed; using Python fallback",
            exc_info=True,
        )
        return None

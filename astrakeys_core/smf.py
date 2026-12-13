"""Standard MIDI File parsing and writing backed by the optional Rust core.

The Rust implementation handles binary SMF parsing and encoding in packaged
builds. A small standard-library fallback keeps source checkouts usable when
the native library has not been compiled yet.
"""

from __future__ import annotations

import ctypes
import math
import struct
from pathlib import Path
from collections.abc import Iterable, Sequence

from . import native_playback


class _MidiFileEvent(ctypes.Structure):
    _fields_ = [
        ("time_seconds", ctypes.c_double),
        ("event_type", ctypes.c_uint8),
        ("channel", ctypes.c_uint8),
        ("data1", ctypes.c_uint8),
        ("data2", ctypes.c_uint8),
    ]


class _MidiWriteNote(ctypes.Structure):
    _fields_ = [
        ("pitch", ctypes.c_uint8),
        ("velocity", ctypes.c_uint8),
        ("start_beats", ctypes.c_double),
        ("duration_beats", ctypes.c_double),
    ]


_PARSE_ERRORS = {
    -20: "invalid parser input",
    -21: "invalid MIDI header",
    -22: "malformed MIDI track",
    -23: "MIDI type 2 contains independent patterns and is not supported.",
    -24: "invalid MIDI time division",
    -25: "native MIDI output buffer was too small",
}


def _parser_function():
    library = native_playback._NATIVE_LIBRARY
    if library is None:
        return None
    try:
        function = library.astrakeys_parse_midi_file
        function.argtypes = [
            ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t,
            ctypes.POINTER(_MidiFileEvent), ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_double),
        ]
        function.restype = ctypes.c_int64
        return function
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _writer_function():
    library = native_playback._NATIVE_LIBRARY
    if library is None:
        return None
    try:
        function = library.astrakeys_write_midi_file
        function.argtypes = [
            ctypes.POINTER(_MidiWriteNote), ctypes.c_size_t,
            ctypes.c_double, ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t,
        ]
        function.restype = ctypes.c_int64
        return function
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def native_smf_available() -> bool:
    """Return whether both native Standard MIDI File operations are available."""
    return _parser_function() is not None and _writer_function() is not None


def parse_midi_file(path: str | Path):
    """Return absolute-time events and file end time, or None without Rust.

    Each event is a tuple of time_seconds, event_type, channel, data1, data2.
    Event type 1 is note-on, 2 is note-off, and 3 is selected control-change.
    """
    function = _parser_function()
    if function is None:
        return None

    data = Path(path).read_bytes()
    input_bytes = (ctypes.c_uint8 * max(1, len(data))).from_buffer_copy(data or b"\0")
    end_time = ctypes.c_double(0.0)
    null_output = ctypes.POINTER(_MidiFileEvent)()
    count = int(function(input_bytes, len(data), null_output, 0, ctypes.byref(end_time)))
    if count < 0:
        raise ValueError(_PARSE_ERRORS.get(count, f"native parser status {count}"))
    if count == 0:
        return [], float(end_time.value)

    output = (_MidiFileEvent * count)()
    written = int(function(input_bytes, len(data), output, count, ctypes.byref(end_time)))
    if written != count:
        raise ValueError(_PARSE_ERRORS.get(written, f"native parser status {written}"))
    events = [
        (float(output[i].time_seconds), int(output[i].event_type),
         int(output[i].channel), int(output[i].data1), int(output[i].data2))
        for i in range(count)
    ]
    return events, float(end_time.value)


def _encode_vlq(value: int) -> bytes:
    number = int(value)
    if not 0 <= number <= 0x0FFFFFFF:
        raise ValueError("MIDI delta time exceeds the Standard MIDI File limit")
    encoded = [number & 0x7F]
    number >>= 7
    while number:
        encoded.insert(0, (number & 0x7F) | 0x80)
        number >>= 7
    return bytes(encoded)


def _normalize_notes(notes: Iterable[Sequence[float]]) -> list[tuple[int, int, float, float]]:
    normalized = []
    for item in notes:
        if len(item) != 4:
            raise ValueError("Each MIDI note must contain pitch, start, duration and velocity")
        pitch_raw, start_raw, duration_raw, velocity_raw = item
        pitch_number = float(pitch_raw)
        velocity_number = float(velocity_raw)
        start = float(start_raw)
        duration = float(duration_raw)
        if not all(math.isfinite(value) for value in (pitch_number, velocity_number, start, duration)):
            raise ValueError("MIDI notes must contain finite values")
        if not pitch_number.is_integer() or not velocity_number.is_integer():
            raise ValueError("MIDI pitch and velocity must be integers")
        pitch = int(pitch_number)
        velocity = int(velocity_number)
        if not 0 <= pitch <= 127 or not 1 <= velocity <= 127:
            raise ValueError("MIDI pitch must be 0..127 and velocity 1..127")
        if start < 0 or duration < 0:
            raise ValueError("MIDI note start and duration cannot be negative")
        normalized.append((pitch, velocity, start, duration))
    return normalized


def _python_encode_smf(notes: list[tuple[int, int, float, float]], bpm: float) -> bytes:
    tempo = round(60_000_000.0 / bpm)
    events = []
    for pitch, velocity, start, duration in notes:
        start_tick = round(start * 480)
        end_tick = max(start_tick + 1, round((start + duration) * 480))
        events.extend(((start_tick, 1, pitch, velocity), (end_tick, 0, pitch, 0)))
    events.sort(key=lambda event: (event[0], event[1], event[2]))

    track = bytearray(b"\x00\xff\x51\x03")
    track.extend(tempo.to_bytes(3, "big"))
    previous_tick = 0
    for tick, action, pitch, velocity in events:
        track.extend(_encode_vlq(tick - previous_tick))
        track.extend((0x80, pitch, 0) if action == 0 else (0x90, pitch, velocity))
        previous_tick = tick
    track.extend(b"\x00\xff\x2f\x00")
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480)
    return header + b"MTrk" + struct.pack(">I", len(track)) + bytes(track)


def encode_midi_file(notes: Iterable[Sequence[float]], bpm: float = 120.0) -> bytes:
    """Encode note tuples as a type-0 Standard MIDI File."""
    normalized = _normalize_notes(notes)
    tempo_bpm = float(bpm)
    if not math.isfinite(tempo_bpm) or not 20 <= tempo_bpm <= 400:
        raise ValueError("BPM must be finite and in the range 20..400")

    function = _writer_function()
    if function is None:
        return _python_encode_smf(normalized, tempo_bpm)

    source = (_MidiWriteNote * len(normalized))(
        *[_MidiWriteNote(pitch, velocity, start, duration)
          for pitch, velocity, start, duration in normalized]
    )
    source_pointer = (
        ctypes.cast(source, ctypes.POINTER(_MidiWriteNote))
        if normalized else ctypes.POINTER(_MidiWriteNote)()
    )
    length = int(function(source_pointer, len(normalized), tempo_bpm, ctypes.POINTER(ctypes.c_uint8)(), 0))
    if length < 0:
        raise ValueError(f"Native MIDI writer failed with status {length}")
    output = (ctypes.c_uint8 * length)()
    written = int(function(source_pointer, len(normalized), tempo_bpm, output, length))
    if written != length:
        raise ValueError(f"Native MIDI writer returned {written} bytes; expected {length}")
    return bytes(output)


def write_midi_file(path: str | Path, notes: Iterable[Sequence[float]], bpm: float = 120.0) -> Path:
    """Write a Standard MIDI File using Rust or the standard-library fallback."""
    target = Path(path)
    target.write_bytes(encode_midi_file(notes, bpm))
    return target

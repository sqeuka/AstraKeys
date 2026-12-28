"""Standard MIDI File parsing and writing backed by the optional Rust core.

The Rust implementation handles binary SMF parsing and encoding in packaged
builds. A small standard-library fallback keeps source checkouts usable when
the native library has not been compiled yet.
"""

from __future__ import annotations

import ctypes
import math
import os
import struct
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path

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


def _read_vlq(data: bytes, cursor: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if cursor >= len(data):
            raise ValueError("truncated MIDI variable-length quantity")
        current = data[cursor]
        cursor += 1
        value = (value << 7) | (current & 0x7F)
        if current & 0x80 == 0:
            return value, cursor
    raise ValueError("MIDI variable-length quantity is longer than four bytes")


def _parse_smf_python(data: bytes):
    """Pure-Python SMF fallback for source runs without a compiled Rust library."""
    if len(data) < 14 or data[:4] != b"MThd":
        raise ValueError("invalid MIDI header")
    header_length = struct.unpack_from(">I", data, 4)[0]
    if header_length < 6 or 8 + header_length > len(data):
        raise ValueError("invalid MIDI header length")
    file_format, track_count, division = struct.unpack_from(">HHH", data, 8)
    if file_format == 2:
        raise ValueError("MIDI type 2 contains independent patterns and is not supported.")
    if file_format not in (0, 1) or track_count == 0:
        raise ValueError("unsupported MIDI file format")
    if file_format == 0 and track_count != 1:
        raise ValueError("MIDI type 0 must contain exactly one track")

    if division & 0x8000:
        fps_code = ((division >> 8) & 0xFF) - 256
        ticks_per_frame = division & 0xFF
        if ticks_per_frame == 0:
            raise ValueError("invalid MIDI SMPTE time division")
        fps = {
            -24: 24.0,
            -25: 25.0,
            -29: 30_000.0 / 1_001.0,
            -30: 30.0,
        }.get(fps_code)
        if fps is None:
            raise ValueError("unsupported MIDI SMPTE frame rate")
        ticks_per_beat = None
        ticks_per_second = fps * ticks_per_frame
    else:
        ticks_per_beat = division & 0x7FFF
        if ticks_per_beat == 0:
            raise ValueError("invalid MIDI ticks per beat")
        ticks_per_second = 0.0

    raw_events = []
    max_tick = 0
    offset = 8 + header_length
    parsed_tracks = 0

    while parsed_tracks < track_count:
        if offset + 8 > len(data):
            raise ValueError("truncated MIDI track header")
        chunk_id = data[offset:offset + 4]
        chunk_length = struct.unpack_from(">I", data, offset + 4)[0]
        offset += 8
        chunk_end = offset + chunk_length
        if chunk_end > len(data):
            raise ValueError("truncated MIDI track data")
        if chunk_id != b"MTrk":
            offset = chunk_end
            continue

        track_data = data[offset:chunk_end]
        cursor = 0
        tick = 0
        running_status = None
        event_order = 0

        while cursor < len(track_data):
            delta, cursor = _read_vlq(track_data, cursor)
            tick += delta
            max_tick = max(max_tick, tick)
            if cursor >= len(track_data):
                raise ValueError("missing MIDI event status")
            first = track_data[cursor]
            cursor += 1

            if first < 0x80:
                if running_status is None:
                    raise ValueError("MIDI running status without a channel status")
                status = running_status
                first_data = first
            else:
                status = first
                first_data = None

            if 0x80 <= status <= 0xEF:
                running_status = status
                message_type = status >> 4
                channel = status & 0x0F
                if first_data is None:
                    if cursor >= len(track_data):
                        raise ValueError("truncated MIDI channel message")
                    data1 = track_data[cursor]
                    cursor += 1
                else:
                    data1 = first_data
                data1 = min(data1, 0x7F)

                if message_type in (0x0C, 0x0D):
                    data2 = 0
                else:
                    if cursor >= len(track_data):
                        raise ValueError("truncated MIDI channel message")
                    data2 = min(track_data[cursor], 0x7F)
                    cursor += 1

                event_type = None
                if message_type == 0x08:
                    event_type = 2
                elif message_type == 0x09:
                    event_type = 2 if data2 == 0 else 1
                elif message_type == 0x0B and data1 in (64, 120, 121, 123):
                    event_type = 3
                if event_type is not None:
                    raw_events.append(
                        (tick, parsed_tracks, event_order, "channel",
                         event_type, channel, data1, data2)
                    )
            elif status in (0xF0, 0xF7):
                running_status = None
                length, cursor = _read_vlq(track_data, cursor)
                cursor += length
                if cursor > len(track_data):
                    raise ValueError("truncated MIDI system-exclusive event")
            elif status == 0xFF:
                running_status = None
                if cursor >= len(track_data):
                    raise ValueError("truncated MIDI meta event")
                meta_type = track_data[cursor]
                cursor += 1
                length, cursor = _read_vlq(track_data, cursor)
                end = cursor + length
                if end > len(track_data):
                    raise ValueError("truncated MIDI meta-event data")
                payload = track_data[cursor:end]
                cursor = end
                if meta_type == 0x51 and len(payload) == 3:
                    tempo = int.from_bytes(payload, "big")
                    if tempo:
                        raw_events.append(
                            (tick, parsed_tracks, event_order, "tempo", tempo)
                        )
                if meta_type == 0x2F:
                    break
            elif status in (0xF1, 0xF3):
                running_status = None
                cursor += 1
                if cursor > len(track_data):
                    raise ValueError("truncated MIDI system-common event")
            elif status == 0xF2:
                running_status = None
                cursor += 2
                if cursor > len(track_data):
                    raise ValueError("truncated MIDI song-position event")
            elif status == 0xF6 or 0xF8 <= status <= 0xFE:
                running_status = None
            else:
                raise ValueError(f"unsupported MIDI status byte 0x{status:02X}")

            event_order += 1

        parsed_tracks += 1
        offset = chunk_end

    raw_events.sort(key=lambda event: (event[0], event[1], event[2]))
    events = []
    previous_tick = 0
    current_time = 0.0
    tempo_us_per_beat = 500_000.0

    for event in raw_events:
        event_tick = event[0]
        delta_ticks = event_tick - previous_tick
        if ticks_per_beat is not None:
            current_time += (
                delta_ticks * tempo_us_per_beat
                / (ticks_per_beat * 1_000_000.0)
            )
        else:
            current_time += delta_ticks / ticks_per_second
        previous_tick = event_tick

        if event[3] == "tempo":
            if ticks_per_beat is not None:
                tempo_us_per_beat = float(event[4])
        else:
            _, _, _, _, event_type, channel, data1, data2 = event
            events.append(
                (current_time, event_type, channel, data1, data2)
            )

    tail_ticks = max(0, max_tick - previous_tick)
    if ticks_per_beat is not None:
        current_time += (
            tail_ticks * tempo_us_per_beat
            / (ticks_per_beat * 1_000_000.0)
        )
    else:
        current_time += tail_ticks / ticks_per_second

    return events, current_time


def parse_midi_file(path: str | Path):
    """Return absolute-time events and file end time using Rust or Python.

    Each event is a tuple of time_seconds, event_type, channel, data1, data2.
    Event type 1 is note-on, 2 is note-off, and 3 is selected control-change.
    """
    data = Path(path).read_bytes()
    function = _parser_function()
    if function is None:
        return _parse_smf_python(data)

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
    """Atomically write an SMF so a failed export cannot destroy an existing file."""
    target = Path(path)
    data = encode_midi_file(notes, bpm)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=target.parent,
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, target)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
    return target

import io
from pathlib import Path

import mido
import pytest

from astrakeys_core.smf import (
    encode_midi_file,
    native_smf_available,
    parse_midi_file,
    write_midi_file,
)


def test_python_parser_fallback_works_without_native_library(tmp_path: Path, monkeypatch):
    from astrakeys_core import native_playback

    midi = mido.MidiFile(type=1, ticks_per_beat=480)
    tempo_track = mido.MidiTrack()
    note_track = mido.MidiTrack()
    midi.tracks.extend((tempo_track, note_track))
    tempo_track.extend([
        mido.MetaMessage("set_tempo", tempo=500_000, time=0),
        mido.MetaMessage("set_tempo", tempo=1_000_000, time=480),
    ])
    note_track.extend([
        mido.Message("note_on", note=60, velocity=100, time=0),
        mido.Message("note_off", note=60, velocity=0, time=960),
    ])
    path = tmp_path / "python-fallback.mid"
    midi.save(path)

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    parsed = parse_midi_file(path)

    assert parsed is not None
    events, end_time = parsed
    assert [(event[1], event[3]) for event in events] == [(1, 60), (2, 60)]
    assert events[1][0] == pytest.approx(1.5)
    assert end_time == pytest.approx(1.5)


def test_python_writer_fallback_works_without_native_library(monkeypatch):
    from astrakeys_core import native_playback

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    data = encode_midi_file([(60, 0.0, 0.5, 96)], bpm=120)
    midi = mido.MidiFile(file=io.BytesIO(data))

    note_messages = [message for message in midi.tracks[0] if not message.is_meta]
    assert [(message.type, message.note) for message in note_messages] == [
        ("note_on", 60),
        ("note_off", 60),
    ]


def test_standard_midi_writer_emits_a_readable_type_zero_file(tmp_path: Path):
    target = tmp_path / "written.mid"

    write_midi_file(
        target,
        [(60, 0.0, 0.5, 96), (64, 0.5, 0.25, 110)],
        bpm=120,
    )

    midi = mido.MidiFile(str(target))
    assert midi.type == 0
    assert midi.ticks_per_beat == 480
    messages = [message for message in midi.tracks[0] if not message.is_meta]
    assert [(message.type, message.note, message.velocity) for message in messages] == [
        ("note_on", 60, 96),
        ("note_off", 60, 0),
        ("note_on", 64, 110),
        ("note_off", 64, 0),
    ]


def test_standard_midi_writer_embeds_requested_tempo():
    midi = mido.MidiFile(file=io.BytesIO(encode_midi_file([(60, 0.0, 1.0, 100)], bpm=90)))
    tempo = next(message.tempo for message in midi.tracks[0] if message.type == "set_tempo")
    assert tempo == pytest.approx(60_000_000 / 90, abs=1)


def test_standard_midi_writer_rejects_invalid_note_and_tempo():
    with pytest.raises(ValueError, match="pitch"):
        encode_midi_file([(128, 0.0, 1.0, 100)], bpm=120)
    with pytest.raises(ValueError, match="BPM"):
        encode_midi_file([], bpm=0)


@pytest.mark.skipif(not native_smf_available(), reason="Rust SMF core is not built")
def test_native_parser_merges_tracks_and_applies_tempo_map(tmp_path: Path):
    midi = mido.MidiFile(type=1, ticks_per_beat=480)
    tempo_track = mido.MidiTrack()
    note_track = mido.MidiTrack()
    midi.tracks.extend((tempo_track, note_track))
    tempo_track.extend([
        mido.MetaMessage("set_tempo", tempo=500_000, time=0),
        mido.MetaMessage("set_tempo", tempo=1_000_000, time=480),
    ])
    note_track.extend([
        mido.Message("note_on", note=60, velocity=100, time=0),
        mido.Message("note_off", note=60, velocity=0, time=960),
    ])
    path = tmp_path / "tempo-map.mid"
    midi.save(path)

    parsed = parse_midi_file(path)
    assert parsed is not None
    events, end_time = parsed
    assert [(event[1], event[3]) for event in events] == [(1, 60), (2, 60)]
    assert events[1][0] == pytest.approx(1.5)
    assert end_time == pytest.approx(1.5)


@pytest.mark.skipif(not native_smf_available(), reason="Rust SMF core is not built")
def test_native_writer_round_trips_into_native_parser(tmp_path: Path):
    path = tmp_path / "native-roundtrip.mid"
    write_midi_file(path, [(53, 0.0, 1.0, 100)], bpm=120)

    parsed = parse_midi_file(path)
    assert parsed is not None
    events, end_time = parsed
    assert len(events) == 2
    assert events[0][1:] == (1, 0, 53, 100)
    assert events[1][1:] == (2, 0, 53, 0)
    assert events[1][0] == pytest.approx(0.5)
    assert end_time == pytest.approx(0.5)

def test_python_writer_rounds_half_ticks_like_the_native_rust_writer(
    monkeypatch,
):
    from astrakeys_core import native_playback

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    half_tick_beats = 0.5 / 480.0
    data = encode_midi_file(
        [(60, half_tick_beats, half_tick_beats, 96)],
        bpm=120,
    )
    midi = mido.MidiFile(file=io.BytesIO(data))

    absolute_ticks = 0
    note_events = []
    for message in midi.tracks[0]:
        absolute_ticks += message.time
        if message.type in {"note_on", "note_off"}:
            note_events.append((message.type, absolute_ticks, message.note))

    # Rust f64::round() sends the exact half-tick start to tick 1.
    assert note_events == [
        ("note_on", 1, 60),
        ("note_off", 2, 60),
    ]


@pytest.mark.skipif(not native_smf_available(), reason="Rust SMF core is not built")
def test_python_and_native_writers_are_byte_identical_at_half_tick_boundaries(
    monkeypatch,
):
    from astrakeys_core import native_playback

    library = native_playback._NATIVE_LIBRARY
    notes = [
        (60, 0.5 / 480.0, 0.5 / 480.0, 96),
        (64, 2.5 / 480.0, 1.5 / 480.0, 110),
    ]

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", library)
    native_bytes = encode_midi_file(notes, bpm=120)

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    fallback_bytes = encode_midi_file(notes, bpm=120)

    assert fallback_bytes == native_bytes

def test_python_writer_rounds_half_microsecond_tempo_like_rust(monkeypatch):
    from astrakeys_core import native_playback

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    half_microsecond_tempo_bpm = 60_000_000.0 / 500_000.5
    data = encode_midi_file(
        [(60, 0.0, 0.5, 96)],
        bpm=half_microsecond_tempo_bpm,
    )
    midi = mido.MidiFile(file=io.BytesIO(data))

    tempo = next(
        message.tempo
        for message in midi.tracks[0]
        if message.type == "set_tempo"
    )
    assert tempo == 500_001

def test_python_writer_rejects_tick_overflow_with_a_value_error(monkeypatch):
    from astrakeys_core import native_playback

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    with pytest.raises(ValueError, match="tick value"):
        encode_midi_file([(60, 1e308, 0.5, 96)], bpm=120)


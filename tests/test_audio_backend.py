from array import array

from astrakeys_platform.audio import AudioNotePlayer


class FakeStream:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


class FakeSoundDevice:
    def __init__(self):
        self.streams = []

    def RawOutputStream(self, **kwargs):
        stream = FakeStream(**kwargs)
        self.streams.append(stream)
        return stream


def test_audio_player_is_gracefully_disabled_without_sounddevice():
    player = AudioNotePlayer(sounddevice_module=None, numpy_module=None)

    assert player.ok is False
    assert player._ensure_stream() is False
    player.note_on(60)
    player.note_off(60)
    player.all_notes_off()
    player.close()


def test_audio_player_opens_one_raw_stream_without_numpy():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    assert player.ok is True
    assert player._ensure_stream() is True
    assert player._ensure_stream() is True
    assert len(sounddevice.streams) == 1
    assert sounddevice.streams[0].started
    assert sounddevice.streams[0].kwargs["samplerate"] == 44100
    assert sounddevice.streams[0].kwargs["dtype"] == "float32"
    assert sounddevice.streams[0].kwargs["channels"] == 2


def test_audio_player_tracks_note_lifecycle_and_closes_stream():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(volume=1.5, sounddevice_module=sounddevice)
    player.note_on(69, velocity=64)

    assert player.volume == 1.0
    assert player._voices[69]["freq"] == 440.0
    assert player._voices[69]["release_frame"] is None

    player.note_off(69)
    assert player._voices[69]["release_frame"] == player._frame

    player.note_on(60)
    player.all_notes_off()
    assert player._voices[60]["release_frame"] == player._frame

    stream = sounddevice.streams[0]
    player.close()
    assert stream.stopped
    assert stream.closed
    assert player._stream is None


def test_audio_player_limits_polyphony_to_oldest_voice():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    player.MAX_VOICES = 2
    player.note_on(60)
    player._frame = 100
    player.note_on(62)
    player._frame = 200
    player.note_on(64)

    assert 60 not in player._voices
    assert set(player._voices) == {62, 64}


def test_audio_callback_falls_back_to_python_buffer_renderer(monkeypatch):
    from astrakeys_platform import audio as audio_module

    monkeypatch.setattr(audio_module, "render_native_audio_block", lambda *args, **kwargs: None)
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    player.note_on(69)

    output = bytearray(player.BLOCK_SIZE * 2 * 4)
    player._callback(output, player.BLOCK_SIZE, None, None)
    samples = array("f")
    samples.frombytes(output)

    assert len(samples) == player.BLOCK_SIZE * 2
    assert any(abs(sample) > 0.0001 for sample in samples)
    assert all(samples[index] == samples[index + 1] for index in range(0, len(samples), 2))
    assert player._frame == player.BLOCK_SIZE

def test_audio_callback_does_not_remove_a_note_retriggered_during_render(monkeypatch):
    from astrakeys_platform import audio as audio_module

    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    player.note_on(60, velocity=80)
    original_voice = player._voices[60]
    rendered = []

    def finish_old_voice_then_retrigger(voices_snapshot, **_kwargs):
        rendered.append(voices_snapshot[60])
        player.note_on(60, velocity=120)
        return [60]

    monkeypatch.setattr(
        audio_module, "render_native_audio_block", finish_old_voice_then_retrigger
    )
    output = bytearray(player.BLOCK_SIZE * 2 * 4)
    player._callback(output, player.BLOCK_SIZE, None, None)

    assert rendered == [original_voice]
    assert 60 in player._voices
    assert player._voices[60] is not original_voice
    assert player._voices[60]["velocity"] == 120 / 127
    assert player._voices[60]["start_frame"] == player.BLOCK_SIZE
    assert player._frame == player.BLOCK_SIZE

def test_audio_callback_starts_mid_render_notes_at_next_block_boundary(monkeypatch):
    from astrakeys_platform import audio as audio_module

    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    starts = []

    def add_note_during_render(_voices_snapshot, **_kwargs):
        player.note_on(64)
        starts.append(player._voices[64]["start_frame"])
        return []

    monkeypatch.setattr(
        audio_module, "render_native_audio_block", add_note_during_render
    )
    output = bytearray(player.BLOCK_SIZE * 2 * 4)
    player._callback(output, player.BLOCK_SIZE, None, None)

    assert starts == [player.BLOCK_SIZE]
    assert player._voices[64]["start_frame"] == player.BLOCK_SIZE
    assert player._frame == player.BLOCK_SIZE


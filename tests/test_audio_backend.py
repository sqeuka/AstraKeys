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
    assert player.note_on(60) is False
    player.note_off(60)
    player.all_notes_off()
    player.close()


def test_audio_player_opens_one_raw_stream_without_numpy():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    assert player.ok is True
    assert player.note_on(60) is True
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
    assert player.note_on(69, velocity=64) is True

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


def test_audio_player_keeps_a_pitch_active_until_all_sources_release_it():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    player.note_on(60)
    original_voice = player._voices[60]
    player.note_on(60)

    assert player._voice_refs[60] == 2
    assert player._voices[60] is original_voice

    player.note_off(60)
    assert player._voice_refs[60] == 1
    assert player._voices[60]["release_frame"] is None

    player.note_off(60)
    assert 60 not in player._voice_refs
    assert player._voices[60]["release_frame"] == player._frame


def test_audio_player_retrigger_replaces_a_voice_that_is_already_releasing():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    player.note_on(60)
    old_voice = player._voices[60]
    player.note_off(60)
    player.note_on(60)

    assert player._voices[60] is not old_voice
    assert player._voices[60]["release_frame"] is None
    assert player._voice_refs[60] == 1


def test_audio_callback_does_not_remove_a_pitch_retriggered_during_render(monkeypatch):
    from astrakeys_platform import audio as audio_module

    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    player.note_on(60)
    player.note_off(60)
    old_voice = player._voices[60]

    def render_and_retrigger(*_args, **_kwargs):
        player.note_on(60)
        assert player._voices[60] is not old_voice
        return [60]

    monkeypatch.setattr(
        audio_module,
        "render_native_audio_block",
        render_and_retrigger,
    )
    player._callback(bytearray(player.BLOCK_SIZE * 2 * 4), player.BLOCK_SIZE, None, None)

    assert player._voices[60]["release_frame"] is None
    assert player._voice_refs[60] == 1


def test_audio_player_close_clears_voices_even_when_stream_is_not_open():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    player._voices[60] = {
        "freq": 261.63,
        "start_frame": 0,
        "release_frame": None,
        "velocity": 1.0,
    }
    player._voice_refs[60] = 2

    player.close()

    assert player._stream is None
    assert player._voices == {}
    assert player._voice_refs == {}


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
    assert 60 not in player._voice_refs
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


def test_audio_player_reports_when_the_output_stream_cannot_start():
    class BrokenSoundDevice:
        def RawOutputStream(self, **_kwargs):
            raise OSError("simulated output device failure")

    player = AudioNotePlayer(sounddevice_module=BrokenSoundDevice())

    assert player.note_on(60) is False
    assert player.ok is False
    assert player._voices == {}
    assert player._voice_refs == {}


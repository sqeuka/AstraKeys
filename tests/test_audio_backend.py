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

    def OutputStream(self, **kwargs):
        stream = FakeStream(**kwargs)
        self.streams.append(stream)
        return stream


class FakeNumpy:
    pass


def test_audio_player_is_gracefully_disabled_without_optional_dependencies():
    player = AudioNotePlayer(sounddevice_module=None, numpy_module=None)

    assert player.ok is False
    assert player._ensure_stream() is False
    player.note_on(60)
    player.note_off(60)
    player.all_notes_off()
    player.close()


def test_audio_player_closes_stream_when_startup_fails():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    def fail_start():
        raise RuntimeError("audio device became unavailable")

    original_output_stream = sounddevice.OutputStream

    def failing_output_stream(**kwargs):
        stream = original_output_stream(**kwargs)
        stream.start = fail_start
        return stream

    sounddevice.OutputStream = failing_output_stream

    assert player._ensure_stream() is False
    stream = sounddevice.streams[0]
    assert stream.closed
    assert player._stream is None


def test_audio_player_opens_only_one_stream():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    assert player._ensure_stream() is True
    assert player._ensure_stream() is True
    assert len(sounddevice.streams) == 1
    assert sounddevice.streams[0].started
    assert sounddevice.streams[0].kwargs["samplerate"] == 44100


def test_audio_player_tracks_note_lifecycle_and_closes_stream():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        volume=1.5,
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )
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


def test_audio_player_releases_a_shared_pitch_only_after_every_key_up():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    player.note_on(60)
    player.note_on(60)
    assert player._voice_press_counts[60] == 2

    player.note_off(60)
    assert player._voice_press_counts[60] == 1
    assert player._voices[60]["release_frame"] is None

    player.note_off(60)
    assert 60 not in player._voice_press_counts
    assert player._voices[60]["release_frame"] == player._frame


def test_audio_player_ignores_out_of_range_midi_pitches():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    player.note_on(-1)
    player.note_on(128)

    assert sounddevice.streams == []
    assert player._voices == {}


def test_zero_velocity_note_on_releases_existing_audio_voice():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    player.note_on(60)
    player.note_on(60, velocity=0)

    assert len(sounddevice.streams) == 1
    assert player._voice_press_counts == {}
    assert player._voices[60]["release_frame"] == player._frame


def test_negative_audio_velocity_does_not_release_an_active_note():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    player.note_on(60)
    player.note_on(60, velocity=-1)

    assert player._voice_press_counts == {60: 1}
    assert player._voices[60]["release_frame"] is None


def test_audio_player_uses_safe_defaults_for_non_finite_volume():
    player = AudioNotePlayer(
        volume=float("nan"),
        sounddevice_module=FakeSoundDevice(),
        numpy_module=FakeNumpy(),
    )

    assert player.volume == 0.7
    player.set_volume(float("inf"))
    assert player.volume == 0.7
    player.set_volume(0.4)
    player.set_volume(float("nan"))
    assert player.volume == 0.4


def test_audio_player_rejects_non_finite_note_velocity():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )

    player.note_on(60, velocity=float("nan"))
    player.note_on(60, velocity=float("inf"))

    assert sounddevice.streams == []
    assert player._voices == {}


def test_audio_player_limits_polyphony_to_oldest_voice():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        sounddevice_module=sounddevice,
        numpy_module=FakeNumpy(),
    )
    player.MAX_VOICES = 2
    player.note_on(60)
    player._frame = 100
    player.note_on(62)
    player._frame = 200
    player.note_on(64)

    assert 60 not in player._voices
    assert set(player._voices) == {62, 64}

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


def test_audio_player_serializes_note_on_against_concurrent_close():
    import threading

    start_entered = threading.Event()
    allow_start = threading.Event()
    close_started = threading.Event()
    close_finished = threading.Event()

    class BlockingStream(FakeStream):
        def start(self):
            start_entered.set()
            if not allow_start.wait(2.0):
                raise TimeoutError("test did not release stream start")
            super().start()

    class BlockingSoundDevice(FakeSoundDevice):
        def RawOutputStream(self, **kwargs):
            stream = BlockingStream(**kwargs)
            self.streams.append(stream)
            return stream

    sounddevice = BlockingSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    note_results = []

    note_thread = threading.Thread(
        target=lambda: note_results.append(player.note_on(60))
    )
    note_thread.start()
    assert start_entered.wait(1.0)

    def close_player():
        close_started.set()
        player.close()
        close_finished.set()

    close_thread = threading.Thread(target=close_player)
    close_thread.start()
    assert close_started.wait(1.0)
    assert not close_finished.wait(0.05)

    allow_start.set()
    note_thread.join(2.0)
    close_thread.join(2.0)

    assert not note_thread.is_alive()
    assert not close_thread.is_alive()
    assert note_results == [True]
    assert sounddevice.streams[0].closed
    assert player._stream is None
    assert player._voices == {}
    assert player._voice_refs == {}


def test_audio_player_can_reopen_stream_after_close():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    assert player.note_on(60) is True
    first = sounddevice.streams[0]
    player.close()

    assert first.closed
    assert player.note_on(64) is True
    assert len(sounddevice.streams) == 2
    assert sounddevice.streams[1].started
    assert player._voices.keys() == {64}

    player.close()


def test_audio_player_cleans_up_candidate_when_stream_start_fails():
    class StartFailureStream(FakeStream):
        def start(self):
            raise OSError("simulated stream start failure")

    class StartFailureSoundDevice(FakeSoundDevice):
        def RawOutputStream(self, **kwargs):
            stream = StartFailureStream(**kwargs)
            self.streams.append(stream)
            return stream

    sounddevice = StartFailureSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    assert player.note_on(60) is False
    assert player.ok is False
    assert player._stream is None
    assert sounddevice.streams[0].stopped
    assert sounddevice.streams[0].closed
    assert player._voices == {}
    assert player._voice_refs == {}


def test_audio_player_rejects_invalid_midi_note_numbers_and_velocity():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    for note in (-1, 128, float("nan"), "not-a-note"):
        assert player.note_on(note) is False
    for velocity in (0, -1, float("inf"), float("nan"), "invalid"):
        assert player.note_on(60, velocity=velocity) is False

    assert sounddevice.streams == []
    assert player._voices == {}
    assert player._voice_refs == {}


def test_audio_player_normalizes_non_finite_volume_values():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(
        volume=float("nan"),
        sounddevice_module=sounddevice,
    )

    assert player.volume == 0.7

    player.set_volume(float("inf"))
    assert player.volume == 0.7

    player.set_volume(-0.2)
    assert player.volume == 0.0

    player.set_volume(1.4)
    assert player.volume == 1.0


def test_audio_player_retains_stream_handle_when_close_fails_and_retries():
    class CloseFailsOnceStream(FakeStream):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise OSError("simulated device close failure")
            self.closed = True

    class CloseFailsOnceSoundDevice(FakeSoundDevice):
        def RawOutputStream(self, **kwargs):
            stream = CloseFailsOnceStream(**kwargs)
            self.streams.append(stream)
            return stream

    sounddevice = CloseFailsOnceSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    assert player.note_on(60) is True
    stream = sounddevice.streams[0]

    assert player.close() is False
    assert player._stream is stream
    assert player._stream_close_pending is True
    assert player.note_on(64) is False
    assert player._voices == {}
    assert player._voice_refs == {}

    assert player.close() is True
    assert stream.close_calls == 2
    assert stream.closed
    assert player._stream is None
    assert player._stream_close_pending is False


def test_audio_player_close_is_idempotent_after_success():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    assert player.note_on(60) is True
    stream = sounddevice.streams[0]

    assert player.close() is True
    assert player.close() is True
    assert stream.closed
    assert player._stream is None
    assert stream.closed


def test_audio_player_retains_failed_start_candidate_when_cleanup_close_fails():
    class StartAndCloseFailsOnceStream(FakeStream):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.close_calls = 0

        def start(self):
            raise OSError("simulated stream start failure")

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise OSError("simulated cleanup close failure")
            self.closed = True

    class BrokenStartupSoundDevice(FakeSoundDevice):
        def RawOutputStream(self, **kwargs):
            stream = StartAndCloseFailsOnceStream(**kwargs)
            self.streams.append(stream)
            return stream

    sounddevice = BrokenStartupSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)

    assert player.note_on(60) is False
    stream = sounddevice.streams[0]
    assert player.ok is False
    assert player._stream is stream
    assert player._stream_close_pending is True
    assert player.note_on(62) is False

    assert player.close() is True
    assert stream.close_calls == 2
    assert stream.closed
    assert player._stream is None
    assert player._stream_close_pending is False


def test_audio_note_release_reports_success_and_preserves_failed_active_route():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    assert player.note_on(60) is True

    player.ok = False
    assert player.note_off(60) is False
    assert player._voice_refs == {60: 1}
    assert player._voices[60]["release_frame"] is None
    assert player.all_notes_off() is False
    assert player._voice_refs == {60: 1}
    assert player._voices[60]["release_frame"] is None

    player.ok = True
    assert player.note_off(60) is True
    assert player._voice_refs == {}
    assert player._voices[60]["release_frame"] == player._frame


def test_audio_note_off_is_idempotent_after_a_voice_is_already_releasing():
    sounddevice = FakeSoundDevice()
    player = AudioNotePlayer(sounddevice_module=sounddevice)
    assert player.note_on(60) is True
    assert player.note_off(60) is True

    assert player.note_off(60) is True
    assert player._voice_refs == {}
    assert player._voices[60]["release_frame"] == player._frame


def test_audio_all_notes_off_returns_true_when_no_voices_are_active():
    player = AudioNotePlayer(sounddevice_module=FakeSoundDevice())
    player.ok = False

    assert player.all_notes_off() is True


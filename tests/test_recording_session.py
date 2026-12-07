from astrakeys_core.recording_session import RecordingSession


class FakeClock:
    def __init__(self, value=0.0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def test_recording_session_captures_monotonic_press_and_release_edges():
    clock = FakeClock(100.0)
    session = RecordingSession(clock=clock)

    assert session.start("Moonlight")
    assert session.is_recording
    assert session.song_name == "Moonlight"
    assert session.start_time == 100.0

    clock.advance(0.1256)
    assert session.append("q", "press")
    clock.advance(0.2496)
    assert session.append("q", "release", ctrl=True)

    assert session.events == [
        {"time": 0.126, "key": "q", "action": "press", "ctrl": False},
        {"time": 0.375, "key": "q", "action": "release", "ctrl": True},
    ]


def test_recording_session_rejects_invalid_edges_and_inactive_writes():
    session = RecordingSession(clock=FakeClock())

    assert not session.append("q", "press")
    assert session.start("")
    assert session.stop() is not None
    assert session.start("Song")
    assert not session.append("", "press")
    assert not session.append("q", "repeat")
    assert not session.append(None, "press")


def test_recording_session_does_not_replace_an_active_capture():
    clock = FakeClock()
    session = RecordingSession(clock=clock)

    assert session.start("First")
    assert session.append("a", "press")
    clock.advance(0.5)

    assert not session.start("Second")
    assert session.song_name == "First"
    assert session.events == [
        {"time": 0.0, "key": "a", "action": "press", "ctrl": False}
    ]


def test_stop_returns_snapshot_and_resets_capture_state():
    clock = FakeClock(10.0)
    session = RecordingSession(clock=clock)
    assert session.start("Song")
    session.append("a", "press")
    clock.advance(1.25)
    session.append("a", "release")

    capture = session.stop()

    assert capture is not None
    assert capture.song_name == "Song"
    assert capture.end_time == 1.25
    assert len(capture.events) == 2
    assert not session.is_recording
    assert session.events == []
    assert session.start_time is None
    assert session.song_name == "Song"
    assert session.stop() is None


def test_capture_snapshot_isolated_from_future_session_mutation():
    clock = FakeClock()
    session = RecordingSession(clock=clock)
    session.start("Song")
    session.append("a", "press")
    snapshot = session.stop()

    assert snapshot is not None
    session.start("Next")
    session.append("b", "press")

    assert snapshot.events == [
        {"time": 0.0, "key": "a", "action": "press", "ctrl": False}
    ]
    assert session.events == [
        {"time": 0.0, "key": "b", "action": "press", "ctrl": False}
    ]



def test_recording_session_rejects_non_finite_clock_values():
    clock = FakeClock(float("nan"))
    session = RecordingSession(clock=clock)

    assert not session.start("Invalid clock")
    assert not session.is_recording

    clock.value = 10.0
    assert session.start("Song")
    clock.value = float("inf")
    assert not session.append("q", "press")
    capture = session.stop()

    assert capture is not None
    assert capture.events == []
    assert capture.end_time == 0.0


def test_recording_session_rejects_invalid_keys_and_unhashable_actions():
    session = RecordingSession(clock=FakeClock())
    assert session.start("Song")

    assert not session.append("💥", "press")
    assert not session.append("q" * 65, "press")
    assert not session.append("q", ["press"])
    assert not session.append("q", {"press"})
    assert session.events == []


def test_recording_session_stops_accepting_events_at_its_capacity():
    clock = FakeClock()
    session = RecordingSession(clock=clock)
    session.MAX_EVENTS = 2
    assert session.start("Song")

    assert session.append("q", "press")
    assert session.append("q", "release")
    assert not session.append("w", "press")
    assert session.limit_reached
    assert len(session.events) == 2


def test_recording_session_bounds_capture_duration_to_one_day():
    clock = FakeClock()
    session = RecordingSession(clock=clock)
    assert session.start("Long session")
    clock.advance(session.MAX_DURATION_SECONDS + 1)

    assert not session.append("q", "press")
    capture = session.stop()

    assert capture is not None
    assert capture.end_time == session.MAX_DURATION_SECONDS


def test_stop_duration_never_precedes_the_last_captured_event():
    clock = FakeClock(10.0)
    session = RecordingSession(clock=clock)
    assert session.start("Song")

    clock.advance(1.25)
    assert session.append("q", "press")
    clock.value = 10.5

    capture = session.stop()

    assert capture is not None
    assert capture.events[0]["time"] == 1.25
    assert capture.end_time == 1.25


def test_duration_limit_sets_the_capture_limit_flag():
    clock = FakeClock()
    session = RecordingSession(clock=clock)
    assert session.start("Song")
    clock.advance(session.MAX_DURATION_SECONDS + 1)

    assert not session.append("q", "press")
    assert session.limit_reached


def test_elapsed_time_never_goes_negative_when_clock_moves_backwards():
    clock = FakeClock(5.0)
    session = RecordingSession(clock=clock)
    session.start("Song")
    clock.value = 4.0

    assert session.append("a", "press")
    capture = session.stop()

    assert capture is not None
    assert capture.events[0]["time"] == 0.0
    assert capture.end_time == 0.0

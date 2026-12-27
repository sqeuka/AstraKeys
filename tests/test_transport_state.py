from types import SimpleNamespace

from astrakeys_app.transport_state import PlaybackTransportState


def test_transport_state_accumulates_and_atomically_consumes_skip_requests():
    state = PlaybackTransportState()

    assert state.request_skip(25) == 25
    assert state.request_skip(25) == 50
    assert state.request_skip(-25) == 25
    assert state.consume_skip() == 25
    assert state.consume_skip() == 0


def test_transport_state_consumes_restart_once():
    state = PlaybackTransportState()

    state.request_restart()

    assert state.consume_restart() is True
    assert state.consume_restart() is False


def test_legacy_bot_transport_properties_are_views_of_shared_state():
    from AstraKeys import RobloxPianoBot

    state = PlaybackTransportState()
    host = SimpleNamespace(_transport_state=state)
    values = {
        "playing": True,
        "restart": True,
        "skip_notes": 75,
        "note_index": 12,
        "freeze_note": True,
        "frozen_note_index": 9,
        "progress": 63,
    }

    for name, value in values.items():
        descriptor = RobloxPianoBot.__dict__[name]
        descriptor.__set__(host, value)
        assert descriptor.__get__(host, RobloxPianoBot) == value
        assert getattr(state, name) == value


def test_bot_serializes_play_and_stop_commands_from_separate_threads():
    from threading import Event, RLock, Thread

    import AstraKeys

    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._transport_command_lock = RLock()

    play_entered = Event()
    allow_play_to_finish = Event()
    stop_started = Event()
    stop_finished = Event()
    commands = []

    def blocking_play():
        commands.append("play-start")
        play_entered.set()
        assert allow_play_to_finish.wait(2.0)
        commands.append("play-end")

    def stop_action():
        commands.append("stop")
        stop_finished.set()

    bot._toggle_play_locked = blocking_play
    bot._stop_transport_locked = stop_action

    play_thread = Thread(target=bot.toggle_play)
    play_thread.start()
    assert play_entered.wait(1.0)

    def invoke_stop():
        stop_started.set()
        bot.stop_transport()

    stop_thread = Thread(target=invoke_stop)
    stop_thread.start()
    assert stop_started.wait(1.0)
    assert not stop_finished.wait(0.05)
    assert commands == ["play-start"]

    allow_play_to_finish.set()
    play_thread.join(2.0)
    stop_thread.join(2.0)

    assert not play_thread.is_alive()
    assert not stop_thread.is_alive()
    assert commands == ["play-start", "play-end", "stop"]


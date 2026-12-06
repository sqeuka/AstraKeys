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

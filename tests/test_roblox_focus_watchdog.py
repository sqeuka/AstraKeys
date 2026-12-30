from __future__ import annotations

from types import SimpleNamespace
from threading import Event


def test_pedal_watchdog_stops_playback_when_roblox_loses_focus():
    from AstraKeys import RobloxPianoBot

    stop_event = Event()
    calls = []

    def stop_transport():
        calls.append("stop")
        stop_event.set()

    host = SimpleNamespace(
        key_state_backend=SimpleNamespace(available=True),
        playing=True,
        is_playback=False,
        pedal_keys={"-"},
        keyboard=SimpleNamespace(is_target_focused=lambda: False),
        stop_transport=stop_transport,
    )

    RobloxPianoBot._pedal_watchdog(host, stop_event)

    assert calls == ["stop"]
    assert stop_event.is_set()

"""Regression tests for preventing physical pedal keys leaking into Roblox."""


from types import SimpleNamespace

from astrakeys_app.keyboard_input import KeyboardInputRouter


class FakeBackend:
    key = SimpleNamespace(shift="shift", ctrl_l="ctrl_l")


def make_router(*, pedals=("-",), hotkeys=None, should_suppress=None):
    pedal_edges = []
    note_events = []
    router = KeyboardInputRouter(
        backend=FakeBackend(),
        get_hotkeys=lambda: hotkeys or {},
        get_pedal_keys=lambda: pedals,
        on_hotkey=lambda _action: None,
        on_pedal_state=pedal_edges.append,
        on_note_event=lambda *event: note_events.append(event),
        should_suppress_pedal=should_suppress,
        platform_name="Windows",
    )
    return router, pedal_edges, note_events


def test_physical_pedal_key_is_suppressed_and_translated_to_two_pedal_edges():
    router, pedal_edges, note_events = make_router()

    assert router.win32_event_filter(
        0x0100, SimpleNamespace(vkCode=0xBD, flags=0)
    ) is True
    assert router.win32_event_filter(
        0x0101, SimpleNamespace(vkCode=0xBD, flags=0x80)
    ) is True

    assert pedal_edges == [True, False]
    assert note_events == []


def test_filtered_pedal_keyup_keeps_the_original_keydown_character():
    router, pedal_edges, _note_events = make_router(pedals={"!"})

    router._pressed.add("shift")
    assert router.win32_event_filter(
        0x0100, SimpleNamespace(vkCode=0x31, flags=0)
    ) is True
    # Shift can be released before the physical number key is released.
    router._pressed.discard("shift")
    assert router.win32_event_filter(
        0x0101, SimpleNamespace(vkCode=0x31, flags=0x80)
    ) is True

    assert pedal_edges == [True, False]


def test_injected_playback_keys_are_never_suppressed_as_pedal_input():
    router, pedal_edges, _note_events = make_router()

    assert router.win32_event_filter(
        0x0100, SimpleNamespace(vkCode=0xBD, flags=0x10)
    ) is False
    assert router.win32_event_filter(
        0x0100, SimpleNamespace(vkCode=0xBD, flags=0x02)
    ) is False
    assert pedal_edges == []


def test_non_pedal_physical_keys_remain_available_for_manual_playing():
    router, pedal_edges, _note_events = make_router()

    assert router.win32_event_filter(
        0x0100, SimpleNamespace(vkCode=0x51, flags=0)
    ) is False
    assert pedal_edges == []


def test_pedal_key_is_not_suppressed_outside_playback_when_roblox_is_not_focused():
    router, pedal_edges, _note_events = make_router(
        should_suppress=lambda: False
    )

    assert router.win32_event_filter(
        0x0100, SimpleNamespace(vkCode=0xBD, flags=0)
    ) is False
    assert pedal_edges == []


def test_configured_pedal_symbols_map_to_their_physical_windows_keys():
    mapping = KeyboardInputRouter._windows_virtual_key_for_character

    assert mapping("-") == 0xBD
    assert mapping("=") == 0xBB
    assert mapping("[") == 0xDB
    assert mapping("]") == 0xDD
    assert mapping("!") == 0x31
    assert mapping("_") == 0xBD

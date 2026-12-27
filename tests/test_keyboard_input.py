"""Regression tests for layout-independent global keyboard input."""

from astrakeys_core.notes import normalize_keyboard_char


def test_windows_vk_maps_russian_letter_to_physical_qwerty_key():
    assert normalize_keyboard_char("й", 0x51, windows=True) == "q"
    assert normalize_keyboard_char("ц", 0x57, windows=True) == "w"
    assert normalize_keyboard_char("ф", 0x41, windows=True) == "a"


def test_windows_vk_preserves_shifted_letter_for_black_keys():
    assert normalize_keyboard_char("Й", 0x51, shift_pressed=True, windows=True) == "Q"


def test_windows_vk_maps_shifted_digits_to_qwerty_symbols():
    assert normalize_keyboard_char("!", 0x31, shift_pressed=True, windows=True) == "!"
    assert normalize_keyboard_char("@", 0x32, shift_pressed=True, windows=True) == "@"
    assert normalize_keyboard_char(")", 0x30, shift_pressed=True, windows=True) == ")"


def test_windows_vk_maps_punctuation_including_shifted_variants():
    assert normalize_keyboard_char("ж", 0xBA, windows=True) == ";"
    assert normalize_keyboard_char("Ж", 0xBA, shift_pressed=True, windows=True) == ":"
    assert normalize_keyboard_char("х", 0xDB, windows=True) == "["
    assert normalize_keyboard_char("Х", 0xDB, shift_pressed=True, windows=True) == "{"


def test_non_windows_fallback_keeps_listener_character():
    assert normalize_keyboard_char("й", 0x51, windows=False) == "й"
    assert normalize_keyboard_char(None, None, windows=False) is None


def test_windows_unknown_vk_falls_back_to_listener_character():
    assert normalize_keyboard_char("ё", 0xFF, windows=True) == "ё"
    assert normalize_keyboard_char(None, 0xFF, windows=True) is None

def test_windows_vk_preserves_caps_lock_case_for_black_keys():
    assert normalize_keyboard_char("Й", 0x51, shift_pressed=False, windows=True) == "Q"
    assert normalize_keyboard_char("й", 0x51, shift_pressed=True, windows=True) == "q"

def test_key_release_uses_the_character_captured_when_shifted_key_was_pressed():
    from astrakeys_core.notes import KeyboardKeyState

    held = KeyboardKeyState()
    held.press(("vk", 0x31), "!", "!")
    # Shift is released before the physical 1 key. Key-up's newly normalized
    # value would now be "1", but the original press was the black key "!".
    assert held.release(("vk", 0x31)) == ("!", "!")
    assert held.release(("vk", 0x31)) is None


def test_rust_windows_vk_mapping_matches_python_fallback(monkeypatch):
    from astrakeys_core import native_playback

    if native_playback._NATIVE_LIBRARY is None:
        import pytest
        pytest.skip("Rust playback library is not built in this environment")

    fixtures = [
        ("й", 0x51, False, "q"),
        ("Й", 0x51, False, "Q"),
        ("й", 0x51, True, "q"),
        ("ц", 0x57, False, "w"),
        ("!", 0x31, True, "!"),
        ("ж", 0xBA, False, ";"),
        ("Ж", 0xBA, True, ":"),
        ("х", 0xDB, False, "["),
        ("Х", 0xDB, True, "{"),
        ("ё", 0xFF, False, "ё"),
    ]
    native_results = [
        normalize_keyboard_char(char, vk, shift_pressed=shift, windows=True)
        for char, vk, shift, _expected in fixtures
    ]

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    python_results = [
        normalize_keyboard_char(char, vk, shift_pressed=shift, windows=True)
        for char, vk, shift, _expected in fixtures
    ]
    expected = [item[3] for item in fixtures]
    assert native_results == python_results == expected


def test_native_windows_vk_helper_returns_none_when_library_is_missing(monkeypatch):
    from astrakeys_core import native_playback

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    assert native_playback.normalize_windows_virtual_key(0x51) is None


def test_windows_vk_mapping_falls_back_when_native_symbol_is_missing(monkeypatch):
    from astrakeys_core import native_playback

    class OldNativeLibrary:
        pass

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", OldNativeLibrary())
    assert normalize_keyboard_char("й", 0x51, windows=True) == "q"



def test_keyboard_router_ignores_key_repeat_until_release():
    from types import SimpleNamespace

    from astrakeys_app.keyboard_input import KeyboardInputRouter

    events = []
    hotkeys = []
    router = KeyboardInputRouter(
        backend=SimpleNamespace(key=None),
        get_hotkeys=dict,
        get_pedal_keys=lambda: (),
        on_hotkey=hotkeys.append,
        on_pedal_state=lambda state: None,
        on_note_event=lambda key, action, modifiers: events.append((key, action)),
        platform_name="nt",
    )
    key = SimpleNamespace(char="q", vk=0x51)

    router.on_press(key)
    router.on_press(key)  # Simulated repeated WM_KEYDOWN while still held.
    router.on_release(key)
    router.on_press(key)

    assert events == [("q", "press"), ("q", "release"), ("q", "press")]
    assert hotkeys == []


def test_keyboard_router_does_not_repeat_f2_hotkey_while_key_is_held():
    from types import SimpleNamespace

    from astrakeys_app.keyboard_input import KeyboardInputRouter

    hotkeys = []
    router = KeyboardInputRouter(
        backend=SimpleNamespace(key=None),
        get_hotkeys=lambda: {"restart": "f2"},
        get_pedal_keys=lambda: (),
        on_hotkey=hotkeys.append,
        on_pedal_state=lambda state: None,
        on_note_event=lambda *args: None,
        platform_name="nt",
    )
    f2 = SimpleNamespace(name="f2", char=None, vk=0x71)

    router.on_press(f2)
    router.on_press(f2)
    router.on_press(f2)
    router.on_release(f2)

    assert hotkeys == ["restart"]

def test_keyboard_router_keeps_modifier_active_until_both_sides_are_released():
    from types import SimpleNamespace

    from astrakeys_app.keyboard_input import KeyboardInputRouter

    shift_left = SimpleNamespace(name="shift_l")
    shift_right = SimpleNamespace(name="shift_r")
    ctrl_left = SimpleNamespace(name="ctrl_l")
    ctrl_right = SimpleNamespace(name="ctrl_r")
    keys = SimpleNamespace(
        shift_l=shift_left,
        shift_r=shift_right,
        ctrl_l=ctrl_left,
        ctrl_r=ctrl_right,
    )
    note_events = []
    router = KeyboardInputRouter(
        backend=SimpleNamespace(key=keys),
        get_hotkeys=dict,
        get_pedal_keys=lambda: (),
        on_hotkey=lambda _action: None,
        on_pedal_state=lambda _state: None,
        on_note_event=lambda key, action, modifiers: note_events.append(
            (key, action, modifiers)
        ),
        platform_name="nt",
    )

    router.on_press(shift_left)
    router.on_press(shift_right)
    router.on_release(shift_left)
    assert router._active_modifiers() == frozenset({"shift"})

    # The still-held right Shift must be attached to a subsequent piano note.
    router.on_press(SimpleNamespace(char="J", vk=0x4A))
    assert note_events == [("J", "press", frozenset({"shift"}))]

    router.on_release(SimpleNamespace(char="J", vk=0x4A))
    router.on_release(shift_right)
    assert router._active_modifiers() == frozenset()

    # The same independent-side tracking applies to Ctrl.
    router.on_press(ctrl_left)
    router.on_press(ctrl_right)
    router.on_release(ctrl_left)
    assert router._active_modifiers() == frozenset({"ctrl"})
    router.on_release(ctrl_right)
    assert router._active_modifiers() == frozenset()


def test_keyboard_router_ignores_key_up_without_matching_key_down():
    from types import SimpleNamespace

    from astrakeys_app.keyboard_input import KeyboardInputRouter

    events = []
    router = KeyboardInputRouter(
        backend=SimpleNamespace(key=None),
        get_hotkeys=dict,
        get_pedal_keys=lambda: (),
        on_hotkey=lambda _action: None,
        on_pedal_state=lambda _state: None,
        on_note_event=lambda key, action, modifiers: events.append((key, action)),
        platform_name="nt",
    )
    key = SimpleNamespace(char="q", vk=0x51)

    router.on_release(key)
    router.on_press(key)
    router.on_release(key)
    router.on_release(key)

    assert events == [("q", "press"), ("q", "release")]


def test_keyboard_router_does_not_emit_orphan_pedal_release():
    from types import SimpleNamespace

    from astrakeys_app.keyboard_input import KeyboardInputRouter

    pedal_edges = []
    router = KeyboardInputRouter(
        backend=SimpleNamespace(key=None),
        get_hotkeys=dict,
        get_pedal_keys=lambda: {"-"},
        on_hotkey=lambda _action: None,
        on_pedal_state=pedal_edges.append,
        on_note_event=lambda *_args: None,
        platform_name="nt",
    )
    pedal_key = SimpleNamespace(char="-", vk=0xBD)

    router.on_release(pedal_key)
    router.on_press(pedal_key)
    router.on_release(pedal_key)
    router.on_release(pedal_key)

    assert pedal_edges == [True, False]


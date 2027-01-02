from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

from astrakeys_app.keyboard_input import KeyboardInputRouter


class FakeKeyboardBackend:
    def __init__(self):
        self.key = SimpleNamespace(
            ctrl_l=object(),
            ctrl_r=object(),
            alt_l=object(),
            alt_r=object(),
            shift_l=object(),
            shift_r=object(),
        )
        self.on_press = None
        self.on_release = None

    @property
    def listener_available(self):
        return True

    def listen(self, *, on_press, on_release):
        self.on_press = on_press
        self.on_release = on_release
        return True


def make_router(*, hotkeys=None, pedal_keys=(), platform_name="posix"):
    backend = FakeKeyboardBackend()
    actions = []
    pedals = []
    notes = []
    router = KeyboardInputRouter(
        backend=backend,
        get_hotkeys=lambda: hotkeys or {},
        get_pedal_keys=lambda: pedal_keys,
        on_hotkey=actions.append,
        on_pedal_state=pedals.append,
        on_note_event=lambda key, action, modifiers: notes.append(
            (key, action, modifiers)
        ),
        platform_name=platform_name,
    )
    assert router.run() is True
    return backend, actions, pedals, notes


def key_event(char=None, name=None, vk=None):
    return SimpleNamespace(char=char, name=name, vk=vk)



def test_keyboard_auto_repeat_does_not_repeat_hotkeys_or_note_presses():
    backend, actions, pedals, notes = make_router(
        hotkeys={"toggle_play": "f1"}
    )

    backend.on_press(key_event(name="f1", vk=0x70))
    backend.on_press(key_event(name="f1", vk=0x70))
    backend.on_press(key_event(name="f1", vk=0x70))
    assert actions == ["toggle_play"]

    backend.on_release(key_event(name="f1", vk=0x70))
    backend.on_press(key_event(char="q", vk=0x51))
    backend.on_press(key_event(char="q", vk=0x51))
    backend.on_press(key_event(char="q", vk=0x51))
    assert notes == [("q", "press", frozenset())]

    backend.on_release(key_event(char="q", vk=0x51))
    assert notes == [
        ("q", "press", frozenset()),
        ("q", "release", frozenset()),
    ]
    assert pedals == []


def test_router_matches_hotkeys_with_exact_modifier_state():
    backend, actions, pedals, notes = make_router(
        hotkeys={"toggle_play": "ctrl+f1", "pause_playback": "f1"}
    )

    backend.on_press(backend.key.ctrl_l)
    backend.on_press(key_event(name="f1"))
    backend.on_release(key_event(name="f1"))
    backend.on_release(backend.key.ctrl_l)

    backend.on_press(key_event(name="f1"))
    backend.on_release(key_event(name="f1"))

    backend.on_press(backend.key.alt_l)
    backend.on_press(key_event(name="f1"))
    backend.on_release(key_event(name="f1"))
    backend.on_release(backend.key.alt_l)

    assert actions == ["toggle_play", "pause_playback"]
    assert pedals == []
    assert notes == []



def test_hotkey_release_does_not_leak_into_manual_note_recording():
    backend, actions, pedals, notes = make_router(
        hotkeys={"record": "ctrl+q"}
    )

    backend.on_press(backend.key.ctrl_l)
    backend.on_press(key_event(char="q"))
    backend.on_release(key_event(char="q"))
    backend.on_release(backend.key.ctrl_l)

    assert actions == ["record"]
    assert pedals == []
    assert notes == []


def test_router_dispatches_manual_notes_and_pedal_edges():
    backend, actions, pedals, notes = make_router(pedal_keys={"-"})

    backend.on_press(key_event(char="q"))
    backend.on_release(key_event(char="q"))
    backend.on_press(key_event(char="-"))
    backend.on_release(key_event(char="-"))

    assert actions == []
    assert pedals == [True, False]
    assert notes == [
        ("q", "press", frozenset()),
        ("q", "release", frozenset()),
    ]


def test_router_pairs_shifted_physical_key_release_after_shift_is_released():
    backend, actions, pedals, notes = make_router(platform_name="nt")
    physical_one = key_event(char="!", vk=0x31)

    backend.on_press(backend.key.shift_l)
    backend.on_press(physical_one)
    backend.on_release(backend.key.shift_l)
    backend.on_release(key_event(char="1", vk=0x31))

    assert actions == []
    assert pedals == []
    assert notes == [
        ("!", "press", frozenset({"shift"})),
        ("!", "release", frozenset({"shift"})),
    ]


def test_keyboard_router_import_does_not_load_qt_or_main_module():
    script = (
        "import sys; "
        "import astrakeys_app.keyboard_input; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert not any(name == 'PyQt6' or name.startswith('PyQt6.') "
        "for name in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", script], check=True)


def test_router_dispatches_f2_restart_hotkey_without_leaking_a_note():
    backend, actions, pedals, notes = make_router(
        hotkeys={"restart": "f2"}
    )

    backend.on_press(key_event(name="f2"))
    backend.on_release(key_event(name="f2"))

    assert actions == ["restart"]
    assert pedals == []
    assert notes == []


def test_router_recognizes_f2_from_key_string_when_name_is_missing():
    class SpecialKey:
        char = None
        name = None
        vk = None

        def __str__(self):
            return "Key.f2"

    backend, actions, pedals, notes = make_router(
        hotkeys={"restart": "f2"}
    )
    key = SpecialKey()
    backend.on_press(key)
    backend.on_release(key)

    assert actions == ["restart"]
    assert pedals == []
    assert notes == []


def test_router_captures_ctrl_and_shift_for_trainer_notes():
    backend, _actions, _pedals, notes = make_router()

    backend.on_press(backend.key.ctrl_l)
    backend.on_press(key_event(char="s"))
    backend.on_release(key_event(char="s"))
    backend.on_release(backend.key.ctrl_l)

    backend.on_press(backend.key.shift_l)
    backend.on_press(key_event(char="J"))
    backend.on_release(key_event(char="J"))
    backend.on_release(backend.key.shift_l)

    assert notes == [
        ("s", "press", frozenset({"ctrl"})),
        ("s", "release", frozenset({"ctrl"})),
        ("J", "press", frozenset({"shift"})),
        ("J", "release", frozenset({"shift"})),
    ]



def test_router_connects_selective_suppression_only_for_capable_windows_backend():
    class SelectiveKeyboardBackend(FakeKeyboardBackend):
        supports_selective_suppression = True

        def listen(self, *, on_press, on_release, win32_event_filter=None):
            self.on_press = on_press
            self.on_release = on_release
            self.win32_event_filter = win32_event_filter
            return True

    backend = SelectiveKeyboardBackend()
    router = KeyboardInputRouter(
        backend=backend,
        get_hotkeys=dict,
        get_pedal_keys=lambda: {"-"},
        on_hotkey=lambda _action: None,
        on_pedal_state=lambda _down: None,
        on_note_event=lambda *_event: None,
        platform_name="Windows",
    )

    assert router.run() is True
    assert backend.win32_event_filter == router.win32_event_filter


def test_router_does_not_pass_windows_suppression_filter_on_other_platforms():
    backend = FakeKeyboardBackend()
    router = KeyboardInputRouter(
        backend=backend,
        get_hotkeys=dict,
        get_pedal_keys=lambda: {"-"},
        on_hotkey=lambda _action: None,
        on_pedal_state=lambda _down: None,
        on_note_event=lambda *_event: None,
        platform_name="Linux",
    )

    assert router.run() is True
    assert not hasattr(backend, "win32_event_filter")


def test_releasing_left_shift_keeps_right_shift_active_for_note_capture():
    backend, actions, pedals, notes = make_router()

    backend.on_press(backend.key.shift_l)
    backend.on_press(backend.key.shift_r)
    backend.on_release(backend.key.shift_l)
    backend.on_press(key_event(char="J", vk=0x4A))
    backend.on_release(key_event(char="J", vk=0x4A))
    backend.on_release(backend.key.shift_r)

    assert actions == []
    assert pedals == []
    assert notes == [
        ("J", "press", frozenset({"shift"})),
        ("J", "release", frozenset({"shift"})),
    ]


def test_releasing_left_ctrl_keeps_right_ctrl_active_for_hotkeys():
    backend, actions, pedals, notes = make_router(
        hotkeys={"record": "ctrl+q"}
    )

    backend.on_press(backend.key.ctrl_l)
    backend.on_press(backend.key.ctrl_r)
    backend.on_release(backend.key.ctrl_l)
    backend.on_press(key_event(char="q", vk=0x51))
    backend.on_release(key_event(char="q", vk=0x51))
    backend.on_release(backend.key.ctrl_r)

    assert actions == ["record"]
    assert pedals == []
    assert notes == []



def test_router_matches_hotkeys_with_whitespace_and_repeated_separators():
    backend, actions, pedals, notes = make_router(
        hotkeys={"toggle_play": " Ctrl + + F1 "}
    )

    backend.on_press(backend.key.ctrl_l)
    backend.on_press(key_event(name="f1"))
    backend.on_release(key_event(name="f1"))
    backend.on_release(backend.key.ctrl_l)

    assert actions == ["toggle_play"]
    assert pedals == []
    assert notes == []

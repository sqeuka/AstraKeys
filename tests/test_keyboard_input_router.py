from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

from astrakeys_app.keyboard_input import KeyboardInputRouter


class FakeKeyboardBackend:
    def __init__(self):
        self.key = SimpleNamespace(
            ctrl_l=SimpleNamespace(name="ctrl_l"),
            ctrl_r=SimpleNamespace(name="ctrl_r"),
            alt_l=SimpleNamespace(name="alt_l"),
            alt_r=SimpleNamespace(name="alt_r"),
            shift_l=SimpleNamespace(name="shift_l"),
            shift_r=SimpleNamespace(name="shift_r"),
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
        on_note_event=lambda key, action: notes.append((key, action)),
        platform_name=platform_name,
    )
    assert router.run() is True
    return backend, actions, pedals, notes


def key_event(char=None, name=None, vk=None):
    return SimpleNamespace(char=char, name=name, vk=vk)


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



def test_router_ignores_os_autorepeat_until_the_physical_key_is_released():
    backend, actions, pedals, notes = make_router(
        hotkeys={"record": "ctrl+q"}
    )

    backend.on_press(key_event(char="q"))
    backend.on_press(key_event(char="q"))
    backend.on_release(key_event(char="q"))

    backend.on_press(backend.key.ctrl_l)
    backend.on_press(key_event(char="q"))
    backend.on_press(key_event(char="q"))
    backend.on_release(key_event(char="q"))
    backend.on_release(backend.key.ctrl_l)

    assert actions == ["record"]
    assert pedals == []
    assert notes == [("q", "press"), ("q", "release")]


def test_zero_virtual_key_codes_fall_back_to_character_identity():
    backend, actions, pedals, notes = make_router()

    backend.on_press(key_event(char="q", vk=0))
    backend.on_press(key_event(char="w", vk=0))
    backend.on_release(key_event(char="q", vk=0))
    backend.on_release(key_event(char="w", vk=0))

    assert actions == []
    assert pedals == []
    assert notes == [
        ("q", "press"),
        ("w", "press"),
        ("q", "release"),
        ("w", "release"),
    ]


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


def test_left_and_right_modifier_keys_keep_the_combo_active_until_both_release():
    backend, actions, pedals, notes = make_router(
        hotkeys={"record": "ctrl+q"}
    )

    backend.on_press(backend.key.ctrl_l)
    backend.on_press(backend.key.ctrl_r)
    backend.on_release(backend.key.ctrl_l)
    backend.on_press(key_event(char="q"))
    backend.on_release(key_event(char="q"))
    backend.on_release(backend.key.ctrl_r)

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
    assert notes == [("q", "press"), ("q", "release")]


def test_router_pairs_shifted_physical_key_release_after_shift_is_released():
    backend, actions, pedals, notes = make_router(platform_name="nt")
    physical_one = key_event(char="!", vk=0x31)

    backend.on_press(backend.key.shift_l)
    backend.on_press(physical_one)
    backend.on_release(backend.key.shift_l)
    backend.on_release(key_event(char="1", vk=0x31))

    assert actions == []
    assert pedals == []
    assert notes == [("!", "press"), ("!", "release")]


def test_keyboard_router_import_does_not_load_qt_or_main_module():
    script = (
        "import sys; "
        "import astrakeys_app.keyboard_input; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert not any(name == 'PyQt6' or name.startswith('PyQt6.') "
        "for name in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", script], check=True)

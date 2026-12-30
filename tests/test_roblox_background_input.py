from __future__ import annotations

from types import SimpleNamespace

import pytest

from astrakeys_platform.roblox_input import (
    RobloxBackgroundKeyboardController,
    RobloxFocusedKeyboardController,
    RobloxInputTargetError,
)


class FakeWindowBackend:
    available = True

    def __init__(self):
        self.handle = 101
        self.minimized = False
        self.title = "Roblox"
        self.messages = []
        self.foreground = 101

    def get_foreground_window(self):
        return self.foreground

    def find_roblox_window(self):
        return self.handle

    def get_window_state(self, handle):
        if handle not in {101, 202}:
            return None
        return SimpleNamespace(
            title=self.title if handle == 101 else "Roblox",
            visible=True,
            minimized=self.minimized if handle == 101 else False,
            bounds=(0, 0, 800, 600),
        )

    def is_window(self, handle):
        return handle in {101, 202}

    def post_message(self, handle, message, wparam, lparam):
        self.messages.append((handle, message, wparam, lparam))
        return True


class FakeUser32:
    @staticmethod
    def MapVirtualKeyW(virtual_key, _map_type):
        return virtual_key & 0xFF


def make_controller(window=None):
    backend = window or FakeWindowBackend()
    controller = RobloxBackgroundKeyboardController(
        backend,
        user32=FakeUser32(),
        platform_name="Windows",
    )
    return controller, backend


def test_background_controller_posts_only_to_roblox_and_pairs_key_edges():
    controller, windows = make_controller()

    controller.press("a")
    controller.release("a")

    assert [message[:3] for message in windows.messages] == [
        (101, controller.WM_KEYDOWN, ord("A")),
        (101, controller.WM_KEYUP, ord("A")),
    ]
    assert windows.messages[0][3] & (1 << 30) == 0
    assert windows.messages[1][3] & (1 << 30)
    assert windows.messages[1][3] & (1 << 31)


def test_release_is_sent_to_the_same_window_that_received_key_down():
    controller, windows = make_controller()

    controller.press("q")
    windows.handle = 202
    controller.release("q")

    assert [message[0] for message in windows.messages] == [101, 101]


def test_modifier_and_navigation_keys_use_expected_virtual_keys():
    controller, windows = make_controller()

    controller.press(SimpleNamespace(name="shift"))
    controller.press(SimpleNamespace(name="ctrl_l"))
    controller.press(SimpleNamespace(name="up"))
    controller.release_all()

    assert [message[2] for message in windows.messages] == [
        0x10, 0x11, 0x26, 0x10, 0x11, 0x26
    ]
    assert windows.messages[2][3] & (1 << 24)
    assert windows.messages[5][3] & (1 << 24)


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("a", ord("A")),
        ("9", ord("9")),
        (";", 0xBA),
        ("=", 0xBB),
        (",", 0xBC),
        ("-", 0xBD),
        (".", 0xBE),
        ("/", 0xBF),
        ("[", 0xDB),
        ("\\", 0xDC),
        ("]", 0xDD),
        ("'", 0xDE),
    ],
)
def test_note_keys_map_to_layout_independent_windows_virtual_keys(key, expected):
    assert RobloxBackgroundKeyboardController._virtual_key(key) == expected


def test_duplicate_key_down_does_not_create_multiple_held_entries():
    controller, windows = make_controller()

    controller.press("c")
    controller.press("c")
    controller.release("c")
    controller.release("c")

    assert [message[1] for message in windows.messages] == [
        controller.WM_KEYDOWN,
        controller.WM_KEYUP,
    ]


def test_missing_or_minimized_roblox_target_blocks_input_without_fallback():
    controller, windows = make_controller()
    windows.handle = None

    with pytest.raises(RobloxInputTargetError, match="not found"):
        controller.press("x")

    assert windows.messages == []

    windows.handle = 101
    windows.minimized = True
    with pytest.raises(RobloxInputTargetError, match="Restore"):
        controller.press("x")

    assert windows.messages == []


def test_target_status_distinguishes_ready_missing_and_minimized():
    controller, windows = make_controller()

    assert controller.target_status == "ready"
    windows.minimized = True
    assert controller.target_status == "minimized"
    windows.minimized = False
    windows.handle = None
    assert controller.target_status == "missing"


def test_release_all_clears_held_state_and_is_safe_for_empty_controller():
    controller, windows = make_controller()

    controller.press("a")
    controller.press("b")
    controller.release_all()
    controller.release_all()

    assert len(windows.messages) == 4
    assert controller._held == {}
    assert [message[1] for message in windows.messages] == [
        controller.WM_KEYDOWN,
        controller.WM_KEYDOWN,
        controller.WM_KEYUP,
        controller.WM_KEYUP,
    ]


def test_controller_never_claims_availability_without_native_window_backend():
    controller = RobloxBackgroundKeyboardController(
        SimpleNamespace(available=False),
        user32=FakeUser32(),
        platform_name="Windows",
    )

    assert controller.available is False
    assert controller.target_status == "unavailable"



def test_recycled_window_handle_is_never_used_for_key_release_to_another_app():
    controller, windows = make_controller()

    controller.press("a")
    windows.title = "Microsoft Word"
    controller.release("a")

    assert len(windows.messages) == 1
    assert windows.messages[0][0:3] == (
        101, controller.WM_KEYDOWN, ord("A")
    )



def test_key_down_is_blocked_when_window_title_is_not_roblox():
    controller, windows = make_controller()
    windows.title = "Microsoft Word"

    with pytest.raises(RobloxInputTargetError, match="Roblox Player"):
        controller.press("a")

    assert windows.messages == []



class FakeForegroundKeyboard:
    def __init__(self):
        self.events = []

    def press(self, key):
        self.events.append(("press", key))

    def release(self, key):
        self.events.append(("release", key))


def test_focused_controller_uses_real_keyboard_input_when_roblox_has_focus():
    windows = FakeWindowBackend()
    keyboard = FakeForegroundKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    controller.press("q")
    controller.release("q")

    assert keyboard.events == [("press", "q"), ("release", "q")]
    assert windows.messages == []
    assert controller._held == {}
    assert controller.supports_background_target is False


def test_focused_controller_refuses_to_send_when_another_app_has_focus():
    windows = FakeWindowBackend()
    windows.foreground = 303
    keyboard = FakeForegroundKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    with pytest.raises(RobloxInputTargetError, match="active foreground"):
        controller.press("q")

    assert keyboard.events == []
    assert windows.messages == []


def test_focused_controller_releases_all_pressed_keys_through_keyboard_backend():
    windows = FakeWindowBackend()
    keyboard = FakeForegroundKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    controller.press("q")
    controller.press("w")
    controller.release_all()

    assert keyboard.events == [
        ("press", "q"),
        ("press", "w"),
        ("release", "q"),
        ("release", "w"),
    ]
    assert controller._held == {}



def test_focused_controller_reports_unfocused_target_without_marking_it_unavailable():
    windows = FakeWindowBackend()
    keyboard = FakeForegroundKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    windows.foreground = 303

    assert controller.target_status == "not_focused"
    assert controller.target_available is True


def test_bound_focused_target_avoids_reenumerating_windows_for_each_note():
    windows = FakeWindowBackend()
    original_find = windows.find_roblox_window
    find_calls = []

    def find_target():
        find_calls.append(True)
        return original_find()

    windows.find_roblox_window = find_target
    keyboard = FakeForegroundKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    assert controller.bind_target(101) is True
    controller.press("q")
    controller.release("q")
    controller.press("w")
    controller.release("w")

    assert find_calls == []
    assert keyboard.events == [
        ("press", "q"),
        ("release", "q"),
        ("press", "w"),
        ("release", "w"),
    ]


def test_bound_focused_target_rejects_non_roblox_window():
    windows = FakeWindowBackend()
    windows.title = "Microsoft Word"
    controller = RobloxFocusedKeyboardController(
        windows, FakeForegroundKeyboard(), platform_name="Windows"
    )

    assert controller.bind_target(101) is False

def test_focused_controller_reports_focus_loss_for_the_bound_window():
    windows = FakeWindowBackend()
    controller = RobloxFocusedKeyboardController(
        windows, FakeForegroundKeyboard(), platform_name="Windows"
    )
    assert controller.bind_target(101) is True
    assert controller.is_target_focused() is True

    windows.foreground = 303
    assert controller.is_target_focused() is False

    windows.title = "Microsoft Word"
    assert controller.is_target_focused() is False


def test_legacy_postmessage_transport_does_not_claim_background_support():
    controller, _windows = make_controller()

    assert controller.supports_background_target is False


def test_targeted_press_error_propagates_to_playback_service():
    from threading import RLock
    from types import SimpleNamespace

    import AstraKeys

    class FailingKeyboard:
        def __init__(self):
            self.events = []

        def press(self, key):
            self.events.append(("press", key))
            if key == "q":
                raise RobloxInputTargetError("Roblox focus was lost")

        def release(self, key):
            self.events.append(("release", key))

    keyboard = FailingKeyboard()
    host = SimpleNamespace(
        _ctrl_active=False,
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_service=SimpleNamespace(available=False),
        midi_port=None,
        keyboard=keyboard,
        keyboard_backend=SimpleNamespace(
            key=SimpleNamespace(shift="shift", ctrl_l="ctrl_l", ctrl="ctrl")
        ),
    )

    with pytest.raises(RobloxInputTargetError, match="focus was lost"):
        AstraKeys.RobloxPianoBot._press_key_direct(host, "q")


def test_targeted_ctrl_failure_releases_modifier_and_does_not_send_unmodified_note():
    from threading import RLock
    from types import SimpleNamespace

    import AstraKeys

    class FailingKeyboard:
        def __init__(self):
            self.events = []

        def press(self, key):
            self.events.append(("press", key))
            if key == "q":
                raise RobloxInputTargetError("Roblox focus was lost")

        def release(self, key):
            self.events.append(("release", key))

    keyboard = FailingKeyboard()
    host = SimpleNamespace(
        _ctrl_active=False,
        _song_state_lock=RLock(),
        _mistake_lock=RLock(),
        _mistake_key_map={},
        _mistake_key_ref_counts={},
        game_mistakes_enabled=False,
        game_mistake_percent=0,
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_service=SimpleNamespace(available=False),
        midi_port=None,
        keyboard=keyboard,
        keyboard_backend=SimpleNamespace(
            key=SimpleNamespace(shift="shift", ctrl_l="ctrl_l", ctrl="ctrl")
        ),
        mode=1,
    )
    host._press_chord = lambda keys: keyboard.press(keys[0])
    host._release_ctrl = lambda: AstraKeys.RobloxPianoBot._release_ctrl(host)

    with pytest.raises(RobloxInputTargetError, match="focus was lost"):
        AstraKeys.RobloxPianoBot._press_chord_groups(
            host, [], ["q"], pedal_bound=False
        )

    assert ("press", "q") in keyboard.events
    assert ("release", "ctrl_l") in keyboard.events
    assert host._ctrl_active is False


def test_targeted_shift_failure_does_not_press_shifted_note():
    from threading import RLock
    from types import SimpleNamespace

    import AstraKeys

    class FailingKeyboard:
        def __init__(self):
            self.events = []

        def press(self, key):
            self.events.append(("press", key))
            if key == "shift":
                raise RobloxInputTargetError("Roblox focus was lost")

        def release(self, key):
            self.events.append(("release", key))

    keyboard = FailingKeyboard()
    host = SimpleNamespace(
        _ctrl_active=False,
        _shift_active=False,
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_service=SimpleNamespace(available=False),
        midi_port=None,
        keyboard=keyboard,
        keyboard_backend=SimpleNamespace(key=SimpleNamespace(shift="shift")),
        _mistake_lock=RLock(),
        _mistake_key_map={},
        _mistake_key_ref_counts={},
        _press_shift=lambda: AstraKeys.RobloxPianoBot._press_shift(host),
        _release_shift=lambda: AstraKeys.RobloxPianoBot._release_shift(host),
    )

    with pytest.raises(RobloxInputTargetError, match="focus was lost"):
        AstraKeys.RobloxPianoBot._press_chord(host, ["!"])

    assert ("press", "shift") in keyboard.events
    assert ("release", "shift") in keyboard.events
    assert ("press", "1") not in keyboard.events
    assert ("release", "1") not in keyboard.events


def test_focused_controller_releases_note_and_fails_if_focus_changes_during_press():
    windows = FakeWindowBackend()

    class FocusChangingKeyboard(FakeForegroundKeyboard):
        def press(self, key):
            super().press(key)
            windows.foreground = 303

    keyboard = FocusChangingKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    with pytest.raises(RobloxInputTargetError, match="during key dispatch"):
        controller.press("q")

    assert keyboard.events == [("press", "q"), ("release", "q")]
    assert controller._held == {}


def test_generic_keyboard_backend_press_failure_is_not_swallowed():
    from threading import RLock

    import AstraKeys
    from astrakeys_platform.keyboard import PlaybackOutputError

    class FailingKeyboard:
        def __init__(self):
            self.events = []

        def press(self, key):
            self.events.append(("press", key))
            raise OSError("keyboard driver rejected key-down")

        def release(self, key):
            self.events.append(("release", key))

    keyboard = FailingKeyboard()
    host = SimpleNamespace(
        _ctrl_active=False,
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_service=SimpleNamespace(available=False),
        midi_port=None,
        keyboard=keyboard,
        keyboard_backend=SimpleNamespace(key=SimpleNamespace(shift="shift")),
    )

    with pytest.raises(PlaybackOutputError, match="keyboard driver rejected"):
        AstraKeys.RobloxPianoBot._press_key_direct(host, "q")

    assert keyboard.events == [("press", "q"), ("release", "q")]


def test_midi_note_on_failure_is_not_reported_as_success():
    from threading import RLock

    import AstraKeys
    from astrakeys_platform.keyboard import PlaybackOutputError

    def fail_note_on(_note):
        raise OSError("MIDI port disconnected")

    host = SimpleNamespace(
        _ctrl_active=False,
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=True,
        midi_service=SimpleNamespace(available=True),
        midi_port=object(),
        keyboard=None,
        _midi_note_on=fail_note_on,
    )

    with pytest.raises(PlaybackOutputError, match="MIDI port disconnected"):
        AstraKeys.RobloxPianoBot._press_key_direct(host, "q")


def test_focused_controller_undoes_a_press_that_raises_after_key_down():
    windows = FakeWindowBackend()

    class FailingKeyboard(FakeForegroundKeyboard):
        def press(self, key):
            self.events.append(("press", key))
            raise OSError("driver failed after key-down")

    keyboard = FailingKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    with pytest.raises(RobloxInputTargetError, match="driver failed after key-down"):
        controller.press("q")

    assert keyboard.events == [("press", "q"), ("release", "q")]
    assert controller._held == {}


def test_playback_refuses_to_mark_notes_active_without_any_output_backend():
    from threading import RLock

    import AstraKeys
    from astrakeys_platform.keyboard import PlaybackOutputError

    host = SimpleNamespace(
        _ctrl_active=False,
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_service=SimpleNamespace(available=False),
        midi_port=None,
        keyboard=None,
    )

    with pytest.raises(PlaybackOutputError, match="No keyboard output controller"):
        AstraKeys.RobloxPianoBot._press_key_direct(host, "q")

    assert host.active_keys == {}


def test_failed_shift_key_up_stops_note_and_release_all_retries_shift():
    from threading import Lock, RLock

    import AstraKeys
    from astrakeys_platform.keyboard import PlaybackOutputError

    class FailingShiftReleaseKeyboard:
        def __init__(self):
            self.events = []
            self.shift_release_failures = 2

        def press(self, key):
            self.events.append(("press", key))

        def release(self, key):
            self.events.append(("release", key))
            if key == "shift" and self.shift_release_failures:
                self.shift_release_failures -= 1
                raise OSError("Shift key-up rejected")

    keyboard = FailingShiftReleaseKeyboard()
    host = SimpleNamespace(
        _ctrl_active=False,
        _shift_active=False,
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_service=SimpleNamespace(available=False),
        midi_port=None,
        keyboard=keyboard,
        keyboard_backend=SimpleNamespace(key=SimpleNamespace(shift="shift")),
        _timers_lock=Lock(),
        pending_timers=[],
        _mistake_lock=RLock(),
        _mistake_key_map={},
        _mistake_key_ref_counts={},
        _mistake_stale_releases={},
        _reset_ctrl_state=lambda: None,
    )
    host._press_shift = lambda: AstraKeys.RobloxPianoBot._press_shift(host)
    host._release_shift = lambda: AstraKeys.RobloxPianoBot._release_shift(host)
    host._press_key_raw = lambda key: AstraKeys.RobloxPianoBot._press_key_direct(
        host, key, raw=True
    )

    with pytest.raises(PlaybackOutputError, match="Could not release synthetic Shift"):
        AstraKeys.RobloxPianoBot._press_key_direct(host, "!")

    assert host._shift_active is True
    assert host.active_keys["!"] is True

    AstraKeys.RobloxPianoBot.release_all(host)

    assert host._shift_active is False
    assert keyboard.events.count(("release", "shift")) == 3
    assert host.active_keys == {}


def test_focused_controller_retains_key_when_key_up_fails_and_retries():
    windows = FakeWindowBackend()

    class FailingOnceKeyboard(FakeForegroundKeyboard):
        def __init__(self):
            super().__init__()
            self.fail_release_once = True

        def release(self, key):
            self.events.append(("release", key))
            if self.fail_release_once:
                self.fail_release_once = False
                raise OSError("keyboard driver rejected key-up")

    keyboard = FailingOnceKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    controller.press("q")
    with pytest.raises(RobloxInputTargetError, match="rejected key-up"):
        controller.release("q")

    assert controller._held
    controller.release_all()

    assert keyboard.events == [
        ("press", "q"),
        ("release", "q"),
        ("release", "q"),
    ]
    assert controller._held == {}


def test_focus_loss_keeps_partially_pressed_key_tracked_when_compensating_up_fails():
    windows = FakeWindowBackend()

    class FocusChangingKeyboard(FakeForegroundKeyboard):
        def __init__(self):
            super().__init__()
            self.fail_release_once = True

        def press(self, key):
            self.events.append(("press", key))
            windows.foreground = 303

        def release(self, key):
            self.events.append(("release", key))
            if self.fail_release_once:
                self.fail_release_once = False
                raise OSError("key-up failed during focus loss")

    keyboard = FocusChangingKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, keyboard, platform_name="Windows"
    )

    with pytest.raises(RobloxInputTargetError, match="during key dispatch"):
        controller.press("q")

    assert controller._held
    controller.release_all()

    assert keyboard.events == [
        ("press", "q"),
        ("release", "q"),
        ("release", "q"),
    ]
    assert controller._held == {}


def test_bot_release_all_retries_controller_owned_keys_on_next_cleanup():
    from threading import Lock, RLock

    import AstraKeys

    windows = FakeWindowBackend()

    class FailingOnceKeyboard(FakeForegroundKeyboard):
        def __init__(self):
            super().__init__()
            self.fail_release_once = True

        def release(self, key):
            self.events.append(("release", key))
            if self.fail_release_once:
                self.fail_release_once = False
                raise OSError("modifier key-up failed")

    low_level = FailingOnceKeyboard()
    controller = RobloxFocusedKeyboardController(
        windows, low_level, platform_name="Windows"
    )
    controller.press("ctrl_l")

    host = SimpleNamespace(
        keyboard=controller,
        _shift_active=False,
        _reset_ctrl_state=lambda: None,
        _timers_lock=Lock(),
        pending_timers=[],
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_port=None,
        midi_service=SimpleNamespace(available=False),
        _mistake_lock=RLock(),
        _mistake_key_map={},
        _mistake_key_ref_counts={},
        _mistake_stale_releases={},
        lock=RLock(),
        active_keys={},
        _active_midi_notes={},
    )

    AstraKeys.RobloxPianoBot.release_all(host)

    assert low_level.events == [
        ("press", "ctrl_l"),
        ("release", "ctrl_l"),
        ("release", "ctrl_l"),
    ]
    assert controller._held == {}


def test_bot_note_release_failure_keeps_note_active_for_transport_cleanup():
    from threading import RLock

    import AstraKeys
    from astrakeys_platform.keyboard import PlaybackOutputError

    def fail_note_off(_note):
        raise OSError("MIDI device rejected note-off")

    host = SimpleNamespace(
        _active_midi_notes={"q": 60},
        active_keys={"q": True},
        lock=RLock(),
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=True,
        midi_service=SimpleNamespace(available=True),
        midi_port=object(),
        keyboard=None,
        _midi_note_off=fail_note_off,
    )

    with pytest.raises(PlaybackOutputError, match="MIDI note-off failed"):
        AstraKeys.RobloxPianoBot._release_key_direct(host, "q")

    assert host._active_midi_notes == {"q": 60}
    assert host.active_keys == {"q": True}


def test_keyboard_key_up_failure_keeps_note_active_for_cleanup_retry():
    from threading import RLock

    import AstraKeys
    from astrakeys_platform.keyboard import PlaybackOutputError

    class FailingKeyboard:
        def release(self, key):
            raise OSError("keyboard driver rejected key-up")

    host = SimpleNamespace(
        _active_midi_notes={},
        active_keys={"q": True},
        lock=RLock(),
        audio_enabled=False,
        audio_player=None,
        midi_out_enabled=False,
        midi_service=SimpleNamespace(available=False),
        midi_port=None,
        keyboard=FailingKeyboard(),
    )

    with pytest.raises(PlaybackOutputError, match="keyboard note-off failed"):
        AstraKeys.RobloxPianoBot._release_key_direct(host, "q")

    assert host.active_keys == {"q": True}

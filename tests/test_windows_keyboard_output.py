from __future__ import annotations

import ctypes
from types import SimpleNamespace

import pytest

from astrakeys_platform.windows_keyboard import (
    INPUT,
    INPUT_KEYBOARD,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    WindowsScanCodeKeyboardController,
)


class FakeUser32:
    def __init__(self, *, inserted=1, last_error=5):
        self.inserted = inserted
        self.last_error = last_error
        self.events = []
        self.input_sizes = []

    def SendInput(self, count, inputs, input_size):
        self.input_sizes.append(input_size)
        assert count == 1
        event = inputs[0]
        self.events.append(
            {
                "type": event.type,
                "vk": event.ki.wVk,
                "scan": event.ki.wScan,
                "flags": event.ki.dwFlags,
            }
        )
        return self.inserted

    def GetLastError(self):
        return self.last_error


def _controller(*, inserted=1):
    user32 = FakeUser32(inserted=inserted)
    return WindowsScanCodeKeyboardController(
        user32=user32,
        platform_name="nt",
    ), user32


def test_windows_scan_code_controller_sends_physical_qwerty_letter_events():
    controller, user32 = _controller()

    controller.press("q")
    controller.release("q")

    assert user32.events == [
        {
            "type": INPUT_KEYBOARD,
            "vk": 0,
            "scan": 0x10,
            "flags": KEYEVENTF_SCANCODE,
        },
        {
            "type": INPUT_KEYBOARD,
            "vk": 0,
            "scan": 0x10,
            "flags": KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP,
        },
    ]
    assert all(size == ctypes.sizeof(INPUT) for size in user32.input_sizes)


def test_windows_scan_code_controller_uses_same_physical_position_for_uppercase():
    controller, user32 = _controller()

    controller.press("J")
    controller.release("J")

    assert [(event["scan"], event["flags"]) for event in user32.events] == [
        (0x24, KEYEVENTF_SCANCODE),
        (0x24, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]


def test_windows_scan_code_controller_preserves_shift_ctrl_and_arrow_modifiers():
    controller, user32 = _controller()

    controller.press(SimpleNamespace(name="shift"))
    controller.press("q")
    controller.release("q")
    controller.release(SimpleNamespace(name="shift_l"))
    controller.press(SimpleNamespace(name="ctrl_l"))
    controller.release(SimpleNamespace(name="ctrl_l"))
    controller.press(SimpleNamespace(name="up"))
    controller.release(SimpleNamespace(name="up"))

    assert [(event["scan"], event["flags"]) for event in user32.events] == [
        (0x2A, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        (0x2A, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        (0x1D, KEYEVENTF_SCANCODE),
        (0x1D, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        (0x48, KEYEVENTF_SCANCODE | KEYEVENTF_EXTENDEDKEY),
        (
            0x48,
            KEYEVENTF_SCANCODE | KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP,
        ),
    ]


def test_windows_scan_code_controller_rejects_unknown_key_instead_of_typing_text():
    controller, user32 = _controller()

    with pytest.raises(ValueError, match="Unsupported physical keyboard key"):
        controller.press("я")

    assert user32.events == []


def test_windows_scan_code_controller_reports_sendinput_failure():
    controller, _user32 = _controller(inserted=0)

    with pytest.raises(OSError, match="SendInput could not press scan code"):
        controller.press("q")


def test_windows_scan_code_controller_requires_windows_without_injected_api():
    with pytest.raises(OSError, match="only on Windows"):
        WindowsScanCodeKeyboardController(platform_name="Linux")


def test_windows_scan_code_controller_retries_failed_key_up_during_release_all():
    controller, user32 = _controller()

    controller.press(SimpleNamespace(name="shift"))
    controller.press("q")
    assert controller._held_scan_codes == {(0x2A, False), (0x10, False)}

    user32.inserted = 0
    assert controller.release_all() is False
    assert controller._held_scan_codes == {(0x2A, False), (0x10, False)}

    user32.inserted = 1
    assert controller.release_all() is True
    assert controller._held_scan_codes == set()
    assert [event["flags"] for event in user32.events[-2:]] == [
        KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP,
        KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP,
    ]


def test_windows_scan_code_controller_releases_only_keys_still_owned():
    controller, user32 = _controller()

    controller.press("q")
    controller.press("w")
    controller.release("q")

    assert controller._held_scan_codes == {(0x11, False)}
    assert controller.release_all() is True
    assert controller._held_scan_codes == set()
    assert [(event["scan"], event["flags"]) for event in user32.events[-2:]] == [
        (0x10, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        (0x11, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]


def test_windows_scan_code_controller_ignores_unowned_or_duplicate_key_up():
    controller, user32 = _controller()

    controller.release("q")
    assert user32.events == []

    controller.press("q")
    controller.release("q")
    controller.release("q")

    assert [(event["scan"], event["flags"]) for event in user32.events] == [
        (0x10, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]
    assert controller._held_scan_codes == set()


def test_windows_scan_code_controller_alias_release_does_not_send_duplicate_key_up():
    controller, user32 = _controller()

    controller.press(SimpleNamespace(name="ctrl_l"))
    controller.release(SimpleNamespace(name="ctrl_l"))
    controller.release(SimpleNamespace(name="ctrl"))

    assert [(event["scan"], event["flags"]) for event in user32.events] == [
        (0x1D, KEYEVENTF_SCANCODE),
        (0x1D, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]


def test_windows_scan_code_controller_blocks_every_key_down_without_roblox_focus():
    user32 = FakeUser32()
    controller = WindowsScanCodeKeyboardController(
        user32=user32,
        platform_name="nt",
        focus_guard=lambda: False,
    )

    with pytest.raises(PermissionError, match="Roblox Player must own foreground focus"):
        controller.press("q")
    with pytest.raises(PermissionError, match="Roblox Player must own foreground focus"):
        controller.press(SimpleNamespace(name="ctrl_l"))
    with pytest.raises(PermissionError, match="Roblox Player must own foreground focus"):
        controller.press(SimpleNamespace(name="shift"))

    assert user32.events == []
    assert controller._held_scan_codes == set()


def test_windows_scan_code_controller_allows_key_up_after_focus_is_lost():
    user32 = FakeUser32()
    focused = {"value": True}
    controller = WindowsScanCodeKeyboardController(
        user32=user32,
        platform_name="nt",
        focus_guard=lambda: focused["value"],
    )

    controller.press("q")
    focused["value"] = False
    controller.release("q")

    assert [(event["scan"], event["flags"]) for event in user32.events] == [
        (0x10, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]
    assert controller._held_scan_codes == set()


def test_windows_scan_code_controller_fails_closed_when_focus_check_raises():
    user32 = FakeUser32()

    def broken_focus_check():
        raise OSError("foreground inspection was denied")

    controller = WindowsScanCodeKeyboardController(
        user32=user32,
        platform_name="nt",
        focus_guard=broken_focus_check,
    )

    with pytest.raises(PermissionError, match="could not be verified"):
        controller.press("q")

    assert user32.events == []
    assert controller._held_scan_codes == set()


def test_windows_scan_code_controller_refcounts_overlapping_same_key_owners():
    controller, user32 = _controller()

    controller.press("q")
    controller.press("q")

    assert controller._held_scan_code_refs == {(0x10, False): 2}
    assert len(user32.events) == 1

    controller.release("q")
    assert controller._held_scan_code_refs == {(0x10, False): 1}
    assert len(user32.events) == 1

    controller.release("q")
    assert controller._held_scan_code_refs == {}
    assert controller._held_scan_codes == set()
    assert [(event["scan"], event["flags"]) for event in user32.events] == [
        (0x10, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]


def test_windows_scan_code_controller_refcounts_shift_aliases_across_chords():
    controller, user32 = _controller()
    shift_left = SimpleNamespace(name="shift_l")
    shift_alias = SimpleNamespace(name="shift")

    controller.press(shift_left)
    controller.press(shift_alias)
    controller.press("q")
    controller.release(shift_left)

    # Releasing one chord owner must not clear Shift while another owner uses it.
    assert controller._held_scan_code_refs == {
        (0x2A, False): 1,
        (0x10, False): 1,
    }
    assert len(user32.events) == 2

    controller.release("q")
    controller.release(shift_alias)

    assert controller._held_scan_code_refs == {}
    assert controller._held_scan_codes == set()
    assert [(event["scan"], event["flags"]) for event in user32.events] == [
        (0x2A, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        (0x2A, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]


def test_windows_scan_code_controller_emergency_release_flushes_each_owned_key_once():
    controller, user32 = _controller()

    controller.press("q")
    controller.press("q")
    controller.press(SimpleNamespace(name="ctrl_l"))
    controller.press(SimpleNamespace(name="ctrl"))

    assert controller._held_scan_code_refs == {
        (0x10, False): 2,
        (0x1D, False): 2,
    }
    assert controller.release_all() is True
    assert controller.release_all() is True

    assert controller._held_scan_code_refs == {}
    assert controller._held_scan_codes == set()
    assert [
        (event["scan"], event["flags"])
        for event in user32.events
    ] == [
        (0x10, KEYEVENTF_SCANCODE),
        (0x1D, KEYEVENTF_SCANCODE),
        (0x10, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
        (0x1D, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP),
    ]


def test_windows_scan_code_controller_retains_all_owners_when_final_key_up_fails():
    controller, user32 = _controller()

    controller.press(SimpleNamespace(name="shift_l"))
    controller.press(SimpleNamespace(name="shift"))
    # First owner releases its reference without sending key-up. The final
    # owner triggers the physical key-up, which is deliberately made to fail.
    controller.release(SimpleNamespace(name="shift_l"))
    assert controller._held_scan_code_refs == {(0x2A, False): 1}

    user32.inserted = 0
    with pytest.raises(OSError):
        controller.release(SimpleNamespace(name="shift"))

    assert controller._held_scan_code_refs == {(0x2A, False): 1}
    assert controller._held_scan_codes == {(0x2A, False)}

    user32.inserted = 1
    assert controller.release_all() is True
    assert controller._held_scan_code_refs == {}
    assert controller._held_scan_codes == set()


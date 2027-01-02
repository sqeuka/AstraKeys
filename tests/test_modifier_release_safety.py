from __future__ import annotations

from types import SimpleNamespace

import pytest

from AstraKeys import RobloxPianoBot
from astrakeys_platform.keyboard import PlaybackOutputError


class FakeKeyboard:
    def __init__(self, *, failure=None):
        self.failure = failure
        self.released = []

    def release(self, key):
        self.released.append(key)
        if self.failure is not None:
            raise self.failure


def _ctrl_host(keyboard):
    ctrl_l = object()
    return (
        SimpleNamespace(
            _ctrl_active=True,
            keyboard=keyboard,
            keyboard_backend=SimpleNamespace(
                key=SimpleNamespace(ctrl_l=ctrl_l)
            ),
        ),
        ctrl_l,
    )


def test_ctrl_release_failure_preserves_ownership_for_later_cleanup():
    keyboard = FakeKeyboard(failure=OSError("temporary output failure"))
    host, ctrl_l = _ctrl_host(keyboard)

    with pytest.raises(PlaybackOutputError, match="Could not release synthetic Ctrl"):
        RobloxPianoBot._release_ctrl(host)

    assert host._ctrl_active is True
    assert keyboard.released == [ctrl_l]


def test_ctrl_release_success_clears_ownership_and_sends_one_matching_keyup():
    keyboard = FakeKeyboard()
    host, ctrl_l = _ctrl_host(keyboard)

    RobloxPianoBot._release_ctrl(host)

    assert host._ctrl_active is False
    assert keyboard.released == [ctrl_l]


def test_ctrl_release_without_owned_key_is_a_noop():
    keyboard = FakeKeyboard()
    host, _ctrl_l = _ctrl_host(keyboard)
    host._ctrl_active = False

    RobloxPianoBot._release_ctrl(host)

    assert keyboard.released == []
    assert host._ctrl_active is False

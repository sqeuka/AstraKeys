from __future__ import annotations

from types import SimpleNamespace

import pytest

from AstraKeys import RobloxPianoBot
from astrakeys_platform.keyboard import PlaybackOutputError


class FakeKeyboard:
    def __init__(self, *, failure=None, release_all_failure=None):
        self.failure = failure
        self.release_all_failure = release_all_failure
        self.released = []
        self.release_all_calls = 0

    def release(self, key):
        self.released.append(key)
        if self.failure is not None:
            raise self.failure

    def release_all(self):
        self.release_all_calls += 1
        if self.release_all_failure is not None:
            raise self.release_all_failure


def _ctrl_host(keyboard):
    ctrl_l = object()
    host = SimpleNamespace(
        _ctrl_active=True,
        keyboard=keyboard,
        keyboard_backend=SimpleNamespace(
            key=SimpleNamespace(ctrl_l=ctrl_l)
        ),
    )
    host._release_ctrl = lambda: RobloxPianoBot._release_ctrl(host)
    return host, ctrl_l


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




def test_pedal_up_controller_cleanup_clears_ctrl_ownership_after_retry():
    from threading import RLock

    keyboard = FakeKeyboard(failure=OSError("temporary Ctrl key-up failure"))
    host, ctrl_l = _ctrl_host(keyboard)
    host._mistake_lock = RLock()
    host._mistake_key_map = {}
    host._mistake_key_ref_counts = {}
    host._mistake_stale_releases = {}
    host.lock = RLock()
    host.active_keys = {}
    host.audio_enabled = False
    host.audio_player = None
    host.midi_out_enabled = False
    host.midi_port = None

    RobloxPianoBot._force_release_everything(host)

    assert keyboard.released == [ctrl_l]
    assert keyboard.release_all_calls == 1
    assert host._ctrl_active is False


def test_pedal_up_keeps_ctrl_ownership_when_controller_retry_fails():
    from threading import RLock

    keyboard = FakeKeyboard(
        failure=OSError("Ctrl key-up failed"),
        release_all_failure=PlaybackOutputError("controller key-up failed"),
    )
    host, _ctrl_l = _ctrl_host(keyboard)
    host._mistake_lock = RLock()
    host._mistake_key_map = {}
    host._mistake_key_ref_counts = {}
    host._mistake_stale_releases = {}
    host.lock = RLock()
    host.active_keys = {}
    host.audio_enabled = False
    host.audio_player = None
    host.midi_out_enabled = False
    host.midi_port = None

    RobloxPianoBot._force_release_everything(host)

    assert keyboard.release_all_calls == 1
    assert host._ctrl_active is True

def test_ctrl_release_without_owned_key_is_a_noop():
    keyboard = FakeKeyboard()
    host, _ctrl_l = _ctrl_host(keyboard)
    host._ctrl_active = False

    RobloxPianoBot._release_ctrl(host)

    assert keyboard.released == []
    assert host._ctrl_active is False

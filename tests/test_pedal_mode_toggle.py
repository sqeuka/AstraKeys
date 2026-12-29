from __future__ import annotations

from threading import Event
from types import SimpleNamespace

from PyQt6 import QtWidgets

from AstraKeys import BotGUI, RobloxPianoBot


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_bot_set_play_with_pedal_updates_state_persists_and_notifies_once():
    saved = []
    updated = []
    bot = SimpleNamespace(
        auto_play_no_pedal=True,
        _pedal_mode_generation=0,
        save_app_settings=lambda: saved.append(True),
        _gui_update=lambda: updated.append(True),
    )

    assert RobloxPianoBot.set_play_with_pedal(bot, True) is True
    assert bot.auto_play_no_pedal is False
    assert bot._pedal_mode_generation == 1
    assert saved == [True]
    assert updated == [True]

    # Re-applying the current state is idempotent and does not create a
    # spurious mode edge that could interrupt the active chord.
    assert RobloxPianoBot.set_play_with_pedal(bot, True) is False
    assert bot._pedal_mode_generation == 1
    assert saved == [True]
    assert updated == [True]

    assert RobloxPianoBot.set_play_with_pedal(bot, False) is True
    assert bot.auto_play_no_pedal is True
    assert bot._pedal_mode_generation == 2
    assert saved == [True, True]
    assert updated == [True, True]


def test_ui_pedal_checkbox_round_trips_both_directions_and_tempo_visibility():
    _app()
    bot = SimpleNamespace(auto_play_no_pedal=False)
    bot_states = []

    def set_play_with_pedal(enabled):
        bot_states.append(bool(enabled))
        bot.auto_play_no_pedal = not bool(enabled)
        return True

    bot.set_play_with_pedal = set_play_with_pedal
    checkbox = QtWidgets.QCheckBox()
    bpm_widget = QtWidgets.QWidget()
    updates = []
    host = SimpleNamespace(
        bot=bot,
        play_with_pedal_check=checkbox,
        bpm_controls_widget=bpm_widget,
        refresh=lambda: updates.append(True),
    )
    host._update_pedal_bpm_visibility = (
        lambda: BotGUI._update_pedal_bpm_visibility(host)
    )
    host._sync_pedal_mode_ui = lambda: BotGUI._sync_pedal_mode_ui(host)

    # Initial state reflects the persistent bot state.
    BotGUI._sync_pedal_mode_ui(host)
    assert checkbox.isChecked() is True
    assert bpm_widget.isHidden() is True

    BotGUI._on_play_with_pedal_toggled(host, False)
    assert bot.auto_play_no_pedal is True
    assert checkbox.isChecked() is False
    assert bpm_widget.isHidden() is False

    BotGUI._on_play_with_pedal_toggled(host, True)
    assert bot.auto_play_no_pedal is False
    assert checkbox.isChecked() is True
    assert bpm_widget.isHidden() is True
    assert bot_states == [False, True]
    assert len(updates) == 2


def test_pedal_watchdog_releases_latched_pedal_during_timed_notes(monkeypatch):
    polled = []
    pedal_edges = []
    stop_event = Event()

    class FakeKeyStateBackend:
        available = True

        @staticmethod
        def any_pressed(keys):
            polled.append(set(keys))
            return False

    host = SimpleNamespace(
        key_state_backend=FakeKeyStateBackend(),
        playing=False,
        is_playback=True,
        hold_star=True,
        pedal_keys={"-"},
        _set_pedal_state=pedal_edges.append,
    )

    def stop_after_one_poll(_seconds):
        stop_event.set()

    monkeypatch.setattr("AstraKeys.time.sleep", stop_after_one_poll)
    RobloxPianoBot._pedal_watchdog(host, stop_event)

    assert polled == [{"-"}]
    assert pedal_edges == [False]


def test_pedal_watchdog_stays_asleep_when_both_playback_engines_are_idle(monkeypatch):
    polled = []
    stop_event = Event()

    class FakeKeyStateBackend:
        available = True

        @staticmethod
        def any_pressed(keys):
            polled.append(set(keys))
            return False

    host = SimpleNamespace(
        key_state_backend=FakeKeyStateBackend(),
        playing=False,
        is_playback=False,
        hold_star=False,
        pedal_keys={"-"},
        _set_pedal_state=lambda _state: None,
    )

    def stop_after_idle_wait(_seconds):
        stop_event.set()

    monkeypatch.setattr("AstraKeys.time.sleep", stop_after_idle_wait)
    RobloxPianoBot._pedal_watchdog(host, stop_event)

    assert polled == []

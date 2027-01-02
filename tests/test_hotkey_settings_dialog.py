from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from astrakeys_ui.hotkey_settings import HotkeySettingsDialog

DEFAULTS = {
    "toggle_play": "f1",
    "restart": "f2",
    "skip_fwd": "f3",
    "skip_back": "f4",
    "pause_playback": "f5",
    "freeze": "f6",
    "next_mode": "f7",
    "next_song": "f8",
    "stop": "f9",
    "last_rec": "f10",
    "record": "f12",
    "speed_up": "ctrl+up",
    "speed_down": "ctrl+down",
}

_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


class FakeBot:
    def __init__(self):
        self.hotkeys = dict(DEFAULTS)


def _create_dialog(bot, saved):
    return HotkeySettingsDialog(
        bot,
        translate=lambda key: (
            "Already assigned to {action}"
            if key == "hotkeys.conflict"
            else key
        ),
        default_hotkeys=DEFAULTS,
        button_factory=QtWidgets.QPushButton,
        save_callback=lambda mapping: saved.append(dict(mapping)),
    )


def test_hotkey_dialog_builds_one_row_for_every_action():
    _get_application()
    dialog = _create_dialog(FakeBot(), [])

    assert dialog.table.rowCount() == len(HotkeySettingsDialog.ACTIONS)
    assert len({action for action, _label in HotkeySettingsDialog.ACTIONS}) == (
        len(HotkeySettingsDialog.ACTIONS)
    )
    dialog.close()


def test_hotkey_dialog_reset_restores_injected_defaults():
    _get_application()
    bot = FakeBot()
    dialog = _create_dialog(bot, [])
    bot.hotkeys["toggle_play"] = "ctrl+p"

    dialog._reset()

    assert bot.hotkeys == DEFAULTS
    assert dialog.table.item(0, 1).text() == "f1"
    dialog.close()


def test_hotkey_dialog_accept_calls_injected_save_callback():
    _get_application()
    bot = FakeBot()
    saved = []
    dialog = _create_dialog(bot, saved)

    dialog.accept()

    assert saved == [DEFAULTS]


def test_hotkey_dialog_rejects_duplicate_shortcut_while_capturing():
    _get_application()
    bot = FakeBot()
    saved = []
    dialog = _create_dialog(bot, saved)
    dialog._capturing = ("toggle_play", 0)

    event = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        QtCore.Qt.Key.Key_F2,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    dialog.keyPressEvent(event)

    assert bot.hotkeys["toggle_play"] == "f1"
    assert bot.hotkeys["restart"] == "f2"
    assert dialog.table.item(0, 1).text() == "f1"
    assert dialog._capturing == ("toggle_play", 0)
    assert "F2 restart" in dialog.feedback_label.text()
    assert saved == []
    dialog.close()


def test_hotkey_dialog_allows_same_key_with_different_modifiers():
    _get_application()
    bot = FakeBot()
    saved = []
    dialog = _create_dialog(bot, saved)
    dialog._capturing = ("toggle_play", 0)

    event = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        QtCore.Qt.Key.Key_F2,
        QtCore.Qt.KeyboardModifier.ControlModifier,
    )
    dialog.keyPressEvent(event)

    assert bot.hotkeys["toggle_play"] == "ctrl+f2"
    assert bot.hotkeys["restart"] == "f2"
    assert dialog._capturing is None
    assert dialog.feedback_label.text() == ""
    dialog.close()


def test_hotkey_dialog_does_not_save_existing_duplicate_assignments():
    _get_application()
    bot = FakeBot()
    bot.hotkeys["toggle_play"] = "F2"
    saved = []
    dialog = _create_dialog(bot, saved)

    dialog.accept()

    assert saved == []
    assert "F1 play/pause" in dialog.feedback_label.text()
    dialog.close()

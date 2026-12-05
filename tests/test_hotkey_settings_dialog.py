from __future__ import annotations

from PyQt6 import QtWidgets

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
        translate=lambda key: key,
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

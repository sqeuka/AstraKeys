from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from astrakeys_ui.pedal_settings import PedalSettingsDialog


DEFAULTS = {"-", "=", "[", "]"}


class FakeBot:
    def __init__(self):
        self.pedal_keys = set(DEFAULTS)


_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


def _create_dialog(bot, saved):
    return PedalSettingsDialog(
        bot,
        translate=lambda key: key,
        button_factory=QtWidgets.QPushButton,
        default_keys=DEFAULTS,
        save_callback=lambda keys: saved.append(set(keys)) or True,
    )


def test_pedal_dialog_adds_single_character_and_persists_change():
    _get_application()
    bot = FakeBot()
    saved = []
    dialog = _create_dialog(bot, saved)

    dialog.inp.setText("x")
    dialog._add()

    assert bot.pedal_keys == DEFAULTS | {"x"}
    assert dialog.list.count() == 5
    assert saved == [DEFAULTS | {"x"}]
    assert dialog.inp.text() == ""
    dialog.close()


def test_pedal_dialog_removes_selected_key_and_persists_change():
    _get_application()
    bot = FakeBot()
    saved = []
    dialog = _create_dialog(bot, saved)
    row = dialog.list.row(dialog.list.findItems("-", QtCore.Qt.MatchFlag.MatchExactly)[0])
    dialog.list.setCurrentRow(row)

    dialog._rem()

    assert "-" not in bot.pedal_keys
    assert saved == [DEFAULTS - {"-"}]
    dialog.close()


def test_pedal_dialog_reset_restores_injected_defaults():
    _get_application()
    bot = FakeBot()
    bot.pedal_keys = {"x", "y"}
    saved = []
    dialog = _create_dialog(bot, saved)

    dialog._reset()

    assert bot.pedal_keys == DEFAULTS
    assert saved == [DEFAULTS]
    dialog.close()

from __future__ import annotations

from PyQt6 import QtWidgets

from astrakeys_ui.trainer import TrainerPanel


def _translate(message, **values):
    return message.format(**values) if values else message


class FakeBot:
    def __init__(self):
        self.playlist = [("Practice phrase", "q")]
        self.playing = False
        self.is_playback = False


def test_trainer_accuracy_is_undefined_until_the_first_attempt():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = TrainerPanel(FakeBot(), translate=_translate)

    assert panel.accuracy_label.text() == "—"

    panel.toggle_training()
    assert panel.accuracy_label.text() == "—"

    panel.handle_keyboard_event("q", "press", 10.0)
    assert panel.accuracy_label.text() == "100%"

    panel.deleteLater()
    app.processEvents()

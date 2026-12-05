from __future__ import annotations

from PyQt6 import QtWidgets

from astrakeys_ui.widgets import HoverButton


_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


def test_hover_button_has_expected_initial_state_and_animation():
    _get_application()
    button = HoverButton("Play")

    assert button.text() == "Play"
    assert button._hover_effect.opacity() == 1.0
    assert button._hover_animation.duration() == 140

    button._animate_opacity(button.HOVER_OPACITY)
    assert button._hover_animation.endValue() == 0.82

    button._animate_opacity(1.0)
    assert button._hover_animation.endValue() == 1.0
    button.close()

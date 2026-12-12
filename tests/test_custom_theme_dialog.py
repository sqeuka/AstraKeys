from __future__ import annotations

from PyQt6 import QtGui, QtWidgets

from astrakeys_ui.custom_theme import CustomThemeDialog

_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


def _create_dialog(color_picker=None, initial_colors=None):
    if color_picker is None:
        color_picker = lambda _initial, _parent: QtGui.QColor()
    return CustomThemeDialog(
        translate=lambda key: key,
        button_factory=QtWidgets.QPushButton,
        color_picker=color_picker,
        initial_colors=initial_colors,
    )


def test_custom_theme_dialog_exposes_three_default_colors_and_labels():
    _get_application()
    dialog = _create_dialog()

    assert dialog.get_colors() == ("#d4af37", "#0a0a0a", "#f5f3f1")
    assert dialog.windowTitle() == "theme_custom.title"
    assert dialog.acc_btn.text() == "#d4af37"
    assert dialog.bg_btn.text() == "#0a0a0a"
    assert dialog.text_btn.text() == "#f5f3f1"
    assert "color: #ffffff" in dialog.bg_btn.styleSheet()
    assert "color: #171717" in dialog.text_btn.styleSheet()
    dialog.close()


def test_custom_theme_dialog_updates_only_the_selected_color():
    _get_application()
    dialog = _create_dialog(
        color_picker=lambda _initial, _parent: QtGui.QColor("#123456")
    )

    dialog._pick(dialog.acc_btn)

    assert dialog.get_colors() == ("#123456", "#0a0a0a", "#f5f3f1")
    assert dialog.acc_btn.text() == "#123456"
    dialog.close()


def test_custom_theme_dialog_keeps_current_value_when_picker_is_cancelled():
    _get_application()
    dialog = _create_dialog(
        color_picker=lambda _initial, _parent: QtGui.QColor()
    )

    dialog._pick(dialog.bg_btn)

    assert dialog.get_colors() == ("#d4af37", "#0a0a0a", "#f5f3f1")
    dialog.close()



def test_custom_theme_dialog_starts_from_the_active_palette():
    _get_application()
    colors = ("#123456", "#f0e8dc", "#20252a")
    dialog = _create_dialog(initial_colors=colors)

    assert dialog.get_colors() == colors
    assert dialog.acc_btn.text() == colors[0]
    assert dialog.bg_btn.text() == colors[1]
    assert dialog.text_btn.text() == colors[2]
    dialog.close()

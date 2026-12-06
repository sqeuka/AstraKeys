"""Qt dialog for choosing the accent, background and text colors."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6 import QtGui, QtWidgets


class CustomThemeDialog(QtWidgets.QDialog):
    """Collect three custom theme colors without persisting application state."""

    def __init__(
        self,
        *,
        translate: Callable[[str], str],
        button_factory: Callable[[str], QtWidgets.QPushButton],
        color_picker: Callable[[QtGui.QColor, QtWidgets.QWidget], QtGui.QColor],
        parent: QtWidgets.QWidget | None = None,
    ):
        super().__init__(parent)
        self._translate = translate
        self._button_factory = button_factory
        self._color_picker = color_picker

        self.setWindowTitle(self._translate("theme_custom.title"))
        self.setMinimumSize(360, 240)
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.acc_btn = self._color_button("#d4af37")
        self.bg_btn = self._color_button("#0a0a0a")
        self.text_btn = self._color_button("#f5f3f1")
        form.addRow(self._translate("theme_custom.accent"), self.acc_btn)
        form.addRow(self._translate("theme_custom.bg"), self.bg_btn)
        form.addRow(self._translate("theme_custom.text"), self.text_btn)
        layout.addLayout(form)
        layout.addStretch()

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
        ).setText(self._translate("theme_custom.apply"))
        buttons.button(
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        ).setText(self._translate("ui.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _color_button(self, initial: str) -> QtWidgets.QPushButton:
        button = self._button_factory(initial)
        button._color = initial
        button.clicked.connect(lambda: self._pick(button))
        button.setStyleSheet(
            f"background: {initial}; color: {initial}; min-height: 28px;"
        )
        return button

    def _pick(self, button: QtWidgets.QPushButton) -> None:
        color = self._color_picker(QtGui.QColor(button._color), self)
        if color.isValid():
            hex_color = color.name()
            button._color = hex_color
            button.setText(hex_color)
            button.setStyleSheet(
                f"background: {hex_color}; color: {hex_color}; min-height: 28px;"
            )

    def get_colors(self) -> tuple[str, str, str]:
        return self.acc_btn._color, self.bg_btn._color, self.text_btn._color

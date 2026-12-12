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
        initial_colors: tuple[str, str, str] | None = None,
        parent: QtWidgets.QWidget | None = None,
    ):
        super().__init__(parent)
        self._translate = translate
        self._button_factory = button_factory
        self._color_picker = color_picker

        self.setWindowTitle(self._translate("theme_custom.title"))
        self.setMinimumSize(420, 270)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        form = QtWidgets.QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(12)
        defaults = ("#d4af37", "#0a0a0a", "#f5f3f1")
        colors = tuple(initial_colors) if initial_colors is not None else defaults
        if (
            len(colors) != 3
            or any(
                not isinstance(value, str) or not QtGui.QColor(value).isValid()
                for value in colors
            )
        ):
            colors = defaults
        self.acc_btn = self._color_button(colors[0])
        self.bg_btn = self._color_button(colors[1])
        self.text_btn = self._color_button(colors[2])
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
        self._style_color_button(button, initial)
        return button

    @staticmethod
    def _style_color_button(button: QtWidgets.QPushButton, color: str) -> None:
        foreground = "#171717" if QtGui.QColor(color).lightness() >= 145 else "#ffffff"
        button.setText(color)
        button.setStyleSheet(
            "QPushButton {"
            f"background-color: {color}; color: {foreground}; "
            "border: 1px solid rgba(127, 127, 127, 0.45); "
            "border-radius: 8px; min-height: 34px; padding: 5px 12px; "
            "font-weight: 600; }"
            "QPushButton:hover { border-color: rgba(127, 127, 127, 0.9); }"
        )

    def _pick(self, button: QtWidgets.QPushButton) -> None:
        color = self._color_picker(QtGui.QColor(button._color), self)
        if color.isValid():
            hex_color = color.name()
            button._color = hex_color
            self._style_color_button(button, hex_color)

    def get_colors(self) -> tuple[str, str, str]:
        return self.acc_btn._color, self.bg_btn._color, self.text_btn._color

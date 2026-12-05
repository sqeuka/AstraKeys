"""Qt dialog for managing the physical keys used as a pedal."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from PyQt6 import QtWidgets


class PedalSettingsDialog(QtWidgets.QDialog):
    """Add, remove and reset pedal keys while persisting each accepted change."""

    def __init__(
        self,
        bot: Any,
        *,
        translate: Callable[[str], str],
        button_factory: Callable[[str], QtWidgets.QPushButton],
        default_keys: Iterable[str],
        save_callback: Callable[[Iterable[str]], Any],
        parent: QtWidgets.QWidget | None = None,
    ):
        super().__init__(parent)
        self.bot = bot
        self._translate = translate
        self._default_keys = set(default_keys)
        self._save_callback = save_callback

        self.setWindowTitle(self._translate("pedal.title"))
        self.setMinimumSize(320, 420)
        layout = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        for key in sorted(self.bot.pedal_keys):
            self.list.addItem(key)
        layout.addWidget(self.list)

        input_row = QtWidgets.QHBoxLayout()
        self.inp = QtWidgets.QLineEdit()
        self.inp.setMaxLength(1)
        self.inp.setPlaceholderText(self._translate("pedal.placeholder"))
        input_row.addWidget(self.inp)

        add_button = button_factory(self._translate("pedal.add"))
        add_button.setProperty("role", "primary")
        add_button.clicked.connect(self._add)
        input_row.addWidget(add_button)
        layout.addLayout(input_row)

        actions = QtWidgets.QHBoxLayout()
        remove_button = button_factory(self._translate("pedal.remove"))
        remove_button.clicked.connect(self._rem)
        actions.addWidget(remove_button)
        reset_button = button_factory(self._translate("pedal.reset"))
        reset_button.clicked.connect(self._reset)
        actions.addWidget(reset_button)
        layout.addLayout(actions)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
        ).setText(self._translate("ui.ok"))
        buttons.button(
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
        ).setText(self._translate("ui.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _add(self) -> None:
        key = self.inp.text().strip()
        if key and len(key) == 1 and key not in self.bot.pedal_keys:
            self.bot.pedal_keys.add(key)
            self.list.addItem(key)
            self.inp.clear()
            self._save()

    def _rem(self) -> None:
        row = self.list.currentRow()
        if row >= 0:
            key = self.list.takeItem(row).text()
            self.bot.pedal_keys.discard(key)
            self._save()

    def _reset(self) -> None:
        self.bot.pedal_keys = set(self._default_keys)
        self.list.clear()
        for key in sorted(self.bot.pedal_keys):
            self.list.addItem(key)
        self._save()

    def _save(self) -> bool:
        try:
            return bool(self._save_callback(self.bot.pedal_keys))
        except (OSError, TypeError, ValueError):
            return False

    def accept(self) -> None:
        self._save()
        super().accept()

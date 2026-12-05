"""Qt dialog for browsing and clearing the recent playback history."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from PyQt6 import QtWidgets


class PlayHistoryDialog(QtWidgets.QDialog):
    """Display the most recent playback entries and clear the stored history."""

    MAX_VISIBLE_ENTRIES = 300

    def __init__(
        self,
        bot: Any,
        *,
        translate: Callable[[str], str],
        button_factory: Callable[[str], QtWidgets.QPushButton],
        save_callback: Callable[[list[Any]], Any],
        parent: QtWidgets.QWidget | None = None,
    ):
        super().__init__(parent)
        self.bot = bot
        self._translate = translate
        self._button_factory = button_factory
        self._save_callback = save_callback

        self.setWindowTitle(self._translate("history.title"))
        self.setMinimumSize(560, 480)
        layout = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        layout.addWidget(self.list)

        controls = QtWidgets.QHBoxLayout()
        clear_button = self._button_factory(self._translate("history.clear"))
        clear_button.setProperty("role", "danger")
        clear_button.clicked.connect(self._clear)
        controls.addWidget(clear_button)
        controls.addStretch()
        layout.addLayout(controls)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        buttons.button(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        ).setText(self._translate("ui.close"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()

    def _refresh(self) -> None:
        self.list.clear()
        recent_entries = self.bot.play_history[-self.MAX_VISIBLE_ENTRIES :]
        for entry in reversed(recent_entries):
            name = entry.get("name", "?")
            start = entry.get("start", "")
            duration = entry.get("duration", 0)
            try:
                timestamp = datetime.fromisoformat(start).strftime("%d.%m %H:%M")
            except (TypeError, ValueError):
                timestamp = start

            if duration > 0:
                label = (
                    f"{timestamp} — {name}  ·  "
                    f"{self._translate('history.stopped_after')} "
                    f"{int(duration)}с"
                )
            else:
                label = f"{timestamp} — {name}"
            self.list.addItem(label)

        if self.list.count() == 0:
            self.list.addItem(self._translate("history.empty"))

    def _clear(self) -> None:
        self.bot.play_history = []
        self._save_callback(self.bot.play_history)
        self._refresh()

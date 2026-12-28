"""Qt dialog for remapping AstraKeys keyboard shortcuts."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from PyQt6 import QtCore, QtWidgets

from astrakeys_platform.hotkeys import hotkey_identity


class HotkeySettingsDialog(QtWidgets.QDialog):
    """Capture key combinations and edit the bot's hotkey mapping."""

    ACTIONS: ClassVar[list[tuple[str, str]]] = [
        ("toggle_play", "F1 play/pause"),
        ("restart", "F2 restart"),
        ("skip_fwd", "F3 +25"),
        ("skip_back", "F4 -25"),
        ("pause_playback", "F5 pause"),
        ("freeze", "F6 freeze"),
        ("next_mode", "F7 mode"),
        ("next_song", "F8 song"),
        ("stop", "F9 stop"),
        ("last_rec", "F10 last rec"),
        ("record", "F12 record"),
        ("speed_up", "Ctrl+Up speed +"),
        ("speed_down", "Ctrl+Down speed -"),
    ]

    def __init__(
        self,
        bot: Any,
        *,
        translate: Callable[[str], str],
        default_hotkeys: Mapping[str, str],
        button_factory: Callable[[str], QtWidgets.QPushButton],
        save_callback: Callable[[Mapping[str, str]], Any],
        parent: QtWidgets.QWidget | None = None,
    ):
        super().__init__(parent)
        self.bot = bot
        self._translate = translate
        self._default_hotkeys = dict(default_hotkeys)
        self._button_factory = button_factory
        self._save_callback = save_callback
        self._capturing: tuple[str, int] | None = None

        self.setWindowTitle(self._translate("hotkeys.title"))
        self.setMinimumSize(460, 520)
        layout = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(
            [
                self._translate("hotkeys.action"),
                self._translate("hotkeys.key"),
                "",
            ]
        )
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setRowCount(len(self.ACTIONS))

        for row_index, (action, label) in enumerate(self.ACTIONS):
            action_item = QtWidgets.QTableWidgetItem(label)
            action_item.setFlags(
                action_item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable
            )
            self.table.setItem(row_index, 0, action_item)

            key_item = QtWidgets.QTableWidgetItem(
                self.bot.hotkeys.get(action, "")
            )
            key_item.setFlags(key_item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row_index, 1, key_item)

            change_button = self._button_factory(
                self._translate("hotkeys.change")
            )
            change_button.clicked.connect(
                lambda _checked=False, name=action, index=row_index: (
                    self._start_capture(name, index)
                )
            )
            self.table.setCellWidget(row_index, 2, change_button)

        layout.addWidget(self.table)
        self.feedback_label = QtWidgets.QLabel("")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setObjectName("hotkey_feedback")
        layout.addWidget(self.feedback_label)
        controls = QtWidgets.QHBoxLayout()
        reset_button = self._button_factory(self._translate("hotkeys.reset"))
        reset_button.clicked.connect(self._reset)
        controls.addWidget(reset_button)
        controls.addStretch()
        layout.addLayout(controls)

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
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)

    def _start_capture(self, action: str, row: int) -> None:
        self._capturing = (action, row)
        self.feedback_label.setText(self._translate("hotkeys.press"))
        self.grabKeyboard()

    def _conflicting_action(self, action: str, combo: str) -> str | None:
        identity = hotkey_identity(combo)
        if identity is None:
            return None
        labels = dict(self.ACTIONS)
        for other_action, current in self.bot.hotkeys.items():
            if other_action == action or hotkey_identity(current) != identity:
                continue
            return labels.get(other_action, str(other_action))
        return None

    def _show_conflict(self, action: str, combo: str) -> None:
        self.feedback_label.setText(
            self._translate("hotkeys.conflict").format(
                action=self._conflicting_action(action, combo) or action
            )
        )

    def keyPressEvent(self, event) -> None:
        if self._capturing is None:
            super().keyPressEvent(event)
            return

        key = event.key()
        modifiers = event.modifiers()
        parts = []
        if modifiers & QtCore.Qt.KeyboardModifier.ControlModifier:
            parts.append("ctrl")
        if modifiers & QtCore.Qt.KeyboardModifier.AltModifier:
            parts.append("alt")
        if modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier:
            parts.append("shift")

        name = None
        if QtCore.Qt.Key.Key_F1 <= key <= QtCore.Qt.Key.Key_F35:
            name = f"f{key - QtCore.Qt.Key.Key_F1 + 1}"
        elif key == QtCore.Qt.Key.Key_Up:
            name = "up"
        elif key == QtCore.Qt.Key.Key_Down:
            name = "down"
        elif key == QtCore.Qt.Key.Key_Left:
            name = "left"
        elif key == QtCore.Qt.Key.Key_Right:
            name = "right"
        elif key == QtCore.Qt.Key.Key_Space:
            name = "space"
        elif key == QtCore.Qt.Key.Key_Escape:
            self.releaseKeyboard()
            self._capturing = None
            return
        elif QtCore.Qt.Key.Key_A <= key <= QtCore.Qt.Key.Key_Z:
            name = chr(key).lower()
        elif QtCore.Qt.Key.Key_0 <= key <= QtCore.Qt.Key.Key_9:
            name = chr(key)

        if name:
            combo = "+".join(parts + [name]) if parts else name
            action, row = self._capturing
            conflict = self._conflicting_action(action, combo)
            if conflict is not None:
                self._show_conflict(action, combo)
                return
            self.bot.hotkeys[action] = combo
            self.table.item(row, 1).setText(combo)
            self._capturing = None
            self.feedback_label.clear()
            self.releaseKeyboard()

    def _reset(self) -> None:
        self.bot.hotkeys = dict(self._default_hotkeys)
        self.feedback_label.clear()
        for row_index, (action, _label) in enumerate(self.ACTIONS):
            self.table.item(row_index, 1).setText(
                self.bot.hotkeys.get(action, "")
            )

    def accept(self) -> None:
        conflict = self._find_conflict()
        if conflict is not None:
            first, second, combo = conflict
            labels = dict(self.ACTIONS)
            self.feedback_label.setText(
                self._translate("hotkeys.conflict").format(
                    action=labels.get(first, first)
                )
            )
            self.releaseKeyboard()
            self._capturing = None
            return
        self._save_callback(self.bot.hotkeys)
        super().accept()

    def _find_conflict(self) -> tuple[str, str, str] | None:
        seen: dict[tuple[frozenset[str], str], tuple[str, str]] = {}
        for action, _label in self.ACTIONS:
            combo = self.bot.hotkeys.get(action, "")
            identity = hotkey_identity(combo)
            if identity is None:
                continue
            if identity in seen:
                first_action, _first_combo = seen[identity]
                return first_action, action, str(combo)
            seen[identity] = (action, str(combo))
        return None

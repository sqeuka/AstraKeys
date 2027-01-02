from __future__ import annotations

from collections.abc import Callable

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.notes import (
    MIXED_TOKEN_RE,
    TIMED_MARKER,
    is_timed_note_text,
    sanitize_note_text,
)


class SongNotesEditorDialog(QtWidgets.QDialog):
    """Edit a song and jump directly to a selected note."""

    song_saved = QtCore.pyqtSignal(str, int)
    seek_requested = QtCore.pyqtSignal(int)

    def __init__(
        self,
        song: str,
        parent: QtWidgets.QWidget | None = None,
        *,
        translate: Callable[..., str],
    ):
        super().__init__(parent)
        self._translate = translate
        self.setWindowTitle(self._translate("player.edit_notes"))
        self.setMinimumSize(820, 560)
        self._was_timed = str(song or "").startswith(TIMED_MARKER)
        self._source_prefix = len(TIMED_MARKER) if self._was_timed else 0
        source = str(song or "")
        if self._was_timed:
            source = source[len(TIMED_MARKER):]

        root = QtWidgets.QVBoxLayout(self)
        hint = QtWidgets.QLabel(self._translate("player.notes_click_hint"))
        hint.setWordWrap(True)
        hint.setObjectName("status_normal")
        root.addWidget(hint)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.note_list = QtWidgets.QListWidget()
        self.selected_note_offset = 0
        self.note_list.setMinimumWidth(210)
        self.note_list.currentRowChanged.connect(self._seek_selected_note)
        splitter.addWidget(self.note_list)

        self.editor = QtWidgets.QPlainTextEdit()
        self.editor.setPlainText(source)
        splitter.addWidget(self.editor)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

        self.note_count = QtWidgets.QLabel()
        self.note_count.setObjectName("status_normal")
        root.addWidget(self.note_count)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        cancel = QtWidgets.QPushButton(self._translate("ui.cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = QtWidgets.QPushButton(self._translate("player.save_notes"))
        save.setProperty("role", "primary")
        save.clicked.connect(self._save)
        buttons.addWidget(save)
        root.addLayout(buttons)

        self._rebuild_timer = QtCore.QTimer(self)
        self._rebuild_timer.setSingleShot(True)
        self._rebuild_timer.setInterval(250)
        self._rebuild_timer.timeout.connect(self._rebuild_notes_list)
        self.editor.textChanged.connect(self._rebuild_timer.start)
        self._rebuild_notes_list()

    def _rebuild_notes_list(self):
        selected_offset = None
        selected_token = None
        current = self.note_list.currentItem()
        if current is not None:
            selected_offset = current.data(QtCore.Qt.ItemDataRole.UserRole)
            selected_token = current.data(QtCore.Qt.ItemDataRole.UserRole + 1)
        elif self.selected_note_offset:
            # Keep a caller-supplied cursor when there is no visual selection
            # yet (for example, the editor was opened from playback position).
            selected_offset = int(self.selected_note_offset)

        raw_text = self.editor.toPlainText()
        has_timed_prefix = raw_text.startswith(TIMED_MARKER)
        source = raw_text[len(TIMED_MARKER):] if has_timed_prefix else raw_text
        timed_format = (
            self._was_timed
            or has_timed_prefix
            or is_timed_note_text(source)
        )
        if timed_format:
            self._was_timed = True
        self._source_prefix = len(TIMED_MARKER) if timed_format else 0

        self.note_list.blockSignals(True)
        self.note_list.clear()
        display_index = 0
        items = []
        for match in MIXED_TOKEN_RE.finditer(source):
            token = match.group(1)
            if not token:
                continue
            if timed_format and (match.group(4) or "").casefold() == "release":
                continue
            display_index += 1
            offset = self._source_prefix + match.start()
            item = QtWidgets.QListWidgetItem(f"{display_index:04d}   {token[:56]}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, offset)
            item.setData(QtCore.Qt.ItemDataRole.UserRole + 1, token)
            self.note_list.addItem(item)
            items.append(item)

        selected_item = None
        if selected_offset is not None and items:
            matching_tokens = [
                item for item in items
                if selected_token is not None
                and item.data(QtCore.Qt.ItemDataRole.UserRole + 1) == selected_token
            ]
            candidates = matching_tokens or items
            selected_item = min(
                candidates,
                key=lambda item: abs(
                    int(item.data(QtCore.Qt.ItemDataRole.UserRole))
                    - int(selected_offset)
                ),
            )
            self.note_list.setCurrentItem(selected_item)
            self.selected_note_offset = int(
                selected_item.data(QtCore.Qt.ItemDataRole.UserRole)
            )
        else:
            self.selected_note_offset = 0

        self.note_list.blockSignals(False)
        self.note_count.setText(
            self._translate("player.notes_count", count=self.note_list.count())
        )

    def _seek_selected_note(self, row: int):
        if row < 0:
            return
        item = self.note_list.item(row)
        if item is not None:
            offset = item.data(QtCore.Qt.ItemDataRole.UserRole)
            if offset is not None:
                self.selected_note_offset = int(offset)
                self.seek_requested.emit(self.selected_note_offset)

    def _save(self):
        # The debounce timer may still be pending when the user clicks Save.
        # Flush it synchronously so note selection and cursor offsets describe
        # the text that is actually being persisted.
        self._rebuild_timer.stop()
        self._rebuild_notes_list()
        selected_row = self.note_list.currentRow()
        selected_item = self.note_list.currentItem()
        selected_token = (
            selected_item.data(QtCore.Qt.ItemDataRole.UserRole + 1)
            if selected_item is not None
            else None
        )

        content = sanitize_note_text(self.editor.toPlainText())
        content = content.strip() if isinstance(content, str) else ""
        if self._was_timed and content and not content.startswith(TIMED_MARKER):
            content = TIMED_MARKER + content

        is_timed = content.startswith(TIMED_MARKER)
        body = content[len(TIMED_MARKER):] if is_timed else content
        if not body.strip():
            QtWidgets.QMessageBox.warning(
                self,
                self._translate("ui.warning"),
                self._translate("recording.empty"),
            )
            return

        offsets = []
        tokens = []
        for match in MIXED_TOKEN_RE.finditer(body):
            token = match.group(1)
            if not token:
                continue
            if is_timed and (match.group(4) or "").casefold() == "release":
                continue
            offsets.append(match.start())
            tokens.append(token)

        if offsets:
            matching_tokens = [
                index for index, token in enumerate(tokens)
                if selected_token is not None and token == selected_token
            ]
            if matching_tokens:
                selected_index = min(
                    matching_tokens,
                    key=lambda index: abs(index - max(0, selected_row)),
                )
            elif selected_row >= 0:
                selected_index = min(selected_row, len(offsets) - 1)
            else:
                selected_index = 0
            self.selected_note_offset = (
                (len(TIMED_MARKER) if is_timed else 0)
                + offsets[selected_index]
            )
        else:
            self.selected_note_offset = 0

        self.song_saved.emit(content, self.selected_note_offset)
        self.accept()

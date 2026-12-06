from __future__ import annotations

from collections.abc import Callable

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.notes import MIXED_TOKEN_RE, TIMED_MARKER, sanitize_note_text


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
        current = self.note_list.currentItem()
        if current is not None:
            selected_offset = current.data(QtCore.Qt.ItemDataRole.UserRole)
        text = self.editor.toPlainText()
        self.note_list.blockSignals(True)
        self.note_list.clear()
        display_index = 0
        for match in MIXED_TOKEN_RE.finditer(text):
            token = match.group(1)
            if not token:
                continue
            if self._was_timed and (match.group(4) or "").casefold() == "release":
                continue
            display_index += 1
            offset = self._source_prefix + match.start()
            item = QtWidgets.QListWidgetItem(f"{display_index:04d}   {token[:56]}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, offset)
            self.note_list.addItem(item)
            if selected_offset == offset:
                self.note_list.setCurrentItem(item)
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
        content = sanitize_note_text(self.editor.toPlainText()).strip()
        if self._was_timed and not content.startswith(TIMED_MARKER):
            content = TIMED_MARKER + content
        if not content:
            QtWidgets.QMessageBox.warning(
                self,
                self._translate("ui.warning"),
                self._translate("recording.empty"),
            )
            return
        self.song_saved.emit(content, self.selected_note_offset)
        self.accept()

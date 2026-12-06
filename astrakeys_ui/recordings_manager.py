"""Recording library management dialog, isolated from the application entry point."""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from PyQt6 import QtCore, QtGui, QtWidgets

from astrakeys_core.recordings import (
    _allocate_import_filename,
    _read_recordings_archive,
    _safe_archive_filename,
    write_recordings_archive,
)

logger = logging.getLogger("AstraKeys.recordings_manager")


class RecordingManagerBot(Protocol):
    """Application-facing operations required by the recordings dialog."""

    recordings_index: list[dict[str, Any]]
    is_playback: bool

    def load_recording(self, path: str | Path) -> bool: ...

    def start_playback(self) -> None: ...

    def stop_playback(self) -> None: ...

    def preview_recording(self, path: str | Path, *, seconds: float) -> bool: ...

    def save_recordings_index(self) -> bool: ...


class RecordingsManagerDialog(QtWidgets.QDialog):
    def __init__(
        self,
        bot: RecordingManagerBot,
        parent=None,
        *,
        translate: Callable[..., str],
        recordings_dir: str | Path,
        recordings_index_path: str | Path,
        editor_dialog_factory: Callable[..., QtWidgets.QDialog],
        button_factory: Callable[[str], QtWidgets.QPushButton],
    ):
        super().__init__(parent)
        self.bot = bot
        self._tr = translate
        self.recordings_dir = Path(recordings_dir)
        self.recordings_index_path = Path(recordings_index_path)
        self._editor_dialog_factory = editor_dialog_factory
        self._button_factory = button_factory
        self.setWindowTitle(self._tr("recordings.title"))
        self.setMinimumSize(820, 560)
        self.init_ui()

    def init_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        top_row = QtWidgets.QHBoxLayout()
        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setPlaceholderText(self._tr("recordings.search"))
        self._search_timer = QtCore.QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self.refresh_list)
        self.search_input.textChanged.connect(
            lambda _text: self._search_timer.start()
        )
        top_row.addWidget(self.search_input, 1)
        self.sort_combo = QtWidgets.QComboBox()
        self.sort_combo.addItems([
            self._tr("recordings.sort_new"),
            self._tr("recordings.sort_old"),
            self._tr("recordings.sort_az"),
            self._tr("recordings.sort_za"),
            self._tr("recordings.sort_dur"),
            self._tr("recordings.sort_fav"),
        ])
        self.sort_combo.currentIndexChanged.connect(self.refresh_list)
        top_row.addWidget(self.sort_combo)
        layout.addLayout(top_row)

        self.count_label = QtWidgets.QLabel()
        self.count_label.setObjectName("status_normal")
        layout.addWidget(self.count_label)

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setAlternatingRowColors(True)
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.list_widget.currentRowChanged.connect(self._update_action_buttons)
        layout.addWidget(self.list_widget, 1)

        self.action_buttons = []
        action_group = QtWidgets.QGroupBox(self._tr("recordings.actions"))
        action_grid = QtWidgets.QGridLayout(action_group)
        action_grid.setContentsMargins(10, 12, 10, 10)
        action_grid.setHorizontalSpacing(8)
        action_grid.setVerticalSpacing(8)
        action_items = (
            (self._tr("recordings.preview"), self.preview_selected),
            (self._tr("recordings.favorite"), self.toggle_favorite),
            (self._tr("recordings.rename"), self.rename_selected),
            (self._tr("recordings.editor"), self.open_editor),
            (self._tr("recordings.delete"), self.delete_selected),
        )
        for position, (label, slot) in enumerate(action_items):
            button = self._button_factory(label)
            button.setMinimumHeight(34)
            button.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            button.clicked.connect(slot)
            action_grid.addWidget(button, position // 3, position % 3)
            self.action_buttons.append(button)
        layout.addWidget(action_group)

        file_group = QtWidgets.QGroupBox(self._tr("recordings.file_actions"))
        file_grid = QtWidgets.QGridLayout(file_group)
        file_grid.setContentsMargins(10, 12, 10, 10)
        file_grid.setHorizontalSpacing(8)
        file_grid.setVerticalSpacing(8)
        file_items = (
            (self._tr("recordings.export_zip"), self.export_recordings_zip),
            (self._tr("recordings.import_zip"), self.import_recordings_zip),
            (self._tr("recordings.open_folder"), self.open_recordings_folder),
            (self._tr("recordings.clean"), self.clean_non_favorite),
        )
        for position, (label, slot) in enumerate(file_items):
            button = self._button_factory(label)
            button.setMinimumHeight(32)
            button.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            button.clicked.connect(slot)
            file_grid.addWidget(button, position // 2, position % 2)
        layout.addWidget(file_group)

        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.button(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        ).setText(self._tr("ui.close"))
        close_box.rejected.connect(self.reject)
        layout.addWidget(close_box)
        self.refresh_list()

    @staticmethod
    def _safe_duration(value):
        try:
            duration = float(value)
        except (TypeError, ValueError, OverflowError):
            return 0.0
        return duration if math.isfinite(duration) and duration >= 0 else 0.0

    def refresh_list(self):
        selected_file = None
        current = self.list_widget.currentItem() if hasattr(self, "list_widget") else None
        if current is not None:
            selected_file = current.data(QtCore.Qt.ItemDataRole.UserRole)

        query = self.search_input.text().strip().casefold()
        sort_mode = self.sort_combo.currentIndex()
        indexed = [
            (index, entry)
            for index, entry in enumerate(self.bot.recordings_index)
            if isinstance(entry, dict)
        ]
        if query:
            indexed = [
                (index, entry)
                for index, entry in indexed
                if query in str(entry.get("name") or "").casefold()
            ]

        if sort_mode == 0:
            indexed.sort(key=lambda pair: str(pair[1].get("date", "")), reverse=True)
        elif sort_mode == 1:
            indexed.sort(key=lambda pair: str(pair[1].get("date", "")))
        elif sort_mode == 2:
            indexed.sort(key=lambda pair: str(pair[1].get("name", "")).casefold())
        elif sort_mode == 3:
            indexed.sort(
                key=lambda pair: str(pair[1].get("name", "")).casefold(),
                reverse=True,
            )
        elif sort_mode == 4:
            indexed.sort(
                key=lambda pair: self._safe_duration(pair[1].get("duration")),
                reverse=True,
            )
        elif sort_mode == 5:
            indexed.sort(
                key=lambda pair: (
                    not bool(pair[1].get("favorite", False)),
                    str(pair[1].get("date", "")),
                )
            )

        self.list_widget.setUpdatesEnabled(False)
        previous_blocked = self.list_widget.blockSignals(True)
        try:
            self.list_widget.clear()
            labels = []
            for _index, entry in indexed:
                name = str(entry.get("name") or "Untitled")
                date = str(entry.get("date") or "")
                favorite = "★" if entry.get("favorite", False) else "☆"
                duration = self._safe_duration(entry.get("duration"))
                has_midi = bool(entry.get("midi_file"))
                date_label = date[:16].replace("T", " ") if date else ""
                labels.append(
                    f"{favorite}  {'♪' if has_midi else ' '}  {name}   ·   "
                    f"{duration:.1f}s   ·   {date_label}"
                )
            self.list_widget.addItems(labels)
            for row, (_index, entry) in enumerate(indexed):
                self.list_widget.item(row).setData(
                    QtCore.Qt.ItemDataRole.UserRole,
                    str(entry.get("json_file") or ""),
                )
                if selected_file and entry.get("json_file") == selected_file:
                    self.list_widget.setCurrentRow(row)
            self.count_label.setText(
                self._tr("recordings.count", shown=len(indexed), total=len(self.bot.recordings_index))
            )
        finally:
            self.list_widget.blockSignals(previous_blocked)
            self.list_widget.setUpdatesEnabled(True)
        self._update_action_buttons()

    def get_selected_index(self):
        item = self.list_widget.currentItem()
        if item is None:
            return None
        json_file = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if not json_file:
            return None
        for index, entry in enumerate(self.bot.recordings_index):
            if isinstance(entry, dict) and entry.get("json_file") == json_file:
                return index
        return None

    def _update_action_buttons(self, *_args):
        enabled = self.get_selected_index() is not None
        for button in self.action_buttons:
            button.setEnabled(enabled)

    def _entry_path(self, entry):
        filename = _safe_archive_filename(str(entry.get("json_file") or ""), ".json")
        return os.path.join(self.recordings_dir, filename)

    def _delete_entry_files(self, entry):
        for key, extension in (("json_file", ".json"), ("midi_file", ".mid")):
            filename = entry.get(key)
            if not filename:
                continue
            try:
                safe_name = _safe_archive_filename(str(filename), extension)
                path = os.path.join(self.recordings_dir, safe_name)
                if os.path.isfile(path):
                    os.remove(path)
            except (OSError, ValueError) as exc:
                logger.warning("Could not remove recording file %s: %s", filename, exc)

    def _on_item_double_clicked(self, item):
        index = self.get_selected_index()
        if index is None:
            return
        try:
            json_path = self._entry_path(self.bot.recordings_index[index])
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, self._tr("ui.error"), str(exc))
            return
        if not os.path.isfile(json_path):
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.file_missing")
            )
            return
        if self.bot.load_recording(json_path):
            self.bot.start_playback()
            self.accept()

    def preview_selected(self):
        index = self.get_selected_index()
        if index is None:
            return
        if self.bot.is_playback:
            self.bot.stop_playback()
            QtCore.QTimer.singleShot(150, self.preview_selected)
            return
        try:
            json_path = self._entry_path(self.bot.recordings_index[index])
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, self._tr("ui.error"), str(exc))
            return
        if not os.path.isfile(json_path):
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.file_missing")
            )
            return
        if not self.bot.preview_recording(json_path, seconds=5.0):
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.preview_failed")
            )

    def open_editor(self):
        index = self.get_selected_index()
        initial_file = (
            self.bot.recordings_index[index].get("json_file")
            if index is not None
            else None
        )
        self._editor_dialog_factory(
            self.bot, self, initial_json_file=initial_file
        ).exec()
        self.refresh_list()

    def open_recordings_folder(self):
        path = self.recordings_dir
        os.makedirs(path, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path)))

    def rename_selected(self):
        index = self.get_selected_index()
        if index is None:
            return
        entry = self.bot.recordings_index[index]
        new_name, ok = QtWidgets.QInputDialog.getText(
            self,
            self._tr("recordings.rename"),
            self._tr("songs.new_name"),
            text=str(entry.get("name") or ""),
        )
        if not ok or not new_name.strip():
            return
        new_name = new_name.strip()
        existing = {
            str(item.get("name") or "").casefold()
            for item_index, item in enumerate(self.bot.recordings_index)
            if item_index != index
        }
        candidate = new_name
        suffix = 2
        while candidate.casefold() in existing:
            candidate = f"{new_name} ({suffix})"
            suffix += 1
        previous = entry.get("name")
        entry["name"] = candidate
        if not self.bot.save_recordings_index():
            entry["name"] = previous
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.index_save_failed")
            )
        self.refresh_list()

    def toggle_favorite(self):
        index = self.get_selected_index()
        if index is None:
            return
        entry = self.bot.recordings_index[index]
        previous = bool(entry.get("favorite", False))
        entry["favorite"] = not previous
        if not self.bot.save_recordings_index():
            entry["favorite"] = previous
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.index_save_failed")
            )
        self.refresh_list()

    def delete_selected(self):
        index = self.get_selected_index()
        if index is None:
            return
        entry = self.bot.recordings_index[index]
        reply = QtWidgets.QMessageBox.question(
            self,
            self._tr("ui.confirm"),
            self._tr("recordings.confirm_delete", name=entry.get("name")),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        removed = self.bot.recordings_index.pop(index)
        if not self.bot.save_recordings_index():
            self.bot.recordings_index.insert(index, removed)
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.index_save_failed")
            )
            return
        self._delete_entry_files(removed)
        self.refresh_list()

    def clean_non_favorite(self):
        removed = [
            entry for entry in self.bot.recordings_index
            if not entry.get("favorite", False)
        ]
        if not removed:
            return
        reply = QtWidgets.QMessageBox.question(
            self,
            self._tr("ui.confirm"),
            self._tr("recordings.confirm_clean", n=len(removed)),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        old_index = self.bot.recordings_index
        self.bot.recordings_index = [
            entry for entry in old_index if entry.get("favorite", False)
        ]
        if not self.bot.save_recordings_index():
            self.bot.recordings_index = old_index
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.index_save_failed")
            )
            return
        for entry in removed:
            self._delete_entry_files(entry)
        self.refresh_list()

    def export_recordings_zip(self):
        if not self.bot.recordings_index:
            QtWidgets.QMessageBox.information(
                self, self._tr("ui.info"), self._tr("recordings.empty_export")
            )
            return
        downloads = os.path.expanduser("~/Downloads")
        if not os.path.isdir(downloads):
            downloads = os.getcwd()
        file_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            self._tr("recordings.export_zip"),
            os.path.join(downloads, "AstraKeys_recordings.zip"),
            self._tr("file.zip"),
        )
        if not file_path:
            return
        try:
            write_recordings_archive(file_path, self.recordings_index_path, self.recordings_dir)
            QtWidgets.QMessageBox.information(
                self, self._tr("ui.done"), self._tr("recordings.exported", path=file_path)
            )
        except Exception as exc:  # noqa: BLE001 - present archive/export failures in the UI.
            QtWidgets.QMessageBox.critical(self, self._tr("ui.error"), str(exc))

    def import_recordings_zip(self):
        downloads = os.path.expanduser("~/Downloads")
        if not os.path.isdir(downloads):
            downloads = os.getcwd()
        file_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, self._tr("recordings.import_zip"), downloads, self._tr("file.zip")
        )
        if not file_path:
            return

        created_files = []
        old_index = list(self.bot.recordings_index)
        try:
            os.makedirs(self.recordings_dir, exist_ok=True)
            imported = _read_recordings_archive(file_path)
            used_files = {
                name.casefold() for name in os.listdir(self.recordings_dir)
            }
            used_titles = {
                str(entry.get("name", "")).casefold()
                for entry in self.bot.recordings_index
            }
            new_entries = []
            pending_files = []

            for recording in imported:
                title = recording["name"]
                candidate_title = title
                suffix = 2
                while candidate_title.casefold() in used_titles:
                    candidate_title = f"{title} ({suffix})"
                    suffix += 1
                used_titles.add(candidate_title.casefold())

                json_file = _allocate_import_filename(
                    recording["json_original"], used_files
                )
                pending_files.append((
                    os.path.join(self.recordings_dir, json_file),
                    recording["json_bytes"],
                ))

                midi_file = None
                if recording["midi_bytes"] is not None and recording["midi_original"]:
                    midi_file = _allocate_import_filename(
                        recording["midi_original"], used_files
                    )
                    pending_files.append((
                        os.path.join(self.recordings_dir, midi_file),
                        recording["midi_bytes"],
                    ))

                new_entries.append({
                    "name": candidate_title,
                    "json_file": json_file,
                    "midi_file": midi_file,
                    "date": recording["date"],
                    "favorite": recording["favorite"],
                    "duration": recording["duration"],
                })

            for destination, payload in pending_files:
                with open(destination, "xb") as output:
                    output.write(payload)
                created_files.append(destination)

            self.bot.recordings_index.extend(new_entries)
            if not self.bot.save_recordings_index():
                self.bot.recordings_index = old_index
                raise OSError(self._tr("recordings.index_save_failed"))

            self.refresh_list()
            QtWidgets.QMessageBox.information(
                self, self._tr("ui.done"), self._tr("recordings.import_ok", n=len(new_entries))
            )
        except Exception as exc:  # noqa: BLE001 - roll back every partial archive import.
            self.bot.recordings_index = old_index
            for path in created_files:
                try:
                    os.remove(path)
                except OSError:
                    pass
            QtWidgets.QMessageBox.critical(self, self._tr("ui.error"), str(exc))

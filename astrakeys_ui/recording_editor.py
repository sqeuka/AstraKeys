"""Pair-aware recording editor dialog with injected application dependencies."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from PyQt6 import QtCore, QtWidgets

logger = logging.getLogger("AstraKeys.recording_editor_dialog")


class RecordingEditorOperations(Protocol):
    """Domain operations required by the editor, supplied by the app layer."""

    delete_recording_note: Callable[..., list[dict[str, Any]]]
    edit_recording_note: Callable[..., list[dict[str, Any]]]
    finalize_recording_events: Callable[..., list[dict[str, Any]]]
    normalize_recording_events: Callable[..., list[dict[str, Any]]]
    pair_recording_events: Callable[..., dict[int, int]]
    quantize_recording_events: Callable[..., list[dict[str, Any]]]
    reconstruct_legacy_recording_events: Callable[..., list[dict[str, Any]]]
    shift_recording_events: Callable[..., list[dict[str, Any]]]


class RecordingEditorBot(Protocol):
    """Playback and recording operations consumed by the editor."""

    recordings_index: list[dict[str, Any]]
    is_playback: bool
    playback_events: list[dict[str, Any]]
    _preview_active: bool

    def stop_playback(self) -> None: ...

    def start_playback(self, limit_seconds: float | None = None) -> None: ...

    def update_recording_events(
        self, json_filename: str, events: list[dict[str, Any]]
    ) -> bool: ...

    def save_recording_events(
        self, name: str, events: list[dict[str, Any]]
    ) -> str | None: ...


class RecordingEditorDialog(QtWidgets.QDialog):
    """Pair-aware recording editor with safe undo, preview and save operations."""

    def __init__(
        self,
        bot: RecordingEditorBot,
        parent=None,
        initial_json_file=None,
        *,
        translate: Callable[..., str],
        recordings_dir: str | Path,
        button_factory: Callable[[str], QtWidgets.QPushButton],
        safe_filename: Callable[[object, str], str],
        operations: RecordingEditorOperations,
    ):
        super().__init__(parent)
        self.bot = bot
        self._tr = translate
        self.recordings_dir = Path(recordings_dir)
        self._button_factory = button_factory
        self._safe_filename = safe_filename
        self._operations = operations
        self.initial_json_file = initial_json_file
        self.setWindowTitle(self._tr("editor.title"))
        self.setMinimumSize(940, 680)
        self.resize(1080, 760)
        self._entries = list(self.bot.recordings_index)
        self._working_events = None
        self._original_events = None
        self._active_json_file = None
        self._undo_stack = []
        self._redo_stack = []
        self._note_rows = []
        self._note_indices = []
        self._working_pairs = {}
        self._note_page_size = 500
        self._note_page = 0
        self._loading_details = False
        self._dirty = False
        self.init_ui()

    def init_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._edit_tab(), self._tr("editor.title"))
        self.tabs.addTab(self._concat_tab(), self._tr("editor.concat"))
        root.addWidget(self.tabs, 1)

        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.button(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        ).setText(self._tr("ui.close"))
        close_box.rejected.connect(self.reject)
        root.addWidget(close_box)

        self._on_edit_changed(self.edit_combo.currentIndex())

    def reject(self):
        if getattr(self, "_dirty", False):
            action = self._ask_dirty_action()
            if action == "cancel":
                return
        super().reject()

    def _edit_tab(self):
        page = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(page)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        self.edit_combo = QtWidgets.QComboBox()
        self.edit_combo.setMinimumWidth(280)
        self._fill_combo(self.edit_combo)
        if self.initial_json_file:
            requested_index = self.edit_combo.findData(self.initial_json_file)
            if requested_index >= 0:
                self.edit_combo.setCurrentIndex(requested_index)
        self.edit_combo.currentIndexChanged.connect(self._on_edit_changed)
        header.addWidget(self.edit_combo, 1)

        self.edit_info = QtWidgets.QLabel("—")
        self.edit_info.setObjectName("status_normal")
        header.addWidget(self.edit_info)
        root.addLayout(header)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.notes_list = QtWidgets.QListWidget()
        self.notes_list.setMinimumWidth(300)
        self.notes_list.setAlternatingRowColors(True)
        self.notes_list.currentRowChanged.connect(self._on_note_selected)
        splitter.addWidget(self.notes_list)

        detail_panel = QtWidgets.QWidget()
        detail = QtWidgets.QFormLayout(detail_panel)
        detail.setContentsMargins(12, 8, 4, 8)
        detail.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)

        self.key_edit = QtWidgets.QLineEdit()
        self.key_edit.setMaxLength(64)
        self.key_edit.setPlaceholderText(self._tr("editor.key_placeholder"))
        detail.addRow(self._tr("editor.key"), self.key_edit)

        self.start_spin = QtWidgets.QDoubleSpinBox()
        self.start_spin.setRange(0.0, 86400.0)
        self.start_spin.setDecimals(3)
        self.start_spin.setSingleStep(0.01)
        self.start_spin.setSuffix(" s")
        detail.addRow(self._tr("editor.start"), self.start_spin)

        self.duration_label = QtWidgets.QLabel("—")
        self.duration_label.setObjectName("status_normal")
        detail.addRow(self._tr("editor.duration"), self.duration_label)

        self.apply_note_btn = self._button_factory(self._tr("editor.apply_note"))
        self.apply_note_btn.setProperty("role", "primary")
        self.apply_note_btn.clicked.connect(self._apply_note_edit)
        detail.addRow(self.apply_note_btn)

        self.note_help = QtWidgets.QLabel(self._tr("editor.note_help"))
        self.note_help.setWordWrap(True)
        self.note_help.setObjectName("status_normal")
        detail.addRow(self.note_help)
        detail_panel.setMinimumWidth(250)
        splitter.addWidget(detail_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, 1)

        self.notes_count = QtWidgets.QLabel()
        self.notes_count.setObjectName("status_normal")
        root.addWidget(self.notes_count)

        notes_page_row = QtWidgets.QHBoxLayout()
        self.notes_page_previous = self._button_factory(self._tr("editor.page_previous"))
        self.notes_page_previous.clicked.connect(self._previous_note_page)
        notes_page_row.addWidget(self.notes_page_previous)
        self.notes_page_label = QtWidgets.QLabel()
        self.notes_page_label.setObjectName("status_normal")
        self.notes_page_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        notes_page_row.addWidget(self.notes_page_label, 1)
        self.notes_page_next = self._button_factory(self._tr("editor.page_next"))
        self.notes_page_next.clicked.connect(self._next_note_page)
        notes_page_row.addWidget(self.notes_page_next)
        root.addLayout(notes_page_row)

        history_row = QtWidgets.QHBoxLayout()
        self.undo_btn = self._button_factory(self._tr("editor.undo"))
        self.undo_btn.clicked.connect(self._undo)
        history_row.addWidget(self.undo_btn)
        self.redo_btn = self._button_factory(self._tr("editor.redo"))
        self.redo_btn.clicked.connect(self._redo)
        history_row.addWidget(self.redo_btn)
        self.preview_btn = self._button_factory(self._tr("editor.preview"))
        self.preview_btn.clicked.connect(self._preview_working)
        history_row.addWidget(self.preview_btn)
        history_row.addStretch()

        self.delete_note_btn = self._button_factory(self._tr("editor.delete_note"))
        self.delete_note_btn.setProperty("role", "danger")
        self.delete_note_btn.clicked.connect(self._delete_note)
        history_row.addWidget(self.delete_note_btn)

        self.save_as_btn = self._button_factory(self._tr("editor.save_as_new"))
        self.save_as_btn.clicked.connect(self._save_as_new)
        history_row.addWidget(self.save_as_btn)

        self.save_changes_btn = self._button_factory(self._tr("editor.save_changes"))
        self.save_changes_btn.setProperty("role", "primary")
        self.save_changes_btn.clicked.connect(self._save_changes)
        history_row.addWidget(self.save_changes_btn)
        root.addLayout(history_row)

        edit_tools = QtWidgets.QGroupBox(self._tr("editor.timing_tools"))
        timing_layout = QtWidgets.QHBoxLayout(edit_tools)
        timing_layout.addWidget(QtWidgets.QLabel(self._tr("editor.offset")))
        self.offset_spin = QtWidgets.QDoubleSpinBox()
        self.offset_spin.setRange(-3600.0, 3600.0)
        self.offset_spin.setDecimals(3)
        self.offset_spin.setSingleStep(0.01)
        self.offset_spin.setSuffix(" s")
        timing_layout.addWidget(self.offset_spin)

        self.offset_btn = self._button_factory(self._tr("editor.apply_offset"))
        self.offset_btn.clicked.connect(self._apply_offset)
        timing_layout.addWidget(self.offset_btn)

        timing_layout.addSpacing(12)
        timing_layout.addWidget(QtWidgets.QLabel(self._tr("editor.quantize")))
        self.quantize_combo = QtWidgets.QComboBox()
        self.quantize_combo.addItems(["1/4", "1/8", "1/16", "1/32"])
        timing_layout.addWidget(self.quantize_combo)

        self.quantize_btn = self._button_factory(self._tr("editor.quantize_btn"))
        self.quantize_btn.clicked.connect(self._apply_quantize)
        timing_layout.addWidget(self.quantize_btn)
        root.addWidget(edit_tools)

        return page

    def _concat_tab(self):
        page = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(page)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        root.addWidget(QtWidgets.QLabel(self._tr("editor.first")))
        self.cat_combo_a = QtWidgets.QComboBox()
        self._fill_combo(self.cat_combo_a)
        root.addWidget(self.cat_combo_a)

        root.addWidget(QtWidgets.QLabel(self._tr("editor.second")))
        self.cat_combo_b = QtWidgets.QComboBox()
        self._fill_combo(self.cat_combo_b)
        root.addWidget(self.cat_combo_b)

        gap_row = QtWidgets.QHBoxLayout()
        gap_row.addWidget(QtWidgets.QLabel(self._tr("editor.gap")))
        self.cat_gap = QtWidgets.QDoubleSpinBox()
        self.cat_gap.setRange(0.0, 30.0)
        self.cat_gap.setDecimals(3)
        self.cat_gap.setSingleStep(0.05)
        self.cat_gap.setValue(0.3)
        self.cat_gap.setSuffix(" s")
        gap_row.addWidget(self.cat_gap, 1)
        root.addLayout(gap_row)

        concat = self._button_factory(self._tr("editor.concat_btn"))
        concat.setProperty("role", "primary")
        concat.clicked.connect(self._save_concatenated)
        root.addWidget(concat)
        root.addStretch()
        return page

    def _fill_combo(self, combo):
        selected = combo.currentData()
        was_blocked = combo.blockSignals(True)
        try:
            combo.clear()
            for entry in self._entries:
                json_file = str(entry.get("json_file") or "")
                if not json_file:
                    continue
                duration = self._safe_duration(entry.get("duration"))
                combo.addItem(
                    f"{entry.get('name', '?')}  ·  {duration:.1f}s",
                    json_file,
                )
            if selected:
                index = combo.findData(selected)
                if index >= 0:
                    combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(was_blocked)

    @staticmethod
    def _safe_duration(value):
        try:
            duration = float(value)
        except (TypeError, ValueError, OverflowError):
            return 0.0
        return duration if math.isfinite(duration) and duration >= 0 else 0.0

    def _load_events(self, json_file):
        try:
            safe_name = self._safe_filename(
                Path(str(json_file)).name, ".json"
            )
            path = self.recordings_dir / safe_name
            if not path.is_file():
                return None
            with open(path, "r", encoding="utf-8") as source:
                data = json.load(source)
            if not isinstance(data, dict):
                return None
            events = self._operations.reconstruct_legacy_recording_events(data.get("events", []))
            if not events:
                return None
            return self._operations.finalize_recording_events(
                events,
                max(event["time"] for event in events),
            )
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Editor could not load recording %s: %s", json_file, exc)
            return None

    def _ask_dirty_action(self):
        if not self._dirty:
            return "discard"
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(self._tr("editor.unsaved_title"))
        box.setText(self._tr("editor.unsaved_text"))
        save_button = box.addButton(
            self._tr("editor.save_changes"),
            QtWidgets.QMessageBox.ButtonRole.AcceptRole,
        )
        discard_button = box.addButton(
            self._tr("editor.discard"),
            QtWidgets.QMessageBox.ButtonRole.DestructiveRole,
        )
        box.addButton(
            self._tr("ui.cancel"),
            QtWidgets.QMessageBox.ButtonRole.RejectRole,
        )
        box.setDefaultButton(save_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_button:
            return "save" if self._save_changes() else "cancel"
        if clicked is discard_button:
            return "discard"
        return "cancel"

    def _on_edit_changed(self, index):
        if not hasattr(self, "_active_json_file"):
            return
        requested_file = self.edit_combo.itemData(index) if index >= 0 else None
        if self._dirty:
            action = self._ask_dirty_action()
            if action == "cancel":
                previous = self.edit_combo.findData(self._active_json_file)
                self.edit_combo.blockSignals(True)
                self.edit_combo.setCurrentIndex(previous)
                self.edit_combo.blockSignals(False)
                return
            requested_index = self.edit_combo.findData(requested_file)
            if requested_index >= 0:
                self.edit_combo.blockSignals(True)
                self.edit_combo.setCurrentIndex(requested_index)
                self.edit_combo.blockSignals(False)

        json_file = requested_file
        if not json_file:
            self._active_json_file = None
            self._working_events = None
            self._original_events = None
            self._dirty = False
            self._refresh_note_list()
            return

        events = self._load_events(json_file)
        if events is None:
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.file_missing")
            )
            self._active_json_file = None
            self._working_events = None
            self._original_events = None
            self._dirty = False
            self._refresh_note_list()
            return

        self._active_json_file = json_file
        self._note_page = 0
        self._working_events = [dict(event) for event in events]
        self._original_events = [dict(event) for event in events]
        self._undo_stack = []
        self._redo_stack = []
        self._dirty = False
        self._refresh_note_list()

    def _push_undo(self):
        if self._working_events is None:
            return
        self._undo_stack.append([dict(event) for event in self._working_events])
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_undo_buttons()

    def _mark_dirty(self):
        self._dirty = self._working_events != self._original_events
        self.save_changes_btn.setEnabled(self._dirty)
        self._update_undo_buttons()

    def _update_undo_buttons(self):
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.redo_btn.setEnabled(bool(self._redo_stack))
        self.delete_note_btn.setEnabled(
            self.notes_list.currentRow() >= 0 if hasattr(self, "notes_list") else False
        )
        self.apply_note_btn.setEnabled(
            self.notes_list.currentRow() >= 0 if hasattr(self, "notes_list") else False
        )
        self.preview_btn.setEnabled(bool(self._working_events))
        self.save_as_btn.setEnabled(bool(self._working_events))

    def _refresh_note_list(self, preserve_index=None):
        """Rebuild the event pairing cache, then render only the current page."""
        if not hasattr(self, "notes_list"):
            return
        if preserve_index is None:
            current = self.notes_list.currentItem()
            if current is not None:
                preserve_index = current.data(QtCore.Qt.ItemDataRole.UserRole)

        events = self._working_events or []
        self._working_pairs = self._operations.pair_recording_events(events) if events else {}
        self._note_indices = [
            index
            for index, event in enumerate(events)
            if event["action"] == "press" or index not in self._working_pairs
        ]
        self._note_total = len(self._note_indices)
        self._note_press_count = sum(
            event["action"] == "press" for event in events
        )
        self._recording_duration = max(
            (event["time"] for event in events), default=0.0
        )

        if preserve_index is not None and preserve_index >= 0:
            try:
                selected_position = self._note_indices.index(preserve_index)
            except ValueError:
                selected_position = None
            if selected_position is not None:
                self._note_page = selected_position // self._note_page_size

        self._render_note_page(preserve_index)

    def _render_note_page(self, preserve_index=None):
        """Render a bounded page using the cached note/event index."""
        events = self._working_events or []
        pairs = self._working_pairs
        page_count = max(
            1,
            (self._note_total + self._note_page_size - 1)
            // self._note_page_size,
        )
        self._note_page = max(0, min(self._note_page, page_count - 1))
        page_start = self._note_page * self._note_page_size
        page_indices = self._note_indices[
            page_start:page_start + self._note_page_size
        ]

        self._note_rows = []
        self.notes_list.setUpdatesEnabled(False)
        blocked = self.notes_list.blockSignals(True)
        try:
            self.notes_list.clear()
            for page_offset, index in enumerate(page_indices):
                event = events[index]
                start = event["time"]
                note_number = page_start + page_offset + 1
                partner_index = pairs.get(index)

                if event["action"] == "press" and partner_index is not None:
                    duration = max(
                        0.0, events[partner_index]["time"] - start
                    )
                    label = self._tr(
                        "editor.note_row",
                        number=note_number,
                        start=start,
                        duration=duration,
                        key=event["key"],
                    )
                elif event["action"] == "press":
                    label = self._tr(
                        "editor.note_unclosed",
                        number=note_number,
                        start=start,
                        key=event["key"],
                    )
                else:
                    label = self._tr(
                        "editor.note_unpaired_release",
                        number=note_number,
                        start=start,
                        key=event["key"],
                    )

                item = QtWidgets.QListWidgetItem(label)
                item.setData(QtCore.Qt.ItemDataRole.UserRole, index)
                self.notes_list.addItem(item)
                self._note_rows.append(index)
                if preserve_index == index:
                    self.notes_list.setCurrentItem(item)
        finally:
            self.notes_list.blockSignals(blocked)
            self.notes_list.setUpdatesEnabled(True)

        self.notes_count.setText(
            self._tr(
                "editor.notes_count_detail",
                notes=self._note_press_count,
                events=len(events),
                duration=self._recording_duration,
            )
        )
        self.notes_page_label.setText(
            self._tr(
                "editor.page_label",
                page=self._note_page + 1,
                pages=page_count,
                first=page_start + 1 if self._note_total else 0,
                last=page_start + len(page_indices),
                total=self._note_total,
            )
        )
        self.notes_page_previous.setEnabled(self._note_page > 0)
        self.notes_page_next.setEnabled(self._note_page + 1 < page_count)
        self.edit_info.setText(
            self._tr("editor.modified") if self._dirty else self._tr("editor.saved_state")
        )
        self._on_note_selected(self.notes_list.currentRow())
        self._mark_dirty()
        self._update_undo_buttons()

    def _previous_note_page(self):
        if self._note_page <= 0:
            return
        self._note_page -= 1
        self._render_note_page(preserve_index=-1)

    def _next_note_page(self):
        page_count = max(
            1,
            (self._note_total + self._note_page_size - 1)
            // self._note_page_size,
        )
        if self._note_page + 1 >= page_count:
            return
        self._note_page += 1
        self._render_note_page(preserve_index=-1)

    def _selected_event_index(self):
        row = self.notes_list.currentRow()
        if 0 <= row < len(self._note_rows):
            return self._note_rows[row]
        return None

    def _on_note_selected(self, row):
        if row < 0 or row >= len(self._note_rows) or not self._working_events:
            self._loading_details = True
            try:
                self.key_edit.clear()
                self.start_spin.setValue(0.0)
                self.duration_label.setText("—")
            finally:
                self._loading_details = False
            self._update_undo_buttons()
            return

        index = self._note_rows[row]
        event = self._working_events[index]
        pairs = self._working_pairs
        press_index = index
        if event["action"] == "release" and index in pairs:
            press_index = pairs[index]
        selected = self._working_events[press_index]
        release_index = pairs.get(press_index)
        duration = (
            self._working_events[release_index]["time"] - selected["time"]
            if release_index is not None
            else 0.0
        )
        self._loading_details = True
        try:
            self.key_edit.setText(selected["key"])
            self.start_spin.setValue(selected["time"])
            self.duration_label.setText(
                self._tr("editor.duration_seconds", duration=max(0.0, duration))
                if release_index is not None
                else self._tr("editor.note_unclosed_short")
            )
        finally:
            self._loading_details = False
        self._update_undo_buttons()

    def _apply_note_edit(self):
        if self._loading_details or not self._working_events:
            return
        index = self._selected_event_index()
        if index is None:
            return
        key = self.key_edit.text().strip()
        try:
            updated = self._operations.edit_recording_note(
                self._working_events,
                index,
                new_key=key,
                new_start_time=self.start_spin.value(),
            )
        except (TypeError, ValueError, IndexError) as exc:
            QtWidgets.QMessageBox.warning(self, self._tr("ui.warning"), str(exc))
            return
        if updated == self._working_events:
            return
        self._push_undo()
        self._working_events = updated
        self._refresh_note_list(preserve_index=index)

    def _delete_note(self):
        if not self._working_events:
            return
        index = self._selected_event_index()
        if index is None:
            return
        self._push_undo()
        try:
            self._working_events = self._operations.delete_recording_note(
                self._working_events, index
            )
        except (IndexError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, self._tr("ui.warning"), str(exc))
            return
        self._refresh_note_list()

    def _undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append([dict(event) for event in self._working_events])
        self._working_events = self._undo_stack.pop()
        self._refresh_note_list()

    def _redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append([dict(event) for event in self._working_events])
        self._working_events = self._redo_stack.pop()
        self._refresh_note_list()

    def _apply_offset(self):
        if not self._working_events:
            return
        try:
            updated = self._operations.shift_recording_events(
                self._working_events, self.offset_spin.value()
            )
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, self._tr("ui.warning"), str(exc))
            return
        if updated == self._working_events:
            return
        self._push_undo()
        self._working_events = updated
        self._refresh_note_list()

    def _apply_quantize(self):
        if not self._working_events:
            return
        grids = {
            "1/4": 0.25,
            "1/8": 0.125,
            "1/16": 0.0625,
            "1/32": 0.03125,
        }
        grid = grids.get(self.quantize_combo.currentText(), 0.125)
        try:
            updated = self._operations.quantize_recording_events(self._working_events, grid)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, self._tr("ui.warning"), str(exc))
            return
        if updated == self._working_events:
            return
        self._push_undo()
        self._working_events = updated
        self._refresh_note_list()

    def _preview_working(self):
        if not self._working_events:
            return
        if self.bot.is_playback:
            self.bot.stop_playback()
            QtCore.QTimer.singleShot(150, self._preview_working)
            return
        events = self._operations.finalize_recording_events(
            self._working_events,
            max(event["time"] for event in self._working_events),
        )
        if not events:
            return
        self.bot.playback_events = events
        self.bot._preview_active = True
        self.bot.start_playback(limit_seconds=10.0)

    def _save_changes(self):
        if not self._working_events or not self._active_json_file:
            return False
        if not self._dirty:
            return True
        if not self.bot.update_recording_events(
            self._active_json_file, self._working_events
        ):
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("editor.save_failed")
            )
            return False

        self._entries = list(self.bot.recordings_index)
        self._original_events = [dict(event) for event in self._working_events]
        self._dirty = False
        self._fill_combo(self.edit_combo)
        index = self.edit_combo.findData(self._active_json_file)
        self.edit_combo.blockSignals(True)
        self.edit_combo.setCurrentIndex(index)
        self.edit_combo.blockSignals(False)
        self._refresh_note_list()
        return True

    def _save_as_new(self):
        if not self._working_events:
            return
        current = self._entries[self.edit_combo.currentIndex()]
        default_name = f"{current.get('name', 'Recording')} (edited)"
        name, ok = QtWidgets.QInputDialog.getText(
            self, self._tr("editor.save_as_new"), self._tr("songs.new_name"), text=default_name
        )
        if not ok or not name.strip():
            return
        saved = self.bot.save_recording_events(
            name.strip(), self._working_events
        )
        if not saved:
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("editor.save_failed")
            )
            return
        self._entries = list(self.bot.recordings_index)
        new_entry = next(
            (
                entry for entry in reversed(self._entries)
                if entry.get("name") == saved
            ),
            None,
        )
        if new_entry:
            self._active_json_file = new_entry["json_file"]
            self._original_events = [dict(event) for event in self._working_events]
            self._dirty = False
            self._undo_stack.clear()
            self._redo_stack.clear()
            self._fill_combo(self.edit_combo)
            self.edit_combo.blockSignals(True)
            self.edit_combo.setCurrentIndex(
                self.edit_combo.findData(self._active_json_file)
            )
            self.edit_combo.blockSignals(False)
            self._refresh_note_list()

    def _save_concatenated(self):
        first_file = self.cat_combo_a.currentData()
        second_file = self.cat_combo_b.currentData()
        if not first_file or not second_file:
            return
        first = self._load_events(first_file)
        second = self._load_events(second_file)
        if not first or not second:
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("recordings.file_missing")
            )
            return

        first_end = max(event["time"] for event in first)
        second_start = min(event["time"] for event in second)
        desired_start = first_end + self.cat_gap.value()
        shifted = self._operations.shift_recording_events(
            second, desired_start - second_start
        )
        merged = self._operations.normalize_recording_events(first + shifted)

        first_entry = next(
            entry for entry in self._entries
            if entry.get("json_file") == first_file
        )
        second_entry = next(
            entry for entry in self._entries
            if entry.get("json_file") == second_file
        )
        default_name = (
            f"{first_entry.get('name', 'A')} + {second_entry.get('name', 'B')}"
        )
        name, ok = QtWidgets.QInputDialog.getText(
            self, self._tr("editor.save_as_new"), self._tr("songs.new_name"), text=default_name
        )
        if not ok or not name.strip():
            return
        saved = self.bot.save_recording_events(name.strip(), merged)
        if not saved:
            QtWidgets.QMessageBox.warning(
                self, self._tr("ui.error"), self._tr("editor.save_failed")
            )
            return
        self._entries = list(self.bot.recordings_index)
        self._fill_combo(self.edit_combo)
        self._fill_combo(self.cat_combo_a)
        self._fill_combo(self.cat_combo_b)
        new_json = next(
            (
                entry["json_file"]
                for entry in self._entries
                if entry.get("name") == saved
            ),
            None,
        )
        if new_json:
            self.edit_combo.setCurrentIndex(
                self.edit_combo.findData(new_json)
            )

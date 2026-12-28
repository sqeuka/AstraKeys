"""Visual piano keyboard and piano-roll composition workspace."""

from __future__ import annotations

import copy
import math
from bisect import bisect_right

from PyQt6 import QtCore, QtGui, QtWidgets

from astrakeys_core.composition import (
    serialize_composition,
    validate_no_same_key_overlaps,
)
from astrakeys_core.notes import ROBLOX_KEYS, SHARP_ALIASES, key_to_midi


def _piano_entries():
    entries = []
    seen = set()
    for key in ROBLOX_KEYS:
        pitch = key_to_midi(key)
        if pitch is None or key in seen:
            continue
        seen.add(key)
        is_black = (key.isalpha() and key.isupper()) or key in SHARP_ALIASES
        entries.append((key, pitch, is_black))
    return sorted(entries, key=lambda item: (item[1], item[2], item[0]))


class PianoKeyboardWidget(QtWidgets.QWidget):
    """Scrollable, mouse-playable keyboard labelled with AstraKeys key bindings."""

    key_clicked = QtCore.pyqtSignal(str, object)

    WHITE_WIDTH = 26
    BLACK_WIDTH = 16
    KEY_HEIGHT = 104

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries = _piano_entries()
        self._white = [entry for entry in self._entries if not entry[2]]
        self._white_positions = {
            key: index * self.WHITE_WIDTH
            for index, (key, _pitch, _black) in enumerate(self._white)
        }
        white_pitches = [pitch for _key, pitch, _black in self._white]
        self._black_rects = {}
        for key, pitch, is_black in self._entries:
            if not is_black:
                continue
            index = max(0, bisect_right(white_pitches, pitch - 1) - 1)
            x = (index + 1) * self.WHITE_WIDTH - self.BLACK_WIDTH // 2
            self._black_rects[key] = QtCore.QRectF(
                x, 0, self.BLACK_WIDTH, self.KEY_HEIGHT * 0.66
            )
        self.setMinimumSize(self.sizeHint())
        self.setMouseTracking(True)

    def sizeHint(self):
        return QtCore.QSize(
            max(1, len(self._white) * self.WHITE_WIDTH),
            self.KEY_HEIGHT + 2,
        )

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self.palette().color(QtGui.QPalette.ColorRole.Window))
        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)
        for index, (key, _pitch, _black) in enumerate(self._white):
            x = index * self.WHITE_WIDTH
            rect = QtCore.QRectF(x, 0, self.WHITE_WIDTH, self.KEY_HEIGHT)
            painter.setBrush(QtGui.QColor("#f4f3ef"))
            painter.setPen(QtGui.QPen(QtGui.QColor("#8d929c"), 1))
            painter.drawRoundedRect(rect, 2, 2)
            painter.setPen(QtGui.QColor("#4a4e57"))
            painter.drawText(
                QtCore.QRectF(x, self.KEY_HEIGHT - 22, self.WHITE_WIDTH, 16),
                QtCore.Qt.AlignmentFlag.AlignCenter,
                key,
            )
        for key, rect in self._black_rects.items():
            painter.setBrush(QtGui.QColor("#252a35"))
            painter.setPen(QtGui.QPen(QtGui.QColor("#10131a"), 1))
            painter.drawRoundedRect(rect, 2, 2)
            painter.setPen(QtGui.QColor("#f0f2f7"))
            painter.drawText(
                QtCore.QRectF(rect.x(), rect.bottom() - 19, rect.width(), 14),
                QtCore.Qt.AlignmentFlag.AlignCenter,
                key,
            )
        painter.end()

    def mousePressEvent(self, event):
        position = event.position()
        for key, rect in self._black_rects.items():
            if rect.contains(position):
                self.key_clicked.emit(key, event.modifiers())
                event.accept()
                return
        index = int(position.x() // self.WHITE_WIDTH)
        if 0 <= index < len(self._white) and position.y() <= self.KEY_HEIGHT:
            key = self._white[index][0]
            self.key_clicked.emit(key, event.modifiers())
            event.accept()
            return
        super().mousePressEvent(event)


class PianoRollWidget(QtWidgets.QWidget):
    """Scrollable piano-roll canvas displaying notes as timed coloured blocks."""

    note_selected = QtCore.pyqtSignal(int)
    notes_selected = QtCore.pyqtSignal(object, int)
    note_drag_started = QtCore.pyqtSignal(int)
    note_dragged = QtCore.pyqtSignal(int, float, str)
    notes_dragged = QtCore.pyqtSignal(object)
    note_drag_finished = QtCore.pyqtSignal()
    step_selected = QtCore.pyqtSignal(float)

    LEFT = 54
    TOP = 30
    STEP_WIDTH = 52
    ROW_HEIGHT = 15

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries = _piano_entries()
        self.notes = []
        self._note_order = []
        self._note_starts = []
        self._max_note_duration = 0.0
        self.selected_index = -1
        self.selected_indices = set()
        self.next_step = 0
        self.steps = 16
        self.snap_beats = 0.25
        self._rows = {
            key: index
            for index, (key, _pitch, _black) in enumerate(
                sorted(self.entries, key=lambda item: item[1], reverse=True)
            )
        }
        self._ordered_keys = list(self._rows)
        self._drag_context = None
        self._drag_changed = False
        self.setMouseTracking(True)
        self._refresh_size()

    def _refresh_size(self):
        used_steps = max(
            [16.0]
            + [
                float(note["start"]) + float(note["duration"])
                for note in self.notes
            ]
            + [float(self.next_step)]
        )
        self.steps = min(max(16, math.ceil(used_steps)), 100_001)
        self.setMinimumSize(
            self.LEFT + self.steps * self.STEP_WIDTH + 8,
            self.TOP + len(self._ordered_keys) * self.ROW_HEIGHT + 8,
        )
        self.resize(self.minimumSizeHint())

    def set_composition(
        self,
        notes,
        next_step,
        selected_index=-1,
        selected_indices=None,
    ):
        self.notes = list(notes)
        self._note_order = sorted(
            (
                float(note["start"]),
                index,
                float(note["duration"]),
            )
            for index, note in enumerate(self.notes)
        )
        self._note_starts = [entry[0] for entry in self._note_order]
        self._max_note_duration = max(
            (entry[2] for entry in self._note_order),
            default=0.0,
        )
        self.next_step = max(0.0, float(next_step))
        self.selected_index = int(selected_index)
        if selected_indices is None:
            selected_indices = (
                [self.selected_index]
                if 0 <= self.selected_index < len(self.notes)
                else []
            )
        self.selected_indices = {
            int(index)
            for index in selected_indices
            if 0 <= int(index) < len(self.notes)
        }
        self._refresh_size()
        self.update()

    def set_snap_beats(self, snap_beats):
        value = float(snap_beats)
        if not math.isfinite(value) or not 0 < value <= 1:
            raise ValueError("snap grid must be between 0 and 1 beat")
        self.snap_beats = value
        self.update()

    def _snap_beat(self, beat, *, direction="nearest"):
        units = float(beat) / self.snap_beats
        if direction == "ceil":
            units = math.ceil(units - 1e-9)
        else:
            units = round(units)
        return round(units * self.snap_beats, 6)

    def minimumSizeHint(self):
        return QtCore.QSize(
            self.LEFT + self.steps * self.STEP_WIDTH + 8,
            self.TOP + len(self._ordered_keys) * self.ROW_HEIGHT + 8,
        )

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        background = self.palette().color(QtGui.QPalette.ColorRole.Base)
        painter.fillRect(self.rect(), background)
        accent = self.palette().color(QtGui.QPalette.ColorRole.Highlight)

        for row, key in enumerate(self._ordered_keys):
            y = self.TOP + row * self.ROW_HEIGHT
            if row % 2 == 0:
                painter.fillRect(
                    QtCore.QRectF(0, y, self.width(), self.ROW_HEIGHT),
                    self.palette().color(QtGui.QPalette.ColorRole.AlternateBase),
                )
            painter.setPen(self.palette().color(QtGui.QPalette.ColorRole.Text))
            painter.drawText(
                QtCore.QRectF(2, y, self.LEFT - 8, self.ROW_HEIGHT),
                QtCore.Qt.AlignmentFlag.AlignVCenter
                | QtCore.Qt.AlignmentFlag.AlignRight,
                key,
            )
            painter.setPen(QtGui.QPen(self.palette().color(QtGui.QPalette.ColorRole.Mid), 1))
            painter.drawLine(self.LEFT, int(y), self.width(), int(y))

        subdivisions_per_beat = max(1, round(1.0 / self.snap_beats))
        clip = event.rect()
        visible_left = max(self.LEFT, clip.left())
        visible_right = min(self.width(), clip.right())
        first_subdivision = max(
            0,
            math.floor(
                (visible_left - self.LEFT)
                * subdivisions_per_beat
                / self.STEP_WIDTH
            ),
        )
        last_subdivision = min(
            self.steps * subdivisions_per_beat,
            math.ceil(
                (visible_right - self.LEFT)
                * subdivisions_per_beat
                / self.STEP_WIDTH
            ),
        )
        for subdivision in range(first_subdivision, last_subdivision + 1):
            beat = subdivision / subdivisions_per_beat
            x = self.LEFT + beat * self.STEP_WIDTH
            is_beat = subdivision % subdivisions_per_beat == 0
            is_bar = subdivision % (subdivisions_per_beat * 4) == 0
            color = (
                accent
                if is_bar
                else self.palette().color(QtGui.QPalette.ColorRole.Mid)
            )
            pen = QtGui.QPen(
                color,
                2 if is_bar else 1,
                QtCore.Qt.PenStyle.SolidLine
                if is_beat else QtCore.Qt.PenStyle.DotLine,
            )
            painter.setPen(pen)
            painter.drawLine(int(x), self.TOP, int(x), self.height())
            if is_bar and beat < self.steps:
                painter.drawText(
                    QtCore.QRectF(x + 3, 2, 45, 22),
                    QtCore.Qt.AlignmentFlag.AlignLeft
                    | QtCore.Qt.AlignmentFlag.AlignVCenter,
                    str(int(beat // 4) + 1),
                )

        playhead_x = self.LEFT + self.next_step * self.STEP_WIDTH
        painter.setPen(QtGui.QPen(accent, 2, QtCore.Qt.PenStyle.DashLine))
        painter.drawLine(int(playhead_x), self.TOP, int(playhead_x), self.height())

        visible_start_beat = max(
            0.0,
            (clip.left() - self.LEFT) / self.STEP_WIDTH,
        )
        visible_end_beat = max(
            visible_start_beat,
            (clip.right() - self.LEFT) / self.STEP_WIDTH,
        )
        first_note = bisect_right(
            self._note_starts,
            visible_start_beat - self._max_note_duration - 1e-9,
        )
        last_note = bisect_right(self._note_starts, visible_end_beat)
        for _start, index, _duration in self._note_order[first_note:last_note]:
            note = self.notes[index]
            row = self._rows.get(note["key"])
            if row is None:
                continue
            x = self.LEFT + float(note["start"]) * self.STEP_WIDTH + 2
            y = self.TOP + row * self.ROW_HEIGHT + 2
            width = max(8.0, float(note["duration"]) * self.STEP_WIDTH - 4)
            rect = QtCore.QRectF(x, y, width, self.ROW_HEIGHT - 4)
            fill = QtGui.QColor(accent)
            if index in self.selected_indices:
                fill = fill.lighter(145)
            painter.setPen(QtGui.QPen(fill.darker(125), 1))
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 3, 3)

        painter.end()

    def mousePressEvent(self, event):
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        point = event.position()
        x = point.x()
        y = point.y()
        step = self._snap_beat((x - self.LEFT) / self.STEP_WIDTH)
        if step >= self.steps:
            step = max(0.0, float(self.steps - 1))

        selected = -1
        clicked_beat = max(0.0, (x - self.LEFT) / self.STEP_WIDTH)
        first_note = bisect_right(
            self._note_starts,
            clicked_beat - self._max_note_duration - 1e-9,
        )
        last_note = bisect_right(self._note_starts, clicked_beat + 1e-9)
        for _start, index, _duration in reversed(
            self._note_order[first_note:last_note]
        ):
            note = self.notes[index]
            row = self._rows.get(note["key"])
            if row is None:
                continue
            left = self.LEFT + float(note["start"]) * self.STEP_WIDTH
            right = left + float(note["duration"]) * self.STEP_WIDTH
            top = self.TOP + row * self.ROW_HEIGHT
            bottom = top + self.ROW_HEIGHT
            if left <= x <= right and top <= y <= bottom:
                selected = index
                break

        control_pressed = bool(
            event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier
        )
        if selected >= 0 and control_pressed:
            indices = set(self.selected_indices)
            if selected in indices:
                indices.remove(selected)
            else:
                indices.add(selected)
            primary = (
                selected
                if selected in indices
                else (max(indices) if indices else -1)
            )
            self._drag_context = None
            self._drag_changed = False
            self.notes_selected.emit(sorted(indices), primary)
        elif selected >= 0:
            if selected not in self.selected_indices:
                self.note_selected.emit(selected)
                selected_indices = [selected]
            else:
                selected_indices = sorted(self.selected_indices)
                if selected != self.selected_index:
                    self.notes_selected.emit(selected_indices, selected)
            self._drag_context = (
                selected_indices,
                point,
                [
                    (
                        index,
                        float(self.notes[index]["start"]),
                        str(self.notes[index]["key"]),
                    )
                    for index in selected_indices
                ],
            )
            self._drag_changed = False
        elif x >= self.LEFT:
            self._drag_context = None
            self.step_selected.emit(step)
        event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_context is None or not (
            event.buttons() & QtCore.Qt.MouseButton.LeftButton
        ):
            super().mouseMoveEvent(event)
            return
        indices, origin, original_notes = self._drag_context
        point = event.position()
        beat_delta = self._snap_beat(
            (point.x() - origin.x()) / self.STEP_WIDTH
        )
        row_delta = round((point.y() - origin.y()) / self.ROW_HEIGHT)

        is_group_drag = len(original_notes) > 1
        if is_group_drag:
            earliest_start = min(start for _index, start, _key in original_notes)
            beat_delta = max(
                beat_delta,
                self._snap_beat(-earliest_start, direction="ceil"),
            )
            top_limit = -min(
                self._rows.get(key, 0) for _index, _start, key in original_notes
            )
            bottom_limit = min(
                len(self._ordered_keys) - 1 - self._rows.get(key, 0)
                for _index, _start, key in original_notes
            )
            row_delta = max(top_limit, min(bottom_limit, row_delta))

        updates = []
        for index, original_start, original_key in original_notes:
            original_row = self._rows.get(original_key, 0)
            target_row = max(
                0,
                min(len(self._ordered_keys) - 1, original_row + row_delta),
            )
            moved_start = max(0.0, original_start + beat_delta)
            new_start = (
                round(moved_start, 6)
                if is_group_drag
                else self._snap_beat(moved_start)
            )
            new_key = self._ordered_keys[target_row]
            current = self.notes[index]
            if (
                abs(new_start - float(current["start"])) >= 0.001
                or new_key != current["key"]
            ):
                updates.append((index, new_start, new_key))

        if not updates:
            return
        if not self._drag_changed:
            self.note_drag_started.emit(indices[0])
            self._drag_changed = True
        if len(indices) == 1:
            index, start, key = updates[0]
            self.note_dragged.emit(index, start, key)
        else:
            self.notes_dragged.emit(updates)

    def mouseReleaseEvent(self, event):
        self._drag_context = None
        self._drag_changed = False
        self.note_drag_finished.emit()
        super().mouseReleaseEvent(event)


class CompositionEditorWidget(QtWidgets.QWidget):
    """Create songs from clickable piano keys and a visual timed-note grid."""

    composition_created = QtCore.pyqtSignal(str, str)
    save_midi_requested = QtCore.pyqtSignal(object, int, str)

    def __init__(self, *, translate, parent=None):
        super().__init__(parent)
        self._tr = translate
        self.notes = []
        self.next_step = 0
        self.selected_index = -1
        self.selected_indices = []
        self._undo_stack = []
        self._redo_stack = []
        self._clipboard = None
        self._syncing_duration = False
        self._drag_in_progress = False
        self._drag_snapshot_saved = False
        self._build_ui()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(8)

        self.heading_label = QtWidgets.QLabel(self._tr("composer.title"))
        self.heading_label.setObjectName("section_label")
        root.addWidget(self.heading_label)

        header = QtWidgets.QHBoxLayout()
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setPlaceholderText(self._tr("composer.name_placeholder"))
        self.name_edit.setText(self._tr("composer.default_name"))
        self._default_name = self.name_edit.text()
        header.addWidget(self.name_edit, 1)
        self.tempo_caption = QtWidgets.QLabel(self._tr("composer.tempo"))
        header.addWidget(self.tempo_caption)
        self.bpm_spin = QtWidgets.QSpinBox()
        self.bpm_spin.setRange(20, 400)
        self.bpm_spin.setValue(120)
        self.bpm_spin.setSuffix(" BPM")
        self.bpm_spin.setFixedWidth(92)
        header.addWidget(self.bpm_spin)
        self.duration_caption = QtWidgets.QLabel(self._tr("composer.duration"))
        header.addWidget(self.duration_caption)
        self.duration_spin = QtWidgets.QDoubleSpinBox()
        self.duration_spin.setRange(0.125, 4.0)
        self.duration_spin.setDecimals(3)
        self.duration_spin.setSingleStep(0.25)
        self.duration_spin.setValue(1.0)
        self.duration_spin.setSuffix(
            " доли" if self._tr("composer.duration") == "Длительность" else " beat"
        )
        self.duration_spin.setFixedWidth(92)
        self.duration_spin.valueChanged.connect(
            self._apply_selected_duration
        )
        header.addWidget(self.duration_spin)
        root.addLayout(header)

        self.keyboard_scroll = QtWidgets.QScrollArea()
        self.keyboard_scroll.setWidgetResizable(False)
        self.keyboard_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.keyboard_scroll.setFixedHeight(124)
        self.keyboard = PianoKeyboardWidget()
        self.keyboard_scroll.setWidget(self.keyboard)
        self.keyboard.key_clicked.connect(self._add_from_keyboard)
        root.addWidget(self.keyboard_scroll)

        self.keyboard_hint = QtWidgets.QLabel(self._tr("composer.keyboard_hint"))
        self.keyboard_hint.setObjectName("status_normal")
        self.keyboard_hint.setWordWrap(True)
        root.addWidget(self.keyboard_hint)

        roll_header = QtWidgets.QHBoxLayout()
        self.roll_title = QtWidgets.QLabel(self._tr("composer.roll_title"))
        self.roll_title.setObjectName("section_label")
        roll_header.addWidget(self.roll_title)
        self.grid_caption = QtWidgets.QLabel(self._tr("composer.grid"))
        roll_header.addWidget(self.grid_caption)
        self.grid_combo = QtWidgets.QComboBox()
        for label, beats in (
            ("1/4", 1.0),
            ("1/8", 0.5),
            ("1/16", 0.25),
            ("1/32", 0.125),
        ):
            self.grid_combo.addItem(label, beats)
        self.grid_combo.setCurrentIndex(2)
        self.grid_combo.setFixedWidth(76)
        roll_header.addWidget(self.grid_combo)
        self.playhead_label = QtWidgets.QLabel(self._tr("composer.step", step=1))
        self.playhead_label.setObjectName("status_normal")
        roll_header.addStretch(1)
        roll_header.addWidget(self.playhead_label)
        root.addLayout(roll_header)

        self.roll_scroll = QtWidgets.QScrollArea()
        self.roll_scroll.setWidgetResizable(False)
        self.roll_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.roll_scroll.setMinimumHeight(250)
        self.roll = PianoRollWidget()
        self.roll_scroll.setWidget(self.roll)
        self.grid_combo.currentIndexChanged.connect(self._change_grid)
        self._change_grid(self.grid_combo.currentIndex())
        self.roll.note_selected.connect(self._select_note)
        self.roll.notes_selected.connect(self._select_notes)
        self.roll.note_drag_started.connect(self._begin_note_drag)
        self.roll.note_dragged.connect(self._move_note)
        self.roll.notes_dragged.connect(self._move_notes)
        self.roll.note_drag_finished.connect(self._end_note_drag)
        self.roll.step_selected.connect(self._select_step)
        root.addWidget(self.roll_scroll, 1)

        tools = QtWidgets.QHBoxLayout()
        self.undo_btn = QtWidgets.QPushButton(self._tr("composer.undo"))
        self.undo_btn.clicked.connect(self.undo)
        tools.addWidget(self.undo_btn)
        self.redo_btn = QtWidgets.QPushButton(self._tr("composer.redo"))
        self.redo_btn.clicked.connect(self.redo)
        tools.addWidget(self.redo_btn)
        self.copy_btn = QtWidgets.QPushButton(self._tr("composer.copy"))
        self.copy_btn.clicked.connect(self.copy_selected)
        tools.addWidget(self.copy_btn)
        self.paste_btn = QtWidgets.QPushButton(self._tr("composer.paste"))
        self.paste_btn.clicked.connect(self.paste_note)
        tools.addWidget(self.paste_btn)
        self.delete_btn = QtWidgets.QPushButton(self._tr("composer.delete_note"))
        self.delete_btn.clicked.connect(self.delete_selected)
        tools.addWidget(self.delete_btn)
        self.clear_btn = QtWidgets.QPushButton(self._tr("composer.clear"))
        self.clear_btn.clicked.connect(self.clear)
        tools.addWidget(self.clear_btn)
        self.quantize_btn = QtWidgets.QPushButton(self._tr("composer.quantize"))
        self.quantize_btn.setToolTip(self._tr("composer.quantize_tooltip"))
        self.quantize_btn.clicked.connect(self.quantize_notes)
        tools.addWidget(self.quantize_btn)
        tools.addStretch(1)
        self.save_midi_btn = QtWidgets.QPushButton(self._tr("composer.save_midi"))
        self.save_midi_btn.clicked.connect(self.save_midi)
        tools.addWidget(self.save_midi_btn)
        self.create_btn = QtWidgets.QPushButton(self._tr("composer.add_to_playlist"))
        self.create_btn.setProperty("role", "primary")
        self.create_btn.clicked.connect(self.create_song)
        tools.addWidget(self.create_btn)
        root.addLayout(tools)

        self.status_label = QtWidgets.QLabel(self._tr("composer.empty"))
        self.status_label.setObjectName("status_normal")
        root.addWidget(self.status_label)
        self._render()

    def _change_grid(self, _index):
        snap_beats = self.grid_combo.currentData()
        if snap_beats is None:
            return
        snap_beats = float(snap_beats)
        self.roll.set_snap_beats(snap_beats)
        self.duration_spin.setSingleStep(snap_beats)
        self.quantize_btn.setToolTip(self._tr("composer.quantize_tooltip"))

    def quantize_notes(self):
        """Snap selected notes, or the whole composition when nothing is selected."""
        if not self.notes:
            return False

        selected = sorted({
            int(index)
            for index in self.selected_indices
            if 0 <= int(index) < len(self.notes)
        })
        indices = selected or list(range(len(self.notes)))
        candidate = copy.deepcopy(self.notes)
        changed = []
        for index in indices:
            snapped = self.roll._snap_beat(
                max(0.0, float(candidate[index]["start"]))
            )
            if abs(snapped - float(candidate[index]["start"])) >= 1e-6:
                candidate[index]["start"] = snapped
                changed.append(index)

        if not changed:
            self.status_label.setText(self._tr("composer.quantize_unchanged"))
            return False

        try:
            validate_no_same_key_overlaps(candidate)
        except ValueError:
            self.status_label.setText(self._tr("composer.same_key_overlap"))
            return False

        self._snapshot()
        self.notes = candidate
        if self.selected_index in changed:
            self.next_step = float(self.notes[self.selected_index]["start"])
        self._render()
        self.status_label.setText(
            self._tr("composer.quantized", count=len(changed))
        )
        return True

    def _capture_history_state(self):
        selected_duration = (
            float(self.notes[self.selected_index]["duration"])
            if 0 <= self.selected_index < len(self.notes)
            else float(self.duration_spin.value())
        )
        return (
            copy.deepcopy(self.notes),
            float(self.next_step),
            int(self.selected_index),
            list(self.selected_indices),
            selected_duration,
        )

    def _restore_history_state(self, state):
        notes, next_step, selected_index, selected_indices, duration = state
        self.notes = notes
        self.next_step = max(0.0, float(next_step))
        self.selected_index = (
            int(selected_index)
            if 0 <= int(selected_index) < len(self.notes)
            else -1
        )
        self.selected_indices = sorted({
            int(index)
            for index in selected_indices
            if 0 <= int(index) < len(self.notes)
        })
        if self.selected_index not in self.selected_indices:
            self.selected_index = (
                self.selected_indices[-1] if self.selected_indices else -1
            )
        self._syncing_duration = True
        self.duration_spin.setValue(float(duration))
        self._syncing_duration = False

    def _snapshot(self):
        self._undo_stack.append(self._capture_history_state())
        if len(self._undo_stack) > 100:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _add_from_keyboard(self, key, modifiers):
        note = {
            "key": key,
            "start": self.roll._snap_beat(self.next_step),
            "duration": float(self.duration_spin.value()),
        }
        candidate = [*self.notes, note]
        try:
            validate_no_same_key_overlaps(candidate)
        except ValueError:
            self.status_label.setText(self._tr("composer.same_key_overlap"))
            return

        self._snapshot()
        self.notes.append(note)
        if not (modifiers & QtCore.Qt.KeyboardModifier.ControlModifier):
            self.next_step = round(note["start"] + 1.0, 6)
        self.selected_index = len(self.notes) - 1
        self.selected_indices = [self.selected_index]
        self._render()
        self.status_label.setText(
            self._tr("composer.note_added", key=key, step=self.next_step + 1)
        )

    def _select_note(self, index):
        self._select_notes([int(index)], int(index))

    def _select_notes(self, indices, primary_index=-1):
        self.selected_indices = sorted({
            int(index)
            for index in indices
            if 0 <= int(index) < len(self.notes)
        })
        self.selected_index = (
            int(primary_index)
            if int(primary_index) in self.selected_indices
            else (self.selected_indices[-1] if self.selected_indices else -1)
        )
        if 0 <= self.selected_index < len(self.notes):
            selected_note = self.notes[self.selected_index]
            self.next_step = float(selected_note["start"])
            self._syncing_duration = True
            self.duration_spin.setValue(float(selected_note["duration"]))
            self._syncing_duration = False
        self._render()

    def _apply_selected_duration(self, duration):
        if (
            self._syncing_duration
            or len(self.selected_indices) > 1
            or not 0 <= self.selected_index < len(self.notes)
        ):
            return
        if abs(
            float(self.notes[self.selected_index]["duration"]) - float(duration)
        ) < 0.001:
            return
        candidate = copy.deepcopy(self.notes)
        candidate[self.selected_index]["duration"] = float(duration)
        try:
            validate_no_same_key_overlaps(candidate)
        except ValueError:
            self._syncing_duration = True
            self.duration_spin.setValue(
                float(self.notes[self.selected_index]["duration"])
            )
            self._syncing_duration = False
            self.status_label.setText(self._tr("composer.same_key_overlap"))
            return

        self._snapshot()
        self.notes[self.selected_index]["duration"] = float(duration)
        self._render()

    def _begin_note_drag(self, _index):
        self._drag_in_progress = True
        self._drag_snapshot_saved = False

    def _end_note_drag(self):
        self._drag_in_progress = False
        self._drag_snapshot_saved = False

    def _move_note(self, index, start, key):
        self._move_notes([(int(index), float(start), str(key))])

    def _move_notes(self, updates):
        candidate = copy.deepcopy(self.notes)
        changed = False
        for index, start, key in updates:
            index = int(index)
            if not 0 <= index < len(candidate):
                return
            new_start = self.roll._snap_beat(max(0.0, float(start)))
            new_key = str(key)
            if (
                abs(new_start - float(candidate[index]["start"])) >= 0.001
                or new_key != candidate[index]["key"]
            ):
                candidate[index]["start"] = new_start
                candidate[index]["key"] = new_key
                changed = True
        if not changed:
            return
        try:
            validate_no_same_key_overlaps(candidate)
        except ValueError:
            self.status_label.setText(self._tr("composer.same_key_overlap"))
            return

        if self._drag_in_progress:
            if not self._drag_snapshot_saved:
                self._snapshot()
                self._drag_snapshot_saved = True
        else:
            self._snapshot()

        self.notes = candidate
        if self.selected_index in {
            int(index) for index, _start, _key in updates
        }:
            self.next_step = float(self.notes[self.selected_index]["start"])
            self._syncing_duration = True
            self.duration_spin.setValue(
                float(self.notes[self.selected_index]["duration"])
            )
            self._syncing_duration = False
        self._render()

    def _select_step(self, step):
        self.next_step = self.roll._snap_beat(max(0.0, float(step)))
        self.selected_index = -1
        self.selected_indices = []
        self._render()

    def undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append(self._capture_history_state())
        self._restore_history_state(self._undo_stack.pop())
        self._render()

    def redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append(self._capture_history_state())
        if len(self._undo_stack) > 100:
            self._undo_stack.pop(0)
        self._restore_history_state(self._redo_stack.pop())
        self._render()

    def copy_selected(self):
        selected = [
            index for index in self.selected_indices
            if 0 <= index < len(self.notes)
        ]
        if not selected and 0 <= self.selected_index < len(self.notes):
            selected = [self.selected_index]
        if not selected:
            self.status_label.setText(self._tr("composer.select_note_to_copy"))
            return

        ordered = sorted(
            selected,
            key=lambda index: (
                float(self.notes[index]["start"]),
                index,
            ),
        )
        if len(ordered) == 1:
            self._clipboard = copy.deepcopy(self.notes[ordered[0]])
            self.status_label.setText(self._tr("composer.note_copied"))
        else:
            base_start = min(float(self.notes[index]["start"]) for index in ordered)
            self._clipboard = [
                {
                    "key": self.notes[index]["key"],
                    "offset": round(float(self.notes[index]["start"]) - base_start, 6),
                    "duration": float(self.notes[index]["duration"]),
                }
                for index in ordered
            ]
            self.status_label.setText(
                self._tr("composer.notes_copied", count=len(ordered))
            )
        self._render()

    def paste_note(self):
        if self._clipboard is None:
            self.status_label.setText(self._tr("composer.clipboard_empty"))
            return

        if isinstance(self._clipboard, list):
            clipboard_notes = copy.deepcopy(self._clipboard)
        else:
            clipboard_notes = [
                {
                    "key": self._clipboard["key"],
                    "offset": 0.0,
                    "duration": float(self._clipboard["duration"]),
                }
            ]

        selected = [
            index for index in self.selected_indices
            if 0 <= index < len(self.notes)
        ]
        if not selected and 0 <= self.selected_index < len(self.notes):
            selected = [self.selected_index]
        if selected:
            selection_end = max(
                float(self.notes[index]["start"])
                + float(self.notes[index]["duration"])
                for index in selected
            )
            start = self.roll._snap_beat(
                max(float(self.next_step), selection_end),
                direction="ceil",
            )
        else:
            start = self.roll._snap_beat(max(0.0, float(self.next_step)))

        pasted_notes = [
            {
                "key": note["key"],
                "start": round(start + float(note["offset"]), 6),
                "duration": float(note["duration"]),
            }
            for note in clipboard_notes
        ]
        candidate = [*self.notes, *pasted_notes]
        try:
            validate_no_same_key_overlaps(candidate)
        except ValueError:
            self.status_label.setText(self._tr("composer.same_key_overlap"))
            return

        self._snapshot()
        first_index = len(self.notes)
        self.notes = candidate
        self.selected_indices = list(
            range(first_index, first_index + len(pasted_notes))
        )
        self.selected_index = self.selected_indices[-1]
        end = max(
            float(note["start"]) + float(note["duration"])
            for note in pasted_notes
        )
        self.next_step = round(max(start + 1.0, end), 6)
        self._syncing_duration = True
        self.duration_spin.setValue(
            float(self.notes[self.selected_index]["duration"])
        )
        self._syncing_duration = False
        self._render()
        if len(pasted_notes) == 1:
            note = pasted_notes[0]
            self.status_label.setText(
                self._tr(
                    "composer.note_pasted",
                    key=note["key"],
                    step=self.next_step + 1,
                )
            )
        else:
            self.status_label.setText(
                self._tr("composer.notes_pasted", count=len(pasted_notes))
            )

    def delete_selected(self):
        selected = sorted({
            index
            for index in self.selected_indices
            if 0 <= index < len(self.notes)
        }, reverse=True)
        if not selected and 0 <= self.selected_index < len(self.notes):
            selected = [self.selected_index]
        if not selected:
            return
        self._snapshot()
        for index in selected:
            self.notes.pop(index)
        self.selected_index = -1
        self.selected_indices = []
        self._render()

    def clear(self):
        if not self.notes:
            return
        self._snapshot()
        self.notes.clear()
        self.next_step = 0
        self.selected_index = -1
        self.selected_indices = []
        self._render()
        self.status_label.setText(self._tr("composer.empty"))

    def _render(self):
        self.roll.set_composition(
            self.notes,
            self.next_step,
            self.selected_index,
            self.selected_indices,
        )
        self.roll_scroll.ensureVisible(
            int(self.roll.LEFT + self.next_step * self.roll.STEP_WIDTH),
            self.roll.TOP,
            self.roll.STEP_WIDTH,
            self.roll.ROW_HEIGHT,
        )
        self.playhead_label.setText(
            self._tr("composer.step", step=self.next_step + 1)
        )
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.redo_btn.setEnabled(bool(self._redo_stack))
        has_selection = bool(self.selected_indices) or (
            0 <= self.selected_index < len(self.notes)
        )
        self.copy_btn.setEnabled(has_selection)
        self.paste_btn.setEnabled(self._clipboard is not None)
        self.delete_btn.setEnabled(has_selection)
        self.clear_btn.setEnabled(bool(self.notes))
        self.quantize_btn.setEnabled(bool(self.notes))
        self.duration_spin.setEnabled(len(self.selected_indices) <= 1)

    def retranslate(self):
        current_default = self.name_edit.text() == self._default_name
        self.heading_label.setText(self._tr("composer.title"))
        self.tempo_caption.setText(self._tr("composer.tempo"))
        self.duration_caption.setText(self._tr("composer.duration"))
        self.duration_spin.setSuffix(
            " доли" if self._tr("composer.duration") == "Длительность" else " beat"
        )
        self.name_edit.setPlaceholderText(self._tr("composer.name_placeholder"))
        if current_default:
            self.name_edit.setText(self._tr("composer.default_name"))
        self._default_name = self._tr("composer.default_name")
        self.keyboard_hint.setText(self._tr("composer.keyboard_hint"))
        self.roll_title.setText(self._tr("composer.roll_title"))
        self.grid_caption.setText(self._tr("composer.grid"))
        self.quantize_btn.setText(self._tr("composer.quantize"))
        self.quantize_btn.setToolTip(self._tr("composer.quantize_tooltip"))
        self.undo_btn.setText(self._tr("composer.undo"))
        self.redo_btn.setText(self._tr("composer.redo"))
        self.copy_btn.setText(self._tr("composer.copy"))
        self.paste_btn.setText(self._tr("composer.paste"))
        self.delete_btn.setText(self._tr("composer.delete_note"))
        self.clear_btn.setText(self._tr("composer.clear"))
        self.save_midi_btn.setText(self._tr("composer.save_midi"))
        self.create_btn.setText(self._tr("composer.add_to_playlist"))
        if not self.notes:
            self.status_label.setText(self._tr("composer.empty"))
        self._render()

    def save_midi(self):
        if not self.notes:
            self.status_label.setText(self._tr("composer.empty"))
            return
        name = self.name_edit.text().strip() or self._tr("composer.default_name")
        filename, _selected_filter = QtWidgets.QFileDialog.getSaveFileName(
            self,
            self._tr("composer.save_midi"),
            f"{name}.mid",
            self._tr("composer.midi_filter"),
        )
        if not filename:
            return
        if not filename.casefold().endswith(".mid"):
            filename += ".mid"
        self.save_midi_requested.emit(
            copy.deepcopy(self.notes),
            int(self.bpm_spin.value()),
            filename,
        )

    def create_song(self):
        name = self.name_edit.text().strip() or self._tr("composer.default_name")
        try:
            content = serialize_composition(self.notes, bpm=self.bpm_spin.value())
        except (TypeError, ValueError) as exc:
            self.status_label.setText(str(exc))
            return
        if not content:
            self.status_label.setText(self._tr("composer.empty"))
            return
        self.composition_created.emit(content, name)
        self.status_label.setText(
            self._tr("composer.created", name=name, count=len(self.notes))
        )

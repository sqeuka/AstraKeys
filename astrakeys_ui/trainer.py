"""Compact visual trainer for learning AstraKeys song fragments."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.trainer import TrainerSession, extract_practice_notes


class TrainerNotesOverlay(QtWidgets.QWidget):
    """Small always-on-top, non-activating view of the notes currently required."""

    def __init__(self, parent, *, translate):
        flags = (
            QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
            | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(parent, flags)
        self._tr = translate
        self.setObjectName("trainer_notes_overlay")
        self.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True
        )
        self.setMinimumWidth(360)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        panel = QtWidgets.QFrame()
        panel.setObjectName("trainer_notes_overlay_panel")
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        self.title_label = QtWidgets.QLabel(self._tr("trainer.overlay_title"))
        self.title_label.setObjectName("trainer_overlay_title")
        header.addWidget(self.title_label, 1)
        close_button = QtWidgets.QPushButton("×")
        close_button.setFixedSize(26, 26)
        close_button.setToolTip(self._tr("ui.close"))
        close_button.clicked.connect(self.hide)
        header.addWidget(close_button)
        layout.addLayout(header)

        self.current_caption = QtWidgets.QLabel(
            self._tr("trainer.overlay_current")
        )
        self.current_caption.setObjectName("trainer_overlay_caption")
        layout.addWidget(self.current_caption)

        self.current_label = QtWidgets.QLabel("—")
        self.current_label.setObjectName("trainer_overlay_current")
        self.current_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.current_label)

        self.groups_layout = QtWidgets.QHBoxLayout()
        self.groups_layout.setSpacing(6)
        layout.addLayout(self.groups_layout)

        self.upcoming_caption = QtWidgets.QLabel(
            self._tr("trainer.overlay_upcoming")
        )
        self.upcoming_caption.setObjectName("trainer_overlay_caption")
        layout.addWidget(self.upcoming_caption)

        self.upcoming_layout = QtWidgets.QHBoxLayout()
        self.upcoming_layout.setSpacing(6)
        layout.addLayout(self.upcoming_layout)
        root.addWidget(panel)

        self.setStyleSheet(
            "#trainer_notes_overlay_panel {"
            "background: palette(window); border: 1px solid palette(mid);"
            "border-radius: 12px;}"
            "#trainer_overlay_title { font-weight: 700; color: palette(highlight); }"
            "#trainer_overlay_caption { color: palette(mid); font-size: 9pt; }"
            "#trainer_overlay_current { font-size: 24pt; font-weight: 800;"
            "padding: 4px;}"
        )

    @staticmethod
    def _clear(layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def update_note(self, note, group_index, pending_keys, upcoming):
        if note is None:
            self.current_label.setText("✓")
            self._clear(self.groups_layout)
            self._clear(self.upcoming_layout)
            return

        self.current_label.setText(note.label)
        self._clear(self.groups_layout)
        for index, (modifiers, keys) in enumerate(note.modifier_groups):
            modifier_label = "+".join(
                name.title()
                for name in ("ctrl", "shift", "alt")
                if name in modifiers
            ) or "—"
            pressed = [key for key in keys if key in pending_keys]
            key_label = "".join(keys)
            if pressed:
                key_label += " ✓"
            chip = QtWidgets.QLabel(f"{modifier_label} · {key_label}")
            chip.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            chip.setMinimumHeight(28)
            if index == group_index:
                chip.setStyleSheet(
                    "background: palette(highlight); color: palette(highlighted-text);"
                    "border-radius: 7px; padding: 4px 8px; font-weight: 700;"
                )
            else:
                chip.setStyleSheet(
                    "background: palette(alternate-base); border-radius: 7px;"
                    "padding: 4px 8px;"
                )
            self.groups_layout.addWidget(chip)
        self._clear(self.upcoming_layout)
        for note_item in upcoming[:5]:
            chip = QtWidgets.QLabel(note_item.label)
            chip.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            chip.setMinimumHeight(26)
            chip.setStyleSheet(
                "background: palette(alternate-base); border-radius: 7px;"
                "padding: 3px 8px;"
            )
            self.upcoming_layout.addWidget(chip)
        self.upcoming_layout.addStretch(1)

    def show_overlay(self):
        self.adjustSize()
        screen = QtWidgets.QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.right() - self.width() - 24, area.top() + 24)
        self.show()
        self.raise_()

    def retranslate(self):
        self.title_label.setText(self._tr("trainer.overlay_title"))
        self.current_caption.setText(self._tr("trainer.overlay_current"))
        self.upcoming_caption.setText(self._tr("trainer.overlay_upcoming"))


class TrainerPanel(QtWidgets.QWidget):
    """Show a short note phrase and score the user's physical piano input."""

    def __init__(self, bot, *, translate, parent=None):
        super().__init__(parent)
        self.bot = bot
        self._tr = translate
        self._session: TrainerSession | None = None
        self._active = False
        self._build_ui()
        self.notes_overlay = TrainerNotesOverlay(self, translate=translate)
        self.refresh_songs()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 12)
        root.setSpacing(10)

        self.heading_label = QtWidgets.QLabel(self._tr("trainer.title"))
        self.heading_label.setObjectName("section_label")
        root.addWidget(self.heading_label)

        setup = QtWidgets.QFrame()
        setup.setObjectName("trainer_card")
        setup_layout = QtWidgets.QGridLayout(setup)
        setup_layout.setContentsMargins(12, 10, 12, 10)
        setup_layout.setHorizontalSpacing(8)
        setup_layout.setVerticalSpacing(6)

        self.song_caption = QtWidgets.QLabel(self._tr("trainer.song"))
        setup_layout.addWidget(self.song_caption, 0, 0)
        self.song_combo = QtWidgets.QComboBox()
        self.song_combo.currentIndexChanged.connect(self._selection_changed)
        setup_layout.addWidget(self.song_combo, 0, 1, 1, 3)

        self.start_caption = QtWidgets.QLabel(self._tr("trainer.start_note"))
        setup_layout.addWidget(self.start_caption, 1, 0)
        self.start_spin = QtWidgets.QSpinBox()
        self.start_spin.setRange(1, 1_000_000)
        self.start_spin.setValue(1)
        self.start_spin.setFixedWidth(78)
        setup_layout.addWidget(self.start_spin, 1, 1)

        self.count_caption = QtWidgets.QLabel(self._tr("trainer.notes_count"))
        setup_layout.addWidget(self.count_caption, 1, 2)
        self.count_spin = QtWidgets.QSpinBox()
        self.count_spin.setRange(1, 128)
        self.count_spin.setValue(16)
        self.count_spin.setFixedWidth(78)
        setup_layout.addWidget(self.count_spin, 1, 3)
        root.addWidget(setup)

        target_card = QtWidgets.QFrame()
        target_card.setObjectName("trainer_target")
        target_layout = QtWidgets.QVBoxLayout(target_card)
        target_layout.setContentsMargins(14, 14, 14, 12)
        target_layout.setSpacing(6)

        self.target_caption = QtWidgets.QLabel(self._tr("trainer.target_now"))
        self.target_caption.setObjectName("status_normal")
        self.target_caption.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        target_layout.addWidget(self.target_caption)

        self.target_label = QtWidgets.QLabel("—")
        self.target_label.setObjectName("trainer_target_note")
        self.target_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.target_label.setMinimumHeight(78)
        target_layout.addWidget(self.target_label)

        self.partial_label = QtWidgets.QLabel("")
        self.partial_label.setObjectName("status_normal")
        self.partial_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        target_layout.addWidget(self.partial_label)
        root.addWidget(target_card)

        upcoming_group = QtWidgets.QFrame()
        upcoming_group.setObjectName("trainer_card")
        upcoming_layout = QtWidgets.QVBoxLayout(upcoming_group)
        upcoming_layout.setContentsMargins(12, 8, 12, 10)
        upcoming_layout.setSpacing(6)
        self.upcoming_title = QtWidgets.QLabel(self._tr("trainer.next_notes"))
        self.upcoming_title.setObjectName("status_normal")
        upcoming_layout.addWidget(self.upcoming_title)
        self.upcoming_layout = QtWidgets.QHBoxLayout()
        self.upcoming_layout.setSpacing(6)
        self.upcoming_layout.addStretch(1)
        upcoming_layout.addLayout(self.upcoming_layout)
        root.addWidget(upcoming_group)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        root.addWidget(self.progress)

        stats = QtWidgets.QHBoxLayout()
        self.correct_label = QtWidgets.QLabel("✓ 0")
        self.correct_label.setObjectName("status_success")
        stats.addWidget(self.correct_label)
        self.wrong_label = QtWidgets.QLabel("✕ 0")
        self.wrong_label.setObjectName("status_error")
        stats.addWidget(self.wrong_label)
        stats.addStretch(1)
        self.accuracy_label = QtWidgets.QLabel("—")
        self.accuracy_label.setObjectName("section_label")
        stats.addWidget(self.accuracy_label)
        self.rhythm_label = QtWidgets.QLabel(
            self._tr("trainer.rhythm_unavailable")
        )
        self.rhythm_label.setObjectName("status_normal")
        stats.addWidget(self.rhythm_label)
        self.duration_label = QtWidgets.QLabel(
            self._tr("trainer.duration_unavailable")
        )
        self.duration_label.setObjectName("status_normal")
        stats.addWidget(self.duration_label)
        root.addLayout(stats)

        self.feedback_label = QtWidgets.QLabel(self._tr("trainer.ready"))
        self.feedback_label.setObjectName("status_normal")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.feedback_label)

        controls = QtWidgets.QHBoxLayout()
        self.start_btn = QtWidgets.QPushButton(self._tr("trainer.start"))
        self.start_btn.setProperty("role", "primary")
        self.start_btn.clicked.connect(self.toggle_training)
        controls.addWidget(self.start_btn, 1)
        self.restart_btn = QtWidgets.QPushButton(self._tr("trainer.restart"))
        self.restart_btn.clicked.connect(self.restart_training)
        self.restart_btn.setEnabled(False)
        controls.addWidget(self.restart_btn)
        root.addLayout(controls)
        root.addStretch(1)

        self.setStyleSheet(
            "#trainer_card { border: 1px solid palette(mid); border-radius: 10px; }"
            "#trainer_target { border: 1px solid palette(highlight); border-radius: 14px; }"
            "#trainer_target_note { font-size: 30pt; font-weight: 700; }"
            "#status_success { color: #43b581; font-weight: 600; }"
            "#status_error { color: #e06b6b; font-weight: 600; }"
        )

    def refresh_songs(self):
        selected = self.song_combo.currentData()
        self.song_combo.blockSignals(True)
        self.song_combo.clear()
        for name, song in self.bot.playlist:
            if song:
                self.song_combo.addItem(str(name), str(song))
        if selected is not None:
            index = self.song_combo.findData(selected)
            if index >= 0:
                self.song_combo.setCurrentIndex(index)
        self.song_combo.blockSignals(False)
        self._selection_changed()

    def _selection_changed(self, *_args):
        if self._active:
            self.stop_training()

        # A newly selected song is a fresh practice session. Do not leave the
        # previous song's grade or upcoming notes on screen before Start.
        self._session = None
        self.notes_overlay.hide()
        self.restart_btn.setEnabled(False)
        self.target_label.setText("—")
        self.partial_label.clear()
        self.progress.setValue(0)
        self.correct_label.setText("✓ 0")
        self.wrong_label.setText("✕ 0")
        self.accuracy_label.setText("—")
        self.rhythm_label.setText(self._tr("trainer.rhythm_unavailable"))
        while self.upcoming_layout.count():
            item = self.upcoming_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.upcoming_layout.addStretch(1)

        song = self.song_combo.currentData()
        notes = extract_practice_notes(song or "")
        self.start_spin.setMaximum(max(1, len(notes)))
        self.start_spin.setValue(min(self.start_spin.value(), max(1, len(notes))))
        self.start_btn.setEnabled(bool(notes))
        if not notes:
            self.feedback_label.setText(self._tr("trainer.no_song"))
        else:
            self.feedback_label.setText(
                self._tr("trainer.song_ready", count=len(notes))
            )

    def toggle_training(self):
        if self._active:
            self.stop_training()
            return
        notes = extract_practice_notes(
            self.song_combo.currentData() or "",
            start=self.start_spin.value() - 1,
            count=self.count_spin.value(),
        )
        if not notes:
            self.feedback_label.setText(self._tr("trainer.no_notes"))
            return
        self._session = TrainerSession(notes)
        self._active = True
        self.start_btn.setText(self._tr("trainer.stop"))
        self.restart_btn.setEnabled(True)
        self.feedback_label.setText(self._tr("trainer.listening"))
        self.notes_overlay.show_overlay()
        self._render_session()

    def stop_training(self):
        self._active = False
        if self._session is not None:
            self._session.cancel_pending()
        self.notes_overlay.hide()
        self.start_btn.setText(self._tr("trainer.start"))
        self.feedback_label.setText(self._tr("trainer.stopped"))

    def deactivate(self):
        """Stop listening when the user leaves the trainer section."""
        if self._active:
            self.stop_training()

    def restart_training(self):
        if self._session is None:
            return
        self._session.restart()
        self._active = True
        self.start_btn.setText(self._tr("trainer.stop"))
        self.feedback_label.setText(self._tr("trainer.listening"))
        self.notes_overlay.show_overlay()
        self._render_session()

    @QtCore.pyqtSlot(str, str, float, object)
    def handle_keyboard_event(
        self, key: str, action: str, timestamp: float, modifiers=None
    ):
        if not self._active or self._session is None:
            return
        if self.bot.playing or self.bot.is_playback:
            return

        if action == "press":
            result = self._session.press(
                key, timestamp=timestamp, modifiers=modifiers
            )
        elif action == "release":
            result = self._session.release(key, timestamp=timestamp)
        else:
            return

        if result == "partial":
            entered = "".join(self._session.pending_keys)
            required_modifiers, required_keys = self._session.current_group
            modifier_prefix = "+".join(
                name.title()
                for name in ("ctrl", "shift", "alt")
                if name in required_modifiers
            )
            expected_group = "".join(required_keys)
            if modifier_prefix:
                expected_group = f"{modifier_prefix}+{expected_group}"
            detail = entered or expected_group
            self.partial_label.setText(
                self._tr("trainer.chord_partial", keys=detail)
            )
        elif result == "awaiting_release":
            self.partial_label.setText(self._tr("trainer.await_release"))
        elif result == "wrong":
            self.partial_label.clear()
            self.feedback_label.setText(
                self._tr("trainer.wrong", key=key)
            )
        elif result == "wrong_duration":
            self.partial_label.clear()
            self.feedback_label.setText(
                self._tr(
                    "trainer.wrong_duration",
                    actual_ms=round(self._session.last_duration_actual_ms or 0),
                    expected_ms=round(self._session.last_duration_expected_ms or 0),
                )
            )
        elif result == "correct":
            self.partial_label.clear()
            self.feedback_label.setText(self._tr("trainer.correct"))
        elif result == "completed":
            self.partial_label.clear()
            self.feedback_label.setText(self._tr("trainer.completed"))
            self._active = False
            self.notes_overlay.hide()
            self.start_btn.setText(self._tr("trainer.start"))
        self._render_session()

    def retranslate(self):
        self.heading_label.setText(self._tr("trainer.title"))
        self.song_caption.setText(self._tr("trainer.song"))
        self.start_caption.setText(self._tr("trainer.start_note"))
        self.count_caption.setText(self._tr("trainer.notes_count"))
        self.target_caption.setText(self._tr("trainer.target_now"))
        self.upcoming_title.setText(self._tr("trainer.next_notes"))
        self.rhythm_label.setText(
            self._tr("trainer.rhythm_score", score=self._session.timing_accuracy)
            if self._session is not None
            and self._session.timing_accuracy is not None
            else self._tr("trainer.rhythm_unavailable")
        )
        self.duration_label.setText(
            self._tr("trainer.duration_score", score=self._session.duration_accuracy)
            if self._session is not None
            and self._session.duration_accuracy is not None
            else self._tr("trainer.duration_unavailable")
        )
        self.start_btn.setText(
            self._tr("trainer.stop" if self._active else "trainer.start")
        )
        self.restart_btn.setText(self._tr("trainer.restart"))
        self.notes_overlay.retranslate()
        if self._active:
            self.feedback_label.setText(self._tr("trainer.listening"))
        elif self._session is None:
            self._selection_changed()
        self._render_session() if self._session is not None else None

    def closeEvent(self, event):
        self.notes_overlay.hide()
        super().closeEvent(event)

    def _render_session(self):
        session = self._session
        if session is None:
            return
        current = session.current
        self.target_label.setText(current.label if current else "✓")
        self.notes_overlay.update_note(
            current,
            session.current_group_index,
            session.pending_keys,
            session.upcoming[1:],
        )
        self.progress.setValue(session.progress)
        self.correct_label.setText(f"✓ {session.correct}")
        self.wrong_label.setText(f"✕ {session.wrong}")
        accuracy = session.accuracy
        self.accuracy_label.setText(
            f"{accuracy}%" if accuracy is not None else "—"
        )
        rhythm_accuracy = session.timing_accuracy
        if rhythm_accuracy is None:
            self.rhythm_label.setText(
                self._tr("trainer.rhythm_unavailable")
            )
        else:
            self.rhythm_label.setText(
                self._tr("trainer.rhythm_score", score=rhythm_accuracy)
            )

        duration_accuracy = session.duration_accuracy
        if duration_accuracy is None:
            self.duration_label.setText(
                self._tr("trainer.duration_unavailable")
            )
        else:
            self.duration_label.setText(
                self._tr("trainer.duration_score", score=duration_accuracy)
            )

        while self.upcoming_layout.count():
            item = self.upcoming_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for offset, note in enumerate(session.upcoming):
            chip = QtWidgets.QLabel(note.label)
            chip.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            chip.setMinimumWidth(38)
            chip.setMinimumHeight(30)
            if offset == 0:
                chip.setStyleSheet(
                    "background: palette(highlight); color: palette(highlighted-text);"
                    "border-radius: 7px; font-weight: 700; padding: 3px 8px;"
                )
            else:
                chip.setStyleSheet(
                    "background: palette(alternate-base); border-radius: 7px;"
                    "padding: 3px 8px;"
                )
            self.upcoming_layout.addWidget(chip)
        self.upcoming_layout.addStretch(1)

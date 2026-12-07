"""Compact visual trainer for learning AstraKeys song fragments."""

from __future__ import annotations

import logging

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.trainer import TrainerSession, extract_practice_notes

logger = logging.getLogger("AstraKeys.trainer")


class TrainerPanel(QtWidgets.QWidget):
    """Show a short note phrase and score the user's physical piano input."""

    def __init__(self, bot, *, translate, parent=None):
        super().__init__(parent)
        self.bot = bot
        self._tr = translate
        self._session: TrainerSession | None = None
        self._active = False
        self._build_ui()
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

    def _stop_competing_playback(self) -> bool:
        """Ensure autoplay cannot consume keys intended for the trainer."""
        if not (
            bool(getattr(self.bot, "playing", False))
            or bool(getattr(self.bot, "is_playback", False))
        ):
            return True

        stop_transport = getattr(self.bot, "stop_transport", None)
        if not callable(stop_transport):
            return False
        try:
            stop_transport()
        except Exception:
            logger.exception("Could not stop playback before trainer input")
            return False
        return not (
            bool(getattr(self.bot, "playing", False))
            or bool(getattr(self.bot, "is_playback", False))
        )

    def toggle_training(self):
        if self._active:
            self.stop_training()
            return
        if not self._stop_competing_playback():
            self.feedback_label.setText(self._tr("trainer.stop_playback_first"))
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
        self._render_session()

    def stop_training(self):
        self._active = False
        self.start_btn.setText(self._tr("trainer.start"))
        self.feedback_label.setText(self._tr("trainer.stopped"))

    def deactivate(self):
        """Stop listening when the user leaves the trainer section."""
        if self._active:
            self.stop_training()

    def _show_playback_conflict(self):
        """Stop claiming to listen when another playback engine owns input."""
        self._active = False
        self.start_btn.setText(self._tr("trainer.start"))
        self.feedback_label.setText(self._tr("trainer.stop_playback_first"))

    def restart_training(self):
        if self._session is None:
            return
        if not self._stop_competing_playback():
            self._show_playback_conflict()
            return
        self._session.restart()
        self._active = True
        self.start_btn.setText(self._tr("trainer.stop"))
        self.feedback_label.setText(self._tr("trainer.listening"))
        self._render_session()

    @QtCore.pyqtSlot(str, str, float)
    def handle_keyboard_event(
        self, key: str, action: str, timestamp: float
    ):
        if not self._active or action != "press" or self._session is None:
            return
        if self.bot.playing or self.bot.is_playback:
            self._show_playback_conflict()
            return
        result = self._session.press(key, timestamp=timestamp)
        if result == "partial":
            entered = "".join(self._session.pending_keys)
            self.partial_label.setText(
                self._tr("trainer.chord_partial", keys=entered)
            )
        elif result == "wrong":
            self.partial_label.clear()
            self.feedback_label.setText(
                self._tr("trainer.wrong", key=key)
            )
        elif result == "correct":
            self.partial_label.clear()
            self.feedback_label.setText(self._tr("trainer.correct"))
        elif result == "completed":
            self.partial_label.clear()
            self.feedback_label.setText(self._tr("trainer.completed"))
            self._active = False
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
        self.start_btn.setText(
            self._tr("trainer.stop" if self._active else "trainer.start")
        )
        self.restart_btn.setText(self._tr("trainer.restart"))
        if self._active:
            self.feedback_label.setText(self._tr("trainer.listening"))
        elif self._session is None:
            self._selection_changed()
        self._render_session() if self._session is not None else None

    def _render_session(self):
        session = self._session
        if session is None:
            return
        current = session.current
        self.target_label.setText(current.label if current else "✓")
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

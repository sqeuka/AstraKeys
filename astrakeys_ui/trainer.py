"""Compact visual trainer for learning AstraKeys song fragments."""

from __future__ import annotations

import logging
from contextlib import nullcontext

from PyQt6 import QtCore, QtGui, QtWidgets

from astrakeys_core.trainer import TrainerSession, extract_practice_notes

_LOGGER = logging.getLogger(__name__)
_FEEDBACK_MODES = (
    ("flash", "trainer.feedback_flash"),
    ("sound_text", "trainer.feedback_sound_text"),
    ("none", "trainer.feedback_none"),
)
_DEFAULT_FEEDBACK_MODE = "sound_text"
_DEFAULT_FEEDBACK_COLOR = "#e06b6b"
_ALLOWED_FEEDBACK_MODES = frozenset(
    mode for mode, _translation_key in _FEEDBACK_MODES
)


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
        self._feedback_mode = _DEFAULT_FEEDBACK_MODE
        self._feedback_color = _DEFAULT_FEEDBACK_COLOR
        self._feedback_flash = None
        self._feedback_flash_effect = None
        self._feedback_flash_animation = None
        self._load_feedback_preferences()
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

        self.feedback_mode_caption = QtWidgets.QLabel(
            self._tr("trainer.feedback_mode")
        )
        setup_layout.addWidget(self.feedback_mode_caption, 2, 0)
        self.feedback_mode_combo = QtWidgets.QComboBox()
        for mode, translation_key in _FEEDBACK_MODES:
            self.feedback_mode_combo.addItem(self._tr(translation_key), mode)
        self.feedback_mode_combo.setCurrentIndex(
            self.feedback_mode_combo.findData(self._feedback_mode)
        )
        self.feedback_mode_combo.currentIndexChanged.connect(
            self._on_feedback_mode_changed
        )
        setup_layout.addWidget(self.feedback_mode_combo, 2, 1, 1, 2)

        self.feedback_color_button = QtWidgets.QPushButton()
        self.feedback_color_button.clicked.connect(self._choose_feedback_color)
        setup_layout.addWidget(self.feedback_color_button, 2, 3)
        self._update_feedback_color_control()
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

        self.error_history_frame = QtWidgets.QFrame()
        self.error_history_frame.setObjectName("trainer_card")
        error_history_layout = QtWidgets.QVBoxLayout(self.error_history_frame)
        error_history_layout.setContentsMargins(10, 7, 10, 8)
        error_history_layout.setSpacing(5)
        self.error_history_title = QtWidgets.QLabel(
            self._tr("trainer.error_history")
        )
        self.error_history_title.setObjectName("status_normal")
        error_history_layout.addWidget(self.error_history_title)
        self.error_history_list = QtWidgets.QListWidget()
        self.error_history_list.setObjectName("trainer_error_history_list")
        self.error_history_list.setMinimumHeight(42)
        self.error_history_list.setMaximumHeight(132)
        self.error_history_list.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.NoSelection
        )
        self.error_history_list.setFocusPolicy(
            QtCore.Qt.FocusPolicy.NoFocus
        )
        self.error_history_list.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.error_history_list.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        error_history_layout.addWidget(self.error_history_list)
        root.addWidget(self.error_history_frame)
        self.error_history_frame.hide()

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
            "#trainer_target { border: 1px solid palette(highlight); "
            "border-radius: 14px;}"
            "#trainer_target_note { font-size: 30pt; font-weight: 700; }"
            "#status_success { color: #43b581; font-weight: 600; }"
            "#status_error { color: #e06b6b; font-weight: 600; }"
        )

    def _load_feedback_preferences(self) -> None:
        """Load validated trainer feedback preferences."""
        store = getattr(self.bot, "settings_store", None)
        try:
            settings = store.load() if store is not None else {}
        except Exception:
            _LOGGER.exception("Could not load trainer feedback preferences")
            settings = {}

        if not isinstance(settings, dict):
            settings = {}
        mode = settings.get("trainer_feedback_mode", _DEFAULT_FEEDBACK_MODE)
        self._feedback_mode = (
            mode
            if isinstance(mode, str) and mode in _ALLOWED_FEEDBACK_MODES
            else _DEFAULT_FEEDBACK_MODE
        )

        stored_color = settings.get(
            "trainer_feedback_color", _DEFAULT_FEEDBACK_COLOR
        )
        color = (
            QtGui.QColor(stored_color)
            if isinstance(stored_color, str)
            else QtGui.QColor()
        )
        self._feedback_color = (
            color.name() if color.isValid() else _DEFAULT_FEEDBACK_COLOR
        )

    def _save_feedback_preferences(self) -> None:
        store = getattr(self.bot, "settings_store", None)
        if store is None:
            return
        try:
            store.update(
                {
                    "trainer_feedback_mode": self._feedback_mode,
                    "trainer_feedback_color": self._feedback_color,
                }
            )
        except Exception:
            _LOGGER.exception("Could not save trainer feedback preferences")

    def _update_feedback_color_control(self) -> None:
        color = QtGui.QColor(self._feedback_color)
        foreground = "#171717" if color.lightness() >= 145 else "#ffffff"
        self.feedback_color_button.setText(self._feedback_color.upper())
        self.feedback_color_button.setToolTip(
            self._tr("trainer.feedback_color_tooltip")
        )
        self.feedback_color_button.setStyleSheet(
            "QPushButton {"
            f"background-color: {color.name()}; color: {foreground}; "
            "border: 1px solid palette(mid); border-radius: 6px; "
            "padding: 4px 8px; font-weight: 600;}"
        )
        self.feedback_color_button.setVisible(self._feedback_mode == "flash")

    def _on_feedback_mode_changed(self, _index: int = -1) -> None:
        mode = self.feedback_mode_combo.currentData()
        self._feedback_mode = (
            mode
            if isinstance(mode, str) and mode in _ALLOWED_FEEDBACK_MODES
            else _DEFAULT_FEEDBACK_MODE
        )
        self._update_feedback_color_control()
        self._save_feedback_preferences()

    def _set_feedback_color(self, color: QtGui.QColor) -> bool:
        selected = QtGui.QColor(color)
        if not selected.isValid():
            return False
        self._feedback_color = selected.name()
        self._update_feedback_color_control()
        self._save_feedback_preferences()
        return True

    def _choose_feedback_color(self) -> None:
        selected = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(self._feedback_color),
            self,
            self._tr("trainer.feedback_color_dialog_title"),
        )
        if selected.isValid():
            self._set_feedback_color(selected)

    def _play_feedback_sound(self) -> None:
        if QtWidgets.QApplication.instance() is not None:
            QtWidgets.QApplication.beep()

    def _trigger_feedback_flash(self) -> None:
        if self._feedback_flash is None:
            flash = QtWidgets.QFrame(self)
            flash.setObjectName("trainer_feedback_flash")
            flash.setAttribute(
                QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
            )
            effect = QtWidgets.QGraphicsOpacityEffect(flash)
            effect.setOpacity(0.0)
            flash.setGraphicsEffect(effect)

            animation = QtCore.QPropertyAnimation(effect, b"opacity", self)
            animation.setDuration(300)
            animation.setStartValue(0.0)
            animation.setKeyValueAt(0.18, 0.62)
            animation.setEndValue(0.0)
            animation.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
            animation.finished.connect(flash.hide)

            self._feedback_flash = flash
            self._feedback_flash_effect = effect
            self._feedback_flash_animation = animation

        color = QtGui.QColor(self._feedback_color)
        red, green, blue = color.red(), color.green(), color.blue()
        self._feedback_flash.setStyleSheet(
            "QFrame#trainer_feedback_flash {"
            f"background-color: rgba({red}, {green}, {blue}, 76);"
            f"border: 2px solid rgba({red}, {green}, {blue}, 185);"
            "border-radius: 12px;}"
        )
        self._feedback_flash_animation.stop()
        self._feedback_flash.setGeometry(self.rect())
        self._feedback_flash_effect.setOpacity(0.0)
        self._feedback_flash.show()
        self._feedback_flash.raise_()
        self._feedback_flash_animation.start()

    def _show_mismatch_feedback(self, message: str) -> None:
        if self._feedback_mode == "flash":
            self.feedback_label.clear()
            self._trigger_feedback_flash()
        elif self._feedback_mode == "sound_text":
            self.feedback_label.setText(message)
            self._play_feedback_sound()
        else:
            self.feedback_label.clear()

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
        self.duration_label.setText(self._tr("trainer.duration_unavailable"))
        self._render_mistake_history()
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

    def _transport_command_guard(self):
        """Share the bot's transport lock when switching between play and practice."""
        lock = getattr(self.bot, "_transport_command_lock", None)
        return lock if lock is not None else nullcontext()

    def _set_trainer_active(self, active: bool) -> None:
        self._active = bool(active)
        self.bot._trainer_active = self._active

    def _release_outputs_before_practice(self) -> bool:
        """Do not start manual grading while a previous output route is held."""
        release_all = getattr(self.bot, "release_all", None)
        if not callable(release_all):
            return True
        try:
            result = release_all()
        except Exception:
            _LOGGER.exception("Could not release playback outputs before trainer")
            result = False
        if result is False:
            self.feedback_label.setText(self._tr("shutdown.release_failed"))
            return False
        return True

    def _playback_worker_is_alive(self) -> bool:
        worker = getattr(self.bot, "playback_thread", None)
        is_alive = getattr(worker, "is_alive", None)
        if not callable(is_alive):
            return False
        try:
            return bool(is_alive())
        except Exception:  # noqa: BLE001 - unknown worker state must fail closed
            # Unknown worker state is unsafe for physical keyboard grading.
            return True

    def toggle_training(self):
        with self._transport_command_guard():
            return self._toggle_training_locked()

    def _toggle_training_locked(self):
        if self._active:
            self.stop_training()
            return
        if (
            getattr(self.bot, "playing", False)
            or getattr(self.bot, "is_playback", False)
            or self._playback_worker_is_alive()
        ):
            self.feedback_label.setText(self._tr("trainer.playback_active"))
            return
        notes = extract_practice_notes(
            self.song_combo.currentData() or "",
            start=self.start_spin.value() - 1,
            count=self.count_spin.value(),
        )
        if not notes:
            self.feedback_label.setText(self._tr("trainer.no_notes"))
            return
        if not self._release_outputs_before_practice():
            return
        self._session = TrainerSession(notes)
        self._set_trainer_active(True)
        self.start_btn.setText(self._tr("trainer.stop"))
        self.restart_btn.setEnabled(True)
        self.feedback_label.setText(self._tr("trainer.listening"))
        self.notes_overlay.show_overlay()
        self._render_session()

    def stop_training(self):
        with self._transport_command_guard():
            return self._stop_training_locked()

    def _stop_training_locked(self):
        self._set_trainer_active(False)
        if self._session is not None:
            self._session.cancel_pending()
        self.notes_overlay.hide()
        self.start_btn.setText(self._tr("trainer.start"))
        self.feedback_label.setText(self._tr("trainer.stopped"))
        if self._session is not None:
            self._render_session()

    def deactivate(self):
        """Stop listening when the user leaves the trainer section."""
        if self._active:
            self.stop_training()

    def restart_training(self):
        with self._transport_command_guard():
            return self._restart_training_locked()

    def _restart_training_locked(self):
        if self._session is None:
            return
        if (
            getattr(self.bot, "playing", False)
            or getattr(self.bot, "is_playback", False)
            or self._playback_worker_is_alive()
        ):
            self.feedback_label.setText(self._tr("trainer.playback_active"))
            return
        if not self._release_outputs_before_practice():
            return
        self._session.restart()
        self._set_trainer_active(True)
        self.start_btn.setText(self._tr("trainer.stop"))
        self.feedback_label.setText(self._tr("trainer.listening"))
        self.notes_overlay.show_overlay()
        self._render_session()

    @QtCore.pyqtSlot(str, str, float, object)
    def handle_keyboard_event(
        self, key: str, action: str, timestamp: float, modifiers=None
    ):
        with self._transport_command_guard():
            return self._handle_keyboard_event_locked(
                key, action, timestamp, modifiers
            )

    def _handle_keyboard_event_locked(
        self, key: str, action: str, timestamp: float, modifiers=None
    ):
        if not self._active or self._session is None:
            return
        if (
            getattr(self.bot, "playing", False)
            or getattr(self.bot, "is_playback", False)
            or self._playback_worker_is_alive()
        ):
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
            self._show_mismatch_feedback(
                self._tr("trainer.wrong", key=key)
            )
        elif result == "wrong_duration":
            self.partial_label.clear()
            self._show_mismatch_feedback(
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
            self._set_trainer_active(False)
            self.notes_overlay.hide()
            self.start_btn.setText(self._tr("trainer.start"))
        self._render_session()

    def retranslate(self):
        self.heading_label.setText(self._tr("trainer.title"))
        self.song_caption.setText(self._tr("trainer.song"))
        self.start_caption.setText(self._tr("trainer.start_note"))
        self.count_caption.setText(self._tr("trainer.notes_count"))
        self.feedback_mode_caption.setText(self._tr("trainer.feedback_mode"))
        for mode, translation_key in _FEEDBACK_MODES:
            index = self.feedback_mode_combo.findData(mode)
            if index >= 0:
                self.feedback_mode_combo.setItemText(
                    index, self._tr(translation_key)
                )
        self._update_feedback_color_control()
        self.target_caption.setText(self._tr("trainer.target_now"))
        self.upcoming_title.setText(self._tr("trainer.next_notes"))
        self.error_history_title.setText(
            self._tr("trainer.error_history")
        )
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

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._feedback_flash is not None:
            self._feedback_flash.setGeometry(self.rect())

    def closeEvent(self, event):
        self.notes_overlay.hide()
        if self._feedback_flash_animation is not None:
            self._feedback_flash_animation.stop()
        if self._feedback_flash is not None:
            self._feedback_flash.hide()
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
        self._render_mistake_history()

    def _render_mistake_history(self):
        """Show the completed session's actionable mistake review."""
        session = self._session
        if session is None:
            self.error_history_list.clear()
            self.error_history_frame.hide()
            return

        should_show = bool(
            not self._active and (session.completed or session.mistakes)
        )
        self.error_history_list.clear()
        if not should_show:
            self.error_history_frame.hide()
            return

        if not session.mistakes:
            self.error_history_list.addItem(
                self._tr("trainer.error_history_empty")
            )
        else:
            for mistake in session.mistakes:
                if mistake.kind == "wrong_key":
                    message = self._tr(
                        "trainer.error_key",
                        note=mistake.note_number,
                        expected=mistake.expected,
                        actual=mistake.actual,
                    )
                elif mistake.kind == "wrong_modifier":
                    message = self._tr(
                        "trainer.error_modifier",
                        note=mistake.note_number,
                        expected=mistake.expected,
                        actual=mistake.actual,
                    )
                elif mistake.kind == "timing":
                    error_ms = float(mistake.error_ms or 0.0)
                    direction = self._tr(
                        "trainer.error_late"
                        if error_ms > 0
                        else "trainer.error_early"
                    )
                    message = self._tr(
                        "trainer.error_timing",
                        note=mistake.note_number,
                        expected=mistake.expected,
                        direction=direction,
                        error_ms=round(abs(error_ms)),
                    )
                elif mistake.kind == "duration":
                    message = self._tr(
                        "trainer.error_duration",
                        note=mistake.note_number,
                        key=mistake.key or mistake.expected,
                        actual_ms=round(mistake.actual_duration_ms or 0.0),
                        expected_ms=round(mistake.expected_duration_ms or 0.0),
                    )
                else:
                    _LOGGER.warning(
                        "Ignoring unknown trainer mistake type: %s",
                        mistake.kind,
                    )
                    continue
                self.error_history_list.addItem(message)

        self.error_history_frame.setVisible(True)

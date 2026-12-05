"""Qt dialog for editing a song-specific playback profile."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from PyQt6 import QtWidgets


class SongProfileDialog(QtWidgets.QDialog):
    """Edit a song's mode, tempo and playback speed."""

    def __init__(
        self,
        bot: Any,
        song_name: str,
        *,
        translate: Callable[[str], str],
        button_factory: Callable[[str], QtWidgets.QPushButton],
        normalize_bpm: Callable[[Any], int],
        save_callback: Callable[[Mapping[str, Any]], Any],
        parent: QtWidgets.QWidget | None = None,
    ):
        super().__init__(parent)
        self.bot = bot
        self.song_name = song_name
        self._translate = translate
        self._button_factory = button_factory
        self._normalize_bpm = normalize_bpm
        self._save_callback = save_callback

        self.setWindowTitle(self._translate("profile.title"))
        self.setMinimumSize(360, 260)
        layout = QtWidgets.QVBoxLayout(self)
        self.use_chk = QtWidgets.QCheckBox(self._translate("profile.use"))
        layout.addWidget(self.use_chk)

        form = QtWidgets.QFormLayout()
        self.mode_cb = QtWidgets.QComboBox()
        self.mode_cb.addItems(
            [
                self._translate("settings.mode1"),
                self._translate("settings.mode2"),
            ]
        )
        form.addRow(self._translate("settings.mode_label"), self.mode_cb)

        self.bpm = QtWidgets.QSpinBox()
        self.bpm.setRange(1, 1000)
        self.bpm_label = QtWidgets.QLabel(self._translate("settings.bpm"))
        form.addRow(self.bpm_label, self.bpm)
        bpm_visible = bool(getattr(bot, "auto_play_no_pedal", True))
        self.bpm_label.setVisible(bpm_visible)
        self.bpm.setVisible(bpm_visible)

        self.speed = QtWidgets.QDoubleSpinBox()
        self.speed.setRange(0.5, 2.0)
        self.speed.setSingleStep(0.05)
        self.speed.setDecimals(2)
        form.addRow(self._translate("settings.speed"), self.speed)
        layout.addLayout(form)
        layout.addStretch()

        controls = QtWidgets.QHBoxLayout()
        save_button = self._button_factory(self._translate("profile.save"))
        save_button.setProperty("role", "primary")
        save_button.clicked.connect(self._save)
        controls.addWidget(save_button)

        delete_button = self._button_factory(self._translate("profile.delete"))
        delete_button.setProperty("role", "danger")
        delete_button.clicked.connect(self._delete)
        controls.addWidget(delete_button)
        controls.addStretch()
        layout.addLayout(controls)

        self._load()

    def _load(self) -> None:
        profile = self.bot.song_profiles.get(self.song_name)
        if profile:
            self.use_chk.setChecked(True)
            self.mode_cb.setCurrentIndex(
                max(0, min(1, profile.get("mode", 1) - 1))
            )
            self.bpm.setValue(
                self._normalize_bpm(profile.get("bpm", self.bot.bpm))
            )
            self.speed.setValue(profile.get("speed", self.bot.speed))
        else:
            self.bpm.setValue(self.bot.bpm)
            self.speed.setValue(self.bot.speed)

    def _save(self) -> None:
        if self.use_chk.isChecked():
            self.bot.song_profiles[self.song_name] = {
                "mode": self.mode_cb.currentIndex() + 1,
                "bpm": self.bpm.value(),
                "speed": self.speed.value(),
            }
        else:
            self.bot.song_profiles.pop(self.song_name, None)
        self._save_callback(self.bot.song_profiles)
        self.accept()

    def _delete(self) -> None:
        self.bot.song_profiles.pop(self.song_name, None)
        self._save_callback(self.bot.song_profiles)
        self.accept()

"""Modal progress dialog used while downloading application updates."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6 import QtCore, QtWidgets


class UpdateProgressDialog(QtWidgets.QDialog):
    """Report update progress and request pause/cancel through Qt signals."""

    pause_requested = QtCore.pyqtSignal()
    cancel_requested = QtCore.pyqtSignal()

    def __init__(
        self,
        version: str,
        edition: str,
        parent: QtWidgets.QWidget | None = None,
        *,
        translate: Callable[..., str],
    ):
        super().__init__(parent)
        self._translate = translate
        self.setWindowTitle(self._translate("update.progress_title"))
        self.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self.setMinimumWidth(440)
        self._allow_close = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        self.heading = QtWidgets.QLabel(
            self._translate(
                "update.progress_heading",
                version=version,
                edition=edition,
            )
        )
        self.heading.setWordWrap(True)
        self.heading.setObjectName("section_label")
        layout.addWidget(self.heading)

        self.status = QtWidgets.QLabel(
            self._translate("update.progress_downloading")
        )
        self.status.setWordWrap(True)
        self.status.setObjectName("status_normal")
        layout.addWidget(self.status)

        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(12)
        layout.addWidget(self.progress_bar)

        self.percent_label = QtWidgets.QLabel("0%")
        self.percent_label.setObjectName("status_accent")
        self.percent_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.percent_label)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        self.pause_button = QtWidgets.QPushButton(
            self._translate("update.pause")
        )
        self.pause_button.clicked.connect(self.pause_requested.emit)
        buttons.addWidget(self.pause_button)
        self.cancel_button = QtWidgets.QPushButton(
            self._translate("ui.cancel")
        )
        self.cancel_button.clicked.connect(self.cancel_requested.emit)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

    def set_progress(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        self.progress_bar.setValue(value)
        self.percent_label.setText(f"{value}%")
        if value >= 96:
            self.status.setText(
                self._translate("update.progress_verifying")
            )

    def set_paused(self, paused: bool) -> None:
        self.pause_button.setText(
            self._translate("update.resume")
            if paused
            else self._translate("update.pause")
        )
        self.status.setText(
            self._translate("update.progress_paused")
            if paused
            else self._translate("update.progress_downloading")
        )

    def set_cancelling(self) -> None:
        self.pause_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.status.setText(
            self._translate("update.progress_cancelling")
        )

    def allow_close(self) -> None:
        self._allow_close = True
        self.close()

    def closeEvent(self, event) -> None:
        if not self._allow_close:
            self.cancel_requested.emit()
            event.ignore()
            return
        super().closeEvent(event)

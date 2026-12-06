from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets

from astrakeys_core.bug_report import build_bug_report_url, read_safe_log_attachment
from astrakeys_ui.widgets import HoverButton


class LogViewerDialog(QtWidgets.QDialog):
    """Display a bounded tail of the application log."""

    def __init__(
        self,
        parent: QtWidgets.QWidget | None = None,
        *,
        log_path: str | Path,
        translate: Callable[..., str],
    ):
        super().__init__(parent)
        self._translate = translate
        self.setWindowTitle(self._translate("log.title"))
        self.setMinimumSize(700, 500)
        layout = QtWidgets.QVBoxLayout(self)
        self.text_edit = QtWidgets.QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        try:
            path = Path(log_path)
            if path.is_file():
                lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
                self.text_edit.setPlainText("".join(lines[-1000:]))
        except (OSError, UnicodeError):
            pass
        layout.addWidget(self.text_edit)
        row = QtWidgets.QHBoxLayout()
        copy_button = HoverButton(self._translate("log.copy"))
        copy_button.clicked.connect(
            lambda: QtWidgets.QApplication.clipboard().setText(
                self.text_edit.toPlainText()
            )
        )
        row.addWidget(copy_button)
        close_button = HoverButton(self._translate("log.close"))
        close_button.clicked.connect(self.accept)
        row.addWidget(close_button)
        layout.addLayout(row)


class BugReportDialog(QtWidgets.QDialog):
    """Prepare a public issue draft; never send diagnostics without user review."""

    def __init__(
        self,
        parent: QtWidgets.QWidget | None = None,
        *,
        translate: Callable[..., str],
        diagnostics_provider: Callable[[], Mapping[str, object]],
    ):
        super().__init__(parent)
        self._translate = translate
        self._diagnostics_provider = diagnostics_provider
        self.setWindowTitle(self._translate("bug.title"))
        self.setMinimumSize(560, 620)
        self.resize(680, 700)
        self.log_attachment_name = None
        self.log_attachment_text = None

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        type_label = QtWidgets.QLabel(self._translate("bug.type"))
        root.addWidget(type_label)
        self.type_combo = QtWidgets.QComboBox()
        self.type_combo.addItem(self._translate("bug.type_bug"), "bug")
        self.type_combo.addItem(self._translate("bug.type_crash"), "crash")
        self.type_combo.addItem(self._translate("bug.type_other"), "other")
        root.addWidget(self.type_combo)

        root.addWidget(QtWidgets.QLabel(self._translate("bug.summary")))
        self.summary_edit = QtWidgets.QLineEdit()
        self.summary_edit.setMaxLength(120)
        self.summary_edit.setPlaceholderText(
            self._translate("bug.summary_placeholder")
        )
        root.addWidget(self.summary_edit)

        root.addWidget(QtWidgets.QLabel(self._translate("bug.details")))
        self.details_edit = QtWidgets.QPlainTextEdit()
        self.details_edit.setPlaceholderText(
            self._translate("bug.details_placeholder")
        )
        self.details_edit.setTabChangesFocus(True)
        root.addWidget(self.details_edit, 1)

        log_row = QtWidgets.QHBoxLayout()
        self.log_attach_btn = QtWidgets.QPushButton(
            self._translate("bug.attach_log")
        )
        self.log_attach_btn.clicked.connect(self._select_log_attachment)
        log_row.addWidget(self.log_attach_btn)
        self.log_remove_btn = QtWidgets.QPushButton(
            self._translate("bug.remove_log")
        )
        self.log_remove_btn.clicked.connect(self._remove_log_attachment)
        self.log_remove_btn.hide()
        log_row.addWidget(self.log_remove_btn)
        log_row.addStretch()
        root.addLayout(log_row)

        self.log_status_label = QtWidgets.QLabel(
            self._translate("bug.no_log")
        )
        self.log_status_label.setWordWrap(True)
        self.log_status_label.setObjectName("status_normal")
        root.addWidget(self.log_status_label)

        self.log_preview = QtWidgets.QPlainTextEdit()
        self.log_preview.setReadOnly(True)
        self.log_preview.setPlaceholderText(
            self._translate("bug.log_preview")
        )
        self.log_preview.setMaximumHeight(130)
        self.log_preview.hide()
        root.addWidget(self.log_preview)

        self.diagnostics_check = QtWidgets.QCheckBox(
            self._translate("bug.include_diagnostics")
        )
        self.diagnostics_check.setChecked(True)
        root.addWidget(self.diagnostics_check)

        privacy = QtWidgets.QLabel(self._translate("bug.privacy"))
        privacy.setWordWrap(True)
        privacy.setObjectName("status_normal")
        root.addWidget(privacy)

        buttons = QtWidgets.QDialogButtonBox()
        cancel = buttons.addButton(
            self._translate("ui.cancel"),
            QtWidgets.QDialogButtonBox.ButtonRole.RejectRole,
        )
        submit = buttons.addButton(
            self._translate("bug.open_github"),
            QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole,
        )
        submit.setProperty("role", "primary")
        cancel.clicked.connect(self.reject)
        submit.clicked.connect(self._open_github_draft)
        root.addWidget(buttons)

    def _select_log_attachment(self):
        path, _filter = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self._translate("bug.attach_log"),
            "",
            self._translate("bug.log_filter"),
        )
        if not path:
            return

        try:
            name, safe_content = read_safe_log_attachment(path)
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(
                self,
                self._translate("ui.warning"),
                self._translate("bug.log_invalid", reason=str(exc)),
            )
            return

        self.log_attachment_name = name
        self.log_attachment_text = safe_content
        self.log_status_label.setText(
            self._translate("bug.log_selected", name=name)
        )
        self.log_preview.setPlainText(safe_content)
        self.log_preview.show()
        self.log_remove_btn.show()

    def _remove_log_attachment(self):
        self.log_attachment_name = None
        self.log_attachment_text = None
        self.log_status_label.setText(self._translate("bug.no_log"))
        self.log_preview.clear()
        self.log_preview.hide()
        self.log_remove_btn.hide()

    def _open_github_draft(self):
        summary = self.summary_edit.text().strip()
        details = self.details_edit.toPlainText().strip()
        diagnostics = dict(self._diagnostics_provider())
        try:
            url = build_bug_report_url(
                summary,
                details,
                report_type=self.type_combo.currentData(),
                include_diagnostics=self.diagnostics_check.isChecked(),
                diagnostics=diagnostics,
                log_filename=self.log_attachment_name,
                log_attachment=self.log_attachment_text,
            )
        except ValueError:
            QtWidgets.QMessageBox.warning(
                self,
                self._translate("ui.warning"),
                self._translate("bug.summary_required"),
            )
            return

        opened = QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
        if not opened:
            QtWidgets.QApplication.clipboard().setText(url)
            QtWidgets.QMessageBox.information(
                self,
                self._translate("ui.info"),
                self._translate("bug.link_copied"),
            )
        else:
            self.accept()

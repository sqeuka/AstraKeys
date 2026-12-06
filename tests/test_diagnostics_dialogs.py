from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from PyQt6 import QtWidgets

import astrakeys_ui.diagnostics as diagnostics_ui
from astrakeys_ui.diagnostics import BugReportDialog, LogViewerDialog


def _translate(key: str, **_kwargs) -> str:
    return key


def _get_application():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_log_viewer_displays_only_the_most_recent_thousand_lines(tmp_path):
    app = _get_application()
    log_path = tmp_path / "application.log"
    log_path.write_text(
        "".join(f"line-{index}\n" for index in range(1005)),
        encoding="utf-8",
    )

    dialog = LogViewerDialog(log_path=log_path, translate=_translate)
    lines = dialog.text_edit.toPlainText().splitlines()

    assert lines[0] == "line-5"
    assert lines[-1] == "line-1004"
    assert len(lines) == 1000

    dialog.close()
    app.processEvents()


def test_bug_report_dialog_uses_injected_diagnostics_and_opens_draft(monkeypatch):
    app = _get_application()
    opened_urls = []

    class FakeDesktopServices:
        @staticmethod
        def openUrl(url):
            opened_urls.append(url.toString())
            return True

    monkeypatch.setattr(
        diagnostics_ui,
        "QtGui",
        SimpleNamespace(QDesktopServices=FakeDesktopServices),
    )
    dialog = BugReportDialog(
        translate=_translate,
        diagnostics_provider=lambda: {
            "app_version": "9.8.7",
            "edition": "lite",
            "operating_system": "Test OS",
        },
    )
    dialog.summary_edit.setText("Playback freezes")
    dialog.details_edit.setPlainText(
        "1. Import a song. 2. Start playback. The window stops responding."
    )

    dialog._open_github_draft()

    assert len(opened_urls) == 1
    query = parse_qs(urlsplit(opened_urls[0]).query)
    assert query["title"] == ["[Bug] Playback freezes"]
    assert "App Version: 9.8.7" in query["body"][0]
    assert "Edition: lite" in query["body"][0]
    assert "Operating System: Test OS" in query["body"][0]

    dialog.deleteLater()
    app.processEvents()

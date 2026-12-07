"""Embedded VP Sheets browser dialog, isolated from the application composition root."""

from __future__ import annotations

import json
import logging
import os
import re

from PyQt6 import QtCore, QtGui, QtWidgets

try:
    from PyQt6.QtWebEngineCore import (
        QWebEnginePage,
        QWebEngineProfile,
        QWebEngineScript,
        QWebEngineSettings,
    )
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    HAS_WEBENGINE = True
except ImportError:
    QWebEnginePage = QWebEngineProfile = QWebEngineScript = QWebEngineSettings = QWebEngineView = None
    HAS_WEBENGINE = False

from astrakeys_core.vp_sheets import (
    VP_CAPTURE_PAGE_SCRIPT,
    VP_RESPONSE_CAPTURE_SCRIPT,
    VP_SHEETS_URL,
    build_vp_search_focus_script,
    extract_vp_sheet_candidates,
)

logger = logging.getLogger("AstraKeys.vp_sheets_browser")


class VPSheetsBrowserDialog(QtWidgets.QDialog):
    """Embedded official VP Sheets browser with a safe import-to-local action."""

    song_added = QtCore.pyqtSignal(str, str)

    def __init__(
        self,
        search_query="",
        search_field="title",
        parent=None,
        *,
        translate,
        app_data_dir,
    ):
        super().__init__(parent)
        if not HAS_WEBENGINE:
            raise RuntimeError("Qt WebEngine is not available in this AstraKeys edition.")
        if not callable(translate):
            raise TypeError("translate must be callable")
        self._tr = translate
        self.app_data_dir = os.fspath(app_data_dir)
        self.search_query = str(search_query or "").strip()
        self.search_field = search_field if search_field in {"title", "trello", "label"} else "title"
        self._initial_query_applied = False
        self.setWindowTitle(self._tr('vp_browser.title'))
        self.setMinimumSize(780, 620)
        self.resize(1120, 820)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        toolbar = QtWidgets.QHBoxLayout()
        self.back_button = QtWidgets.QPushButton(self._tr('vp_browser.back'))
        self.back_button.clicked.connect(self._go_back)
        toolbar.addWidget(self.back_button)

        self.reload_button = QtWidgets.QPushButton(self._tr('vp_browser.reload'))
        self.reload_button.clicked.connect(self._reload)
        toolbar.addWidget(self.reload_button)

        self.page_status = QtWidgets.QLabel(self._tr('vp_browser.loading'))
        self.page_status.setObjectName("status_normal")
        toolbar.addWidget(self.page_status, 1)

        self.search_input = QtWidgets.QLineEdit(self.search_query)
        self.search_input.setPlaceholderText(self._tr("vp_browser.search_placeholder"))
        self.search_input.setMaximumWidth(240)
        self.search_input.returnPressed.connect(self._search_from_toolbar)
        toolbar.addWidget(self.search_input)

        self.search_button = QtWidgets.QPushButton(self._tr("vp_browser.search"))
        self.search_button.clicked.connect(self._search_from_toolbar)
        toolbar.addWidget(self.search_button)

        self.add_button = QtWidgets.QPushButton(self._tr('vp_browser.add'))
        self.add_button.setProperty("role", "primary")
        self.add_button.clicked.connect(self.capture_current_sheet)
        toolbar.addWidget(self.add_button)

        self.external_button = QtWidgets.QPushButton(
            self._tr('vp_browser.open_external')
        )
        self.external_button.clicked.connect(
            lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(VP_SHEETS_URL))
        )
        toolbar.addWidget(self.external_button)
        layout.addLayout(toolbar)

        self.view = QWebEngineView(self)
        self.profile_dir = os.path.join(self.app_data_dir, "vp_sheets_browser")
        self.cache_dir = os.path.join(self.profile_dir, "cache")
        os.makedirs(self.cache_dir, exist_ok=True)

        self.profile = QWebEngineProfile("AstraKeysVP", self)
        self.profile.setPersistentStoragePath(self.profile_dir)
        self.profile.setCachePath(self.cache_dir)
        # VP Sheets is a normal web app; strip QtWebEngine's token so strict
        # edge/CDN rules do not mistake the embedded browser for an old client.
        user_agent = re.sub(
            r"\s+QtWebEngine/\S+", "",
            self.profile.httpUserAgent(),
            flags=re.IGNORECASE,
        )
        self.profile.setHttpUserAgent(user_agent)
        self.profile.setHttpAcceptLanguage("en-US,en;q=0.9")
        self.page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(self.page)
        self.page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptEnabled, True
        )
        self.page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalStorageEnabled, True
        )
        self._external_fallback_opened = False
        self._navigation_loading = False
        self._back_navigation_pending = False
        self._browser_disposed = False
        self._renderer_crashed = False
        self._back_navigation_timeout = QtCore.QTimer(self)
        self._back_navigation_timeout.setSingleShot(True)
        self._back_navigation_timeout.setInterval(15000)
        self._back_navigation_timeout.timeout.connect(
            self._on_back_navigation_timeout
        )
        self.back_button.setEnabled(False)
        self.reload_button.setEnabled(False)

        capture_script = QWebEngineScript()
        capture_script.setName("AstraKeysVPResponseCapture")
        capture_script.setInjectionPoint(
            QWebEngineScript.InjectionPoint.DocumentCreation
        )
        capture_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        capture_script.setRunsOnSubFrames(False)
        capture_script.setSourceCode(VP_RESPONSE_CAPTURE_SCRIPT)
        self.page.scripts().insert(capture_script)

        self.view.loadStarted.connect(self._on_load_started)
        self.view.urlChanged.connect(self._on_url_changed)
        self.view.loadProgress.connect(self._update_load_progress)
        self.view.loadFinished.connect(self._on_load_finished)
        renderer_terminated = getattr(self.page, "renderProcessTerminated", None)
        if renderer_terminated is not None:
            renderer_terminated.connect(self._on_renderer_terminated)
        layout.addWidget(self.view, 1)

        hint = QtWidgets.QLabel(self._tr('vp_browser.hint'))
        hint.setWordWrap(True)
        hint.setObjectName("status_normal")
        layout.addWidget(hint)

        self.view.setUrl(QtCore.QUrl(VP_SHEETS_URL))

    def _sync_navigation_controls(self):
        if self._browser_disposed:
            return
        try:
            can_interact = not (
                self._navigation_loading or self._back_navigation_pending
            )
            can_go_back = self.page.history().canGoBack()
        except RuntimeError:
            can_interact = False
            can_go_back = False
        self.back_button.setEnabled(can_interact and can_go_back)
        self.reload_button.setEnabled(can_interact)
        self.search_button.setEnabled(can_interact)
        self.add_button.setEnabled(can_interact)

    def _on_load_started(self):
        if self._browser_disposed:
            return
        self._navigation_loading = True
        self._back_navigation_pending = False
        self._back_navigation_timeout.stop()
        self.page_status.setText(self._tr("vp_browser.loading"))
        self._sync_navigation_controls()

    def _on_url_changed(self, _url):
        if self._browser_disposed:
            return
        # Same-document SPA history changes may not emit loadStarted/loadFinished.
        # Release the pending-back guard after the URL settles in that case.
        if self._back_navigation_pending:
            QtCore.QTimer.singleShot(
                250, self._finish_same_document_back_navigation
            )
        QtCore.QTimer.singleShot(0, self._sync_navigation_controls)

    def _finish_same_document_back_navigation(self):
        if self._browser_disposed or self._navigation_loading:
            return
        if self._back_navigation_pending:
            self._back_navigation_pending = False
            self._back_navigation_timeout.stop()
            self._sync_navigation_controls()

    def _on_back_navigation_timeout(self):
        if self._browser_disposed or self._navigation_loading:
            return
        if self._back_navigation_pending:
            self._back_navigation_pending = False
            logger.warning("VP Sheets browser back navigation timed out")
            self.page_status.setText(self._tr("vp_browser.navigation_timeout"))
            self._sync_navigation_controls()

    def _go_back(self):
        if (
            self._browser_disposed
            or self._navigation_loading
            or self._back_navigation_pending
        ):
            return
        try:
            if not self.page.history().canGoBack():
                self._sync_navigation_controls()
                return
        except RuntimeError:
            self._sync_navigation_controls()
            return
        self._back_navigation_pending = True
        self._back_navigation_timeout.start()
        self._sync_navigation_controls()
        # Defer the history operation outside the button's signal dispatch.
        QtCore.QTimer.singleShot(0, self._perform_back_navigation)

    def _perform_back_navigation(self):
        if self._browser_disposed:
            return
        try:
            if not self.page.history().canGoBack():
                self._back_navigation_pending = False
                self._back_navigation_timeout.stop()
                self._sync_navigation_controls()
                return
            self.view.back()
        except RuntimeError as exc:
            logger.warning("VP Sheets browser back navigation failed: %s", exc)
            self._navigation_loading = False
            self._back_navigation_pending = False
            self._back_navigation_timeout.stop()
            self.page_status.setText(self._tr("vp_browser.load_failed"))
            self._sync_navigation_controls()

    def _reload(self):
        if (
            self._browser_disposed
            or self._navigation_loading
            or self._back_navigation_pending
        ):
            return
        self._renderer_crashed = False
        self._navigation_loading = True
        self._sync_navigation_controls()
        try:
            self.view.reload()
        except RuntimeError as exc:
            logger.warning("VP Sheets browser reload failed: %s", exc)
            self._navigation_loading = False
            self.page_status.setText(self._tr("vp_browser.load_failed"))
            self._sync_navigation_controls()

    def _on_renderer_terminated(self, status, exit_code):
        if self._browser_disposed:
            return
        self._renderer_crashed = True
        self._navigation_loading = False
        self._back_navigation_pending = False
        self._back_navigation_timeout.stop()
        logger.error(
            "VP Sheets WebEngine renderer terminated (status=%s, exit_code=%s)",
            status,
            exit_code,
        )
        self.page_status.setText(self._tr("vp_browser.renderer_crashed"))
        self._sync_navigation_controls()

    def _update_load_progress(self, progress):
        if progress < 100:
            self.page_status.setText(
                self._tr('vp_browser.loading_progress', value=int(progress))
            )

    def _on_load_finished(self, ok):
        if self._browser_disposed:
            return
        self._navigation_loading = False
        self._back_navigation_pending = False
        self._back_navigation_timeout.stop()
        self._sync_navigation_controls()
        if not ok:
            if self._renderer_crashed:
                self.page_status.setText(self._tr("vp_browser.renderer_crashed"))
                return
            self.page_status.setText(self._tr('vp_browser.load_failed'))
            if not self._external_fallback_opened:
                self._external_fallback_opened = True
                self.page_status.setText(self._tr('vp_browser.fallback_external'))
                target = self.view.url()
                if not target.isValid() or target.isEmpty():
                    target = QtCore.QUrl(VP_SHEETS_URL)
                QtGui.QDesktopServices.openUrl(target)
            return

        self.page_status.setText(self._tr('vp_browser.ready'))
        if ok and not self._initial_query_applied:
            self._initial_query_applied = True
            if self.search_query:
                QtCore.QTimer.singleShot(500, self._apply_initial_search)
            else:
                QtCore.QTimer.singleShot(500, self._focus_site_search)

    def _search_from_toolbar(self):
        self.search_query = self.search_input.text().strip()
        self._initial_query_applied = True
        self._apply_initial_search()

    def _focus_site_search(self):
        self.page.runJavaScript(
            build_vp_search_focus_script(self.search_field)
        )

    def _apply_initial_search(self):
        # Fill the selected field in VP Sheets' own search UI.
        self.search_query = self.search_input.text().strip() or self.search_query
        query = json.dumps(self.search_query, ensure_ascii=False)
        search_field = json.dumps(self.search_field)
        script = f"""
        (() => {{
            const query = {query};
            const searchField = {search_field};
            const expectedPlaceholder = 'search by ' + searchField;
            const input = Array.from(document.querySelectorAll('input'))
                .find((element) => String(
                    (element.placeholder || '') + ' ' +
                    (element.getAttribute('aria-label') || '')
                ).toLowerCase().includes(expectedPlaceholder));
            if (!input) return false;
            const setter = Object.getOwnPropertyDescriptor(
                HTMLInputElement.prototype, 'value'
            ).set;
            setter.call(input, query);
            input.dispatchEvent(new Event('input', {{bubbles: true}}));
            input.dispatchEvent(new Event('change', {{bubbles: true}}));
            const button = Array.from(
                document.querySelectorAll('button, input[type="submit"]')
            ).find((element) => String(
                element.innerText || element.value || ''
            ).trim().toLowerCase() === 'search');
            if (button) button.click();
            return true;
        }})()
        """
        self.page.runJavaScript(script)

    def capture_current_sheet(self):
        self.page_status.setText(self._tr('vp_browser.capture'))
        self.page.runJavaScript(
            VP_CAPTURE_PAGE_SCRIPT,
            self._handle_page_snapshot,
        )

    def closeEvent(self, event):
        self._browser_disposed = True
        self._back_navigation_timeout.stop()
        try:
            self.view.stop()
        except RuntimeError:
            pass
        super().closeEvent(event)

    def _handle_page_snapshot(self, snapshot):
        if self._browser_disposed:
            return
        candidates = extract_vp_sheet_candidates(snapshot)
        if not candidates:
            self.page_status.setText(self._tr('vp_browser.not_found'))
            QtWidgets.QMessageBox.information(
                self,
                self._tr('ui.info'),
                self._tr('vp_browser.not_found_details'),
            )
            return

        self._show_import_preview(candidates)

    def _show_import_preview(self, candidates):
        preview = QtWidgets.QDialog(self)
        preview.setWindowTitle(self._tr('vp_browser.import_title'))
        preview.setMinimumSize(650, 540)
        layout = QtWidgets.QVBoxLayout(preview)

        layout.addWidget(QtWidgets.QLabel(self._tr('vp_browser.candidate_label')))
        candidate_list = QtWidgets.QListWidget()
        candidate_list.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        for index, (name, _content) in enumerate(candidates):
            item = QtWidgets.QListWidgetItem(name)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, index)
            candidate_list.addItem(item)
        layout.addWidget(candidate_list, 1)

        layout.addWidget(QtWidgets.QLabel(self._tr('vp_browser.song_name')))
        name_input = QtWidgets.QLineEdit(candidates[0][0])
        layout.addWidget(name_input)

        layout.addWidget(QtWidgets.QLabel(self._tr('vp_browser.notes')))
        notes_input = QtWidgets.QPlainTextEdit()
        notes_input.setReadOnly(True)
        notes_input.setPlainText(candidates[0][1])
        layout.addWidget(notes_input, 2)

        def select_candidate(row):
            if 0 <= row < len(candidates):
                name, content = candidates[row]
                name_input.setText(name)
                notes_input.setPlainText(content)

        candidate_list.currentRowChanged.connect(select_candidate)
        candidate_list.setCurrentRow(0)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        cancel_button = QtWidgets.QPushButton(self._tr('ui.cancel'))
        cancel_button.clicked.connect(preview.reject)
        buttons.addWidget(cancel_button)

        add_button = QtWidgets.QPushButton(self._tr('vp_browser.add_to_local'))
        add_button.setProperty("role", "primary")

        def confirm_import():
            name = name_input.text().strip() or "VP Sheets"
            content = notes_input.toPlainText().strip()
            if not content:
                QtWidgets.QMessageBox.warning(
                    preview, self._tr('ui.warning'), self._tr('recording.empty')
                )
                return
            self.song_added.emit(name, content)
            preview.accept()
            self.accept()

        add_button.clicked.connect(confirm_import)
        buttons.addWidget(add_button)
        layout.addLayout(buttons)
        preview.exec()


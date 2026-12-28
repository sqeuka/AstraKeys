"""Top-level notes overlay widget with injectable app and platform services."""

from __future__ import annotations

import html
import json
import logging
import math
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Protocol

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.recordings import atomic_write_json
from astrakeys_ui.theme_engine import _is_valid_theme_color

logger = logging.getLogger(__name__)


class OverlayWindowState(Protocol):
    title: str
    visible: bool
    minimized: bool
    bounds: tuple[int, int, int, int]


class OverlayWindowBackend(Protocol):
    @property
    def available(self) -> bool: ...

    def list_visible_windows(
        self,
        *,
        exclude_handles: Iterable[int] = (),
    ) -> list[tuple[str, int]]: ...

    def resolve_window(
        self,
        title: str,
        *,
        preferred_handle: int | None = None,
    ) -> int | None: ...

    def get_window_state(self, handle: int) -> OverlayWindowState | None: ...


class NoteOverlayWindow(QtWidgets.QWidget):
    def __init__(
        self,
        bot=None,
        parent_gui=None,
        *,
        translate: Callable[..., str],
        theme_provider: Callable[[], Mapping[str, str]],
        settings_path: str | Path,
        window_backend: OverlayWindowBackend,
    ):
        # Keep the overlay as an independent top-level window so it remains
        # visible over the selected app even when the main AstraKeys window is minimised.
        super().__init__(None)
        self.bot = bot
        self.parent_gui = parent_gui
        self._translate = translate
        self._theme_provider = theme_provider
        self._settings_path = Path(settings_path)
        self._window_backend = window_backend
        self.setWindowFlags(QtCore.Qt.WindowType.WindowStaysOnTopHint |
                            QtCore.Qt.WindowType.FramelessWindowHint |
                            QtCore.Qt.WindowType.Tool)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.opacity = 0.92
        self.font_size = 18
        self.lines = 4
        self.chars_per_line = 50
        self.bg_color = "#0a0a0a"
        self.text_color = "#ffd86a"
        self.highlight_bg = "rgba(255,216,106,0.35)"
        self.accent_color = "#d4af37"
        self.target_hwnd = None
        self.target_title = ""
        self.target_anchor = "top-right"
        self.user_hidden = False
        self._target_was_available = False
        self.dragging = False
        self.drag_pos = None
        self.init_ui()
        self.load_settings()
        self._apply_theme_from_current()
        self.apply_settings()
        screen = QtWidgets.QApplication.primaryScreen().geometry()
        self._preferred_overlay_size = (520, 240)
        self.resize(*self._preferred_overlay_size)
        self.move(screen.width() // 2 - self.width() // 2,
                    screen.height() - self.height() - 80)
        self.update_timer = QtCore.QTimer()
        self.update_timer.timeout.connect(self._perform_update)
        self.update_timer.timeout.connect(self._track_target_window)
        self.update_timer.start(150)
        self.pending_update = None
        self.setWindowOpacity(0.0)

    def init_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        # A floating overlay must fit the selected target, even on smaller
        # windows. The tracking routine owns the available-size constraint.
        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
        self.setMinimumSize(0, 0)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(5)
        top_bar = QtWidgets.QWidget()
        top_bar.setStyleSheet("background: transparent;")
        tbl = QtWidgets.QHBoxLayout(top_bar)
        tbl.setContentsMargins(0, 0, 0, 0)
        self.song_title = QtWidgets.QLabel("AstraKeys")
        tbl.addWidget(self.song_title)
        self.progress_label = QtWidgets.QLabel("0%")
        self.progress_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        tbl.addWidget(self.progress_label, 1)
        self.target_btn = self._btn("▣", 'overlay.target_tooltip')
        self.target_btn.clicked.connect(self.select_target_window)
        tbl.addWidget(self.target_btn)
        self.pin_btn = self._btn("📌", 'overlay.pin_tooltip')
        self.opacity_btn = self._btn("◐", 'overlay.opacity_tooltip')
        self.close_btn = self._btn("✕", 'overlay.close_tooltip')
        tbl.addWidget(self.pin_btn)
        tbl.addWidget(self.opacity_btn)
        tbl.addWidget(self.close_btn)
        layout.addWidget(top_bar)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)
        self.note_label = QtWidgets.QLabel()
        self.note_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)
        bottom = QtWidgets.QWidget()
        bottom.setStyleSheet("background: transparent;")
        bbl = QtWidgets.QHBoxLayout(bottom)
        bbl.setContentsMargins(0, 0, 0, 0)
        self.status_label = QtWidgets.QLabel("—")
        bbl.addWidget(self.status_label)
        self.pos_label = QtWidgets.QLabel("0/0")
        self.pos_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        bbl.addWidget(self.pos_label, 1)
        layout.addWidget(bottom)
        self.pin_btn.clicked.connect(self.toggle_pin)
        self.opacity_btn.clicked.connect(self.show_opacity_menu)
        self.close_btn.clicked.connect(self.hide_with_fade)
        self.title_bar = top_bar

    def _btn(self, text, tip_key):
        b = QtWidgets.QPushButton(text)
        b.setFixedSize(26, 26)
        b.setToolTip(self._translate(tip_key))
        b.setStyleSheet(f"""QPushButton {{background: transparent; border: 1px solid {self.accent_color}55;
            border-radius: 6px; color: {self.text_color}; font-size: 13px;}}
            QPushButton:hover {{background: {self.highlight_bg}; border-color: {self.accent_color};}}""")
        return b

    def refresh_tooltips(self):
        self.target_btn.setToolTip(self._translate('overlay.target_tooltip'))
        self.pin_btn.setToolTip(self._translate('overlay.pin_tooltip'))
        self.opacity_btn.setToolTip(self._translate('overlay.opacity_tooltip'))
        self.close_btn.setToolTip(self._translate('overlay.close_tooltip'))

    def _apply_theme_from_current(self):
        t = self._theme_provider()
        self.bg_color = t['overlay_bg']
        self.text_color = t['overlay_text']
        self.accent_color = t['overlay_accent']
        self.highlight_bg = t['overlay_highlight']

    def update_metadata(self, song_name, progress, is_playing, is_playback):
        self.song_title.setText((song_name or "AstraKeys")[:30])
        p = progress if progress is not None else 0
        self.progress_label.setText(f"{p}%")
        self.progress_bar.setValue(p)
        if is_playback:
            status = self._translate('status.playback')
        else:
            status = self._translate('status.playing') if is_playing else self._translate('status.paused')
        self.status_label.setText(status)

    def update_notes(self, song, current_pos, lines=None, cpl=None):
        self.pending_update = (song, current_pos, lines or self.lines, cpl or self.chars_per_line)

    def _perform_update(self):
        if self.pending_update is None:
            return
        song, pos, lines, cpl = self.pending_update
        self.pending_update = None
        try:
            if not song or pos >= len(song):
                self.note_label.setText("")
                return
            end = min(len(song), pos + lines * cpl)
            text = song[pos:end]
            text = re.sub(r'\x01(-?\d+)\x02', r' ⟨\1⟩ ', text)
            chunks = []
            cur = ""
            i = 0
            while i < len(text):
                c = text[i]
                cur += c
                if c == '[':
                    j = i + 1
                    while j < len(text) and text[j] != ']':
                        j += 1
                    if j < len(text):
                        cur += text[i + 1:j + 1]
                        i = j + 1
                        if len(cur) >= cpl:
                            chunks.append(cur); cur = ""
                        continue
                i += 1
                if len(cur) >= cpl:
                    chunks.append(cur); cur = ""
            if cur:
                chunks.append(cur)
            chunks = chunks[:lines]
            parts = []
            if chunks:
                first = chunks[0]
                if first:
                    parts.append(
                        f'<span style="background-color:{self.highlight_bg}; '
                        f'color:{self.text_color}; font-weight:bold; padding:0 3px; '
                        f'border-radius:3px; border:1px solid {self.accent_color};">'
                        f'{html.escape(first[0])}</span>'
                        f'<span style="color:{self.text_color};">{html.escape(first[1:])}</span>')
                for line in chunks[1:]:
                    parts.append(f'<span style="color:{self.text_color};">{html.escape(line)}</span>')
            self.note_label.setText("<br>".join(parts))
            self.pos_label.setText(f"{pos}/{len(song)}")
        except (AttributeError, IndexError, RuntimeError, TypeError, ValueError) as exc:
            logger.error("Overlay update failed: %s", exc)

    def apply_settings(self):
        self.note_label.setStyleSheet(f"""QLabel {{background: {self.bg_color}; color: {self.text_color};
            font-family: 'Consolas','Courier New',monospace; font-size: {self.font_size}px;
            border: 1px solid {self.accent_color}; border-radius: 8px; padding: 8px;}}""")
        self.song_title.setStyleSheet(f"color:{self.text_color};font-weight:bold;font-size:13px;background:transparent;")
        self.progress_label.setStyleSheet(f"color:{self.accent_color};font-size:12px;background:transparent;")
        self.status_label.setStyleSheet(f"color:{self.accent_color};font-size:11px;background:transparent;")
        self.pos_label.setStyleSheet(f"color:{self.text_color};font-size:11px;background:transparent;")
        self.progress_bar.setStyleSheet(f"""QProgressBar {{background: {self.bg_color};
            border: 1px solid {self.accent_color}66; border-radius: 4px; height: 8px;
            text-align: center; color: transparent;}}
            QProgressBar::chunk {{background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {self.accent_color}, stop:1 {self.text_color}); border-radius: 3px;}}""")

    @staticmethod
    def _bounded_number(value, default, minimum, maximum, *, integer=False):
        if isinstance(value, bool):
            return default
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(number) or not minimum <= number <= maximum:
            return default
        if integer:
            if not number.is_integer():
                return default
            return int(number)
        return number

    @staticmethod
    def _safe_window_title(value):
        if not isinstance(value, str):
            return ""
        title = value.strip()
        if len(title) > 256 or any(ord(char) < 32 for char in title):
            return ""
        return title

    def load_settings(self):
        try:
            if not self._settings_path.exists():
                return
            if self._settings_path.stat().st_size > 64 * 1024:
                logger.warning("Overlay settings file is too large; using defaults")
                return
            with self._settings_path.open(encoding="utf-8") as file:
                settings = json.load(file)
            if not isinstance(settings, dict):
                logger.warning("Overlay settings must be a JSON object; using defaults")
                return

            self.opacity = self._bounded_number(
                settings.get("opacity", self.opacity),
                self.opacity,
                0.01,
                1.0,
            )
            self.font_size = self._bounded_number(
                settings.get("font_size", self.font_size),
                self.font_size,
                8,
                60,
                integer=True,
            )
            self.lines = self._bounded_number(
                settings.get("lines", self.lines),
                self.lines,
                1,
                12,
                integer=True,
            )
            self.chars_per_line = self._bounded_number(
                settings.get("chars_per_line", self.chars_per_line),
                self.chars_per_line,
                10,
                120,
                integer=True,
            )

            for key in ("bg_color", "text_color", "highlight_bg", "accent_color"):
                value = settings.get(key)
                if (
                    isinstance(value, str)
                    and len(value) <= 64
                    and _is_valid_theme_color(value)
                ):
                    setattr(self, key, value.strip())

            self.target_title = self._safe_window_title(
                settings.get("target_title", self.target_title)
            )
            target_anchor = settings.get("target_anchor", self.target_anchor)
            if isinstance(target_anchor, str) and target_anchor in {
                "top-left",
                "top-right",
                "bottom-left",
                "bottom-right",
            }:
                self.target_anchor = target_anchor
        except (OSError, UnicodeError, TypeError, ValueError) as exc:
            logger.debug("Overlay settings could not be loaded: %s", exc)

    def save_settings(self):
        try:
            atomic_write_json(
                self._settings_path,
                {
                    key: getattr(self, key)
                    for key in (
                        "opacity",
                        "font_size",
                        "lines",
                        "chars_per_line",
                        "bg_color",
                        "text_color",
                        "highlight_bg",
                        "accent_color",
                        "target_title",
                        "target_anchor",
                    )
                },
            )
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("Overlay settings could not be saved: %s", exc)
            return False

    def contextMenuEvent(self, e):
        m = QtWidgets.QMenu(self)
        fs = m.addMenu(self._translate('overlay.font_size'))
        for s in (14, 16, 18, 20, 24, 28):
            a = fs.addAction(f"{s}px")
            a.triggered.connect(lambda _, s=s: self._set_font_size(s))
        ls = m.addMenu(self._translate('overlay.lines'))
        for l in (2, 3, 4, 5, 6):
            a = ls.addAction(str(l))
            a.triggered.connect(lambda _, l=l: self._set_lines(l))
        m.addSeparator()
        r = m.addAction(self._translate('overlay.reset'))
        r.triggered.connect(self.reset_settings)
        m.exec(e.globalPos())

    def _set_font_size(self, s):
        self.font_size = s; self.apply_settings(); self.save_settings()

    def _set_lines(self, l):
        self.lines = l; self.save_settings()

    def reset_settings(self):
        self._apply_theme_from_current()
        self.opacity = 0.92; self.font_size = 18; self.lines = 4; self.chars_per_line = 50
        self.apply_settings(); self.save_settings()

    def show_with_fade(self):
        self.user_hidden = False
        self.setWindowOpacity(0.0)
        super().show()
        anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(280)
        anim.setStartValue(0.0)
        anim.setEndValue(self.opacity)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        anim.start()
        self._fade_anim = anim   # ← держим ссылку, чтобы GC не съел

    def hide_with_fade(self):
        self.user_hidden = True
        anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(220)
        anim.setStartValue(self.windowOpacity())
        anim.setEndValue(0.0)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.InCubic)
        anim.finished.connect(self.hide)
        anim.start()
        self._fade_anim = anim

    def mousePressEvent(self, e):
        if (e.button() == QtCore.Qt.MouseButton.LeftButton
                and self.title_bar.geometry().contains(e.position().toPoint())):
            self.dragging = True
            self.drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.dragging and e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self.drag_pos)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self.dragging = False
        super().mouseReleaseEvent(e)

    def _visible_windows(self):
        """Return titled, visible top-level windows excluding AstraKeys itself."""
        own_handles = set()
        try:
            own_handles.add(int(self.winId()))
        except (RuntimeError, TypeError, ValueError) as exc:
            logger.debug("Could not read overlay window handle: %s", exc)
        if self.parent_gui is not None:
            try:
                own_handles.add(int(self.parent_gui.winId()))
            except (RuntimeError, TypeError, ValueError) as exc:
                logger.debug("Could not read parent window handle: %s", exc)
        return self._window_backend.list_visible_windows(exclude_handles=own_handles)

    def select_target_window(self):
        """Choose the application window the floating notes should follow."""
        if not self._window_backend.available:
            QtWidgets.QMessageBox.information(
                self,
                self._translate("overlay.select_title"),
                self._translate("overlay.windows_unavailable"),
            )
            return

        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(self._translate("overlay.select_title"))
        dialog.setMinimumWidth(430)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(10)

        window_label = QtWidgets.QLabel(self._translate("overlay.select_window"))
        layout.addWidget(window_label)
        window_combo = QtWidgets.QComboBox()
        window_combo.setMinimumHeight(36)
        window_combo.addItem(self._translate("overlay.desktop"), 0)
        windows = self._visible_windows()
        for title, hwnd in windows:
            window_combo.addItem(title, hwnd)
        if self.target_title:
            for index in range(1, window_combo.count()):
                if window_combo.itemText(index) == self.target_title:
                    window_combo.setCurrentIndex(index)
                    break
        else:
            window_combo.setCurrentIndex(0)
        layout.addWidget(window_combo)

        position_label = QtWidgets.QLabel(self._translate("overlay.position"))
        layout.addWidget(position_label)
        position_combo = QtWidgets.QComboBox()
        anchors = (
            ("top-left", "overlay.top_left"),
            ("top-right", "overlay.top_right"),
            ("bottom-left", "overlay.bottom_left"),
            ("bottom-right", "overlay.bottom_right"),
        )
        for value, label_key in anchors:
            position_combo.addItem(self._translate(label_key), value)
        anchor_index = position_combo.findData(self.target_anchor)
        position_combo.setCurrentIndex(max(0, anchor_index))
        layout.addWidget(position_combo)

        note = QtWidgets.QLabel(
            self._translate("overlay.select_hint")
        )
        note.setWordWrap(True)
        note.setObjectName("status_normal")
        layout.addWidget(note)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(self._translate("ui.ok"))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(self._translate("ui.cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return

        hwnd = int(window_combo.currentData() or 0)
        self.target_hwnd = hwnd or None
        self.target_title = window_combo.currentText() if hwnd else ""
        self.target_anchor = str(position_combo.currentData() or "top-right")
        self._target_was_available = False
        self.user_hidden = False
        self.save_settings()
        if self.target_hwnd:
            self._track_target_window()
        else:
            self.show()

    def _resolve_target_hwnd(self):
        """Resolve the selected target by its saved native handle or title."""
        self.target_hwnd = self._window_backend.resolve_window(
            self.target_title,
            preferred_handle=self.target_hwnd,
        )
        return self.target_hwnd

    def _track_target_window(self):
        """Keep the overlay attached to the selected app without stealing focus."""
        if not self.target_title or self.user_hidden or not self._window_backend.available:
            return
        hwnd = self._resolve_target_hwnd()
        if hwnd is None:
            if self._target_was_available:
                self.hide()
            return

        state = self._window_backend.get_window_state(hwnd)
        if state is None:
            if self._target_was_available:
                self.hide()
            return

        self._target_was_available = True
        try:
            if state.title and state.title != self.target_title:
                self.target_title = state.title
                self.save_settings()
            if not state.visible or state.minimized:
                self.hide()
                return

            left, top, right, bottom = state.bounds
            margin = 14
            available_width = max(0, right - left - 2 * margin)
            available_height = max(0, bottom - top - 2 * margin)
            if available_width < 200 or available_height < 140:
                # A floating panel that cannot fit should stay hidden rather
                # than cover unrelated windows outside the selected target.
                self.hide()
                return

            preferred_width, preferred_height = self._preferred_overlay_size
            own_width = min(preferred_width, available_width)
            own_height = min(preferred_height, available_height)
            if self.width() != own_width or self.height() != own_height:
                self.resize(own_width, own_height)
            if self.target_anchor == "top-left":
                x, y = left + margin, top + margin
            elif self.target_anchor == "bottom-left":
                x, y = left + margin, bottom - own_height - margin
            elif self.target_anchor == "bottom-right":
                x, y = right - own_width - margin, bottom - own_height - margin
            else:
                x, y = right - own_width - margin, top + margin

            x = max(left + margin, min(x, right - own_width - margin))
            y = max(top + margin, min(y, bottom - own_height - margin))
            if self.pos().x() != x or self.pos().y() != y:
                self.move(x, y)
            if not self.isVisible():
                self.setWindowOpacity(self.opacity)
                self.show()
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            logger.debug("Overlay target tracking skipped: %s", exc)

    def toggle_pin(self):
        flags = self.windowFlags()
        if flags & QtCore.Qt.WindowType.WindowStaysOnTopHint:
            self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint, False)
            self.pin_btn.setText("◻")
        else:
            self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint, True)
            self.pin_btn.setText("📌")
        self.show()

    def show_opacity_menu(self):
        m = QtWidgets.QMenu(self)
        a = m.addAction(self._translate('overlay.opacity_1pct')); a.setData(0.01)
        for v in range(5, 101, 5):
            a = m.addAction(f"{v}%"); a.setData(v / 100.0)
        act = m.exec(self.opacity_btn.mapToGlobal(QtCore.QPoint(0, self.opacity_btn.height())))
        if act:
            self.opacity = act.data()
            self.setWindowOpacity(self.opacity)
            self.save_settings()

    def closeEvent(self, e):
        self.user_hidden = True
        self.save_settings(); self.hide(); e.ignore()


# ═══════════════════════════════════════════════════════════════════
#                        PEDAL DIALOG
# ═══════════════════════════════════════════════════════════════════

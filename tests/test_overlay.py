from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PyQt6 import QtWidgets

from astrakeys_ui.overlay import NoteOverlayWindow


class FakeWindowBackend:
    available = True

    def __init__(self):
        self.excluded_handles = set()
        self.resolved_request = None

    def list_visible_windows(self, *, exclude_handles=()):
        self.excluded_handles = {int(handle) for handle in exclude_handles}
        return [("Sample Window", 42)]

    def resolve_window(self, title, *, preferred_handle=None):
        self.resolved_request = (title, preferred_handle)
        return preferred_handle or 84

    def get_window_state(self, handle):
        return None


def _get_application():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _translate(key: str, **_kwargs) -> str:
    return key


def _theme():
    return {
        "overlay_bg": "#121212",
        "overlay_text": "#eeeeee",
        "overlay_accent": "#44aaff",
        "overlay_highlight": "rgba(68,170,255,0.25)",
    }


def test_overlay_injects_theme_window_backend_and_settings_path(tmp_path):
    app = _get_application()
    settings_path = tmp_path / "overlay.json"
    settings_path.write_text(
        json.dumps({"font_size": 22, "lines": 5}),
        encoding="utf-8",
    )
    backend = FakeWindowBackend()
    overlay = NoteOverlayWindow(
        translate=_translate,
        theme_provider=_theme,
        settings_path=settings_path,
        window_backend=backend,
    )
    overlay.update_timer.stop()

    assert overlay.font_size == 22
    assert overlay.lines == 5
    assert overlay.bg_color == "#121212"
    assert overlay.text_color == "#eeeeee"
    assert overlay._visible_windows() == [("Sample Window", 42)]
    assert int(overlay.winId()) in backend.excluded_handles

    overlay.target_title = "Sample Window"
    overlay.target_hwnd = 42
    assert overlay._resolve_target_hwnd() == 42
    assert backend.resolved_request == ("Sample Window", 42)

    overlay.font_size = 27
    assert overlay.save_settings() is True
    saved = json.loads(settings_path.read_text(encoding="utf-8"))
    assert saved["font_size"] == 27
    assert saved["lines"] == 5

    overlay.close()
    app.processEvents()


def test_overlay_import_does_not_load_application_composition_root():
    repository_root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            ("import sys; import astrakeys_ui.overlay; "
            "assert 'AstraKeys' not in sys.modules"),
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr



def test_overlay_save_settings_reports_write_failure(tmp_path):
    app = _get_application()
    settings_path = tmp_path / "overlay.json"
    settings_path.mkdir()
    overlay = NoteOverlayWindow(
        translate=_translate,
        theme_provider=_theme,
        settings_path=settings_path,
        window_backend=FakeWindowBackend(),
    )
    overlay.update_timer.stop()

    assert overlay.save_settings() is False

    overlay.close()
    app.processEvents()


def test_overlay_rejects_out_of_range_geometry_and_untrusted_style_values(tmp_path):
    app = _get_application()
    settings_path = tmp_path / "overlay.json"
    settings_path.write_text(
        json.dumps(
            {
                "opacity": 4.0,
                "font_size": 10000,
                "lines": -5,
                "chars_per_line": 1,
                "bg_color": "#ffffff; background-image: url(file:///secret)",
                "text_color": "red; QWidget { color: red }",
                "highlight_bg": "rgba(255,0,0,100)",
                "accent_color": "not-a-color",
                "target_title": "x" * 1000,
                "target_anchor": ["top-left"],
            }
        ),
        encoding="utf-8",
    )
    overlay = NoteOverlayWindow(
        translate=_translate,
        theme_provider=_theme,
        settings_path=settings_path,
        window_backend=FakeWindowBackend(),
    )
    overlay.update_timer.stop()
    # Re-read after the theme provider has initialized the normal palette,
    # so the assertions exercise settings validation rather than theme reset.
    overlay.load_settings()

    assert overlay.opacity == 0.92
    assert overlay.font_size == 18
    assert overlay.lines == 4
    assert overlay.chars_per_line == 50
    assert overlay.bg_color == "#121212"
    assert overlay.text_color == "#eeeeee"
    assert overlay.highlight_bg == "rgba(68,170,255,0.25)"
    assert overlay.accent_color == "#44aaff"
    assert overlay.target_title == ""
    assert overlay.target_anchor == "top-right"

    overlay.close()
    app.processEvents()


def test_overlay_atomic_save_preserves_previous_file_on_invalid_state(tmp_path):
    app = _get_application()
    settings_path = tmp_path / "overlay.json"
    original = {"font_size": 20, "lines": 5}
    settings_path.write_text(json.dumps(original), encoding="utf-8")
    overlay = NoteOverlayWindow(
        translate=_translate,
        theme_provider=_theme,
        settings_path=settings_path,
        window_backend=FakeWindowBackend(),
    )
    overlay.update_timer.stop()

    overlay.opacity = float("nan")
    assert overlay.save_settings() is False
    assert json.loads(settings_path.read_text(encoding="utf-8")) == original
    assert not list(tmp_path.glob(".overlay.json.*.tmp"))

    overlay.close()
    app.processEvents()


def test_overlay_resizes_to_fit_target_window_and_restores_preferred_size(tmp_path):
    from types import SimpleNamespace

    app = _get_application()
    settings_path = tmp_path / "overlay.json"
    backend = FakeWindowBackend()
    backend.get_window_state = lambda _handle: SimpleNamespace(
        title="Sample Window",
        visible=True,
        minimized=False,
        bounds=(100, 100, 400, 300),
    )
    overlay = NoteOverlayWindow(
        translate=_translate,
        theme_provider=_theme,
        settings_path=settings_path,
        window_backend=backend,
    )
    overlay.update_timer.stop()
    overlay.target_title = "Sample Window"
    overlay.target_hwnd = 42
    overlay.target_anchor = "bottom-right"

    overlay._track_target_window()

    assert overlay.width() == 272
    assert overlay.height() == 172
    assert overlay.x() >= 114
    assert overlay.y() >= 114
    assert overlay.x() + overlay.width() <= 386
    assert overlay.y() + overlay.height() <= 286
    assert overlay.isVisible()

    backend.get_window_state = lambda _handle: SimpleNamespace(
        title="Sample Window",
        visible=True,
        minimized=False,
        bounds=(100, 100, 900, 700),
    )
    overlay._track_target_window()

    assert overlay.width() == 520
    assert overlay.height() == 240
    assert overlay.isVisible()

    overlay.close()
    app.processEvents()


def test_overlay_hides_when_target_window_is_too_small_to_contain_it(tmp_path):
    from types import SimpleNamespace

    app = _get_application()
    backend = FakeWindowBackend()
    backend.get_window_state = lambda _handle: SimpleNamespace(
        title="Sample Window",
        visible=True,
        minimized=False,
        bounds=(100, 100, 260, 220),
    )
    overlay = NoteOverlayWindow(
        translate=_translate,
        theme_provider=_theme,
        settings_path=tmp_path / "overlay.json",
        window_backend=backend,
    )
    overlay.update_timer.stop()
    overlay.target_title = "Sample Window"
    overlay.target_hwnd = 42

    overlay._track_target_window()

    assert not overlay.isVisible()

    overlay.close()
    app.processEvents()


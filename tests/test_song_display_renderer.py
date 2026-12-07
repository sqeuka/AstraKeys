from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from astrakeys_core.notes import (
    MIXED_TOKEN_RE,
    TIMED_MARKER,
    TRANSPOSE_END,
    TRANSPOSE_START,
)
from astrakeys_ui.song_display import update_song_display


class FakeDisplay:
    def __init__(self):
        self.html = None
        self.text = None
        self.calls = 0

    def setHtml(self, value):
        self.calls += 1
        self.html = value

    def setPlainText(self, value):
        self.calls += 1
        self.text = value


def _host(song, note_index=0):
    return SimpleNamespace(
        bot=SimpleNamespace(song=song, note_index=note_index),
        song_display=FakeDisplay(),
        _song_display_cache=None,
        _song_display_last_pos=-1,
    )


THEME = {
    "text_muted": "#777777",
    "selection": "#333333",
    "accent_press": "#ffffff",
}


def test_renderer_clears_display_and_cache_for_empty_song():
    host = _host("")
    host._song_display_cache = {"song": "old"}

    update_song_display(host, theme_provider=lambda: THEME)

    assert host.song_display.text == ""
    assert host._song_display_cache is None
    assert host._song_display_last_pos == -1


def test_renderer_shows_event_count_for_timed_note_songs():
    content = "q w e [QW] {120ms release}"
    host = _host(TIMED_MARKER + content)

    update_song_display(host, theme_provider=lambda: THEME)

    count = len(MIXED_TOKEN_RE.findall(content))
    assert host.song_display.text.startswith(f"[Timed notes · {count} events]")
    assert content in host.song_display.text


def test_renderer_caches_visible_text_and_skips_unchanged_cursor_positions():
    host = _host("q w e")

    update_song_display(host, theme_provider=lambda: THEME)
    assert host.song_display.html is not None
    initial_calls = host.song_display.calls
    initial_cache = host._song_display_cache

    update_song_display(host, theme_provider=lambda: THEME)
    assert host.song_display.calls == initial_calls
    assert host._song_display_cache is initial_cache

    host.bot.note_index = 1
    update_song_display(host, theme_provider=lambda: THEME)
    assert host.song_display.calls == initial_calls + 1


def test_renderer_replaces_transpose_directives_with_visible_markers():
    song = f"q{TRANSPOSE_START}3{TRANSPOSE_END}w"
    host = _host(song)

    update_song_display(host, theme_provider=lambda: THEME)

    assert "⟨+3⟩" in host._song_display_cache["vis_str"]


def test_renderer_escapes_song_text_before_inserting_html():
    host = _host("<script>")

    update_song_display(host, theme_provider=lambda: THEME)

    assert "&lt;" in host.song_display.html
    assert "<script>" not in host.song_display.html


def test_song_display_renderer_import_does_not_load_application_composition_root():
    script = (
        "import sys; "
        "import astrakeys_ui.song_display; "
        "assert 'AstraKeys' not in sys.modules"
    )
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=30,
    )

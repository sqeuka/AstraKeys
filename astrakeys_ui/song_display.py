"""Render the note-position preview without depending on the main window module."""

from __future__ import annotations

import html
from collections.abc import Callable

from astrakeys_core.notes import (
    MIXED_TOKEN_RE,
    TIMED_MARKER,
    TRANSPOSE_END,
    TRANSPOSE_START,
)


def update_song_display(host, *, theme_provider: Callable[[], dict]) -> None:
    """Update a host's preview widget and cache the visible song projection."""
    bot = host.bot
    display = host.song_display
    if not bot.song:
        display.setPlainText("")
        host._song_display_cache = None
        host._song_display_last_pos = -1
        return
    if bot.song.startswith(TIMED_MARKER):
        content = bot.song[len(TIMED_MARKER):]
        total = len(MIXED_TOKEN_RE.findall(content))
        preview = content[:400]
        display.setPlainText(f"[Timed notes · {total} events]\n{preview}")
        return

    pos = bot.note_index
    cached = getattr(host, "_song_display_cache", None)
    if cached is None or cached["song"] != bot.song:
        song = bot.song
        visible = []
        vis_to_orig = []
        index = 0
        while index < len(song):
            char = song[index]
            if char == TRANSPOSE_START:
                end = song.find(TRANSPOSE_END, index)
                if end != -1:
                    try:
                        value = int(song[index + 1:end])
                        marker_text = f"⟨{value:+d}⟩"
                    except ValueError:
                        marker_text = "⟨?⟩"
                    for marker_char in marker_text:
                        visible.append(marker_char)
                        vis_to_orig.append(index)
                    index = end + 1
                    continue
            visible.append(char)
            vis_to_orig.append(index)
            index += 1
        cached = {
            "song": bot.song,
            "vis_str": "".join(visible),
            "vis_to_orig": vis_to_orig,
        }
        host._song_display_cache = cached
        # A new song can start at the same note index as the previous one.
        # Force one repaint even when the cursor position itself is unchanged.
        host._song_display_last_pos = -1

    last_pos = getattr(host, "_song_display_last_pos", -1)
    if last_pos == pos:
        return
    host._song_display_last_pos = pos

    visible_text = cached["vis_str"]
    visible_positions = cached["vis_to_orig"]
    chars_per_line, line_count = 45, 3
    window_size = chars_per_line * line_count
    visible_pos = len(visible_text)
    for visible_index, original_index in enumerate(visible_positions):
        if original_index >= pos:
            visible_pos = visible_index
            break
    start_index = max(0, visible_pos - window_size // 3)
    display_text = visible_text[start_index:start_index + window_size]
    cursor_index = visible_pos - start_index
    theme = theme_provider()
    if 0 <= cursor_index < len(display_text):
        before = html.escape(display_text[:cursor_index])
        current = html.escape(display_text[cursor_index:cursor_index + 1])
        after = html.escape(display_text[cursor_index + 1:])
        display.setHtml(
            f'<span style="color:{theme["text_muted"]};">{before}</span>'
            f'<span style="background-color:{theme["selection"]}; '
            f'color:{theme["accent_press"]}; font-weight:bold; padding:0 4px; '
            f'border-radius:3px;">{current}</span>'
            f'<span style="color:{theme["text_muted"]};">{after}</span>'
        )
    else:
        display.setPlainText(display_text)

"""Application services for local playlist mutations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from astrakeys_core.notes import sanitize_note_text
from astrakeys_core.playlist_library import allocate_unique_song_name

PlaylistEntry = tuple[str, str]


@dataclass(frozen=True)
class PlaylistAddResult:
    songs: tuple[PlaylistEntry, ...]
    index: int | None
    name: str | None
    content: str | None
    was_empty: bool
    reason: str | None = None

    @property
    def added(self) -> bool:
        return self.reason is None and self.index is not None


@dataclass(frozen=True)
class PlaylistRenameResult:
    songs: tuple[PlaylistEntry, ...]
    index: int
    name: str
    content: str


@dataclass(frozen=True)
class PlaylistRemoveResult:
    songs: tuple[PlaylistEntry, ...]
    selected_index: int
    removed_song: PlaylistEntry
    removed_current: bool


@dataclass(frozen=True)
class PlaylistReorderResult:
    songs: tuple[PlaylistEntry, ...]
    selected_index: int


class PlaylistService:
    """Apply playlist changes without depending on Qt or the playback bot.

    The service owns note sanitization, duplicate detection, unique naming and
    selected-row preservation. Callers remain responsible for persistence and
    synchronizing playback state with the selected song.
    """

    def add_song(
        self,
        playlist: Sequence[PlaylistEntry],
        name: str,
        content: str,
        *,
        reject_duplicate_content: bool = False,
    ) -> PlaylistAddResult:
        current = tuple(playlist)
        sanitized = sanitize_note_text(content)
        if not isinstance(sanitized, str) or not sanitized.strip():
            return PlaylistAddResult(
                songs=current,
                index=None,
                name=None,
                content=None,
                was_empty=not current,
                reason="empty",
            )

        clean_content = sanitized.strip()
        if reject_duplicate_content and any(
            str(existing_content or "").strip() == clean_content
            for _existing_name, existing_content in current
        ):
            return PlaylistAddResult(
                songs=current,
                index=None,
                name=None,
                content=None,
                was_empty=not current,
                reason="duplicate",
            )

        base_name = str(name or "").strip() or f"Song {len(current) + 1}"
        existing_names = {
            str(existing_name or "").casefold()
            for existing_name, _existing_content in current
        }
        unique_name = allocate_unique_song_name(base_name, existing_names)
        updated = current + ((unique_name, sanitized),)
        return PlaylistAddResult(
            songs=updated,
            index=len(updated) - 1,
            name=unique_name,
            content=sanitized,
            was_empty=not current,
        )

    def rename_song(
        self,
        playlist: Sequence[PlaylistEntry],
        index: int,
        new_name: str,
    ) -> PlaylistRenameResult | None:
        current = list(playlist)
        if index < 0 or index >= len(current):
            return None

        clean_name = str(new_name or "").strip()
        if not clean_name:
            return None

        _old_name, content = current[index]
        existing_names = {
            str(existing_name or "").casefold()
            for row, (existing_name, _existing_content) in enumerate(current)
            if row != index
        }
        unique_name = allocate_unique_song_name(clean_name, existing_names)
        current[index] = (unique_name, content)
        return PlaylistRenameResult(
            songs=tuple(current),
            index=index,
            name=unique_name,
            content=content,
        )

    def remove_song(
        self,
        playlist: Sequence[PlaylistEntry],
        index: int,
        selected_index: int,
    ) -> PlaylistRemoveResult | None:
        current = list(playlist)
        if index < 0 or index >= len(current):
            return None

        removed = current.pop(index)
        removed_current = index == selected_index
        if index < selected_index:
            next_selected = selected_index - 1
        elif removed_current:
            next_selected = min(index, max(0, len(current) - 1))
        else:
            next_selected = selected_index

        if not current:
            next_selected = 0

        return PlaylistRemoveResult(
            songs=tuple(current),
            selected_index=next_selected,
            removed_song=removed,
            removed_current=removed_current,
        )

    def reorder_playlist(
        self,
        playlist: Sequence[PlaylistEntry],
        current_song: PlaylistEntry,
        previous_index: int,
    ) -> PlaylistReorderResult:
        reordered = tuple(playlist)
        matching_rows = [
            row for row, song in enumerate(reordered) if song == current_song
        ]
        if matching_rows:
            selected_index = min(
                matching_rows,
                key=lambda row: abs(row - previous_index),
            )
        else:
            selected_index = min(
                max(0, previous_index),
                max(0, len(reordered) - 1),
            )
        return PlaylistReorderResult(
            songs=reordered,
            selected_index=selected_index,
        )

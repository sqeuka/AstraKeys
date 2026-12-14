"""AstraKeys reusable application core.

Public compatibility exports are resolved on demand so importing a small
submodule does not eagerly import converter, MIDI, recording or audio modules.
"""

from __future__ import annotations

from importlib import import_module

_EXPORT_MODULES = {
    "synthesize_audio_block": "audio",
    "synthesize_audio_block_into": "audio",
    "ConversionOptions": "converter",
    "ConversionResult": "converter",
    "convert_midi_file": "converter",
    "convert_notes": "converter",
    "read_midi": "converter",
    "recording_events_to_midi_notes": "midi",
    "KEY_TO_MIDI": "notes",
    "MIXED_TOKEN_RE": "notes",
    "ROBLOX_KEYS": "notes",
    "SHARP_ALIASES": "notes",
    "SHIFT_SYMBOL_MAP": "notes",
    "TIMED_MARKER": "notes",
    "TIMED_NOTE_RE": "notes",
    "TRANSPOSE_END": "notes",
    "TRANSPOSE_RE": "notes",
    "TRANSPOSE_START": "notes",
    "analyze_song_range": "notes",
    "get_keyboard_parts": "notes",
    "is_timed_note_text": "notes",
    "is_valid_key": "notes",
    "key_to_midi": "notes",
    "parse_timed_note_text": "notes",
    "preprocess_song_text": "notes",
    "sanitize_note_text": "notes",
    "suggest_transpose": "notes",
    "_allocate_import_filename": "recordings",
    "_read_recordings_archive": "recordings",
    "_safe_archive_filename": "recordings"
}

__all__ = [
    "KEY_TO_MIDI",
    "MIXED_TOKEN_RE",
    "ROBLOX_KEYS",
    "SHARP_ALIASES",
    "SHIFT_SYMBOL_MAP",
    "TIMED_MARKER",
    "TIMED_NOTE_RE",
    "TRANSPOSE_END",
    "TRANSPOSE_RE",
    "TRANSPOSE_START",
    "ConversionOptions",
    "ConversionResult",
    "_allocate_import_filename",
    "_read_recordings_archive",
    "_safe_archive_filename",
    "analyze_song_range",
    "convert_midi_file",
    "convert_notes",
    "get_keyboard_parts",
    "is_timed_note_text",
    "is_valid_key",
    "key_to_midi",
    "parse_timed_note_text",
    "preprocess_song_text",
    "read_midi",
    "recording_events_to_midi_notes",
    "sanitize_note_text",
    "suggest_transpose",
    "synthesize_audio_block",
    "synthesize_audio_block_into"
]

def __getattr__(name: str):
    """Resolve legacy top-level exports only when callers request them."""
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{module_name}", __name__), name)
    globals()[name] = value
    return value

def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))

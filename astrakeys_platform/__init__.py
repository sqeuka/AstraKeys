"""Platform integration adapters for AstraKeys desktop builds.

Exports are lazy to avoid importing every OS backend and optional device library
when a caller needs only one adapter.
"""

from __future__ import annotations

from importlib import import_module

_EXPORT_MODULES = {
    "AUDIO_AVAILABLE": "audio",
    "AudioNotePlayer": "audio",
    "KeyboardBackend": "keyboard",
    "PynputKeyboardBackend": "keyboard",
    "KeyboardPermissionReport": "keyboard_permissions",
    "inspect_keyboard_permissions": "keyboard_permissions",
    "MidiOutputService": "midi",
    "RecordingFileStore": "recording_files",
    "RecordingIndexStore": "recordings",
    "LinuxX11WindowBackend": "windowing",
    "MacOSWindowBackend": "windowing",
    "UnavailableWindowBackend": "windowing",
    "create_window_backend": "windowing",
    "WindowsKeyStateBackend": "windows",
    "WindowState": "windows",
    "WindowsWindowBackend": "windows",
    "RobloxBackgroundKeyboardController": "roblox_input",
    "RobloxInputTargetError": "roblox_input"
}

__all__ = [
    "AUDIO_AVAILABLE",
    "AudioNotePlayer",
    "KeyboardBackend",
    "KeyboardPermissionReport",
    "LinuxX11WindowBackend",
    "MacOSWindowBackend",
    "MidiOutputService",
    "PynputKeyboardBackend",
    "RecordingFileStore",
    "RecordingIndexStore",
    "RobloxBackgroundKeyboardController",
    "RobloxInputTargetError",
    "UnavailableWindowBackend",
    "WindowState",
    "WindowsKeyStateBackend",
    "WindowsWindowBackend",
    "create_window_backend",
    "inspect_keyboard_permissions"
]

def __getattr__(name: str):
    """Resolve compatibility exports on demand."""
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{module_name}", __name__), name)
    globals()[name] = value
    return value

def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))

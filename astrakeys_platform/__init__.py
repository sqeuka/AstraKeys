"""Platform integration adapters for AstraKeys desktop builds."""

from .audio import AUDIO_AVAILABLE, AudioNotePlayer
from .keyboard import KeyboardBackend, PynputKeyboardBackend
from .midi import MidiOutputService
from .recording_files import RecordingFileStore
from .recordings import RecordingIndexStore
from .windows import WindowsKeyStateBackend, WindowState, WindowsWindowBackend
from .windowing import (
    LinuxX11WindowBackend,
    MacOSWindowBackend,
    UnavailableWindowBackend,
    create_window_backend,
)

__all__ = [
    "AUDIO_AVAILABLE",
    "AudioNotePlayer",
    "KeyboardBackend",
    "LinuxX11WindowBackend",
    "MacOSWindowBackend",
    "MidiOutputService",
    "PynputKeyboardBackend",
    "RecordingFileStore",
    "RecordingIndexStore",
    "UnavailableWindowBackend",
    "WindowState",
    "WindowsKeyStateBackend",
    "WindowsWindowBackend",
    "create_window_backend",
]

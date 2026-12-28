# -*- coding: utf-8 -*-
"""
AstraKeys v1.5.4 — desktop music studio and Roblox piano player
+ mixed timed-notes format:  C {1441ms release}   I   [Q I] {214842ms press}
+ optimized "play without pedal" (progressive sleep instead of busy-wait)
+ no virtual keyboard widget
+ no humanize / no start delay
+ clean modes: No delays / With delays
+ fixed auto_play_no_pedal toggle (toggled(bool) + _to_bool)
+ '~' marker — next single note is played together with Ctrl (0ms gap);
        chord after '~' consumes the marker without applying Ctrl.
"""

import os
import sys
import time
import threading
import re
import random
import json
import logging
import zipfile
import shutil
import stat
import math
import platform
from datetime import datetime

from astrakeys_core import http as requests  # Backward-compatible AstraKeys.requests test/plugin hook.

from PyQt6 import QtWidgets, QtCore, QtGui

from astrakeys_app.application_runtime import ApplicationRuntime
from astrakeys_app.background_workers import (
    BulkPlaylistImportWorker as _BulkPlaylistImportWorker,
    ReleaseCatalogWorker as _ReleaseCatalogWorker,
    SharedCatalogWorker as _SharedCatalogWorker,
    UpdateDownloadWorker as _UpdateDownloadWorker,
)
from astrakeys_platform.updater import (
    download_asset_to_file,
    perform_replacement_and_restart,
    is_self_update_supported,
    sha256_file,
    wait_for_update_resume as _wait_for_update_resume,
    write_update_ready_marker,
)
from astrakeys_ui.update_selection import UpdateSelectionDialog as _UpdateSelectionDialog
from astrakeys_app.keyboard_input import KeyboardInputRouter
from astrakeys_app.playback_service import TimedPlaybackService
from astrakeys_app.playlist_service import PlaylistService
from astrakeys_app.song_playback_service import SongPlaybackService
from astrakeys_app.transport_controller import TransportController
from astrakeys_app.transport_state import PlaybackTransportState
from astrakeys_app.update_controller import UpdateControllerMixin
from astrakeys_platform.precision_wait import PrecisionWaiter

from astrakeys_core.notes import (
    MIXED_TOKEN_RE,
    KEY_TO_MIDI,
    ROBLOX_KEYS,
    SHARP_ALIASES,
    SHIFT_SYMBOL_MAP,
    TIMED_MARKER,
    TIMED_NOTE_RE,
    TRANSPOSE_RE,
    TRANSPOSE_END,
    TRANSPOSE_START,
    analyze_song_range,
    get_keyboard_parts,
    is_timed_note_text,
    next_note_position,
    previous_note_position,
    key_to_midi,
    parse_timed_note_text,
    preprocess_song_text,
    sanitize_note_text,
    suggest_transpose,
)
from astrakeys_core.recordings import (
    _safe_archive_filename,
    atomic_write_json,
)
from astrakeys_core import recording_editor as _recording_editor_ops
from astrakeys_core.recording_editor import (
    finalize_recording_events,
    reconstruct_legacy_recording_events,
)
from astrakeys_core.midi import recording_events_to_midi_notes
from astrakeys_core.composition import composition_to_midi_notes
from astrakeys_core.native_playback import native_library_available
from astrakeys_core.native_audio import native_audio_available
from astrakeys_core.native_midi import native_midi_available
from astrakeys_core.playback import (
    build_note_delay_schedule,
    build_note_release_schedule,
    choose_keyboard_mistake_keys,
    delayed_note_deadlines,
    normalize_bpm,
    should_show_bpm_controls,
)
from astrakeys_core.audio import synthesize_audio_block
from astrakeys_core.settings_validation import (
    bounded_int,
    normalize_audio_volume,
    normalize_delay_range,
    normalize_mode,
    normalize_speed,
)
from astrakeys_core.vp_sheets import VP_SHEETS_URL
from astrakeys_platform.audio import AUDIO_AVAILABLE as HAS_AUDIO, AudioNotePlayer
from astrakeys_core.converter import convert_notes
from astrakeys_core.playlist_library import (
    filter_playlist_indices,
)
from astrakeys_core.build_config import BUILD_FLAVOR as _BUILD_FLAVOR
from astrakeys_platform.paths import AppPaths
from astrakeys_platform.executable import (
    expected_executable_filename,
    resolve_executable_path,
)
from astrakeys_platform.settings import get_settings_store
from astrakeys_platform.playlist_store import PlaylistStore
from astrakeys_platform.hotkeys import HotkeyStore
from astrakeys_platform.local_state import (
    DraftStore,
    PlaybackHistoryStore,
    SongProfileStore,
)
from astrakeys_platform.backups import PlaylistBackupStore
from astrakeys_platform.pedal import PedalStore
from astrakeys_core.recording_session import RecordingSession
from astrakeys_platform.keyboard import KeyboardBackend, PynputKeyboardBackend
from astrakeys_platform.keyboard_permissions import KeyboardPermissionReport
from astrakeys_platform.midi import MidiOutputService
from astrakeys_platform.recordings import RecordingIndexStore
from astrakeys_platform.recording_files import RecordingFileStore
from astrakeys_platform.windows import WindowsKeyStateBackend, WindowsWindowBackend
from astrakeys_platform.windows_keyboard import WindowsScanCodeKeyboardController
from astrakeys_platform.single_instance import WindowsSingleInstanceGuard
from astrakeys_platform.windowing import create_window_backend
from astrakeys_ui.hotkey_settings import HotkeySettingsDialog as _HotkeySettingsDialog
from astrakeys_ui.play_history import PlayHistoryDialog as _PlayHistoryDialog
from astrakeys_ui.custom_theme import CustomThemeDialog as _CustomThemeDialog
from astrakeys_ui.pedal_settings import PedalSettingsDialog as _PedalSettingsDialog
from astrakeys_ui.song_profile import SongProfileDialog as _SongProfileDialog
from astrakeys_ui.song_notes_editor import SongNotesEditorDialog as _SongNotesEditorDialog
from astrakeys_ui.widgets import HoverButton
from astrakeys_ui.main_window_builder import build_main_window
from astrakeys_ui.translations import (
    LANGUAGES,
    LANG_LABELS,
    SUPPORTED_LANGS,
)
from astrakeys_ui.theme_engine import (
    THEMES,
    BUILTIN_THEME_KEYS,
    _mk_theme,
    apply_theme,
    get_current_theme_key,
    get_theme,
    register_theme,
    restore_theme_preferences,
    set_current_theme_key,
)
from astrakeys_ui.playlist_controller import PlaylistController
from astrakeys_ui.shared_catalog_controller import SharedCatalogController
from astrakeys_ui.status_display import build_status_metadata
from astrakeys_ui.song_display import update_song_display
from astrakeys_ui.overlay import NoteOverlayWindow as _NoteOverlayWindow
from astrakeys_ui.vp_sheets_browser import HAS_WEBENGINE, VPSheetsBrowserDialog
from astrakeys_ui.update_progress import UpdateProgressDialog as _UpdateProgressDialog
from astrakeys_ui.recordings_manager import RecordingsManagerDialog as _RecordingsManagerDialog
from astrakeys_ui.recording_editor import RecordingEditorDialog as _RecordingEditorDialog
from astrakeys_ui.diagnostics import BugReportDialog as _BugReportDialog, LogViewerDialog as _LogViewerDialog

WINDOWS_BACKEND = WindowsWindowBackend()
WINDOW_BACKEND = create_window_backend()
from astrakeys_core.update_manager import (
    FLAVORS as UPDATE_FLAVORS,
    MAX_UPDATE_ASSET_BYTES,
    fetch_release_catalog,
    parse_checksum_file,
    select_release,
)
from astrakeys_core.smf import native_smf_available, write_midi_file
from astrakeys_converter import ConverterDialog

HAS_MIDI = True

try:
    import rtmidi
    HAS_MIDI_OUT = True
except Exception:  # noqa: BLE001 - external MIDI output is optional
    rtmidi = None
    HAS_MIDI_OUT = False





# ═══════════════════════════════════════════════════════════════════
#                            CONSTANTS
# ═══════════════════════════════════════════════════════════════════

CURRENT_VERSION = "1.5.9"
GITHUB_OWNER = "sqeuka"
GITHUB_REPO = "AstraKeys"
BUILD_FLAVOR = _BUILD_FLAVOR if _BUILD_FLAVOR in {"full", "lite"} else "full"
ASSET_NAME = f"AstraKeys-{BUILD_FLAVOR}.exe"

# Keep user data outside the installation directory. This makes shortcuts and
# launches from arbitrary working directories behave consistently.
def _is_packaged_executable():
    """Detect PyInstaller and Nuitka builds without misclassifying pytest.exe."""
    if getattr(sys, "frozen", False) or globals().get("__compiled__") is not None:
        return True
    executable = os.path.abspath(getattr(sys, "executable", ""))
    entry_point = os.path.abspath(sys.argv[0]) if sys.argv else ""
    if not executable.lower().endswith(".exe") or not entry_point:
        return False
    try:
        return os.path.samefile(executable, entry_point)
    except OSError:
        return False


IS_PACKAGED_EXECUTABLE = _is_packaged_executable()
IS_WINDOWS_UPDATE_SUPPORTED = is_self_update_supported(
    IS_PACKAGED_EXECUTABLE,
    sys.argv[0] if sys.argv else None,
)



def _get_application_path():
    """Resolve the actual executable path for PyInstaller and Nuitka builds."""
    if IS_PACKAGED_EXECUTABLE:
        return resolve_executable_path(
            (sys.argv[0] if sys.argv else None, sys.executable),
            __file__,
            windows=(sys.platform == "win32"),
        )
    return os.path.abspath(__file__)


APP_EXECUTABLE_PATH = _get_application_path()
APP_DIR = os.path.dirname(APP_EXECUTABLE_PATH)
# One path policy is shared by the desktop app and integrated converter.
# Windows keeps the historical %APPDATA%/AstraKeys location; macOS and Linux
# use their native per-user data directories.
# Resolve the application filesystem layout once. AppPaths itself is side-effect
# free; this module preserves legacy startup behaviour by explicitly creating
# the user-data directory and migrating pre-1.3.2 files here.
# Path resolution is safe during import; filesystem setup is performed by main().
APP_PATHS = AppPaths.resolve(
    APP_DIR,
    source_dir=os.path.dirname(os.path.abspath(__file__)),
)


def _refresh_path_constants():
    """Refresh legacy string aliases after the data directory is finalized."""
    global APP_DATA_DIR, LOG_FILE, PLAYLIST_FILE, BUNDLED_PLAYLIST_FILE
    global SETTINGS_FILE, PEDAL_FILE, RECORDINGS_INDEX, OVERLAY_FILE
    global WINDOW_FILE, DRAFT_FILE, HOTKEYS_FILE, HISTORY_FILE
    global SONG_PROFILES_FILE, RECORDINGS_DIR, BACKUP_DIR

    APP_DATA_DIR = str(APP_PATHS.data_dir)
    LOG_FILE = str(APP_PATHS.log_file)
    PLAYLIST_FILE = str(APP_PATHS.playlist_file)
    BUNDLED_PLAYLIST_FILE = str(APP_PATHS.bundled_playlist_file)
    SETTINGS_FILE = str(APP_PATHS.settings_file)
    PEDAL_FILE = str(APP_PATHS.pedal_file)
    RECORDINGS_INDEX = str(APP_PATHS.recordings_index_file)
    OVERLAY_FILE = str(APP_PATHS.overlay_file)
    WINDOW_FILE = str(APP_PATHS.window_file)
    DRAFT_FILE = str(APP_PATHS.draft_file)
    HOTKEYS_FILE = str(APP_PATHS.hotkeys_file)
    HISTORY_FILE = str(APP_PATHS.history_file)
    SONG_PROFILES_FILE = str(APP_PATHS.song_profiles_file)
    RECORDINGS_DIR = str(APP_PATHS.recordings_dir)
    BACKUP_DIR = str(APP_PATHS.backup_dir)


_refresh_path_constants()


def _migrate_legacy_data():
    """Copy user files from pre-1.3.2 installations without deleting originals."""
    APP_PATHS.migrate_legacy_data()


logger = logging.getLogger("AstraKeys")


def _initialize_application_environment():
    """Create the user profile, migrate legacy data and configure application logs."""
    global APP_PATHS

    APP_PATHS = APP_PATHS.ensure_data_dir()
    _refresh_path_constants()
    _migrate_legacy_data()

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(LOG_FILE, encoding='utf-8'),
            logging.StreamHandler(sys.stdout),
        ],
    )
    logger.info("Starting AstraKeys v%s", CURRENT_VERSION)

    # Translator is constructed during import with the side-effect-free path.
    # Reload after migration (and after a possible fallback-path change).
    tr_obj.settings_store = get_settings_store(SETTINGS_FILE)
    tr_obj.load()


# ═══════════════════════════════════════════════════════════════════
#                            DEFAULT HOTKEYS
# ═══════════════════════════════════════════════════════════════════

DEFAULT_HOTKEYS = {
    "toggle_play":   "f1",
    "restart":       "f2",
    "skip_fwd":      "f3",
    "skip_back":     "f4",
    "pause_playback":"f5",
    "freeze":        "f6",
    "next_mode":     "f7",
    "next_song":     "f8",
    "stop":          "f9",
    "last_rec":      "f10",
    "record":        "f12",
    "speed_up":      "ctrl+up",
    "speed_down":    "ctrl+down",
}


def load_hotkeys():
    """Compatibility facade for the extracted hotkey persistence service."""
    return HotkeyStore(HOTKEYS_FILE, DEFAULT_HOTKEYS).load()


def save_hotkeys(hk):
    """Compatibility facade for the extracted hotkey persistence service."""
    HotkeyStore(HOTKEYS_FILE, DEFAULT_HOTKEYS).save(hk)


class Translator:
    def __init__(self):
        self.lang = 'ru'
        self.settings_store = get_settings_store(SETTINGS_FILE)
        self.load()

    def load(self):
        try:
            self.lang = self.settings_store.load().get('lang', 'ru')
        except Exception:
            pass
        if self.lang not in SUPPORTED_LANGS:
            self.lang = 'ru'

    def save(self):
        try:
            self.settings_store.update({'lang': self.lang})
        except Exception as e:
            logger.error(f"save lang: {e}")

    def set_lang(self, lang):
        if lang in SUPPORTED_LANGS:
            self.lang = lang
            self.save()

    def tr(self, key):
        d = LANGUAGES.get(self.lang, LANGUAGES['ru'])
        return d.get(key, LANGUAGES['ru'].get(key, key))


tr_obj = Translator()


def tr(message_key, **kw):
    """Translate a message and safely allow any placeholder name in kwargs."""
    s = tr_obj.tr(message_key)
    if kw:
        try:
            return s.format(**kw)
        except Exception:
            return s
    return s


# ═══════════════════════════════════════════════════════════════════
#                            HELPERS
# ═══════════════════════════════════════════════════════════════════

DEFAULT_PEDAL_KEYS = {"-", "=", "[", "]"}
def _to_bool(v, default=False):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ('1', 'true', 'yes', 'on', 'y', 'да')
    if isinstance(v, (int, float)):
        return bool(v)
    return default


def find_roblox_window():
    """Return the Roblox player window when the native backend supports it."""
    return WINDOW_BACKEND.find_roblox_window()


def activate_roblox_window():
    """Focus the Roblox Player process and verify that Windows accepted it."""
    handle = WINDOW_BACKEND.find_roblox_window()
    if handle is None:
        logger.warning("Roblox Player window was not found; playback was not started.")
        return False
    if not WINDOW_BACKEND.activate_window(handle):
        logger.warning(
            "Windows did not grant foreground focus to Roblox Player; playback was not started."
        )
        return False
    return True


def version_tuple(v):
    try:
        return tuple(map(int, v.split(".")))
    except Exception:
        return (0, 0, 0)


# ─── AUTO TRANSPOSE ───
def load_draft():
    """Compatibility facade for the extracted draft persistence service."""
    return DraftStore(DRAFT_FILE).load()


def save_draft(text):
    """Compatibility facade for the extracted draft persistence service."""
    return DraftStore(DRAFT_FILE).save(text)


# ─── PLAYLIST BACKUPS ───
def backup_playlist():
    """Compatibility facade for playlist backup and rotation."""
    PlaylistBackupStore(BACKUP_DIR).backup(PLAYLIST_FILE)


# ─── HISTORY ───
def load_history():
    """Compatibility facade for playback history persistence."""
    return PlaybackHistoryStore(HISTORY_FILE).load()


def save_history(hist):
    """Compatibility facade for playback history persistence."""
    PlaybackHistoryStore(HISTORY_FILE).save(hist)


# ─── SONG PROFILES ───
def load_profiles():
    """Compatibility facade for song profile persistence."""
    return SongProfileStore(SONG_PROFILES_FILE).load()


def save_profiles(p):
    """Compatibility facade for song profile persistence."""
    SongProfileStore(SONG_PROFILES_FILE).save(p)


# ═══════════════════════════════════════════════════════════════════
#                         ANIMATED BUTTONS
# ═══════════════════════════════════════════════════════════════════
#                         AUDIO PLAYER
class NoteOverlayWindow(_NoteOverlayWindow):
    """Compatibility facade injecting app-level Overlay dependencies."""

    def __init__(self, bot=None, parent_gui=None):
        super().__init__(
            bot,
            parent_gui,
            translate=tr,
            theme_provider=get_theme,
            settings_path=OVERLAY_FILE,
            window_backend=WINDOW_BACKEND,
        )


class PedalSettingsDialog(_PedalSettingsDialog):
    """Compatibility wrapper injecting AstraKeys defaults and pedal storage."""

    def __init__(self, bot, parent=None):
        super().__init__(
            bot,
            translate=tr,
            button_factory=HoverButton,
            safe_filename=_safe_archive_filename,
            operations=_recording_editor_ops,
            default_keys=DEFAULT_PEDAL_KEYS,
            save_callback=bot.pedal_store.save,
            parent=parent,
        )


# ═══════════════════════════════════════════════════════════════════
#                     HOTKEY SETTINGS DIALOG
# ═══════════════════════════════════════════════════════════════════

class HotkeySettingsDialog(_HotkeySettingsDialog):
    """Compatibility wrapper injecting AstraKeys theme, hotkeys and callbacks."""

    def __init__(self, bot, parent=None):
        super().__init__(
            bot,
            translate=tr,
            default_hotkeys=DEFAULT_HOTKEYS,
            button_factory=HoverButton,
            save_callback=save_hotkeys,
            parent=parent,
        )


# ═══════════════════════════════════════════════════════════════════
#                     PLAY HISTORY DIALOG
# ═══════════════════════════════════════════════════════════════════

class PlayHistoryDialog(_PlayHistoryDialog):
    """Compatibility wrapper injecting AstraKeys translation and persistence."""

    def __init__(self, bot, parent=None):
        super().__init__(
            bot,
            translate=tr,
            button_factory=HoverButton,
            save_callback=save_history,
            parent=parent,
        )


# ═══════════════════════════════════════════════════════════════════
#                     CUSTOM THEME DIALOG
# ═══════════════════════════════════════════════════════════════════

class CustomThemeDialog(_CustomThemeDialog):
    """Compatibility wrapper injecting AstraKeys translation and Qt helpers."""

    def __init__(self, parent=None, *, initial_colors=None):
        super().__init__(
            translate=tr,
            button_factory=HoverButton,
            color_picker=QtWidgets.QColorDialog.getColor,
            initial_colors=initial_colors,
            parent=parent,
        )


# ═══════════════════════════════════════════════════════════════════
#                     SONG PROFILE DIALOG
# ═══════════════════════════════════════════════════════════════════

class SongProfileDialog(_SongProfileDialog):
    """Compatibility wrapper injecting application profile helpers."""

    def __init__(self, bot, song_name, parent=None):
        super().__init__(
            bot,
            song_name,
            translate=tr,
            button_factory=HoverButton,
            normalize_bpm=normalize_bpm,
            save_callback=save_profiles,
            parent=parent,
        )

# ═══════════════════════════════════════════════════════════════════
#                            BOT CORE
# ═══════════════════════════════════════════════════════════════════

class RobloxPianoBot(QtCore.QObject):
    state_changed = QtCore.pyqtSignal()

    def __init__(
        self,
        playlist_with_names,
        *,
        keyboard_backend: KeyboardBackend | None = None,
        audio_player: AudioNotePlayer | None = None,
        midi_service: MidiOutputService | None = None,
    ):
        super().__init__()
        self._precision_waiter = PrecisionWaiter()
        self._transport_state = PlaybackTransportState()
        # UI events and the global keyboard listener can issue transport
        # commands from different threads. Serialize complete state transitions.
        self._transport_command_lock = threading.RLock()
        self._trainer_active = False
        self.transport_controller = TransportController(self)
        self.settings_store = get_settings_store(SETTINGS_FILE)
        self.keyboard_backend = keyboard_backend or PynputKeyboardBackend()
        self.keyboard_output_error = None
        if os.name == "nt":
            try:
                # SendInput scan codes target physical US-QWERTY positions and
                # therefore do not depend on the active Russian/other layout.
                self.keyboard = WindowsScanCodeKeyboardController(
                    focus_guard=self._roblox_focus_guard,
                )
                logger.info("Keyboard output backend: Win32 SendInput scan codes")
            except Exception as exc:
                self.keyboard = None
                self.keyboard_output_error = exc
                logger.exception("Could not initialize layout-independent Windows keyboard output")
        else:
            self.keyboard = self.keyboard_backend.controller
            logger.info("Keyboard output backend: pynput controller")
        # The GUI installs queued Qt-signal callbacks; hooks may run off-thread.
        self.note_input_callback = None
        self.playback_status_callback = None
        permission_probe = getattr(self.keyboard_backend, "permission_status", None)
        permission_report = (
            permission_probe()
            if callable(permission_probe)
            else KeyboardPermissionReport(
                platform=platform.system(),
                listener_state="unknown",
                output_state="unknown",
                listener_details="This keyboard backend does not expose permission diagnostics.",
                output_details="This keyboard backend does not expose permission diagnostics.",
            )
        )
        if os.name == "nt":
            permission_report = KeyboardPermissionReport(
                platform="Windows",
                listener_state=(
                    "ready"
                    if self.keyboard_backend.listener_available
                    else "unavailable"
                ),
                output_state="ready" if self.keyboard is not None else "unavailable",
                listener_details=(
                    "The global keyboard listener is initialized."
                    if self.keyboard_backend.listener_available
                    else "The global keyboard listener could not be initialized."
                ),
                output_details=(
                    "Physical QWERTY scan-code output is available through Win32 SendInput."
                    if self.keyboard is not None
                    else "Win32 SendInput could not be initialized; synthetic keyboard output is disabled."
                ),
                guidance=(
                    ("Windows denied or could not initialize physical keyboard output. "
                     "Check application permissions and restart AstraKeys.",)
                    if self.keyboard is None
                    else ()
                ),
            )
        self.keyboard_permission_report = permission_report
        logger.info(
            "Keyboard capabilities: %s",
            self.keyboard_permission_report.as_dict(),
        )
        if self.keyboard_permission_report.guidance:
            for guidance_item in self.keyboard_permission_report.guidance:
                logger.warning("Keyboard setup: %s", guidance_item)
        self.lock = threading.Lock()
        self._playback_start_lock = threading.Lock()
        self.playlist = []
        for name, song in playlist_with_names:
            sanitized = self.sanitize_song(song)
            if sanitized:
                self.playlist.append((name, sanitized))
        if not self.playlist:
            self.playlist = [("Empty", "")]

        self.song_index = 0
        self.song_name, self.song = self.playlist[self.song_index]
        self.playing = False
        self.restart = False
        self.skip_notes = 0
        self.note_index = 0
        self.hold_star = False
        self._pedal_state_lock = threading.Lock()
        self._pedal_pressed_at = None
        self._pedal_released_at = None
        self._pedal_generation = 0
        self._pedal_pressed_generation = 0
        self._pedal_release_times = {}
        self.freeze_note = False
        self.frozen_note_index = 0
        self.mode = 1
        self.active_keys = {}
        # Remember the output route per held note. Settings and device state
        # can change while a key is down; key-up must use the original route.
        self._active_keyboard_keys = set()
        self._active_midi_output_keys = set()
        self.game_mistakes_enabled = False
        self.game_mistake_percent = 0
        self._mistake_key_map = {}
        self._mistake_key_ref_counts = {}
        self._mistake_stale_releases = {}
        self._mistake_lock = threading.RLock()
        self.min_note_delay = 0
        self.max_note_delay = 10
        self.pending_timers = []
        self._timers_lock = threading.Lock()
        self.recording_session = RecordingSession()
        self._pending_recording_save = None
        self.is_playback = False
        self.playback_events = []
        self.playback_start_index = 0
        self.playback_thread = None
        self.playback_stop = False
        self.playback_paused = False
        self.playback_pause_time = 0
        self.playback_elapsed = 0
        self.playback_limit = 0
        self._preview_active = False
        self.gui_update_callback = None
        self.overlay_window = None
        self.progress = 0
        self.check_updates_on_start = False
        self.midi_service = (
            midi_service if midi_service is not None else MidiOutputService()
        )
        self.midi_out_enabled = False
        self.midi_port_name = ""
        self.audio_player = audio_player if audio_player is not None else (
            AudioNotePlayer() if HAS_AUDIO else None
        )
        self.audio_enabled = False
        self._active_audio_notes = set()
        self.audio_volume = 0.7
        self.auto_play_no_pedal = True
        self.pedal_keys = set(DEFAULT_PEDAL_KEYS)
        self.pedal_store = PedalStore(PEDAL_FILE, DEFAULT_PEDAL_KEYS)

        # Ctrl-маркер '~'
        self._ctrl_pending = False
        self._ctrl_active = False
        self._force_release_all = False
        self._active_midi_notes = {}       # key -> midi_note pressed (with ctrl offset)
        self._current_chord_ctrl = False   # ctrl flag of currently held chord
        self.initial_transpose = 0
        self.current_transpose = 0
        self.bpm = 120
        self.speed = 1.0
        self.hotkeys = load_hotkeys()
        if BUILD_FLAVOR == "lite":
            # Recording is intentionally not part of Lite; do not activate it
            # through legacy hotkeys that may remain in the user's settings.
            self.hotkeys.pop("record", None)
            self.hotkeys.pop("last_rec", None)
        self.song_profiles = load_profiles()
        self.play_history = load_history()
        self._play_start_time = None
        self._micro_desync_ms = 12

        self.load_pedal_settings()
        self.recording_index_store = RecordingIndexStore(RECORDINGS_INDEX)
        self.recording_file_store = RecordingFileStore(RECORDINGS_DIR, self.recording_index_store)
        self.load_recordings_index()
        self.load_app_settings()
        self.current_transpose = self.initial_transpose

        # Keep each native/runtime initialization step visible in the log. A
        # frozen GUI has no console, so the last completed stage is essential
        # when Windows terminates startup before the main window appears.
        logger.info("Initializing Windows key-state backend")
        self.key_state_backend = WindowsKeyStateBackend()
        logger.info("Initializing application runtime")
        self.application_runtime = ApplicationRuntime(self)
        logger.info(
            "Bot initialized. auto_play_no_pedal=%s",
            self.auto_play_no_pedal,
        )

    @property
    def playing(self):
        return self._transport_state.playing

    @playing.setter
    def playing(self, value):
        self._transport_state.playing = bool(value)

    @property
    def restart(self):
        return self._transport_state.restart

    @restart.setter
    def restart(self, value):
        self._transport_state.restart = bool(value)

    @property
    def skip_notes(self):
        return self._transport_state.skip_notes

    @skip_notes.setter
    def skip_notes(self, value):
        self._transport_state.skip_notes = int(value)

    @property
    def note_index(self):
        return self._transport_state.note_index

    @note_index.setter
    def note_index(self, value):
        self._transport_state.note_index = int(value)

    @property
    def freeze_note(self):
        return self._transport_state.freeze_note

    @freeze_note.setter
    def freeze_note(self, value):
        self._transport_state.freeze_note = bool(value)

    @property
    def frozen_note_index(self):
        return self._transport_state.frozen_note_index

    @frozen_note_index.setter
    def frozen_note_index(self, value):
        self._transport_state.frozen_note_index = int(value)

    @property
    def progress(self):
        return self._transport_state.progress

    @progress.setter
    def progress(self, value):
        self._transport_state.progress = int(value)

    def _consume_restart_request(self):
        return self._transport_state.consume_restart()

    def _consume_skip_request(self):
        return self._transport_state.consume_skip()

    @property
    def midi_port(self):
        """Compatibility view of the currently open MIDI output port."""
        return self.midi_service.port

    @property
    def midi_port_name(self):
        return self.midi_service.port_name

    @midi_port_name.setter
    def midi_port_name(self, value):
        self.midi_service.port_name = str(value or "").strip()

    def load_app_settings(self):
        try:
            settings = self.settings_store.load()
            if not isinstance(settings, dict) or not settings:
                return

            self.mode = normalize_mode(
                settings.get("mode", self.mode),
                default=self.mode,
            )
            self.min_note_delay, self.max_note_delay = normalize_delay_range(
                settings.get("min_delay", self.min_note_delay),
                settings.get("max_delay", self.max_note_delay),
                minimum_default=self.min_note_delay,
                maximum_default=self.max_note_delay,
            )
            self.game_mistakes_enabled = _to_bool(
                settings.get("game_mistakes_enabled"), False
            )
            self.game_mistake_percent = bounded_int(
                settings.get("game_mistake_percent", 0),
                default=0,
                minimum=0,
                maximum=100,
            )
            self.check_updates_on_start = _to_bool(
                settings.get("check_updates_on_start"), False
            )
            self.midi_out_enabled = _to_bool(
                settings.get("midi_out_enabled"), False
            )
            port_name = settings.get("midi_port_name", "")
            self.midi_port_name = port_name.strip() if isinstance(port_name, str) else ""
            self.audio_enabled = (
                _to_bool(settings.get("audio_enabled"), False) and HAS_AUDIO
            )
            self.audio_volume = normalize_audio_volume(
                settings.get("audio_volume", 0.7)
            )
            self.auto_play_no_pedal = _to_bool(
                settings.get("auto_play_no_pedal"), default=True
            )
            self.initial_transpose = 0
            self.bpm = normalize_bpm(settings.get("bpm", 120))
            self.speed = normalize_speed(settings.get("speed", 1.0))
            if self.audio_player:
                self.audio_player.set_volume(self.audio_volume)
        except Exception as e:
            logger.error(f"Load app settings error: {e}")

    def save_app_settings(self):
        try:
            self.settings_store.update(
                {
                    "mode": self.mode,
                    "min_delay": self.min_note_delay,
                    "max_delay": self.max_note_delay,
                    "game_mistakes_enabled": bool(self.game_mistakes_enabled),
                    "game_mistake_percent": self.game_mistake_percent,
                    "lang": tr_obj.lang,
                    "theme": get_current_theme_key(),
                    "custom_theme": (
                        dict(THEMES["custom"]) if "custom" in THEMES else None
                    ),
                    "check_updates_on_start": bool(self.check_updates_on_start),
                    "midi_out_enabled": bool(self.midi_out_enabled),
                    "midi_port_name": self.midi_port_name,
                    "audio_enabled": bool(self.audio_enabled),
                    "audio_volume": self.audio_volume,
                    "auto_play_no_pedal": bool(self.auto_play_no_pedal),
                    "bpm": self.bpm,
                    "speed": self.speed,
                },
                remove=("initial_transpose", "auto_hold_ms"),
            )
            return True
        except Exception as e:
            logger.error(f"Save app settings error: {e}")
            return False

    def load_pedal_settings(self):
        self.pedal_keys = self.pedal_store.load()

    @property
    def recordings_index(self):
        return self.recording_index_store.entries

    @recordings_index.setter
    def recordings_index(self, entries):
        self.recording_index_store.entries = list(entries or [])

    def load_recordings_index(self):
        self.recording_index_store.load()

    def save_recordings_index(self):
        return self.recording_index_store.save()

    def _unique_recording_name(self, desired_name):
        return self.recording_index_store.unique_name(desired_name)

    def list_midi_ports(self):
        return self.midi_service.list_ports()

    def _clear_closed_midi_routes_locked(self):
        """Forget held-note routes whose MIDI device has been closed or replaced."""
        midi_keys = getattr(self, "_active_midi_output_keys", None)
        if midi_keys is None:
            return

        keyboard_keys = getattr(self, "_active_keyboard_keys", None)
        audio_keys = getattr(self, "_active_audio_notes", None)
        active_keys = getattr(self, "active_keys", None)
        active_notes = getattr(self, "_active_midi_notes", None)

        for key in tuple(midi_keys):
            midi_keys.discard(key)
            has_other_route = (
                (keyboard_keys is not None and key in keyboard_keys)
                or (audio_keys is not None and key in audio_keys)
            )
            if active_keys is not None:
                active_keys[key] = has_other_route
            if not has_other_route and active_notes is not None:
                active_notes.pop(key, None)

    def open_midi_port(self, port_name):
        # Serialize port replacement with note-on and note-off handling. The
        # service prepares a candidate before retiring the current output route.
        with self.lock:
            previous_port = self.midi_service.port
            try:
                return self.midi_service.open_port(port_name)
            finally:
                if self.midi_service.port is not previous_port:
                    self._clear_closed_midi_routes_locked()

    def close_midi_port_locked(self):
        closed = self.midi_service.close_port()
        if closed is not False:
            self._clear_closed_midi_routes_locked()
        return closed

    def close_midi_port(self):
        with self.lock:
            return self.close_midi_port_locked()

    def _midi_note_on(self, note, velocity=100):
        return self.midi_service.note_on(note, velocity=velocity)

    def _midi_note_off(self, note):
        return self.midi_service.note_off(note)

    def set_audio_enabled(self, enabled: bool) -> None:
        """Toggle audio monitoring and release voices immediately when disabled."""
        enabled = bool(enabled)
        with self.lock:
            if self.audio_enabled and not enabled and self.audio_player:
                try:
                    audio_flushed = self.audio_player.all_notes_off()
                except Exception:
                    # Keep per-note state so later key-up events can still attempt
                    # to release any voice that the device failed to stop here.
                    logger.exception(
                        "Could not stop audio while disabling monitoring"
                    )
                else:
                    if audio_flushed is not False:
                        self._active_audio_notes.clear()
                    else:
                        logger.warning(
                            "Audio monitoring remains active for notes that failed to release"
                        )
            self.audio_enabled = enabled

    def set_overlay_window(self, win):
        self.overlay_window = win

    def set_gui_update_callback(self, cb):
        self.gui_update_callback = cb

    def _gui_update(self):
        if self.gui_update_callback:
            self.gui_update_callback()

    def sanitize_song(self, song):
        return sanitize_note_text(song)

    def _set_pedal_state(self, is_down):
        """Record pedal edges once, even when the hook and watchdog race."""
        is_down = bool(is_down)
        force_release = False
        with self._pedal_state_lock:
            if self.hold_star == is_down:
                return
            self.hold_star = is_down
            self._pedal_generation += 1
            edge_time = time.perf_counter()
            if is_down:
                self._pedal_pressed_at = edge_time
                self._pedal_pressed_generation = self._pedal_generation
                self._force_release_all = False
            else:
                self._pedal_released_at = edge_time
                self._pedal_release_times[self._pedal_pressed_generation] = edge_time
                # Keep only recent pedal cycles; a slow or interrupted chord can
                # still need its exact release timestamp.
                while len(self._pedal_release_times) > 64:
                    oldest_generation = next(iter(self._pedal_release_times))
                    self._pedal_release_times.pop(oldest_generation, None)
                # Immediate key-up is correct only in the no-delay mode.
                if self.mode != 2:
                    self._force_release_all = True
                    force_release = True
        if force_release:
            self._force_release_everything()

    def _get_pedal_release_time(self, generation):
        """Return the release edge for one specific pedal-down cycle."""
        with self._pedal_state_lock:
            return self._pedal_release_times.get(generation)

    def get_random_delay(self):
        return random.uniform(self.min_note_delay, self.max_note_delay) / 1000.0

    def _wait_until(self, deadline, cancel_fn=None):
        """Wait for a deadline; return False when playback is cancelled."""
        return self._precision_waiter.wait_until(deadline, cancel_fn=cancel_fn)

    def close_runtime_resources(self):
        """Close timing, MIDI and audio resources after all workers have stopped.

        Return False while any device still owns a handle so ApplicationRuntime
        can retry cleanup instead of declaring shutdown complete prematurely.
        """
        succeeded = True
        try:
            if self._precision_waiter.close() is False:
                succeeded = False
                logger.warning("Precision waitable timer remains open after runtime cleanup")
        except Exception:
            succeeded = False
            logger.exception("Could not close the precision timer during runtime cleanup")

        try:
            if self.close_midi_port() is False:
                succeeded = False
                logger.warning("MIDI output port remains open after runtime cleanup")
        except Exception:
            succeeded = False
            logger.exception("Could not close MIDI output during runtime cleanup")

        try:
            if self.audio_player and self.audio_player.close() is False:
                succeeded = False
                logger.warning("Audio output stream remains open after runtime cleanup")
        except Exception:
            succeeded = False
            logger.exception("Could not close audio output during runtime cleanup")

        return succeeded

    def _handle_transpose(self, target):
        if target is None:
            return
        try:
            target = int(target)
        except (TypeError, ValueError, OverflowError):
            return

        previous = int(self.current_transpose)
        diff = target - previous
        if diff == 0:
            return
        logger.info(f"Transpose {previous} -> {target} ({diff:+d})")

        if not self.keyboard:
            logger.warning(
                "Transpose was not applied: keyboard output is unavailable"
            )
            self._gui_update()
            return

        arrow = (
            self.keyboard_backend.key.up
            if diff > 0
            else self.keyboard_backend.key.down
        )
        direction = 1 if diff > 0 else -1
        completed_steps = 0
        for _ in range(abs(diff)):
            try:
                self.keyboard.press(arrow)
            except Exception:
                logger.exception("Transpose key-down failed")
                break

            # Count only key-down operations that the output backend accepted.
            completed_steps += 1
            try:
                time.sleep(0.002)
                self.keyboard.release(arrow)
                time.sleep(0.004)
            except Exception:
                logger.exception("Transpose key release or pacing failed")
                try:
                    self.keyboard.release(arrow)
                except Exception:
                    logger.exception("Could not retry releasing transpose key")
                break

        self.current_transpose = previous + direction * completed_steps
        if self.current_transpose != target:
            logger.warning(
                "Transpose partially applied: requested %s, confirmed %s",
                target,
                self.current_transpose,
            )
        self._gui_update()

    def _roblox_focus_guard(self) -> bool:
        """Fail closed before any Windows synthetic key-down outside Roblox."""
        focus_check = getattr(WINDOW_BACKEND, "is_roblox_foreground", None)
        try:
            focused = bool(callable(focus_check) and focus_check())
        except Exception:
            logger.debug("Roblox foreground verification failed", exc_info=True)
            focused = False

        if not focused:
            if not getattr(self, "_focus_warning_active", False):
                callback = getattr(self, "playback_status_callback", None)
                if callable(callback):
                    callback(tr("player.roblox_focus_required"))
                else:
                    logger.warning(
                        "Roblox Player lost foreground focus; synthetic input was blocked."
                    )
            self._focus_warning_active = True
            return False

        self._focus_warning_active = False
        return True

    def _press_key_with_mistakes(self, key, *, raw=False):
        if not key or not isinstance(key, str) or len(key) != 1:
            return False

        with self._mistake_lock:
            if key in self._mistake_key_map:
                return bool(self._mistake_key_map[key])
            targets = choose_keyboard_mistake_keys(
                key,
                self.game_mistake_percent,
                enabled=self.game_mistakes_enabled,
            )
            pressed_targets = []
            for target in targets:
                references = self._mistake_key_ref_counts.get(target, 0)
                if references:
                    self._mistake_key_ref_counts[target] = references + 1
                    pressed_targets.append(target)
                    continue

                # Older test doubles may not return a value. Treat only an
                # explicit False as a failed injection; the real method
                # returns True/False.
                if self._press_key_direct(target, raw=raw) is False:
                    continue
                self._mistake_key_ref_counts[target] = 1
                pressed_targets.append(target)

            # An empty tuple records a failed attempt so its matching key-up
            # cannot emit an unmatched synthetic release.
            self._mistake_key_map[key] = tuple(pressed_targets)
            return bool(pressed_targets)

    def press_key(self, key):
        return self._press_key_with_mistakes(key, raw=False)

    def _press_key_raw(self, key):
        """Press without managing Shift; used while a chord holds Shift."""
        return self._press_key_with_mistakes(key, raw=True)

    def _press_key_direct(self, key, *, raw=False):
        """Press one actual key; report whether the synthetic note was sent."""
        midi_note = key_to_midi(key)
        if midi_note is not None and self._ctrl_active:
            midi_note += 1  # Ctrl+note = sharp
        with self.lock:
            if self.active_keys.get(key, False):
                return True
            if midi_note is not None:
                self._active_midi_notes[key] = midi_note

            audio_started = False
            if self.audio_enabled and self.audio_player and midi_note is not None:
                try:
                    audio_result = self.audio_player.note_on(midi_note)
                    audio_started = (
                        audio_result is not False
                        and bool(getattr(self.audio_player, "ok", True))
                    )
                    if audio_started:
                        self._active_audio_notes.add(key)
                except Exception as exc:
                    logger.error(f"Audio note-on error: {exc}")

            def rollback_auxiliary_note():
                if audio_started:
                    try:
                        audio_released = self.audio_player.note_off(midi_note)
                    except Exception as exc:
                        logger.error(f"Audio note-off rollback error: {exc}")
                    else:
                        if audio_released is not False:
                            self._active_audio_notes.discard(key)
                        else:
                            logger.warning(
                                "Audio rollback left note %r active for retry", key
                            )
                if midi_note is not None:
                    if key not in self._active_audio_notes:
                        self._active_midi_notes.pop(key, None)

            if (
                self.midi_out_enabled
                and self.midi_service.available
                and self.midi_port
                and midi_note is not None
            ):
                try:
                    midi_started = self._midi_note_on(midi_note)
                    if midi_started is False:
                        logger.warning("MIDI note-on was rejected for %r", key)
                        rollback_auxiliary_note()
                        return False
                    self._active_midi_output_keys.add(key)
                    self.active_keys[key] = True
                    return True
                except Exception as exc:
                    logger.error(f"MIDI press error: {exc}")
                    rollback_auxiliary_note()
                    return False

            if not self.keyboard:
                if getattr(self, "_preview_active", False) and audio_started:
                    # Audio monitoring is a valid output only for a local
                    # preview; it must never masquerade as a Roblox key press.
                    self.active_keys[key] = True
                    return True
                rollback_auxiliary_note()
                logger.error(
                    "No keyboard or MIDI output is available for note %r", key
                )
                return False

            base_key, needs_shift = get_keyboard_parts(key)
            if base_key is None:
                rollback_auxiliary_note()
                return False

            manage_shift = needs_shift and not raw
            shift_pressed = False
            try:
                if manage_shift:
                    self.keyboard.press(self.keyboard_backend.key.shift)
                    shift_pressed = True
                self.keyboard.press(base_key)
                self._active_keyboard_keys.add(key)
                self.active_keys[key] = True
                return True
            except Exception as exc:
                logger.error(f"Press error: {exc}")
                rollback_auxiliary_note()
                return False
            finally:
                # A failed Shift-down must never be followed by an unmatched
                # Shift-up, which could release a modifier held by the user.
                if shift_pressed:
                    try:
                        self.keyboard.release(self.keyboard_backend.key.shift)
                    except Exception as exc:
                        logger.error(f"Shift release error: {exc}")

    def _press_chord(self, keys):
        """Press a group immediately and return the keys that were sent."""
        if not keys:
            return ()
        whites, blacks = [], []
        for key in keys:
            if not key or len(key) != 1:
                continue
            _, needs_shift = get_keyboard_parts(key)
            (blacks if needs_shift else whites).append(key)

        pressed = []
        for key in whites:
            if self._press_key_raw(key) is not False:
                pressed.append(key)

        if blacks and self.keyboard:
            try:
                self.keyboard.press(self.keyboard_backend.key.shift)
            except Exception as exc:
                # A shifted note sent without Shift becomes a different piano
                # key. Do not silently downgrade the chord to natural notes.
                logger.error(f"Shift press error; skipping shifted chord group: {exc}")
                return tuple(pressed)

            try:
                for key in blacks:
                    if self._press_key_raw(key) is not False:
                        pressed.append(key)
            finally:
                try:
                    self.keyboard.release(self.keyboard_backend.key.shift)
                except Exception as exc:
                    logger.error(f"Shift release error: {exc}")
        else:
            for key in blacks:
                if self._press_key_raw(key) is not False:
                    pressed.append(key)

        return tuple(pressed)

    def _press_chord_with_delays(
        self, no_ctrl, with_ctrl, pedal_bound=None, press_origin=None,
        cancel_fn=None,
    ):
        """Press notes with optional random starts; pedal-up owns all releases."""
        # Match TrainerSession's exact modifier order. Keep each modifier
        # state in a separate staggered phase so random starts cannot reorder
        # Ctrl, Ctrl+Shift, Shift-only and plain keys.
        ctrl_plain = []
        ctrl_shift = []
        shift_only = []
        plain = []
        for key in (*with_ctrl, *no_ctrl):
            if not isinstance(key, str) or len(key) != 1:
                continue
            _base_key, needs_shift = get_keyboard_parts(key)
            if key in with_ctrl:
                (ctrl_shift if needs_shift else ctrl_plain).append(key)
            else:
                (shift_only if needs_shift else plain).append(key)

        phase_specs = (
            (ctrl_plain, True),
            (ctrl_shift, True),
            (shift_only, False),
            (plain, False),
        )
        schedule = []
        phase_origin = 0.0
        has_previous_phase = False
        for phase_keys, needs_ctrl in phase_specs:
            phase_schedule = build_note_delay_schedule(
                [(key, needs_ctrl) for key in phase_keys],
                self.min_note_delay,
                self.max_note_delay,
            )
            if not phase_schedule:
                continue
            phase_offset = phase_origin + 0.001 if has_previous_phase else 0.0
            schedule.extend(
                (key, needs_ctrl, offset + phase_offset)
                for (_key, _group_ctrl), offset in phase_schedule
                for key in (_key,)
            )
            phase_origin = phase_offset + max(
                offset for _note, offset in phase_schedule
            )
            has_previous_phase = True
        if not schedule:
            return {}

        if pedal_bound is None:
            pedal_bound = bool(self.hold_star)
        if pedal_bound and not self.hold_star:
            return {}

        pedal_generation = self._pedal_generation if pedal_bound else None
        if press_origin is None:
            press_origin = (
                self._pedal_pressed_at
                if pedal_bound and self._pedal_pressed_at is not None
                else time.perf_counter()
            )

        should_cancel = cancel_fn or (
            lambda: not self.playing or self.restart
            or self.freeze_note or self._force_release_all
        )
        active_delays = {}

        def pedal_cycle_active() -> bool:
            return (
                not pedal_bound
                or (
                    self.hold_star
                    and self._pedal_generation == pedal_generation
                )
            )

        for key, needs_ctrl, offset in schedule:
            press_deadline = press_origin + offset
            while time.perf_counter() < press_deadline:
                if should_cancel() or not pedal_cycle_active():
                    self._release_ctrl()
                    return active_delays
                wake_deadline = min(press_deadline, time.perf_counter() + 0.002)
                if not self._wait_until(
                    wake_deadline,
                    lambda: should_cancel() or not pedal_cycle_active(),
                ):
                    self._release_ctrl()
                    return active_delays

            # A pedal-up during random staggering cancels pending starts, but
            # never converts a note into a time-limited tap. The playback
            # service releases all notes already started on that pedal edge.
            if should_cancel() or not pedal_cycle_active():
                break

            if needs_ctrl:
                if self.keyboard:
                    try:
                        self.keyboard.press(self.keyboard_backend.key.ctrl_l)
                        self._ctrl_active = True
                    except Exception as exc:
                        logger.error(f"Ctrl press error; skipping Ctrl note: {exc}")
                        self._ctrl_active = False
                        continue
                else:
                    self._ctrl_active = True
            else:
                self._release_ctrl()

            press_succeeded = False
            try:
                # Only successful key-downs belong in the release schedule or
                # recording stream. Keep compatibility with existing test
                # doubles that return None.
                press_succeeded = self.press_key(key) is not False
            finally:
                if needs_ctrl:
                    self._release_ctrl()

            if not press_succeeded:
                continue
            active_delays[key] = offset
            self._record_event([key], "press", ctrl=needs_ctrl)

        self._release_ctrl()
        return active_delays

    def _release_chord_with_delays(
        self, note_delays, release_origin=None, cancel_fn=None
    ):
        """Release each active note after half of its own press delay."""
        if not note_delays:
            return

        if release_origin is None:
            release_origin = time.perf_counter()
        schedule = build_note_release_schedule(note_delays.items())
        should_cancel = cancel_fn or (
            lambda: not self.playing or self.restart or self._force_release_all
        )
        released = set()

        for key, offset in schedule:
            if offset > 0 and not self._wait_until(
                release_origin + offset, should_cancel
            ):
                break
            if should_cancel():
                break
            self._record_event([key], "release")
            self.release_key(key)
            released.add(key)

        # A stop/restart during the staggered key-up must never leave a key held.
        for key in note_delays:
            if key not in released:
                self._record_event([key], "release")
                self.release_key(key)

    def _press_chord_groups(
        self, no_ctrl, with_ctrl, pedal_bound=None, cancel_fn=None
    ):
        """Press a chord and return {key: its individual x-second delay}."""
        if self.mode == 2:
            return self._press_chord_with_delays(
                no_ctrl, with_ctrl, pedal_bound=pedal_bound,
                cancel_fn=cancel_fn,
            )

        pressed_keys = []
        if with_ctrl:
            ctrl_ready = False
            if self.keyboard:
                try:
                    self.keyboard.press(self.keyboard_backend.key.ctrl_l)
                    self._ctrl_active = True
                    ctrl_ready = True
                    logger.info(f"CTRL↓ for '{''.join(with_ctrl)}'")
                except Exception as exc:
                    logger.error(f"Ctrl press error; skipping Ctrl chord group: {exc}")
                    self._ctrl_active = False
            else:
                self._ctrl_active = True
                ctrl_ready = True
            if ctrl_ready:
                try:
                    group_pressed = self._press_chord(with_ctrl)
                    pressed_keys.extend(
                        with_ctrl if group_pressed is None else group_pressed
                    )
                finally:
                    self._release_ctrl()

        shift_only = []
        plain = []
        for key in no_ctrl:
            _base_key, needs_shift = get_keyboard_parts(key)
            (shift_only if needs_shift else plain).append(key)
        if shift_only:
            group_pressed = self._press_chord(shift_only)
            pressed_keys.extend(
                shift_only if group_pressed is None else group_pressed
            )
        if plain:
            group_pressed = self._press_chord(plain)
            pressed_keys.extend(plain if group_pressed is None else group_pressed)
        return {key: 0.0 for key in pressed_keys}

    def release_key(self, key):
        if not key or not isinstance(key, str) or len(key) != 1:
            return
        with self._mistake_lock:
            stale_releases = self._mistake_stale_releases.get(key, 0)
            if stale_releases:
                if stale_releases == 1:
                    self._mistake_stale_releases.pop(key, None)
                else:
                    self._mistake_stale_releases[key] = stale_releases - 1
                return
            targets = self._mistake_key_map.pop(key, (key,))
            for target in targets:
                references = self._mistake_key_ref_counts.get(target, 0)
                if references > 1:
                    self._mistake_key_ref_counts[target] = references - 1
                    continue
                self._mistake_key_ref_counts.pop(target, None)
                self._release_key_direct(target)

    def _release_key_direct(self, key):
        """Release a note through the same output backend that pressed it."""
        midi_note = self._active_midi_notes.get(key, key_to_midi(key))
        with self.lock:
            audio_keys = getattr(self, "_active_audio_notes", None)
            audio_active = (
                key in audio_keys if audio_keys is not None else self.audio_enabled
            )
            if audio_active and self.audio_player and midi_note is not None:
                try:
                    audio_result = self.audio_player.note_off(midi_note)
                except Exception as exc:
                    # An audio-device failure must not block key-up on the
                    # keyboard or MIDI backend; stuck notes are worse than
                    # a dropped monitoring sound.
                    logger.error("Audio note-off failed for %s: %s", midi_note, exc)
                else:
                    if audio_keys is not None:
                        if audio_result is not False:
                            audio_keys.discard(key)

            # New application instances track routes explicitly. Do not infer
            # the output backend from settings that may have changed mid-note.
            midi_keys = getattr(self, "_active_midi_output_keys", None)
            keyboard_keys = getattr(self, "_active_keyboard_keys", None)
            if midi_keys is not None and keyboard_keys is not None:
                if key in midi_keys:
                    try:
                        midi_released = self._midi_note_off(midi_note)
                    except Exception as exc:
                        logger.error(f"MIDI release error: {exc}")
                    else:
                        if midi_released is not False:
                            midi_keys.discard(key)

                if key in keyboard_keys:
                    base_key, _ = get_keyboard_parts(key)
                    if base_key is not None and self.keyboard:
                        try:
                            self.keyboard.release(base_key)
                        except Exception as exc:
                            logger.error(f"Release error: {exc}")
                        else:
                            keyboard_keys.discard(key)
                    elif base_key is None or self.keyboard is None:
                        keyboard_keys.discard(key)

                audio_still_held = audio_keys is not None and key in audio_keys
                still_held = (
                    key in midi_keys or key in keyboard_keys or audio_still_held
                )
                self.active_keys[key] = still_held
                if not still_held:
                    self._active_midi_notes.pop(key, None)
                return

            # Compatibility path for partially constructed legacy/test objects.
            if (self.midi_out_enabled and self.midi_service.available and self.midi_port
                    and midi_note is not None):
                try:
                    midi_released = self._midi_note_off(midi_note)
                    if midi_released is not False:
                        self._active_midi_notes.pop(key, None)
                        self.active_keys[key] = False
                    else:
                        self.active_keys[key] = True
                except Exception as exc:
                    logger.error(f"MIDI release error: {exc}")
                    self.active_keys[key] = True
                return
            self._active_midi_notes.pop(key, None)
            base_key, _ = get_keyboard_parts(key)
            if base_key is None or not self.keyboard:
                self.active_keys[key] = False
                return
            try:
                self.keyboard.release(base_key)
            except Exception as exc:
                logger.error(f"Release error: {exc}")
            self.active_keys[key] = False

    def _report_output_release_failure(self) -> None:
        """Show a localized warning when an output route could not be released."""
        callback = getattr(self, "playback_status_callback", None)
        if callable(callback):
            callback(tr("shutdown.release_failed"))
        logger.warning(
            "One or more output routes remain active after an emergency release."
        )

    def release_all(self):
        self._reset_ctrl_state()
        with self._timers_lock:
            pending = list(self.pending_timers)
            self.pending_timers.clear()
        for timer in pending:
            try:
                timer.cancel()
            except Exception:
                logger.debug("Could not cancel pending note timer", exc_info=True)

        backend_keys_released = True
        # Keep the same lock order as key-down/key-up handlers. Preserve source
        # mappings until physical/MIDI/audio release results are known.
        with self._mistake_lock:
            with self.lock:
                audio_keys = getattr(self, "_active_audio_notes", None)
                if self.audio_player and (
                    self.audio_enabled or (audio_keys is not None and audio_keys)
                ):
                    try:
                        audio_flushed = self.audio_player.all_notes_off()
                    except Exception:
                        logger.exception("Could not stop all audio notes")
                    else:
                        if audio_keys is not None and audio_flushed is not False:
                            audio_keys.clear()
                        elif audio_flushed is False:
                            logger.warning(
                                "Some audio notes remain active after emergency release"
                            )

                midi_keys = getattr(self, "_active_midi_output_keys", None)
                keyboard_keys = getattr(self, "_active_keyboard_keys", None)

                if self.midi_out_enabled and self.midi_port:
                    try:
                        midi_flushed = self.midi_service.all_notes_off()
                        if midi_keys is not None and midi_flushed is not False:
                            midi_keys.clear()
                        elif midi_flushed is False:
                            logger.warning(
                                "Some MIDI notes remain active after emergency release"
                            )
                    except Exception:
                        logger.exception("Could not stop all MIDI notes")
                elif midi_keys:
                    # MIDI output may have been disabled after the notes started.
                    # Still release those notes through the MIDI service.
                    for key in tuple(midi_keys):
                        note = self._active_midi_notes.get(key, key_to_midi(key))
                        try:
                            midi_released = self._midi_note_off(note)
                        except Exception as exc:
                            logger.error(
                                "Could not release MIDI note %r: %s", note, exc
                            )
                        else:
                            if midi_released is not False:
                                midi_keys.discard(key)

                if keyboard_keys is None:
                    # Legacy instances predating output-route tracking.
                    keyboard_keys = {
                        key
                        for key, is_active in self.active_keys.items()
                        if is_active
                    }
                for key in tuple(keyboard_keys):
                    base_key, _ = get_keyboard_parts(key)
                    if base_key and self.keyboard:
                        try:
                            self.keyboard.release(base_key)
                        except Exception as exc:
                            logger.error(
                                "Could not release keyboard key %r: %s",
                                base_key,
                                exc,
                            )
                        else:
                            if hasattr(self, "_active_keyboard_keys"):
                                self._active_keyboard_keys.discard(key)
                    else:
                        if hasattr(self, "_active_keyboard_keys"):
                            self._active_keyboard_keys.discard(key)

                # The Windows scan-code backend also tracks temporary modifiers
                # (Shift/Ctrl) used inside chord injection. A failed key-up must
                # remain owned by the backend and be retried during emergency stop.
                release_backend_keys = getattr(self.keyboard, "release_all", None)
                if callable(release_backend_keys):
                    try:
                        backend_keys_released = release_backend_keys()
                    except Exception:
                        backend_keys_released = False
                        logger.exception(
                            "Could not release all keys through the Windows backend"
                        )
                    else:
                        if backend_keys_released is False:
                            pass
                        elif backend_keys_released is True:
                            if hasattr(self, "_active_keyboard_keys"):
                                self._active_keyboard_keys.clear()
                            else:
                                keyboard_keys.clear()

                remaining_midi = set(midi_keys or ())
                remaining_keyboard = set(
                    getattr(self, "_active_keyboard_keys", set())
                )
                remaining_audio = set(audio_keys or ())
                remaining = remaining_midi | remaining_keyboard | remaining_audio
                self.active_keys.clear()
                for key in remaining:
                    self.active_keys[key] = True
                for key in tuple(self._active_midi_notes):
                    if (
                        key not in remaining_midi
                        and key not in remaining_audio
                    ):
                        self._active_midi_notes.pop(key, None)

            remaining_targets = (
                remaining_midi | remaining_keyboard | remaining_audio
            )
            # Preserve a source-key entry even when all of its output targets
            # were released. Its eventual physical key-up must be consumed,
            # not reinterpreted as a new release for the original key.
            for source_key, targets in tuple(self._mistake_key_map.items()):
                self._mistake_key_map[source_key] = tuple(
                    target for target in targets if target in remaining_targets
                )
            self._mistake_key_ref_counts = {
                target: references
                for target, references in self._mistake_key_ref_counts.items()
                if target in remaining_targets
            }
            self._mistake_stale_releases = {
                source_key: count
                for source_key, count in self._mistake_stale_releases.items()
                if source_key in self._mistake_key_map
            }

        return bool(not remaining and backend_keys_released is not False)

    def play_chord(self, chord):
        if not chord:
            return
        for k in chord:
            self.press_key(k)

    def release_chord(self, chord):
        if not chord:
            return
        for k in reversed(chord):
            self.release_key(k)

    def _release_active_chord(self, chord, ctrl=False):
        """Emergency/immediate release used by stop, restart and song changes."""
        if not chord:
            return
        if self.mode == 2:
            for key in chord:
                self._record_event([key], "release")
                self.release_key(key)
        else:
            self._record_event(chord, "release", ctrl=ctrl)
            self.release_chord(chord)

    def _wait_pedal_release(self, timeout=10.0):
        """Wait for pedal-up; retain its exact edge timestamp for note release."""
        started = time.perf_counter()
        while (self.hold_star and self.playing
                and not self.restart and not self.freeze_note):
            if time.perf_counter() - started > timeout:
                logger.warning(f"hold_star timeout ({timeout}s) — force release")
                self._set_pedal_state(False)
                break
            time.sleep(0.002)

    def _frozen_loop(self, chord, no_ctrl, with_ctrl):
        """
        Пока freeze включён: держим note_index на месте.
        Педаль ↓ → нажать текущий аккорд (можно много раз).
        Педаль ↑ → отпустить.
        Выход — только если пользователь снял freeze / skip / restart /
        stop / сменил песню.
        """
        _song = self.song
        _idx = self.note_index
        _was_holding = False
        active_delays = {}
        while (self.freeze_note and self.playing
                and not self.restart and not self.is_playback
                and self.skip_notes == 0
                and self.song is _song
                and self.note_index == _idx):
            if self.hold_star and not _was_holding:
                press_generation = self._pedal_pressed_generation
                if self.mode != 2:
                    self._record_event(chord, "press", ctrl=bool(with_ctrl))
                active_delays = self._press_chord_groups(
                    no_ctrl, with_ctrl, pedal_bound=True,
                    cancel_fn=lambda: not self.playing or self.restart,
                )
                # The pedal may have gone up while a delayed note was waiting.
                # Finish that old cycle before reacting to a quick new press.
                if self._pedal_generation != press_generation:
                    if active_delays:
                        self._release_active_chord(
                            list(active_delays), ctrl=bool(with_ctrl)
                        )
                    active_delays = {}
                    _was_holding = False
                    continue
            elif not self.hold_star and _was_holding and active_delays:
                self._release_active_chord(
                    list(active_delays), ctrl=bool(with_ctrl)
                )
                active_delays = {}
                _was_holding = False
                continue
            _was_holding = self.hold_star
            time.sleep(0.01)
        # On leaving freeze/stop, never strand a key while the pedal is held.
        if active_delays:
            self._release_active_chord(
                list(active_delays), ctrl=bool(with_ctrl)
            )
        self._force_release_all = False

    def _force_release_everything(self):
        """Immediately release every output route owned by the application.

        Pedal-up can arrive on the keyboard-listener thread. Reuse the common
        route-aware emergency path so MIDI-only notes are not sent physical
        keyboard key-ups and failed releases remain tracked for retry.
        """
        self.release_all()

    def _pedal_watchdog(self, stop_event=None):
        """Watch for a missed physical pedal release on Windows."""
        monitor = self.key_state_backend
        if not monitor.available:
            return

        logger.info("pedal watchdog started")
        while stop_event is None or not stop_event.is_set():
            try:
                # The watchdog must protect both the continuous text
                # player and the separate timed-recording playback worker.
                # Timed playback sets is_playback without setting playing.
                if not (self.playing or getattr(self, "is_playback", False)):
                    time.sleep(0.05)
                    continue

                any_down = monitor.any_pressed(self.pedal_keys)
                if not any_down and self.hold_star:
                    logger.info("pedal watchdog: physical release detected")
                    self._set_pedal_state(False)
                elif any_down and not self.hold_star:
                    self._set_pedal_state(True)

                time.sleep(0.01)
            except Exception as exc:
                logger.error("pedal watchdog loop error: %s", exc)
                if stop_event is not None and stop_event.is_set():
                    break
                time.sleep(0.1)


    def _release_ctrl(self):
        """
        Отпускает Ctrl ТОЛЬКО если мы его сами нажимали (_ctrl_active == True).
        Не трогает Ctrl, если это была обычная нота — чтобы не слать
        фантомные keyup-события, которые рвут состояние модификаторов в ОС.
        """
        if self._ctrl_active and self.keyboard:
            try:
                self.keyboard.release(self.keyboard_backend.key.ctrl_l)
            except Exception:
                pass
            try:
                self.keyboard.release(self.keyboard_backend.key.ctrl)
            except Exception:
                pass
        self._ctrl_active = False

    def _reset_ctrl_state(self):
        self._ctrl_pending = False
        self._release_ctrl()

    def _log_play_start(self):
        self._play_start_time = time.time()

    def _log_play_end(self):
        if self._play_start_time is None:
            return
        dur = time.time() - self._play_start_time
        self._play_start_time = None
        if dur < 1.0:
            return
        entry = {
            "name": self.song_name or "?",
            "start": datetime.now().isoformat(),
            "duration": round(dur, 1),
        }
        self.play_history.append(entry)
        save_history(self.play_history)

    def next_song(self):
        n = len(self.playlist)
        if n == 0:
            return
        with self.lock:
            self._log_play_end()
            old = self.song_index
            found = False
            for _ in range(n):
                self.song_index = (self.song_index + 1) % n
                if self.playlist[self.song_index][1]:
                    self.song_name, self.song = self.playlist[self.song_index]
                    self.note_index = 0
                    self.frozen_note_index = 0
                    self.progress = 0
                    self._reset_ctrl_state()
                    self._apply_song_profile()
                    found = True
                    break
            if not found:
                self.song_index = old
                return
        # Синхронизируем транспоз вне блокировки (может спать)
        if self.current_transpose != self.initial_transpose:
            self._handle_transpose(self.initial_transpose)
        self._gui_update()

    def _apply_song_profile(self):
        p = self.song_profiles.get(self.song_name)
        self.initial_transpose = 0
        if not isinstance(p, dict) or not p:
            return
        self.mode = normalize_mode(p.get("mode", self.mode), default=self.mode)
        self.bpm = normalize_bpm(p.get("bpm", self.bpm))
        self.speed = normalize_speed(p.get("speed", self.speed), default=self.speed)
        # Не трогаем current_transpose — он отражает состояние игры
        
    def _play_latest_recording(self):
        if not self.recordings_index:
            return
        latest = max(self.recordings_index, key=lambda e: e.get('date', ''))
        json_path = os.path.join(RECORDINGS_DIR, latest.get('json_file', ''))
        if not os.path.exists(json_path):
            return
        if self.load_recording(json_path):
            self.start_playback()

    @property
    def is_recording(self):
        return self.recording_session.is_recording

    @property
    def recording_events(self):
        return self.recording_session.events

    @property
    def recording_start_time(self):
        return self.recording_session.start_time

    @property
    def recording_song_name(self):
        return self.recording_session.song_name

    def start_recording(self):
        if getattr(self, "_pending_recording_save", None) is not None:
            logger.warning(
                "Cannot start another recording until the previous captured data is saved."
            )
            return False
        if not self.recording_session.start(self.song_name):
            return False
        self._gui_update()
        return True

    def _append_recording_event(self, key, action, ctrl=False):
        return self.recording_session.append(key, action, ctrl=ctrl)

    def stop_recording(self, custom_name=None):
        pending = getattr(self, "_pending_recording_save", None)
        if pending is None:
            capture = self.recording_session.stop()
            if capture is None:
                return True
            events = finalize_recording_events(capture.events, capture.end_time)
            if not events:
                self._gui_update()
                return True
            pending = (custom_name or capture.song_name, events)
            self._pending_recording_save = pending

        name, events = pending
        saved_name = self._save_recording(name, events)
        if saved_name is None:
            logger.error("Recording was captured but could not be saved; retained for retry.")
            self._gui_update()
            return False

        self._pending_recording_save = None
        self._gui_update()
        return True

    def _save_recording(self, name, events):
        metadata = {
            "mode": self.mode,
            "min_delay": self.min_note_delay,
            "max_delay": self.max_note_delay,
        }
        midi_exporter = self.export_recording_to_midi if HAS_MIDI else None
        return self.recording_file_store.save(
            name,
            events,
            metadata=metadata,
            midi_exporter=midi_exporter,
        )

    def save_recording_events(self, name, events):
        return self._save_recording(name, events)

    def update_recording_events(self, json_filename, events):
        midi_exporter = self.export_recording_to_midi if HAS_MIDI else None
        return self.recording_file_store.update(
            json_filename,
            events,
            midi_exporter=midi_exporter,
        )

    def export_recording_to_midi(self, events, filename):
        if not HAS_MIDI or not events:
            return False
        try:
            midi_notes = recording_events_to_midi_notes(events)
            write_midi_file(filename, midi_notes, bpm=60.0)
            return os.path.isfile(filename) and os.path.getsize(filename) > 0
        except Exception as e:
            logger.error("MIDI export error: %s", e)
            return False

    def load_recording(self, filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as source:
                data = json.load(source)
            if not isinstance(data, dict):
                return False
            events = reconstruct_legacy_recording_events(
                data.get("events", [])
            )
            if not events:
                return False
            self.playback_events = finalize_recording_events(
                events,
                max(event["time"] for event in events),
            )
            return bool(self.playback_events)
        except Exception as e:
            logger.error("Load recording error: %s", e)
            return False

    def preview_recording(self, filepath, seconds=5.0):
        if self.is_playback:
            return False
        if not self.load_recording(filepath):
            return False
        self._preview_active = True
        started = bool(self.start_playback(limit_seconds=seconds))
        if not started:
            self._preview_active = False
        return started

    def _has_playback_output(self, *, allow_audio_preview=False):
        """Return whether this playback mode has a real note-output route."""
        if getattr(self, "keyboard", None) is not None:
            return True

        midi_service = getattr(self, "midi_service", None)
        if (
            getattr(self, "midi_out_enabled", False)
            and midi_service is not None
            and getattr(midi_service, "available", False)
            and getattr(midi_service, "port", None) is not None
        ):
            return True

        return bool(
            allow_audio_preview
            and getattr(self, "audio_enabled", False)
            and getattr(self, "audio_player", None) is not None
        )

    def _report_playback_output_unavailable(self):
        callback = getattr(self, "playback_status_callback", None)
        if callable(callback):
            callback(tr("player.output_unavailable"))
        self._gui_update()

    def start_playback(self, limit_seconds=0, start_index=0):
        """Serialize direct timed starts against trainer and all transport commands."""
        command_lock = getattr(self, "_transport_command_lock", None)
        if command_lock is None:
            command_lock = threading.RLock()
            self._transport_command_lock = command_lock
        if not command_lock.acquire(blocking=False):
            callback = getattr(self, "playback_status_callback", None)
            if callable(callback):
                message = (
                    tr("trainer.playback_active")
                    if getattr(self, "_trainer_active", False)
                    else tr("player.previous_playback_stopping")
                )
                callback(message)
            self._gui_update()
            return False
        try:
            return self._start_playback_transaction(
                limit_seconds=limit_seconds,
                start_index=start_index,
            )
        finally:
            command_lock.release()

    def _start_playback_transaction(self, limit_seconds=0, start_index=0):
        """Serialize concurrent UI/hotkey starts of the timed playback worker."""
        start_lock = getattr(self, "_playback_start_lock", None)
        if start_lock is None:
            start_lock = threading.Lock()
            self._playback_start_lock = start_lock
        if not start_lock.acquire(blocking=False):
            callback = getattr(self, "playback_status_callback", None)
            if callable(callback):
                callback(tr("player.previous_playback_stopping"))
            self._gui_update()
            return False
        try:
            return self._start_playback_locked(
                limit_seconds=limit_seconds,
                start_index=start_index,
            )
        finally:
            start_lock.release()

    def _start_playback_locked(self, limit_seconds=0, start_index=0):
        if getattr(self, "_trainer_active", False):
            callback = getattr(self, "playback_status_callback", None)
            if callable(callback):
                callback(tr("trainer.playback_active"))
            self._gui_update()
            return False
        if self.is_playback or not self.playback_events:
            return False

        previous_worker = getattr(self, "playback_thread", None)
        worker_is_alive = getattr(previous_worker, "is_alive", None)
        if callable(worker_is_alive):
            try:
                previous_worker_running = bool(worker_is_alive())
            except Exception:
                # A worker whose liveness cannot be checked is unsafe to reuse.
                previous_worker_running = True
            if previous_worker_running:
                callback = getattr(self, "playback_status_callback", None)
                if callable(callback):
                    callback(tr("player.previous_playback_stopping"))
                self._gui_update()
                return False

        preview_active = bool(getattr(self, "_preview_active", False))
        if not self._has_playback_output(allow_audio_preview=preview_active):
            self._report_playback_output_unavailable()
            return False
        midi_service = getattr(self, "midi_service", None)
        midi_output_active = bool(
            getattr(self, "midi_out_enabled", False)
            and midi_service is not None
            and getattr(midi_service, "available", False)
            and getattr(midi_service, "port", None) is not None
        )
        audio_player = getattr(self, "audio_player", None)
        audio_only_preview = bool(
            preview_active
            and getattr(self, "keyboard", None) is None
            and not midi_output_active
            and getattr(self, "audio_enabled", False)
            and audio_player is not None
            and bool(getattr(audio_player, "ok", True))
        )
        # A local audio-only preview needs no target window. Every playback
        # path capable of sending physical keys or MIDI must still prove that
        # the real Roblox Player process owns foreground focus on Windows.
        if os.name == "nt" and not audio_only_preview:
            if not activate_roblox_window():
                callback = getattr(self, "playback_status_callback", None)
                if callable(callback):
                    callback(tr("player.roblox_focus_required"))
                self._gui_update()
                return False
        callback = getattr(self, "playback_status_callback", None)
        if callable(callback):
            callback(None)
        try:
            requested_start = int(start_index)
        except (TypeError, ValueError):
            requested_start = 0
        self.playback_start_index = max(
            0, min(requested_start, len(self.playback_events) - 1)
        )
        release_result = self.release_all()
        if release_result is False:
            self._preview_active = False
            callback = getattr(self, "playback_status_callback", None)
            if callable(callback):
                callback(tr("shutdown.release_failed"))
            self._gui_update()
            return False

        self.is_playback = True
        self.playback_stop = False
        self.playback_paused = False
        self.playback_elapsed = 0
        self.playback_limit = limit_seconds
        self.playback_thread = self.application_runtime.start_task(
            "timed-playback",
            self._playback_worker,
        )
        if self.playback_thread is None:
            self.playback_stop = True
            self.is_playback = False
            self._preview_active = False
            self._gui_update()
            return False
        self._gui_update()
        return True

    def stop_playback(self):
        """Serialize direct timed stop against trainer and transport commands."""
        command_lock = getattr(self, "_transport_command_lock", None)
        if command_lock is None:
            command_lock = threading.RLock()
            self._transport_command_lock = command_lock
        with command_lock:
            return self._stop_playback_transaction()

    def _stop_playback_transaction(self):
        """Serialize timed playback stop against start requests."""
        start_lock = getattr(self, "_playback_start_lock", None)
        if start_lock is None:
            start_lock = threading.Lock()
            self._playback_start_lock = start_lock
        with start_lock:
            return self._stop_playback_locked()

    def _stop_playback_locked(self):
        worker = self.playback_thread
        if not self.is_playback and not (worker and worker.is_alive()):
            return
        self.playback_stop = True
        worker_stopped = self.application_runtime.stop_task(
            "timed-playback", timeout=0.5
        )
        self.is_playback = False
        release_result = self.release_all()
        self._preview_active = False
        self.playback_limit = 0
        self.playback_start_index = 0
        if release_result is False:
            self._report_output_release_failure()
        if worker_stopped is False:
            callback = getattr(self, "playback_status_callback", None)
            if callable(callback):
                callback(tr("player.previous_playback_stopping"))
        self._gui_update()
        return worker_stopped is not False and release_result is not False

    def toggle_playback_pause(self):
        if not self.is_playback:
            return
        self.playback_paused = not self.playback_paused
        self.playback_pause_time = (
            time.perf_counter() if self.playback_paused else 0.0
        )
        # The worker accounts for the complete blocked interval. Updating the
        # elapsed time here as well would double-count pauses.
        self._gui_update()

    def _playback_worker(self):
        TimedPlaybackService.run(self)

    def _record_event(self, chord, action, ctrl=False):
        if chord:
            self._append_recording_event("".join(chord), action, ctrl=ctrl)

    def _next_note_pos(self, idx):
        return next_note_position(self.song, idx)

    def _prev_note_pos(self, idx):
        return previous_note_position(self.song, idx)



    def _update_overlay_notes(self):
        if self.overlay_window:
            self.overlay_window.update_notes(self.song, self.note_index)

    def play_song(self, *, stop_event=None):
        if stop_event is None:
            SongPlaybackService.run(self)
        else:
            SongPlaybackService.run(self, stop_event=stop_event)

    def toggle_play(self):
        """Serialize text/timed play commands from UI and global hotkeys."""
        command_lock = getattr(self, "_transport_command_lock", None)
        if command_lock is None:
            command_lock = threading.RLock()
            self._transport_command_lock = command_lock
        with command_lock:
            return self._toggle_play_locked()

    def _toggle_play_locked(self):
        if getattr(self, "_trainer_active", False):
            callback = getattr(self, "playback_status_callback", None)
            if callable(callback):
                callback(tr("trainer.playback_active"))
            self._gui_update()
            return False
        if self.song.startswith(TIMED_MARKER):
            if self.is_playback:
                # F1 is a pause/resume control for timed notes, not a restart.
                # The Stop button / F9 remains the explicit way to cancel playback.
                self.toggle_playback_pause()
                return
            content = self.song[len(TIMED_MARKER):]
            events = parse_timed_note_text(content)
            if events:
                self.playback_events = events
                self._preview_active = False
                self.start_playback(start_index=self.playback_start_index)
                return
            logger.warning("Timed song but no events parsed — fallback to text engine")

        if not self.playing:
            if not self._has_playback_output():
                self._report_playback_output_unavailable()
                return False

        if not self.playing and os.name == "nt":
            if not activate_roblox_window():
                callback = getattr(self, "playback_status_callback", None)
                if callable(callback):
                    callback(tr("player.roblox_focus_required"))
                self._gui_update()
                return False

        if not self.playing:
            release_result = self.release_all()
            if release_result is False:
                self._report_output_release_failure()
                self._gui_update()
                return False
            callback = getattr(self, "playback_status_callback", None)
            if callable(callback):
                callback(None)
            self._log_play_start()
            self.current_transpose = self.initial_transpose
            self._reset_ctrl_state()
            if self.note_index >= len(self.song):
                self.note_index = 0
                self.progress = 0
        self.playing = not self.playing

    def toggle_play_smart(self):
        """Backward-compatible entry point for legacy callers and plugins."""
        RobloxPianoBot.toggle_play(self)

    def stop_transport(self):
        """Serialize full stop against concurrent UI and hotkey play requests."""
        command_lock = getattr(self, "_transport_command_lock", None)
        if command_lock is None:
            command_lock = threading.RLock()
            self._transport_command_lock = command_lock
        with command_lock:
            return self._stop_transport_locked()

    def _stop_transport_locked(self):
        self._log_play_end()
        self.playing = False
        self.freeze_note = False
        self._set_pedal_state(False)
        self.stop_playback()
        if self.release_all() is False:
            self._report_output_release_failure()

    def request_restart(self):
        self._transport_state.request_restart()

    def request_skip(self, delta):
        self._transport_state.request_skip(delta)

    def _handle_hotkey_action(self, matched_action):
        """Apply an already-matched keyboard command to the playback facade."""
        try:
            if matched_action == "toggle_play":
                self.transport_controller.toggle_play()
                self._gui_update()
            elif matched_action == "restart":
                self.transport_controller.restart()
            elif matched_action == "skip_fwd":
                self.transport_controller.skip(25)
            elif matched_action == "skip_back":
                self.transport_controller.skip(-25)
            elif matched_action == "pause_playback":
                self.toggle_playback_pause()
            elif matched_action == "freeze":
                self.freeze_note = not self.freeze_note
                self._gui_update()
            elif matched_action == "next_mode":
                self.mode = 2 if self.mode == 1 else 1
                self.save_app_settings()
                self._gui_update()
            elif matched_action == "next_song":
                self.next_song()
            elif matched_action == "stop":
                self.transport_controller.stop()
                self._gui_update()
            elif matched_action == "last_rec":
                self._play_latest_recording()
            elif matched_action == "record":
                if self.is_recording:
                    self.stop_recording()
                else:
                    self.start_recording()
                self._gui_update()
            elif matched_action == "speed_up":
                self.speed = min(2.0, self.speed + 0.05)
                self._gui_update()
            elif matched_action == "speed_down":
                self.speed = max(0.5, self.speed - 0.05)
                self._gui_update()
        except Exception as exc:  # noqa: BLE001 - command failures must not kill the global listener
            logger.exception(
                "Hotkey action %s failed: %s",
                matched_action,
                exc,
            )

    def _handle_physical_note_event(self, key, action, modifiers=frozenset()):
        """Keep recording behaviour and forward accepted keys to the trainer."""
        modifiers = frozenset(modifiers or ())
        self._append_recording_event(
            key, action, ctrl=("ctrl" in modifiers)
        )
        callback = self.note_input_callback
        if callable(callback):
            try:
                callback(key, action, time.perf_counter(), modifiers)
            except RuntimeError:
                # The owning Qt window may already be closing.
                self.note_input_callback = None

    def listen_keys(self):
        router = KeyboardInputRouter(
            backend=self.keyboard_backend,
            get_hotkeys=lambda: self.hotkeys,
            get_pedal_keys=lambda: self.pedal_keys,
            on_hotkey=self._handle_hotkey_action,
            on_pedal_state=self._set_pedal_state,
            on_note_event=self._handle_physical_note_event,
        )
        router.run()



# ═══════════════════════════════════════════════════════════════════
#                     RECORDINGS MANAGER
# ═══════════════════════════════════════════════════════════════════

class RecordingsManagerDialog(_RecordingsManagerDialog):
    """Compatibility facade injecting paths, translation and editor dependencies."""

    def __init__(self, bot, parent=None):
        super().__init__(
            bot,
            parent,
            translate=tr,
            recordings_dir=RECORDINGS_DIR,
            recordings_index_path=RECORDINGS_INDEX,
            editor_dialog_factory=RecordingEditorDialog,
            button_factory=HoverButton,
        )


# ═══════════════════════════════════════════════════════════════════

class RecordingEditorDialog(_RecordingEditorDialog):
    """Compatibility facade injecting translator, storage path and themed buttons."""

    def __init__(self, bot, parent=None, initial_json_file=None):
        super().__init__(
            bot,
            parent,
            initial_json_file,
            translate=tr,
            recordings_dir=RECORDINGS_DIR,
            button_factory=HoverButton,
        )


# ═══════════════════════════════════════════════════════════════════
#                           LOG VIEWER
# ═══════════════════════════════════════════════════════════════════

class LogViewerDialog(_LogViewerDialog):
    """Compatibility facade for the extracted log viewer."""

    def __init__(self, parent=None):
        super().__init__(parent, log_path=LOG_FILE, translate=tr)


def _collect_bug_report_diagnostics(keyboard_backend=None):
    diagnostics = {
        "app_version": CURRENT_VERSION,
        "edition": BUILD_FLAVOR,
        "operating_system": platform.platform(),
        "python_version": platform.python_version(),
        "embedded_browser": "available" if HAS_WEBENGINE else "not included",
        "audio": "available" if HAS_AUDIO else "unavailable",
        "midi_library": "available" if HAS_MIDI else "unavailable",
        "midi_output": "available" if HAS_MIDI_OUT else "unavailable",
    }
    if keyboard_backend is not None:
        permission_probe = getattr(keyboard_backend, "permission_status", None)
        if callable(permission_probe):
            diagnostics["keyboard"] = permission_probe().as_dict()
    return diagnostics


class BugReportDialog(_BugReportDialog):
    """Compatibility facade injecting app-owned diagnostics and localization."""

    def __init__(self, parent=None, *, keyboard_backend=None):
        super().__init__(
            parent,
            translate=tr,
            diagnostics_provider=lambda: _collect_bug_report_diagnostics(
                keyboard_backend
            ),
        )


class UpdateSelectionDialog(_UpdateSelectionDialog):
    """Compatibility facade preserving AstraKeys' historical constructor."""

    def __init__(self, releases, current_flavor, parent=None):
        super().__init__(
            releases,
            current_flavor,
            parent,
            translate=tr,
            update_flavors=UPDATE_FLAVORS,
        )


class UpdateProgressDialog(_UpdateProgressDialog):
    """Compatibility facade injecting application localization."""

    def __init__(self, version, edition, parent=None):
        super().__init__(version, edition, parent, translate=tr)


class SongNotesEditorDialog(_SongNotesEditorDialog):
    """Compatibility facade preserving the original application API."""

    def __init__(self, song, parent=None):
        super().__init__(song, parent, translate=tr)


class BotGUI(UpdateControllerMixin, QtWidgets.QWidget):
    _update_requested = QtCore.pyqtSignal()
    _training_note_event = QtCore.pyqtSignal(str, str, float, object)
    _status_message_requested = QtCore.pyqtSignal(object)


    def _fill_shared_search_types(self):
        if not hasattr(self, "shared_search_type"):
            return
        selected = self.shared_search_type.currentData()
        self.shared_search_type.blockSignals(True)
        self.shared_search_type.clear()
        self.shared_search_type.addItem(tr('playlist.search_title'), "title")
        self.shared_search_type.addItem(tr('playlist.search_trello'), "trello")
        self.shared_search_type.addItem(tr('playlist.search_label'), "label")
        index = self.shared_search_type.findData(selected)
        self.shared_search_type.setCurrentIndex(index if index >= 0 else 0)
        self.shared_search_type.blockSignals(False)

    def _build_help_text(self):
        hotkeys = self.bot.hotkeys
        labels = {
            "toggle_play": tr("help.toggle_play"),
            "restart": tr("help.restart"),
            "skip_fwd": tr("help.skip_fwd"),
            "skip_back": tr("help.skip_back"),
            "freeze": tr("help.freeze"),
            "next_mode": tr("help.next_mode"),
            "next_song": tr("help.next_song"),
            "stop": tr("help.stop"),
            "record": tr("help.record"),
        }
        parts = []
        for action, label in labels.items():
            combo = hotkeys.get(action, "")
            if combo:
                parts.append(f"{combo.upper()} {label}")
        return " · ".join(parts)

    def _debounce_save_settings(self):
        """Schedule persistence on the GUI thread, coalescing rapid changes."""
        if self._save_settings_timer is not None:
            self._save_settings_timer.start()

    def __init__(self, bot):
        super().__init__()
        self.bot = bot
        self._close_retry_scheduled = False
        self._status_override = None
        self._status_clear_timer = QtCore.QTimer(self)
        self._status_clear_timer.setSingleShot(True)
        self._status_clear_timer.timeout.connect(self._clear_status_override)
        self._status_message_requested.connect(
            self.show_status_message,
            QtCore.Qt.ConnectionType.QueuedConnection,
        )
        self.bot.playback_status_callback = self._status_message_requested.emit
        self._configure_update_controller(
            translate=tr,
            update_supported=IS_WINDOWS_UPDATE_SUPPORTED,
            build_flavor=BUILD_FLAVOR,
            current_version=CURRENT_VERSION,
            select_release=select_release,
            version_parser=version_tuple,
            selection_dialog_factory=UpdateSelectionDialog,
            progress_dialog_factory=UpdateProgressDialog,
            release_worker_factory=_ReleaseCatalogWorker,
            download_worker_factory=_UpdateDownloadWorker,
            replace_and_restart=perform_replacement_and_restart,
        )
        self.playlist_service = PlaylistService()
        self.playlist_store = PlaylistStore(PLAYLIST_FILE)
        self.playlist_controller = PlaylistController(
            self,
            translate=tr,
            backup_playlist=backup_playlist,
            save_draft=save_draft,
            playlist_file=PLAYLIST_FILE,
            bulk_worker_factory=_BulkPlaylistImportWorker,
        )
        self.shared_catalog = []
        self.bundled_shared_catalog = []
        self.online_shared_catalog = []
        self._online_catalog_loaded = False
        self._shared_catalog_thread = None
        self._shared_catalog_worker = None
        self.shared_catalog_controller = SharedCatalogController(
            self,
            translate=tr,
            has_webengine=HAS_WEBENGINE,
            vp_sheets_url=VP_SHEETS_URL,
            app_data_dir=APP_DATA_DIR,
            bundled_playlist_file=BUNDLED_PLAYLIST_FILE,
            browser_dialog_factory=VPSheetsBrowserDialog,
            catalog_worker_factory=_SharedCatalogWorker,
        )
        self._i18n_widgets = {}
        self._animations = []
        self._last_recording = False
        self._last_playback = False
        self._save_settings_timer = QtCore.QTimer(self)
        self._save_settings_timer.setSingleShot(True)
        self._save_settings_timer.setInterval(500)
        self._save_settings_timer.timeout.connect(self.bot.save_app_settings)
        self._local_playlist_search_names = []
        self._local_playlist_search_timer = QtCore.QTimer(self)
        self._local_playlist_search_timer.setSingleShot(True)
        self._local_playlist_search_timer.setInterval(120)
        self._local_playlist_search_timer.timeout.connect(
            self._apply_local_playlist_filter
        )

        self._update_requested.connect(self.on_state_changed, QtCore.Qt.ConnectionType.QueuedConnection)
        self.bot.set_gui_update_callback(self._update_requested.emit)
        self._bug_report_shortcut = QtGui.QShortcut(
            QtGui.QKeySequence("Ctrl+Shift+B"), self
        )
        self._bug_report_shortcut.activated.connect(
            lambda: BugReportDialog(self, keyboard_backend=self.bot.keyboard_backend).exec()
        )

        self.setWindowTitle("AstraKeys")
        self.setWindowOpacity(0.0)
        primary_screen = QtWidgets.QApplication.primaryScreen()
        screen = (
            primary_screen.availableGeometry()
            if primary_screen is not None
            else QtCore.QRect(0, 0, 1280, 800)
        )
        max_width = max(1, screen.width() - 24)
        max_height = max(1, screen.height() - 24)
        minimum_width = min(760, max_width)
        minimum_height = min(620, max_height)
        self.setMinimumSize(minimum_width, minimum_height)
        width = min(1040, max_width)
        height = min(760, max_height)
        self.setGeometry(
            screen.x() + max(0, (screen.width() - width) // 2),
            screen.y() + max(0, (screen.height() - height) // 2),
            width,
            height,
        )
        self.load_window_state()

        # A saved window position may belong to a monitor that is no longer
        # connected. Keep the entire window inside the current work area.
        current = self.geometry()
        width = min(
            max(minimum_width, current.width()),
            min(1180, max_width),
        )
        height = min(max(minimum_height, current.height()), max_height)
        x = min(
            max(current.x(), screen.x()),
            screen.x() + screen.width() - width,
        )
        y = min(
            max(current.y(), screen.y()),
            screen.y() + screen.height() - height,
        )
        self.setGeometry(x, y, width, height)

        build_main_window(
            self,
            translate=tr,
            translator=tr_obj,
            supported_langs=SUPPORTED_LANGS,
            lang_labels=LANG_LABELS,
            bug_report_dialog=BugReportDialog,
            log_viewer_dialog=LogViewerDialog,
            build_flavor=BUILD_FLAVOR,
        )
        self._training_note_event.connect(
            self.trainer_panel.handle_keyboard_event,
            QtCore.Qt.ConnectionType.QueuedConnection,
        )
        self.bot.note_input_callback = self._training_note_event.emit
        self._update_mode_ui()

        self.overlay_window = NoteOverlayWindow(bot=self.bot, parent_gui=self)
        self.bot.set_overlay_window(self.overlay_window)

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.refresh)
        self.timer.start(150)

        self.draft_timer = QtCore.QTimer()
        self.draft_timer.timeout.connect(self._autosave_draft)
        self.draft_timer.start(2000)

        self.load_playlist()
        self.trainer_panel.refresh_songs()
        self._refresh_midi_ports()
        if self.bot.midi_out_enabled and self.bot.midi_port_name:
            ok, err = self.bot.open_midi_port(self.bot.midi_port_name)
            if ok:
                self.midi_status_label.setText(tr('midi.connected', name=self.bot.midi_port_name))
            else:
                self.bot.midi_out_enabled = False
                self.midi_enable_check.setChecked(False)
                self.midi_status_label.setText(tr('midi.error'))

        QtCore.QTimer.singleShot(80, self._fade_in)
        QtCore.QTimer.singleShot(300, self.apply_native_titlebar_theme)
        QtCore.QTimer.singleShot(600, self._restore_draft_if_any)
        if self._restore_maximized:
            self._restore_maximized = False
            QtCore.QTimer.singleShot(0, self.showMaximized)

    def _lbl(self, key, parent_layout=None, min_width=None, obj_name=None):
        lbl = QtWidgets.QLabel(tr(key))
        if min_width is not None:
            lbl.setMinimumWidth(min_width)
        if obj_name:
            lbl.setObjectName(obj_name)
        self._i18n_widgets.setdefault(key, []).append(('text', lbl))
        if parent_layout is not None:
            parent_layout.addWidget(lbl)
        return lbl

    def _tr_btn(self, key, parent_layout=None):
        b = HoverButton(tr(key))
        self._i18n_widgets.setdefault(key, []).append(('text', b))
        if parent_layout is not None:
            parent_layout.addWidget(b)
        return b

    def _tr_chk(self, key, parent_layout=None):
        c = QtWidgets.QCheckBox(tr(key))
        self._i18n_widgets.setdefault(key, []).append(('text', c))
        if parent_layout is not None:
            parent_layout.addWidget(c)
        return c

    def _icon_btn(self, text, key, size=32):
        b = HoverButton(text)
        b.setProperty("role", "icon")
        b.setFixedSize(size, size)
        b.setToolTip(tr(key))
        self._i18n_widgets.setdefault(key, []).append(('tooltip', b))
        return b

    def _keep_anim(self, anim, on_finished=None):
        self._animations.append(anim)
        def _cleanup():
            try:
                self._animations.remove(anim)
            except ValueError:
                pass
            if on_finished:
                try: on_finished()
                except Exception: pass
        anim.finished.connect(_cleanup)
        anim.start()

    def _fade_in(self):
        anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(420); anim.setStartValue(0.0); anim.setEndValue(1.0)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._keep_anim(anim)

    def _apply_theme(self, target_key):
        """Apply one of the three official palettes in a single pass."""
        if target_key not in BUILTIN_THEME_KEYS:
            logger.warning("Ignoring unsupported built-in theme selection: %r", target_key)
            target_key = get_current_theme_key()
        set_current_theme_key(target_key)
        app = QtWidgets.QApplication.instance()
        if app is not None:
            apply_theme(app)
        for theme_key, action in getattr(self, "theme_menu_actions", {}).items():
            action.setChecked(theme_key == target_key)
        self.apply_native_titlebar_theme()
        if self.overlay_window:
            self.overlay_window._apply_theme_from_current()
            self.overlay_window.apply_settings()
        self.bot.save_app_settings()

    def apply_native_titlebar_theme(self):
        """Apply Windows-only native caption colors when DWM is available."""
        if not WINDOWS_BACKEND.available:
            return
        try:
            theme = get_theme()

            def rgb(key):
                color = QtGui.QColor(theme[key])
                return color.red(), color.green(), color.blue()

            WINDOWS_BACKEND.set_caption_colors(
                int(self.winId()),
                background=rgb("bg"),
                text=rgb("text"),
                border=rgb("border"),
            )
        except Exception as exc:
            logger.debug("Native title-bar tint is unavailable: %s", exc)

    def _configure_edition_ui(self):
        """Keep Lite focused on playlist, playback and essential game controls."""
        # Mode is already selectable in Settings; the extra toolbar toggle did
        # the same thing and created a second place to change the same setting.
        self.next_mode_btn.hide()
        if BUILD_FLAVOR != "lite":
            return

        self.more_menu_actions["log"].setVisible(False)
        if self.playlist_tabs.count() > 1:
            self.playlist_tabs.removeTab(1)
        self.playlist_tabs.tabBar().hide()
        if self.tabs.count() > 1:
            self.tabs.removeTab(1)
        self.tabs.tabBar().hide()

        for widget in (
            self.manage_btn,
            self.history_btn,
            self.hotkeys_btn,
            self.converter_btn,
            self.trainer_record_btn,
            self.rec_btn,
            self.playback_btn,
            self.stop_btn,
            self.pause_btn,
            self.audio_enable_check,
            self.hint,
        ):
            widget.hide()

        self.publish_song_btn.hide()

    def _slider_row(self, parent, key, lo, hi, val, cb):
        row = QtWidgets.QHBoxLayout()
        self._lbl(key, row, min_width=180)
        s = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        s.setRange(lo, hi); s.setValue(val)
        s.valueChanged.connect(cb)
        row.addWidget(s, 1)
        vl = QtWidgets.QLabel(str(val)); vl.setMinimumWidth(40)
        vl.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        row.addWidget(vl)
        parent.addLayout(row)
        return s, vl

    def _update_mode_ui(self):
        is_delay_mode = (self.bot.mode == 2)
        for w in (self.min_slider, self.max_slider, self.min_lbl, self.max_lbl):
            w.setEnabled(is_delay_mode)

    def set_main_section(self, section):
        """Switch the compact main navigation without rebuilding app state."""
        indexes = {
            "autoplayer": 0,
            "trainer": 1,
            "editor": 2,
            "converter": 3,
        }
        if section not in indexes:
            return
        self.current_main_section = section
        if section != "trainer" and hasattr(self, "trainer_panel"):
            self.trainer_panel.deactivate()
        elif section == "trainer" and hasattr(self, "trainer_panel"):
            self.trainer_panel.refresh_songs()
        self.main_stack.setCurrentIndex(indexes[section])
        if hasattr(self, "workspace_section_label"):
            self.workspace_section_label.setText(tr(f"navigation.{section}"))
        for name, button in self.navigation_buttons.items():
            active = name == section
            button.setChecked(active)
            button.setProperty("role", "nav_active" if active else "nav")
            button.style().unpolish(button)
            button.style().polish(button)
        if section == "editor":
            current_row = self.song_list.currentRow()
            current_name = (
                self.bot.playlist[current_row][0]
                if 0 <= current_row < len(self.bot.playlist)
                else self.bot.song_name
            )
            if current_name:
                self.editor_selected_song.setText(
                    tr("navigation.editor_selected", name=current_name)
                )
                self.editor_open_btn.setEnabled(True)
            else:
                self.editor_selected_song.setText(
                    tr("navigation.editor_no_song")
                )
                self.editor_open_btn.setEnabled(False)

    def _retranslate_ui(self):
        for key, items in self._i18n_widgets.items():
            text = tr(key)
            for kind, widget in items:
                try:
                    if kind == 'text': widget.setText(text)
                    elif kind == 'tooltip': widget.setToolTip(text)
                    elif kind == 'placeholder': widget.setPlaceholderText(text)
                except Exception:
                    pass
        self.setWindowTitle("AstraKeys")
        self.apply_native_titlebar_theme()
        self.mode_combo.blockSignals(True)
        self.mode_combo.clear()
        self.mode_combo.addItems([tr('settings.mode1'), tr('settings.mode2')])
        self.mode_combo.setCurrentIndex(self.bot.mode - 1)
        self.mode_combo.blockSignals(False)
        if self.tabs.count() > 0:
            self.tabs.setTabText(0, tr('settings.tab_params'))
        if self.tabs.count() > 1:
            self.tabs.setTabText(1, tr('settings.tab_midi'))
        self.playlist_tabs.setTabText(0, tr('playlist.local_tab'))
        if self.playlist_tabs.count() > 1:
            self.playlist_tabs.setTabText(1, tr('playlist.shared_tab'))
        self._fill_shared_search_types()
        self.refresh_shared_catalog()
        self._refresh_midi_ports()
        self.trainer_panel.retranslate()
        self.composition_editor.retranslate()
        self.set_main_section(
            getattr(self, "current_main_section", "autoplayer")
        )
        if hasattr(self, 'overlay_window') and self.overlay_window:
            self.overlay_window.refresh_tooltips()
        self.refresh()

    def _autosave_draft(self):
        try:
            return bool(save_draft(self.song_input.toPlainText()))
        except Exception:
            logger.exception("Could not autosave the current editor draft")
            return False

    def _restore_draft_if_any(self):
        draft = load_draft()
        if not draft.strip(): return
        reply = QtWidgets.QMessageBox.question(
            self, tr('draft.title'), tr('draft.text'),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No)
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self.song_input.setPlainText(draft)
        else:
            save_draft("")

    def _change_lang(self, idx):
        code = self.lang_combo.itemData(idx)
        if not code: return
        tr_obj.set_lang(code)
        self.bot.save_app_settings()
        self._retranslate_ui()

    def _cycle_theme(self):
        """Advance through built-in palettes; keep the custom palette opt-in."""
        keys = BUILTIN_THEME_KEYS
        current = get_current_theme_key()
        next_key = (
            keys[(keys.index(current) + 1) % len(keys)]
            if current in keys
            else keys[0]
        )
        self._apply_theme(next_key)

    def _open_custom_theme(self):
        current_theme = get_theme()
        dlg = CustomThemeDialog(
            self,
            initial_colors=(
                current_theme["accent"],
                current_theme["bg"],
                current_theme["text"],
            ),
        )
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            accent, bg, text = dlg.get_colors()
            is_dark = QtGui.QColor(bg).lightness() < 128
            panel = QtGui.QColor(bg).lighter(115).name() if is_dark else QtGui.QColor(bg).darker(105).name()
            panel_alt = QtGui.QColor(bg).lighter(125).name() if is_dark else QtGui.QColor(bg).darker(110).name()
            inp = QtGui.QColor(bg).lighter(110).name() if is_dark else QtGui.QColor(bg).darker(103).name()
            border = QtGui.QColor(bg).lighter(150).name() if is_dark else QtGui.QColor(bg).darker(130).name()
            text_muted = QtGui.QColor(text).darker(140).name() if is_dark else QtGui.QColor(text).lighter(140).name()
            text_dim = QtGui.QColor(text).darker(180).name() if is_dark else QtGui.QColor(text).lighter(180).name()
            register_theme(_mk_theme(
                "custom", "theme_custom.title", is_dark,
                bg, panel_alt, panel, panel_alt, inp, text, text_muted, text_dim,
                accent, accent, accent, text if is_dark else bg, border))
            self._apply_theme("custom")

    def toggle_play(self):
        self.bot.transport_controller.toggle_play()
        self.refresh()

    def _on_freeze_toggled(self, checked):
        self.bot.freeze_note = bool(checked)
        self.bot._gui_update()

    @staticmethod
    def _timed_playback_event_index(song, source_offset):
        """Map a timed-note text offset to its parsed playback event index."""
        if not isinstance(song, str) or not song.startswith(TIMED_MARKER):
            return 0

        content = song[len(TIMED_MARKER):]
        relative_offset = max(0, int(source_offset) - len(TIMED_MARKER))
        selected = next(
            (
                match for match in MIXED_TOKEN_RE.finditer(content)
                if match.start() >= relative_offset
                and (match.group(4) or "").casefold() != "release"
            ),
            None,
        )
        if selected is None:
            return 0

        raw_key = selected.group(1).strip()
        ctrl = "~" in raw_key
        raw_key = raw_key.replace("~", "").strip()
        if raw_key.startswith("[") and raw_key.endswith("]"):
            raw_key = "".join(raw_key[1:-1].split())
        keys = "".join(char for char in raw_key if char in ROBLOX_KEYS)
        target_time = (
            round(
                float(selected.group(2))
                * (0.0001 if (selected.group(3) or "").casefold() == "g" else 0.001),
                4,
            )
            if selected.group(2) is not None else None
        )
        events = parse_timed_note_text(content) or []

        for event_index, event in enumerate(events):
            if event.get("action") != "press" or event.get("key") != keys:
                continue
            if bool(event.get("ctrl")) != ctrl:
                continue
            if target_time is None or abs(float(event["time"]) - target_time) <= 0.0001:
                return event_index

        # A malformed or unusual legacy timed stream should still seek to a
        # nearby event instead of silently restarting from the beginning.
        if target_time is not None:
            for event_index, event in enumerate(events):
                if float(event["time"]) >= target_time:
                    return event_index
        return 0

    def open_song_notes_editor(self):
        index = self.song_list.currentRow()
        if not 0 <= index < len(self.bot.playlist):
            index = self.bot.song_index
        if not 0 <= index < len(self.bot.playlist):
            return
        _name, content = self.bot.playlist[index]
        dialog = SongNotesEditorDialog(content, self, translate=tr)
        dialog.seek_requested.connect(
            lambda offset: self._seek_song_note(index, offset)
        )
        dialog.song_saved.connect(
            lambda updated, start_offset: self._save_edited_song(
                index, updated, start_offset
            )
        )
        dialog.exec()

    def _seek_song_note(self, index, offset):
        if not 0 <= index < len(self.bot.playlist):
            return
        if index != self.bot.song_index:
            self._on_song_selected(index)
        self.bot.playing = False
        if self.bot.is_playback:
            self.bot.stop_playback()
        self.bot.release_all()
        self.bot.note_index = max(0, min(int(offset), len(self.bot.song)))
        self.bot.playback_start_index = self._timed_playback_event_index(
            self.bot.song, offset
        )
        self.bot.progress = (
            int(self.bot.note_index * 100 / len(self.bot.song))
            if self.bot.song else 0
        )
        self.bot._reset_ctrl_state()
        self.bot._gui_update()
        self.refresh()

    def _save_edited_song(self, index, updated, start_offset=0):
        if not 0 <= index < len(self.bot.playlist):
            return

        name, old_content = self.bot.playlist[index]
        is_current = index == self.bot.song_index
        previous_playback_state = (
            self.bot.song,
            self.bot.note_index,
            self.bot.playback_start_index,
            self.bot.progress,
            self.bot.frozen_note_index,
        ) if is_current else None

        # Stop output before changing the current event stream. A failed disk
        # save must restore its logical cursor without resuming held keys.
        self.bot.playing = False
        if self.bot.is_playback:
            self.bot.stop_playback()
        self.bot.release_all()

        self.bot.playlist[index] = (name, updated)
        item = self.song_list.item(index)
        if item is not None:
            item.setData(QtCore.Qt.ItemDataRole.UserRole, updated)
        if is_current:
            self.bot.song = updated
            self.bot.note_index = max(0, min(int(start_offset), len(updated)))
            self.bot.playback_start_index = self._timed_playback_event_index(
                updated, start_offset
            )
            self.bot.progress = (
                int(self.bot.note_index * 100 / len(updated)) if updated else 0
            )
            self.bot.frozen_note_index = self.bot.note_index
            self.bot._reset_ctrl_state()

        try:
            saved = bool(self._save_playlist_silent())
        except Exception:
            logger.exception("Could not save edited playlist entry")
            saved = False

        if not saved:
            self.bot.playlist[index] = (name, old_content)
            if item is not None:
                item.setData(QtCore.Qt.ItemDataRole.UserRole, old_content)
            if is_current and previous_playback_state is not None:
                (
                    self.bot.song,
                    self.bot.note_index,
                    self.bot.playback_start_index,
                    self.bot.progress,
                    self.bot.frozen_note_index,
                ) = previous_playback_state
                self.bot._reset_ctrl_state()
            QtWidgets.QMessageBox.warning(
                self, tr("ui.error"), tr("playlist.save_failed")
            )
            self.refresh()
            return False

        self._song_display_cache = None
        self._song_display_last_pos = -1
        self.refresh()
        if hasattr(self, "trainer_panel"):
            self.trainer_panel.refresh_songs()
        self.status_label.setText(tr("player.notes_saved"))
        return True

    def toggle_recording(self):
        if self.bot.is_recording:
            name, ok = QtWidgets.QInputDialog.getText(
                self, tr('recording.name_title'), tr('recording.name_label'),
                text=self.bot.recording_song_name)
            if ok:
                self.bot.stop_recording(custom_name=name.strip() if name.strip() else None)
            else:
                self.bot.stop_recording()
        else:
            self.bot.start_recording()

    def load_and_play(self):
        RecordingsManagerDialog(self.bot, self).exec()

    def toggle_overlay(self):
        if self.overlay_window.isVisible():
            self.overlay_window.hide_with_fade()
            return

        # Предзаполняем данные оверлея ПЕРЕД показом,
        # чтобы окошко не было пустым, даже если песня ещё не играет.
        song = self.bot.song or ""
        if song and not song.startswith(TIMED_MARKER):
            self.overlay_window.update_notes(song, self.bot.note_index)

        self.overlay_window.update_metadata(
            self.bot.song_name,
            self.bot.progress,
            self.bot.playing,
            self.bot.is_playback,
        )

        self.overlay_window.show_with_fade()

    def open_history(self):
        PlayHistoryDialog(self.bot, self).exec()

    def open_hotkeys(self):
        HotkeySettingsDialog(self.bot, self).exec()

    def open_converter(self):
        dialog = ConverterDialog(self)
        dialog.add_to_player.connect(self._add_converted_song)
        dialog.exec()

    def _export_composition_to_midi(self, notes, bpm, filename):
        """Write a visual composition as a standard beat-based MIDI file."""
        if not HAS_MIDI:
            QtWidgets.QMessageBox.warning(
                self,
                tr("ui.error"),
                tr("composer.midi_unavailable"),
            )
            return False
        try:
            midi_notes = composition_to_midi_notes(notes)
            if not midi_notes:
                self.composition_editor.status_label.setText(
                    tr("composer.empty")
                )
                return False
            write_midi_file(filename, midi_notes, bpm=float(bpm))
            if not os.path.isfile(filename) or os.path.getsize(filename) <= 0:
                raise OSError("MIDI export produced an empty file")
        except Exception as exc:
            logger.exception("Could not export composition MIDI: %s", exc)
            QtWidgets.QMessageBox.warning(
                self,
                tr("ui.error"),
                tr("composer.midi_export_failed", error=str(exc)),
            )
            return False

        self.composition_editor.status_label.setText(
            tr("composer.midi_saved", filename=os.path.basename(filename))
        )
        return True

    def _add_converted_song(self, content, suggested_name):
        sanitized = self.bot.sanitize_song(content)
        if not sanitized.strip():
            QtWidgets.QMessageBox.warning(
                self, tr('ui.error'), tr('recording.empty')
            )
            return

        base_name = (suggested_name or "MIDI").strip() or "MIDI"
        existing = {name.casefold() for name, _song in self.bot.playlist}
        name = base_name
        suffix = 2
        while name.casefold() in existing:
            name = f"{base_name} ({suffix})"
            suffix += 1

        self.bot.playlist.append((name, sanitized))
        self.bot.song_index = len(self.bot.playlist) - 1
        self.bot.song_name = name
        self.bot.song = sanitized
        self.bot.note_index = 0
        self.bot.frozen_note_index = 0
        self.bot.progress = 0
        self.bot._reset_ctrl_state()
        self.bot._apply_song_profile()
        self._song_display_cache = None
        self._song_display_last_pos = -1
        self.refresh_list()
        self.trainer_panel.refresh_songs()
        self._save_playlist_silent()
        self.song_input.clear()
        self.refresh()
        self.status_label.setText(tr('converter.added', name=name))

    def _apply_profile_to_ui(self):
        try:
            self.mode_combo.blockSignals(True); self.mode_combo.setCurrentIndex(self.bot.mode - 1); self.mode_combo.blockSignals(False)
            self.bpm_spin.blockSignals(True); self.bpm_spin.setValue(self.bot.bpm); self.bpm_spin.blockSignals(False)
            self._refresh_bpm_label(self.bot.bpm)
            self.speed_slider.blockSignals(True); self.speed_slider.setValue(int(self.bot.speed * 100)); self.speed_slider.blockSignals(False)
            self.speed_lbl.setText(f"{self.bot.speed:.2f}×")
            self._update_pedal_bpm_visibility()
            self._update_mode_ui()
        except Exception:
            pass

    def next_mode(self):
        self.bot.mode = 2 if self.bot.mode == 1 else 1
        self.mode_combo.setCurrentIndex(self.bot.mode - 1)
        self.bot.save_app_settings()
        self._update_mode_ui()
        self.refresh()

    def mode_changed(self, i):
        self.bot.mode = i + 1
        self.bot.save_app_settings()
        self._update_mode_ui()

    def _on_game_mistakes_toggled(self, checked):
        self.bot.game_mistakes_enabled = bool(checked)
        self.bot.save_app_settings()
        self._update_game_mistakes_ui()

    def _on_game_mistake_percent_changed(self, value):
        self.bot.game_mistake_percent = max(0, min(100, int(value)))
        self.mistake_percent_lbl.setText(f"{self.bot.game_mistake_percent}%")
        self._debounce_save_settings()

    def _update_game_mistakes_ui(self):
        enabled = bool(self.bot.game_mistakes_enabled)
        self.mistake_slider.setEnabled(enabled)
        self.mistake_percent_lbl.setEnabled(enabled)

    def min_delay_changed(self, v):
        self.bot.min_note_delay = v; self.min_lbl.setText(str(v))
        if v > self.bot.max_note_delay:
            self.bot.max_note_delay = v
            self.max_slider.setValue(v); self.max_lbl.setText(str(v))

    def max_delay_changed(self, v):
        self.bot.max_note_delay = v; self.max_lbl.setText(str(v))
        if v < self.bot.min_note_delay:
            self.bot.min_note_delay = v
            self.min_slider.setValue(v); self.min_lbl.setText(str(v))

    def _on_speed_changed(self, v):
        self.bot.speed = v / 100.0
        self.speed_lbl.setText(f"{self.bot.speed:.2f}×")
        self._debounce_save_settings()

    def _on_play_with_pedal_toggled(self, checked):
        self.bot.auto_play_no_pedal = not bool(checked)
        self._update_pedal_bpm_visibility()
        self.bot.save_app_settings()
        self.refresh()

    def _update_pedal_bpm_visibility(self):
        widget = getattr(self, "bpm_controls_widget", None)
        if widget is not None:
            play_with_pedal = not bool(
                getattr(self.bot, "auto_play_no_pedal", True)
            )
            widget.setVisible(
                should_show_bpm_controls(play_with_pedal)
            )

    def _refresh_bpm_label(self, v):
        if v > 0:
            self.bpm_lbl.setText(
                f"≈ {60.0 / v:.3f}{tr('settings.bpm_interval')}"
            )
        else: self.bpm_lbl.setText("")

    def _on_bpm_changed(self, v):
        self.bot.bpm = int(v); self._refresh_bpm_label(int(v)); self._debounce_save_settings()

    def _on_audio_toggle(self, checked):
        e = bool(checked)
        if e and (not HAS_AUDIO or not self.bot.audio_player):
            QtWidgets.QMessageBox.warning(self, tr('audio.warn_title'), tr('audio.warn_text'))
            self.audio_enable_check.setChecked(False)
            return
        self.bot.set_audio_enabled(e); self.bot.save_app_settings()

    def _on_auto_play_toggled(self, checked):
        self.bot.auto_play_no_pedal = bool(checked)
        self.bot.save_app_settings()
        self.refresh()

    def _on_auto_update_toggled(self, checked):
        self.bot.check_updates_on_start = bool(checked); self.bot.save_app_settings()

    def _auto_check_updates_if_enabled(self):
        if self.bot.check_updates_on_start and not self.bot.playing and not self.bot.is_playback:
            self.gui_update_client(automatic=True)

    def open_recordings_manager(self):
        RecordingsManagerDialog(self.bot, self).exec()

    def open_pedal_settings(self):
        PedalSettingsDialog(self.bot, self).exec()

    def import_songs_bulk(self):
        """Compatibility delegate to the playlist controller."""
        return self.playlist_controller.import_songs_bulk()

    def _update_bulk_import_progress(self, current, total, name):
        return self.playlist_controller._update_bulk_import_progress(
            current, total, name
        )

    def _bulk_import_thread_finished(self):
        return self.playlist_controller._bulk_import_thread_finished()

    def _finish_bulk_import(self, songs, errors):
        return self.playlist_controller._finish_bulk_import(songs, errors)

    def add_song(self):
        """Compatibility delegate to the dedicated playlist controller."""
        result = self.playlist_controller.add_song()
        self.trainer_panel.refresh_songs()
        return result

    def remove_song(self):
        """Compatibility delegate to the dedicated playlist controller."""
        result = self.playlist_controller.remove_song()
        self.trainer_panel.refresh_songs()
        return result

    def rename_song(self):
        """Compatibility delegate to the dedicated playlist controller."""
        result = self.playlist_controller.rename_song()
        self.trainer_panel.refresh_songs()
        return result
    def _save_playlist_silent(self):
        """Compatibility delegate to the dedicated playlist controller."""
        return self.playlist_controller._save_playlist_silent()
    def save_playlist(self):
        """Compatibility delegate to the dedicated playlist controller."""
        return self.playlist_controller.save_playlist()
    def _load_bundled_catalog(self):
        return self.shared_catalog_controller._load_bundled_catalog()

    def _combine_shared_catalogs(self):
        return self.shared_catalog_controller._combine_shared_catalogs()

    def _on_playlist_tab_changed(self, index):
        return self.shared_catalog_controller._on_playlist_tab_changed(index)

    def refresh_online_shared_catalog(self):
        return self.shared_catalog_controller.refresh_online_shared_catalog()

    def _on_online_catalog_loaded(self, songs, error):
        return self.shared_catalog_controller._on_online_catalog_loaded(songs, error)

    def refresh_shared_catalog(self):
        return self.shared_catalog_controller.refresh_shared_catalog()

    def open_shared_catalog(self):
        return self.shared_catalog_controller.open_shared_catalog()

    def _add_song_to_local(self, raw_name, raw_content):
        return self.shared_catalog_controller._add_song_to_local(raw_name, raw_content)

    def publish_selected_song(self):
        return self.shared_catalog_controller.publish_selected_song()

    def add_shared_selected_to_local(self):
        return self.shared_catalog_controller.add_shared_selected_to_local()

    def import_shared_song_from_clipboard(self):
        return self.shared_catalog_controller.import_shared_song_from_clipboard()

    def load_playlist(self):
        try:
            data = self.playlist_store.load()
            if data is not None:
                self.bot.playlist = [
                    (str(d.get('name') or 'Song').strip() or 'Song',
                        self.bot.sanitize_song(d.get('content') or d.get('song', '')))
                    for d in data
                ]
            self._load_bundled_catalog()
            self.bot.song_index = 0
            if self.bot.playlist:
                self.bot.song_name, self.bot.song = self.bot.playlist[0]
            else:
                self.bot.song_name = ""; self.bot.song = ""
            if (
                any(content.strip() for _name, content in self.bot.playlist)
                and not os.path.exists(PLAYLIST_FILE)
            ):
                self._save_playlist_silent()
            self.refresh_list()
        except Exception as e:
            logger.error(f"Load playlist error: {e}")

    def load_playlist_dialog(self):
        self.load_playlist(); self.refresh_list()

    def _queue_local_playlist_filter(self, *_args):
        self._local_playlist_search_timer.start()

    def _apply_local_playlist_filter(self):
        """Compatibility delegate to the dedicated playlist controller."""
        return self.playlist_controller._apply_local_playlist_filter()
    def refresh_list(self):
        """Compatibility delegate to the dedicated playlist controller."""
        return self.playlist_controller.refresh_list()
    def _on_song_selected(self, row):
        """Compatibility delegate to the dedicated playlist controller."""
        return self.playlist_controller._on_song_selected(row)
    def handle_rows_moved(self, *args):
        """Compatibility delegate to the dedicated playlist controller."""
        return self.playlist_controller.handle_rows_moved(*args)
    def _rebuild_playlist_from_list(self):
        """Compatibility delegate to the dedicated playlist controller."""
        return self.playlist_controller._rebuild_playlist_from_list()
    def show_status_message(self, message):
        """Show a short-lived status message without touching widgets off-thread."""
        if not message:
            self._status_override = None
            self._status_clear_timer.stop()
            self.refresh()
            return

        self._status_override = str(message)
        self.status_label.setText(self._status_override)
        self._status_clear_timer.start(6000)

    def _clear_status_override(self):
        self._status_override = None
        self.refresh()

    def refresh(self):
        song_is_timed = bool(self.bot.song) and self.bot.song.startswith(TIMED_MARKER)
        if self.bot.is_recording: st = tr('status.recording')
        elif self.bot.is_playback and self.bot._preview_active: st = tr('status.preview')
        elif self.bot.is_playback: st = tr('status.playback')
        elif self.bot.playing: st = tr('status.playing')
        else: st = tr('status.idle')
        if self.bot.playback_paused: st += " ⏸"
        if self.bot.freeze_note: st += " · " + tr("player.frozen")
        self.status_label.setText(self._status_override or st)
        self.metadata_lbl.setText(
            build_status_metadata(
                mode=self.mode_combo.currentText(),
                transpose=self.bot.current_transpose,
                speed=self.bot.speed,
                auto_mode=tr(
                    "status.auto_mode"
                    if self.bot.auto_play_no_pedal
                    else "status.pedal_mode"
                ),
                compact=BUILD_FLAVOR == "lite",
            )
        )
        self.hint.setText(self._build_help_text())
        try:
            if song_is_timed:
                content = self.bot.song[len(TIMED_MARKER):]
                total = len(MIXED_TOKEN_RE.findall(content))
                self.pos_lbl.setText(tr("player.timed_position", total=total))
            else:
                self.pos_lbl.setText(f"{self.bot.note_index}/{len(self.bot.song)}")
        except Exception:
            self.pos_lbl.setText("0/0")
        if self.bot.freeze_note and (
            self.bot.playing or (song_is_timed and self.bot.is_playback)
        ):
            self.play_btn.setText(tr("player.frozen"))
            self.play_btn.setToolTip(tr("player.freeze_tooltip"))
        elif song_is_timed and self.bot.is_playback:
            if self.bot.playback_paused:
                self.play_btn.setText("▶ " + tr('player.btn_resume_playback'))
                self.play_btn.setToolTip(tr('player.pause_tooltip'))
            else:
                self.play_btn.setText("⏸ " + tr('player.btn_pause_playback'))
                self.play_btn.setToolTip(tr('player.pause_tooltip'))
        elif self.bot.playing:
            self.play_btn.setText("⏸ " + tr('player.btn_pause'))
            self.play_btn.setToolTip(tr('player.pause_tooltip'))
        else:
            self.play_btn.setText("▶ " + tr('player.btn_play'))
            self.play_btn.setToolTip(tr('player.start_tooltip'))
        if self.bot.is_recording:
            self.rec_btn.setText("■ " + tr('player.btn_stop_rec'))
            self.trainer_record_btn.setText("■ " + tr('player.btn_stop_rec'))
        else:
            self.rec_btn.setText("● " + tr('player.btn_record'))
            self.trainer_record_btn.setText(tr('trainer.record'))
        if self.bot.playback_paused:
            self.pause_btn.setText("▶ " + tr('player.btn_resume_playback'))
        else:
            self.pause_btn.setText("⏸ " + tr('player.btn_pause_playback'))
        self.freeze_btn.blockSignals(True)
        self.freeze_btn.setChecked(bool(self.bot.freeze_note))
        self.freeze_btn.setText(
            "❄ " + (
                tr("player.frozen").replace("❄️ ", "")
                if self.bot.freeze_note else tr("player.freeze_label")
            )
        )
        self.playback_btn.setText("🎵 " + tr("player.btn_playback"))
        self.stop_btn.setText("■ " + tr("player.btn_stop_playback"))
        self.freeze_btn.setToolTip(tr("player.freeze_tooltip"))
        self.freeze_btn.setStatusTip(tr("player.freeze_tooltip"))
        self.freeze_btn.setAccessibleName(tr("player.freeze_tooltip"))
        self.freeze_btn.blockSignals(False)
        if bool(self.bot.is_recording) != self._last_recording:
            self._set_record_indicator(self.bot.is_recording)
        if BUILD_FLAVOR == "lite":
            self.rec_btn.hide()
            self.playback_btn.hide()
            self.stop_btn.hide()
            self.pause_btn.hide()
        elif self.bot.is_playback:
            self.playback_btn.hide(); self.stop_btn.show(); self.pause_btn.show()
        else:
            self.playback_btn.show(); self.stop_btn.hide(); self.pause_btn.hide()
        self._update_song_display()
        if self.overlay_window and self.overlay_window.isVisible():
            self.overlay_window.update_metadata(self.bot.song_name, self.bot.progress,
                                                    self.bot.playing, self.bot.is_playback)
        if self.song_list.currentRow() != self.bot.song_index:
            self.song_list.blockSignals(True)
            self.song_list.setCurrentRow(self.bot.song_index)
            self.song_list.blockSignals(False)

    def _flash_status(self):
        """Compatibility no-op: routine status changes should not flash."""
        return None

    def _set_record_indicator(self, active):
        recording = bool(active)
        self.rec_btn.setChecked(recording)
        self.rec_btn.setProperty("recording", "true" if recording else "false")
        self.rec_btn.style().unpolish(self.rec_btn)
        self.rec_btn.style().polish(self.rec_btn)
        self._last_recording = recording

    def _start_record_pulse(self):
        """Compatibility wrapper for the non-animated recording indicator."""
        self._set_record_indicator(True)

    def _stop_record_pulse(self):
        """Compatibility wrapper for the non-animated recording indicator."""
        self._set_record_indicator(False)

    def on_state_changed(self):
        self.refresh()

    def _update_song_display(self):
        """Compatibility facade for the extracted note preview renderer."""
        return update_song_display(self, theme_provider=get_theme)

    def show_about(self):
        flavor_label = tr("update.full") if BUILD_FLAVOR == "full" else tr("update.lite")
        QtWidgets.QMessageBox.about(
            self,
            tr('app.about_title'),
            tr('app.about_text', version=CURRENT_VERSION, flavor=flavor_label),
        )

    def _refresh_midi_ports(self):
        ports = self.bot.list_midi_ports()
        self.midi_port_combo.clear()
        if not ports:
            self.midi_port_combo.addItem(tr('midi.no_ports')); return
        for p in ports: self.midi_port_combo.addItem(p)
        saved = self.bot.midi_port_name
        if saved and saved in ports:
            self.midi_port_combo.setCurrentText(saved)

    def _on_midi_toggle(self, checked):
        enabled = bool(checked)
        if enabled:
            if not HAS_MIDI_OUT:
                QtWidgets.QMessageBox.warning(self, tr('midi.error'), tr('midi.no_lib'))
                self.midi_enable_check.setChecked(False); return
            port_name = self.midi_port_combo.currentText().strip()
            if not port_name or port_name.startswith("("):
                QtWidgets.QMessageBox.warning(self, tr('midi.error'), tr('midi.select_port'))
                self.midi_enable_check.setChecked(False); return
            ok, err = self.bot.open_midi_port(port_name)
            if not ok:
                QtWidgets.QMessageBox.critical(self, tr('midi.error'), str(err))
                self.midi_enable_check.setChecked(False); return
            self.bot.midi_out_enabled = True
            self.midi_status_label.setText(tr('midi.connected', name=port_name))
        else:
            self.bot.midi_out_enabled = False
            self.bot.close_midi_port()
            self.midi_status_label.setText(tr('midi.no_ports'))
        self.bot.save_app_settings()

    def _midi_test(self):
        if not (self.bot.midi_out_enabled and self.bot.midi_port):
            return

        stop_event = self.bot.application_runtime.stop_event

        def go():
            try:
                for note in (60, 62, 64, 65, 67, 69, 71, 72):
                    if stop_event.is_set():
                        break
                    try:
                        self.bot._midi_note_on(note, velocity=90)
                        if stop_event.wait(0.15):
                            break
                    finally:
                        self.bot._midi_note_off(note)
                    if stop_event.wait(0.05):
                        break
            except Exception as exc:
                logger.error("MIDI test error: %s", exc)

        self.bot.application_runtime.start_task("midi-test", go)

    def show_message_box(self, title, text):
        QtCore.QTimer.singleShot(0, lambda: QtWidgets.QMessageBox.information(self, title, text))

    def save_window_state(self):
        try:
            normal_geometry = (
                self.normalGeometry()
                if self.isMaximized() or self.isFullScreen()
                else self.geometry()
            )
            state = {
                "geometry": {
                    "x": normal_geometry.x(),
                    "y": normal_geometry.y(),
                    "width": normal_geometry.width(),
                    "height": normal_geometry.height(),
                },
                "maximized": self.isMaximized(),
            }
            atomic_write_json(WINDOW_FILE, state)
            return True
        except Exception:
            logger.exception("Could not save main-window geometry")
            return False

    def load_window_state(self):
        self._restore_maximized = False
        try:
            if not os.path.exists(WINDOW_FILE):
                return
            with open(WINDOW_FILE, "r", encoding="utf-8") as f:
                state = json.load(f)
            if not isinstance(state, dict):
                return

            self._restore_maximized = bool(state.get("maximized", False))
            geometry = state.get("geometry", {})
            if not isinstance(geometry, dict):
                return
            keys = ("x", "y", "width", "height")
            if not all(key in geometry for key in keys):
                return
            x, y, width, height = (int(geometry[key]) for key in keys)
            if width <= 0 or height <= 0:
                return

            rect = QtCore.QRect(x, y, width, height)
            screens = QtWidgets.QApplication.screens()
            if any(screen.availableGeometry().intersects(rect) for screen in screens):
                self.setGeometry(rect)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            logger.exception("Could not restore main-window geometry")

    
    def _retry_close_after_runtime(self):
        self._close_retry_scheduled = False
        self.close()

    def closeEvent(self, event):
        try:
            self.bot._log_play_end()
            save_failures = []
            if not self.bot.stop_recording():
                save_failures.append(tr("shutdown.recording"))
            if not self.bot.save_app_settings():
                save_failures.append(tr("shutdown.settings"))
            if not self.bot.save_recordings_index():
                save_failures.append(tr("shutdown.recordings_index"))
            if not self._save_playlist_silent():
                save_failures.append(tr("shutdown.playlist"))
            if not self.save_window_state():
                save_failures.append(tr("shutdown.window_state"))
            if not self._autosave_draft():
                save_failures.append(tr("shutdown.draft"))
            try:
                if self.overlay_window.save_settings() is False:
                    save_failures.append(tr("shutdown.overlay"))
            except Exception:
                logger.exception("Could not save overlay settings")
                save_failures.append(tr("shutdown.overlay"))

            if save_failures:
                message = QtWidgets.QMessageBox(self)
                message.setIcon(QtWidgets.QMessageBox.Icon.Warning)
                message.setWindowTitle(tr("shutdown.save_failed_title"))
                message.setText(tr("shutdown.save_failed"))
                message.setInformativeText("\\n".join(save_failures))
                message.setStandardButtons(
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.Cancel
                )
                message.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Cancel)
                message.button(QtWidgets.QMessageBox.StandardButton.Yes).setText(
                    tr("shutdown.close_anyway")
                )
                message.button(QtWidgets.QMessageBox.StandardButton.Cancel).setText(
                    tr("shutdown.keep_open")
                )
                if message.exec() != QtWidgets.QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return

            # Only disable inputs and stop the runtime after the user has chosen
            # to close or all important user data has been saved successfully.
            self.bot.note_input_callback = None
            self.trainer_panel.deactivate()
            runtime = getattr(self.bot, "application_runtime", None)
            if runtime is not None:
                runtime.stop()
                workers_stopped = all(
                    not worker.is_alive() for worker in runtime.workers.values()
                )
                shutdown_complete = bool(
                    getattr(runtime, "shutdown_complete", workers_stopped)
                )
            else:
                self.bot.stop_playback()
                shutdown_complete = self.bot.release_all() is not False
                workers_stopped = True

            if runtime is not None and not workers_stopped:
                logger.warning(
                    "Deferring window close until all background workers stop"
                )
                if not self._close_retry_scheduled:
                    self._close_retry_scheduled = True
                    QtCore.QTimer.singleShot(
                        250, self._retry_close_after_runtime
                    )
                event.ignore()
                return

            if not shutdown_complete:
                message = QtWidgets.QMessageBox(self)
                message.setIcon(QtWidgets.QMessageBox.Icon.Warning)
                message.setWindowTitle(tr("shutdown.release_failed_title"))
                message.setText(tr("shutdown.release_failed"))
                message.setStandardButtons(
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.Cancel
                )
                message.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Cancel)
                message.button(QtWidgets.QMessageBox.StandardButton.Yes).setText(
                    tr("shutdown.close_anyway")
                )
                message.button(QtWidgets.QMessageBox.StandardButton.Cancel).setText(
                    tr("shutdown.keep_open")
                )
                if message.exec() != QtWidgets.QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return

            if runtime is None:
                try:
                    self.bot.close_midi_port()
                except Exception:
                    logger.exception("Could not close MIDI output")
                try:
                    if self.bot.audio_player:
                        self.bot.audio_player.close()
                except Exception:
                    logger.exception("Could not close audio output")
            try:
                self.overlay_window.close()
            except Exception:
                logger.exception("Could not close overlay window")
        except Exception:
            logger.exception("Could not complete the application shutdown sequence")
            event.ignore()
            return
        event.accept()


# ═══════════════════════════════════════════════════════════════════
#                            MAIN
# ═══════════════════════════════════════════════════════════════════



def _run_packaged_self_test(
    report_path=None, *, include_gui=False, screenshot_dir=None
):
    """Validate packaged capabilities and, optionally, exercise the real GUI."""
    keyboard_backend = PynputKeyboardBackend()
    checks = {
        "frozen_runtime": IS_PACKAGED_EXECUTABLE,
        "self_update_platform_gate": (
            IS_WINDOWS_UPDATE_SUPPORTED
            == bool(sys.platform == "win32" and IS_PACKAGED_EXECUTABLE)
        ),
        "bundle_directory": bool(
            (getattr(sys, "_MEIPASS", None) and os.path.isdir(getattr(sys, "_MEIPASS", "")))
            or (IS_PACKAGED_EXECUTABLE and os.path.isfile(APP_EXECUTABLE_PATH))
        ),
        "pyqt6": QtWidgets is not None,
        "build_flavor_valid": BUILD_FLAVOR in UPDATE_FLAVORS,
        "executable_filename_matches_flavor": (
            os.path.basename(APP_EXECUTABLE_PATH).casefold()
            == expected_executable_filename(
                BUILD_FLAVOR,
                windows=(sys.platform == "win32"),
            ).casefold()
        ),
        "webengine_matches_edition": (
            HAS_WEBENGINE if BUILD_FLAVOR == "full" else not HAS_WEBENGINE
        ),
        "audio_stack": HAS_AUDIO,
        "native_audio_core": (
            not IS_PACKAGED_EXECUTABLE or native_audio_available()
        ),
        "midi_export": HAS_MIDI,
        "midi_output": HAS_MIDI_OUT,
        "keyboard_input": (
            keyboard_backend.controller_available
            and keyboard_backend.listener_available
        ),
        "modular_core": (
            callable(parse_timed_note_text)
            and callable(recording_events_to_midi_notes)
            and callable(synthesize_audio_block)
        ),
        "midi_converter": callable(convert_notes),
        # All published desktop packages now include the native playback core.
        # Source-tree self-tests remain compatible with the Python fallback.
        "native_playback_core": (
            not IS_PACKAGED_EXECUTABLE or native_library_available()
        ),
        "native_midi_core": (
            not IS_PACKAGED_EXECUTABLE
            or (native_midi_available() and native_smf_available())
        ),
    }
    if sys.platform == "win32":
        checks["windows_api"] = WINDOWS_BACKEND.available
    report = {
        "application": "AstraKeys",
        "version": CURRENT_VERSION,
        "flavor": BUILD_FLAVOR,
        "ok": all(checks.values()),
        "checks": checks,
        "capabilities": {
            "keyboard": keyboard_backend.permission_status().as_dict(),
            "window_backend": {
                "available": WINDOW_BACKEND.available,
                "platform": platform.system(),
            },
        },
    }

    if include_gui:
        gui_checks = {
            "main_window_constructed": False,
            "main_window_visible": False,
            "home_menu_visible": False,
            "home_cards_rendered": False,
            "workspace_sections_opened": False,
            "menu_return_verified": False,
            "theme_cycle_applies": False,
            "gui_event_loop": False,
        }
        if screenshot_dir:
            gui_checks["screenshots_captured"] = False
        screenshots = []
        app = gui = runtime = None
        gui_stage = "construct bot"
        gui_error = None

        def capture_gui_state(name):
            if not screenshot_dir:
                return
            os.makedirs(screenshot_dir, exist_ok=True)
            safe_name = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")
            image_name = f"{BUILD_FLAVOR}-{safe_name}.png"
            image_path = os.path.join(screenshot_dir, image_name)
            app.processEvents()
            pixmap = gui.grab()
            if pixmap.isNull() or pixmap.width() < 1 or pixmap.height() < 1:
                raise RuntimeError(f"Qt returned an empty screenshot for {name}")
            if not pixmap.save(image_path, "PNG"):
                raise OSError(f"Could not save GUI screenshot: {image_path}")
            if not os.path.isfile(image_path) or os.path.getsize(image_path) < 512:
                raise RuntimeError(f"GUI screenshot is missing or incomplete: {image_path}")
            screenshots.append(image_name)

        try:
            bot = RobloxPianoBot([])
            gui_stage = "create Qt application"
            app = QtWidgets.QApplication([sys.argv[0], "--self-test-gui"])
            app.setStyle("Fusion")
            app.setFont(QtGui.QFont("Segoe UI", 9))
            apply_theme(app)

            gui_stage = "construct main window"
            gui = BotGUI(bot)
            gui_checks["main_window_constructed"] = True

            gui_stage = "start application runtime"
            runtime = bot.application_runtime
            app.aboutToQuit.connect(runtime.stop)
            runtime.start()

            gui_stage = "show main window"
            gui.show()
            app.processEvents()
            gui_checks["main_window_visible"] = bool(
                gui.isVisible() and gui.windowHandle() is not None
            )
            if not gui_checks["main_window_visible"]:
                raise RuntimeError("The AstraKeys main window did not become visible")

            gui_stage = "verify home menu"
            gui_checks["home_menu_visible"] = (
                gui.root_view_stack.currentWidget() is gui.home_page
            )
            if not gui_checks["home_menu_visible"]:
                raise RuntimeError("The application did not open on the AstraKeys home menu")

            gui_stage = "verify home card rendering"
            for section, card in gui.home_cards.items():
                heading = card.findChild(QtWidgets.QLabel, "home_card_title")
                description = card.findChild(
                    QtWidgets.QLabel, "home_card_description"
                )
                if (
                    card.width() < 270
                    or card.height() < 126
                    or heading is None
                    or description is None
                    or not heading.text().strip()
                    or not description.text().strip()
                ):
                    raise RuntimeError(
                        f"The {section} home card is clipped or has missing text "
                        f"(size={card.width()}x{card.height()})"
                    )
            gui_checks["home_cards_rendered"] = True
            capture_gui_state("home")

            section_indexes = {
                "autoplayer": 0, "trainer": 1, "editor": 2, "converter": 3,
            }
            completed_sections = []
            successful_returns = 0
            for section, expected_index in section_indexes.items():
                gui_stage = f"open {section} section"
                card = gui.home_cards.get(section)
                if card is None:
                    raise RuntimeError(f"The home menu is missing the {section} card")
                card.click()
                app.processEvents()
                is_open = (
                    gui.root_view_stack.currentWidget() is gui.workspace_page
                    and gui.main_stack.currentIndex() == expected_index
                    and getattr(gui, "current_main_section", None) == section
                )
                if not is_open:
                    raise RuntimeError(f"The {section} card did not open its workspace")
                completed_sections.append(section)
                capture_gui_state(f"section-{section}")

                gui_stage = f"return from {section}"
                gui.back_to_menu_btn.click()
                app.processEvents()
                if gui.root_view_stack.currentWidget() is not gui.home_page:
                    raise RuntimeError(f"Returning from {section} did not restore the home menu")
                successful_returns += 1

            gui_checks["workspace_sections_opened"] = (
                completed_sections == list(section_indexes)
            )
            gui_checks["menu_return_verified"] = (
                successful_returns == len(section_indexes)
            )

            gui_stage = "select official theme"
            previous_theme_key = get_current_theme_key()
            expected_theme = next(
                key for key in BUILTIN_THEME_KEYS if key != previous_theme_key
            )
            try:
                gui.theme_menu_actions[expected_theme].trigger()
                app.processEvents()
                actual_theme = get_current_theme_key()
                if actual_theme != expected_theme:
                    raise RuntimeError(
                        f"Theme selection produced {actual_theme!r}; expected {expected_theme!r}"
                    )
                gui_checks["theme_cycle_applies"] = True
                capture_gui_state(f"theme-{actual_theme}")
            finally:
                # Restore the original palette so Full/Lite runs are deterministic.
                gui._apply_theme(previous_theme_key)
                app.processEvents()

            gui_stage = "run Qt event loop"
            QtCore.QTimer.singleShot(500, app.quit)
            exit_code = app.exec()
            gui_checks["gui_event_loop"] = exit_code == 0
        except Exception as exc:
            gui_error = {
                "stage": gui_stage,
                "type": type(exc).__name__,
                "message": str(exc),
            }
            logger.exception("Packaged GUI integration test failed at %s", gui_stage)
        finally:
            if runtime is not None:
                try:
                    runtime.stop()
                except Exception:
                    logger.exception("Could not stop runtime after GUI self-test")
            if gui is not None:
                try:
                    gui.close()
                except Exception:
                    logger.exception("Could not close GUI after GUI self-test")
            if app is not None:
                try:
                    app.quit()
                except Exception:
                    pass

        if screenshot_dir:
            gui_checks["screenshots_captured"] = len(screenshots) >= 6
        checks.update(gui_checks)
        report["gui_startup"] = all(gui_checks.values())
        report["gui_screenshots"] = screenshots
        if gui_error is not None:
            report["gui_error"] = gui_error
        report["ok"] = all(checks.values())

    if report_path:
        try:
            absolute_path = os.path.abspath(report_path)
            os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
            temporary_path = absolute_path + ".tmp"
            with open(temporary_path, "w", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            os.replace(temporary_path, absolute_path)
        except OSError as exc:
            logger.exception("Could not write packaged self-test report: %s", exc)
            return 1

    for check_name, passed in checks.items():
        if not passed:
            logger.error("Packaged self-test failed: %s", check_name)
    if report["ok"]:
        logger.info("Packaged self-test passed for AstraKeys v%s", CURRENT_VERSION)
        return 0
    return 1

def main(argv=None):
    """Run the desktop application or one of its packaged command modes."""
    

    arguments = list(sys.argv[1:] if argv is None else argv)
    update_ready_file = None
    if "--update-ready-file" in arguments:
        marker_index = arguments.index("--update-ready-file")
        if marker_index + 1 >= len(arguments):
            raise SystemExit("--update-ready-file requires a file path")
        update_ready_file = arguments[marker_index + 1]
        del arguments[marker_index:marker_index + 2]

    if "--version" in arguments:
        if sys.stdout is not None:
            sys.stdout.write(f"AstraKeys v{CURRENT_VERSION}\n")
        return 0

    _initialize_application_environment()

    if "--self-test" in arguments or "--self-test-gui" in arguments:
        report_path = None
        if "--self-test-report" in arguments:
            report_index = arguments.index("--self-test-report")
            if report_index + 1 >= len(arguments):
                raise SystemExit("--self-test-report requires a file path")
            report_path = arguments[report_index + 1]
        screenshot_dir = None
        if "--self-test-screenshot-dir" in arguments:
            screenshot_index = arguments.index("--self-test-screenshot-dir")
            if screenshot_index + 1 >= len(arguments):
                raise SystemExit("--self-test-screenshot-dir requires a directory path")
            screenshot_dir = arguments[screenshot_index + 1]
        return _run_packaged_self_test(
            report_path,
            include_gui="--self-test-gui" in arguments,
            screenshot_dir=screenshot_dir,
        )

    # Пустой плейлист по умолчанию — никаких демок, Play на пустой песне ничего не делает.
    default_playlist = []
    startup_stage = "load user preferences"
    runtime = None
    instance_guard = None

    if IS_PACKAGED_EXECUTABLE and os.name == "nt":
        try:
            instance_guard = WindowsSingleInstanceGuard()
        except OSError:
            logger.exception("Could not acquire the AstraKeys single-instance mutex")
            return 1
        if not instance_guard.acquired:
            logger.warning("Another AstraKeys instance is already running")
            return 0

    try:
        try:
            saved_preferences = get_settings_store(SETTINGS_FILE).load()
            restore_theme_preferences(saved_preferences)
        except Exception:
            logger.exception("Could not load the saved application theme")

        startup_stage = "construct bot"
        logger.info("Startup stage: %s", startup_stage)
        bot = RobloxPianoBot(default_playlist)

        startup_stage = "create Qt application"
        logger.info("Startup stage: %s", startup_stage)
        qt_arguments = [sys.argv[0], *arguments]
        app = QtWidgets.QApplication(qt_arguments)

        startup_stage = "apply Qt application theme"
        logger.info("Startup stage: %s", startup_stage)
        app.setStyle("Fusion")
        app.setFont(QtGui.QFont("Segoe UI", 9))
        apply_theme(app)

        startup_stage = "construct main window"
        logger.info("Startup stage: %s", startup_stage)
        gui = BotGUI(bot)

        startup_stage = "connect application shutdown"
        runtime = bot.application_runtime
        app.aboutToQuit.connect(runtime.stop)

        startup_stage = "start application runtime"
        logger.info("Startup stage: %s", startup_stage)
        runtime.start()

        startup_stage = "show main window"
        logger.info("Startup stage: %s", startup_stage)
        gui.show()
        app.processEvents()
        if not gui.isVisible():
            raise RuntimeError("The main window did not become visible")

        if update_ready_file:
            write_update_ready_marker(update_ready_file)
            logger.info("Self-update GUI-ready marker created")

        logger.info("Application started")
        return app.exec()
    except Exception:
        if runtime is not None:
            try:
                runtime.stop()
            except Exception:
                logger.exception("Could not stop runtime after startup failure")
        logger.exception("Application startup failed during stage: %s", startup_stage)
        return 1
    finally:
        if instance_guard is not None:
            instance_guard.close()


if __name__ == "__main__":
    raise SystemExit(main())


use slint::{ComponentHandle, SharedString, VecModel};
use std::cell::{Cell, RefCell};
use std::collections::BTreeSet;
use std::rc::Rc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, TryRecvError};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use astrakeys_native_spike::audio_output::{
    run_audio_schedule, AudioPlaybackResult, NativeAudioOutput,
};
use astrakeys_native_spike::global_keyboard::{
    start_global_keyboard_listener, GlobalKeyboardAction, GlobalKeyboardInput,
    GlobalKeyboardMessage,
};
use astrakeys_native_spike::keyboard_output::NativeKeyboardOutput;
use astrakeys_native_spike::midi_export::export_song_to_midi_bytes;
use astrakeys_native_spike::midi_import::{
    import_midi_file_with_conversion_options, MidiConversionOptions, MidiImportOptions,
    MidiRangeMode, MidiTimingMode,
};
use astrakeys_native_spike::midi_converter_settings::{
    load_or_import_midi_converter_settings, save_midi_converter_settings, MidiConverterSettings,
};
use astrakeys_native_spike::playback::{
    build_song_audio_schedule, build_song_pedal_schedule, build_song_playback_schedule,
    run_pedal_schedule, run_timed_schedule, PedalInputBuffer, PlaybackRunResult,
};
use astrakeys_native_spike::playlist::{
    default_playlist_paths, load_or_import_preview_playlist, save_playlist, SongRecord,
};
use astrakeys_native_spike::settings::{
    is_valid_pedal_key, load_or_import_pedal_keys, normalize_pedal_keys, save_pedal_keys,
    DEFAULT_PEDAL_KEYS,
};
use astrakeys_native_spike::trainer_settings::{
    load_or_import_trainer_settings, save_trainer_settings, TrainerSettings,
};
use astrakeys_native_spike::trainer::{
    extract_practice_notes, HoldDurationResult, ModifierMask, PracticeResult,
    TrainerInputModifiers, TrainerMistakeKind, TrainerSession,
};
use astrakeys_native_spike::notation::{
    get_keyboard_parts, is_valid_key, sanitize_note_text, TIMED_MARKER,
};
slint::include_modules!();

fn post_playback_progress(weak: slint::Weak<MainWindow>, message: String) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status(message.into());
        }
    });
}

fn post_playback_finished(weak: slint::Weak<MainWindow>, message: String) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_playback_active(false);
            ui.set_status(message.into());
        }
    });
}

fn post_audio_finished(weak: slint::Weak<MainWindow>, message: String) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_audio_playback_active(false);
            ui.set_playback_active(false);
            ui.set_status(message.into());
        }
    });
}

fn adjust_playback_bpm(current: i32, delta: i32) -> i32 {
    current.saturating_add(delta).clamp(40, 300)
}

fn safe_export_stem(name: &str) -> String {
    let mut stem: String = name
        .chars()
        .filter_map(|character| {
            if character.is_control() {
                None
            } else if matches!(character, '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*') {
                Some('_')
            } else {
                Some(character)
            }
        })
        .collect();
    stem = stem.trim().trim_matches('.').chars().take(72).collect();
    if stem.is_empty() || stem == "." || stem == ".." {
        "Untitled".to_owned()
    } else {
        stem
    }
}

fn export_song_file(
    song: &SongRecord,
    bpm: i32,
    preview_playlist_path: &std::path::Path,
) -> Result<std::path::PathBuf, String> {
    let bytes = export_song_to_midi_bytes(&song.content, bpm)
        .map_err(|error| error.to_string())?;
    let data_root = preview_playlist_path
        .parent()
        .ok_or_else(|| "The preview playlist has no parent directory.".to_owned())?;
    let export_dir = data_root.join("exports");
    std::fs::create_dir_all(&export_dir)
        .map_err(|error| format!("Could not create MIDI export folder: {error}"))?;

    let stem = format!("AstraKeys-{}", safe_export_stem(&song.name));
    let mut destination = export_dir.join(format!("{stem}.mid"));
    let mut suffix = 2_u32;
    while destination.exists() {
        destination = export_dir.join(format!("{stem}-{suffix}.mid"));
        suffix = suffix.saturating_add(1);
        if suffix == u32::MAX {
            return Err("Could not allocate a unique MIDI export filename.".to_owned());
        }
    }

    let nonce = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|error| format!("System clock error: {error}"))?
        .as_nanos();
    let temporary = export_dir.join(format!(".{stem}-{}-{nonce}.tmp", std::process::id()));
    if let Err(error) = std::fs::write(&temporary, &bytes) {
        let _ = std::fs::remove_file(&temporary);
        return Err(format!("Could not write temporary MIDI export: {error}"));
    }
    if let Err(error) = std::fs::rename(&temporary, &destination) {
        let _ = std::fs::remove_file(&temporary);
        return Err(format!("Could not finalize MIDI export: {error}"));
    }
    Ok(destination)
}

struct AppState {
    songs: Vec<SongRecord>,
    preview_path: std::path::PathBuf,
    writes_enabled: bool,
}

impl AppState {
    fn save(&self) -> Result<(), String> {
        if !self.writes_enabled {
            return Err(
                "Saving is disabled because the source playlist could not be read safely."
                    .to_owned(),
            );
        }
        save_playlist(&self.preview_path, &self.songs)
    }

    fn add_song(&mut self) -> Result<usize, String> {
        if !self.writes_enabled {
            return Err("Saving is disabled to protect the existing playlist.".into());
        }

        let base = "New song";
        let mut name = base.to_owned();
        let mut suffix = 2;
        while self
            .songs
            .iter()
            .any(|song| song.name.eq_ignore_ascii_case(&name))
        {
            name = format!("{base} {suffix}");
            suffix += 1;
        }

        self.songs.push(SongRecord {
            name,
            content: String::new(),
        });
        let index = self.songs.len() - 1;

        if let Err(error) = self.save() {
            self.songs.pop();
            return Err(error);
        }
        Ok(index)
    }

    fn add_imported_song(&mut self, suggested_name: &str, content: String) -> Result<usize, String> {
        if !self.writes_enabled {
            return Err("Saving is disabled to protect the existing playlist.".into());
        }

        let clean_name: String = suggested_name
            .chars()
            .filter(|character| !character.is_control())
            .take(96)
            .collect();
        let base = if clean_name.trim().is_empty() {
            "Imported MIDI"
        } else {
            clean_name.trim()
        };
        let mut name = base.to_owned();
        let mut suffix = 2usize;
        while self
            .songs
            .iter()
            .any(|song| song.name.eq_ignore_ascii_case(&name))
        {
            name = format!("{base} {suffix}");
            suffix = suffix.saturating_add(1);
        }

        self.songs.push(SongRecord {
            name,
            content: sanitize_note_text(&content),
        });
        let index = self.songs.len() - 1;
        if let Err(error) = self.save() {
            self.songs.pop();
            return Err(error);
        }
        Ok(index)
    }

    fn update_song(
        &mut self,
        index: usize,
        name: String,
        content: String,
    ) -> Result<(), String> {
        if !self.writes_enabled {
            return Err("Saving is disabled to protect the existing playlist.".into());
        }
        let Some(song) = self.songs.get_mut(index) else {
            return Err("Select a song before saving.".into());
        };

        let previous = song.clone();
        let clean_name = name.trim();
        song.name = if clean_name.is_empty() {
            "Untitled".to_owned()
        } else {
            clean_name.to_owned()
        };
        // Normalize on the persistence boundary so manually-entered timed
        // notation receives the internal marker the Trainer and Player expect.
        song.content = sanitize_note_text(&content);

        if let Err(error) = self.save() {
            self.songs[index] = previous;
            return Err(error);
        }
        Ok(())
    }

    fn remove_song(&mut self, index: usize) -> Result<Option<usize>, String> {
        if !self.writes_enabled {
            return Err("Saving is disabled to protect the existing playlist.".into());
        }
        if index >= self.songs.len() {
            return Err("Select a song before removing it.".into());
        }

        let removed = self.songs.remove(index);
        if let Err(error) = self.save() {
            self.songs.insert(index, removed);
            return Err(error);
        }

        if self.songs.is_empty() {
            Ok(None)
        } else {
            Ok(Some(index.min(self.songs.len() - 1)))
        }
    }
}

fn song_draft_is_dirty(song: &SongRecord, title: &str, content: &str) -> bool {
    song.name != title || song.content != content
}

fn has_unsaved_edits(ui: &MainWindow, state: &AppState) -> bool {
    let index = ui.get_selected_song();
    let Some(song) = usize::try_from(index)
        .ok()
        .and_then(|index| state.songs.get(index))
    else {
        return false;
    };

    let title = ui.get_edit_title().to_string();
    let content = ui.get_edit_content().to_string();
    song_draft_is_dirty(song, &title, &content)
}

fn song_items(songs: &[SongRecord]) -> Vec<SongItem> {
    songs
        .iter()
        .map(|song| SongItem {
            title: SharedString::from(song.name.as_str()),
            detail: SharedString::from(format!("{} characters", song.content.chars().count())),
        })
        .collect()
}

fn refresh_playlist_ui(
    ui: &MainWindow,
    state: &AppState,
    selected: Option<usize>,
    status: &str,
) {
    let model = Rc::new(VecModel::from(song_items(&state.songs)));
    ui.set_songs(model.into());
    ui.set_song_count(format!("{} SONGS", state.songs.len()).into());
    ui.set_has_songs(!state.songs.is_empty());

    match selected.and_then(|index| state.songs.get(index).map(|song| (index, song))) {
        Some((index, song)) => {
            ui.set_selected_song(index as i32);
            ui.set_edit_title(song.name.clone().into());
            ui.set_edit_content(song.content.clone().into());
        }
        None => {
            ui.set_selected_song(-1);
            ui.set_edit_title("".into());
            ui.set_edit_content("".into());
        }
    }

    ui.set_content_count(format!("{} chars", ui.get_edit_content().chars().count()).into());
    ui.set_save_enabled(state.writes_enabled);
    ui.set_status(status.into());
}

fn trainer_feedback(session: &TrainerSession) -> &'static str {
    if session.is_paused() {
        return "Practice paused. Resume when ready.";
    }
    match session.last_result() {
        PracticeResult::Ready => "Ready — click the input area and play the notes.",
        PracticeResult::Ignored => "Waiting for input.",
        PracticeResult::Duplicate => "This key is already held for the current note.",
        PracticeResult::Wrong => "Wrong key or modifier. Try the current note again.",
        PracticeResult::Partial => "Part of the chord is correct. Continue the chord.",
        PracticeResult::Correct => "Correct. Continue to the next note.",
        PracticeResult::Completed => "Practice complete. Restart to try again.",
    }
}

fn trainer_mistake_feedback(kind: TrainerMistakeKind) -> &'static str {
    match kind {
        TrainerMistakeKind::WrongKey => "Wrong key. Try the current note again.",
        TrainerMistakeKind::WrongModifier => {
            "Wrong modifier. Use the required Ctrl, Shift or Alt combination."
        }
        TrainerMistakeKind::HoldTooShort => {
            "Key released too soon. Aim for at least 85% of the target duration."
        }
        TrainerMistakeKind::HoldTooLong => {
            "Key held too long. Release closer to the target duration."
        }
        TrainerMistakeKind::RhythmEarly => "Played too early. Follow the expected rhythm.",
        TrainerMistakeKind::RhythmLate => "Played too late. Follow the expected rhythm.",
    }
}

#[cfg(windows)]
#[link(name = "user32")]
unsafe extern "system" {
    #[link_name = "GetWindowLongW"]
    fn get_window_long_w(hwnd: isize, index: i32) -> i32;
    #[link_name = "SetWindowLongW"]
    fn set_window_long_w(hwnd: isize, index: i32, value: i32) -> i32;
    #[link_name = "SetWindowPos"]
    fn set_window_pos(
        hwnd: isize,
        insert_after: isize,
        x: i32,
        y: i32,
        width: i32,
        height: i32,
        flags: u32,
    ) -> i32;
}

#[cfg(windows)]
const TRAINER_OVERLAY_AVAILABLE: bool = true;
#[cfg(not(windows))]
const TRAINER_OVERLAY_AVAILABLE: bool = false;

/// Mark the Slint quick-view window as a topmost tool window that never
/// activates. This is intentionally Windows-only until equivalent behavior
/// can be guaranteed on macOS and X11/Wayland.
#[cfg(windows)]
fn configure_trainer_overlay_window(
    overlay: &TrainerOverlay,
    main_window: &MainWindow,
) -> bool {
    use slint::winit_030::{
        WinitWindowAccessor,
        winit::raw_window_handle::{HasWindowHandle, RawWindowHandle},
    };

    // Position the quick view on the same monitor as the main AstraKeys
    // window, rather than assuming that the primary display hosts the game.
    let mut main_monitor = None;
    let _ = main_window.window().with_winit_window(|native_window| {
        if let Some(monitor) = native_window.current_monitor() {
            let origin = monitor.position();
            let size = monitor.size();
            main_monitor = Some((origin.x, origin.y, size.width, size.height));
        }
    });

    let mut configured = false;
    let _ = overlay.window().with_winit_window(|native_window| {
        let Ok(handle) = native_window.window_handle() else {
            return;
        };
        let RawWindowHandle::Win32(handle) = handle.as_raw() else {
            return;
        };
        let hwnd = handle.hwnd.get();
        if hwnd == 0 {
            return;
        }

        if let Some((origin_x, origin_y, monitor_width, _monitor_height)) = main_monitor {
            let window_size = native_window.outer_size();
            let right_margin = 18_u32;
            let x_offset = monitor_width
                .saturating_sub(window_size.width)
                .saturating_sub(right_margin);
            let x = origin_x.saturating_add(i32::try_from(x_offset).unwrap_or(i32::MAX));
            let y = origin_y.saturating_add(18);
            native_window.set_outer_position(
                slint::winit_030::winit::dpi::PhysicalPosition::new(x, y),
            );
        }

        const GWL_EXSTYLE: i32 = -20;
        const WS_EX_TOOLWINDOW: i32 = 0x0000_0080;
        const WS_EX_NOACTIVATE: i32 = 0x0800_0000;
        const HWND_TOPMOST: isize = -1;
        const SWP_NOSIZE: u32 = 0x0001;
        const SWP_NOMOVE: u32 = 0x0002;
        const SWP_NOACTIVATE: u32 = 0x0010;
        const SWP_FRAMECHANGED: u32 = 0x0020;

        unsafe {
            let old_style = get_window_long_w(hwnd, GWL_EXSTYLE);
            let new_style = old_style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
            let _ = set_window_long_w(hwnd, GWL_EXSTYLE, new_style);
            let _ = set_window_pos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            );
            configured = get_window_long_w(hwnd, GWL_EXSTYLE) & WS_EX_NOACTIVATE != 0;
        }
    });
    configured
}

#[cfg(not(windows))]
fn configure_trainer_overlay_window(
    _overlay: &TrainerOverlay,
    _main_window: &MainWindow,
) -> bool {
    false
}

fn trainer_hint(session: &TrainerSession) -> String {
    let group = session.current_group();
    if group.keys.is_empty() {
        return "All notes completed.".to_owned();
    }

    let mut modifiers = Vec::new();
    if group.modifiers.contains(ModifierMask::CTRL) {
        modifiers.push("Ctrl");
    }
    if group.modifiers.contains(ModifierMask::SHIFT) {
        modifiers.push("Shift");
    }
    if group.modifiers.contains(ModifierMask::ALT) {
        modifiers.push("Alt");
    }
    let keys: String = group.keys.iter().collect();
    if modifiers.is_empty() {
        format!("Play: {keys}")
    } else {
        format!("Hold {} and play: {keys}", modifiers.join(" + "))
    }
}

const TRAINER_FEEDBACK_TEXT: i32 = 0;
const TRAINER_FEEDBACK_FLASH: i32 = 1;
const TRAINER_FEEDBACK_SILENT: i32 = 2;

fn format_pedal_keys(keys: &[char]) -> String {
    keys.iter().map(char::to_string).collect::<Vec<_>>().join(" ")
}

/// Parse a whitespace-separated one-character key list, such as "- = [ ]".
fn parse_pedal_keys_text(value: &str) -> Result<Vec<char>, String> {
    let mut keys = BTreeSet::new();
    for token in value.split_whitespace() {
        let mut chars = token.chars();
        let Some(key) = chars.next() else { continue };
        if chars.next().is_some() {
            return Err("Use one key per item, separated by spaces (example: - = [ ]).".into());
        }
        if !is_valid_pedal_key(key) {
            return Err(format!("Unsupported printable pedal key: {key:?}."));
        }
        keys.insert(key);
    }
    normalize_pedal_keys(&keys.into_iter().collect::<Vec<_>>())
}

/// Parse a one-based inclusive practice range. A blank end means "through the
/// final note". The returned start is zero-based for extract_practice_notes.
fn parse_trainer_range(start_text: &str, end_text: &str) -> Result<(i64, Option<i64>), String> {
    let start_note = start_text
        .trim()
        .parse::<i64>()
        .map_err(|_| "Start note must be a positive whole number.".to_owned())?;
    if start_note < 1 {
        return Err("Start note must be at least 1.".to_owned());
    }

    let start_index = start_note - 1;
    let end_text = end_text.trim();
    let count = if end_text.is_empty() {
        None
    } else {
        let end_note = end_text
            .parse::<i64>()
            .map_err(|_| "End note must be a positive whole number, or blank for the end.".to_owned())?;
        if end_note < start_note {
            return Err("End note must be greater than or equal to start note.".to_owned());
        }
        let count = end_note
            .checked_sub(start_note)
            .and_then(|difference| difference.checked_add(1))
            .ok_or_else(|| "The selected note range is too large.".to_owned())?;
        Some(count)
    };

    Ok((start_index, count))
}

fn trainer_range_label(start_index: i64, count: Option<i64>) -> String {
    let first = start_index.saturating_add(1);
    match count {
        Some(1) => format!("Note {first}"),
        Some(count) => format!("Notes {first}–{}", first.saturating_add(count.saturating_sub(1))),
        None if start_index == 0 => "All notes".to_owned(),
        None => format!("From note {first} onward"),
    }
}

fn apply_global_trainer_input(
    ui: &MainWindow,
    trainer_state: &Rc<RefCell<Option<TrainerSession>>>,
    state: &Rc<RefCell<AppState>>,
    pedal_input: &PedalInputBuffer,
    pedal_keys: &Rc<RefCell<Vec<char>>>,
    input: GlobalKeyboardInput,
    flash_timer: &slint::Timer,
) {
    if ui.get_active_section().as_str() == "player"
        && ui.get_playback_active()
        && ui.get_playback_with_pedal()
        && pedal_keys.borrow().contains(&input.key)
    {
        pedal_input.set_key_down(input.key, input.action == GlobalKeyboardAction::Press);
        return;
    }

    if !ui.get_trainer_global_input_enabled()
        || ui.get_active_section().as_str() != "trainer"
        || ui.get_trainer_paused()
        || ui.get_playback_active()
        || !is_valid_key(input.key)
    {
        return;
    }

    let song_name = usize::try_from(ui.get_selected_song())
        .ok()
        .and_then(|index| state.borrow().songs.get(index).map(|song| song.name.clone()))
        .unwrap_or_else(|| "Selected song".to_owned());

    match input.action {
        GlobalKeyboardAction::Press => {
            let mut modifiers = ModifierMask::default();
            if input.ctrl {
                modifiers = modifiers.with(ModifierMask::CTRL);
            }
            if input.shift {
                modifiers = modifiers.with(ModifierMask::SHIFT);
            }
            if input.alt {
                modifiers = modifiers.with(ModifierMask::ALT);
            }
            let (_, character_requires_shift) = get_keyboard_parts(input.key);
            if character_requires_shift {
                modifiers = modifiers.with(ModifierMask::SHIFT);
            }

            let (result, new_mistakes) = {
                let mut trainer = trainer_state.borrow_mut();
                let Some(session) = trainer.as_mut() else {
                    return;
                };
                let previous_mistakes = session.mistakes().len();
                let result = session.press(
                    input.key,
                    input.timestamp,
                    TrainerInputModifiers::Explicit(modifiers),
                );
                let new_mistakes = session.mistakes()[previous_mistakes..]
                    .iter()
                    .map(|mistake| mistake.kind)
                    .collect::<Vec<_>>();
                (result, new_mistakes)
            };
            if result == PracticeResult::Ignored {
                return;
            }
            if !new_mistakes.is_empty()
                && ui.get_trainer_feedback_mode() == TRAINER_FEEDBACK_FLASH
            {
                trigger_trainer_flash(ui, flash_timer);
            }
            let feedback = if result == PracticeResult::Duplicate {
                Some("Already counted — release the key before pressing it again.")
            } else {
                new_mistakes.last().copied().map(trainer_mistake_feedback)
            };
            let trainer = trainer_state.borrow();
            refresh_trainer_ui(ui, trainer.as_ref(), &song_name, feedback);
        }
        GlobalKeyboardAction::Release => {
            let (result, mistake_added) = {
                let mut trainer = trainer_state.borrow_mut();
                let Some(session) = trainer.as_mut() else {
                    return;
                };
                let previous_mistakes = session.mistakes().len();
                let result = session.release(input.key, input.timestamp);
                (result, session.mistakes().len() > previous_mistakes)
            };
            if result == HoldDurationResult::Ignored {
                return;
            }
            if mistake_added && ui.get_trainer_feedback_mode() == TRAINER_FEEDBACK_FLASH {
                trigger_trainer_flash(ui, flash_timer);
            }
            let feedback = match result {
                HoldDurationResult::WithinTolerance => {
                    Some("Hold duration is accurate (at least 85% of target).")
                }
                HoldDurationResult::TooShort => {
                    Some("Held too briefly. Aim for at least 85% of the target duration.")
                }
                HoldDurationResult::TooLong => {
                    Some("Held too long. Release closer to the target duration.")
                }
                HoldDurationResult::Released | HoldDurationResult::Ignored => None,
            };
            let trainer = trainer_state.borrow();
            refresh_trainer_ui(ui, trainer.as_ref(), &song_name, feedback);
        }
    }
}

fn parse_hex_rgb(value: &str) -> Option<(u8, u8, u8)> {
    let value = value.trim().strip_prefix('#').unwrap_or(value.trim());
    if value.len() != 6 || !value.is_ascii() {
        return None;
    }
    let encoded = u32::from_str_radix(value, 16).ok()?;
    Some((
        ((encoded >> 16) & 0xff) as u8,
        ((encoded >> 8) & 0xff) as u8,
        (encoded & 0xff) as u8,
    ))
}

fn trigger_trainer_flash(ui: &MainWindow, timer: &slint::Timer) {
    if ui.get_trainer_feedback_mode() != TRAINER_FEEDBACK_FLASH {
        return;
    }
    ui.set_trainer_flash_active(true);
    let weak = ui.as_weak();
    timer.start(
        slint::TimerMode::SingleShot,
        Duration::from_millis(180),
        move || {
            if let Some(ui) = weak.upgrade() {
                ui.set_trainer_flash_active(false);
            }
        },
    );
}

fn refresh_trainer_ui(
    ui: &MainWindow,
    session: Option<&TrainerSession>,
    song_name: &str,
    feedback_override: Option<&str>,
) {
    ui.set_trainer_song(song_name.into());
    let Some(session) = session else {
        ui.set_trainer_current_note("—".into());
        ui.set_trainer_next_notes("Choose a song in the Editor first.".into());
        ui.set_trainer_progress("0%".into());
        ui.set_trainer_accuracy("—".into());
        ui.set_trainer_rhythm("—".into());
        ui.set_trainer_duration("—".into());
        ui.set_trainer_correct("0".into());
        ui.set_trainer_wrong("0".into());
        ui.set_trainer_hint("No song selected.".into());
        ui.set_trainer_result_summary("No session yet.".into());
        ui.set_trainer_error_history("No mistakes recorded.".into());
        let feedback = feedback_override.unwrap_or("Choose a song with notes to begin.");
        ui.set_trainer_feedback(
            if ui.get_trainer_feedback_mode() == TRAINER_FEEDBACK_TEXT {
                feedback.into()
            } else {
                "".into()
            },
        );
        return;
    };

    let current = session
        .current()
        .map(|note| note.label())
        .unwrap_or_else(|| "✓".to_owned());
    let upcoming = session
        .upcoming()
        .iter()
        .skip(1)
        .take(5)
        .map(|note| note.label())
        .collect::<Vec<_>>()
        .join("   ·   ");

    ui.set_trainer_current_note(current.into());
    ui.set_trainer_next_notes(
        if upcoming.is_empty() {
            "End of sequence".to_owned()
        } else {
            upcoming
        }
        .into(),
    );
    ui.set_trainer_progress(format!("{}%", session.progress()).into());
    ui.set_trainer_accuracy(
        session
            .accuracy()
            .map(|value| format!("{value}%"))
            .unwrap_or_else(|| "—".to_owned())
            .into(),
    );
    ui.set_trainer_rhythm(
        session
            .timing_accuracy()
            .map(|value| format!("{value}%"))
            .unwrap_or_else(|| "—".to_owned())
            .into(),
    );
    ui.set_trainer_duration(
        session
            .duration_accuracy()
            .map(|value| format!("{value}%"))
            .unwrap_or_else(|| "—".to_owned())
            .into(),
    );
    ui.set_trainer_correct(session.correct().to_string().into());
    let wrong_count = if session.completed()
        || ui.get_trainer_feedback_mode() != TRAINER_FEEDBACK_SILENT
    {
        session.wrong().to_string()
    } else {
        "—".to_owned()
    };
    ui.set_trainer_wrong(wrong_count.into());
    ui.set_trainer_hint(
        if session.is_paused() {
            "Paused — resume when ready.".to_owned()
        } else {
            trainer_hint(session)
        }
        .into(),
    );

    let summary = session.summary();
    let percent = |value: Option<i32>| {
        value.map(|number| format!("{number}%")).unwrap_or_else(|| "—".to_owned())
    };
    let summary_text = if session.completed() {
        format!(
            "Complete · {}/{} notes · {} mistakes · accuracy {} · rhythm {} · hold {}",
            summary.completed_notes,
            summary.total_notes,
            summary.mistake_count,
            percent(summary.accuracy_percent),
            percent(summary.rhythm_accuracy_percent),
            percent(summary.hold_accuracy_percent),
        )
    } else {
        format!(
            "In progress · {}/{} notes",
            summary.completed_notes,
            summary.total_notes,
        )
    };
    ui.set_trainer_result_summary(summary_text.into());

    let history = if !session.completed() {
        "Detailed mistake history will appear when the session is complete.".to_owned()
    } else if session.mistakes().is_empty() {
        "No mistakes recorded.".to_owned()
    } else {
        session
            .mistakes()
            .iter()
            .map(|mistake| mistake.line())
            .collect::<Vec<_>>()
            .join("\n")
    };
    ui.set_trainer_error_history(history.into());

    let feedback = feedback_override.unwrap_or_else(|| trainer_feedback(session));
    ui.set_trainer_feedback(
        if ui.get_trainer_feedback_mode() == TRAINER_FEEDBACK_TEXT {
            feedback.into()
        } else {
            "".into()
        },
    );
}

fn read_midi_converter_settings(ui: &MainWindow) -> Result<MidiConverterSettings, String> {
    let parse_f64 = |value: String, label: &str| -> Result<f64, String> {
        value.trim().parse::<f64>()
            .map_err(|_| format!("{label} must be a valid number."))
    };
    let parse_u8 = |value: String, label: &str| -> Result<u8, String> {
        value.trim().parse::<u8>()
            .map_err(|_| format!("{label} must be an integer from 0 to 255."))
    };
    let parse_u16 = |value: String, label: &str| -> Result<u16, String> {
        value.trim().parse::<u16>()
            .map_err(|_| format!("{label} must be a non-negative integer."))
    };
    let range_mode = match ui.get_midi_import_range_mode().to_string().as_str() {
        "ctrl" => MidiRangeMode::Ctrl,
        "fold" => MidiRangeMode::Fold,
        "drop" => MidiRangeMode::Drop,
        _ => return Err("Unknown keyboard range mode.".to_owned()),
    };
    let timing_mode = match ui.get_midi_import_timing_mode().to_string().as_str() {
        "pedal_grid" => MidiTimingMode::PedalGrid,
        "exact" => MidiTimingMode::Exact,
        "grid" => MidiTimingMode::Grid,
        _ => return Err("Unknown timing mode.".to_owned()),
    };
    let conversion_options = MidiConversionOptions {
        bpm: parse_f64(ui.get_midi_import_bpm().to_string(), "BPM")?,
        subdivisions: parse_u8(ui.get_midi_import_subdivisions().to_string(), "Subdivisions")?,
        chord_window_ms: parse_f64(ui.get_midi_import_chord_window().to_string(), "Chord window")?,
        max_chord: parse_u8(ui.get_midi_import_max_chord().to_string(), "Maximum chord size")?,
        range_mode,
        wrap: parse_u16(ui.get_midi_import_wrap().to_string(), "Line wrapping")?,
        rests: ui.get_midi_import_rests(),
        timing_mode,
        min_velocity: parse_u8(ui.get_midi_import_min_velocity().to_string(), "Minimum velocity")?,
        min_duration_ms: parse_f64(ui.get_midi_import_min_duration().to_string(), "Minimum duration")?,
    };
    conversion_options.validate().map_err(|error| error.to_string())?;

    Ok(MidiConverterSettings {
        import_options: MidiImportOptions {
            include_drums: ui.get_midi_import_include_drums(),
            respect_sustain: ui.get_midi_import_respect_sustain(),
        },
        conversion_options,
    })
}

fn main() -> Result<(), slint::PlatformError> {
    let (production_path, preview_path) = default_playlist_paths();
    let preview_pedal_settings_path = preview_path
        .parent()
        .map(|parent| parent.join("pedal_settings.json"))
        .unwrap_or_else(|| "pedal_settings.json".into());
    let legacy_pedal_settings_path = production_path
        .parent()
        .map(|parent| parent.join("pedal_settings.json"))
        .unwrap_or_else(|| "pedal_settings.json".into());
    let initial_pedal_keys = load_or_import_pedal_keys(
        &preview_pedal_settings_path,
        &legacy_pedal_settings_path,
    );
    let preview_trainer_settings_path = preview_path
        .parent()
        .map(|parent| parent.join("trainer_settings.json"))
        .unwrap_or_else(|| "trainer_settings.json".into());
    let legacy_trainer_settings_path = production_path
        .parent()
        .map(|parent| parent.join("trainer_settings.json"))
        .unwrap_or_else(|| "trainer_settings.json".into());
    let initial_trainer_settings = load_or_import_trainer_settings(
        &preview_trainer_settings_path,
        &legacy_trainer_settings_path,
    );
    let preview_midi_converter_settings_path = preview_path
        .parent()
        .map(|parent| parent.join("converter_settings.json"))
        .unwrap_or_else(|| "converter_settings.json".into());
    let legacy_midi_converter_settings_path = production_path
        .parent()
        .map(|parent| parent.join("converter_settings.json"))
        .unwrap_or_else(|| "converter_settings.json".into());
    let initial_midi_converter_settings = load_or_import_midi_converter_settings(
        &preview_midi_converter_settings_path,
        &legacy_midi_converter_settings_path,
    );
    let (songs, writes_enabled, initial_status) =
        match load_or_import_preview_playlist(&production_path, &preview_path) {
            Ok(songs) => {
                let status = if production_path.is_file() && preview_path.is_file() {
                    "Local songs loaded. Native edits are stored separately from the production app."
                } else {
                    "Native preview playlist ready. Add a song or import your desktop playlist."
                };
                (songs, true, status.to_owned())
            }
            Err(error) => (
                Vec::new(),
                false,
                format!("Playlist was not changed: {error}"),
            ),
        };

    let state = Rc::new(RefCell::new(AppState {
        songs,
        preview_path,
        writes_enabled,
    }));
    let trainer_state = Rc::new(RefCell::new(None::<TrainerSession>));
    let trainer_settings = Rc::new(RefCell::new(initial_trainer_settings.clone()));
    let trainer_applied_range = Rc::new(RefCell::new(("1".to_owned(), String::new())));
    let trainer_started_at = Arc::new(Mutex::new(Instant::now()));
    let trainer_flash_timer = Rc::new(slint::Timer::default());
    let (global_keyboard_sender, global_keyboard_receiver) =
        mpsc::channel::<GlobalKeyboardMessage>();
    let global_keyboard_enabled = Arc::new(AtomicBool::new(false));
    let pedal_input = Arc::new(PedalInputBuffer::default());
    let pedal_keys = Rc::new(RefCell::new(initial_pedal_keys));
    let global_listener_started = Rc::new(Cell::new(false));
    let global_keyboard_receiver = Rc::new(RefCell::new(global_keyboard_receiver));
    let global_keyboard_timer = Rc::new(slint::Timer::default());
    let playback_cancel = Arc::new(AtomicBool::new(false));
    let audio_cancel = Arc::new(AtomicBool::new(false));
    let playback_bpm = Rc::new(Cell::new(120));
    // Apply the non-activating creation hint only to the floating Trainer
    // window. The main AstraKeys window keeps its normal focus behavior.
    slint::BackendSelector::new()
        .with_winit_window_attributes_hook(|attributes| {
            if attributes.title == "AstraKeys Trainer" {
                attributes.with_active(false)
            } else {
                attributes
            }
        })
        .select()?;

    let ui = MainWindow::new()?;
    let trainer_overlay = Rc::new(TrainerOverlay::new()?);
    trainer_overlay.window().hide();
    let trainer_overlay_timer = slint::Timer::default();
    let trainer_overlay_visible = Rc::new(Cell::new(false));
    let trainer_overlay_native_configured = Rc::new(Cell::new(false));
    ui.set_playback_bpm_label("120 BPM".into());
    ui.set_playback_pedal_keys_text(format_pedal_keys(&pedal_keys.borrow()).into());
    ui.set_midi_import_include_drums(initial_midi_converter_settings.import_options.include_drums);
    ui.set_midi_import_respect_sustain(initial_midi_converter_settings.import_options.respect_sustain);
    let converter_options = initial_midi_converter_settings.conversion_options;
    ui.set_midi_import_bpm(converter_options.bpm.to_string().into());
    ui.set_midi_import_subdivisions(converter_options.subdivisions.to_string().into());
    ui.set_midi_import_chord_window(converter_options.chord_window_ms.to_string().into());
    ui.set_midi_import_max_chord(converter_options.max_chord.to_string().into());
    ui.set_midi_import_min_velocity(converter_options.min_velocity.to_string().into());
    ui.set_midi_import_min_duration(converter_options.min_duration_ms.to_string().into());
    ui.set_midi_import_wrap(converter_options.wrap.to_string().into());
    ui.set_midi_import_range_mode(match converter_options.range_mode {
        MidiRangeMode::Ctrl => "ctrl",
        MidiRangeMode::Fold => "fold",
        MidiRangeMode::Drop => "drop",
    }.into());
    ui.set_midi_import_timing_mode(match converter_options.timing_mode {
        MidiTimingMode::PedalGrid => "pedal_grid",
        MidiTimingMode::Exact => "exact",
        MidiTimingMode::Grid => "grid",
    }.into());
    ui.set_midi_import_rests(converter_options.rests);
    ui.set_trainer_feedback_mode(initial_trainer_settings.feedback_mode);
    ui.set_trainer_flash_color_hex(initial_trainer_settings.flash_color_hex.clone().into());
    let (flash_red, flash_green, flash_blue) =
        parse_hex_rgb(&initial_trainer_settings.flash_color_hex).unwrap_or((217, 180, 95));
    ui.set_trainer_flash_color(slint::Color::from_argb_u8(
        104,
        flash_red,
        flash_green,
        flash_blue,
    ));

    {
        let state = state.borrow();
        let selected = if state.songs.is_empty() { None } else { Some(0) };
        refresh_playlist_ui(&ui, &state, selected, &initial_status);
    }

    let overlay_weak_ui = ui.as_weak();
    let overlay_window = trainer_overlay.clone();
    let overlay_trainer_state = trainer_state.clone();
    let overlay_visible = trainer_overlay_visible.clone();
    let overlay_native_configured = trainer_overlay_native_configured.clone();
    trainer_overlay_timer.start(
        slint::TimerMode::Repeated,
        Duration::from_millis(100),
        move || {
            let Some(ui) = overlay_weak_ui.upgrade() else {
                overlay_window.window().hide();
                overlay_visible.set(false);
                return;
            };

            let session_active = overlay_trainer_state
                .borrow()
                .as_ref()
                .is_some_and(|session| !session.completed());
            let should_show = TRAINER_OVERLAY_AVAILABLE
                && ui.get_active_section().as_str() == "trainer"
                && ui.get_trainer_global_input_enabled()
                && session_active;

            if !should_show {
                if overlay_visible.replace(false) {
                    overlay_window.window().hide();
                }
                return;
            }

            overlay_window.set_current_note(ui.get_trainer_current_note());
            overlay_window.set_active_group(
                if ui.get_trainer_paused() {
                    "Paused — resume when ready.".into()
                } else {
                    ui.get_trainer_hint()
                },
            );
            overlay_window.set_upcoming(ui.get_trainer_next_notes());
            overlay_window.set_progress(ui.get_trainer_progress());
            overlay_window.set_feedback(ui.get_trainer_feedback());
            overlay_window.set_flash_active(ui.get_trainer_flash_active());
            overlay_window.set_flash_color(ui.get_trainer_flash_color());

            if !overlay_visible.get() {
                // Configure before showing when the native handle is already
                // available; retry after show below if Winit creates it lazily.
                if !overlay_native_configured.get()
                    && configure_trainer_overlay_window(&overlay_window, &ui)
                {
                    overlay_native_configured.set(true);
                }
                overlay_window.window().show();
                overlay_visible.set(true);
            }

            if !overlay_native_configured.get()
                && configure_trainer_overlay_window(&overlay_window, &ui)
            {
                overlay_native_configured.set(true);
            }
        },
    );

    let weak = ui.as_weak();
    let feedback_state = state.clone();
    let feedback_trainer = trainer_state.clone();
    let feedback_timer = trainer_flash_timer.clone();
    let feedback_settings = trainer_settings.clone();
    let feedback_settings_path = preview_trainer_settings_path.clone();
    ui.on_trainer_feedback_mode_changed(move |requested_mode| {
        if let Some(ui) = weak.upgrade() {
            let mode = requested_mode.clamp(
                TRAINER_FEEDBACK_TEXT,
                TRAINER_FEEDBACK_SILENT,
            );
            ui.set_trainer_feedback_mode(mode);
            ui.set_trainer_flash_active(false);
            feedback_timer.stop();

            let mut settings = feedback_settings.borrow().clone();
            settings.feedback_mode = mode;
            *feedback_settings.borrow_mut() = settings.clone();
            let save_result = save_trainer_settings(&feedback_settings_path, &settings);

            let song_name = usize::try_from(ui.get_selected_song())
                .ok()
                .and_then(|index| feedback_state.borrow().songs.get(index).map(|song| song.name.clone()))
                .unwrap_or_else(|| "No song selected".to_owned());
            let trainer = feedback_trainer.borrow();
            refresh_trainer_ui(&ui, trainer.as_ref(), &song_name, None);
            ui.set_status(match save_result {
                Ok(()) => "Trainer feedback preference saved.".into(),
                Err(error) => format!(
                    "Feedback mode changed for this session, but could not be saved: {error}"
                )
                .into(),
            });
        }
    });

    let weak = ui.as_weak();
    let color_settings = trainer_settings.clone();
    let color_settings_path = preview_trainer_settings_path.clone();
    ui.on_trainer_feedback_color_changed(move |value| {
        if let Some(ui) = weak.upgrade() {
            match parse_hex_rgb(value.as_str()) {
                Some((red, green, blue)) => {
                    let color = slint::Color::from_argb_u8(104, red, green, blue);
                    ui.set_trainer_flash_color(color);
                    let normalized_color = format!("#{red:02X}{green:02X}{blue:02X}");
                    ui.set_trainer_flash_color_hex(normalized_color.clone().into());
                    let mut settings = color_settings.borrow().clone();
                    settings.flash_color_hex = normalized_color;
                    *color_settings.borrow_mut() = settings.clone();
                    let save_result = save_trainer_settings(&color_settings_path, &settings);
                    ui.set_status(match save_result {
                        Ok(()) => "Trainer flash color saved.".into(),
                        Err(error) => format!(
                            "Flash color changed for this session, but could not be saved: {error}"
                        )
                        .into(),
                    });
                }
                None => {
                    ui.set_status(
                        "Invalid color. Enter six hexadecimal digits, for example #D9B45F.".into(),
                    );
                }
            }
        }
    });

    let weak = ui.as_weak();
    let global_toggle_enabled = global_keyboard_enabled.clone();
    let global_toggle_started = global_listener_started.clone();
    let global_toggle_epoch = trainer_started_at.clone();
    let global_toggle_sender = global_keyboard_sender.clone();
    let global_toggle_trainer = trainer_state.clone();
    let global_toggle_state = state.clone();
    ui.on_trainer_global_input_toggled(move |requested| {
        if let Some(ui) = weak.upgrade() {
            let enabled = requested && ui.get_active_section().as_str() == "trainer";
            ui.set_trainer_global_input_enabled(enabled);
            global_toggle_enabled.store(enabled, Ordering::Release);

            if enabled && !global_toggle_started.get() {
                match start_global_keyboard_listener(
                    global_toggle_sender.clone(),
                    global_toggle_enabled.clone(),
                    global_toggle_epoch.clone(),
                ) {
                    Ok(()) => {
                        global_toggle_started.set(true);
                        ui.set_status(
                            "Global input is on. Piano keys still pass through to the game.".into(),
                        );
                    }
                    Err(error) => {
                        global_toggle_enabled.store(false, Ordering::Release);
                        ui.set_trainer_global_input_enabled(false);
                        ui.set_status(format!("Could not start global input: {error}").into());
                    }
                }
            } else if enabled {
                ui.set_status(
                    "Global input is on. Piano keys still pass through to the game.".into(),
                );
            } else {
                {
                    let mut trainer = global_toggle_trainer.borrow_mut();
                    if let Some(session) = trainer.as_mut() {
                        session.cancel_active_input();
                    }
                }
                let song_name = usize::try_from(ui.get_selected_song())
                    .ok()
                    .and_then(|index| global_toggle_state.borrow().songs.get(index).map(|song| song.name.clone()))
                    .unwrap_or_else(|| "Selected song".to_owned());
                let trainer = global_toggle_trainer.borrow();
                refresh_trainer_ui(&ui, trainer.as_ref(), &song_name, None);
                ui.set_status("Global keyboard input is off.".into());
            }
        }
    });

    let weak = ui.as_weak();
    let global_event_rx = global_keyboard_receiver.clone();
    let global_event_enabled = global_keyboard_enabled.clone();
    let global_event_started = global_listener_started.clone();
    let global_event_trainer = trainer_state.clone();
    let global_event_state = state.clone();
    let global_event_flash = trainer_flash_timer.clone();
    let global_event_pedal_input = pedal_input.clone();
    let global_event_pedal_keys = pedal_keys.clone();
    let global_event_playback_cancel = playback_cancel.clone();
    global_keyboard_timer.start(
        slint::TimerMode::Repeated,
        Duration::from_millis(8),
        move || {
            let Some(ui) = weak.upgrade() else {
                return;
            };
            loop {
                let message = { global_event_rx.borrow_mut().try_recv() };
                match message {
                    Ok(GlobalKeyboardMessage::Input(input)) => {
                        if global_event_enabled.load(Ordering::Acquire) {
                            apply_global_trainer_input(
                                &ui,
                                &global_event_trainer,
                                &global_event_state,
                                &global_event_pedal_input,
                                &global_event_pedal_keys,
                                input,
                                &global_event_flash,
                            );
                        }
                    }
                    Ok(GlobalKeyboardMessage::Unavailable(error)) => {
                        global_event_enabled.store(false, Ordering::Release);
                        global_event_started.set(false);
                        ui.set_trainer_global_input_enabled(false);
                        global_event_pedal_input.reset();
                        if ui.get_playback_active() && ui.get_playback_with_pedal() {
                            global_event_playback_cancel.store(true, Ordering::Release);
                        }
                        {
                            let mut trainer = global_event_trainer.borrow_mut();
                            if let Some(session) = trainer.as_mut() {
                                session.cancel_active_input();
                            }
                        }
                        let song_name = usize::try_from(ui.get_selected_song())
                            .ok()
                            .and_then(|index| global_event_state.borrow().songs.get(index).map(|song| song.name.clone()))
                            .unwrap_or_else(|| "No song selected".to_owned());
                        let trainer = global_event_trainer.borrow();
                        refresh_trainer_ui(&ui, trainer.as_ref(), &song_name, None);
                        ui.set_status(
                            format!(
                                "Global keyboard input unavailable: {error}. Check OS permissions and display support."
                            )
                            .into(),
                        );
                    }
                    Err(TryRecvError::Empty) | Err(TryRecvError::Disconnected) => break,
                }
            }
        },
    );

    let weak = ui.as_weak();
    let range_state = state.clone();
    let range_trainer = trainer_state.clone();
    let range_applied = trainer_applied_range.clone();
    let range_epoch = trainer_started_at.clone();
    ui.on_trainer_range_changed(move |start_text, end_text| {
        if let Some(ui) = weak.upgrade() {
            ui.set_trainer_range_start(start_text.clone());
            ui.set_trainer_range_end(end_text.clone());

            let (start, count) = match parse_trainer_range(start_text.as_str(), end_text.as_str()) {
                Ok(range) => range,
                Err(error) => {
                    let (applied_start, applied_end) = range_applied.borrow().clone();
                    ui.set_trainer_range_start(applied_start.into());
                    ui.set_trainer_range_end(applied_end.into());
                    ui.set_status(error.into());
                    return;
                }
            };
            let Some(song) = usize::try_from(ui.get_selected_song())
                .ok()
                .and_then(|index| range_state.borrow().songs.get(index).cloned())
            else {
                let (applied_start, applied_end) = range_applied.borrow().clone();
                ui.set_trainer_range_start(applied_start.into());
                ui.set_trainer_range_end(applied_end.into());
                ui.set_status("Select a song in the Editor before applying a practice range.".into());
                return;
            };

            *range_applied.borrow_mut() = (
                start_text.to_string(),
                end_text.to_string(),
            );
            let notes = extract_practice_notes(&song.content, start, count);
            let note_count = notes.len();
            *range_trainer.borrow_mut() = Some(TrainerSession::new(notes, 160.0));
            ui.set_trainer_paused(false);
            *range_epoch.lock().unwrap_or_else(|poisoned| poisoned.into_inner()) =
                Instant::now();
            ui.set_trainer_range_summary(trainer_range_label(start, count).into());
            let trainer = range_trainer.borrow();
            refresh_trainer_ui(&ui, trainer.as_ref(), &song.name, None);
            ui.set_status(
                if note_count == 0 {
                    "No playable notes fall inside that range. Adjust the start/end notes.".into()
                } else {
                    format!("Practice range applied: {} · {} notes.", trainer_range_label(start, count), note_count).into()
                },
            );
        }
    });

    let weak = ui.as_weak();
    let section_state = state.clone();
    let section_trainer = trainer_state.clone();
    let section_applied_range = trainer_applied_range.clone();
    let section_epoch = trainer_started_at.clone();
    let section_global_enabled = global_keyboard_enabled.clone();
    let section_playback_cancel = playback_cancel.clone();
    let section_audio_cancel = audio_cancel.clone();
    ui.on_section_selected(move |section| {
        if let Some(ui) = weak.upgrade() {
            if section.as_str() != "trainer" {
                ui.set_trainer_paused(false);
                section_global_enabled.store(false, Ordering::Release);
                ui.set_trainer_global_input_enabled(false);
                let mut trainer = section_trainer.borrow_mut();
                if let Some(session) = trainer.as_mut() {
                    session.cancel_active_input();
                }
            }
            if section.as_str() != "player" && ui.get_playback_active() {
                section_playback_cancel.store(true, Ordering::Release);
                section_audio_cancel.store(true, Ordering::Release);
            }
            if section.as_str() == "trainer" {
                // The Trainer reads the persisted playlist snapshot. Do not silently
                // start a session from stale content while the Editor has a draft.
                if has_unsaved_edits(&ui, &section_state.borrow()) {
                    ui.set_active_section("editor".into());
                    ui.set_status(
                        "Save the current song before opening the Trainer.".into(),
                    );
                    return;
                }

                let selected = usize::try_from(ui.get_selected_song()).ok();
                let song = selected.and_then(|index| {
                    section_state.borrow().songs.get(index).cloned()
                });
                match song {
                    Some(song) => {
                        ui.set_trainer_paused(false);
                        let (applied_start, applied_end) = section_applied_range.borrow().clone();
                        ui.set_trainer_range_start(applied_start.clone().into());
                        ui.set_trainer_range_end(applied_end.clone().into());
                        let (range_start, range_count) =
                            match parse_trainer_range(&applied_start, &applied_end) {
                                Ok(range) => range,
                                Err(error) => {
                                    ui.set_status(error.into());
                                    return;
                                }
                            };
                        let notes = extract_practice_notes(&song.content, range_start, range_count);
                        let note_count = notes.len();
                        ui.set_trainer_range_summary(
                            trainer_range_label(range_start, range_count).into(),
                        );
                        let session = TrainerSession::new(notes, 160.0);
                        *section_trainer.borrow_mut() = Some(session);
                        *section_epoch.lock().unwrap_or_else(|poisoned| poisoned.into_inner()) =
                            Instant::now();
                        let trainer = section_trainer.borrow();
                        refresh_trainer_ui(
                            &ui,
                            trainer.as_ref(),
                            &song.name,
                            None,
                        );
                        ui.set_status(
                            if note_count == 0 {
                                "The selected song contains no playable notes.".into()
                            } else {
                                format!("Trainer loaded: {} notes. Use the local keyboard area or enable Global input.", note_count).into()
                            },
                        );
                    }
                    None => {
                        ui.set_trainer_paused(false);
                        *section_trainer.borrow_mut() = None;
                        refresh_trainer_ui(&ui, None, "No song selected", None);
                        ui.set_status("Open the Editor and select a song before starting the Trainer.".into());
                    }
                }
            } else {
                let message = match section.as_str() {
                    "player" => "Player workspace selected. Live keyboard output is not connected in this preview.",
                    "editor" => "Editor workspace selected. Songs can be edited in the native playlist panel.",
                    "converter" => "Import MIDI/KAR into timed notation or export the selected saved song.",
                    _ => "Workspace selected.",
                };
                ui.set_status(message.into());
            }
        }
    });

    let weak = ui.as_weak();
    let add_state = state.clone();
    ui.on_add_song_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let (selected, status, refresh) = {
                let mut state = add_state.borrow_mut();
                if has_unsaved_edits(&ui, &state) {
                    (
                        None,
                        "Save the current song before adding another one.".to_owned(),
                        false,
                    )
                } else {
                    match state.add_song() {
                        Ok(index) => (
                            Some(index),
                            "New song added. Enter its title and notes, then save.".to_owned(),
                            true,
                        ),
                        Err(error) => (None, error, false),
                    }
                }
            };

            if refresh {
                let state = add_state.borrow();
                refresh_playlist_ui(&ui, &state, selected, &status);
            } else {
                // Preserve the unsaved draft when an operation is blocked or fails.
                ui.set_status(status.into());
            }
        }
    });

    let weak = ui.as_weak();
    let save_state = state.clone();
    ui.on_save_song_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let index = ui.get_selected_song();
            let title = ui.get_edit_title().to_string();
            let content = ui.get_edit_content().to_string();
            let (selected, status, refresh) = {
                let mut state = save_state.borrow_mut();
                if index < 0 {
                    (None, "Select a song before saving.".to_owned(), false)
                } else {
                    match state.update_song(index as usize, title, content) {
                        Ok(()) => (
                            Some(index as usize),
                            "Song saved to the native preview playlist.".to_owned(),
                            true,
                        ),
                        Err(error) => (Some(index as usize), error, false),
                    }
                }
            };

            if refresh {
                let state = save_state.borrow();
                refresh_playlist_ui(&ui, &state, selected, &status);
            } else {
                // A failed disk write must not erase the user's text from the editor.
                ui.set_status(status.into());
            }
        }
    });

    let weak = ui.as_weak();
    let remove_state = state.clone();
    ui.on_remove_song_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let index = ui.get_selected_song();
            let (selected, status, refresh) = {
                let mut state = remove_state.borrow_mut();
                if has_unsaved_edits(&ui, &state) {
                    (
                        None,
                        "Save the current song before removing it.".to_owned(),
                        false,
                    )
                } else if index < 0 {
                    (None, "Select a song before removing it.".to_owned(), false)
                } else {
                    match state.remove_song(index as usize) {
                        Ok(next) => (
                            next,
                            "Song removed from the native preview playlist.".to_owned(),
                            true,
                        ),
                        Err(error) => (Some(index as usize), error, false),
                    }
                }
            };

            if refresh {
                let state = remove_state.borrow();
                refresh_playlist_ui(&ui, &state, selected, &status);
            } else {
                ui.set_status(status.into());
            }
        }
    });

    let weak = ui.as_weak();
    let select_state = state.clone();
    let select_playback_cancel = playback_cancel.clone();
    let select_audio_cancel = audio_cancel.clone();
    ui.on_song_selected(move |index| {
        if let Some(ui) = weak.upgrade() {
            let state = select_state.borrow();
            if has_unsaved_edits(&ui, &state) {
                ui.set_status("Save the current song before switching to another one.".into());
                return;
            }

            select_playback_cancel.store(true, Ordering::Release);
            select_audio_cancel.store(true, Ordering::Release);
            let selected = usize::try_from(index)
                .ok()
                .filter(|value| *value < state.songs.len());
            if let Some(selected) = selected {
                refresh_playlist_ui(
                    &ui,
                    &state,
                    Some(selected),
                    "Song selected. Edit its title or notation, then save.",
                );
            } else {
                ui.set_status("No song is selected.".into());
            }
        }
    });

    let playback_worker = Rc::new(RefCell::new(None::<JoinHandle<()>>));
    let audio_worker = Rc::new(RefCell::new(None::<JoinHandle<()>>));

    let weak = ui.as_weak();
    let tempo_state = playback_bpm.clone();
    ui.on_playback_bpm_adjust(move |delta| {
        if let Some(ui) = weak.upgrade() {
            if ui.get_playback_active() {
                ui.set_status("Stop playback before changing tempo.".into());
                return;
            }
            let bpm = adjust_playback_bpm(tempo_state.get(), delta);
            tempo_state.set(bpm);
            ui.set_playback_bpm_label(format!("{bpm} BPM").into());
            ui.set_status(format!("No-pedal playback tempo set to {bpm} BPM.").into());
        }
    });

    let weak = ui.as_weak();
    let mode_pedal_keys = pedal_keys.clone();
    ui.on_playback_mode_changed(move |with_pedal| {
        if let Some(ui) = weak.upgrade() {
            if ui.get_playback_active() {
                ui.set_status("Stop playback before changing its mode.".into());
                return;
            }
            ui.set_playback_with_pedal(with_pedal);
            let keys = format_pedal_keys(&mode_pedal_keys.borrow());
            ui.set_status(if with_pedal {
                format!("Pedal mode selected. Keys: {keys}. Press starts notes; release ends them. Timestamps and BPM are ignored.").into()
            } else {
                "No-pedal mode selected. Playback follows the BPM tempo control.".into()
            });
        }
    });

    let weak = ui.as_weak();
    let save_pedal_keys_state = pedal_keys.clone();
    let save_pedal_settings_path = preview_pedal_settings_path.clone();
    ui.on_playback_pedal_keys_save_requested(move |value| {
        if let Some(ui) = weak.upgrade() {
            if ui.get_playback_active() {
                ui.set_playback_pedal_keys_text(format_pedal_keys(&save_pedal_keys_state.borrow()).into());
                ui.set_status("Stop playback before changing pedal keys.".into());
                return;
            }
            match parse_pedal_keys_text(value.as_str()) {
                Ok(keys) => match save_pedal_keys(&save_pedal_settings_path, &keys) {
                    Ok(()) => {
                        *save_pedal_keys_state.borrow_mut() = keys.clone();
                        let label = format_pedal_keys(&keys);
                        ui.set_playback_pedal_keys_text(label.clone().into());
                        ui.set_status(format!("Pedal keys saved to the native preview settings: {label}.").into());
                    }
                    Err(error) => {
                        ui.set_playback_pedal_keys_text(format_pedal_keys(&save_pedal_keys_state.borrow()).into());
                        ui.set_status(format!("Could not save pedal keys: {error}").into());
                    }
                },
                Err(error) => {
                    ui.set_playback_pedal_keys_text(format_pedal_keys(&save_pedal_keys_state.borrow()).into());
                    ui.set_status(error.into());
                }
            }
        }
    });

    let weak = ui.as_weak();
    let reset_pedal_keys_state = pedal_keys.clone();
    let reset_pedal_settings_path = preview_pedal_settings_path.clone();
    ui.on_playback_pedal_keys_reset_requested(move || {
        if let Some(ui) = weak.upgrade() {
            if ui.get_playback_active() {
                ui.set_status("Stop playback before resetting pedal keys.".into());
                return;
            }
            let defaults = DEFAULT_PEDAL_KEYS.to_vec();
            match save_pedal_keys(&reset_pedal_settings_path, &defaults) {
                Ok(()) => {
                    *reset_pedal_keys_state.borrow_mut() = defaults;
                    ui.set_playback_pedal_keys_text(format_pedal_keys(&reset_pedal_keys_state.borrow()).into());
                    ui.set_status("Pedal keys reset to the legacy defaults (- = [ ]).".into());
                }
                Err(error) => {
                    ui.set_playback_pedal_keys_text(format_pedal_keys(&reset_pedal_keys_state.borrow()).into());
                    ui.set_status(format!("Could not reset pedal keys: {error}").into());
                }
            }
        }
    });

    let weak = ui.as_weak();
    let import_state = state.clone();
    let save_converter_settings_path = preview_midi_converter_settings_path.clone();
    ui.on_midi_import_requested(move || {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        if ui.get_playback_active() {
            ui.set_status("Stop playback before importing a MIDI file.".into());
            return;
        }
        if has_unsaved_edits(&ui, &import_state.borrow()) {
            ui.set_status("Save the current song before importing MIDI.".into());
            return;
        }

        let source = ui.get_midi_import_path().to_string();
        let source = source.trim().trim_matches('"').to_owned();
        if source.is_empty() {
            ui.set_status("Enter the full path to a .mid, .midi, or .kar file.".into());
            return;
        }

        let preferences = match read_midi_converter_settings(&ui) {
            Ok(preferences) => preferences,
            Err(error) => {
                ui.set_status(format!("Invalid converter setting: {error}").into());
                return;
            }
        };
        let import_options = preferences.import_options;
        let conversion_options = preferences.conversion_options;
        let preference_warning = save_midi_converter_settings(
            &save_converter_settings_path,
            &preferences,
        )
        .err()
        .map(|error| format!(" Preferences were not saved: {error}"))
        .unwrap_or_default();
        let imported = match import_midi_file_with_conversion_options(
            std::path::Path::new(&source),
            import_options,
            conversion_options,
        ) {
            Ok(imported) => imported,
            Err(error) => {
                ui.set_status(format!("MIDI import failed: {error}").into());
                return;
            }
        };
        let input_notes = imported.input_note_count;
        let imported_notes = imported.note_count;
        let filtered_notes = imported.filtered_note_count;
        let skipped_pitches = imported.skipped_pitch_count;
        let trimmed_notes = imported.trimmed_note_count;
        let chords = imported.chord_count;
        let suggested_name = std::path::Path::new(&source)
            .file_stem()
            .and_then(|stem| stem.to_str())
            .filter(|stem| !stem.trim().is_empty())
            .unwrap_or("Imported MIDI")
            .to_owned();

        let selected = import_state
            .borrow_mut()
            .add_imported_song(&suggested_name, imported.notation);
        match selected {
            Ok(index) => {
                let state = import_state.borrow();
                refresh_playlist_ui(
                    &ui,
                    &state,
                    Some(index),
                    &format!(
                        "MIDI imported: {imported_notes}/{input_notes} notes, {filtered_notes} filtered, {skipped_pitches} out of range, {trimmed_notes} chord-limited, {chords} chords. Drums: {}; sustain CC64: {}; timing: {}.{preference_warning}",
                        if import_options.include_drums { "included" } else { "ignored" },
                        if import_options.respect_sustain { "respected" } else { "ignored" },
                        if conversion_options.timing_mode == MidiTimingMode::Grid { "BPM grid" } else if conversion_options.timing_mode == MidiTimingMode::Exact { "exact ms" } else { "0.1 ms" },
                    ),
                );
            }
            Err(error) => {
                ui.set_status(format!("Could not add imported MIDI to the playlist: {error}").into());
            }
        }
    });

    let weak = ui.as_weak();
    let export_state = state.clone();
    let export_bpm = playback_bpm.clone();
    ui.on_midi_export_requested(move || {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        let result = {
            let state = export_state.borrow();
            if has_unsaved_edits(&ui, &state) {
                Err("Save the current song in the Editor before exporting MIDI.".to_owned())
            } else {
                usize::try_from(ui.get_selected_song())
                    .ok()
                    .and_then(|index| state.songs.get(index).cloned())
                    .ok_or_else(|| "Select a song before exporting MIDI.".to_owned())
                    .and_then(|song| export_song_file(&song, export_bpm.get(), &state.preview_path))
            }
        };
        match result {
            Ok(path) => ui.set_status(format!("MIDI exported successfully: {}", path.display()).into()),
            Err(error) => ui.set_status(format!("MIDI export failed: {error}").into()),
        }
    });

    let weak = ui.as_weak();
    let audio_state = state.clone();
    let audio_bpm = playback_bpm.clone();
    let audio_cancel_for_start = audio_cancel.clone();
    let audio_worker_for_start = audio_worker.clone();
    ui.on_audio_preview_requested(move || {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        if ui.get_playback_active() {
            ui.set_status("Stop the current playback before starting audio preview.".into());
            return;
        }

        let song = {
            let state = audio_state.borrow();
            if has_unsaved_edits(&ui, &state) {
                Err("Save the current song before starting audio preview.".to_owned())
            } else {
                usize::try_from(ui.get_selected_song())
                    .ok()
                    .and_then(|index| state.songs.get(index).cloned())
                    .ok_or_else(|| "Select a song before starting audio preview.".to_owned())
            }
        };
        let song = match song {
            Ok(song) => song,
            Err(message) => {
                ui.set_status(message.into());
                return;
            }
        };

        let bpm = audio_bpm.get();
        let schedule = match build_song_audio_schedule(&song.content, bpm, 1.0) {
            Ok(schedule) if !schedule.is_empty() => schedule,
            Ok(_) => {
                ui.set_status("The selected song contains no playable notes.".into());
                return;
            }
            Err(error) => {
                let message = match error {
                    astrakeys_native_spike::playback::PlaybackScheduleError::EmptySong => {
                        "The selected song contains no playable notes."
                    }
                    astrakeys_native_spike::playback::PlaybackScheduleError::UnsupportedTranspose => {
                        "Audio preview does not support transpose markers yet."
                    }
                    other => {
                        ui.set_status(format!("Could not prepare audio preview: {other:?}").into());
                        return;
                    }
                };
                ui.set_status(message.into());
                return;
            }
        };

        if let Some(previous) = audio_worker_for_start.borrow_mut().take() {
            let _ = previous.join();
        }

        audio_cancel_for_start.store(false, Ordering::Release);
        ui.set_audio_playback_active(true);
        ui.set_playback_active(true);
        ui.set_status(format!("Starting built-in audio preview at {bpm} BPM…").into());

        let worker_weak = ui.as_weak();
        let cancel = audio_cancel_for_start.clone();
        let handle = thread::Builder::new()
            .name("astrakeys-native-audio-preview".to_owned())
            .spawn(move || {
                let output = match NativeAudioOutput::connect() {
                    Ok(output) => output,
                    Err(error) => {
                        post_audio_finished(
                            worker_weak,
                            format!("Audio output unavailable: {error}"),
                        );
                        return;
                    }
                };

                post_playback_progress(
                    worker_weak.clone(),
                    format!(
                        "Built-in synth preview is playing through the default audio device at {bpm} BPM."
                    ),
                );

                let result = run_audio_schedule(&schedule, &output, || {
                    cancel.load(Ordering::Acquire)
                });
                let message = match result {
                    Ok(AudioPlaybackResult::Completed) => "Audio preview finished.".to_owned(),
                    Ok(AudioPlaybackResult::Cancelled) => "Audio preview stopped.".to_owned(),
                    Err(error) => format!("Audio preview stopped after an output error: {error}"),
                };
                post_audio_finished(worker_weak, message);
            });

        match handle {
            Ok(handle) => *audio_worker_for_start.borrow_mut() = Some(handle),
            Err(error) => {
                ui.set_audio_playback_active(false);
                ui.set_playback_active(false);
                ui.set_status(format!("Could not start audio preview worker: {error}").into());
            }
        }
    });

    let weak = ui.as_weak();
    let audio_cancel_for_stop = audio_cancel.clone();
    ui.on_audio_stop_requested(move || {
        if let Some(ui) = weak.upgrade() {
            if ui.get_audio_playback_active() {
                audio_cancel_for_stop.store(true, Ordering::Release);
                ui.set_status("Stopping audio preview and fading out active notes…".into());
            }
        }
    });

    let weak = ui.as_weak();
    let play_state = state.clone();
    let play_bpm = playback_bpm.clone();
    let play_cancel = playback_cancel.clone();
    let play_worker = playback_worker.clone();
    let play_pedal_input = pedal_input.clone();
    let play_pedal_keys = pedal_keys.clone();
    let play_global_enabled = global_keyboard_enabled.clone();
    let play_global_started = global_listener_started.clone();
    let play_global_sender = global_keyboard_sender.clone();
    let play_global_epoch = trainer_started_at.clone();
    ui.on_play_requested(move || {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        if ui.get_playback_active() {
            return;
        }

        let song = {
            let state = play_state.borrow();
            if has_unsaved_edits(&ui, &state) {
                Err("Save the current song before starting playback.".to_owned())
            } else {
                usize::try_from(ui.get_selected_song())
                    .ok()
                    .and_then(|index| state.songs.get(index).cloned())
                    .ok_or_else(|| "Select a song before starting playback.".to_owned())
            }
        };
        let song = match song {
            Ok(song) => song,
            Err(message) => {
                ui.set_status(message.into());
                return;
            }
        };

        let bpm = play_bpm.get();
        let with_pedal = ui.get_playback_with_pedal();
        let schedule_result = if with_pedal {
            build_song_pedal_schedule(&song.content)
        } else {
            build_song_playback_schedule(&song.content, bpm, 1.0)
        };
        let schedule = match schedule_result {
            Ok(schedule) if !schedule.is_empty() => schedule,
            Ok(_) => {
                ui.set_status("The selected song contains no playable notes.".into());
                return;
            }
            Err(error) => {
                let message = match error {
                    astrakeys_native_spike::playback::PlaybackScheduleError::EmptySong => {
                        "The selected song contains no playable notes."
                    }
                    astrakeys_native_spike::playback::PlaybackScheduleError::UnsupportedTranspose => {
                        "Timed notation transpose markers and targets outside the supported -127..127 range are not supported by keyboard playback."
                    }
                    other => {
                        ui.set_status(format!("Could not prepare playback: {other:?}").into());
                        return;
                    }
                };
                ui.set_status(message.into());
                return;
            }
        };

        // A previous worker may have just queued its completion callback.
        if let Some(previous) = play_worker.borrow_mut().take() {
            let _ = previous.join();
        }

        play_cancel.store(false, Ordering::Release);
        ui.set_audio_playback_active(false);
        play_pedal_input.reset();
        let pedal_keys_label = format_pedal_keys(&play_pedal_keys.borrow());
        if with_pedal {
            if !play_global_started.get() {
                if let Err(error) = start_global_keyboard_listener(
                    play_global_sender.clone(),
                    play_global_enabled.clone(),
                    play_global_epoch.clone(),
                ) {
                    ui.set_status(format!("Could not start pedal input: {error}").into());
                    return;
                }
                play_global_started.set(true);
            }
            play_global_enabled.store(true, Ordering::Release);
        } else {
            play_global_enabled.store(false, Ordering::Release);
        }
        ui.set_playback_active(true);
        ui.set_status(if with_pedal {
            format!("Preparing pedal playback. Press/release one of ({pedal_keys_label}) to advance notes; recorded timing and BPM are ignored.")
                .into()
        } else {
            format!("Preparing keyboard output at {bpm} BPM. Playback starts after a 3-second countdown.")
                .into()
        });

        let worker_weak = ui.as_weak();
        let cancel = play_cancel.clone();
        let pedal_input_for_worker = play_pedal_input.clone();
        let global_enabled_for_worker = play_global_enabled.clone();
        let pedal_keys_label_for_worker = pedal_keys_label.clone();
        let handle = thread::Builder::new()
            .name("astrakeys-native-playback".to_owned())
            .spawn(move || {
                let mut output = match NativeKeyboardOutput::connect() {
                    Ok(output) => output,
                    Err(error) => {
                        if with_pedal {
                            global_enabled_for_worker.store(false, Ordering::Release);
                            pedal_input_for_worker.reset();
                        }
                        post_playback_finished(
                            worker_weak,
                            format!("Keyboard output unavailable: {error}"),
                        );
                        return;
                    }
                };

                for remaining in (1..=3).rev() {
                    if cancel.load(Ordering::Acquire) {
                        let _ = output.release_all();
                        if with_pedal {
                            global_enabled_for_worker.store(false, Ordering::Release);
                            pedal_input_for_worker.reset();
                        }
                        post_playback_finished(
                            worker_weak,
                            "Playback cancelled before the first note.".to_owned(),
                        );
                        return;
                    }
                    post_playback_progress(
                        worker_weak.clone(),
                        format!("Playback starts in {remaining}… switch to the target application."),
                    );
                    for _ in 0..20 {
                        if cancel.load(Ordering::Acquire) {
                            let _ = output.release_all();
                            if with_pedal {
                                global_enabled_for_worker.store(false, Ordering::Release);
                                pedal_input_for_worker.reset();
                            }
                            post_playback_finished(
                                worker_weak,
                                "Playback cancelled before the first note.".to_owned(),
                            );
                            return;
                        }
                        thread::sleep(Duration::from_millis(50));
                    }
                }

                if cancel.load(Ordering::Acquire) {
                    let _ = output.release_all();
                    if with_pedal {
                        global_enabled_for_worker.store(false, Ordering::Release);
                        pedal_input_for_worker.reset();
                    }
                    post_playback_finished(
                        worker_weak,
                        "Playback cancelled before the first note.".to_owned(),
                    );
                    return;
                }

                post_playback_progress(
                    worker_weak.clone(),
                    if with_pedal {
                        format!("Pedal mode is active. Use {pedal_keys_label_for_worker}: press to start notes, release to end notes.")
                    } else {
                        format!("Playing the selected song in no-pedal mode at {bpm} BPM…")
                    },
                );
                let result = if with_pedal {
                    run_pedal_schedule(&schedule, &mut output, &pedal_input_for_worker, || {
                        cancel.load(Ordering::Acquire)
                    })
                } else {
                    run_timed_schedule(&schedule, &mut output, || {
                        cancel.load(Ordering::Acquire)
                    })
                };
                if with_pedal {
                    global_enabled_for_worker.store(false, Ordering::Release);
                    pedal_input_for_worker.reset();
                }
                let message = match result {
                    Ok(PlaybackRunResult::Completed) => {
                        "Playback finished. All simulated keys were released.".to_owned()
                    }
                    Ok(PlaybackRunResult::Cancelled) => {
                        "Playback stopped. All simulated keys were released.".to_owned()
                    }
                    Err(error) => {
                        format!("Playback stopped after an input error: {error}")
                    }
                };
                post_playback_finished(worker_weak, message);
            });

        match handle {
            Ok(handle) => *play_worker.borrow_mut() = Some(handle),
            Err(error) => {
                if with_pedal {
                    play_global_enabled.store(false, Ordering::Release);
                    play_pedal_input.reset();
                }
                ui.set_playback_active(false);
                ui.set_status(format!("Could not start playback worker: {error}").into());
            }
        }
    });

    let stop_cancel = playback_cancel.clone();
    let weak = ui.as_weak();
    ui.on_playback_stop_requested(move || {
        if let Some(ui) = weak.upgrade() {
            if ui.get_playback_active() {
                stop_cancel.store(true, Ordering::Release);
                ui.set_status("Stopping playback and releasing held keys…".into());
            }
        }
    });

    let weak = ui.as_weak();
    let pause_trainer = trainer_state.clone();
    let pause_state = state.clone();
    ui.on_trainer_pause_toggled(move |requested_paused| {
        if let Some(ui) = weak.upgrade() {
            let (paused, completed) = {
                let mut trainer = pause_trainer.borrow_mut();
                let Some(session) = trainer.as_mut() else {
                    ui.set_trainer_paused(false);
                    ui.set_status("Select a song in the Editor before pausing the Trainer.".into());
                    return;
                };
                if requested_paused {
                    session.pause();
                } else {
                    session.resume();
                }
                (session.is_paused(), session.completed())
            };
            ui.set_trainer_paused(paused);
            let song_name = usize::try_from(ui.get_selected_song())
                .ok()
                .and_then(|index| pause_state.borrow().songs.get(index).map(|song| song.name.clone()))
                .unwrap_or_else(|| "Selected song".to_owned());
            let trainer = pause_trainer.borrow();
            refresh_trainer_ui(&ui, trainer.as_ref(), &song_name, None);
            let status = if paused {
                "Trainer paused. Progress is preserved; active chord/key input was reset."
            } else if completed {
                "Practice is already complete. Restart to train again."
            } else {
                "Trainer resumed from the current note."
            };
            ui.set_status(status.into());
        }
    });

    let weak = ui.as_weak();
    let restart_state = state.clone();
    let restart_trainer = trainer_state.clone();
    let restart_applied_range = trainer_applied_range.clone();
    let restart_epoch = trainer_started_at.clone();
    ui.on_trainer_restart_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let selected = usize::try_from(ui.get_selected_song()).ok();
            let song = selected.and_then(|index| restart_state.borrow().songs.get(index).cloned());
            match song {
                Some(song) => {
                    let (applied_start, applied_end) = restart_applied_range.borrow().clone();
                    ui.set_trainer_range_start(applied_start.clone().into());
                    ui.set_trainer_range_end(applied_end.clone().into());
                    let (range_start, range_count) =
                        match parse_trainer_range(&applied_start, &applied_end) {
                            Ok(range) => range,
                            Err(error) => {
                                ui.set_status(error.into());
                                return;
                            }
                        };
                    let notes = extract_practice_notes(&song.content, range_start, range_count);
                    *restart_trainer.borrow_mut() = Some(TrainerSession::new(notes, 160.0));
                    ui.set_trainer_paused(false);
                    ui.set_trainer_range_summary(
                        trainer_range_label(range_start, range_count).into(),
                    );
                    *restart_epoch.lock().unwrap_or_else(|poisoned| poisoned.into_inner()) =
                        Instant::now();
                    let trainer = restart_trainer.borrow();
                    refresh_trainer_ui(&ui, trainer.as_ref(), &song.name, None);
                    ui.set_status("Trainer restarted from the selected song.".into());
                }
                None => {
                    *restart_trainer.borrow_mut() = None;
                    ui.set_trainer_paused(false);
                    refresh_trainer_ui(&ui, None, "No song selected", None);
                    ui.set_status("Select a song in the Editor first.".into());
                }
            }
        }
    });

    let weak = ui.as_weak();
    let key_trainer = trainer_state.clone();
    let key_epoch = trainer_started_at.clone();
    let key_state = state.clone();
    let key_flash_timer = trainer_flash_timer.clone();
    ui.on_trainer_key_pressed(move |key, control, shift, alt, repeat| {
        if weak.upgrade().map(|ui| ui.get_trainer_paused()).unwrap_or(true) {
            return;
        }
        if repeat || key.chars().count() != 1 {
            return;
        }
        let Some(character) = key.chars().next() else {
            return;
        };
        if !is_valid_key(character) {
            return;
        }

        let mut modifiers = ModifierMask::default();
        if control {
            modifiers = modifiers.with(ModifierMask::CTRL);
        }
        let (_, character_requires_shift) = get_keyboard_parts(character);
        if shift || character_requires_shift {
            // Caps Lock can produce an uppercase character without the Shift
            // flag; the notation still requires the shifted physical key.
            modifiers = modifiers.with(ModifierMask::SHIFT);
        }
        if alt {
            modifiers = modifiers.with(ModifierMask::ALT);
        }
        let timestamp = key_epoch
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .elapsed()
            .as_secs_f64();
        let (result, new_mistakes) = {
            let mut trainer = key_trainer.borrow_mut();
            let Some(session) = trainer.as_mut() else {
                return;
            };
            let previous_mistakes = session.mistakes().len();
            let result = session.press(
                character,
                timestamp,
                TrainerInputModifiers::Explicit(modifiers),
            );
            let new_mistakes = session.mistakes()[previous_mistakes..]
                .iter()
                .map(|mistake| mistake.kind)
                .collect::<Vec<_>>();
            (result, new_mistakes)
        };

        if let Some(ui) = weak.upgrade() {
            let song_name = usize::try_from(ui.get_selected_song())
                .ok()
                .and_then(|index| key_state.borrow().songs.get(index).map(|song| song.name.clone()))
                .unwrap_or_else(|| "Selected song".to_owned());
            if result == PracticeResult::Ignored {
                return;
            }
            if !new_mistakes.is_empty()
                && ui.get_trainer_feedback_mode() == TRAINER_FEEDBACK_FLASH
            {
                trigger_trainer_flash(&ui, &key_flash_timer);
            }
            let trainer = key_trainer.borrow();
            let feedback = if result == PracticeResult::Duplicate {
                Some("Already counted — release the key before pressing it again.")
            } else {
                new_mistakes.last().copied().map(trainer_mistake_feedback)
            };
            refresh_trainer_ui(&ui, trainer.as_ref(), &song_name, feedback);
        }
    });

    let weak = ui.as_weak();
    let release_trainer = trainer_state.clone();
    let release_epoch = trainer_started_at.clone();
    let release_state = state.clone();
    let release_flash_timer = trainer_flash_timer.clone();
    ui.on_trainer_key_released(move |key| {
        if weak.upgrade().map(|ui| ui.get_trainer_paused()).unwrap_or(true) {
            return;
        }
        if key.chars().count() != 1 {
            return;
        }
        let Some(character) = key.chars().next() else {
            return;
        };
        let timestamp = release_epoch
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .elapsed()
            .as_secs_f64();
        let (result, mistake_added) = {
            let mut trainer = release_trainer.borrow_mut();
            let Some(session) = trainer.as_mut() else {
                return;
            };
            let previous_mistakes = session.mistakes().len();
            let result = session.release(character, timestamp);
            (result, session.mistakes().len() > previous_mistakes)
        };

        let feedback = match result {
            HoldDurationResult::WithinTolerance => {
                Some("Hold duration is accurate (at least 85% of target).")
            }
            HoldDurationResult::TooShort => {
                Some("Held too briefly. Aim for at least 85% of the target duration.")
            }
            HoldDurationResult::TooLong => {
                Some("Held too long. Release closer to the target duration.")
            }
            HoldDurationResult::Released | HoldDurationResult::Ignored => None,
        };
        let Some(feedback) = feedback else {
            return;
        };

        if let Some(ui) = weak.upgrade() {
            if mistake_added && ui.get_trainer_feedback_mode() == TRAINER_FEEDBACK_FLASH {
                trigger_trainer_flash(&ui, &release_flash_timer);
            }
            let song_name = usize::try_from(ui.get_selected_song())
                .ok()
                .and_then(|index| release_state.borrow().songs.get(index).map(|song| song.name.clone()))
                .unwrap_or_else(|| "Selected song".to_owned());
            let trainer = release_trainer.borrow();
            refresh_trainer_ui(&ui, trainer.as_ref(), &song_name, Some(feedback));
        }
    });

    let weak = ui.as_weak();
    let lost_trainer = trainer_state.clone();
    let lost_state = state.clone();
    ui.on_trainer_input_focus_lost(move || {
        if let Some(ui) = weak.upgrade() {
            if ui.get_trainer_global_input_enabled() {
                return;
            }
            {
                let mut session = lost_trainer.borrow_mut();
                if let Some(session) = session.as_mut() {
                    session.cancel_active_input();
                }
            }
            let song_name = usize::try_from(ui.get_selected_song())
                .ok()
                .and_then(|index| lost_state.borrow().songs.get(index).map(|song| song.name.clone()))
                .unwrap_or_else(|| "Selected song".to_owned());
            let session = lost_trainer.borrow();
            refresh_trainer_ui(
                &ui,
                session.as_ref(),
                &song_name,
                Some("Input paused. Click the keyboard area to continue."),
            );
            ui.set_status("Practice input was reset because the input area lost focus.".into());
        }
    });

    let weak = ui.as_weak();
    ui.on_about_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status(
                "AstraKeys native preview · Rust + Slint · production playlist is read-only and imported into a separate folder."
                    .into(),
            );
        }
    });

    let run_result = ui.run();
    trainer_overlay.window().hide();
    playback_cancel.store(true, Ordering::Release);
    audio_cancel.store(true, Ordering::Release);
    if let Some(worker) = playback_worker.borrow_mut().take() {
        let _ = worker.join();
    }
    if let Some(worker) = audio_worker.borrow_mut().take() {
        let _ = worker.join();
    }
    match read_midi_converter_settings(&ui) {
        Ok(preferences) => {
            if let Err(error) =
                save_midi_converter_settings(&preview_midi_converter_settings_path, &preferences)
            {
                eprintln!("Could not save native MIDI converter preferences on shutdown: {error}");
            }
        }
        Err(error) => {
            eprintln!("Skipped saving invalid native MIDI converter preferences: {error}");
        }
    }
    run_result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn trainer_range_parser_supports_all_notes_and_one_based_inclusive_ranges() {
        assert_eq!(parse_trainer_range("1", ""), Ok((0, None)));
        assert_eq!(parse_trainer_range("4", "4"), Ok((3, Some(1))));
        assert_eq!(parse_trainer_range("4", "9"), Ok((3, Some(6))));
        assert_eq!(trainer_range_label(0, None), "All notes");
        assert_eq!(trainer_range_label(3, Some(1)), "Note 4");
        assert_eq!(trainer_range_label(3, Some(6)), "Notes 4–9");
        assert_eq!(trainer_range_label(3, None), "From note 4 onward");
    }

    #[test]
    fn trainer_range_parser_rejects_invalid_or_reversed_ranges() {
        assert!(parse_trainer_range("", "").is_err());
        assert!(parse_trainer_range("0", "").is_err());
        assert!(parse_trainer_range("-2", "").is_err());
        assert!(parse_trainer_range("abc", "").is_err());
        assert!(parse_trainer_range("5", "4").is_err());
        assert!(parse_trainer_range("1", "last").is_err());
        assert!(parse_trainer_range("9223372036854775808", "").is_err());
    }

    #[test]
    fn trainer_feedback_names_hold_and_rhythm_errors() {
        assert!(trainer_mistake_feedback(TrainerMistakeKind::HoldTooShort).contains("too soon"));
        assert!(trainer_mistake_feedback(TrainerMistakeKind::HoldTooLong).contains("too long"));
        assert!(trainer_mistake_feedback(TrainerMistakeKind::RhythmEarly).contains("too early"));
        assert!(trainer_mistake_feedback(TrainerMistakeKind::RhythmLate).contains("too late"));
    }

    #[test]
    fn player_default_pedal_keys_match_the_legacy_pedal_key_set() {
        assert_eq!(DEFAULT_PEDAL_KEYS, &['-', '=', '[', ']']);
    }

    #[test]
    fn pedal_key_text_parser_accepts_supported_unique_keys() {
        assert_eq!(parse_pedal_keys_text("- = [ ] q q").unwrap(), vec!['-', '=', '[', ']', 'q']);
        assert_eq!(parse_pedal_keys_text("! @ #").unwrap(), vec!['!', '#', '@']);
    }

    #[test]
    fn pedal_key_text_parser_rejects_empty_unsupported_or_multi_character_items() {
        assert!(parse_pedal_keys_text("").is_err());
        assert!(parse_pedal_keys_text("é").is_err());
        assert!(parse_pedal_keys_text("qq").is_err());
    }

    #[test]
    fn player_bpm_controls_step_by_five_and_clamp_to_supported_range() {
        assert_eq!(adjust_playback_bpm(120, -5), 115);
        assert_eq!(adjust_playback_bpm(120, 5), 125);
        assert_eq!(adjust_playback_bpm(40, -5), 40);
        assert_eq!(adjust_playback_bpm(300, 5), 300);
        assert_eq!(adjust_playback_bpm(42, -5), 40);
        assert_eq!(adjust_playback_bpm(298, 5), 300);
    }

    #[test]
    fn saving_timed_notation_normalizes_it_for_trainer_duration_extraction() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("system clock should be after UNIX_EPOCH")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "astrakeys-native-save-test-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("test directory should be created");
        let playlist_path = directory.join("playlist.json");

        let mut state = AppState {
            songs: vec![SongRecord {
                name: "Untitled".to_owned(),
                content: String::new(),
            }],
            preview_path: playlist_path.clone(),
            writes_enabled: true,
        };

        state
            .update_song(
                0,
                "Timed practice".to_owned(),
                "q {0ms press} q {120ms release}".to_owned(),
            )
            .expect("timed song should save");

        let stored = &state.songs[0].content;
        assert!(stored.starts_with(TIMED_MARKER));
        let notes = extract_practice_notes(stored, 0, None);
        assert_eq!(notes.len(), 1);
        assert!((notes[0].duration_seconds.unwrap() - 0.12).abs() < 0.0001);

        drop(state);
        let _ = std::fs::remove_dir_all(directory);
    }

    #[test]
    fn imported_midi_song_is_added_with_a_unique_name_and_persisted() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("system clock should be after UNIX_EPOCH")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "astrakeys-native-midi-import-playlist-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("test directory should be created");
        let playlist_path = directory.join("playlist.json");
        let mut state = AppState {
            songs: vec![SongRecord {
                name: "Concert".to_owned(),
                content: String::new(),
            }],
            preview_path: playlist_path.clone(),
            writes_enabled: true,
        };

        let index = state
            .add_imported_song("Concert", "q {0ms press} q {120ms release}".to_owned())
            .expect("imported song should be saved");
        assert_eq!(index, 1);
        assert_eq!(state.songs[index].name, "Concert 2");
        assert!(state.songs[index].content.starts_with(TIMED_MARKER));

        let loaded = astrakeys_native_spike::playlist::load_playlist(&playlist_path)
            .expect("saved playlist should reload");
        assert_eq!(loaded, state.songs);
        drop(state);
        let _ = std::fs::remove_dir_all(directory);
    }

    #[test]
    fn export_stem_cannot_escape_the_exports_directory() {
        assert_eq!(safe_export_stem("../../notes: test?.mid"), "_.._notes_ test_.mid");
        assert_eq!(safe_export_stem("..."), "Untitled");
        assert_eq!(safe_export_stem("My song"), "My song");
    }

    #[test]
    fn midi_export_writes_a_valid_file_without_overwriting_previous_exports() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("system clock should be after UNIX_EPOCH")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "astrakeys-native-midi-export-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("test directory should be created");
        let preview_path = directory.join("playlist.json");
        let song = SongRecord {
            name: "../../safe: song?".to_owned(),
            content: "[qwe]".to_owned(),
        };

        let first = export_song_file(&song, 120, &preview_path)
            .expect("first MIDI export should succeed");
        let second = export_song_file(&song, 120, &preview_path)
            .expect("second MIDI export should succeed");
        let export_dir = directory.join("exports");

        assert_eq!(first.parent(), Some(export_dir.as_path()));
        assert_ne!(first, second);
        let bytes = std::fs::read(&first).expect("first export should be readable");
        assert!(bytes.starts_with(b"MThd"));
        assert!(first.file_name().unwrap().to_string_lossy().starts_with("AstraKeys-"));

        let _ = std::fs::remove_dir_all(directory);
    }

    #[test]
    fn editor_draft_is_only_dirty_when_title_or_notation_changes() {
        let song = SongRecord {
            name: "Original".into(),
            content: "[qwe] rty".into(),
        };

        assert!(!song_draft_is_dirty(&song, "Original", "[qwe] rty"));
        assert!(song_draft_is_dirty(&song, "Renamed", "[qwe] rty"));
        assert!(song_draft_is_dirty(&song, "Original", "[qwe] asd"));
    }

    #[test]
    fn trainer_feedback_hex_color_parser_accepts_six_digit_colors() {
        assert_eq!(parse_hex_rgb("#D9B45F"), Some((217, 180, 95)));
        assert_eq!(parse_hex_rgb("00aBcD"), Some((0, 171, 205)));
        assert_eq!(parse_hex_rgb("  #102030  "), Some((16, 32, 48)));
    }

    #[test]
    fn trainer_feedback_hex_color_parser_rejects_malformed_values() {
        for value in ["", "#FFF", "#12345678", "GG0000", "#12 456", "１２３４５６"] {
            assert_eq!(parse_hex_rgb(value), None, "accepted invalid color {value:?}");
        }
    }
}

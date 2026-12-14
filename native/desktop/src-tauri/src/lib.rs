use astrakeys_core::{
    build_timed_playback_schedule, parse_song_text, parse_timed_note_text, NoteToken,
    ScheduledPlaybackEvent, TimedNoteEvent,
};
use astrakeys_core::KeyPress;
use astrakeys_platform::KeyboardOutput;
use serde::Serialize;
use tauri::State;

struct NativeAppState {
    keyboard: KeyboardOutput,
}

#[derive(Serialize)]
struct NativeAppInfo {
    version: &'static str,
    target: &'static str,
    runtime: &'static str,
}

#[tauri::command]
fn parse_song_text_preview(text: String) -> Vec<NoteToken> {
    parse_song_text(&text)
}

#[tauri::command]
fn parse_timed_song_text_preview(
    text: String,
    default_gap_ms: Option<f64>,
    hold_ms: Option<f64>,
) -> Result<Option<Vec<TimedNoteEvent>>, String> {
    parse_timed_note_text(
        &text,
        default_gap_ms.unwrap_or(150.0),
        hold_ms.unwrap_or(120.0),
    )
    .map_err(|error| error.to_string())
}

#[tauri::command]
fn build_timed_schedule_preview(
    text: String,
    default_gap_ms: Option<f64>,
    hold_ms: Option<f64>,
    speed: Option<f64>,
    start_index: Option<isize>,
    limit_seconds: Option<f64>,
) -> Result<Option<Vec<ScheduledPlaybackEvent>>, String> {
    let events = parse_timed_note_text(
        &text,
        default_gap_ms.unwrap_or(150.0),
        hold_ms.unwrap_or(120.0),
    )
    .map_err(|error| error.to_string())?;

    events
        .map(|events| {
            build_timed_playback_schedule(
                &events,
                speed.unwrap_or(1.0),
                start_index.unwrap_or(0),
                limit_seconds.unwrap_or(0.0),
            )
            .map_err(|error| error.to_string())
        })
        .transpose()
}

#[tauri::command]
fn keyboard_key_down(
    state: State<'_, NativeAppState>,
    key: String,
    shift: bool,
    ctrl: bool,
) -> Result<(), String> {
    let mut characters = key.chars();
    let value = characters
        .next()
        .ok_or_else(|| "key must contain exactly one character".to_owned())?;
    if characters.next().is_some() {
        return Err("key must contain exactly one character".to_owned());
    }

    state
        .keyboard
        .key_down(KeyPress {
            key: value,
            shift,
            ctrl,
        })
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn keyboard_key_up(
    state: State<'_, NativeAppState>,
    key: String,
) -> Result<(), String> {
    let mut characters = key.chars();
    let value = characters
        .next()
        .ok_or_else(|| "key must contain exactly one character".to_owned())?;
    if characters.next().is_some() {
        return Err("key must contain exactly one character".to_owned());
    }

    state
        .keyboard
        .key_up(value)
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn keyboard_release_all(state: State<'_, NativeAppState>) -> Result<(), String> {
    state
        .keyboard
        .release_all()
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn keyboard_backend_info(state: State<'_, NativeAppState>) -> (String, bool) {
    (
        state.keyboard.backend_name().to_owned(),
        state.keyboard.is_supported(),
    )
}

#[tauri::command]
fn native_app_info() -> NativeAppInfo {
    NativeAppInfo {
        version: env!("CARGO_PKG_VERSION"),
        target: std::env::consts::ARCH,
        runtime: if cfg!(target_os = "windows") {
            "WebView2 system runtime"
        } else if cfg!(target_os = "macos") {
            "WKWebView system runtime"
        } else {
            "WebKitGTK system runtime"
        },
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(NativeAppState {
            keyboard: KeyboardOutput::new(),
        })
        .invoke_handler(tauri::generate_handler![
            parse_song_text_preview,
            parse_timed_song_text_preview,
            build_timed_schedule_preview,
            keyboard_key_down,
            keyboard_key_up,
            keyboard_release_all,
            keyboard_backend_info,
            native_app_info
        ])
        .run(tauri::generate_context!())
        .expect("failed to run AstraKeys native prototype");
}

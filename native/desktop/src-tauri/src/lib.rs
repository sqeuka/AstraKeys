use astrakeys_core::{
    build_timed_playback_schedule, parse_song_text, parse_timed_note_text, NoteToken,
    ScheduledPlaybackEvent, TimedNoteEvent,
};
use serde::Serialize;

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
        .invoke_handler(tauri::generate_handler![
            parse_song_text_preview,
            parse_timed_song_text_preview,
            build_timed_schedule_preview,
            native_app_info
        ])
        .run(tauri::generate_context!())
        .expect("failed to run AstraKeys native prototype");
}

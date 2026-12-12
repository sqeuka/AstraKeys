use astrakeys_core::{parse_song_text, NoteToken};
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
            native_app_info
        ])
        .run(tauri::generate_context!())
        .expect("failed to run AstraKeys native prototype");
}

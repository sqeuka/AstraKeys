use serde::Serialize;

const ROBLOX_KEYS: &str =
    "1234567890qwertyuiopasdfghjklzxcvbnmQWERTYUIOPASDFGHJKLZXCVBNM!@#$%^&*()_-+{}:;\"'<>,.?/|\\~";

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct KeyPress {
    pub key: char,
    pub shift: bool,
    pub ctrl: bool,
}

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
#[serde(tag = "type", content = "value", rename_all = "snake_case")]
pub enum NoteToken {
    Key(KeyPress),
    Chord(Vec<KeyPress>),
    Transpose(i32),
}

#[derive(Serialize)]
struct NativeAppInfo {
    version: &'static str,
    target: &'static str,
    runtime: &'static str,
}

fn is_note_key(value: char) -> bool {
    ROBLOX_KEYS.contains(value) && value != '~'
}

fn normalize_key(value: char, ctrl: bool) -> Option<KeyPress> {
    let (key, shift) = if value.is_ascii_uppercase() {
        (value.to_ascii_lowercase(), true)
    } else {
        match value {
            '!' => ('1', true),
            '@' => ('2', true),
            '#' => ('3', true),
            '$' => ('4', true),
            '%' => ('5', true),
            '^' => ('6', true),
            '&' => ('7', true),
            '*' => ('8', true),
            '(' => ('9', true),
            ')' => ('0', true),
            '_' => ('-', true),
            '+' => ('=', true),
            '{' => ('[', true),
            '}' => (']', true),
            ':' => (';', true),
            '"' => ('\'', true),
            '<' => (',', true),
            '>' => ('.', true),
            '?' => ('/', true),
            '|' => ('\\', true),
            _ => (value, false),
        }
    };

    if is_note_key(value) {
        Some(KeyPress { key, shift, ctrl })
    } else {
        None
    }
}

/// Parse untimed QWERTY sheet notation into physical-key events.
///
/// Timed-note semantics are ported separately against the existing Python
/// golden cases so no timing behavior is silently changed in this slice.
pub fn parse_song_text(input: &str) -> Vec<NoteToken> {
    let chars: Vec<char> = input.chars().collect();
    let mut tokens = Vec::new();
    let mut index = 0;
    let mut ctrl_pending = false;

    while index < chars.len() {
        let current = chars[index];

        if current.is_whitespace() {
            index += 1;
            continue;
        }

        if current == '\u{1}' {
            let start = index + 1;
            if let Some(relative_end) = chars[start..].iter().position(|ch| *ch == '\u{2}') {
                let end = start + relative_end;
                let marker: String = chars[start..end].iter().collect();
                if let Ok(semitones) = marker.trim().parse::<i32>() {
                    tokens.push(NoteToken::Transpose(semitones.clamp(-48, 48)));
                }
                index = end + 1;
                continue;
            }

            index += 1;
            continue;
        }

        if current == '{' {
            if let Some(relative_end) = chars[index + 1..].iter().position(|ch| *ch == '}') {
                index += relative_end + 2;
            } else {
                index += 1;
            }
            continue;
        }

        if current == '[' {
            if let Some(relative_end) = chars[index + 1..].iter().position(|ch| *ch == ']') {
                let end = index + relative_end + 1;
                let mut chord = Vec::new();
                let mut modifier_pending = ctrl_pending;
                ctrl_pending = false;

                for ch in chars[index + 1..end].iter().copied() {
                    if ch.is_whitespace() {
                        continue;
                    }
                    if ch == '~' {
                        modifier_pending = true;
                        continue;
                    }
                    if let Some(key) = normalize_key(ch, modifier_pending) {
                        chord.push(key);
                        modifier_pending = false;
                    }
                }

                if !chord.is_empty() {
                    tokens.push(NoteToken::Chord(chord));
                }
                index = end + 1;
                continue;
            }

            index += 1;
            continue;
        }

        if current == '~' {
            ctrl_pending = true;
            index += 1;
            continue;
        }

        if let Some(key) = normalize_key(current, ctrl_pending) {
            tokens.push(NoteToken::Key(key));
            ctrl_pending = false;
        }
        index += 1;
    }

    tokens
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

#[cfg(test)]
mod tests {
    use super::{parse_song_text, KeyPress, NoteToken};

    fn key(value: char, shift: bool, ctrl: bool) -> NoteToken {
        NoteToken::Key(KeyPress {
            key: value,
            shift,
            ctrl,
        })
    }

    #[test]
    fn parses_single_notes_and_skips_whitespace() {
        assert_eq!(
            parse_song_text("a s d"),
            vec![
                key('a', false, false),
                key('s', false, false),
                key('d', false, false)
            ]
        );
    }

    #[test]
    fn parses_chord_and_modifier_groups_without_losing_physical_keys() {
        assert_eq!(
            parse_song_text("[d~sJG]"),
            vec![NoteToken::Chord(vec![
                KeyPress {
                    key: 'd',
                    shift: false,
                    ctrl: false,
                },
                KeyPress {
                    key: 's',
                    shift: false,
                    ctrl: true,
                },
                KeyPress {
                    key: 'j',
                    shift: true,
                    ctrl: false,
                },
                KeyPress {
                    key: 'g',
                    shift: true,
                    ctrl: false,
                },
            ])]
        );
    }

    #[test]
    fn parses_shift_symbols_and_uppercase_letters() {
        assert_eq!(
            parse_song_text("!A_"),
            vec![
                key('1', true, false),
                key('a', true, false),
                key('-', true, false)
            ]
        );
    }

    #[test]
    fn applies_ctrl_marker_to_the_next_key() {
        assert_eq!(
            parse_song_text("~s a"),
            vec![key('s', false, true), key('a', false, false)]
        );
    }

    #[test]
    fn parses_transpose_markers_and_ignores_timed_metadata() {
        assert_eq!(
            parse_song_text("\u{1}+3\u{2} a {150ms press}"),
            vec![NoteToken::Transpose(3), key('a', false, false)]
        );
    }
}

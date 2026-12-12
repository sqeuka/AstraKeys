use serde::Serialize;

pub mod timed_notes;
pub mod timed_playback;

pub use timed_notes::{parse_timed_note_text, TimedNoteAction, TimedNoteEvent, TimedNotesError};
pub use timed_playback::{
    build_timed_playback_schedule, should_wait_for_timed_event, ScheduledPlaybackEvent,
    TimedPlaybackError,
};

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
/// Timed-note semantics are intentionally kept separate so the native port can
/// be checked against AstraKeys' existing timed-playback golden cases first.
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
                    tokens.push(NoteToken::Transpose(semitones));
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
                let outer_ctrl_pending = ctrl_pending;
                let mut modifier_pending = false;
                ctrl_pending = false;

                for ch in chars[index + 1..end].iter().copied() {
                    if ch.is_whitespace() {
                        continue;
                    }
                    if ch == '~' {
                        modifier_pending = true;
                        continue;
                    }
                    if let Some(key) = normalize_key(ch, outer_ctrl_pending || modifier_pending) {
                        chord.push(key);
                        if !outer_ctrl_pending {
                            modifier_pending = false;
                        }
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

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct ModifierGroup {
    pub ctrl: bool,
    pub shift: bool,
    pub keys: Vec<KeyPress>,
}

/// Split a chord into physical modifier combinations. Groups are ordered so
/// modified notes are handled before plain keys; combined Ctrl+Shift state is
/// preserved rather than silently dropping one of its modifiers.
pub fn modifier_groups(keys: &[KeyPress]) -> Vec<ModifierGroup> {
    let mut ctrl_shift = Vec::new();
    let mut ctrl = Vec::new();
    let mut shift = Vec::new();
    let mut plain = Vec::new();

    for key in keys {
        match (key.ctrl, key.shift) {
            (true, true) => ctrl_shift.push(key.clone()),
            (true, false) => ctrl.push(key.clone()),
            (false, true) => shift.push(key.clone()),
            (false, false) => plain.push(key.clone()),
        }
    }

    [
        (true, true, ctrl_shift),
        (true, false, ctrl),
        (false, true, shift),
        (false, false, plain),
    ]
    .into_iter()
    .filter_map(|(ctrl, shift, keys)| {
        (!keys.is_empty()).then_some(ModifierGroup { ctrl, shift, keys })
    })
    .collect()
}

/// Map a QWERTY piano character to its MIDI note number.
/// Uppercase letters and the number-row sharp aliases add one semitone.
pub fn key_to_midi(value: char) -> Option<u8> {
    let (key, sharp) = match value {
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
        'A'..='Z' => (value.to_ascii_lowercase(), true),
        _ => (value, false),
    };

    let base = match key {
        '1' => 36,
        '2' => 38,
        '3' => 40,
        '4' => 41,
        '5' => 43,
        '6' => 45,
        '7' => 47,
        '8' => 48,
        '9' => 50,
        '0' => 52,
        'q' => 53,
        'w' => 55,
        'e' => 57,
        'r' => 59,
        't' => 60,
        'y' => 62,
        'u' => 64,
        'i' => 65,
        'o' => 67,
        'p' => 69,
        'a' => 71,
        's' => 72,
        'd' => 74,
        'f' => 76,
        'g' => 77,
        'h' => 79,
        'j' => 81,
        'k' => 83,
        'l' => 84,
        'z' => 86,
        'x' => 88,
        'c' => 89,
        'v' => 91,
        'b' => 93,
        'n' => 95,
        'm' => 96,
        _ => return None,
    };

    Some(base + u8::from(sharp))
}

#[cfg(test)]
mod tests {
    use super::{
        key_to_midi, modifier_groups, parse_song_text, KeyPress, ModifierGroup, NoteToken,
    };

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
    fn ctrl_marker_before_a_chord_applies_to_every_note() {
        assert_eq!(
            parse_song_text("~[dJG]"),
            vec![NoteToken::Chord(vec![
                KeyPress {
                    key: 'd',
                    shift: false,
                    ctrl: true,
                },
                KeyPress {
                    key: 'j',
                    shift: true,
                    ctrl: true,
                },
                KeyPress {
                    key: 'g',
                    shift: true,
                    ctrl: true,
                },
            ])]
        );
    }

    #[test]
    fn ctrl_marker_inside_a_chord_applies_to_only_the_next_note() {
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
    fn modifier_groups_play_ctrl_before_shift_before_plain() {
        let keys = [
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
        ];

        assert_eq!(
            modifier_groups(&keys),
            vec![
                ModifierGroup {
                    ctrl: true,
                    shift: false,
                    keys: vec![keys[1].clone()],
                },
                ModifierGroup {
                    ctrl: false,
                    shift: true,
                    keys: vec![keys[2].clone(), keys[3].clone()],
                },
                ModifierGroup {
                    ctrl: false,
                    shift: false,
                    keys: vec![keys[0].clone()],
                },
            ]
        );
    }

    #[test]
    fn modifier_groups_preserve_combined_ctrl_and_shift_state() {
        let keys = [KeyPress {
            key: 'a',
            shift: true,
            ctrl: true,
        }];

        assert_eq!(
            modifier_groups(&keys),
            vec![ModifierGroup {
                ctrl: true,
                shift: true,
                keys: vec![keys[0].clone()],
            }]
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

    #[test]
    fn maps_qwerty_keys_to_midi_and_applies_sharps() {
        assert_eq!(key_to_midi('t'), Some(60));
        assert_eq!(key_to_midi('T'), Some(61));
        assert_eq!(key_to_midi('!'), Some(37));
        assert_eq!(key_to_midi('['), None);
    }
}

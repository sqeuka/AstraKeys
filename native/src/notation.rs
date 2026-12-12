//! Virtual Piano notation and key mapping.
//!
//! Keep these rules compatible with astrakeys_core.notes. This module has no
//! GUI, OS, MIDI, audio, or keyboard-hook dependencies.

pub const TIMED_MARKER: &str = "\x03TIMED\x03";
pub const TRANSPOSE_START: char = 1 as char;
pub const TRANSPOSE_END: char = 2 as char;

pub const ROBLOX_KEYS: &str =
    "1234567890qwertyuiopasdfghjklzxcvbnmQWERTYUIOPASDFGHJKLZXCVBNM!@#$%^&*()_-+{}:;\"'<>,.?/|\\~";

pub fn is_valid_key(key: char) -> bool {
    ROBLOX_KEYS.contains(key)
}

pub fn get_keyboard_parts(key: char) -> (char, bool) {
    if key.is_ascii_uppercase() {
        return (key.to_ascii_lowercase(), true);
    }
    let base = match key {
        '!' => '1',
        '@' => '2',
        '#' => '3',
        '$' => '4',
        '%' => '5',
        '^' => '6',
        '&' => '7',
        '*' => '8',
        '(' => '9',
        ')' => '0',
        '_' => '-',
        '+' => '=',
        '{' => '[',
        '}' => ']',
        ':' => ';',
        '"' => '\'',
        '<' => ',',
        '>' => '.',
        '?' => '/',
        '|' => '\\',
        '~' => '\x60',
        _ => key,
    };
    (base, base != key)
}

pub fn key_to_midi(key: char) -> Option<i32> {
    let (base_key, sharp) = match key {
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
        value if value.is_ascii_uppercase() => (value.to_ascii_lowercase(), true),
        value => (value, false),
    };
    let base = match base_key {
        '1' => 36, '2' => 38, '3' => 40, '4' => 41, '5' => 43,
        '6' => 45, '7' => 47, '8' => 48, '9' => 50, '0' => 52,
        'q' => 53, 'w' => 55, 'e' => 57, 'r' => 59, 't' => 60,
        'y' => 62, 'u' => 64, 'i' => 65, 'o' => 67, 'p' => 69,
        'a' => 71, 's' => 72, 'd' => 74, 'f' => 76, 'g' => 77,
        'h' => 79, 'j' => 81, 'k' => 83, 'l' => 84, 'z' => 86,
        'x' => 88, 'c' => 89, 'v' => 91, 'b' => 93, 'n' => 95,
        'm' => 96,
        _ => return None,
    };
    Some(base + if sharp { 1 } else { 0 })
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ParsedPlaybackChord {
    pub chord: Vec<char>,
    pub no_ctrl: Vec<char>,
    pub with_ctrl: Vec<char>,
    pub next_index: usize,
    pub ctrl_pending: bool,
}

pub fn parse_playback_chord(
    song: &str,
    index: usize,
    mut ctrl_pending: bool,
) -> ParsedPlaybackChord {
    let chars: Vec<char> = song.chars().collect();
    if index >= chars.len() {
        return ParsedPlaybackChord {
            chord: Vec::new(),
            no_ctrl: Vec::new(),
            with_ctrl: Vec::new(),
            next_index: index,
            ctrl_pending,
        };
    }

    let current = chars[index];
    let mut no_ctrl = Vec::new();
    let mut with_ctrl = Vec::new();
    let chord;
    let next_index;

    if current == '[' {
        let closing = chars[index + 1..]
            .iter()
            .position(|value| *value == ']')
            .map(|offset| index + 1 + offset);
        if let Some(end) = closing {
            let raw: Vec<char> = chars[index + 1..end]
                .iter()
                .copied()
                .filter(|value| !value.is_whitespace())
                .collect();
            let was_pending = ctrl_pending;
            ctrl_pending = false;
            if was_pending {
                with_ctrl.extend(
                    raw.into_iter()
                        .filter(|value| *value != '~' && is_valid_key(*value)),
                );
            } else {
                let mut pending = false;
                for value in raw {
                    if value == '~' {
                        pending = true;
                        continue;
                    }
                    if !is_valid_key(value) {
                        continue;
                    }
                    if pending {
                        with_ctrl.push(value);
                        pending = false;
                    } else {
                        no_ctrl.push(value);
                    }
                }
            }
            chord = no_ctrl.iter().chain(with_ctrl.iter()).copied().collect();
            next_index = end + 1;
        } else {
            chord = vec![current];
            no_ctrl = chord.clone();
            next_index = index + 1;
            // Keep the pending marker unchanged for an incomplete chord.
        }
    } else {
        let was_pending = ctrl_pending;
        ctrl_pending = false;
        if is_valid_key(current) {
            chord = vec![current];
            if was_pending {
                with_ctrl.push(current);
            } else {
                no_ctrl.push(current);
            }
        } else {
            chord = Vec::new();
        }
        next_index = index + 1;
    }

    ParsedPlaybackChord {
        chord,
        no_ctrl,
        with_ctrl,
        next_index,
        ctrl_pending,
    }
}

fn is_numeric_time(value: &str) -> bool {
    if value.is_empty() {
        return false;
    }
    let mut dot_seen = false;
    let mut digit_seen = false;
    for ch in value.chars() {
        if ch.is_ascii_digit() {
            digit_seen = true;
        } else if ch == '.' && !dot_seen {
            dot_seen = true;
        } else {
            return false;
        }
    }
    digit_seen
        && (!dot_seen
            || value
                .chars()
                .last()
                .is_some_and(|ch| ch.is_ascii_digit()))
}

fn has_timed_token_before(chars: &[char], brace_index: usize) -> bool {
    let mut end = brace_index;
    while end > 0 && chars[end - 1].is_whitespace() {
        end -= 1;
    }
    if end == 0 {
        return false;
    }
    if chars[end - 1] == ']' {
        return (0..end - 1).rev().any(|idx| chars[idx] == '[');
    }
    let mut start = end;
    while start > 0 && !chars[start - 1].is_whitespace() && chars[start - 1] != '{' {
        start -= 1;
    }
    start < end
}

pub fn is_timed_note_text(text: &str) -> bool {
    if text.is_empty() {
        return false;
    }
    let chars: Vec<char> = text.chars().collect();
    for (open, ch) in chars.iter().enumerate() {
        if *ch != '{' || !has_timed_token_before(&chars, open) {
            continue;
        }
        let Some(close_offset) = chars[open + 1..].iter().position(|value| *value == '}') else {
            continue;
        };
        let close = open + 1 + close_offset;
        let inside: String = chars[open + 1..close].iter().collect();
        let fields: Vec<&str> = inside.split_whitespace().collect();
        let (time_value, unit, action) = match fields.as_slice() {
            [time_with_unit, action] => {
                if time_with_unit.len() >= 2
                    && time_with_unit[time_with_unit.len() - 2..].eq_ignore_ascii_case("ms")
                {
                    (&time_with_unit[..time_with_unit.len() - 2], "ms", *action)
                } else if time_with_unit.len() >= 1
                    && time_with_unit[time_with_unit.len() - 1..].eq_ignore_ascii_case("g")
                {
                    (&time_with_unit[..time_with_unit.len() - 1], "g", *action)
                } else {
                    continue;
                }
            }
            [time, unit, action] => (*time, *unit, *action),
            _ => continue,
        };
        let unit_ok = unit.eq_ignore_ascii_case("ms") || unit.eq_ignore_ascii_case("g");
        let action_ok = action.eq_ignore_ascii_case("press") || action.eq_ignore_ascii_case("release");
        if unit_ok && action_ok && is_numeric_time(time_value) {
            return true;
        }
    }
    false
}

fn preprocess_transpose(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let target: Vec<char> = "transpose".chars().collect();
    let mut output = String::new();
    let mut i = 0;
    while i < chars.len() {
        let matches_word = i + target.len() <= chars.len()
            && chars[i..i + target.len()]
                .iter()
                .zip(target.iter())
                .all(|(left, right)| left.eq_ignore_ascii_case(right));
        if !matches_word {
            output.push(chars[i]);
            i += 1;
            continue;
        }

        let mut cursor = i + target.len();
        let whitespace_start = cursor;
        while cursor < chars.len() && chars[cursor].is_whitespace() {
            cursor += 1;
        }
        if cursor == whitespace_start
            || cursor + 2 > chars.len()
            || !chars[cursor].eq_ignore_ascii_case(&'b')
            || !chars[cursor + 1].eq_ignore_ascii_case(&'y')
        {
            output.push(chars[i]);
            i += 1;
            continue;
        }
        cursor += 2;
        while cursor < chars.len() && chars[cursor].is_whitespace() {
            cursor += 1;
        }
        if cursor >= chars.len() || chars[cursor] != ':' {
            output.push(chars[i]);
            i += 1;
            continue;
        }
        cursor += 1;
        while cursor < chars.len() && chars[cursor].is_whitespace() {
            cursor += 1;
        }
        let number_start = cursor;
        if cursor < chars.len() && (chars[cursor] == '+' || chars[cursor] == '-') {
            cursor += 1;
        }
        let digits_start = cursor;
        while cursor < chars.len() && chars[cursor].is_ascii_digit() {
            cursor += 1;
        }
        if cursor == digits_start {
            output.push(chars[i]);
            i += 1;
            continue;
        }
        let number: String = chars[number_start..cursor].iter().collect();
        let Ok(parsed) = number.parse::<i32>() else {
            output.push(chars[i]);
            i += 1;
            continue;
        };
        output.push(TRANSPOSE_START);
        output.push_str(&parsed.to_string());
        output.push(TRANSPOSE_END);
        i = cursor;
    }
    output
}

pub fn sanitize_note_text(song: &str) -> String {
    if song.is_empty() {
        return song.to_owned();
    }
    if song.starts_with(TIMED_MARKER) {
        return song.to_owned();
    }
    let processed = preprocess_transpose(song);
    if is_timed_note_text(&processed) {
        return format!("{TIMED_MARKER}{processed}");
    }
    let allowed_extra = [' ', '\t', '\r', '[', ']', TRANSPOSE_START, TRANSPOSE_END];
    processed
        .chars()
        .filter(|ch| {
            (ROBLOX_KEYS.contains(*ch) || allowed_extra.contains(ch)) && *ch != '\''
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn single_note_assigns_pending_ctrl_to_that_note() {
        let parsed = parse_playback_chord("q", 0, true);
        assert_eq!(parsed.chord, vec!['q']);
        assert!(parsed.no_ctrl.is_empty());
        assert_eq!(parsed.with_ctrl, vec!['q']);
        assert_eq!(parsed.next_index, 1);
        assert!(!parsed.ctrl_pending);
    }

    #[test]
    fn internal_ctrl_marker_applies_only_to_next_valid_chord_note() {
        let parsed = parse_playback_chord("[q~we]", 0, false);
        assert_eq!(parsed.chord, vec!['q', 'e', 'w']);
        assert_eq!(parsed.no_ctrl, vec!['q', 'e']);
        assert_eq!(parsed.with_ctrl, vec!['w']);
        assert_eq!(parsed.next_index, 6);
        assert!(!parsed.ctrl_pending);
    }

    #[test]
    fn pending_ctrl_before_chord_applies_to_every_valid_note() {
        let parsed = parse_playback_chord("[q~we]", 0, true);
        assert_eq!(parsed.chord, vec!['q', 'w', 'e']);
        assert!(parsed.no_ctrl.is_empty());
        assert_eq!(parsed.with_ctrl, vec!['q', 'w', 'e']);
        assert_eq!(parsed.next_index, 6);
        assert!(!parsed.ctrl_pending);
    }

    #[test]
    fn incomplete_chord_keeps_pending_ctrl_marker() {
        let parsed = parse_playback_chord("[q~we", 0, true);
        assert_eq!(parsed.chord, vec!['[']);
        assert_eq!(parsed.no_ctrl, vec!['[']);
        assert!(parsed.with_ctrl.is_empty());
        assert_eq!(parsed.next_index, 1);
        assert!(parsed.ctrl_pending);
    }

    #[test]
    fn invalid_character_consumes_pending_ctrl_marker() {
        let parsed = parse_playback_chord("é", 0, true);
        assert!(parsed.chord.is_empty());
        assert_eq!(parsed.next_index, 1);
        assert!(!parsed.ctrl_pending);
    }

    #[test]
    fn out_of_range_index_preserves_pending_ctrl_marker() {
        let parsed = parse_playback_chord("q", 5, true);
        assert!(parsed.chord.is_empty());
        assert_eq!(parsed.next_index, 5);
        assert!(parsed.ctrl_pending);
    }

    #[test]
    fn shifted_symbols_and_midi_mapping_match_existing_qwerty_layout() {
        assert_eq!(get_keyboard_parts('!'), ('1', true));
        assert_eq!(get_keyboard_parts('Q'), ('q', true));
        assert_eq!(get_keyboard_parts('q'), ('q', false));
        assert_eq!(key_to_midi('q'), Some(53));
        assert_eq!(key_to_midi('Q'), Some(54));
        assert_eq!(key_to_midi('!'), Some(37));
        assert_eq!(key_to_midi('é'), None);
    }

    #[test]
    fn sanitizer_preserves_timed_text_and_transpose_markers() {
        let timed = "q {0ms press} q {120ms release}";
        assert_eq!(sanitize_note_text(timed), format!("{TIMED_MARKER}{timed}"));
        assert!(is_timed_note_text("q {1.5ms press}"));
        assert!(is_timed_note_text("q {1.5 ms release}"));
        assert!(is_timed_note_text("[qw] {12g press}"));
        assert!(!is_timed_note_text("q {12ticks press}"));
        let transpose = "Transpose by: +2 q";
        assert_eq!(
            sanitize_note_text(transpose),
            format!("{TRANSPOSE_START}2{TRANSPOSE_END} q")
        );
    }

    #[test]
    fn sanitizer_filters_invalid_chars_and_removes_single_quote() {
        assert_eq!(sanitize_note_text("qwe test!\n"), "qwe test!");
        assert_eq!(sanitize_note_text("qwe'test"), "qwetest");
    }
}

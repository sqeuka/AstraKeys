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
            let mut seen = std::collections::HashSet::new();
            if was_pending {
                for value in raw {
                    if value != '~' && is_valid_key(value) && seen.insert(value) {
                        with_ctrl.push(value);
                    }
                }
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
                    if !seen.insert(value) {
                        // A duplicate valid key still consumes the pending
                        // one-key Ctrl marker, matching Trainer extraction.
                        pending = false;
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


pub const TIMED_GRID_STEP_MS: f64 = 0.1;
pub const MAX_TIMED_EVENT_MS: f64 = 24.0 * 60.0 * 60.0 * 1000.0;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TimedAction {
    Press,
    Release,
}

#[derive(Debug, Clone, PartialEq)]
pub struct TimedEvent {
    pub time_seconds: f64,
    pub key: String,
    pub action: TimedAction,
    pub ctrl: bool,
    /// Absolute in-game transpose target, carried as a control event.
    pub transpose_target: Option<i32>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TimedParseError {
    InvalidDefaultTiming,
}

#[derive(Debug, Clone)]
struct TimedToken {
    keys: String,
    time_ms: Option<f64>,
    action: Option<TimedAction>,
    ctrl: bool,
}

fn skip_whitespace(chars: &[char], mut index: usize) -> usize {
    while index < chars.len() && chars[index].is_whitespace() {
        index += 1;
    }
    index
}

fn parse_time_annotation(
    chars: &[char],
    open_brace: usize,
) -> Option<(f64, TimedAction, usize)> {
    if chars.get(open_brace) != Some(&'{') {
        return None;
    }

    let mut cursor = skip_whitespace(chars, open_brace + 1);
    let number_start = cursor;
    while cursor < chars.len() && chars[cursor].is_ascii_digit() {
        cursor += 1;
    }
    if cursor == number_start {
        return None;
    }

    if cursor < chars.len() && chars[cursor] == '.' {
        cursor += 1;
        let fraction_start = cursor;
        while cursor < chars.len() && chars[cursor].is_ascii_digit() {
            cursor += 1;
        }
        if cursor == fraction_start {
            return None;
        }
    }

    let number_text: String = chars[number_start..cursor].iter().collect();
    let mut value_ms = number_text.parse::<f64>().unwrap_or(f64::INFINITY);

    cursor = skip_whitespace(chars, cursor);
    let unit_multiplier = if cursor + 2 <= chars.len()
        && chars[cursor].eq_ignore_ascii_case(&'m')
        && chars[cursor + 1].eq_ignore_ascii_case(&'s')
    {
        cursor += 2;
        1.0
    } else if cursor < chars.len() && chars[cursor].eq_ignore_ascii_case(&'g') {
        cursor += 1;
        TIMED_GRID_STEP_MS
    } else {
        return None;
    };
    value_ms *= unit_multiplier;

    let after_unit = cursor;
    cursor = skip_whitespace(chars, cursor);
    if cursor == after_unit {
        return None;
    }

    let action_start = cursor;
    while cursor < chars.len()
        && !chars[cursor].is_whitespace()
        && chars[cursor] != '}'
    {
        cursor += 1;
    }
    let action_text: String = chars[action_start..cursor].iter().collect();
    let action = if action_text.eq_ignore_ascii_case("press") {
        TimedAction::Press
    } else if action_text.eq_ignore_ascii_case("release") {
        TimedAction::Release
    } else {
        return None;
    };

    cursor = skip_whitespace(chars, cursor);
    if chars.get(cursor) != Some(&'}') {
        return None;
    }

    Some((value_ms, action, cursor + 1))
}

fn extract_timed_tokens(text: &str) -> Vec<TimedToken> {
    let chars: Vec<char> = text.chars().collect();
    let mut tokens = Vec::new();
    let mut index = 0;
    let mut ctrl_pending = false;

    while index < chars.len() {
        if chars[index].is_whitespace() || chars[index] == '{' || chars[index] == '}' {
            index += 1;
            continue;
        }

        let start = index;
        let token_end;
        if chars[index] == '[' {
            let close = chars[index + 1..]
                .iter()
                .position(|value| *value == ']')
                .map(|offset| index + 1 + offset);
            if let Some(end) = close.filter(|end| *end > index + 1) {
                token_end = end + 1;
                index = token_end;
            } else {
                while index < chars.len()
                    && !chars[index].is_whitespace()
                    && chars[index] != '{'
                    && chars[index] != '}'
                {
                    index += 1;
                }
                token_end = index;
            }
        } else {
            while index < chars.len()
                && !chars[index].is_whitespace()
                && chars[index] != '{'
                && chars[index] != '}'
            {
                index += 1;
            }
            token_end = index;
        }

        if token_end <= start {
            index = start + 1;
            continue;
        }

        let mut raw: String = chars[start..token_end].iter().collect();
        if raw.contains('~') {
            ctrl_pending = true;
            raw.retain(|ch| ch != '~');
            raw = raw.trim().to_owned();
            if raw.is_empty() {
                continue;
            }
        }

        let note_chars: Vec<char> = if raw.starts_with('[') && raw.ends_with(']') {
            raw[1..raw.len() - 1]
                .chars()
                .filter(|ch| !ch.is_whitespace())
                .collect()
        } else {
            raw.chars().collect()
        };
        let keys: String = note_chars.into_iter().filter(|ch| is_valid_key(*ch)).collect();
        if keys.is_empty() {
            continue;
        }

        let mut time_annotation = None;
        let annotation_start = skip_whitespace(&chars, token_end);
        if annotation_start < chars.len() && chars[annotation_start] == '{' {
            time_annotation = parse_time_annotation(&chars, annotation_start);
        }

        let (time_ms, action) = if let Some((time, action, annotation_end)) = time_annotation {
            index = annotation_end;
            if !time.is_finite() || time < 0.0 || time > MAX_TIMED_EVENT_MS {
                // A syntactically valid but out-of-range event is discarded.
                // Its pending Ctrl marker remains available for the next token.
                continue;
            }
            (Some(time), Some(action))
        } else {
            index = token_end;
            (None, None)
        };

        let is_chord = keys.chars().count() > 1;
        let ctrl = if ctrl_pending && !is_chord {
            true
        } else {
            false
        };
        if ctrl_pending {
            ctrl_pending = false;
        }

        tokens.push(TimedToken {
            keys,
            time_ms,
            action,
            ctrl,
        });
    }

    tokens
}

fn round_seconds(value_ms: f64) -> f64 {
    (value_ms / 1000.0 * 10_000.0).round() / 10_000.0
}

fn same_note_keys(left: &str, right: &str) -> bool {
    let mut left_keys: Vec<char> = left.chars().collect();
    let mut right_keys: Vec<char> = right.chars().collect();
    left_keys.sort_unstable();
    right_keys.sort_unstable();
    left_keys == right_keys
}

pub fn parse_timed_note_text(
    text: &str,
    default_gap_ms: f64,
    hold_ms: f64,
) -> Result<Option<Vec<TimedEvent>>, TimedParseError> {
    parse_timed_note_text_with_sort(text, default_gap_ms, hold_ms, true)
}

/// Parse timed notes while preserving the original textual press/release order.
/// The event timestamps are still parsed, but are not used to reorder events.
/// This is used by pedal-driven playback, where the pedal controls note edges.
pub fn parse_timed_note_text_preserving_source_order(
    text: &str,
    default_gap_ms: f64,
    hold_ms: f64,
) -> Result<Option<Vec<TimedEvent>>, TimedParseError> {
    parse_timed_note_text_with_sort(text, default_gap_ms, hold_ms, false)
}

fn parse_timed_note_text_with_sort(
    text: &str,
    default_gap_ms: f64,
    hold_ms: f64,
    sort_by_time: bool,
) -> Result<Option<Vec<TimedEvent>>, TimedParseError> {
    if text.is_empty() {
        return Ok(None);
    }
    if !default_gap_ms.is_finite()
        || !hold_ms.is_finite()
        || default_gap_ms <= 0.0
        || hold_ms <= 0.0
        || default_gap_ms > MAX_TIMED_EVENT_MS
        || hold_ms > MAX_TIMED_EVENT_MS
    {
        return Err(TimedParseError::InvalidDefaultTiming);
    }

    let source = text.strip_prefix(TIMED_MARKER).unwrap_or(text);
    let tokens = extract_timed_tokens(source);
    if tokens.is_empty() {
        return Ok(None);
    }

    let count = tokens.len();
    let anchors: Vec<usize> = tokens
        .iter()
        .enumerate()
        .filter_map(|(index, token)| token.time_ms.map(|_| index))
        .collect();
    let mut times = vec![0.0; count];

    if anchors.is_empty() {
        for (index, time) in times.iter_mut().enumerate() {
            *time = index as f64 * default_gap_ms;
        }
    } else {
        for &index in &anchors {
            times[index] = tokens[index].time_ms.unwrap_or(0.0);
        }

        let first = anchors[0];
        if first > 0 {
            if times[first] <= 0.0 {
                for index in 0..first {
                    times[index] =
                        (times[first] - (first - index) as f64 * default_gap_ms).max(0.0);
                }
            } else {
                let step = times[first] / first as f64;
                for index in 0..first {
                    times[index] = step * index as f64;
                }
            }
        }

        for pair in anchors.windows(2) {
            let start = pair[0];
            let end = pair[1];
            let span = end - start;
            if span > 0 {
                let step = (times[end] - times[start]) / span as f64;
                for offset in 1..span {
                    times[start + offset] = times[start] + step * offset as f64;
                }
            }
        }

        let last = *anchors.last().unwrap_or(&0);
        let mut rate = if anchors.len() >= 2 {
            let before = anchors[anchors.len() - 2];
            let span = last - before;
            if span > 0 {
                (times[last] - times[before]) / span as f64
            } else {
                default_gap_ms
            }
        } else {
            default_gap_ms
        };
        if rate <= 0.0 {
            rate = default_gap_ms;
        }
        for index in (last + 1)..count {
            times[index] = times[last] + rate * (index - last) as f64;
        }
    }

    // Pair overlapping same-chord presses with explicit releases in FIFO
    // order. A later press of the same pitch is a new note instance, not a
    // reason to invent an early release for the earlier instance.
    let mut explicit_release_for_press = vec![false; count];
    if sort_by_time {
        let mut active_presses = std::collections::HashMap::<
            String,
            std::collections::VecDeque<usize>,
        >::new();
        for (index, token) in tokens.iter().enumerate() {
            let mut signature_chars: Vec<char> = token.keys.chars().collect();
            signature_chars.sort_unstable();
            let signature: String = signature_chars.into_iter().collect();
            if token.action == Some(TimedAction::Release) {
                if let Some(press_index) = active_presses
                    .get_mut(&signature)
                    .and_then(std::collections::VecDeque::pop_front)
                {
                    explicit_release_for_press[press_index] = true;
                }
            } else {
                active_presses.entry(signature).or_default().push_back(index);
            }
        }
    }

    let mut events = Vec::new();
    for index in 0..count {
        let time_ms = times[index].clamp(0.0, MAX_TIMED_EVENT_MS);
        let token = &tokens[index];
        if token.action == Some(TimedAction::Release) {
            events.push(TimedEvent {
                time_seconds: round_seconds(time_ms),
                key: token.keys.clone(),
                action: TimedAction::Release,
                ctrl: token.ctrl,
                transpose_target: None,
            });
            continue;
        }

        events.push(TimedEvent {
            time_seconds: round_seconds(time_ms),
            key: token.keys.clone(),
            action: TimedAction::Press,
            ctrl: token.ctrl,
            transpose_target: None,
        });

        let has_explicit_release = if sort_by_time {
            explicit_release_for_press[index]
        } else {
            // Pedal mode intentionally preserves legacy source-edge order.
            // Keep its local auto-release behavior instead of time-pairing.
            let mut matched = false;
            for next in tokens.iter().skip(index + 1) {
                if !same_note_keys(&token.keys, &next.keys) {
                    continue;
                }
                if next.action == Some(TimedAction::Release) {
                    matched = true;
                    break;
                }
                if next.action.is_none() || next.action == Some(TimedAction::Press) {
                    break;
                }
            }
            matched
        };

        if !has_explicit_release {
            events.push(TimedEvent {
                time_seconds: round_seconds((time_ms + hold_ms).min(MAX_TIMED_EVENT_MS)),
                key: token.keys.clone(),
                action: TimedAction::Release,
                ctrl: token.ctrl,
                transpose_target: None,
            });
        }
    }

    if sort_by_time {
        events.sort_by(|left, right| {
            left.time_seconds
                .partial_cmp(&right.time_seconds)
                .unwrap_or(std::cmp::Ordering::Equal)
        });
    }
    Ok(Some(events))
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
    fn ctrl_marker_is_consumed_by_duplicate_chord_key() {
        let parsed = parse_playback_chord("[q~qw]", 0, false);
        assert_eq!(parsed.chord, vec!['q', 'w']);
        assert_eq!(parsed.no_ctrl, vec!['q', 'w']);
        assert!(parsed.with_ctrl.is_empty());
        assert_eq!(parsed.next_index, 6);
    }

    #[test]
    fn duplicate_keys_are_deduplicated_when_ctrl_applies_to_whole_chord() {
        let parsed = parse_playback_chord("[qqw]", 0, true);
        assert_eq!(parsed.chord, vec!['q', 'w']);
        assert!(parsed.no_ctrl.is_empty());
        assert_eq!(parsed.with_ctrl, vec!['q', 'w']);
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
    fn timed_parser_preserves_explicit_press_and_release_events() {
        let events = parse_timed_note_text(
            "q {0ms press} q {120ms release}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();
        assert_eq!(events.len(), 2);
        assert_eq!(events[0].action, TimedAction::Press);
        assert_eq!(events[1].action, TimedAction::Release);
        assert_eq!(events[0].time_seconds, 0.0);
        assert_eq!(events[1].time_seconds, 0.12);
        assert_eq!(events[0].key, "q");
    }

    #[test]
    fn timed_source_order_parser_keeps_text_order_when_timestamps_are_out_of_order() {
        let events = parse_timed_note_text_preserving_source_order(
            "q {500ms press} q {100ms release} w {300ms press} w {200ms release}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();

        assert_eq!(
            events
                .iter()
                .map(|event| (event.key.as_str(), event.action))
                .collect::<Vec<_>>(),
            vec![
                ("q", TimedAction::Press),
                ("q", TimedAction::Release),
                ("w", TimedAction::Press),
                ("w", TimedAction::Release),
            ]
        );
    }

    #[test]
    fn timed_parser_pairs_overlapping_same_key_presses_with_releases_fifo() {
        let events = parse_timed_note_text(
            "q {0ms press} q {100ms press} q {200ms release} q {300ms release}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();

        assert_eq!(
            events
                .iter()
                .map(|event| (event.time_seconds, event.key.as_str(), event.action))
                .collect::<Vec<_>>(),
            vec![
                (0.0, "q", TimedAction::Press),
                (0.1, "q", TimedAction::Press),
                (0.2, "q", TimedAction::Release),
                (0.3, "q", TimedAction::Release),
            ]
        );
    }

    #[test]
    fn timed_parser_synthesizes_release_only_for_unmatched_overlapping_press() {
        let events = parse_timed_note_text(
            "q {0ms press} q {100ms press} q {200ms release}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();

        assert_eq!(
            events
                .iter()
                .map(|event| (event.time_seconds, event.key.as_str(), event.action))
                .collect::<Vec<_>>(),
            vec![
                (0.0, "q", TimedAction::Press),
                (0.1, "q", TimedAction::Press),
                (0.2, "q", TimedAction::Release),
                (0.22, "q", TimedAction::Release),
            ]
        );
    }

    #[test]
    fn timed_parser_does_not_release_a_whole_chord_for_a_partial_release() {
        let events = parse_timed_note_text(
            "[qwe] {0ms press} [qw] {300ms release}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();

        assert_eq!(
            events
                .iter()
                .filter(|event| event.action == TimedAction::Release && event.key == "qwe")
                .count(),
            1
        );
        assert_eq!(
            events
                .iter()
                .filter(|event| event.action == TimedAction::Release && event.key == "qw")
                .count(),
            1
        );
        assert_eq!(events[0].action, TimedAction::Press);
        assert_eq!(events[0].key, "qwe");
        assert_eq!(events[1].action, TimedAction::Release);
        assert_eq!(events[1].key, "qwe");
        assert_eq!(events[2].action, TimedAction::Release);
        assert_eq!(events[2].key, "qw");
    }

    #[test]
    fn timed_parser_does_not_synthesize_duplicate_for_full_chord_release() {
        let events = parse_timed_note_text(
            "[qwe] {0ms press} [qwe] {300ms release}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();

        assert_eq!(events.len(), 2);
        assert_eq!(events[0].action, TimedAction::Press);
        assert_eq!(events[1].action, TimedAction::Release);
        assert_eq!(events[1].key, "qwe");
        assert_eq!(events[1].time_seconds, 0.3);
    }

    #[test]
    fn timed_parser_converts_grid_cells_and_interpolates_missing_times() {
        let events = parse_timed_note_text(
            "q w {10g press} e r {30g press}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();
        let press_times: Vec<f64> = events
            .iter()
            .filter(|event| event.action == TimedAction::Press)
            .map(|event| event.time_seconds)
            .collect();
        assert_eq!(press_times, vec![0.0, 0.001, 0.002, 0.003]);
    }

    #[test]
    fn timed_parser_synthesizes_release_when_no_matching_release_exists() {
        let events = parse_timed_note_text("q {0ms press}", 150.0, 120.0)
            .unwrap()
            .unwrap();
        assert_eq!(events.len(), 2);
        assert_eq!(events[0].action, TimedAction::Press);
        assert_eq!(events[1].action, TimedAction::Release);
        assert_eq!(events[1].time_seconds, 0.12);
    }

    #[test]
    fn timed_parser_keeps_modifier_markers_scoped_to_single_notes() {
        let events = parse_timed_note_text(
            "~q {0ms press} q {100ms release} [~we] {150ms press}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();
        let q_press = events.iter().find(|event| event.key == "q" && event.action == TimedAction::Press).unwrap();
        let chord_press = events.iter().find(|event| event.key == "we" && event.action == TimedAction::Press).unwrap();
        assert!(q_press.ctrl);
        assert!(!chord_press.ctrl);
    }

    #[test]
    fn timed_parser_interpolates_between_explicit_anchors_and_sorts_stably() {
        let events = parse_timed_note_text(
            "q {100ms press} w {100ms press} q {200ms release}",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();
        assert_eq!(events[0].key, "q");
        assert_eq!(events[0].action, TimedAction::Press);
        assert_eq!(events[1].key, "w");
        assert_eq!(events[1].action, TimedAction::Press);
        assert_eq!(events[0].time_seconds, 0.1);
        assert_eq!(events[1].time_seconds, 0.1);
    }

    #[test]
    fn timed_parser_rejects_invalid_default_timing_and_empty_input_is_none() {
        assert_eq!(parse_timed_note_text("", 0.0, 0.0).unwrap(), None);
        assert_eq!(
            parse_timed_note_text("q", 0.0, 120.0),
            Err(TimedParseError::InvalidDefaultTiming)
        );
        assert_eq!(
            parse_timed_note_text("q", 150.0, f64::INFINITY),
            Err(TimedParseError::InvalidDefaultTiming)
        );
    }

    #[test]
    fn sanitizer_filters_invalid_chars_and_removes_single_quote() {
        assert_eq!(sanitize_note_text("qwe test!\n"), "qwe test!");
        assert_eq!(sanitize_note_text("qwe'test"), "qwetest");
    }
}

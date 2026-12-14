use serde::Serialize;
use std::fmt;

pub const TIMED_GRID_STEP_MS: f64 = 0.1;
pub const MAX_TIMED_EVENT_MS: f64 = 86_400_000.0;

const ROBLOX_KEYS: &str =
    "1234567890qwertyuiopasdfghjklzxcvbnmQWERTYUIOPASDFGHJKLZXCVBNM!@#$%^&*()_-+{}:;\"'<>,.?/|\\~";

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TimedNoteAction {
    Press,
    Release,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct TimedNoteEvent {
    pub time: f64,
    pub key: String,
    pub action: TimedNoteAction,
    pub ctrl: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TimedNotesError {
    InvalidDefaultGap,
    InvalidHold,
}

impl fmt::Display for TimedNotesError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("default_gap_ms and hold_ms must be finite positive numbers")
    }
}

impl std::error::Error for TimedNotesError {}

#[derive(Clone, Debug)]
struct ParsedToken {
    keys: String,
    time_ms: Option<f64>,
    action: TimedNoteAction,
    ctrl: bool,
}

enum AnnotationParse {
    NoMatch,
    InvalidValue { next_index: usize },
    Valid {
        milliseconds: f64,
        action: TimedNoteAction,
        next_index: usize,
    },
}

fn skip_whitespace(chars: &[char], mut index: usize) -> usize {
    while index < chars.len() && chars[index].is_whitespace() {
        index += 1;
    }
    index
}

fn next_token_end(chars: &[char], start: usize) -> usize {
    if chars[start] == '[' {
        if let Some(relative_end) = chars[start + 1..].iter().position(|ch| *ch == ']') {
            let end = start + relative_end + 1;
            if end > start + 1 {
                return end + 1;
            }
        }
    }

    let mut end = start;
    while end < chars.len()
        && !chars[end].is_whitespace()
        && chars[end] != '{'
        && chars[end] != '}'
    {
        end += 1;
    }
    end
}

fn parse_annotation(chars: &[char], token_end: usize) -> AnnotationParse {
    let mut index = skip_whitespace(chars, token_end);
    if index >= chars.len() || chars[index] != '{' {
        return AnnotationParse::NoMatch;
    }
    index += 1;
    index = skip_whitespace(chars, index);

    let number_start = index;
    while index < chars.len() && chars[index].is_ascii_digit() {
        index += 1;
    }
    if index == number_start {
        return AnnotationParse::NoMatch;
    }

    if index < chars.len() && chars[index] == '.' {
        index += 1;
        let decimal_start = index;
        while index < chars.len() && chars[index].is_ascii_digit() {
            index += 1;
        }
        if index == decimal_start {
            return AnnotationParse::NoMatch;
        }
    }

    let number: String = chars[number_start..index].iter().collect();
    index = skip_whitespace(chars, index);

    let unit_start = index;
    while index < chars.len() && chars[index].is_ascii_alphabetic() {
        index += 1;
    }
    let unit: String = chars[unit_start..index].iter().collect();
    if !unit.eq_ignore_ascii_case("ms") && !unit.eq_ignore_ascii_case("g") {
        return AnnotationParse::NoMatch;
    }

    index = skip_whitespace(chars, index);
    let action_start = index;
    while index < chars.len() && chars[index].is_ascii_alphabetic() {
        index += 1;
    }
    let action_text: String = chars[action_start..index].iter().collect();
    let action = if action_text.eq_ignore_ascii_case("press") {
        TimedNoteAction::Press
    } else if action_text.eq_ignore_ascii_case("release") {
        TimedNoteAction::Release
    } else {
        return AnnotationParse::NoMatch;
    };

    index = skip_whitespace(chars, index);
    if index >= chars.len() || chars[index] != '}' {
        return AnnotationParse::NoMatch;
    }
    let next_index = index + 1;

    let Ok(value) = number.parse::<f64>() else {
        return AnnotationParse::InvalidValue { next_index };
    };
    let milliseconds = if unit.eq_ignore_ascii_case("g") {
        value * TIMED_GRID_STEP_MS
    } else {
        value
    };

    if !milliseconds.is_finite()
        || milliseconds < 0.0
        || milliseconds > MAX_TIMED_EVENT_MS
    {
        return AnnotationParse::InvalidValue { next_index };
    }

    AnnotationParse::Valid {
        milliseconds,
        action,
        next_index,
    }
}

fn normalize_token_keys(raw: &str) -> String {
    let source = raw.trim();
    let content = if source.starts_with('[') && source.ends_with(']') {
        source[1..source.len() - 1]
            .split_whitespace()
            .collect::<String>()
    } else {
        source.to_owned()
    };

    content
        .chars()
        .filter(|character| ROBLOX_KEYS.contains(*character))
        .collect()
}

fn round_event_seconds(milliseconds: f64) -> f64 {
    let seconds = milliseconds / 1000.0;
    (seconds * 10_000.0).round_ties_even() / 10_000.0
}

fn sorted_key_chars(value: &str) -> Vec<char> {
    let mut keys: Vec<char> = value.chars().collect();
    keys.sort_unstable();
    keys
}

fn parse_tokens(text: &str) -> Vec<ParsedToken> {
    let chars: Vec<char> = text.chars().collect();
    let mut tokens = Vec::new();
    let mut index = 0;
    let mut ctrl_pending = false;

    while index < chars.len() {
        while index < chars.len()
            && (chars[index].is_whitespace() || chars[index] == '{' || chars[index] == '}')
        {
            index += 1;
        }
        if index >= chars.len() {
            break;
        }

        let start = index;
        let end = next_token_end(&chars, start);
        if end <= start {
            index += 1;
            continue;
        }

        let raw_keys: String = chars[start..end].iter().collect();
        let raw_keys = raw_keys.trim();
        if raw_keys.contains('~') {
            ctrl_pending = true;
        }

        let keys = normalize_token_keys(&raw_keys.replace('~', ""));
        if keys.is_empty() {
            index = end;
            continue;
        }

        let (time_ms, action, next_index) = match parse_annotation(&chars, end) {
            AnnotationParse::NoMatch => (None, TimedNoteAction::Press, end),
            AnnotationParse::InvalidValue { next_index } => {
                // A syntactically valid but out-of-range timestamp discards only
                // this token. A pending Ctrl marker remains pending.
                index = next_index;
                continue;
            }
            AnnotationParse::Valid {
                milliseconds,
                action,
                next_index,
            } => (Some(milliseconds), action, next_index),
        };

        let is_chord = keys.chars().count() > 1;
        let ctrl = ctrl_pending && !is_chord;
        ctrl_pending = false;

        tokens.push(ParsedToken {
            keys,
            time_ms,
            action,
            ctrl,
        });
        index = next_index;
    }

    tokens
}

/// Parse AstraKeys' mixed timed-notes notation without a runtime regex dependency.
///
/// Supports explicit press/release anchors, 0.1 ms grid cells, interpolation,
/// implicit releases, whole-chord release matching and Ctrl marker semantics.
pub fn parse_timed_note_text(
    text: &str,
    default_gap_ms: f64,
    hold_ms: f64,
) -> Result<Option<Vec<TimedNoteEvent>>, TimedNotesError> {
    if text.is_empty() {
        return Ok(None);
    }
    if !default_gap_ms.is_finite()
        || default_gap_ms <= 0.0
        || default_gap_ms > MAX_TIMED_EVENT_MS
    {
        return Err(TimedNotesError::InvalidDefaultGap);
    }
    if !hold_ms.is_finite() || hold_ms <= 0.0 || hold_ms > MAX_TIMED_EVENT_MS {
        return Err(TimedNotesError::InvalidHold);
    }

    let tokens = parse_tokens(text);
    if tokens.is_empty() {
        return Ok(None);
    }

    let count = tokens.len();
    let mut times = vec![0.0_f64; count];
    let anchors: Vec<usize> = tokens
        .iter()
        .enumerate()
        .filter_map(|(index, token)| token.time_ms.map(|_| index))
        .collect();

    for index in &anchors {
        times[*index] = tokens[*index].time_ms.unwrap_or_default();
    }

    if anchors.is_empty() {
        for (index, time) in times.iter_mut().enumerate() {
            *time = index as f64 * default_gap_ms;
        }
    } else {
        let first = anchors[0];
        if first > 0 {
            let first_time = times[first];
            if first_time <= 0.0 {
                for index in 0..first {
                    let distance = (first - index) as f64;
                    times[index] = (first_time - distance * default_gap_ms).max(0.0);
                }
            } else {
                let step = first_time / first as f64;
                for (index, time) in times.iter_mut().enumerate().take(first) {
                    *time = step * index as f64;
                }
            }
        }

        for window in anchors.windows(2) {
            let start = window[0];
            let end = window[1];
            let span = end - start;
            if span > 0 {
                let step = (times[end] - times[start]) / span as f64;
                for offset in 1..span {
                    times[start + offset] = times[start] + step * offset as f64;
                }
            }
        }

        let last = *anchors.last().expect("anchors is non-empty");
        let rate = if anchors.len() >= 2 {
            let previous = anchors[anchors.len() - 2];
            if last > previous {
                (times[last] - times[previous]) / (last - previous) as f64
            } else {
                default_gap_ms
            }
        } else {
            default_gap_ms
        };
        let rate = if rate <= 0.0 { default_gap_ms } else { rate };

        for index in last + 1..count {
            times[index] = times[last] + rate * (index - last) as f64;
        }
    }

    let mut events = Vec::new();

    for (index, token) in tokens.iter().enumerate() {
        let milliseconds = times[index].clamp(0.0, MAX_TIMED_EVENT_MS);
        let event_time = round_event_seconds(milliseconds);

        if token.action == TimedNoteAction::Release {
            events.push(TimedNoteEvent {
                time: event_time,
                key: token.keys.clone(),
                action: TimedNoteAction::Release,
                ctrl: token.ctrl,
            });
            continue;
        }

        events.push(TimedNoteEvent {
            time: event_time,
            key: token.keys.clone(),
            action: TimedNoteAction::Press,
            ctrl: token.ctrl,
        });

        let pressed_keys = sorted_key_chars(&token.keys);
        let mut matching_release_found = false;

        for future in tokens.iter().skip(index + 1) {
            if sorted_key_chars(&future.keys) != pressed_keys {
                continue;
            }
            if future.action == TimedNoteAction::Release {
                matching_release_found = true;
            }
            break;
        }

        if !matching_release_found {
            let release_ms = (milliseconds + hold_ms).min(MAX_TIMED_EVENT_MS);
            events.push(TimedNoteEvent {
                time: round_event_seconds(release_ms),
                key: token.keys.clone(),
                action: TimedNoteAction::Release,
                ctrl: token.ctrl,
            });
        }
    }

    events.sort_by(|left, right| left.time.total_cmp(&right.time));
    Ok(Some(events))
}

#[cfg(test)]
mod tests {
    use super::{
        parse_timed_note_text, TimedNoteAction, TimedNotesError, MAX_TIMED_EVENT_MS,
    };

    fn compact(events: &[super::TimedNoteEvent]) -> Vec<(String, TimedNoteAction, f64, bool)> {
        events
            .iter()
            .map(|event| (event.key.clone(), event.action, event.time, event.ctrl))
            .collect()
    }

    #[test]
    fn emits_explicit_press_and_release_once() {
        let events = parse_timed_note_text("q {0ms press} q {300ms release}", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert_eq!(
            compact(&events),
            vec![
                ("q".to_owned(), TimedNoteAction::Press, 0.0, false),
                ("q".to_owned(), TimedNoteAction::Release, 0.3, false),
            ]
        );
    }

    #[test]
    fn matches_only_a_whole_chord_release() {
        let events = parse_timed_note_text("[qwe] {0ms press} [qwe] {300ms release}", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert_eq!(
            compact(&events),
            vec![
                ("qwe".to_owned(), TimedNoteAction::Press, 0.0, false),
                ("qwe".to_owned(), TimedNoteAction::Release, 0.3, false),
            ]
        );
    }

    #[test]
    fn partial_release_does_not_close_the_original_chord() {
        let events = parse_timed_note_text("[qwe] {0ms press} [qw] {300ms release}", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert_eq!(
            compact(&events),
            vec![
                ("qwe".to_owned(), TimedNoteAction::Press, 0.0, false),
                ("qwe".to_owned(), TimedNoteAction::Release, 0.12, false),
                ("qw".to_owned(), TimedNoteAction::Release, 0.3, false),
            ]
        );
    }

    #[test]
    fn synthesizes_the_default_hold_release() {
        let events = parse_timed_note_text("q {100ms press}", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert_eq!(
            compact(&events),
            vec![
                ("q".to_owned(), TimedNoteAction::Press, 0.1, false),
                ("q".to_owned(), TimedNoteAction::Release, 0.22, false),
            ]
        );
    }

    #[test]
    fn interpolates_tokens_without_explicit_anchors() {
        let events = parse_timed_note_text("q w e", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert_eq!(
            events
                .iter()
                .filter(|event| event.action == TimedNoteAction::Press)
                .map(|event| (event.key.as_str(), event.time))
                .collect::<Vec<_>>(),
            vec![("q", 0.0), ("w", 0.15), ("e", 0.3)]
        );
    }

    #[test]
    fn interpolates_before_between_and_after_anchors() {
        let events = parse_timed_note_text(
            "q w e {300ms press} r t {900ms release} u",
            150.0,
            120.0,
        )
        .unwrap()
        .unwrap();

        let press_times: Vec<(String, f64)> = events
            .iter()
            .filter(|event| event.action == TimedNoteAction::Press)
            .map(|event| (event.key.clone(), event.time))
            .collect();

        assert_eq!(
            press_times,
            vec![
                ("q".to_owned(), 0.0),
                ("w".to_owned(), 0.15),
                ("e".to_owned(), 0.3),
                ("r".to_owned(), 0.6),
                ("u".to_owned(), 1.2),
            ]
        );
        assert!(events.iter().any(|event| {
            event.key == "t" && event.action == TimedNoteAction::Release && event.time == 0.9
        }));
    }

    #[test]
    fn parses_grid_units_and_case_insensitive_actions() {
        let events = parse_timed_note_text("q {2g PRESS}", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert_eq!(
            compact(&events),
            vec![
                ("q".to_owned(), TimedNoteAction::Press, 0.0002, false),
                ("q".to_owned(), TimedNoteAction::Release, 0.1202, false),
            ]
        );
    }

    #[test]
    fn ctrl_markers_are_consumed_by_the_next_valid_token() {
        let events = parse_timed_note_text("~q {0ms press} [~w] {150ms press}", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert!(events.iter().any(|event| {
            event.key == "q" && event.action == TimedNoteAction::Press && event.ctrl
        }));
        assert!(events.iter().any(|event| {
            event.key == "w" && event.action == TimedNoteAction::Press && event.ctrl
        }));
    }

    #[test]
    fn invalid_timed_tokens_do_not_consume_a_pending_ctrl_marker() {
        let huge = "9".repeat(400);
        let text = format!("~q {{{huge}ms press}} w {{100ms press}}");
        let events = parse_timed_note_text(&text, 150.0, 120.0).unwrap().unwrap();

        assert!(events.iter().any(|event| {
            event.key == "w" && event.action == TimedNoteAction::Press && event.ctrl
        }));
        assert!(!events.iter().any(|event| event.key == "q"));
    }

    #[test]
    fn caps_implicit_release_at_the_supported_time_limit() {
        let text = format!("q {{{MAX_TIMED_EVENT_MS:.0}ms press}}");
        let events = parse_timed_note_text(&text, 150.0, 120.0).unwrap().unwrap();

        assert_eq!(
            compact(&events),
            vec![
                ("q".to_owned(), TimedNoteAction::Press, 86_400.0, false),
                ("q".to_owned(), TimedNoteAction::Release, 86_400.0, false),
            ]
        );
    }

    #[test]
    fn rejects_invalid_default_timing_values() {
        assert_eq!(
            parse_timed_note_text("q", 0.0, 120.0),
            Err(TimedNotesError::InvalidDefaultGap)
        );
        assert_eq!(
            parse_timed_note_text("q", 150.0, f64::INFINITY),
            Err(TimedNotesError::InvalidHold)
        );
        assert_eq!(
            parse_timed_note_text("q", f64::NAN, 120.0),
            Err(TimedNotesError::InvalidDefaultGap)
        );
    }

    #[test]
    fn returns_none_when_the_input_contains_no_valid_notes() {
        assert_eq!(parse_timed_note_text("é😊", 150.0, 120.0), Ok(None));
        assert_eq!(parse_timed_note_text("", 0.0, 0.0), Ok(None));
    }

    #[test]
    fn rejects_only_the_overflowing_token_and_keeps_later_valid_tokens() {
        let huge = "9".repeat(400);
        let text = format!("q {{{huge}ms press}} w {{100ms press}}");
        let events = parse_timed_note_text(&text, 150.0, 120.0).unwrap().unwrap();

        assert!(events.iter().all(|event| event.key != "q"));
        assert!(events
            .iter()
            .any(|event| { event.key == "w" && event.action == TimedNoteAction::Press }));
    }

    #[test]
    fn malformed_annotation_does_not_remove_the_note_token() {
        let events = parse_timed_note_text("q {150ms invalid}", 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert!(events.iter().any(|event| {
            event.key == "q" && event.action == TimedNoteAction::Press && event.time == 0.0
        }));
    }
}

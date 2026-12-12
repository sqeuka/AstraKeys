use regex::{Captures, Regex};
use serde::Serialize;
use std::fmt;
use std::sync::OnceLock;

pub const TIMED_GRID_STEP_MS: f64 = 0.1;
pub const MAX_TIMED_EVENT_MS: f64 = 86_400_000.0;

const ROBLOX_KEYS: &str =
    "1234567890qwertyuiopasdfghjklzxcvbnmQWERTYUIOPASDFGHJKLZXCVBNM!@#$%^&*()_-+{}:;\"'<>,.?/|\\~";

static MIXED_TOKEN_RE: OnceLock<Regex> = OnceLock::new();

fn mixed_token_regex() -> &'static Regex {
    MIXED_TOKEN_RE.get_or_init(|| {
        Regex::new(
            r"(\[[^\]]+\]|[^\s{}]+)(?:\s*\{\s*(\d+(?:\.\d+)?)\s*(ms|g)\s+(press|release)\s*\})?",
        )
        .expect("the built-in timed-note token expression is valid")
    })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TimedNoteAction {
    Press,
    Release,
}

impl TimedNoteAction {
    fn from_capture(value: Option<&str>) -> Self {
        match value {
            Some(value) if value.eq_ignore_ascii_case("release") => Self::Release,
            _ => Self::Press,
        }
    }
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

fn capture_text<'h>(captures: &Captures<'h>, index: usize) -> Option<&'h str> {
    captures.get(index).map(|capture| capture.as_str())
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

fn parse_anchor_time(captures: &Captures<'_>) -> Option<Option<f64>> {
    let Some(value) = capture_text(captures, 2) else {
        return Some(None);
    };
    let parsed = value.parse::<f64>().ok()?;
    let unit = capture_text(captures, 3)?;
    let milliseconds = if unit.eq_ignore_ascii_case("g") {
        parsed * TIMED_GRID_STEP_MS
    } else {
        parsed
    };

    if !milliseconds.is_finite()
        || milliseconds < 0.0
        || milliseconds > MAX_TIMED_EVENT_MS
    {
        return None;
    }

    Some(Some(milliseconds))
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

/// Parse AstraKeys' mixed timed-notes notation.
///
/// This ports the Python parser semantics:
/// - explicit press/release time anchors;
/// - 0.1 ms grid cells for the grid unit;
/// - interpolation before, between and after explicit anchors;
/// - one implicit release for each press without a matching whole-chord release;
/// - partial chord releases do not release an earlier full chord;
/// - Ctrl markers are consumed by the next valid token, but do not flag a chord.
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

    let mut tokens = Vec::new();
    let mut ctrl_pending = false;

    for captures in mixed_token_regex().captures_iter(text) {
        let raw_keys = capture_text(&captures, 1).unwrap_or_default().trim();
        if raw_keys.contains('~') {
            ctrl_pending = true;
        }

        let keys = normalize_token_keys(&raw_keys.replace('~', ""));
        if keys.is_empty() {
            continue;
        }

        // Invalid timestamps discard only this token. A pending Ctrl marker
        // remains pending, matching the original Python parser's ordering.
        let Some(time_ms) = parse_anchor_time(&captures) else {
            continue;
        };

        let is_chord = keys.chars().count() > 1;
        let ctrl = ctrl_pending && !is_chord;
        ctrl_pending = false;

        tokens.push(ParsedToken {
            keys,
            time_ms,
            action: TimedNoteAction::from_capture(capture_text(&captures, 4)),
            ctrl,
        });
    }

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
            // A matching release is used; a repeated press or release of a
            // different chord ends the search only when its keys match exactly.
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
        let events = parse_timed_note_text(
            "q {0ms press} q {300ms release}", 150.0, 120.0,
        )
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
        let events = parse_timed_note_text(
            "[qwe] {0ms press} [qwe] {300ms release}", 150.0, 120.0,
        )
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
        let events = parse_timed_note_text(
            "[qwe] {0ms press} [qw] {300ms release}", 150.0, 120.0,
        )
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
            "q w e {300ms press} r t {900ms release} u", 150.0, 120.0,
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
                ("r".to_owned(), 0.5),
                ("u".to_owned(), 1.1),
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
        let events = parse_timed_note_text(
            "~q {0ms press} [~w] {150ms press}", 150.0, 120.0,
        )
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
        let events = parse_timed_note_text(&text, 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert!(events.iter().any(|event| {
            event.key == "w" && event.action == TimedNoteAction::Press && event.ctrl
        }));
        assert!(!events.iter().any(|event| event.key == "q"));
    }

    #[test]
    fn caps_implicit_release_at_the_supported_time_limit() {
        let text = format!("q {{{MAX_TIMED_EVENT_MS:.0}ms press}}");
        let events = parse_timed_note_text(&text, 150.0, 120.0)
            .unwrap()
            .unwrap();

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
        let events = parse_timed_note_text(&text, 150.0, 120.0)
            .unwrap()
            .unwrap();

        assert!(events.iter().all(|event| event.key != "q"));
        assert!(events.iter().any(|event| {
            event.key == "w" && event.action == TimedNoteAction::Press
        }));
    }
}

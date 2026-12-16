//! Timing and transport policy shared by native playback frontends.

use crate::keyboard_output::{KeyEmitter, KeyboardOutput, KeyboardOutputError, OutputKey};
use crate::notation::{
    get_keyboard_parts, is_valid_key, parse_playback_chord, parse_timed_note_text,
    parse_timed_note_text_preserving_source_order, sanitize_note_text, TimedAction, TimedEvent,
    TIMED_MARKER, TRANSPOSE_END, TRANSPOSE_START,
};
use std::collections::{HashSet, VecDeque};
use std::hint::spin_loop;
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

pub const NO_PEDAL_TAP_SECONDS: f64 = 0.035;
/// Keep malformed or extreme inline transpose markers from producing an
/// unbounded stream of navigation key presses.
pub const MAX_TRANSPOSE_STEPS: i32 = 127;

#[derive(Debug, Clone, PartialEq)]
pub struct ScheduledPlaybackEvent {
    pub deadline_seconds: f64,
    pub key: String,
    pub action: TimedAction,
    pub ctrl: bool,
    pub transpose_target: Option<i32>,
}

#[derive(Default)]
struct PedalInputState {
    is_down: bool,
    held_keys: HashSet<char>,
    transitions: VecDeque<bool>,
}

/// Thread-safe pedal edge buffer shared by the UI hook and playback worker.
/// Transitions are queued so a quick down/up tap cannot disappear between polls.
#[derive(Default)]
pub struct PedalInputBuffer {
    state: Mutex<PedalInputState>,
}

impl PedalInputBuffer {
    pub fn set_down(&self, is_down: bool) {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if state.is_down != is_down {
            state.is_down = is_down;
            state.transitions.push_back(is_down);
        }
    }

    pub fn is_down(&self) -> bool {
        self.state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .is_down
    }

    /// Track one physical pedal key. A pedal-up edge is emitted only after the
    /// last configured key has been released, matching the legacy any-held rule.
    pub fn set_key_down(&self, key: char, is_down: bool) {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        let was_down = !state.held_keys.is_empty();
        if is_down {
            state.held_keys.insert(key);
        } else {
            state.held_keys.remove(&key);
        }
        let now_down = !state.held_keys.is_empty();
        if was_down != now_down {
            state.is_down = now_down;
            state.transitions.push_back(now_down);
        }
    }

    /// Reset after stop/completion; no held state leaks into the next run.
    pub fn reset(&self) {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        state.is_down = false;
        state.held_keys.clear();
        state.transitions.clear();
    }

    fn take_transition(&self) -> Option<bool> {
        self.state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .transitions
            .pop_front()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PlaybackScheduleError {
    InvalidSpeed,
    InvalidLimit,
    InvalidEventTime,
    EmptyEventKey,
    EmptySong,
    InvalidTempo,
    UnsupportedTranspose,
}

/// Build a stable speed-adjusted schedule from parsed timed events.
///
/// Events before start_index are skipped. The first retained event becomes
/// the new zero-time origin. A positive limit is measured after speed scaling.
pub fn build_timed_playback_schedule(
    events: &[TimedEvent],
    speed: f64,
    start_index: i64,
    limit_seconds: f64,
) -> Result<Vec<ScheduledPlaybackEvent>, PlaybackScheduleError> {
    if !speed.is_finite() || speed <= 0.0 {
        return Err(PlaybackScheduleError::InvalidSpeed);
    }
    let playback_speed = speed.max(0.1);

    if !limit_seconds.is_finite() || limit_seconds < 0.0 {
        return Err(PlaybackScheduleError::InvalidLimit);
    }

    let first_index = usize::try_from(start_index.max(0)).unwrap_or(usize::MAX);
    if first_index >= events.len() {
        return Ok(Vec::new());
    }

    let mut prepared: Vec<(f64, usize, &TimedEvent)> = Vec::new();
    for (order, event) in events[first_index..].iter().enumerate() {
        if !event.time_seconds.is_finite() || event.time_seconds < 0.0 {
            return Err(PlaybackScheduleError::InvalidEventTime);
        }
        if let Some(target) = event.transpose_target {
            if target.unsigned_abs() > MAX_TRANSPOSE_STEPS as u32 {
                return Err(PlaybackScheduleError::UnsupportedTranspose);
            }
        } else if event.key.trim().is_empty() {
            return Err(PlaybackScheduleError::EmptyEventKey);
        }
        if limit_seconds > 0.0
            && event.time_seconds / playback_speed > limit_seconds
        {
            continue;
        }
        prepared.push((event.time_seconds, order, event));
    }

    // Break equal-time ties by source order to preserve simultaneous events.
    prepared.sort_by(|left, right| {
        left.0
            .partial_cmp(&right.0)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| left.1.cmp(&right.1))
    });

    let Some((origin, _, _)) = prepared.first().copied() else {
        return Ok(Vec::new());
    };

    Ok(prepared
        .into_iter()
        .map(|(event_time, _, event)| ScheduledPlaybackEvent {
            deadline_seconds: (event_time - origin) / playback_speed,
            key: event.key.clone(),
            action: event.action,
            ctrl: event.ctrl,
            transpose_target: event.transpose_target,
        })
        .collect())
}


/// Build a no-pedal schedule from ordinary or timed AstraKeys notation.
///
/// Ordinary notes use the existing BPM interval and a short 35 ms key pulse.
/// Inline transpose targets become navigation-key control events on the same
/// timeline. Timed notation preserves its explicit press/release timestamps.
pub fn build_song_playback_schedule(
    song: &str,
    bpm: i32,
    speed: f64,
) -> Result<Vec<ScheduledPlaybackEvent>, PlaybackScheduleError> {
    let normalized = sanitize_note_text(song);
    if normalized.is_empty() {
        return Err(PlaybackScheduleError::EmptySong);
    }
    if normalized.starts_with(TIMED_MARKER)
        && (normalized.contains(TRANSPOSE_START) || normalized.contains(TRANSPOSE_END))
    {
        return Err(PlaybackScheduleError::UnsupportedTranspose);
    }

    let (interval_seconds, tap_seconds) = no_pedal_timing(bpm, 1.0);
    let events = if normalized.starts_with(TIMED_MARKER) {
        parse_timed_note_text(
            &normalized,
            interval_seconds * 1000.0,
            tap_seconds * 1000.0,
        )
        .map_err(|_| PlaybackScheduleError::InvalidEventTime)?
        .ok_or(PlaybackScheduleError::EmptySong)?
    } else {
        build_plain_note_events(&normalized, interval_seconds, tap_seconds)
    };

    let schedule = build_timed_playback_schedule(&events, speed, 0, 0.0)?;
    if schedule.is_empty() {
        Err(PlaybackScheduleError::EmptySong)
    } else {
        Ok(schedule)
    }
}

/// Build a pedal-driven event stream in source order.
///
/// Pedal mode follows note edges, not elapsed time: BPM, speed, recorded event
/// timestamps and playback limits do not participate. A press waits for pedal
/// down; a release waits for pedal up.
pub fn build_song_pedal_schedule(song: &str) -> Result<Vec<ScheduledPlaybackEvent>, PlaybackScheduleError> {
    let normalized = sanitize_note_text(song);
    if normalized.is_empty() {
        return Err(PlaybackScheduleError::EmptySong);
    }
    if normalized.starts_with(TIMED_MARKER)
        && (normalized.contains(TRANSPOSE_START) || normalized.contains(TRANSPOSE_END))
    {
        return Err(PlaybackScheduleError::UnsupportedTranspose);
    }

    // Defaults are needed only to parse ordinary notation into paired edges.
    // The resulting event deadlines are deliberately discarded.
    let (interval_seconds, tap_seconds) = no_pedal_timing(120, 1.0);
    let events = if normalized.starts_with(TIMED_MARKER) {
        parse_timed_note_text_preserving_source_order(
            &normalized,
            interval_seconds * 1000.0,
            tap_seconds * 1000.0,
        )
        .map_err(|_| PlaybackScheduleError::InvalidEventTime)?
        .ok_or(PlaybackScheduleError::EmptySong)?
    } else {
        build_plain_note_events(&normalized, interval_seconds, tap_seconds)
    };

    let schedule: Vec<_> = events
        .into_iter()
        .map(|event| ScheduledPlaybackEvent {
            deadline_seconds: 0.0,
            key: event.key,
            action: event.action,
            ctrl: event.ctrl,
            transpose_target: event.transpose_target,
        })
        .collect();
    if schedule.is_empty() {
        Err(PlaybackScheduleError::EmptySong)
    } else {
        Ok(schedule)
    }
}

/// Build a schedule for the built-in audio preview. Plain notation uses a
/// musical 90% gate; timed notation keeps its explicit note-on/note-off times.
pub fn build_song_audio_schedule(
    song: &str,
    bpm: i32,
    speed: f64,
) -> Result<Vec<ScheduledPlaybackEvent>, PlaybackScheduleError> {
    let normalized = sanitize_note_text(song);
    if normalized.is_empty() {
        return Err(PlaybackScheduleError::EmptySong);
    }
    if normalized.contains(TRANSPOSE_START) || normalized.contains(TRANSPOSE_END) {
        return Err(PlaybackScheduleError::UnsupportedTranspose);
    }

    let (interval_seconds, keyboard_pulse) = no_pedal_timing(bpm, 1.0);
    let audio_gate = (interval_seconds * 0.9).min(interval_seconds);
    let default_hold = if normalized.starts_with(TIMED_MARKER) {
        keyboard_pulse.max(audio_gate)
    } else {
        audio_gate
    };
    let events = if normalized.starts_with(TIMED_MARKER) {
        parse_timed_note_text(
            &normalized,
            interval_seconds * 1000.0,
            default_hold * 1000.0,
        )
        .map_err(|_| PlaybackScheduleError::InvalidEventTime)?
        .ok_or(PlaybackScheduleError::EmptySong)?
    } else {
        build_plain_audio_note_events(&normalized, interval_seconds, audio_gate)
    };

    let schedule = build_timed_playback_schedule(&events, speed, 0, 0.0)?;
    if schedule.is_empty() {
        Err(PlaybackScheduleError::EmptySong)
    } else {
        Ok(schedule)
    }
}

fn build_plain_note_events(
    song: &str,
    interval_seconds: f64,
    tap_seconds: f64,
) -> Vec<TimedEvent> {
    build_plain_note_events_with_modifier_policy(song, interval_seconds, tap_seconds, true)
}

/// The built-in synth represents musical pitches, so all modifier groups in
/// one notation chord sound together even when keyboard output must sequence
/// them to avoid conflicting physical modifier states.
fn build_plain_audio_note_events(
    song: &str,
    interval_seconds: f64,
    tap_seconds: f64,
) -> Vec<TimedEvent> {
    build_plain_note_events_with_modifier_policy(song, interval_seconds, tap_seconds, false)
}

fn build_plain_note_events_with_modifier_policy(
    song: &str,
    interval_seconds: f64,
    tap_seconds: f64,
    sequence_modifier_groups: bool,
) -> Vec<TimedEvent> {
    let chars: Vec<char> = song.chars().collect();
    let mut events = Vec::new();
    let mut index = 0;
    let mut time_seconds = 0.0;
    let mut ctrl_pending = false;

    while index < chars.len() {
        let current = chars[index];
        if current.is_whitespace() {
            index += 1;
            continue;
        }
        if current == '~' {
            ctrl_pending = true;
            index += 1;
            continue;
        }
        if current == TRANSPOSE_START {
            if let Some(end_offset) = chars[index + 1..]
                .iter()
                .position(|value| *value == TRANSPOSE_END)
            {
                let end_index = index + 1 + end_offset;
                let target_text: String = chars[index + 1..end_index].iter().collect();
                if let Ok(target) = target_text.trim().parse::<i32>() {
                    events.push(TimedEvent {
                        time_seconds,
                        key: String::new(),
                        action: TimedAction::Press,
                        ctrl: false,
                        transpose_target: Some(target),
                    });
                }
                index = end_index + 1;
            } else {
                index += 1;
            }
            continue;
        }
        if current == TRANSPOSE_END {
            index += 1;
            continue;
        }

        let parsed = parse_playback_chord(song, index, ctrl_pending);
        if parsed.next_index <= index {
            index += 1;
            continue;
        }
        ctrl_pending = parsed.ctrl_pending;

        // Split a textual chord by its actual physical modifier state, not
        // only by the Ctrl marker. Holding an unshifted key while Shift is
        // acquired for another key can change how the target interprets the
        // first key. Play modifier groups first and release each one before
        // moving to the next group, matching the Trainer's practice order.
        let mut modifier_groups: std::collections::BTreeMap<u8, String> =
            std::collections::BTreeMap::new();
        for (keys, ctrl) in [(&parsed.no_ctrl, false), (&parsed.with_ctrl, true)] {
            for key in keys.iter().copied().filter(|key| is_valid_key(*key)) {
                let (_, shifted) = get_keyboard_parts(key);
                let modifier_mask = u8::from(ctrl) | (u8::from(shifted) << 1);
                modifier_groups.entry(modifier_mask).or_default().push(key);
            }
        }

        let mut modifier_groups: Vec<(u8, String)> = modifier_groups.into_iter().collect();
        modifier_groups.sort_by_key(|(mask, _)| (*mask == 0, *mask));

        if !modifier_groups.is_empty() {
            if sequence_modifier_groups {
                let mut group_time = time_seconds;
                for (modifier_mask, keys) in &modifier_groups {
                    let ctrl = modifier_mask & 1 != 0;
                    events.push(TimedEvent {
                        time_seconds: group_time,
                        key: keys.clone(),
                        action: TimedAction::Press,
                        ctrl,
                        transpose_target: None,
                    });
                    group_time += tap_seconds;
                    events.push(TimedEvent {
                        time_seconds: group_time,
                        key: keys.clone(),
                        action: TimedAction::Release,
                        ctrl,
                        transpose_target: None,
                    });
                }
                // Preserve the requested tempo whenever the note fits in one beat.
                // If modifier conflicts require more phases than the beat allows,
                // extend this note so no physical key/modifier groups overlap.
                time_seconds = (time_seconds + interval_seconds).max(group_time);
            } else {
                // Synth preview plays musical pitches, not physical key states:
                // modifier groups from one source chord remain simultaneous.
                for (modifier_mask, keys) in &modifier_groups {
                    events.push(TimedEvent {
                        time_seconds,
                        key: keys.clone(),
                        action: TimedAction::Press,
                        ctrl: modifier_mask & 1 != 0,
                        transpose_target: None,
                    });
                    events.push(TimedEvent {
                        time_seconds: time_seconds + tap_seconds,
                        key: keys.clone(),
                        action: TimedAction::Release,
                        ctrl: modifier_mask & 1 != 0,
                        transpose_target: None,
                    });
                }
                time_seconds += interval_seconds;
            }
        }
        index = parsed.next_index;
    }

    events
}

/// Normalize legacy BPM values: non-positive values use the default and the
/// upper bound remains 1000 BPM.
pub fn normalize_bpm(value: i32, default: i32) -> i32 {
    if value <= 0 {
        default
    } else {
        value.min(1000)
    }
}

/// Return note interval and the short key-down pulse for no-pedal playback.
pub fn no_pedal_timing(bpm: i32, speed: f64) -> (f64, f64) {
    let normalized_bpm = normalize_bpm(bpm, 120);
    let mut playback_speed = speed;
    if !playback_speed.is_finite() || playback_speed <= 0.0 {
        playback_speed = 1.0;
    }
    playback_speed = playback_speed.max(0.1);

    let interval = 60.0 / f64::from(normalized_bpm) / playback_speed;
    (interval, NO_PEDAL_TAP_SECONDS.min(interval))
}

/// Whether a timed event must wait for pause/freeze or the sustain pedal.
pub fn should_wait_for_timed_event(
    action: TimedAction,
    auto_play_no_pedal: bool,
    pedal_down: bool,
    playback_paused: bool,
    frozen: bool,
) -> bool {
    if playback_paused || frozen {
        return true;
    }
    if auto_play_no_pedal {
        return false;
    }

    match action {
        TimedAction::Press => !pedal_down,
        TimedAction::Release => pedal_down,
    }
}

/// Tempo controls belong to no-pedal playback, not pedal playback.
pub fn should_show_bpm_controls(play_with_pedal: bool) -> bool {
    !play_with_pedal
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PlaybackRunResult {
    Completed,
    Cancelled,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlaybackRunError(pub String);

impl std::fmt::Display for PlaybackRunError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for PlaybackRunError {}

impl From<KeyboardOutputError> for PlaybackRunError {
    fn from(error: KeyboardOutputError) -> Self {
        Self(error.to_string())
    }
}

/// Set the absolute in-game transpose target with the same arrow-key
/// semantics as the legacy Python player.
fn transpose_to<E: KeyEmitter>(
    output: &mut KeyboardOutput<E>,
    current_transpose: &mut i32,
    target: i32,
) -> Result<(), PlaybackRunError> {
    if target.unsigned_abs() > MAX_TRANSPOSE_STEPS as u32 {
        return Err(PlaybackRunError(format!(
            "Transpose target {target} is outside the supported -{MAX_TRANSPOSE_STEPS}..={MAX_TRANSPOSE_STEPS} range."
        )));
    }

    let step = if target > *current_transpose { 1 } else { -1 };
    while *current_transpose != target {
        let key = if step > 0 {
            OutputKey::ArrowUp
        } else {
            OutputKey::ArrowDown
        };
        if let Err(error) = output.tap_key(key) {
            // A key-down may have succeeded even if its key-up failed. The
            // output retains that key for cleanup, so track the game step too.
            if output.held_special_key_count() > 0 {
                *current_transpose += step;
            }
            return Err(PlaybackRunError(format!("Transpose input failed: {error}")));
        }
        *current_transpose += step;
        thread::sleep(Duration::from_millis(4));
    }
    Ok(())
}

fn cleanup_after_playback<E: KeyEmitter>(
    output: &mut KeyboardOutput<E>,
    current_transpose: &mut i32,
) -> Result<(), PlaybackRunError> {
    let mut errors = Vec::new();
    if let Err(first_error) = output.release_all() {
        // Retry transient OS key-up failures before restoring the game state.
        if let Err(retry_error) = output.release_all() {
            errors.push(format!(
                "could not release active keys after retry ({first_error}): {retry_error}"
            ));
        }
    }

    if *current_transpose != 0 {
        if output.held_special_key_count() == 0 {
            if let Err(error) = transpose_to(output, current_transpose, 0) {
                errors.push(format!("could not restore the original transpose: {error}"));
            }
        } else {
            errors.push(
                "a transpose arrow is still held; the original transpose could not be restored."
                    .to_owned(),
            );
        }
    }

    if errors.is_empty() {
        Ok(())
    } else {
        Err(PlaybackRunError(errors.join("; ")))
    }
}

/// Execute scheduled key-down/key-up events against a monotonic clock.
///
/// The final 500 microseconds are spin-waited to avoid accumulating coarse
/// sleep jitter. Cancellation releases all held input and restores transpose.
pub fn run_timed_schedule<E, C>(
    schedule: &[ScheduledPlaybackEvent],
    output: &mut KeyboardOutput<E>,
    should_cancel: C,
) -> Result<PlaybackRunResult, PlaybackRunError>
where
    E: KeyEmitter,
    C: Fn() -> bool,
{
    let start = Instant::now();
    let mut current_transpose = 0;

    for event in schedule {
        if !event.deadline_seconds.is_finite() || event.deadline_seconds < 0.0 {
            let error = PlaybackRunError("Playback event has an invalid deadline.".to_owned());
            return Err(release_after_failure(output, &mut current_transpose, error));
        }

        let deadline = start + Duration::from_secs_f64(event.deadline_seconds);
        if !wait_until(deadline, &should_cancel) {
            cleanup_after_playback(output, &mut current_transpose)?;
            return Ok(PlaybackRunResult::Cancelled);
        }

        if let Some(target) = event.transpose_target {
            if let Err(error) = transpose_to(output, &mut current_transpose, target) {
                return Err(release_after_failure(output, &mut current_transpose, error));
            }
            continue;
        }

        let dispatched = match event.action {
            TimedAction::Press => output.press_chord(&event.key, event.ctrl),
            TimedAction::Release => output.release_chord(&event.key),
        };
        if let Err(error) = dispatched {
            return Err(release_after_failure(
                output,
                &mut current_transpose,
                PlaybackRunError(error.to_string()),
            ));
        }
    }

    cleanup_after_playback(output, &mut current_transpose)?;
    Ok(PlaybackRunResult::Completed)
}

/// Execute a pedal-driven schedule, consuming pedal transitions in their
/// original order. Press edges wait for pedal-down; release edges wait for
/// pedal-up. Transpose control events execute in source order without an
/// additional pedal transition.
pub fn run_pedal_schedule<E, C>(
    schedule: &[ScheduledPlaybackEvent],
    output: &mut KeyboardOutput<E>,
    pedal_input: &PedalInputBuffer,
    should_cancel: C,
) -> Result<PlaybackRunResult, PlaybackRunError>
where
    E: KeyEmitter,
    C: Fn() -> bool,
{
    let mut pedal_down = pedal_input.is_down();
    let mut current_transpose = 0;

    for event in schedule {
        if let Some(target) = event.transpose_target {
            if should_cancel() {
                cleanup_after_playback(output, &mut current_transpose)?;
                return Ok(PlaybackRunResult::Cancelled);
            }
            if let Err(error) = transpose_to(output, &mut current_transpose, target) {
                return Err(release_after_failure(output, &mut current_transpose, error));
            }
            continue;
        }

        let target_pedal_down = event.action == TimedAction::Press;
        while pedal_down != target_pedal_down {
            if should_cancel() {
                cleanup_after_playback(output, &mut current_transpose)?;
                return Ok(PlaybackRunResult::Cancelled);
            }
            if let Some(next_state) = pedal_input.take_transition() {
                pedal_down = next_state;
            } else {
                thread::sleep(Duration::from_millis(5));
            }
        }

        if should_cancel() {
            cleanup_after_playback(output, &mut current_transpose)?;
            return Ok(PlaybackRunResult::Cancelled);
        }

        let dispatched = match event.action {
            TimedAction::Press => output.press_chord(&event.key, event.ctrl),
            TimedAction::Release => output.release_chord(&event.key),
        };
        if let Err(error) = dispatched {
            return Err(release_after_failure(
                output,
                &mut current_transpose,
                PlaybackRunError(error.to_string()),
            ));
        }
    }

    cleanup_after_playback(output, &mut current_transpose)?;
    Ok(PlaybackRunResult::Completed)
}

fn wait_until<C>(deadline: Instant, should_cancel: &C) -> bool
where
    C: Fn() -> bool,
{
    const SPIN_WINDOW: Duration = Duration::from_micros(500);
    const MAX_SLEEP_SLICE: Duration = Duration::from_millis(5);

    loop {
        if should_cancel() {
            return false;
        }

        let now = Instant::now();
        if now >= deadline {
            return true;
        }

        let remaining = deadline.saturating_duration_since(now);
        if remaining > SPIN_WINDOW {
            let sleep_for = remaining
                .saturating_sub(SPIN_WINDOW)
                .min(MAX_SLEEP_SLICE);
            thread::sleep(sleep_for);
        } else {
            spin_loop();
        }
    }
}

fn release_after_failure<E: KeyEmitter>(
    output: &mut KeyboardOutput<E>,
    current_transpose: &mut i32,
    error: PlaybackRunError,
) -> PlaybackRunError {
    match cleanup_after_playback(output, current_transpose) {
        Ok(()) => error,
        Err(cleanup) => PlaybackRunError(format!(
            "{}; additionally failed to clean up playback: {}",
            error, cleanup
        )),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::keyboard_output::KeyDirection;

    fn event(time_seconds: f64, key: &str, action: TimedAction) -> TimedEvent {
        TimedEvent {
            time_seconds,
            key: key.to_owned(),
            action,
            ctrl: false,
            transpose_target: None,
        }
    }

    #[test]
    fn audio_preview_keeps_modifier_groups_in_one_chord_simultaneous() {
        let schedule = build_song_audio_schedule("[d~sJG]", 120, 1.0).unwrap();
        let presses: Vec<_> = schedule
            .iter()
            .filter(|event| event.action == TimedAction::Press)
            .map(|event| (event.deadline_seconds, event.key.as_str(), event.ctrl))
            .collect();
        let releases: Vec<_> = schedule
            .iter()
            .filter(|event| event.action == TimedAction::Release)
            .map(|event| (event.deadline_seconds, event.key.as_str(), event.ctrl))
            .collect();

        assert_eq!(
            presses,
            vec![(0.0, "s", true), (0.0, "JG", false), (0.0, "d", false)]
        );
        assert_eq!(
            releases,
            vec![(0.45, "s", true), (0.45, "JG", false), (0.45, "d", false)]
        );
    }

    #[test]
    fn plain_chords_play_modifier_groups_first_and_release_between_groups() {
        let events = build_plain_note_events("[d~sJG]", 0.5, 0.035);
        assert_eq!(
            events
                .iter()
                .map(|event| (
                    event.time_seconds,
                    event.key.as_str(),
                    event.action,
                    event.ctrl,
                ))
                .collect::<Vec<_>>(),
            vec![
                (0.0, "s", TimedAction::Press, true),
                (0.035, "s", TimedAction::Release, true),
                (0.035, "JG", TimedAction::Press, false),
                (0.07, "JG", TimedAction::Release, false),
                (0.07, "d", TimedAction::Press, false),
                (0.105, "d", TimedAction::Release, false),
            ]
        );
    }

    #[test]
    fn plain_chord_expands_beat_when_modifier_phases_would_overlap_next_note() {
        let events = build_plain_note_events("[d~sJG] q", 0.05, 0.035);
        assert_eq!(
            events
                .iter()
                .map(|event| (event.time_seconds, event.key.as_str(), event.action))
                .collect::<Vec<_>>(),
            vec![
                (0.0, "s", TimedAction::Press),
                (0.035, "s", TimedAction::Release),
                (0.035, "JG", TimedAction::Press),
                (0.07, "JG", TimedAction::Release),
                (0.07, "d", TimedAction::Press),
                (0.105, "d", TimedAction::Release),
                (0.105, "q", TimedAction::Press),
                (0.14, "q", TimedAction::Release),
            ]
        );
    }

    #[test]
    fn plain_chord_modifier_groups_do_not_overlap_at_keyboard_output() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = build_song_playback_schedule("[d~sJG]", 120, 1.0).unwrap();
        let mut output = KeyboardOutput::new(RecordingEmitter::default());
        for event in &schedule {
            match event.action {
                TimedAction::Press => output.press_chord(&event.key, event.ctrl).unwrap(),
                TimedAction::Release => output.release_chord(&event.key).unwrap(),
            }
        }

        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Control, KeyDirection::Press),
                (OutputKey::Character('s'), KeyDirection::Press),
                (OutputKey::Character('s'), KeyDirection::Release),
                (OutputKey::Control, KeyDirection::Release),
                (OutputKey::Shift, KeyDirection::Press),
                (OutputKey::Character('j'), KeyDirection::Press),
                (OutputKey::Character('g'), KeyDirection::Press),
                (OutputKey::Character('j'), KeyDirection::Release),
                (OutputKey::Character('g'), KeyDirection::Release),
                (OutputKey::Shift, KeyDirection::Release),
                (OutputKey::Character('d'), KeyDirection::Press),
                (OutputKey::Character('d'), KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn shared_timeline_rebases_selected_event_and_scales_speed() {
        let events = vec![
            event(0.0, "q", TimedAction::Press),
            event(0.5, "q", TimedAction::Release),
            event(1.0, "w", TimedAction::Press),
        ];

        let schedule =
            build_timed_playback_schedule(&events, 2.0, 1, 0.0).unwrap();

        assert_eq!(
            schedule
                .iter()
                .map(|item| (item.key.as_str(), item.action))
                .collect::<Vec<_>>(),
            vec![
                ("q", TimedAction::Release),
                ("w", TimedAction::Press),
            ]
        );
        assert_eq!(
            schedule
                .iter()
                .map(|item| item.deadline_seconds)
                .collect::<Vec<_>>(),
            vec![0.0, 0.25]
        );
    }

    #[test]
    fn shared_timeline_sorts_stably_at_equal_timestamps() {
        let events = vec![
            event(0.2, "q", TimedAction::Release),
            event(0.1, "w", TimedAction::Press),
            event(0.1, "q", TimedAction::Press),
        ];

        let schedule =
            build_timed_playback_schedule(&events, 1.0, 0, 0.0).unwrap();

        assert_eq!(
            schedule
                .iter()
                .map(|item| (item.key.as_str(), item.action))
                .collect::<Vec<_>>(),
            vec![
                ("w", TimedAction::Press),
                ("q", TimedAction::Press),
                ("q", TimedAction::Release),
            ]
        );
        assert_eq!(
            schedule
                .iter()
                .map(|item| item.deadline_seconds)
                .collect::<Vec<_>>(),
            vec![0.0, 0.0, 0.1]
        );
    }

    #[test]
    fn shared_timeline_limit_uses_speed_adjusted_song_time() {
        let events = vec![
            event(0.0, "q", TimedAction::Press),
            event(0.5, "q", TimedAction::Release),
            event(1.0, "w", TimedAction::Press),
        ];

        let schedule =
            build_timed_playback_schedule(&events, 2.0, 0, 0.3).unwrap();

        assert_eq!(
            schedule
                .iter()
                .map(|item| (item.key.as_str(), item.action))
                .collect::<Vec<_>>(),
            vec![
                ("q", TimedAction::Press),
                ("q", TimedAction::Release),
            ]
        );
    }


    #[derive(Default)]
    struct RecordingEmitter {
        events: Vec<(crate::keyboard_output::OutputKey, crate::keyboard_output::KeyDirection)>,
    }

    impl crate::keyboard_output::KeyEmitter for RecordingEmitter {
        fn emit(
            &mut self,
            key: crate::keyboard_output::OutputKey,
            direction: crate::keyboard_output::KeyDirection,
        ) -> Result<(), String> {
            self.events.push((key, direction));
            Ok(())
        }
    }

    #[test]
    fn overlapping_timed_same_key_notes_remain_held_until_both_releases() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{10ms press}} q {{150ms release}}"
        );
        let schedule = build_song_playback_schedule(&song, 120, 1.0).unwrap();

        assert_eq!(
            schedule
                .iter()
                .map(|event| (event.key.as_str(), event.action))
                .collect::<Vec<_>>(),
            vec![
                ("q", TimedAction::Press),
                ("q", TimedAction::Press),
                ("q", TimedAction::Release),
                ("q", TimedAction::Release),
            ]
        );
        assert_eq!(
            schedule
                .iter()
                .map(|event| event.deadline_seconds)
                .collect::<Vec<_>>(),
            vec![0.0, 0.01, 0.035, 0.15]
        );

        let mut output = KeyboardOutput::new(RecordingEmitter::default());
        for event in &schedule {
            match event.action {
                TimedAction::Press => output.press_chord(&event.key, event.ctrl).unwrap(),
                TimedAction::Release => output.release_chord(&event.key).unwrap(),
            }
        }

        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_key_count(), 0);
    }

    #[test]
    fn timed_runner_dispatches_press_and_release_without_sleeping_for_zero_deadlines() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = vec![
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: "q".to_owned(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: None,
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: "q".to_owned(),
                action: TimedAction::Release,
                ctrl: false,
                transpose_target: None,
            },
        ];
        let mut output = KeyboardOutput::new(RecordingEmitter::default());

        let result = run_timed_schedule(&schedule, &mut output, || false).unwrap();

        assert_eq!(result, PlaybackRunResult::Completed);
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_key_count(), 0);
    }

    #[test]
    fn timed_runner_cancels_before_dispatch_and_releases_all_active_keys() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = vec![ScheduledPlaybackEvent {
            deadline_seconds: 30.0,
            key: "Q!".to_owned(),
            action: TimedAction::Press,
            ctrl: true,
            transpose_target: None,
        }];
        let mut output = KeyboardOutput::new(RecordingEmitter::default());
        output.press_chord("q", false).unwrap();

        let result = run_timed_schedule(&schedule, &mut output, || true).unwrap();

        assert_eq!(result, PlaybackRunResult::Cancelled);
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_key_count(), 0);
    }


    #[test]
    fn plain_song_schedule_keeps_single_notes_separate_and_chords_simultaneous() {
        let schedule = build_song_playback_schedule("qwe [asd]", 120, 1.0).unwrap();
        let presses: Vec<_> = schedule
            .iter()
            .filter(|event| event.action == TimedAction::Press)
            .map(|event| (event.deadline_seconds, event.key.as_str()))
            .collect();
        assert_eq!(
            presses,
            vec![(0.0, "q"), (0.5, "w"), (1.0, "e"), (1.5, "asd")]
        );
    }

    #[test]
    fn audio_schedule_uses_a_musical_gate_for_plain_notes_and_keeps_timed_holds() {
        let plain = build_song_audio_schedule("qw", 120, 1.0).unwrap();
        let release = plain
            .iter()
            .find(|event| event.action == TimedAction::Release && event.key == "q")
            .unwrap();
        assert!((release.deadline_seconds - 0.45).abs() < 0.000001);

        let timed = build_song_audio_schedule(
            "q {0ms press} q {120ms release}",
            120,
            1.0,
        )
        .unwrap();
        let release = timed
            .iter()
            .find(|event| event.action == TimedAction::Release)
            .unwrap();
        assert!((release.deadline_seconds - 0.12).abs() < 0.000001);
    }

    #[test]
    fn plain_song_schedule_applies_speed_only_once() {
        let schedule = build_song_playback_schedule("qw", 120, 2.0).unwrap();
        let second_press = schedule
            .iter()
            .find(|event| event.action == TimedAction::Press && event.key == "w")
            .unwrap();
        assert_eq!(second_press.deadline_seconds, 0.25);
    }

    #[test]
    fn plain_song_schedule_sequences_ctrl_group_before_unmodified_keys() {
        let schedule = build_song_playback_schedule("[q~we]", 120, 1.0).unwrap();
        let events: Vec<_> = schedule
            .iter()
            .map(|event| (event.deadline_seconds, event.key.as_str(), event.action, event.ctrl))
            .collect();
        assert_eq!(
            events,
            vec![
                (0.0, "w", TimedAction::Press, true),
                (0.035, "w", TimedAction::Release, true),
                (0.035, "qe", TimedAction::Press, false),
                (0.07, "qe", TimedAction::Release, false),
            ]
        );
    }

    #[test]
    fn ctrl_extended_plain_notes_keep_the_modifier_on_release() {
        let schedule = build_song_playback_schedule("~1", 120, 1.0).unwrap();
        let release = schedule
            .iter()
            .find(|event| event.action == TimedAction::Release)
            .unwrap();
        assert_eq!(release.key, "1");
        assert!(release.ctrl);
    }

    #[test]
    fn timed_song_schedule_uses_explicit_press_release_timestamps() {
        let source = "q {0ms press} q {120ms release} w {500ms press} w {620ms release}";
        let schedule = build_song_playback_schedule(source, 120, 1.0).unwrap();
        let events: Vec<_> = schedule
            .iter()
            .map(|event| (event.deadline_seconds, event.key.as_str(), event.action))
            .collect();
        assert_eq!(
            events,
            vec![
                (0.0, "q", TimedAction::Press),
                (0.12, "q", TimedAction::Release),
                (0.5, "w", TimedAction::Press),
                (0.62, "w", TimedAction::Release),
            ]
        );
    }

    #[test]
    fn song_schedule_reports_empty_input_and_schedules_ordinary_transpose_markers() {
        assert_eq!(
            build_song_playback_schedule("   ", 120, 1.0),
            Err(PlaybackScheduleError::EmptySong)
        );

        let transpose = format!("{TRANSPOSE_START}2{TRANSPOSE_END} q");
        let schedule = build_song_playback_schedule(&transpose, 120, 1.0)
            .expect("ordinary transpose markers should be scheduled");
        assert_eq!(schedule.len(), 3);
        assert_eq!(schedule[0].transpose_target, Some(2));
        assert_eq!(schedule[1].key, "q");
        assert_eq!(schedule[1].action, TimedAction::Press);
        assert_eq!(schedule[2].key, "q");
        assert_eq!(schedule[2].action, TimedAction::Release);
    }

    #[test]
    fn shared_timeline_returns_empty_for_out_of_range_start_or_empty_events() {
        assert!(
            build_timed_playback_schedule(&[], 1.0, 0, 0.0)
                .unwrap()
                .is_empty()
        );
        let events = vec![event(0.0, "q", TimedAction::Press)];
        assert!(
            build_timed_playback_schedule(&events, 1.0, 10, 0.0)
                .unwrap()
                .is_empty()
        );
        assert_eq!(
            build_timed_playback_schedule(&events, 1.0, -5, 0.0)
                .unwrap()
                .len(),
            1
        );
    }

    #[test]
    fn shared_timeline_rejects_invalid_clock_settings_and_events() {
        let events = vec![event(0.0, "q", TimedAction::Press)];
        assert_eq!(
            build_timed_playback_schedule(&events, 0.0, 0, 0.0),
            Err(PlaybackScheduleError::InvalidSpeed)
        );
        assert_eq!(
            build_timed_playback_schedule(&events, 1.0, 0, f64::NAN),
            Err(PlaybackScheduleError::InvalidLimit)
        );

        let invalid_time = vec![event(f64::NAN, "q", TimedAction::Press)];
        assert_eq!(
            build_timed_playback_schedule(&invalid_time, 1.0, 0, 0.0),
            Err(PlaybackScheduleError::InvalidEventTime)
        );
        let empty_key = vec![event(0.0, " ", TimedAction::Press)];
        assert_eq!(
            build_timed_playback_schedule(&empty_key, 1.0, 0, 0.0),
            Err(PlaybackScheduleError::EmptyEventKey)
        );
    }

    #[test]
    fn pedal_song_schedule_preserves_event_order_and_ignores_recorded_times() {
        let song = format!(
            "{TIMED_MARKER}q {{5000ms press}} q {{100ms release}} w {{300ms press}} w {{200ms release}}"
        );
        let schedule = build_song_pedal_schedule(&song).unwrap();
        assert_eq!(
            schedule
                .iter()
                .map(|event| (event.deadline_seconds, event.key.as_str(), event.action))
                .collect::<Vec<_>>(),
            vec![
                (0.0, "q", TimedAction::Press),
                (0.0, "q", TimedAction::Release),
                (0.0, "w", TimedAction::Press),
                (0.0, "w", TimedAction::Release),
            ]
        );
    }

    #[test]
    fn pedal_up_waits_until_all_configured_physical_keys_are_released() {
        let pedal = PedalInputBuffer::default();
        pedal.set_key_down('-', true);
        pedal.set_key_down('=', true);
        pedal.set_key_down('-', false);

        assert!(pedal.is_down());
        assert_eq!(pedal.take_transition(), Some(true));
        assert_eq!(pedal.take_transition(), None);

        pedal.set_key_down('=', false);
        assert!(!pedal.is_down());
        assert_eq!(pedal.take_transition(), Some(false));
        assert_eq!(pedal.take_transition(), None);
    }

    #[test]
    fn pedal_runner_consumes_fast_down_up_edges_without_losing_taps() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = vec![
            ScheduledPlaybackEvent { deadline_seconds: 0.0, key: "q".into(), action: TimedAction::Press, ctrl: false, transpose_target: None },
            ScheduledPlaybackEvent { deadline_seconds: 0.0, key: "q".into(), action: TimedAction::Release, ctrl: false, transpose_target: None },
            ScheduledPlaybackEvent { deadline_seconds: 0.0, key: "w".into(), action: TimedAction::Press, ctrl: false, transpose_target: None },
            ScheduledPlaybackEvent { deadline_seconds: 0.0, key: "w".into(), action: TimedAction::Release, ctrl: false, transpose_target: None },
        ];
        let pedal = PedalInputBuffer::default();
        pedal.set_down(true);
        pedal.set_down(false);
        pedal.set_down(true);
        pedal.set_down(false);
        let mut output = KeyboardOutput::new(RecordingEmitter::default());

        assert_eq!(
            run_pedal_schedule(&schedule, &mut output, &pedal, || false).unwrap(),
            PlaybackRunResult::Completed
        );
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
                (OutputKey::Character('w'), KeyDirection::Press),
                (OutputKey::Character('w'), KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_key_count(), 0);
    }

    #[test]
    fn pedal_runner_cancels_waiting_for_pedal_and_releases_active_keys() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = vec![
            ScheduledPlaybackEvent { deadline_seconds: 0.0, key: "q".into(), action: TimedAction::Press, ctrl: false, transpose_target: None },
            ScheduledPlaybackEvent { deadline_seconds: 0.0, key: "q".into(), action: TimedAction::Release, ctrl: false, transpose_target: None },
        ];
        let pedal = PedalInputBuffer::default();
        pedal.set_down(true);
        let mut output = KeyboardOutput::new(RecordingEmitter::default());

        // The first press is immediately allowed while the pedal is down; then
        // cancellation while waiting for pedal-up must release the held note.
        let checks = std::cell::Cell::new(0);
        let result = run_pedal_schedule(&schedule, &mut output, &pedal, || {
            let current = checks.get();
            checks.set(current + 1);
            current >= 1
        }).unwrap();
        assert_eq!(result, PlaybackRunResult::Cancelled);
        assert_eq!(output.held_key_count(), 0);
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn pedal_gate_waits_for_down_on_press_and_up_on_release() {
        assert!(should_wait_for_timed_event(
            TimedAction::Press, false, false, false, false
        ));
        assert!(!should_wait_for_timed_event(
            TimedAction::Press, false, true, false, false
        ));
        assert!(should_wait_for_timed_event(
            TimedAction::Release, false, true, false, false
        ));
        assert!(!should_wait_for_timed_event(
            TimedAction::Release, false, false, false, false
        ));
    }

    #[test]
    fn pause_and_freeze_suspend_timed_events_in_both_pedal_modes() {
        for no_pedal in [true, false] {
            assert!(should_wait_for_timed_event(
                TimedAction::Press, no_pedal, true, true, false
            ));
            assert!(should_wait_for_timed_event(
                TimedAction::Release, no_pedal, false, false, true
            ));
        }
    }

    #[test]
    fn no_pedal_timing_uses_bpm_interval_and_short_key_pulse() {
        let (interval, key_down) = no_pedal_timing(120, 1.0);
        assert_eq!(interval, 0.5);
        assert_eq!(key_down, 0.035);

        let (fast_interval, fast_key_down) = no_pedal_timing(120, 2.0);
        assert_eq!(fast_interval, 0.25);
        assert_eq!(fast_key_down, 0.035);

        let (short_interval, short_key_down) = no_pedal_timing(1000, 1000.0);
        assert!((short_interval - 0.00006).abs() < 1e-12);
        assert_eq!(short_key_down, short_interval);
    }

    #[test]
    fn tempo_visibility_matches_pedal_mode() {
        assert!(should_show_bpm_controls(false));
        assert!(!should_show_bpm_controls(true));
    }
    #[test]
    fn plain_song_builder_keeps_absolute_transpose_targets_in_timeline_order() {
        let schedule = build_song_playback_schedule(
            "q Transpose by: +2 w Transpose by: -1 e",
            120,
            1.0,
        )
        .unwrap();

        assert_eq!(schedule.len(), 8);
        assert_eq!(schedule[0].key, "q");
        assert_eq!(schedule[2].transpose_target, Some(2));
        assert_eq!(schedule[3].key, "w");
        assert_eq!(schedule[5].transpose_target, Some(-1));
        assert_eq!(schedule[6].key, "e");
        assert_eq!(schedule[2].deadline_seconds, 0.5);
        assert_eq!(schedule[5].deadline_seconds, 1.0);
    }

    #[test]
    fn pedal_builder_keeps_transpose_events_in_source_order() {
        let schedule = build_song_pedal_schedule(
            "Transpose by: +1 q Transpose by: 0",
        )
        .unwrap();

        assert_eq!(schedule.len(), 4);
        assert_eq!(schedule[0].transpose_target, Some(1));
        assert_eq!(schedule[1].key, "q");
        assert_eq!(schedule[2].action, TimedAction::Release);
        assert_eq!(schedule[3].transpose_target, Some(0));
        assert!(schedule.iter().all(|event| event.deadline_seconds == 0.0));
    }

    #[test]
    fn transpose_targets_are_bounded_and_timed_audio_preview_is_explicitly_rejected() {
        assert_eq!(
            build_song_playback_schedule("Transpose by: +128 q", 120, 1.0),
            Err(PlaybackScheduleError::UnsupportedTranspose)
        );
        assert_eq!(
            build_song_audio_schedule("Transpose by: +2 q", 120, 1.0),
            Err(PlaybackScheduleError::UnsupportedTranspose)
        );

        let timed = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{120ms release}} {TRANSPOSE_START}2{TRANSPOSE_END}"
        );
        assert_eq!(
            build_song_playback_schedule(&timed, 120, 1.0),
            Err(PlaybackScheduleError::UnsupportedTranspose)
        );
    }

    #[test]
    fn timed_runner_applies_absolute_transpose_and_restores_zero_at_end() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = vec![
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: String::new(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: Some(2),
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: "q".to_owned(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: None,
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: "q".to_owned(),
                action: TimedAction::Release,
                ctrl: false,
                transpose_target: None,
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: String::new(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: Some(-1),
            },
        ];
        let mut output = KeyboardOutput::new(RecordingEmitter::default());

        assert_eq!(
            run_timed_schedule(&schedule, &mut output, || false).unwrap(),
            PlaybackRunResult::Completed
        );
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::ArrowUp, KeyDirection::Press),
                (OutputKey::ArrowUp, KeyDirection::Release),
                (OutputKey::ArrowUp, KeyDirection::Press),
                (OutputKey::ArrowUp, KeyDirection::Release),
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
                (OutputKey::ArrowDown, KeyDirection::Press),
                (OutputKey::ArrowDown, KeyDirection::Release),
                (OutputKey::ArrowDown, KeyDirection::Press),
                (OutputKey::ArrowDown, KeyDirection::Release),
                (OutputKey::ArrowDown, KeyDirection::Press),
                (OutputKey::ArrowDown, KeyDirection::Release),
                (OutputKey::ArrowUp, KeyDirection::Press),
                (OutputKey::ArrowUp, KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_key_count(), 0);
        assert_eq!(output.held_special_key_count(), 0);
    }

    #[test]
    fn pedal_runner_executes_transpose_without_an_extra_pedal_edge() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = vec![
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: String::new(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: Some(1),
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: "q".to_owned(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: None,
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: "q".to_owned(),
                action: TimedAction::Release,
                ctrl: false,
                transpose_target: None,
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: String::new(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: Some(0),
            },
        ];
        let pedal = PedalInputBuffer::default();
        pedal.set_down(true);
        pedal.set_down(false);
        let mut output = KeyboardOutput::new(RecordingEmitter::default());

        assert_eq!(
            run_pedal_schedule(&schedule, &mut output, &pedal, || false).unwrap(),
            PlaybackRunResult::Completed
        );
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::ArrowUp, KeyDirection::Press),
                (OutputKey::ArrowUp, KeyDirection::Release),
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
                (OutputKey::ArrowDown, KeyDirection::Press),
                (OutputKey::ArrowDown, KeyDirection::Release),
            ]
        );
    }

    #[derive(Default)]
    struct FailOnceOnArrowReleaseEmitter {
        events: Vec<(OutputKey, KeyDirection)>,
        failed: bool,
    }

    impl KeyEmitter for FailOnceOnArrowReleaseEmitter {
        fn emit(&mut self, key: OutputKey, direction: KeyDirection) -> Result<(), String> {
            if key == OutputKey::ArrowUp && direction == KeyDirection::Release && !self.failed {
                self.failed = true;
                return Err("simulated transient arrow key-up failure".to_owned());
            }
            self.events.push((key, direction));
            Ok(())
        }
    }

    #[test]
    fn transient_arrow_release_failure_retries_cleanup_and_restores_transpose() {
        let schedule = vec![ScheduledPlaybackEvent {
            deadline_seconds: 0.0,
            key: String::new(),
            action: TimedAction::Press,
            ctrl: false,
            transpose_target: Some(1),
        }];
        let mut output = KeyboardOutput::new(FailOnceOnArrowReleaseEmitter::default());

        let error = run_timed_schedule(&schedule, &mut output, || false)
            .expect_err("the initial arrow key-up failure should be reported");

        assert!(error.to_string().contains("simulated transient arrow key-up failure"));
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::ArrowUp, KeyDirection::Press),
                (OutputKey::ArrowUp, KeyDirection::Release),
                (OutputKey::ArrowDown, KeyDirection::Press),
                (OutputKey::ArrowDown, KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_special_key_count(), 0);
        assert_eq!(output.held_key_count(), 0);
    }

    #[test]
    fn cancellation_after_transpose_restores_the_original_game_state() {
        use crate::keyboard_output::{KeyDirection, KeyboardOutput, OutputKey};

        let schedule = vec![
            ScheduledPlaybackEvent {
                deadline_seconds: 0.0,
                key: String::new(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: Some(1),
            },
            ScheduledPlaybackEvent {
                deadline_seconds: 30.0,
                key: "q".to_owned(),
                action: TimedAction::Press,
                ctrl: false,
                transpose_target: None,
            },
        ];
        let mut output = KeyboardOutput::new(RecordingEmitter::default());
        let checks = std::cell::Cell::new(0);

        assert_eq!(
            run_timed_schedule(&schedule, &mut output, || {
                let current = checks.get();
                checks.set(current + 1);
                current >= 1
            })
            .unwrap(),
            PlaybackRunResult::Cancelled
        );
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::ArrowUp, KeyDirection::Press),
                (OutputKey::ArrowUp, KeyDirection::Release),
                (OutputKey::ArrowDown, KeyDirection::Press),
                (OutputKey::ArrowDown, KeyDirection::Release),
            ]
        );
    }


}

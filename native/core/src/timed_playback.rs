use serde::Serialize;
use std::fmt;

use crate::{TimedNoteAction, TimedNoteEvent};

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct ScheduledPlaybackEvent {
    pub deadline_seconds: f64,
    pub key: String,
    pub action: TimedNoteAction,
    pub ctrl: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TimedPlaybackError {
    InvalidSpeed,
    InvalidLimit,
    InvalidEventTime,
    EmptyKey,
}

impl fmt::Display for TimedPlaybackError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        let message = match self {
            Self::InvalidSpeed => "playback speed must be a positive finite number",
            Self::InvalidLimit => "playback limit must be a finite non-negative number",
            Self::InvalidEventTime => "playback event time must be finite and non-negative",
            Self::EmptyKey => "playback event key must not be empty",
        };
        formatter.write_str(message)
    }
}

impl std::error::Error for TimedPlaybackError {}

/// Rebase, validate, order and speed-adjust timed events for the playback clock.
///
/// Semantics match Python build_timed_playback_schedule:
/// - speeds below 0.1 are clamped to 0.1 after validating a positive speed;
/// - negative start indices behave like zero; out-of-range starts return empty;
/// - a positive limit filters by event_time / speed on the source timeline;
/// - equal timestamps preserve source order;
/// - the earliest selected event becomes deadline zero.
pub fn build_timed_playback_schedule(
    events: &[TimedNoteEvent],
    speed: f64,
    start_index: isize,
    limit_seconds: f64,
) -> Result<Vec<ScheduledPlaybackEvent>, TimedPlaybackError> {
    if !speed.is_finite() || speed <= 0.0 {
        return Err(TimedPlaybackError::InvalidSpeed);
    }
    let playback_speed = speed.max(0.1);

    if !limit_seconds.is_finite() || limit_seconds < 0.0 {
        return Err(TimedPlaybackError::InvalidLimit);
    }

    let first_index = start_index.max(0) as usize;
    if first_index >= events.len() {
        return Ok(Vec::new());
    }

    let mut prepared: Vec<(f64, usize, &TimedNoteEvent)> = Vec::new();

    for (order, event) in events[first_index..].iter().enumerate() {
        if !event.time.is_finite() || event.time < 0.0 {
            return Err(TimedPlaybackError::InvalidEventTime);
        }
        if event.key.trim().is_empty() {
            return Err(TimedPlaybackError::EmptyKey);
        }
        if limit_seconds > 0.0 && event.time / playback_speed > limit_seconds {
            continue;
        }
        prepared.push((event.time, order, event));
    }

    // Include source order explicitly so simultaneous events keep their order.
    prepared.sort_by(|left, right| {
        left.0
            .total_cmp(&right.0)
            .then_with(|| left.1.cmp(&right.1))
    });

    let Some(origin) = prepared.first().map(|item| item.0) else {
        return Ok(Vec::new());
    };

    Ok(prepared
        .into_iter()
        .map(|(event_time, _order, event)| ScheduledPlaybackEvent {
            deadline_seconds: (event_time - origin) / playback_speed,
            key: event.key.clone(),
            action: event.action,
            ctrl: event.ctrl,
        })
        .collect())
}

/// Return whether a timed event must wait for transport or the pedal.
///
/// Pause/freeze always suspend the timeline. In pedal mode, presses wait for
/// pedal-down and releases wait for pedal-up. No-pedal mode follows the clock.
pub fn should_wait_for_timed_event(
    action: TimedNoteAction,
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
        TimedNoteAction::Press => !pedal_down,
        TimedNoteAction::Release => pedal_down,
    }
}

#[cfg(test)]
mod tests {
    use super::{build_timed_playback_schedule, should_wait_for_timed_event, TimedPlaybackError};
    use crate::{TimedNoteAction, TimedNoteEvent};

    fn event(time: f64, key: &str, action: TimedNoteAction) -> TimedNoteEvent {
        TimedNoteEvent {
            time,
            key: key.to_owned(),
            action,
            ctrl: false,
        }
    }

    #[test]
    fn selected_event_is_rebased_to_zero_and_speed_is_applied() {
        let events = [
            event(0.0, "q", TimedNoteAction::Press),
            event(0.5, "q", TimedNoteAction::Release),
            event(1.0, "w", TimedNoteAction::Press),
        ];

        let schedule = build_timed_playback_schedule(&events, 2.0, 1, 0.0).unwrap();

        assert_eq!(
            schedule
                .iter()
                .map(|item| (item.key.as_str(), item.action))
                .collect::<Vec<_>>(),
            vec![
                ("q", TimedNoteAction::Release),
                ("w", TimedNoteAction::Press),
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
    fn equal_timestamps_keep_their_source_order() {
        let events = [
            event(0.2, "q", TimedNoteAction::Release),
            event(0.1, "w", TimedNoteAction::Press),
            event(0.1, "q", TimedNoteAction::Press),
        ];

        let schedule = build_timed_playback_schedule(&events, 1.0, 0, 0.0).unwrap();

        assert_eq!(
            schedule
                .iter()
                .map(|item| (item.key.as_str(), item.action))
                .collect::<Vec<_>>(),
            vec![
                ("w", TimedNoteAction::Press),
                ("q", TimedNoteAction::Press),
                ("q", TimedNoteAction::Release),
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
    fn positive_limit_uses_speed_adjusted_source_time() {
        let events = [
            event(0.0, "q", TimedNoteAction::Press),
            event(0.5, "q", TimedNoteAction::Release),
            event(1.0, "w", TimedNoteAction::Press),
        ];

        let schedule = build_timed_playback_schedule(&events, 2.0, 0, 0.3).unwrap();

        assert_eq!(
            schedule
                .iter()
                .map(|item| (item.key.as_str(), item.action))
                .collect::<Vec<_>>(),
            vec![
                ("q", TimedNoteAction::Press),
                ("q", TimedNoteAction::Release),
            ]
        );
    }

    #[test]
    fn empty_and_out_of_range_start_return_an_empty_schedule() {
        assert!(build_timed_playback_schedule(&[], 1.0, 0, 0.0)
            .unwrap()
            .is_empty());
        assert!(build_timed_playback_schedule(
            &[event(0.0, "q", TimedNoteAction::Press)],
            1.0,
            10,
            0.0,
        )
        .unwrap()
        .is_empty());
        assert_eq!(
            build_timed_playback_schedule(
                &[event(0.0, "q", TimedNoteAction::Press)],
                1.0,
                -4,
                0.0,
            )
            .unwrap()
            .len(),
            1
        );
    }

    #[test]
    fn invalid_clock_settings_are_rejected() {
        let events = [event(0.0, "q", TimedNoteAction::Press)];

        assert_eq!(
            build_timed_playback_schedule(&events, 0.0, 0, 0.0),
            Err(TimedPlaybackError::InvalidSpeed)
        );
        assert_eq!(
            build_timed_playback_schedule(&events, f64::INFINITY, 0, 0.0),
            Err(TimedPlaybackError::InvalidSpeed)
        );
        assert_eq!(
            build_timed_playback_schedule(&events, 1.0, 0, -0.1),
            Err(TimedPlaybackError::InvalidLimit)
        );
        assert_eq!(
            build_timed_playback_schedule(&events, 1.0, 0, f64::NAN),
            Err(TimedPlaybackError::InvalidLimit)
        );
    }

    #[test]
    fn invalid_event_values_are_rejected() {
        assert_eq!(
            build_timed_playback_schedule(
                &[event(f64::NAN, "q", TimedNoteAction::Press)],
                1.0,
                0,
                0.0,
            ),
            Err(TimedPlaybackError::InvalidEventTime)
        );
        assert_eq!(
            build_timed_playback_schedule(&[event(-0.1, "q", TimedNoteAction::Press)], 1.0, 0, 0.0,),
            Err(TimedPlaybackError::InvalidEventTime)
        );
        assert_eq!(
            build_timed_playback_schedule(&[event(0.0, " ", TimedNoteAction::Press)], 1.0, 0, 0.0,),
            Err(TimedPlaybackError::EmptyKey)
        );
    }

    #[test]
    fn low_positive_speed_is_clamped_to_point_one() {
        let events = [
            event(0.0, "q", TimedNoteAction::Press),
            event(0.5, "q", TimedNoteAction::Release),
        ];

        let schedule = build_timed_playback_schedule(&events, 0.05, 0, 0.0).unwrap();
        assert_eq!(schedule[1].deadline_seconds, 5.0);
    }

    #[test]
    fn pedal_and_transport_waiting_matches_existing_behavior() {
        assert!(should_wait_for_timed_event(
            TimedNoteAction::Press,
            false,
            false,
            false,
            false
        ));
        assert!(!should_wait_for_timed_event(
            TimedNoteAction::Press,
            false,
            true,
            false,
            false
        ));
        assert!(should_wait_for_timed_event(
            TimedNoteAction::Release,
            false,
            true,
            false,
            false
        ));
        assert!(!should_wait_for_timed_event(
            TimedNoteAction::Release,
            false,
            false,
            false,
            false
        ));
        assert!(!should_wait_for_timed_event(
            TimedNoteAction::Press,
            true,
            false,
            false,
            false
        ));
        assert!(should_wait_for_timed_event(
            TimedNoteAction::Release,
            true,
            false,
            true,
            false
        ));
        assert!(should_wait_for_timed_event(
            TimedNoteAction::Press,
            true,
            true,
            false,
            true
        ));
    }
}

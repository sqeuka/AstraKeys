//! Small, dependency-free native playback primitives for AstraKeys.
//!
//! The C ABI is intentionally narrow. Python remains the application/runtime
//! owner; Rust handles deterministic event scheduling and the final short
//! deadline spin without holding the Python GIL.

use core::hint::spin_loop;
use std::slice;
use std::time::{Duration, Instant};

const MAX_SPIN_WAIT_NS: u64 = 2_000_000;
const ERR_NULL_POINTER: i64 = -1;
const ERR_INVALID_SPEED: i64 = -2;
const ERR_INVALID_LIMIT: i64 = -3;
const ERR_INVALID_EVENT: i64 = -4;
const ERR_OUTPUT_CAPACITY: i64 = -5;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PlaybackInputEvent {
    pub event_time_seconds: f64,
    pub key_id: u64,
    /// 1 = press, 2 = release.
    pub action: u8,
    pub ctrl: u8,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct ScheduledPlaybackEvent {
    pub deadline_seconds: f64,
    pub key_id: u64,
    /// 1 = press, 2 = release.
    pub action: u8,
    pub ctrl: u8,
}

fn build_timed_schedule(
    events: &[PlaybackInputEvent],
    speed: f64,
    limit_seconds: f64,
) -> Result<Vec<ScheduledPlaybackEvent>, i64> {
    if !speed.is_finite() || speed <= 0.0 {
        return Err(ERR_INVALID_SPEED);
    }
    if !limit_seconds.is_finite() || limit_seconds < 0.0 {
        return Err(ERR_INVALID_LIMIT);
    }

    let mut prepared: Vec<(f64, usize, PlaybackInputEvent)> =
        Vec::with_capacity(events.len());

    for (source_order, event) in events.iter().copied().enumerate() {
        if !event.event_time_seconds.is_finite()
            || event.event_time_seconds < 0.0
            || !(event.action == 1 || event.action == 2)
        {
            return Err(ERR_INVALID_EVENT);
        }

        if limit_seconds > 0.0
            && event.event_time_seconds / speed > limit_seconds
        {
            continue;
        }

        prepared.push((event.event_time_seconds, source_order, event));
    }

    // total_cmp provides a total order for floating-point values; timestamps
    // have already been checked for finiteness. Source order breaks ties.
    prepared.sort_by(|left, right| {
        left.0
            .total_cmp(&right.0)
            .then_with(|| left.1.cmp(&right.1))
    });

    let Some((origin, _, _)) = prepared.first().copied() else {
        return Ok(Vec::new());
    };

    Ok(prepared
        .into_iter()
        .map(|(event_time, _, event)| ScheduledPlaybackEvent {
            deadline_seconds: (event_time - origin) / speed,
            key_id: event.key_id,
            action: event.action,
            ctrl: event.ctrl,
        })
        .collect())
}

/// Return the ABI version expected by the Python ctypes adapter.
#[no_mangle]
pub extern "C" fn astrakeys_playback_abi_version() -> u32 {
    1
}

/// Build a stable, speed-adjusted schedule.
///
/// Returns the number of output events, or a negative error code:
/// -1 null pointer, -2 invalid speed, -3 invalid limit,
/// -4 invalid event, -5 insufficient output capacity.
#[no_mangle]
pub unsafe extern "C" fn astrakeys_schedule_timed(
    input: *const PlaybackInputEvent,
    input_len: usize,
    speed: f64,
    limit_seconds: f64,
    output: *mut ScheduledPlaybackEvent,
    output_capacity: usize,
) -> i64 {
    if input_len == 0 {
        return 0;
    }
    if input.is_null() {
        return ERR_NULL_POINTER;
    }

    // SAFETY: the caller promises input points to input_len readable
    // PlaybackInputEvent values for the duration of this call.
    let events = unsafe { slice::from_raw_parts(input, input_len) };
    let scheduled = match build_timed_schedule(events, speed, limit_seconds) {
        Ok(value) => value,
        Err(code) => return code,
    };

    if scheduled.is_empty() {
        return 0;
    }
    if output.is_null() {
        return ERR_NULL_POINTER;
    }
    if output_capacity < scheduled.len() {
        return ERR_OUTPUT_CAPACITY;
    }

    // SAFETY: the caller promises output points to at least
    // output_capacity writable ScheduledPlaybackEvent values.
    let destination =
        unsafe { slice::from_raw_parts_mut(output, scheduled.len()) };
    destination.copy_from_slice(&scheduled);
    scheduled.len() as i64
}

/// Busy-wait for at most 2 ms using Rust's monotonic clock.
///
/// Python calls this only for the final sub-millisecond part of a deadline.
/// The limit prevents an accidental long-running call from blocking transport
/// controls. Returns 0 on success and -1 when the duration exceeds the limit.
#[no_mangle]
pub extern "C" fn astrakeys_spin_wait_ns(duration_ns: u64) -> i32 {
    if duration_ns > MAX_SPIN_WAIT_NS {
        return -1;
    }
    if duration_ns == 0 {
        return 0;
    }

    let duration = Duration::from_nanos(duration_ns);
    let deadline = Instant::now() + duration;
    while Instant::now() < deadline {
        spin_loop();
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    fn event(time: f64, key_id: u64, action: u8) -> PlaybackInputEvent {
        PlaybackInputEvent {
            event_time_seconds: time,
            key_id,
            action,
            ctrl: 0,
        }
    }

    #[test]
    fn timed_schedule_rebases_and_keeps_equal_timestamp_order() {
        let events = [
            event(2.0, 10, 1),
            event(2.0, 11, 2),
            event(3.0, 12, 1),
        ];

        let output = build_timed_schedule(&events, 2.0, 0.0).unwrap();

        assert_eq!(output.len(), 3);
        assert_eq!(output[0].key_id, 10);
        assert_eq!(output[1].key_id, 11);
        assert_eq!(output[0].deadline_seconds, 0.0);
        assert_eq!(output[1].deadline_seconds, 0.0);
        assert_eq!(output[2].deadline_seconds, 0.5);
    }

    #[test]
    fn timed_schedule_applies_limit_after_speed_adjustment() {
        let events = [
            event(0.0, 1, 1),
            event(1.9, 2, 1),
            event(2.1, 3, 1),
        ];

        let output = build_timed_schedule(&events, 2.0, 1.0).unwrap();

        assert_eq!(output.len(), 2);
        assert_eq!(output[1].key_id, 2);
        assert_eq!(output[1].deadline_seconds, 0.95);
    }

    #[test]
    fn invalid_timestamps_and_actions_are_rejected() {
        assert_eq!(
            build_timed_schedule(&[event(f64::NAN, 1, 1)], 1.0, 0.0)
                .unwrap_err(),
            ERR_INVALID_EVENT
        );
        assert_eq!(
            build_timed_schedule(&[event(0.0, 1, 9)], 1.0, 0.0).unwrap_err(),
            ERR_INVALID_EVENT
        );
    }

    #[test]
    fn invalid_speed_and_limit_are_rejected() {
        assert_eq!(
            build_timed_schedule(&[], f64::INFINITY, 0.0).unwrap_err(),
            ERR_INVALID_SPEED
        );
        assert_eq!(
            build_timed_schedule(&[], 1.0, -1.0).unwrap_err(),
            ERR_INVALID_LIMIT
        );
    }

    #[test]
    fn spin_wait_rejects_long_durations() {
        assert_eq!(astrakeys_spin_wait_ns(MAX_SPIN_WAIT_NS + 1), -1);
        assert_eq!(astrakeys_spin_wait_ns(0), 0);
    }
}

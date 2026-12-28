//! Small, dependency-free native playback primitives for AstraKeys.
//!
//! The C ABI is intentionally narrow. Python remains the application/runtime
//! owner; Rust handles deterministic event scheduling and the final short
//! deadline spin without holding the Python GIL.

use core::hint::spin_loop;
use std::slice;
use std::time::{Duration, Instant};

mod midi_file;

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
        .filter_map(|(event_time, _, event)| {
            let deadline_seconds = (event_time - origin) / speed;
            if limit_seconds > 0.0 && deadline_seconds - limit_seconds > 1e-9 {
                return None;
            }
            Some(ScheduledPlaybackEvent {
                deadline_seconds,
                key_id: event.key_id,
                action: event.action,
                ctrl: event.ctrl,
            })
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
    fn timed_schedule_applies_limit_relative_to_selected_start_time() {
        let events = [
            event(12.0, 1, 1),
            event(20.0, 2, 1),
            event(20.5, 3, 2),
            event(20.6, 4, 1),
            event(21.0, 5, 2),
        ];

        // The caller has already sliced the event list at the seek index.
        // Its first event therefore defines t=0, not absolute song time 20s.
        let selected = &events[1..];
        let output = build_timed_schedule(selected, 2.0, 0.3).unwrap();

        assert_eq!(output.len(), 3);
        assert_eq!(output[0].key_id, 2);
        assert_eq!(output[0].deadline_seconds, 0.0);
        assert_eq!(output[1].key_id, 3);
        assert_eq!(output[1].deadline_seconds, 0.25);
        assert_eq!(output[2].key_id, 4);
        assert!((output[2].deadline_seconds - 0.3).abs() < 1e-9);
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
    fn midi_event(
        relative_seconds: f64,
        source_order: u64,
        chord_id: u64,
        pitch: i16,
        action: u8,
    ) -> MidiInputEvent {
        MidiInputEvent {
            relative_seconds,
            legacy_duration_seconds: 0.0,
            source_order,
            chord_id,
            pitch,
            action,
        }
    }

    #[test]
    fn midi_press_release_conversion_pairs_chords_and_applies_minimum_hold() {
        let input = [
            midi_event(0.0, 0, 1, 53, 1),
            midi_event(0.0, 0, 1, 55, 1),
            midi_event(0.2, 1, 1, 53, 2),
            midi_event(0.2, 1, 1, 55, 2),
        ];
        let output = convert_recording_midi(&input, false).unwrap();
        assert_eq!(output.len(), 2);
        assert_eq!(output[0].pitch, 53);
        assert_eq!(output[1].pitch, 55);
        assert_eq!(output[0].start_seconds, 0.0);
        assert_eq!(output[0].duration_seconds, 0.2);
    }

    #[test]
    fn midi_duplicate_press_closes_previous_note_before_replacing_it() {
        let input = [
            midi_event(0.0, 0, 7, 60, 1),
            midi_event(0.4, 1, 7, 60, 1),
            midi_event(0.8, 2, 7, 60, 2),
        ];
        let output = convert_recording_midi(&input, false).unwrap();
        assert_eq!(output.len(), 2);
        assert_eq!(output[0].duration_seconds, 0.4);
        assert_eq!(output[1].start_seconds, 0.4);
        assert_eq!(output[1].duration_seconds, 0.4);
    }

    #[test]
    fn midi_unreleased_notes_receive_the_historical_quarter_second_tail() {
        let input = [midi_event(0.0, 0, 2, 64, 1)];
        let output = convert_recording_midi(&input, false).unwrap();
        assert_eq!(output.len(), 1);
        assert_eq!(output[0].duration_seconds, 0.25);
    }

    #[test]
    fn midi_legacy_release_only_notes_keep_their_supplied_durations() {
        let mut input = [midi_event(0.0, 0, 0, 72, 2)];
        input[0].legacy_duration_seconds = 0.5;
        let output = convert_recording_midi(&input, true).unwrap();
        assert_eq!(output.len(), 1);
        assert_eq!(output[0].duration_seconds, 0.5);
    }


}


// --- MIDI recording conversion ------------------------------------------------

#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct MidiInputEvent {
    /// Event time in seconds, already rebased and rounded by the Python adapter.
    pub relative_seconds: f64,
    pub legacy_duration_seconds: f64,
    pub source_order: u64,
    pub chord_id: u64,
    pub pitch: i16,
    /// 1 = press, 2 = release.
    pub action: u8,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct MidiOutputNote {
    pub pitch: i16,
    pub start_seconds: f64,
    pub duration_seconds: f64,
    pub velocity: u8,
}

#[derive(Clone, Debug)]
struct PreparedMidiEvent {
    relative_seconds: f64,
    chord_id: u64,
    action: u8,
    pitches: Vec<i16>,
}

fn convert_recording_midi(
    input: &[MidiInputEvent],
    legacy_release_only: bool,
) -> Result<Vec<MidiOutputNote>, i64> {
    if input.iter().any(|event| {
        !event.relative_seconds.is_finite()
            || event.relative_seconds < 0.0
            || !event.legacy_duration_seconds.is_finite()
            || event.legacy_duration_seconds < 0.0
            || event.pitch < 0
            || event.pitch > 127
            || !(event.action == 1 || event.action == 2)
    }) {
        return Err(ERR_INVALID_EVENT);
    }

    if legacy_release_only {
        let mut output = Vec::with_capacity(input.len());
        for event in input {
            if event.action != 2 {
                return Err(ERR_INVALID_EVENT);
            }
            output.push(MidiOutputNote {
                pitch: event.pitch,
                start_seconds: event.relative_seconds,
                duration_seconds: event.legacy_duration_seconds.max(0.05),
                velocity: 100,
            });
        }
        output.sort_by(|left, right| {
            left.start_seconds
                .total_cmp(&right.start_seconds)
                .then_with(|| left.pitch.cmp(&right.pitch))
        });
        return Ok(output);
    }

    let mut sorted = input.to_vec();
    // Python pre-sorts by the original unrounded event timestamp. Use that
    // stable source order here because distinct timestamps may round to the
    // same 0.1 ms MIDI grid value.
    sorted.sort_by_key(|event| event.source_order);

    let mut events: Vec<PreparedMidiEvent> = Vec::new();
    let mut index = 0;
    while index < sorted.len() {
        let first = sorted[index];
        let mut pitches = Vec::new();
        let mut next = index;
        while next < sorted.len() && sorted[next].source_order == first.source_order {
            let item = sorted[next];
            if item.action != first.action
                || item.chord_id != first.chord_id
                || item.relative_seconds != first.relative_seconds
            {
                return Err(ERR_INVALID_EVENT);
            }
            pitches.push(item.pitch);
            next += 1;
        }
        events.push(PreparedMidiEvent {
            relative_seconds: first.relative_seconds,
            chord_id: first.chord_id,
            action: first.action,
            pitches,
        });
        index = next;
    }

    let mut pending: std::collections::HashMap<u64, (f64, Vec<i16>)> =
        std::collections::HashMap::new();
    let mut output = Vec::with_capacity(input.len());

    for event in events {
        if event.pitches.is_empty() {
            continue;
        }
        if event.action == 1 {
            if let Some((start_seconds, previous_pitches)) = pending.remove(&event.chord_id) {
                let duration = (event.relative_seconds - start_seconds).max(0.05);
                output.extend(previous_pitches.into_iter().map(|pitch| MidiOutputNote {
                    pitch,
                    start_seconds,
                    duration_seconds: duration,
                    velocity: 100,
                }));
            }
            pending.insert(
                event.chord_id,
                (event.relative_seconds, event.pitches),
            );
        } else if let Some((start_seconds, pressed_pitches)) = pending.remove(&event.chord_id) {
            let duration = (event.relative_seconds - start_seconds).max(0.05);
            output.extend(pressed_pitches.into_iter().map(|pitch| MidiOutputNote {
                pitch,
                start_seconds,
                duration_seconds: duration,
                velocity: 100,
            }));
        }
    }

    for (start_seconds, pitches) in pending.into_values() {
        output.extend(pitches.into_iter().map(|pitch| MidiOutputNote {
            pitch,
            start_seconds,
            duration_seconds: 0.25,
            velocity: 100,
        }));
    }

    output.sort_by(|left, right| {
        left.start_seconds
            .total_cmp(&right.start_seconds)
            .then_with(|| left.pitch.cmp(&right.pitch))
    });
    Ok(output)
}

/// Convert normalized recording events to MIDI note rows.
/// Returns the number of output notes, or a negative error code.
#[no_mangle]
pub unsafe extern "C" fn astrakeys_convert_recording_midi(
    input: *const MidiInputEvent,
    input_len: usize,
    legacy_release_only: u8,
    output: *mut MidiOutputNote,
    output_capacity: usize,
) -> i64 {
    if input_len == 0 {
        return 0;
    }
    if input.is_null() {
        return ERR_NULL_POINTER;
    }
    if legacy_release_only > 1 {
        return ERR_INVALID_EVENT;
    }

    // SAFETY: the caller promises input points to input_len readable
    // MidiInputEvent values for the duration of this call.
    let events = unsafe { slice::from_raw_parts(input, input_len) };
    let converted = match convert_recording_midi(events, legacy_release_only == 1) {
        Ok(value) => value,
        Err(code) => return code,
    };
    if converted.is_empty() {
        return 0;
    }
    if output.is_null() {
        return ERR_NULL_POINTER;
    }
    if output_capacity < converted.len() {
        return ERR_OUTPUT_CAPACITY;
    }

    // SAFETY: the caller promises output points to at least
    // output_capacity writable MidiOutputNote values.
    let destination =
        unsafe { slice::from_raw_parts_mut(output, converted.len()) };
    destination.copy_from_slice(&converted);
    converted.len() as i64

}

/// Normalize a Windows virtual-key code to its physical US-QWERTY character.
///
/// Returns an ASCII code point, or -1 when the key is not covered.
/// The reported character flags preserve active-layout alphabetic case.
#[no_mangle]
pub extern "C" fn astrakeys_normalize_windows_vk(
    virtual_key: u32,
    shift_pressed: u8,
    reported_alpha: u8,
    reported_upper: u8,
) -> i32 {
    if shift_pressed > 1 || reported_alpha > 1 || reported_upper > 1 {
        return -1;
    }

    if (0x41..=0x5A).contains(&virtual_key) {
        let uppercase = if reported_alpha == 1 {
            reported_upper == 1
        } else {
            shift_pressed == 1
        };
        return if uppercase {
            virtual_key as i32
        } else {
            (virtual_key + 0x20) as i32
        };
    }

    if (0x30..=0x39).contains(&virtual_key) {
        if shift_pressed == 0 {
            return virtual_key as i32;
        }
        return match virtual_key {
            0x30 => 41,  // )
            0x31 => 33,  // !
            0x32 => 64,  // @
            0x33 => 35,  // #
            0x34 => 36,  // $
            0x35 => 37,  // %
            0x36 => 94,  // ^
            0x37 => 38,  // &
            0x38 => 42,  // *
            0x39 => 40,  // (
            _ => -1,
        };
    }

    let (plain, shifted): (i32, i32) = match virtual_key {
        0xBA => (59, 58),  // ; :
        0xBB => (61, 43),  // = +
        0xBC => (44, 60),  // , <
        0xBD => (45, 95),  // - _
        0xBE => (46, 62),  // . >
        0xBF => (47, 63),  // / ?
        0xC0 => (96, 126), // ` ~
        0xDB => (91, 123), // [ {
        0xDC => (92, 124), // backslash |
        0xDD => (93, 125), // ] }
        0xDE => (39, 34),  // apostrophe quote
        0xE2 => (92, 62),  // ISO extra key: backslash >
        _ => return -1,
    };
    if shift_pressed == 1 { shifted } else { plain }
}

#[cfg(test)]
mod windows_vk_tests {
    use super::astrakeys_normalize_windows_vk;

    #[test]
    fn maps_letters_and_preserves_caps_lock_case() {
        assert_eq!(astrakeys_normalize_windows_vk(0x51, 0, 0, 0), 113);
        assert_eq!(astrakeys_normalize_windows_vk(0x51, 1, 0, 0), 81);
        assert_eq!(astrakeys_normalize_windows_vk(0x51, 0, 1, 1), 81);
        assert_eq!(astrakeys_normalize_windows_vk(0x51, 1, 1, 0), 113);
    }

    #[test]
    fn maps_shifted_digits_and_oem_symbols() {
        assert_eq!(astrakeys_normalize_windows_vk(0x31, 0, 0, 0), 49);
        assert_eq!(astrakeys_normalize_windows_vk(0x31, 1, 0, 0), 33);
        assert_eq!(astrakeys_normalize_windows_vk(0xDB, 0, 0, 0), 91);
        assert_eq!(astrakeys_normalize_windows_vk(0xDB, 1, 0, 0), 123);
        assert_eq!(astrakeys_normalize_windows_vk(0xE2, 1, 0, 0), 62);
    }

    #[test]
    fn rejects_unknown_keys_and_invalid_flags() {
        assert_eq!(astrakeys_normalize_windows_vk(0xFF, 0, 0, 0), -1);
        assert_eq!(astrakeys_normalize_windows_vk(0x51, 2, 0, 0), -1);
    }
}


// --- Built-in audio synthesis -------------------------------------------------

const ERR_AUDIO_INVALID_RATE: i64 = -6;
const ERR_AUDIO_INVALID_VOLUME: i64 = -7;
const ERR_AUDIO_INVALID_VOICE: i64 = -8;
const ERR_AUDIO_BUFFER_CAPACITY: i64 = -9;
const NO_RELEASE_FRAME: u64 = u64::MAX;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct AudioVoice {
    pub note_id: u64,
    pub frequency_hz: f64,
    pub start_frame: u64,
    /// u64::MAX means the note has not been released.
    pub release_frame: u64,
    pub velocity: f32,
}

/// Render one interleaved stereo float32 block without allocating memory.
///
/// finished_mask[i] is set when voice i has completed its 300 ms release
/// tail. The caller owns all buffers, so this function is safe to call from an
/// audio callback without allocating or taking any application locks.
#[no_mangle]
pub unsafe extern "C" fn astrakeys_synthesize_audio_block(
    voices: *const AudioVoice,
    voice_count: usize,
    current_frame: u64,
    frames: usize,
    sample_rate: f64,
    volume: f32,
    output: *mut f32,
    output_capacity: usize,
    finished_mask: *mut u8,
    finished_capacity: usize,
) -> i64 {
    if !sample_rate.is_finite() || sample_rate <= 0.0 {
        return ERR_AUDIO_INVALID_RATE;
    }
    if !volume.is_finite() {
        return ERR_AUDIO_INVALID_VOLUME;
    }
    if voice_count > 0 && voices.is_null() {
        return ERR_NULL_POINTER;
    }
    if voice_count > 0 && finished_mask.is_null() {
        return ERR_NULL_POINTER;
    }
    if finished_capacity < voice_count {
        return ERR_AUDIO_BUFFER_CAPACITY;
    }

    let sample_count = match frames.checked_mul(2) {
        Some(value) => value,
        None => return ERR_AUDIO_BUFFER_CAPACITY,
    };
    if sample_count > 0 && output.is_null() {
        return ERR_NULL_POINTER;
    }
    if output_capacity < sample_count {
        return ERR_AUDIO_BUFFER_CAPACITY;
    }

    // SAFETY: the caller guarantees that each non-null pointer references the
    // declared number of readable/writable elements for this call.
    let voice_slice = if voice_count == 0 {
        &[][..]
    } else {
        unsafe { slice::from_raw_parts(voices, voice_count) }
    };
    let samples = if sample_count == 0 {
        &mut [][..]
    } else {
        unsafe { slice::from_raw_parts_mut(output, sample_count) }
    };
    let finished = if voice_count == 0 {
        &mut [][..]
    } else {
        unsafe { slice::from_raw_parts_mut(finished_mask, voice_count) }
    };

    for mask in finished.iter_mut() {
        *mask = 0;
    }
    samples.fill(0.0);

    if frames == 0 || voice_slice.is_empty() {
        return 0;
    }

    for voice in voice_slice {
        if !voice.frequency_hz.is_finite()
            || voice.frequency_hz < 0.0
            || !voice.velocity.is_finite()
        {
            return ERR_AUDIO_INVALID_VOICE;
        }
    }

    const ATTACK_SECONDS: f64 = 0.004;
    const DECAY_SECONDS: f64 = 0.08;
    const SUSTAIN_LEVEL: f64 = 0.65;
    const RELEASE_SECONDS: f64 = 0.3;
    const TWO_PI: f64 = 2.0 * std::f64::consts::PI;

    let safe_volume = f64::from(volume).clamp(0.0, 1.0);
    let last_frame = current_frame.saturating_add((frames - 1) as u64);

    for (voice_index, voice) in voice_slice.iter().enumerate() {
        if voice.release_frame != NO_RELEASE_FRAME {
            let release_age =
                (last_frame as f64 - voice.release_frame as f64) / sample_rate;
            if release_age > RELEASE_SECONDS {
                finished[voice_index] = 1;
            }
        }

        let amplitude = 0.22 * f64::from(voice.velocity);
        for frame_offset in 0..frames {
            let absolute_frame = current_frame.saturating_add(frame_offset as u64);
            let age_frames = absolute_frame as f64 - voice.start_frame as f64;
            let age_seconds = age_frames.max(0.0) / sample_rate;

            let mut envelope = if age_seconds < ATTACK_SECONDS {
                age_seconds / ATTACK_SECONDS
            } else if age_seconds < ATTACK_SECONDS + DECAY_SECONDS {
                1.0
                    - (1.0 - SUSTAIN_LEVEL)
                        * ((age_seconds - ATTACK_SECONDS) / DECAY_SECONDS)
            } else {
                SUSTAIN_LEVEL
            };

            if voice.release_frame != NO_RELEASE_FRAME {
                let release_age =
                    (absolute_frame as f64 - voice.release_frame as f64) / sample_rate;
                if release_age >= 0.0 {
                    // Fade smoothly to exact silence at the same 300 ms
                    // boundary used by finished_mask, avoiding a 9% cutoff.
                    let release_ratio =
                        (1.0 - release_age / RELEASE_SECONDS).clamp(0.0, 1.0);
                    envelope *= release_ratio * release_ratio;
                }
            }

            let phase = TWO_PI * voice.frequency_hz * age_frames / sample_rate;
            let wave = phase.sin()
                + 0.35 * (2.0 * phase).sin()
                + 0.18 * (3.0 * phase).sin()
                + 0.08 * (4.0 * phase).sin();
            let sample = wave * amplitude * envelope;
            let sample_index = frame_offset * 2;
            samples[sample_index] += sample as f32;
            samples[sample_index + 1] += sample as f32;
        }
    }

    for frame in 0..frames {
        let sample_index = frame * 2;
        let left = f64::from(samples[sample_index]) * safe_volume;
        let shaped = (left * 0.8).tanh() * 0.9;
        let output_sample = shaped as f32;
        samples[sample_index] = output_sample;
        samples[sample_index + 1] = output_sample;
    }

    voice_count as i64
}

#[cfg(test)]
mod audio_synthesis_tests {
    use super::{astrakeys_synthesize_audio_block, AudioVoice, NO_RELEASE_FRAME};

    #[test]
    fn synthesizes_finite_stereo_samples() {
        let voices = [AudioVoice {
            note_id: 69,
            frequency_hz: 440.0,
            start_frame: 0,
            release_frame: NO_RELEASE_FRAME,
            velocity: 0.8,
        }];
        let mut output = [0.0_f32; 1024];
        let mut finished = [0_u8; 1];

        let result = unsafe {
            astrakeys_synthesize_audio_block(
                voices.as_ptr(),
                voices.len(),
                0,
                512,
                44_100.0,
                0.7,
                output.as_mut_ptr(),
                output.len(),
                finished.as_mut_ptr(),
                finished.len(),
            )
        };

        assert_eq!(result, 1);
        assert!(output.iter().all(|sample| sample.is_finite()));
        assert!(output.iter().any(|sample| sample.abs() > 0.0001));
        for frame in 0..512 {
            assert_eq!(output[frame * 2], output[frame * 2 + 1]);
            assert!(output[frame * 2].abs() <= 0.9);
        }
        assert_eq!(finished, [0]);
    }

    #[test]
    fn marks_a_voice_after_its_release_tail() {
        let voices = [AudioVoice {
            note_id: 60,
            frequency_hz: 261.63,
            start_frame: 0,
            release_frame: 0,
            velocity: 1.0,
        }];
        let mut output = [0.0_f32; 1024];
        let mut finished = [0_u8; 1];

        let result = unsafe {
            astrakeys_synthesize_audio_block(
                voices.as_ptr(),
                voices.len(),
                44_100,
                512,
                44_100.0,
                1.0,
                output.as_mut_ptr(),
                output.len(),
                finished.as_mut_ptr(),
                finished.len(),
            )
        };

        assert_eq!(result, 1);
        assert_eq!(finished, [1]);
    }

    #[test]
    fn empty_voice_list_outputs_silence() {
        let mut output = [1.0_f32; 16];
        let result = unsafe {
            astrakeys_synthesize_audio_block(
                std::ptr::null(),
                0,
                0,
                8,
                44_100.0,
                1.0,
                output.as_mut_ptr(),
                output.len(),
                std::ptr::null_mut(),
                0,
            )
        };
        assert_eq!(result, 0);
        assert!(output.iter().all(|sample| *sample == 0.0));
    }

    #[test]
    fn rejects_invalid_sample_rate_and_insufficient_buffer() {
        let mut output = [0.0_f32; 8];
        let mut finished = [0_u8; 1];
        let voice = [AudioVoice {
            note_id: 1,
            frequency_hz: 440.0,
            start_frame: 0,
            release_frame: NO_RELEASE_FRAME,
            velocity: 1.0,
        }];

        let invalid_rate = unsafe {
            astrakeys_synthesize_audio_block(
                voice.as_ptr(), 1, 0, 4, 0.0, 1.0,
                output.as_mut_ptr(), output.len(), finished.as_mut_ptr(), 1,
            )
        };
        assert_eq!(invalid_rate, -6);

        let insufficient = unsafe {
            astrakeys_synthesize_audio_block(
                voice.as_ptr(), 1, 0, 4, 44_100.0, 1.0,
                output.as_mut_ptr(), 4, finished.as_mut_ptr(), 1,
            )
        };
        assert_eq!(insufficient, -9);
    }
}

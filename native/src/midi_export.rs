//! Convert AstraKeys notation into Standard MIDI File bytes.

use std::collections::HashMap;
use std::ptr;

use astrakeys_playback::midi_file::{astrakeys_write_midi_file, MidiWriteNote};

use crate::notation::{key_to_midi, sanitize_note_text, TimedAction, TIMED_MARKER};

const LOW_CTRL_KEYS: &str = "1234567890qwert";
const HIGH_CTRL_KEYS: &str = "yuiopasdfghj";

fn midi_pitch_for_key(character: char, ctrl: bool) -> Option<u8> {
    if ctrl {
        if let Some(index) = LOW_CTRL_KEYS.chars().position(|key| key == character) {
            return Some(21 + index as u8);
        }
        if let Some(index) = HIGH_CTRL_KEYS.chars().position(|key| key == character) {
            return Some(97 + index as u8);
        }
        return None;
    }

    key_to_midi(character).and_then(|pitch| u8::try_from(pitch).ok())
}
use crate::playback::{
    build_song_playback_schedule, PlaybackScheduleError, ScheduledPlaybackEvent,
};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum MidiExportError {
    InvalidTempo,
    Schedule(PlaybackScheduleError),
    UnsupportedKey(char),
    NoPlayableNotes,
    Writer(i64),
    InvalidWriterLength,
}

impl std::fmt::Display for MidiExportError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::InvalidTempo => formatter.write_str("Tempo must be between 40 and 300 BPM."),
            Self::Schedule(error) => write!(formatter, "Could not parse song notation: {error:?}"),
            Self::UnsupportedKey(key) => {
                write!(formatter, "The notation key {key:?} has no MIDI pitch mapping.")
            }
            Self::NoPlayableNotes => formatter.write_str("The selected song contains no MIDI notes."),
            Self::Writer(code) => write!(formatter, "The MIDI writer returned error {code}."),
            Self::InvalidWriterLength => formatter.write_str("The MIDI writer returned an invalid buffer length."),
        }
    }
}

impl std::error::Error for MidiExportError {}

#[derive(Clone, Copy)]
struct ActiveNote {
    pitch: u8,
    start_seconds: f64,
}

fn finish_note(notes: &mut Vec<MidiWriteNote>, active: ActiveNote, end_seconds: f64, bpm: i32) {
    // Preserve the actual key-down/key-up duration. The SMF writer rounds
    // to 480 PPQ and enforces a one-tick minimum for zero-length notes.
    let duration_seconds = (end_seconds - active.start_seconds).max(0.0);
    let beats_per_second = f64::from(bpm) / 60.0;
    notes.push(MidiWriteNote {
        pitch: active.pitch,
        velocity: 100,
        start_beats: active.start_seconds * beats_per_second,
        duration_beats: duration_seconds * beats_per_second,
    });
}

fn notes_from_schedule(
    schedule: &[ScheduledPlaybackEvent],
    bpm: i32,
) -> Result<Vec<MidiWriteNote>, MidiExportError> {
    let mut active = HashMap::<(char, bool), ActiveNote>::new();
    let mut notes = Vec::new();

    for event in schedule {
        for character in event.key.chars() {
            match event.action {
                TimedAction::Press => {
                    let pitch = midi_pitch_for_key(character, event.ctrl)
                        .filter(|value| *value <= 127)
                        .ok_or(MidiExportError::UnsupportedKey(character))?;
                    // A repeated press closes the previous note instead of
                    // leaving it permanently open in the exported MIDI file.
                    if let Some(previous) = active.insert(
                        (character, event.ctrl),
                        ActiveNote {
                            pitch,
                            start_seconds: event.deadline_seconds,
                        },
                    ) {
                        finish_note(&mut notes, previous, event.deadline_seconds, bpm);
                    }
                }
                TimedAction::Release => {
                    if let Some(previous) = active.remove(&(character, event.ctrl)) {
                        finish_note(&mut notes, previous, event.deadline_seconds, bpm);
                    }
                }
            }
        }
    }

    // Match AstraKeys' established quarter-second tail for missing releases.
    for (_, note) in active {
        finish_note(&mut notes, note, note.start_seconds + 0.25, bpm);
    }

    notes.sort_by(|left, right| {
        left.start_beats
            .total_cmp(&right.start_beats)
            .then_with(|| left.pitch.cmp(&right.pitch))
    });

    if notes.is_empty() {
        return Err(MidiExportError::NoPlayableNotes);
    }
    Ok(notes)
}

fn notes_from_plain_schedule(
    schedule: &[ScheduledPlaybackEvent],
    bpm: i32,
) -> Result<Vec<MidiWriteNote>, MidiExportError> {
    // Plain text has note onsets but no authored key-up timestamps. Use a
    // musical 90% gate of the beat interval rather than the 35 ms keyboard
    // pulse used by the live no-pedal player.
    let beats_per_second = f64::from(bpm) / 60.0;
    let default_duration_beats = 0.9;
    let mut notes = Vec::new();

    for event in schedule.iter().filter(|event| event.action == TimedAction::Press) {
        for character in event.key.chars() {
            let pitch = midi_pitch_for_key(character, event.ctrl)
                .filter(|value| *value <= 127)
                .ok_or(MidiExportError::UnsupportedKey(character))?;
            notes.push(MidiWriteNote {
                pitch,
                velocity: 100,
                start_beats: event.deadline_seconds * beats_per_second,
                duration_beats: default_duration_beats,
            });
        }
    }

    notes.sort_by(|left, right| {
        left.start_beats
            .total_cmp(&right.start_beats)
            .then_with(|| left.pitch.cmp(&right.pitch))
    });
    if notes.is_empty() {
        return Err(MidiExportError::NoPlayableNotes);
    }
    Ok(notes)
}

fn encode_midi(notes: &[MidiWriteNote], bpm: i32) -> Result<Vec<u8>, MidiExportError> {
    let required = unsafe {
        astrakeys_write_midi_file(
            notes.as_ptr(),
            notes.len(),
            f64::from(bpm),
            ptr::null_mut(),
            0,
        )
    };
    if required < 0 {
        return Err(MidiExportError::Writer(required));
    }
    let length = usize::try_from(required).map_err(|_| MidiExportError::InvalidWriterLength)?;
    if length == 0 {
        return Err(MidiExportError::InvalidWriterLength);
    }

    let mut bytes = vec![0_u8; length];
    let actual = unsafe {
        astrakeys_write_midi_file(
            notes.as_ptr(),
            notes.len(),
            f64::from(bpm),
            bytes.as_mut_ptr(),
            bytes.len(),
        )
    };
    if actual != required {
        return Err(if actual < 0 {
            MidiExportError::Writer(actual)
        } else {
            MidiExportError::InvalidWriterLength
        });
    }
    Ok(bytes)
}

/// Export plain or timed AstraKeys notation to a self-contained SMF type-0 file.
pub fn export_song_to_midi_bytes(song: &str, bpm: i32) -> Result<Vec<u8>, MidiExportError> {
    if !(40..=300).contains(&bpm) {
        return Err(MidiExportError::InvalidTempo);
    }
    let normalized = sanitize_note_text(song);
    let is_timed = normalized.starts_with(TIMED_MARKER);
    let schedule = build_song_playback_schedule(&normalized, bpm, 1.0)
        .map_err(MidiExportError::Schedule)?;
    let notes = if is_timed {
        notes_from_schedule(&schedule, bpm)?
    } else {
        notes_from_plain_schedule(&schedule, bpm)?
    };
    encode_midi(&notes, bpm)
}

#[cfg(test)]
mod tests {
    use super::*;
    use astrakeys_playback::midi_file::{astrakeys_parse_midi_file, MidiFileEvent};

    fn parse(bytes: &[u8]) -> Vec<MidiFileEvent> {
        let count = unsafe {
            astrakeys_parse_midi_file(
                bytes.as_ptr(),
                bytes.len(),
                ptr::null_mut(),
                0,
                ptr::null_mut(),
            )
        };
        assert!(count >= 0);
        let mut events = vec![MidiFileEvent::default(); count as usize];
        let parsed = unsafe {
            astrakeys_parse_midi_file(
                bytes.as_ptr(),
                bytes.len(),
                events.as_mut_ptr(),
                events.len(),
                ptr::null_mut(),
            )
        };
        assert_eq!(parsed, count);
        events
    }

    #[test]
    fn exports_plain_chords_as_simultaneous_midi_notes() {
        let bytes = export_song_to_midi_bytes("[qwe]", 120).unwrap();
        let events = parse(&bytes);
        let presses: Vec<_> = events.iter().filter(|event| event.event_type == 1).collect();
        let releases: Vec<_> = events.iter().filter(|event| event.event_type == 2).collect();

        assert_eq!(presses.len(), 3);
        assert_eq!(releases.len(), 3);
        assert!(presses.iter().all(|event| event.time_seconds == 0.0));
        // A plain quarter-beat notation cell gets a 90% musical gate at 120 BPM.
        assert!(releases.iter().all(|event| (event.time_seconds - 0.45).abs() < 0.001));
    }

    #[test]
    fn exports_timed_note_holds_with_their_explicit_duration() {
        let bytes = export_song_to_midi_bytes(
            "q {0ms press} q {120ms release}",
            120,
        )
        .unwrap();
        let events = parse(&bytes);
        assert_eq!(events.len(), 2);
        assert_eq!(events[0].event_type, 1);
        assert_eq!(events[1].event_type, 2);
        assert!((events[1].time_seconds - 0.12).abs() < 0.001);
    }

    #[test]
    fn rounds_zero_length_notes_to_one_midi_tick_not_a_fixed_hold() {
        let bytes = export_song_to_midi_bytes(
            "q {0ms press} q {0ms release}",
            120,
        )
        .unwrap();
        let events = parse(&bytes);
        assert_eq!(events.len(), 2);
        assert_eq!(events[0].event_type, 1);
        assert_eq!(events[1].event_type, 2);
        assert!((events[1].time_seconds - (0.5 / 480.0)).abs() < 0.00001);
    }

    #[test]
    fn exports_extended_ctrl_range_keys_to_their_original_midi_pitches() {
        let bytes = export_song_to_midi_bytes(
            "~1 {0ms press} ~1 {120ms release} ~y {200ms press} ~y {320ms release}",
            120,
        )
        .unwrap();
        let events = parse(&bytes);
        let pitches: Vec<_> = events
            .iter()
            .filter(|event| event.event_type == 1)
            .map(|event| event.data1)
            .collect();
        assert_eq!(pitches, vec![21, 97]);
    }

    #[test]
    fn rejects_empty_unsupported_and_out_of_range_input() {
        assert_eq!(
            export_song_to_midi_bytes("  ", 120),
            Err(MidiExportError::Schedule(PlaybackScheduleError::EmptySong))
        );
        assert_eq!(
            export_song_to_midi_bytes("q", 20),
            Err(MidiExportError::InvalidTempo)
        );
        assert_eq!(
            export_song_to_midi_bytes("?", 120),
            Err(MidiExportError::UnsupportedKey('?'))
        );
    }
}

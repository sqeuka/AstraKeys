//! MIDI/KAR import into AstraKeys' absolute 0.1 ms timed notation.

use std::collections::{BTreeMap, HashMap, VecDeque};
use std::path::Path;
use std::ptr;

use astrakeys_playback::midi_file::{astrakeys_parse_midi_file, MidiFileEvent};

use crate::notation::{key_to_midi, ROBLOX_KEYS, TIMED_GRID_STEP_MS, TIMED_MARKER};

const MAX_MIDI_FILE_BYTES: u64 = 64 * 1024 * 1024;
const MAX_MIDI_EVENTS: usize = 2_000_000;
const MAX_MIDI_SECONDS: f64 = 24.0 * 60.0 * 60.0;
const GRID_UNITS_PER_SECOND: f64 = 1000.0 / TIMED_GRID_STEP_MS;
const LOW_CTRL_KEYS: &str = "1234567890qwert";
const HIGH_CTRL_KEYS: &str = "yuiopasdfghj";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum MidiImportError {
    UnsupportedExtension,
    FileTooLarge,
    FileRead(String),
    Parser(i64),
    TooManyEvents,
    InvalidDuration,
    NoPlayableNotes,
}

impl std::fmt::Display for MidiImportError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::UnsupportedExtension => formatter.write_str("Choose a .mid, .midi, or .kar file."),
            Self::FileTooLarge => formatter.write_str("The MIDI file exceeds the 64 MiB import limit."),
            Self::FileRead(error) => write!(formatter, "Could not read the MIDI file: {error}"),
            Self::Parser(code) => {
                let reason = match code {
                    -21 => "invalid MIDI header",
                    -22 => "invalid or truncated MIDI track",
                    -23 => "MIDI type 2 is not supported",
                    -24 => "invalid MIDI time division",
                    _ => "invalid Standard MIDI File",
                };
                write!(formatter, "MIDI parse failed ({reason}, code {code}).")
            }
            Self::TooManyEvents => formatter.write_str("The MIDI file contains too many events (limit: 2,000,000)."),
            Self::InvalidDuration => formatter.write_str("The MIDI file contains a time outside the supported 24-hour range."),
            Self::NoPlayableNotes => formatter.write_str("No supported playable notes were found in this MIDI file."),
        }
    }
}

impl std::error::Error for MidiImportError {}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MidiImportResult {
    pub notation: String,
    pub note_count: usize,
    pub skipped_pitch_count: usize,
}

/// Optional MIDI import behavior. Both options default to the legacy-compatible
/// behavior: ignore percussion channel 10 and ignore sustain-pedal CC64.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct MidiImportOptions {
    pub include_drums: bool,
    pub respect_sustain: bool,
}

#[derive(Clone, Copy, Debug)]
struct Note {
    start_seconds: f64,
    end_seconds: f64,
    pitch: u8,
}

#[derive(Clone, Copy, Debug)]
struct GridNote {
    start: u64,
    end: u64,
    pitch: u8,
    key: char,
    ctrl: bool,
}

#[derive(Clone, Debug)]
struct RenderEvent {
    grid: u64,
    priority: u8,
    pitch: u8,
    token: String,
}

fn parse_events(bytes: &[u8]) -> Result<(Vec<MidiFileEvent>, f64), MidiImportError> {
    if bytes.len() as u64 > MAX_MIDI_FILE_BYTES {
        return Err(MidiImportError::FileTooLarge);
    }

    let mut end_time = 0.0_f64;
    let required = unsafe {
        astrakeys_parse_midi_file(
            bytes.as_ptr(),
            bytes.len(),
            ptr::null_mut(),
            0,
            &mut end_time,
        )
    };
    if required < 0 {
        return Err(MidiImportError::Parser(required));
    }
    let count = usize::try_from(required).map_err(|_| MidiImportError::TooManyEvents)?;
    if count > MAX_MIDI_EVENTS {
        return Err(MidiImportError::TooManyEvents);
    }
    if !end_time.is_finite() || !(0.0..=MAX_MIDI_SECONDS).contains(&end_time) {
        return Err(MidiImportError::InvalidDuration);
    }

    let mut events = vec![MidiFileEvent::default(); count];
    if count > 0 {
        let parsed = unsafe {
            astrakeys_parse_midi_file(
                bytes.as_ptr(),
                bytes.len(),
                events.as_mut_ptr(),
                events.len(),
                &mut end_time,
            )
        };
        if parsed < 0 {
            return Err(MidiImportError::Parser(parsed));
        }
        if parsed != required {
            return Err(MidiImportError::Parser(-25));
        }
    }
    Ok((events, end_time))
}

fn push_note(notes: &mut Vec<Note>, start_seconds: f64, end_seconds: f64, pitch: u8) {
    notes.push(Note {
        start_seconds,
        end_seconds: end_seconds.max(start_seconds),
        pitch,
    });
}

/// Pair MIDI note edges, optionally applying per-channel sustain and controller
/// semantics. Queues preserve FIFO pairing for repeated same-pitch note-ons.
fn collect_notes(
    events: &[MidiFileEvent],
    file_end_time: f64,
    options: MidiImportOptions,
) -> Vec<Note> {
    let mut active = HashMap::<(u8, u8), VecDeque<f64>>::new();
    let mut pedal_down = HashMap::<u8, bool>::new();
    let mut sustained = HashMap::<u8, Vec<(f64, u8)>>::new();
    let mut notes = Vec::new();

    for event in events {
        if event.channel == 9 && !options.include_drums {
            continue;
        }
        if !event.time_seconds.is_finite()
            || event.time_seconds < 0.0
            || event.time_seconds > MAX_MIDI_SECONDS
        {
            continue;
        }

        let channel = event.channel;
        let id = (channel, event.data1);
        match event.event_type {
            1 if event.data2 > 0 => {
                active.entry(id).or_default().push_back(event.time_seconds);
            }
            2 => {
                let start_seconds = active.get_mut(&id).and_then(VecDeque::pop_front);
                if let Some(start_seconds) = start_seconds {
                    if options.respect_sustain && pedal_down.get(&channel).copied().unwrap_or(false) {
                        sustained.entry(channel).or_default().push((start_seconds, event.data1));
                    } else {
                        push_note(&mut notes, start_seconds, event.time_seconds, event.data1);
                    }
                }
                if active.get(&id).is_some_and(VecDeque::is_empty) {
                    active.remove(&id);
                }
            }
            3 => match event.data1 {
                // CC64: sustain pedal. A transition from down to up releases
                // every note currently held by the pedal on this channel.
                64 if options.respect_sustain => {
                    let was_down = pedal_down.get(&channel).copied().unwrap_or(false);
                    let is_down = event.data2 >= 64;
                    pedal_down.insert(channel, is_down);
                    if was_down && !is_down {
                        if let Some(pending) = sustained.remove(&channel) {
                            for (start, pitch) in pending {
                                push_note(&mut notes, start, event.time_seconds, pitch);
                            }
                        }
                    }
                }
                // CC120: All Sound Off closes both physically-held and
                // sustain-held notes immediately, irrespective of pedal state.
                120 => {
                    let keys: Vec<(u8, u8)> = active
                        .keys()
                        .copied()
                        .filter(|(active_channel, _)| *active_channel == channel)
                        .collect();
                    for key in keys {
                        if let Some(queue) = active.remove(&key) {
                            for start in queue {
                                push_note(&mut notes, start, event.time_seconds, key.1);
                            }
                        }
                    }
                    if let Some(pending) = sustained.remove(&channel) {
                        for (start, pitch) in pending {
                            push_note(&mut notes, start, event.time_seconds, pitch);
                        }
                    }
                }
                // CC121: Reset All Controllers. The legacy converter releases
                // sustain-held notes on this event when sustain handling is on.
                121 if options.respect_sustain => {
                    pedal_down.insert(channel, false);
                    if let Some(pending) = sustained.remove(&channel) {
                        for (start, pitch) in pending {
                            push_note(&mut notes, start, event.time_seconds, pitch);
                        }
                    }
                }
                // CC123: All Notes Off. Notes still gated by an active sustain
                // pedal continue until pedal-up; otherwise they end now.
                123 => {
                    let sustain_is_down =
                        options.respect_sustain && pedal_down.get(&channel).copied().unwrap_or(false);
                    let keys: Vec<(u8, u8)> = active
                        .keys()
                        .copied()
                        .filter(|(active_channel, _)| *active_channel == channel)
                        .collect();
                    for key in keys {
                        if let Some(queue) = active.remove(&key) {
                            for start in queue {
                                if sustain_is_down {
                                    sustained.entry(channel).or_default().push((start, key.1));
                                } else {
                                    push_note(&mut notes, start, event.time_seconds, key.1);
                                }
                            }
                        }
                    }
                }
                _ => {}
            },
            _ => {}
        }
    }

    // Any note edge or sustain-held note left open at end-of-file is clipped to
    // the actual MIDI file end, matching the previous converter's behavior.
    for ((_, pitch), queue) in active {
        for start in queue {
            push_note(&mut notes, start, file_end_time, pitch);
        }
    }
    for pending in sustained.into_values() {
        for (start, pitch) in pending {
            push_note(&mut notes, start, file_end_time, pitch);
        }
    }

    notes
}

fn notation_key_for_pitch(pitch: u8) -> Option<(char, bool)> {
    match pitch {
        21..=35 => LOW_CTRL_KEYS
            .chars()
            .nth(usize::from(pitch - 21))
            .map(|key| (key, true)),
        36..=96 => ROBLOX_KEYS
            .chars()
            .find(|key| key_to_midi(*key) == Some(i32::from(pitch)))
            .map(|key| (key, false)),
        97..=108 => HIGH_CTRL_KEYS
            .chars()
            .nth(usize::from(pitch - 97))
            .map(|key| (key, true)),
        _ => None,
    }
}

fn seconds_to_grid(seconds: f64, origin: f64) -> Result<u64, MidiImportError> {
    let relative = (seconds - origin).max(0.0);
    if !relative.is_finite() || relative > MAX_MIDI_SECONDS {
        return Err(MidiImportError::InvalidDuration);
    }
    Ok((relative * GRID_UNITS_PER_SECOND).round() as u64)
}

fn prepare_grid_notes(
    notes: &[Note],
) -> Result<(Vec<GridNote>, usize), MidiImportError> {
    let mut supported = BTreeMap::<u8, Vec<Note>>::new();
    let mut skipped = 0usize;

    for note in notes {
        if !note.start_seconds.is_finite()
            || !note.end_seconds.is_finite()
            || note.start_seconds < 0.0
            || note.end_seconds < note.start_seconds
        {
            continue;
        }
        if notation_key_for_pitch(note.pitch).is_none() {
            skipped += 1;
            continue;
        }
        supported.entry(note.pitch).or_default().push(*note);
    }
    if supported.is_empty() {
        return Err(MidiImportError::NoPlayableNotes);
    }

    // Normalize against the first supported note, just like the desktop converter.
    let origin = supported
        .values()
        .flatten()
        .map(|note| note.start_seconds)
        .min_by(|left, right| left.total_cmp(right))
        .ok_or(MidiImportError::NoPlayableNotes)?;

    let mut output = Vec::new();
    for (pitch, pitch_notes) in supported {
        let (key, ctrl) =
            notation_key_for_pitch(pitch).ok_or(MidiImportError::NoPlayableNotes)?;
        let mut spans = Vec::with_capacity(pitch_notes.len());
        for note in pitch_notes {
            let start = seconds_to_grid(note.start_seconds, origin)?;
            let end = seconds_to_grid(note.end_seconds, origin)?.max(start.saturating_add(1));
            spans.push((start, end));
        }
        spans.sort_by_key(|(start, end)| (*start, *end));

        // Merge same-pitch notes with an identical onset, then truncate an
        // earlier hold when the same physical keyboard key is played again.
        let mut merged: Vec<(u64, u64)> = Vec::with_capacity(spans.len());
        for (start, end) in spans {
            if let Some(last) = merged.last_mut() {
                if last.0 == start {
                    last.1 = last.1.max(end);
                    continue;
                }
            }
            merged.push((start, end));
        }

        for index in 0..merged.len() {
            let (start, mut end) = merged[index];
            if let Some((next_start, _)) = merged.get(index + 1) {
                end = end.min(*next_start);
            }
            end = end.max(start.saturating_add(1));
            output.push(GridNote {
                start,
                end,
                pitch,
                key,
                ctrl,
            });
        }
    }

    output.sort_by_key(|note| (note.start, note.end, note.pitch));
    if output.is_empty() {
        return Err(MidiImportError::NoPlayableNotes);
    }
    Ok((output, skipped))
}

fn render_timed_notation(notes: &[GridNote]) -> String {
    // Group notes only when both onset and release match. This produces proper
    // bracketed chords without causing the timed parser to synthesize a
    // different release for notes with different durations.
    let mut groups = BTreeMap::<(u64, u64, bool), Vec<(u8, char)>>::new();
    for note in notes {
        groups
            .entry((note.start, note.end, note.ctrl))
            .or_default()
            .push((note.pitch, note.key));
    }

    let mut events = Vec::<RenderEvent>::new();
    for ((start, end, ctrl), mut keys) in groups {
        keys.sort_by_key(|(pitch, _)| *pitch);
        if !ctrl && keys.len() > 1 {
            let chord: String = keys.iter().map(|(_, key)| *key).collect();
            events.push(RenderEvent {
                grid: start,
                priority: 1,
                pitch: keys[0].0,
                token: format!("[{chord}] {{{start}g press}}"),
            });
            events.push(RenderEvent {
                grid: end,
                priority: 0,
                pitch: keys[0].0,
                token: format!("[{chord}] {{{end}g release}}"),
            });
        } else {
            for (pitch, key) in keys {
                let prefix = if ctrl { "~" } else { "" };
                events.push(RenderEvent {
                    grid: start,
                    priority: 1,
                    pitch,
                    token: format!("{prefix}{key} {{{start}g press}}"),
                });
                events.push(RenderEvent {
                    grid: end,
                    priority: 0,
                    pitch,
                    token: format!("{prefix}{key} {{{end}g release}}"),
                });
            }
        }
    }

    // Note-off events sort before note-on events at the same timestamp.
    events.sort_by_key(|event| (event.grid, event.priority, event.pitch));
    let tokens = events
        .into_iter()
        .map(|event| event.token)
        .collect::<Vec<_>>()
        .join(" ");
    format!("{TIMED_MARKER}{tokens}")
}

/// Convert a Standard MIDI File byte buffer with the legacy-compatible defaults.
pub fn import_midi_bytes(bytes: &[u8]) -> Result<MidiImportResult, MidiImportError> {
    import_midi_bytes_with_options(bytes, MidiImportOptions::default())
}

/// Convert MIDI/KAR bytes into portable AstraKeys timed notation.
///
/// Events are kept on a 0.1 ms integer grid, preserving tempo maps and exact
/// note-on/note-off spacing. Drums are ignored and sustain CC64 is ignored by
/// default; both behaviors can be enabled explicitly through `options`.
pub fn import_midi_bytes_with_options(
    bytes: &[u8],
    options: MidiImportOptions,
) -> Result<MidiImportResult, MidiImportError> {
    if bytes.len() as u64 > MAX_MIDI_FILE_BYTES {
        return Err(MidiImportError::FileTooLarge);
    }
    if bytes.len() < 14 {
        return Err(MidiImportError::Parser(-21));
    }

    let (events, end_time) = parse_events(bytes)?;
    if end_time > MAX_MIDI_SECONDS {
        return Err(MidiImportError::InvalidDuration);
    }
    let notes = collect_notes(&events, end_time, options);
    if notes.is_empty() {
        return Err(MidiImportError::NoPlayableNotes);
    }
    let (grid_notes, skipped_pitch_count) = prepare_grid_notes(&notes)?;
    let note_count = grid_notes.len();
    let notation = render_timed_notation(&grid_notes);

    Ok(MidiImportResult {
        notation,
        note_count,
        skipped_pitch_count,
    })
}

pub fn import_midi_file(path: &Path) -> Result<MidiImportResult, MidiImportError> {
    import_midi_file_with_options(path, MidiImportOptions::default())
}

pub fn import_midi_file_with_options(
    path: &Path,
    options: MidiImportOptions,
) -> Result<MidiImportResult, MidiImportError> {
    let extension = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase();
    if !matches!(extension.as_str(), "mid" | "midi" | "kar") {
        return Err(MidiImportError::UnsupportedExtension);
    }
    let metadata = std::fs::metadata(path)
        .map_err(|error| MidiImportError::FileRead(error.to_string()))?;
    if !metadata.is_file() {
        return Err(MidiImportError::FileRead("path is not a regular file".to_owned()));
    }
    if metadata.len() > MAX_MIDI_FILE_BYTES {
        return Err(MidiImportError::FileTooLarge);
    }
    let bytes = std::fs::read(path)
        .map_err(|error| MidiImportError::FileRead(error.to_string()))?;
    import_midi_bytes_with_options(&bytes, options)
}

#[cfg(test)]
mod tests {
    use super::*;
    use astrakeys_playback::midi_file::{astrakeys_write_midi_file, MidiWriteNote};
    use crate::notation::{parse_timed_note_text, TimedAction};

    fn make_midi(notes: &[MidiWriteNote], bpm: f64) -> Vec<u8> {
        let needed = unsafe {
            astrakeys_write_midi_file(
                notes.as_ptr(),
                notes.len(),
                bpm,
                ptr::null_mut(),
                0,
            )
        };
        assert!(needed > 0);
        let mut bytes = vec![0_u8; needed as usize];
        let written = unsafe {
            astrakeys_write_midi_file(
                notes.as_ptr(),
                notes.len(),
                bpm,
                bytes.as_mut_ptr(),
                bytes.len(),
            )
        };
        assert_eq!(written, needed);
        bytes
    }

    #[test]
    fn imports_timed_notes_and_keeps_simultaneous_onsets() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 53, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 55, velocity: 95, start_beats: 0.0, duration_beats: 1.0 },
            ],
            120.0,
        );
        let imported = import_midi_bytes(&bytes).unwrap();
        assert_eq!(imported.note_count, 2);
        let parsed = parse_timed_note_text(&imported.notation, 125.0, 120.0)
            .unwrap()
            .unwrap();
        let presses: Vec<_> = parsed.iter().filter(|event| event.action == TimedAction::Press).collect();
        let releases: Vec<_> = parsed.iter().filter(|event| event.action == TimedAction::Release).collect();
        assert_eq!(presses.len(), 2);
        assert!(presses.iter().all(|event| event.time_seconds.abs() < 0.00001));
        assert_eq!(releases.len(), 2);
        assert!((releases[0].time_seconds - 0.25).abs() < 0.0001);
        assert!((releases[1].time_seconds - 0.5).abs() < 0.0001);
    }

    #[test]
    fn equal_length_simultaneous_notes_are_rendered_as_a_true_chord() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 53, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 55, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
            ],
            120.0,
        );
        let imported = import_midi_bytes(&bytes).unwrap();
        assert!(imported.notation.contains("[qw] {0g press}"));
        assert!(imported.notation.contains("[qw] {2500g release}"));
        let parsed = parse_timed_note_text(&imported.notation, 125.0, 120.0)
            .unwrap()
            .unwrap();
        assert!(parsed.iter().any(|event| event.action == TimedAction::Press && event.key == "qw"));
        assert!(parsed.iter().any(|event| event.action == TimedAction::Release && event.key == "qw"));
    }

    #[test]
    fn imports_extended_ctrl_range_and_skips_unmapped_pitches() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 21, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 97, velocity: 100, start_beats: 0.5, duration_beats: 0.5 },
                MidiWriteNote { pitch: 127, velocity: 100, start_beats: 1.0, duration_beats: 0.5 },
            ],
            120.0,
        );
        let imported = import_midi_bytes(&bytes).unwrap();
        assert_eq!(imported.note_count, 2);
        assert_eq!(imported.skipped_pitch_count, 1);
        let parsed = parse_timed_note_text(&imported.notation, 125.0, 120.0)
            .unwrap()
            .unwrap();
        assert!(parsed.iter().filter(|event| event.action == TimedAction::Press).all(|event| event.ctrl));
    }

    #[test]
    fn empty_and_malformed_midi_files_are_rejected() {
        assert_eq!(import_midi_bytes(&[]), Err(MidiImportError::Parser(-21)));
        assert_eq!(import_midi_bytes(b"not midi data"), Err(MidiImportError::Parser(-21)));
    }
    fn midi_event(time_seconds: f64, event_type: u8, channel: u8, data1: u8, data2: u8) -> MidiFileEvent {
        MidiFileEvent {
            time_seconds,
            event_type,
            channel,
            data1,
            data2,
        }
    }

    #[test]
    fn sustain_cc64_is_ignored_by_default_and_respected_when_enabled() {
        let events = [
            midi_event(0.0, 3, 0, 64, 127),
            midi_event(0.0, 1, 0, 60, 100),
            midi_event(0.25, 2, 0, 60, 0),
            midi_event(0.5, 3, 0, 64, 0),
        ];

        let legacy = collect_notes(&events, 0.75, MidiImportOptions::default());
        let sustained = collect_notes(
            &events,
            0.75,
            MidiImportOptions {
                include_drums: false,
                respect_sustain: true,
            },
        );

        assert_eq!(legacy.len(), 1);
        assert!((legacy[0].start_seconds - 0.0).abs() < 0.000001);
        assert!((legacy[0].end_seconds - 0.25).abs() < 0.000001);
        assert_eq!(sustained.len(), 1);
        assert!((sustained[0].end_seconds - 0.5).abs() < 0.000001);
    }

    #[test]
    fn sustain_state_and_released_notes_are_independent_per_channel() {
        let events = [
            midi_event(0.0, 3, 0, 64, 127),
            midi_event(0.0, 1, 0, 60, 100),
            midi_event(0.0, 1, 1, 64, 100),
            midi_event(0.25, 2, 0, 60, 0),
            midi_event(0.25, 2, 1, 64, 0),
            midi_event(0.5, 3, 0, 64, 0),
        ];
        let notes = collect_notes(
            &events,
            0.75,
            MidiImportOptions {
                include_drums: false,
                respect_sustain: true,
            },
        );

        let by_pitch: HashMap<u8, f64> = notes
            .iter()
            .map(|note| (note.pitch, note.end_seconds))
            .collect();
        assert_eq!(by_pitch.len(), 2);
        assert!((by_pitch[&60] - 0.5).abs() < 0.000001);
        assert!((by_pitch[&64] - 0.25).abs() < 0.000001);
    }

    #[test]
    fn all_notes_off_obeys_sustain_but_all_sound_off_closes_immediately() {
        let all_notes_off = [
            midi_event(0.0, 3, 0, 64, 127),
            midi_event(0.0, 1, 0, 60, 100),
            midi_event(0.25, 3, 0, 123, 0),
            midi_event(0.5, 3, 0, 64, 0),
        ];
        let held = collect_notes(
            &all_notes_off,
            0.75,
            MidiImportOptions { include_drums: false, respect_sustain: true },
        );
        assert_eq!(held.len(), 1);
        assert!((held[0].end_seconds - 0.5).abs() < 0.000001);

        let all_sound_off = [
            midi_event(0.0, 3, 0, 64, 127),
            midi_event(0.0, 1, 0, 60, 100),
            midi_event(0.25, 2, 0, 60, 0),
            midi_event(0.5, 3, 0, 120, 0),
            midi_event(0.75, 3, 0, 64, 0),
        ];
        let stopped = collect_notes(
            &all_sound_off,
            1.0,
            MidiImportOptions { include_drums: false, respect_sustain: true },
        );
        assert_eq!(stopped.len(), 1);
        assert!((stopped[0].end_seconds - 0.5).abs() < 0.000001);
    }

    #[test]
    fn reset_all_controllers_releases_sustain_held_notes() {
        let events = [
            midi_event(0.0, 3, 0, 64, 127),
            midi_event(0.0, 1, 0, 60, 100),
            midi_event(0.25, 2, 0, 60, 0),
            midi_event(0.5, 3, 0, 121, 0),
            midi_event(0.75, 3, 0, 64, 0),
        ];
        let notes = collect_notes(
            &events,
            1.0,
            MidiImportOptions { include_drums: false, respect_sustain: true },
        );
        assert_eq!(notes.len(), 1);
        assert!((notes[0].end_seconds - 0.5).abs() < 0.000001);
    }

    #[test]
    fn notes_held_by_sustain_at_file_end_close_at_file_end() {
        let events = [
            midi_event(0.0, 3, 0, 64, 127),
            midi_event(0.0, 1, 0, 60, 100),
            midi_event(0.25, 2, 0, 60, 0),
        ];
        let notes = collect_notes(
            &events,
            0.6,
            MidiImportOptions { include_drums: false, respect_sustain: true },
        );
        assert_eq!(notes.len(), 1);
        assert!((notes[0].end_seconds - 0.6).abs() < 0.000001);
    }

    #[test]
    fn drum_channel_is_excluded_by_default_and_can_be_included() {
        let events = [
            midi_event(0.0, 1, 9, 36, 100),
            midi_event(0.25, 2, 9, 36, 0),
        ];
        assert!(collect_notes(&events, 0.5, MidiImportOptions::default()).is_empty());

        let included = collect_notes(
            &events,
            0.5,
            MidiImportOptions { include_drums: true, respect_sustain: false },
        );
        assert_eq!(included.len(), 1);
        assert_eq!(included[0].pitch, 36);
        assert!((included[0].end_seconds - 0.25).abs() < 0.000001);
    }


}

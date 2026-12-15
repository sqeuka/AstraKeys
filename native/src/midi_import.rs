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
    InvalidOptions(String),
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
            Self::InvalidOptions(error) => write!(formatter, "Invalid MIDI conversion options: {error}"),
        }
    }
}

impl std::error::Error for MidiImportError {}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MidiImportResult {
    pub notation: String,
    pub input_note_count: usize,
    pub note_count: usize,
    pub skipped_pitch_count: usize,
    pub filtered_note_count: usize,
    pub trimmed_note_count: usize,
    pub chord_count: usize,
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
    velocity: u8,
}


#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MidiRangeMode {
    Ctrl,
    Fold,
    Drop,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MidiTimingMode {
    PedalGrid,
    Exact,
    Grid,
}

/// Post-import conversion settings. The default retains absolute MIDI timing
/// at 0.1 ms precision and the complete supported keyboard range.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct MidiConversionOptions {
    pub bpm: f64,
    pub subdivisions: u8,
    pub chord_window_ms: f64,
    pub max_chord: u8,
    pub range_mode: MidiRangeMode,
    pub wrap: u16,
    pub rests: bool,
    pub timing_mode: MidiTimingMode,
    pub min_velocity: u8,
    pub min_duration_ms: f64,
}

impl Default for MidiConversionOptions {
    fn default() -> Self {
        Self {
            bpm: 120.0,
            subdivisions: 4,
            chord_window_ms: 30.0,
            max_chord: 0,
            range_mode: MidiRangeMode::Ctrl,
            wrap: 0,
            rests: false,
            timing_mode: MidiTimingMode::PedalGrid,
            min_velocity: 0,
            min_duration_ms: 0.0,
        }
    }
}

impl MidiConversionOptions {
    pub fn validate(self) -> Result<(), MidiImportError> {
        if !self.bpm.is_finite() || !(20.0..=400.0).contains(&self.bpm) {
            return Err(MidiImportError::InvalidOptions("BPM must be between 20 and 400.".to_owned()));
        }
        if !(1..=16).contains(&self.subdivisions) {
            return Err(MidiImportError::InvalidOptions("Subdivisions must be between 1 and 16.".to_owned()));
        }
        if !self.chord_window_ms.is_finite() || !(0.0..=500.0).contains(&self.chord_window_ms) {
            return Err(MidiImportError::InvalidOptions("Chord window must be between 0 and 500 ms.".to_owned()));
        }
        if self.max_chord > 10 {
            return Err(MidiImportError::InvalidOptions("Maximum chord size must be between 0 and 10.".to_owned()));
        }
        if self.min_velocity > 127 {
            return Err(MidiImportError::InvalidOptions("Minimum velocity must be between 0 and 127.".to_owned()));
        }
        if self.wrap > 500 {
            return Err(MidiImportError::InvalidOptions("Line wrapping must be between 0 and 500 tokens.".to_owned()));
        }
        if !self.min_duration_ms.is_finite() || !(0.0..=5000.0).contains(&self.min_duration_ms) {
            return Err(MidiImportError::InvalidOptions("Minimum note duration must be between 0 and 5000 ms.".to_owned()));
        }
        Ok(())
    }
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

fn push_note(
    notes: &mut Vec<Note>,
    start_seconds: f64,
    end_seconds: f64,
    pitch: u8,
    velocity: u8,
) {
    notes.push(Note {
        start_seconds,
        end_seconds: end_seconds.max(start_seconds),
        pitch,
        velocity,
    });
}

/// Pair MIDI note edges, optionally applying per-channel sustain and controller
/// semantics. Queues preserve FIFO pairing for repeated same-pitch note-ons.
fn collect_notes(
    events: &[MidiFileEvent],
    file_end_time: f64,
    options: MidiImportOptions,
) -> Vec<Note> {
    let mut active = HashMap::<(u8, u8), VecDeque<(f64, u8)>>::new();
    let mut pedal_down = HashMap::<u8, bool>::new();
    let mut sustained = HashMap::<u8, Vec<(f64, u8, u8)>>::new();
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
                active.entry(id).or_default().push_back((event.time_seconds, event.data2));
            }
            2 => {
                let started = active.get_mut(&id).and_then(VecDeque::pop_front);
                if let Some((start_seconds, velocity)) = started {
                    if options.respect_sustain && pedal_down.get(&channel).copied().unwrap_or(false) {
                        sustained.entry(channel).or_default().push((start_seconds, event.data1, velocity));
                    } else {
                        push_note(&mut notes, start_seconds, event.time_seconds, event.data1, velocity);
                    }
                }
                if active.get(&id).is_some_and(|queue| queue.is_empty()) {
                    active.remove(&id);
                }
            }
            3 => match event.data1 {
                64 if options.respect_sustain => {
                    let was_down = pedal_down.get(&channel).copied().unwrap_or(false);
                    let is_down = event.data2 >= 64;
                    pedal_down.insert(channel, is_down);
                    if was_down && !is_down {
                        if let Some(pending) = sustained.remove(&channel) {
                            for (start, pitch, velocity) in pending {
                                push_note(&mut notes, start, event.time_seconds, pitch, velocity);
                            }
                        }
                    }
                }
                120 => {
                    let keys: Vec<(u8, u8)> = active
                        .keys()
                        .copied()
                        .filter(|(active_channel, _)| *active_channel == channel)
                        .collect();
                    for key in keys {
                        if let Some(queue) = active.remove(&key) {
                            for (start, velocity) in queue {
                                push_note(&mut notes, start, event.time_seconds, key.1, velocity);
                            }
                        }
                    }
                    if let Some(pending) = sustained.remove(&channel) {
                        for (start, pitch, velocity) in pending {
                            push_note(&mut notes, start, event.time_seconds, pitch, velocity);
                        }
                    }
                }
                121 if options.respect_sustain => {
                    pedal_down.insert(channel, false);
                    if let Some(pending) = sustained.remove(&channel) {
                        for (start, pitch, velocity) in pending {
                            push_note(&mut notes, start, event.time_seconds, pitch, velocity);
                        }
                    }
                }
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
                            for (start, velocity) in queue {
                                if sustain_is_down {
                                    sustained.entry(channel).or_default().push((start, key.1, velocity));
                                } else {
                                    push_note(&mut notes, start, event.time_seconds, key.1, velocity);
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

    for ((_, pitch), queue) in active {
        for (start, velocity) in queue {
            push_note(&mut notes, start, file_end_time, pitch, velocity);
        }
    }
    for pending in sustained.into_values() {
        for (start, pitch, velocity) in pending {
            push_note(&mut notes, start, file_end_time, pitch, velocity);
        }
    }

    notes
}

fn standard_key_for_pitch(pitch: u8) -> Option<char> {
    ROBLOX_KEYS
        .chars()
        .find(|key| key_to_midi(*key) == Some(i32::from(pitch)))
}

fn notation_key_for_pitch(pitch: u8, range_mode: MidiRangeMode) -> Option<(char, bool)> {
    match range_mode {
        MidiRangeMode::Ctrl => match pitch {
            21..=35 => LOW_CTRL_KEYS
                .chars()
                .nth(usize::from(pitch - 21))
                .map(|key| (key, true)),
            36..=97 => standard_key_for_pitch(pitch).map(|key| (key, false)),
            98..=108 => HIGH_CTRL_KEYS
                .chars()
                // MIDI 97 is already present in the ordinary layout, so the
                // extended table starts at its second key (u) for MIDI 98.
                .nth(usize::from(pitch - 97))
                .map(|key| (key, true)),
            _ => None,
        },
        MidiRangeMode::Drop => {
            if (36..=97).contains(&pitch) {
                standard_key_for_pitch(pitch).map(|key| (key, false))
            } else {
                None
            }
        }
        MidiRangeMode::Fold => {
            let pitch = fold_pitch(pitch);
            standard_key_for_pitch(pitch).map(|key| (key, false))
        }
    }
}

fn fold_pitch(pitch: u8) -> u8 {
    let mut folded = i16::from(pitch);
    while folded < 36 {
        folded += 12;
    }
    while folded > 97 {
        folded -= 12;
    }
    folded as u8
}

fn prepare_notes(
    notes: &[Note],
    options: MidiConversionOptions,
) -> Result<(Vec<Note>, usize, usize), MidiImportError> {
    let minimum_duration_seconds = options.min_duration_ms / 1000.0;
    let mut prepared = Vec::with_capacity(notes.len());
    let mut skipped_pitch_count = 0usize;
    let mut filtered_note_count = 0usize;

    for note in notes {
        if !note.start_seconds.is_finite()
            || !note.end_seconds.is_finite()
            || note.start_seconds < 0.0
            || note.end_seconds < note.start_seconds
        {
            return Err(MidiImportError::InvalidDuration);
        }
        if note.velocity < options.min_velocity
            || (note.end_seconds - note.start_seconds) < minimum_duration_seconds
        {
            filtered_note_count += 1;
            continue;
        }
        let Some((_, _)) = notation_key_for_pitch(note.pitch, options.range_mode) else {
            skipped_pitch_count += 1;
            continue;
        };
        let pitch = if options.range_mode == MidiRangeMode::Fold {
            fold_pitch(note.pitch)
        } else {
            note.pitch
        };
        prepared.push(Note { pitch, ..*note });
    }

    if prepared.is_empty() {
        return Err(MidiImportError::NoPlayableNotes);
    }
    Ok((prepared, skipped_pitch_count, filtered_note_count))
}

fn round_ties_even(value: f64) -> f64 {
    let lower = value.floor();
    let fraction = value - lower;
    if fraction < 0.5 {
        lower
    } else if fraction > 0.5 {
        lower + 1.0
    } else if lower % 2.0 == 0.0 {
        lower
    } else {
        lower + 1.0
    }
}

fn seconds_to_units(
    seconds: f64,
    origin: f64,
    units_per_second: f64,
) -> Result<u64, MidiImportError> {
    let relative = (seconds - origin).max(0.0);
    if !relative.is_finite() || relative > MAX_MIDI_SECONDS {
        return Err(MidiImportError::InvalidDuration);
    }
    Ok(round_ties_even(relative * units_per_second) as u64)
}

fn prepare_timed_notes(
    notes: &[Note],
    range_mode: MidiRangeMode,
    units_per_second: f64,
) -> Result<Vec<GridNote>, MidiImportError> {
    let origin = notes
        .iter()
        .map(|note| note.start_seconds)
        .min_by(f64::total_cmp)
        .ok_or(MidiImportError::NoPlayableNotes)?;

    let mut supported = BTreeMap::<u8, Vec<(u64, u64, char, bool)>>::new();
    for note in notes {
        let (key, ctrl) = notation_key_for_pitch(note.pitch, range_mode)
            .ok_or(MidiImportError::NoPlayableNotes)?;
        let start = seconds_to_units(note.start_seconds, origin, units_per_second)?;
        let end = seconds_to_units(note.end_seconds, origin, units_per_second)?
            .max(start.saturating_add(1));
        supported.entry(note.pitch).or_default().push((start, end, key, ctrl));
    }

    let mut output = Vec::new();
    for (pitch, mut spans) in supported {
        spans.sort_by_key(|(start, end, _, _)| (*start, *end));
        let mut merged: Vec<(u64, u64, char, bool)> = Vec::with_capacity(spans.len());
        for (start, end, key, ctrl) in spans {
            if let Some(last) = merged.last_mut() {
                if last.0 == start {
                    last.1 = last.1.max(end);
                    continue;
                }
            }
            merged.push((start, end, key, ctrl));
        }

        for index in 0..merged.len() {
            let (start, mut end, key, ctrl) = merged[index];
            if let Some((next_start, _, _, _)) = merged.get(index + 1) {
                end = end.min(*next_start);
            }
            output.push(GridNote {
                start,
                end: end.max(start.saturating_add(1)),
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
    Ok(output)
}

fn render_timed_notation(notes: &[GridNote], unit: &str, wrap: u16) -> String {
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
                token: format!("[{chord}] {{{start}{unit} press}}"),
            });
            events.push(RenderEvent {
                grid: end,
                priority: 0,
                pitch: keys[0].0,
                token: format!("[{chord}] {{{end}{unit} release}}"),
            });
        } else {
            for (pitch, key) in keys {
                let prefix = if ctrl { "~" } else { "" };
                events.push(RenderEvent {
                    grid: start,
                    priority: 1,
                    pitch,
                    token: format!("{prefix}{key} {{{start}{unit} press}}"),
                });
                events.push(RenderEvent {
                    grid: end,
                    priority: 0,
                    pitch,
                    token: format!("{prefix}{key} {{{end}{unit} release}}"),
                });
            }
        }
    }

    events.sort_by_key(|event| (event.grid, event.priority, event.pitch));
    let tokens = events
        .into_iter()
        .map(|event| event.token)
        .collect::<Vec<_>>();
    format!("{TIMED_MARKER}{}", wrap_tokens(&tokens, wrap))
}

fn best_phase(times: &[f64], step: f64) -> f64 {
    if times.is_empty() {
        return 0.0;
    }
    let stride = times.len() / 20_000 + 1;
    let mut best_error = f64::INFINITY;
    let mut best_phase = 0.0;
    for sample in 0..96 {
        let phase = step * sample as f64 / 96.0;
        let error = times.iter().step_by(stride).map(|time| {
            let remainder = (*time - phase).rem_euclid(step);
            remainder.min(step - remainder)
        }).sum::<f64>();
        if error < best_error {
            best_error = error;
            best_phase = phase;
        }
    }
    best_phase
}

fn trim_chord(
    items: &BTreeMap<u8, (u8, f64)>,
    limit: usize,
) -> Vec<u8> {
    let pitches: Vec<u8> = items.keys().copied().collect();
    if limit == 0 || pitches.len() <= limit {
        return pitches;
    }

    let mut keep = vec![*pitches.last().expect("non-empty chord")];
    if limit >= 2 {
        keep.push(pitches[0]);
    }
    let mut remaining: Vec<u8> = pitches.into_iter().filter(|pitch| !keep.contains(pitch)).collect();
    remaining.sort_by(|left, right| {
        let left_item = items.get(left).copied().unwrap_or_default();
        let right_item = items.get(right).copied().unwrap_or_default();
        let left_weight = f64::from(left_item.0) * (0.25 + left_item.1.min(1.0));
        let right_weight = f64::from(right_item.0) * (0.25 + right_item.1.min(1.0));
        right_weight.total_cmp(&left_weight).then_with(|| left.cmp(right))
    });
    for pitch in remaining {
        if keep.len() >= limit {
            break;
        }
        keep.push(pitch);
    }
    keep.sort_unstable();
    keep
}

fn wrap_tokens(tokens: &[String], wrap: u16) -> String {
    let width = usize::from(wrap);
    if width == 0 {
        return tokens.join(" ");
    }
    tokens
        .chunks(width)
        .map(|chunk| chunk.join(" "))
        .collect::<Vec<_>>()
        .join("\n")
}

fn render_grid_notation(
    notes: &[Note],
    options: MidiConversionOptions,
) -> Result<(String, usize, usize), MidiImportError> {
    let step = 60.0 / (options.bpm * f64::from(options.subdivisions));
    if !step.is_finite() || step <= 0.0 {
        return Err(MidiImportError::InvalidOptions("BPM grid step is invalid.".to_owned()));
    }
    let window = (options.chord_window_ms / 1000.0).min(step / 2.0);
    let mut ordered = notes.to_vec();
    ordered.sort_by(|left, right| left.start_seconds.total_cmp(&right.start_seconds));

    let mut clusters: Vec<(f64, Vec<Note>)> = Vec::new();
    let mut index = 0;
    while index < ordered.len() {
        let first_time = ordered[index].start_seconds;
        let mut next_index = index + 1;
        while next_index < ordered.len()
            && ordered[next_index].start_seconds - first_time <= window
        {
            next_index += 1;
        }
        let group = ordered[index..next_index].to_vec();
        let center = group.iter().map(|note| note.start_seconds).sum::<f64>() / group.len() as f64;
        clusters.push((center, group));
        index = next_index;
    }

    let centers: Vec<f64> = clusters.iter().map(|(center, _)| *center).collect();
    let phase = best_phase(&centers, step);
    let mut slots = BTreeMap::<i64, BTreeMap<u8, (u8, f64)>>::new();
    for (center, group) in clusters {
        let slot_index = round_ties_even((center - phase) / step) as i64;
        let slot = slots.entry(slot_index).or_default();
        for note in group {
            let duration = (note.end_seconds - note.start_seconds).max(0.0);
            let previous = slot.get(&note.pitch).copied();
            slot.insert(note.pitch, match previous {
                Some((velocity, previous_duration)) => (
                    velocity.max(note.velocity),
                    previous_duration.max(duration),
                ),
                None => (note.velocity, duration),
            });
        }
    }

    let mut tokens = Vec::<String>::new();
    let mut previous_slot: Option<i64> = None;
    let mut chords = 0usize;
    let mut trimmed_notes = 0usize;
    for (slot_index, items) in slots {
        if options.rests {
            if let Some(previous) = previous_slot {
                if slot_index - previous > 1 {
                    let rests = (slot_index - previous - 1).min(16) as usize;
                    tokens.extend(std::iter::repeat("|".to_owned()).take(rests));
                }
            }
        }
        previous_slot = Some(slot_index);

        let selected = trim_chord(&items, usize::from(options.max_chord));
        trimmed_notes += items.len().saturating_sub(selected.len());
        let mut keys = String::new();
        for pitch in &selected {
            let (key, ctrl) = notation_key_for_pitch(*pitch, options.range_mode)
                .ok_or(MidiImportError::NoPlayableNotes)?;
            if ctrl {
                keys.push('~');
            }
            keys.push(key);
        }
        if selected.len() > 1 {
            chords += 1;
            keys = format!("[{keys}]");
        }
        tokens.push(keys);
    }
    Ok((wrap_tokens(&tokens, options.wrap), chords, trimmed_notes))
}

fn convert_notes(
    notes: &[Note],
    options: MidiConversionOptions,
) -> Result<MidiImportResult, MidiImportError> {
    options.validate()?;
    let (prepared, skipped_pitch_count, filtered_note_count) = prepare_notes(notes, options)?;

    let (notation, chord_count, trimmed_note_count) = match options.timing_mode {
        MidiTimingMode::Grid => render_grid_notation(&prepared, options)?,
        MidiTimingMode::PedalGrid => {
            let timed = prepare_timed_notes(&prepared, options.range_mode, 10_000.0)?;
            (render_timed_notation(&timed, "g", options.wrap), count_timed_chords(&timed), 0)
        }
        MidiTimingMode::Exact => {
            let timed = prepare_timed_notes(&prepared, options.range_mode, 1_000.0)?;
            (render_timed_notation(&timed, "ms", options.wrap), count_timed_chords(&timed), 0)
        }
    };

    Ok(MidiImportResult {
        notation,
        input_note_count: notes.len(),
        note_count: prepared.len(),
        skipped_pitch_count,
        filtered_note_count,
        trimmed_note_count,
        chord_count,
    })
}

fn count_timed_chords(notes: &[GridNote]) -> usize {
    // Match the desktop converter: simultaneous note-on events count as one
    // chord even when their note-off times differ, including Ctrl-range notes.
    let mut starts = BTreeMap::<u64, usize>::new();
    for note in notes {
        *starts.entry(note.start).or_default() += 1;
    }
    starts.values().filter(|count| **count > 1).count()
}

/// Convert a Standard MIDI File byte buffer with the legacy-compatible defaults.
pub fn import_midi_bytes(bytes: &[u8]) -> Result<MidiImportResult, MidiImportError> {
    import_midi_bytes_with_options(bytes, MidiImportOptions::default())
}

/// Convert MIDI/KAR bytes into timed or BPM-grid AstraKeys notation.
pub fn import_midi_bytes_with_options(
    bytes: &[u8],
    options: MidiImportOptions,
) -> Result<MidiImportResult, MidiImportError> {
    import_midi_bytes_with_conversion_options(bytes, options, MidiConversionOptions::default())
}

pub fn import_midi_bytes_with_conversion_options(
    bytes: &[u8],
    import_options: MidiImportOptions,
    conversion_options: MidiConversionOptions,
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
    let notes = collect_notes(&events, end_time, import_options);
    if notes.is_empty() {
        return Err(MidiImportError::NoPlayableNotes);
    }
    convert_notes(&notes, conversion_options)
}

pub fn import_midi_file(path: &Path) -> Result<MidiImportResult, MidiImportError> {
    import_midi_file_with_options(path, MidiImportOptions::default())
}

pub fn import_midi_file_with_options(
    path: &Path,
    options: MidiImportOptions,
) -> Result<MidiImportResult, MidiImportError> {
    import_midi_file_with_conversion_options(path, options, MidiConversionOptions::default())
}

pub fn import_midi_file_with_conversion_options(
    path: &Path,
    import_options: MidiImportOptions,
    conversion_options: MidiConversionOptions,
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
    import_midi_bytes_with_conversion_options(&bytes, import_options, conversion_options)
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
        assert_eq!(imported.chord_count, 1);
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
        let presses: Vec<_> = parsed.iter()
            .filter(|event| event.action == TimedAction::Press)
            .collect();
        assert!(presses.iter().any(|event| event.key == "1" && event.ctrl));
        // MIDI 97 is the final ordinary-layout key (Shift+M), not a Ctrl note.
        assert!(presses.iter().any(|event| event.key == "M" && !event.ctrl));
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

    #[test]
    fn midi_97_uses_the_standard_shifted_key_before_the_high_ctrl_extension() {
        assert_eq!(notation_key_for_pitch(97, MidiRangeMode::Ctrl), Some(('M', false)));
        assert_eq!(notation_key_for_pitch(98, MidiRangeMode::Ctrl), Some(('u', true)));
        assert_eq!(notation_key_for_pitch(108, MidiRangeMode::Ctrl), Some(('j', true)));
        assert_eq!(notation_key_for_pitch(97, MidiRangeMode::Drop), Some(('M', false)));
    }

    #[test]
    fn conversion_filters_velocity_and_minimum_duration_without_losing_other_notes() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 60, velocity: 40, start_beats: 0.0, duration_beats: 0.1 },
                MidiWriteNote { pitch: 64, velocity: 100, start_beats: 0.5, duration_beats: 0.5 },
            ],
            120.0,
        );
        let imported = import_midi_bytes_with_conversion_options(
            &bytes,
            MidiImportOptions::default(),
            MidiConversionOptions {
                min_velocity: 80,
                min_duration_ms: 100.0,
                ..MidiConversionOptions::default()
            },
        ).unwrap();

        assert_eq!(imported.note_count, 1);
        assert_eq!(imported.filtered_note_count, 1);
        assert_eq!(imported.skipped_pitch_count, 0);
    }

    #[test]
    fn range_modes_fold_or_drop_notes_outside_the_standard_keyboard() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 24, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 60, velocity: 100, start_beats: 0.5, duration_beats: 0.5 },
                MidiWriteNote { pitch: 120, velocity: 100, start_beats: 1.0, duration_beats: 0.5 },
            ],
            120.0,
        );

        let folded = import_midi_bytes_with_conversion_options(
            &bytes,
            MidiImportOptions::default(),
            MidiConversionOptions { range_mode: MidiRangeMode::Fold, ..MidiConversionOptions::default() },
        ).unwrap();
        assert_eq!(folded.note_count, 3);
        assert_eq!(folded.skipped_pitch_count, 0);

        let dropped = import_midi_bytes_with_conversion_options(
            &bytes,
            MidiImportOptions::default(),
            MidiConversionOptions { range_mode: MidiRangeMode::Drop, ..MidiConversionOptions::default() },
        ).unwrap();
        assert_eq!(dropped.note_count, 1);
        assert_eq!(dropped.skipped_pitch_count, 2);
    }

    #[test]
    fn bpm_grid_groups_chords_inserts_rests_and_wraps_output() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 60, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 64, velocity: 90, start_beats: 0.02, duration_beats: 0.5 },
                MidiWriteNote { pitch: 67, velocity: 100, start_beats: 2.0, duration_beats: 0.5 },
            ],
            120.0,
        );
        let imported = import_midi_bytes_with_conversion_options(
            &bytes,
            MidiImportOptions::default(),
            MidiConversionOptions {
                timing_mode: MidiTimingMode::Grid,
                bpm: 120.0,
                subdivisions: 4,
                chord_window_ms: 30.0,
                rests: true,
                wrap: 2,
                ..MidiConversionOptions::default()
            },
        ).unwrap();

        assert!(!imported.notation.contains("press}"));
        assert!(imported.notation.contains("[tu]"));
        assert!(imported.notation.contains("|"));
        assert!(imported.notation.contains('\n'));
        assert_eq!(imported.chord_count, 1);
    }

    #[test]
    fn maximum_chord_size_keeps_outer_notes_and_reports_trimmed_chord() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 60, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 64, velocity: 90, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 67, velocity: 80, start_beats: 0.0, duration_beats: 0.5 },
            ],
            120.0,
        );
        let imported = import_midi_bytes_with_conversion_options(
            &bytes,
            MidiImportOptions::default(),
            MidiConversionOptions {
                timing_mode: MidiTimingMode::Grid,
                chord_window_ms: 0.0,
                max_chord: 2,
                ..MidiConversionOptions::default()
            },
        ).unwrap();

        assert_eq!(imported.input_note_count, 3);
        assert_eq!(imported.note_count, 3);
        assert_eq!(imported.trimmed_note_count, 1);
        assert_eq!(imported.chord_count, 1);
        assert!(imported.notation.contains("[to]"));
        assert!(!imported.notation.contains('u'));
    }

    #[test]
    fn exact_timing_mode_writes_millisecond_annotations_and_default_stays_at_01ms() {
        let bytes = make_midi(
            &[MidiWriteNote { pitch: 60, velocity: 100, start_beats: 0.0, duration_beats: 0.5 }],
            120.0,
        );
        let exact = import_midi_bytes_with_conversion_options(
            &bytes,
            MidiImportOptions::default(),
            MidiConversionOptions { timing_mode: MidiTimingMode::Exact, ..MidiConversionOptions::default() },
        ).unwrap();
        assert!(exact.notation.contains("0ms press"));
        assert!(exact.notation.contains("250ms release"));

        let default = import_midi_bytes(&bytes).unwrap();
        assert!(default.notation.contains("0g press"));
        assert!(default.notation.contains("2500g release"));
    }

    #[test]
    fn half_grid_values_use_python_compatible_ties_to_even_rounding() {
        assert_eq!(round_ties_even(2.5), 2.0);
        assert_eq!(round_ties_even(3.5), 4.0);
        assert_eq!(round_ties_even(-1.5), -2.0);
        assert_eq!(round_ties_even(-2.5), -2.0);
        assert_eq!(seconds_to_units(0.00025, 0.0, 10_000.0).unwrap(), 2);
    }

    #[test]
    fn line_wrapping_is_applied_to_exact_and_default_timed_notation() {
        let bytes = make_midi(
            &[
                MidiWriteNote { pitch: 60, velocity: 100, start_beats: 0.0, duration_beats: 0.5 },
                MidiWriteNote { pitch: 64, velocity: 100, start_beats: 1.0, duration_beats: 0.5 },
            ],
            120.0,
        );

        for timing_mode in [MidiTimingMode::Exact, MidiTimingMode::PedalGrid] {
            let imported = import_midi_bytes_with_conversion_options(
                &bytes,
                MidiImportOptions::default(),
                MidiConversionOptions {
                    timing_mode,
                    wrap: 2,
                    ..MidiConversionOptions::default()
                },
            ).unwrap();
            assert!(imported.notation.contains('\n'));
            assert!(imported.notation.starts_with(TIMED_MARKER));
        }
    }

    #[test]
    fn invalid_conversion_settings_are_rejected_before_rendering() {
        let bytes = make_midi(
            &[MidiWriteNote { pitch: 60, velocity: 100, start_beats: 0.0, duration_beats: 0.5 }],
            120.0,
        );
        let result = import_midi_bytes_with_conversion_options(
            &bytes,
            MidiImportOptions::default(),
            MidiConversionOptions { bpm: 0.0, ..MidiConversionOptions::default() },
        );
        assert!(matches!(result, Err(MidiImportError::InvalidOptions(_))));
    }
}
//! Pure practice-mode extraction and scoring for the native trainer.

use std::collections::{HashMap, HashSet, VecDeque};

use crate::notation::{
    get_keyboard_parts, is_valid_key, parse_timed_note_text, TimedAction,
    TRANSPOSE_END, TRANSPOSE_START, TIMED_MARKER,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default)]
pub struct ModifierMask(u8);

impl ModifierMask {
    pub const CTRL: Self = Self(1);
    pub const SHIFT: Self = Self(2);
    pub const ALT: Self = Self(4);

    pub fn contains(self, modifier: Self) -> bool {
        self.0 & modifier.0 == modifier.0
    }

    pub fn is_empty(self) -> bool {
        self.0 == 0
    }

    pub fn with(self, modifier: Self) -> Self {
        Self(self.0 | modifier.0)
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct ModifierGroup {
    pub modifiers: ModifierMask,
    pub keys: Vec<char>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct PracticeNote {
    pub keys: Vec<char>,
    /// Zero-based position in the full extracted song, before start/count slicing.
    pub source_index: usize,
    pub time_seconds: Option<f64>,
    /// Common expected hold duration when every key shares the same duration.
    /// Kept as a convenient summary for single notes and uniform chords.
    pub duration_seconds: Option<f64>,
    /// Expected hold duration for each key, aligned with `keys`.
    pub key_duration_seconds: Vec<Option<f64>>,
    pub key_modifiers: Vec<ModifierMask>,
}

impl PracticeNote {
    pub fn modifier_groups(&self) -> Vec<ModifierGroup> {
        let mut groups: Vec<ModifierGroup> = Vec::new();
        for (index, key) in self.keys.iter().copied().enumerate() {
            let modifiers = self
                .key_modifiers
                .get(index)
                .copied()
                .unwrap_or_else(|| inferred_modifiers(key));
            if let Some(last) = groups.last_mut() {
                if last.modifiers == modifiers {
                    last.keys.push(key);
                    continue;
                }
            }
            groups.push(ModifierGroup {
                modifiers,
                keys: vec![key],
            });
        }
        groups
    }

    pub fn label(&self) -> String {
        let groups = self.modifier_groups();
        if groups.iter().all(|group| group.modifiers.is_empty()) {
            return self.keys.iter().collect();
        }

        groups
            .iter()
            .map(|group| {
                let mut prefixes = Vec::new();
                if group.modifiers.contains(ModifierMask::CTRL) {
                    prefixes.push("Ctrl");
                }
                if group.modifiers.contains(ModifierMask::SHIFT) {
                    prefixes.push("Shift");
                }
                if group.modifiers.contains(ModifierMask::ALT) {
                    prefixes.push("Alt");
                }
                let keys: String = group.keys.iter().collect();
                if prefixes.is_empty() {
                    keys
                } else {
                    format!("{}+{}", prefixes.join("+"), keys)
                }
            })
            .collect::<Vec<_>>()
            .join("  →  ")
    }
}

fn inferred_modifiers(key: char) -> ModifierMask {
    let (_, shifted) = get_keyboard_parts(key);
    if shifted {
        ModifierMask::SHIFT
    } else {
        ModifierMask::default()
    }
}

fn practice_note_from_token(
    token: &str,
    time_seconds: Option<f64>,
    ctrl_all: bool,
) -> Option<PracticeNote> {
    let mut entries: Vec<(char, ModifierMask)> = Vec::new();
    let mut seen = HashSet::new();
    let mut ctrl_pending = false;

    for character in token.chars() {
        if character == '[' || character == ']' {
            continue;
        }
        if character == '~' {
            if !ctrl_all {
                ctrl_pending = true;
            }
            // Tilde is notation syntax even when an outer marker applies
            // Ctrl to the entire chord; it must never become a piano key.
            continue;
        }
        if !is_valid_key(character) {
            continue;
        }
        if !seen.insert(character) {
            // A valid duplicate still consumes a one-key Ctrl marker. It is
            // omitted from the chord, but the marker must not leak to the
            // following character.
            if !ctrl_all {
                ctrl_pending = false;
            }
            continue;
        }

        let mut modifiers = ModifierMask::default();
        if ctrl_all || ctrl_pending {
            modifiers = modifiers.with(ModifierMask::CTRL);
        }
        if inferred_modifiers(character).contains(ModifierMask::SHIFT) {
            modifiers = modifiers.with(ModifierMask::SHIFT);
        }
        entries.push((character, modifiers));
        if !ctrl_all {
            ctrl_pending = false;
        }
    }

    // Group identical modifier states together, even when the notation
    // interleaves them. Keep modified groups before ordinary keys and use a
    // deterministic Ctrl → Shift → Ctrl+Shift → Alt priority.
    // This prevents a chord from asking the learner to toggle Ctrl/Shift
    // repeatedly just because same-state keys were separated in the source.
    entries.sort_by_key(|(_, modifiers)| (modifiers.is_empty(), modifiers.0));
    if entries.is_empty() {
        return None;
    }

    Some(PracticeNote {
        keys: entries.iter().map(|(key, _)| *key).collect(),
        source_index: 0,
        time_seconds,
        duration_seconds: None,
        key_duration_seconds: vec![None; entries.len()],
        key_modifiers: entries.iter().map(|(_, modifiers)| *modifiers).collect(),
    })
}

/// Extract notes and modifier requirements from ordinary or timed song text.
pub fn extract_practice_notes(
    song: &str,
    start: i64,
    count: Option<i64>,
) -> Vec<PracticeNote> {
    let source = song.strip_prefix(TIMED_MARKER).unwrap_or(song);
    let mut notes = Vec::new();

    if song.starts_with(TIMED_MARKER) {
        if let Ok(Some(events)) = parse_timed_note_text(source, 150.0, 120.0) {
            // Track each physical key independently. Timed chords can have
            // partial releases and different hold durations per member; FIFO
            // queues also preserve overlapping repeated notes of one pitch.
            let mut active: HashMap<char, VecDeque<(usize, f64)>> = HashMap::new();

            for event in events {
                let mut seen = HashSet::new();
                match event.action {
                    TimedAction::Press => {
                        if let Some(note) = practice_note_from_token(
                            &event.key,
                            Some(event.time_seconds),
                            event.ctrl,
                        ) {
                            let index = notes.len();
                            let keys = note.keys.clone();
                            notes.push(note);
                            for key in keys {
                                if seen.insert(key) {
                                    active.entry(key).or_default().push_back((
                                        index,
                                        event.time_seconds,
                                    ));
                                }
                            }
                        }
                    }
                    TimedAction::Release => {
                        for key in event.key.chars().filter(|key| seen.insert(*key)) {
                            if let Some((index, pressed_at)) = active
                                .get_mut(&key)
                                .and_then(VecDeque::pop_front)
                            {
                                let duration = (event.time_seconds - pressed_at).max(0.0);
                                if let Some(key_index) =
                                    notes[index].keys.iter().position(|candidate| *candidate == key)
                                {
                                    notes[index].key_duration_seconds[key_index] = Some(duration);
                                }
                            }
                        }
                    }
                }
            }

            // Preserve the note-level duration only when it is unambiguous:
            // every member of the chord has the same hold time.
            for note in &mut notes {
                let mut durations = note.key_duration_seconds.iter().flatten().copied();
                if let Some(first) = durations.next() {
                    if note.key_duration_seconds.iter().all(Option::is_some)
                        && note
                            .key_duration_seconds
                            .iter()
                            .flatten()
                            .all(|duration| (duration - first).abs() <= 1e-9)
                    {
                        note.duration_seconds = Some(first);
                    }
                }
            }
        }
    } else {
        let chars: Vec<char> = source.chars().collect();
        let mut index = 0;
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
                    index += end_offset + 2;
                } else {
                    index += 1;
                }
                continue;
            }

            let note = if current == '[' {
                let close = chars[index + 1..]
                    .iter()
                    .position(|value| *value == ']');
                if let Some(end_offset) = close {
                    let end = index + 1 + end_offset;
                    let token: String = chars[index + 1..end].iter().collect();
                    let note = practice_note_from_token(&token, None, ctrl_pending);
                    ctrl_pending = false;
                    index = end + 1;
                    note
                } else {
                    index += 1;
                    None
                }
            } else {
                let note = practice_note_from_token(
                    &current.to_string(),
                    None,
                    ctrl_pending,
                );
                ctrl_pending = false;
                index += 1;
                note
            };

            if let Some(note) = note {
                notes.push(note);
            }
        }
    }

    for (source_index, note) in notes.iter_mut().enumerate() {
        note.source_index = source_index;
    }

    let offset = usize::try_from(start.max(0)).unwrap_or(usize::MAX);
    if offset >= notes.len() {
        return Vec::new();
    }
    let remaining = &notes[offset..];
    if let Some(count) = count {
        let limit = usize::try_from(count.max(0)).unwrap_or(usize::MAX);
        remaining.iter().take(limit).cloned().collect()
    } else {
        remaining.to_vec()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PracticeResult {
    Ready,
    Ignored,
    Duplicate,
    Wrong,
    Partial,
    Correct,
    Completed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TrainerInputModifiers {
    InferFromKey,
    Explicit(ModifierMask),
}

#[derive(Debug, Clone, Copy)]
struct HeldKey {
    pressed_at: f64,
    note_index: usize,
    key: char,
    expected_duration_seconds: Option<f64>,
}

/// A released key from an incomplete chord is held for scoring until that
/// logical note succeeds. A later wrong key can then invalidate the attempt.
#[derive(Debug, Clone)]
struct PendingHoldScore {
    note_index: usize,
    error_ms: f64,
    score: i32,
    result: HoldDurationResult,
    expected: String,
    actual: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HoldDurationResult {
    Released,
    WithinTolerance,
    TooShort,
    TooLong,
    Ignored,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TrainerMistakeKind {
    WrongKey,
    WrongModifier,
    HoldTooShort,
    HoldTooLong,
    RhythmEarly,
    RhythmLate,
}

impl TrainerMistakeKind {
    pub fn label(self) -> &'static str {
        match self {
            Self::WrongKey => "Wrong key",
            Self::WrongModifier => "Wrong modifier",
            Self::HoldTooShort => "Hold too short",
            Self::HoldTooLong => "Hold too long",
            Self::RhythmEarly => "Too early",
            Self::RhythmLate => "Too late",
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct TrainerMistake {
    /// Human-readable, one-based position in the selected practice sequence.
    pub note_number: usize,
    pub kind: TrainerMistakeKind,
    pub expected: String,
    pub actual: String,
    /// Signed timing or hold error. Negative means early/short; positive late/long.
    pub error_ms: Option<f64>,
}

impl TrainerMistake {
    pub fn line(&self) -> String {
        format!(
            "#{} · {} · expected {} · got {}",
            self.note_number,
            self.kind.label(),
            self.expected,
            self.actual
        )
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TrainerSummary {
    pub total_notes: usize,
    pub completed_notes: usize,
    pub correct_notes: usize,
    pub wrong_attempts: usize,
    pub mistake_count: usize,
    pub accuracy_percent: Option<i32>,
    pub rhythm_accuracy_percent: Option<i32>,
    pub hold_accuracy_percent: Option<i32>,
}

pub const HOLD_DURATION_TOLERANCE_RATIO: f64 = 0.15;

#[derive(Debug, Clone)]
pub struct TrainerSession {
    notes: Vec<PracticeNote>,
    timing_tolerance_ms: f64,
    index: usize,
    correct: usize,
    wrong: usize,
    pending: HashSet<char>,
    held_keys: HashMap<char, HeldKey>,
    pending_hold_scores: Vec<PendingHoldScore>,
    group_index: usize,
    pending_started_at: Option<f64>,
    first_actual_time: Option<f64>,
    first_expected_time: Option<f64>,
    timing_errors_ms: Vec<f64>,
    timing_scores: Vec<i32>,
    last_timing_error_ms: Option<f64>,
    duration_errors_ms: Vec<f64>,
    duration_scores: Vec<i32>,
    last_duration_error_ms: Option<f64>,
    mistakes: Vec<TrainerMistake>,
    paused: bool,
    last_result: PracticeResult,
}

impl TrainerSession {
    pub fn new(notes: Vec<PracticeNote>, timing_tolerance_ms: f64) -> Self {
        let mut session = Self {
            notes,
            timing_tolerance_ms: timing_tolerance_ms.max(1.0),
            index: 0,
            correct: 0,
            wrong: 0,
            pending: HashSet::new(),
            held_keys: HashMap::new(),
            pending_hold_scores: Vec::new(),
            group_index: 0,
            pending_started_at: None,
            first_actual_time: None,
            first_expected_time: None,
            timing_errors_ms: Vec::new(),
            timing_scores: Vec::new(),
            last_timing_error_ms: None,
            duration_errors_ms: Vec::new(),
            duration_scores: Vec::new(),
            last_duration_error_ms: None,
            mistakes: Vec::new(),
            paused: false,
            last_result: PracticeResult::Ready,
        };
        session.restart();
        session
    }

    pub fn restart(&mut self) {
        self.index = 0;
        self.correct = 0;
        self.wrong = 0;
        self.pending.clear();
        self.held_keys.clear();
        self.pending_hold_scores.clear();
        self.group_index = 0;
        self.pending_started_at = None;
        self.first_actual_time = None;
        self.first_expected_time = None;
        self.timing_errors_ms.clear();
        self.timing_scores.clear();
        self.last_timing_error_ms = None;
        self.duration_errors_ms.clear();
        self.duration_scores.clear();
        self.last_duration_error_ms = None;
        self.mistakes.clear();
        self.paused = false;
        self.last_result = PracticeResult::Ready;
    }

    /// Whether this session is temporarily paused without discarding its scores.
    pub fn is_paused(&self) -> bool {
        self.paused
    }

    /// Pause input and discard any partially-entered chord or held-key state.
    /// Existing scores and the current note position are preserved.
    pub fn pause(&mut self) {
        if self.completed() || self.paused {
            return;
        }
        self.cancel_active_input();
        self.paused = true;
        self.last_result = PracticeResult::Ready;
    }

    /// Resume from the current note. Rhythm timing is rebased so the pause
    /// duration is never counted as a late note.
    pub fn resume(&mut self) {
        if !self.paused {
            return;
        }
        self.paused = false;
        self.first_actual_time = None;
        self.first_expected_time = None;
        self.last_result = PracticeResult::Ready;
    }

    pub fn current(&self) -> Option<&PracticeNote> {
        self.notes.get(self.index)
    }

    pub fn upcoming(&self) -> &[PracticeNote] {
        let end = (self.index + 6).min(self.notes.len());
        &self.notes[self.index..end]
    }

    pub fn pending_keys(&self) -> Vec<char> {
        self.current_group()
            .keys
            .into_iter()
            .filter(|key| self.pending.contains(key))
            .collect()
    }

    pub fn current_group_index(&self) -> usize {
        self.group_index
    }

    pub fn current_group(&self) -> ModifierGroup {
        self.current()
            .and_then(|note| note.modifier_groups().get(self.group_index).cloned())
            .unwrap_or_default()
    }

    pub fn completed(&self) -> bool {
        self.index >= self.notes.len()
    }

    pub fn progress(&self) -> i32 {
        if self.notes.is_empty() {
            return 0;
        }
        round_ties_even(self.index as f64 * 100.0 / self.notes.len() as f64)
    }

    pub fn accuracy(&self) -> Option<i32> {
        let attempts = self.correct + self.wrong;
        if attempts == 0 {
            None
        } else {
            Some(round_ties_even(self.correct as f64 * 100.0 / attempts as f64))
        }
    }

    pub fn timing_accuracy(&self) -> Option<i32> {
        if self.timing_scores.is_empty() {
            None
        } else {
            let average = self.timing_scores.iter().sum::<i32>() as f64
                / self.timing_scores.len() as f64;
            Some(round_ties_even(average))
        }
    }

    pub fn timing_scored(&self) -> usize {
        self.timing_scores.len()
    }

    pub fn duration_accuracy(&self) -> Option<i32> {
        if self.duration_scores.is_empty() {
            None
        } else {
            let average = self.duration_scores.iter().sum::<i32>() as f64
                / self.duration_scores.len() as f64;
            Some(round_ties_even(average))
        }
    }

    pub fn duration_scored(&self) -> usize {
        self.duration_scores.len()
    }

    pub fn duration_errors_ms(&self) -> &[f64] {
        &self.duration_errors_ms
    }

    pub fn last_duration_error_ms(&self) -> Option<f64> {
        self.last_duration_error_ms
    }

    pub fn timing_errors_ms(&self) -> &[f64] {
        &self.timing_errors_ms
    }

    pub fn last_timing_error_ms(&self) -> Option<f64> {
        self.last_timing_error_ms
    }

    pub fn correct(&self) -> usize {
        self.correct
    }

    pub fn wrong(&self) -> usize {
        self.wrong
    }

    pub fn index(&self) -> usize {
        self.index
    }

    pub fn last_result(&self) -> PracticeResult {
        self.last_result
    }

    pub fn mistakes(&self) -> &[TrainerMistake] {
        &self.mistakes
    }

    pub fn summary(&self) -> TrainerSummary {
        TrainerSummary {
            total_notes: self.notes.len(),
            completed_notes: self.index.min(self.notes.len()),
            correct_notes: self.correct,
            wrong_attempts: self.wrong,
            mistake_count: self.mistakes.len(),
            accuracy_percent: self.accuracy(),
            rhythm_accuracy_percent: self.timing_accuracy(),
            hold_accuracy_percent: self.duration_accuracy(),
        }
    }

    /// Register a key-down. A missing modifier mask infers Shift from the key.
    pub fn press(
        &mut self,
        key: char,
        timestamp: f64,
        modifiers: TrainerInputModifiers,
    ) -> PracticeResult {
        if self.paused {
            return PracticeResult::Ignored;
        }
        if self.completed() {
            self.last_result = PracticeResult::Completed;
            return self.last_result;
        }
        if !timestamp.is_finite() || timestamp < 0.0 {
            return PracticeResult::Ignored;
        }

        let group = self.current_group();
        let actual_modifiers = match modifiers {
            TrainerInputModifiers::InferFromKey => inferred_modifiers(key),
            TrainerInputModifiers::Explicit(mask) => mask,
        };

        let physical_key = get_keyboard_parts(key).0;
        if self.pending.contains(&key) || self.held_keys.contains_key(&physical_key) {
            // A physical key is counted only once until its key-up arrives.
            return PracticeResult::Duplicate;
        }
        if !group.keys.contains(&key) || actual_modifiers != group.modifiers {
            self.wrong += 1;
            let kind = if group.keys.contains(&key) {
                TrainerMistakeKind::WrongModifier
            } else {
                TrainerMistakeKind::WrongKey
            };
            self.mistakes.push(TrainerMistake {
                note_number: self.notes[self.index].source_index + 1,
                kind,
                expected: modifier_group_label(&group),
                actual: format_input_label(key, actual_modifiers),
                error_ms: None,
            });
            // Do not count hold durations from a chord attempt that was
            // invalidated by a wrong key or modifier.
            for held in self.held_keys.values_mut() {
                if held.note_index == self.index {
                    held.expected_duration_seconds = None;
                }
            }
            self.pending.clear();
            // Once an earlier modifier group has been completed, its first
            // valid key-down remains the logical note onset. A later typo in
            // another group must not rebase rhythm scoring to the retry.
            if self.group_index == 0 {
                self.pending_started_at = None;
            }
            self.pending_hold_scores
                .retain(|score| score.note_index != self.index);
            self.last_result = PracticeResult::Wrong;
            return self.last_result;
        }

        if self.pending.is_empty() && self.pending_started_at.is_none() {
            self.pending_started_at = Some(timestamp);
        }
        let expected_duration_seconds = self.current().and_then(|note| {
            let key_index = note.keys.iter().position(|expected| *expected == key);
            key_index
                .and_then(|index| note.key_duration_seconds.get(index).copied().flatten())
                .or(note.duration_seconds)
        });
        self.held_keys.insert(
            physical_key,
            HeldKey {
                pressed_at: timestamp,
                note_index: self.index,
                key,
                expected_duration_seconds,
            },
        );
        self.pending.insert(key);

        if group.keys.iter().all(|expected| self.pending.contains(expected)) {
            let group_count = self
                .current()
                .map(|note| note.modifier_groups().len())
                .unwrap_or(0);
            if self.group_index + 1 < group_count {
                self.group_index += 1;
                self.pending.clear();
                // Keep the first key-down as the note onset while the user
                // moves through modifier groups that form one logical chord.
                self.last_result = PracticeResult::Partial;
                return self.last_result;
            }

            let note = self.notes[self.index].clone();
            let actual_onset = self.pending_started_at.unwrap_or(timestamp);
            if let Some(expected_time) = note.time_seconds {
                if self.first_actual_time.is_none() {
                    self.first_actual_time = Some(actual_onset);
                    self.first_expected_time = Some(expected_time);
                } else if let (Some(first_actual), Some(first_expected)) =
                    (self.first_actual_time, self.first_expected_time)
                {
                    let expected_offset = expected_time - first_expected;
                    let actual_offset = actual_onset - first_actual;
                    let error_ms = (actual_offset - expected_offset) * 1000.0;
                    if error_ms.abs() >= self.timing_tolerance_ms {
                        self.mistakes.push(TrainerMistake {
                            note_number: self.notes[self.index].source_index + 1,
                            kind: if error_ms < 0.0 {
                                TrainerMistakeKind::RhythmEarly
                            } else {
                                TrainerMistakeKind::RhythmLate
                            },
                            expected: format!("+{:.0} ms from first note", expected_offset * 1000.0),
                            actual: format!("+{:.0} ms from first note", actual_offset * 1000.0),
                            error_ms: Some(error_ms),
                        });
                    }
                    let score = (100.0
                        * (1.0 - error_ms.abs() / self.timing_tolerance_ms))
                        .max(0.0);
                    self.timing_errors_ms.push(error_ms);
                    self.timing_scores.push(round_ties_even(score));
                    self.last_timing_error_ms = Some(error_ms);
                }
            }

            self.commit_pending_hold_scores(self.index);
            self.correct += 1;
            self.index += 1;
            self.pending.clear();
            self.group_index = 0;
            self.pending_started_at = None;
            self.last_result = if self.completed() {
                PracticeResult::Completed
            } else {
                PracticeResult::Correct
            };
            return self.last_result;
        }

        self.last_result = PracticeResult::Partial;
        self.last_result
    }

    /// Cancel incomplete input when the practice area loses focus.
    /// No timing score is recorded because the corresponding key-up may be
    /// delivered to another application.
    pub fn cancel_active_input(&mut self) {
        self.pending.clear();
        self.held_keys.clear();
        self.pending_hold_scores
            .retain(|score| score.note_index != self.index);
        self.group_index = 0;
        self.pending_started_at = None;
        // A window-focus pause is not a timing error. Rebase relative rhythm
        // scoring on the first note played after focus returns.
        self.first_actual_time = None;
        self.first_expected_time = None;
    }

    /// Register a key-up and score its hold duration when the note is timed.
    pub fn release(&mut self, key: char, timestamp: f64) -> HoldDurationResult {
        if self.paused {
            return HoldDurationResult::Ignored;
        }
        if !timestamp.is_finite() || timestamp < 0.0 {
            return HoldDurationResult::Ignored;
        }
        let physical_key = get_keyboard_parts(key).0;
        let Some(held) = self.held_keys.remove(&physical_key) else {
            return HoldDurationResult::Ignored;
        };
        let Some(expected) = held.expected_duration_seconds else {
            return HoldDurationResult::Released;
        };
        if !expected.is_finite() || expected <= 0.0 || timestamp < held.pressed_at {
            return HoldDurationResult::Ignored;
        }

        let actual = timestamp - held.pressed_at;
        let error_ms = (actual - expected) * 1000.0;
        let relative_error = (actual - expected).abs() / expected;
        let score = round_ties_even((100.0 * (1.0 - relative_error)).clamp(0.0, 100.0));
        // A mathematically exact 85% or 115% boundary can land a few ULPs
        // outside the interval after subtracting monotonic timestamps. Keep
        // the documented inclusive boundary stable across platforms.
        const BOUNDARY_EPSILON: f64 = 1e-9;
        let result = if relative_error > HOLD_DURATION_TOLERANCE_RATIO + BOUNDARY_EPSILON {
            if actual < expected {
                HoldDurationResult::TooShort
            } else {
                HoldDurationResult::TooLong
            }
        } else {
            HoldDurationResult::WithinTolerance
        };
        let pending_score = PendingHoldScore {
            note_index: held.note_index,
            error_ms,
            score,
            result,
            expected: format!("{} · {:.0} ms hold", held.key, expected * 1000.0),
            actual: format!("{} · {:.0} ms hold", held.key, actual * 1000.0),
        };

        // Do not publish a duration score while a chord is still incomplete.
        // If a later key invalidates this attempt, the earlier release must
        // not survive as a false hold-duration mistake.
        if held.note_index == self.index && !self.completed() {
            self.pending_hold_scores.push(pending_score);
            return HoldDurationResult::Released;
        }

        self.record_hold_score(pending_score);
        result
    }

    fn commit_pending_hold_scores(&mut self, note_index: usize) {
        let pending = std::mem::take(&mut self.pending_hold_scores);
        for score in pending {
            if score.note_index == note_index {
                self.record_hold_score(score);
            } else {
                self.pending_hold_scores.push(score);
            }
        }
    }

    fn record_hold_score(&mut self, score: PendingHoldScore) {
        self.duration_errors_ms.push(score.error_ms);
        self.duration_scores.push(score.score);
        self.last_duration_error_ms = Some(score.error_ms);

        let kind = match score.result {
            HoldDurationResult::TooShort => Some(TrainerMistakeKind::HoldTooShort),
            HoldDurationResult::TooLong => Some(TrainerMistakeKind::HoldTooLong),
            HoldDurationResult::WithinTolerance
            | HoldDurationResult::Released
            | HoldDurationResult::Ignored => None,
        };
        if let Some(kind) = kind {
            self.mistakes.push(TrainerMistake {
                note_number: self.notes[score.note_index].source_index + 1,
                kind,
                expected: score.expected,
                actual: score.actual,
                error_ms: Some(score.error_ms),
            });
        }
    }
}

fn format_input_label(key: char, modifiers: ModifierMask) -> String {
    let mut prefixes = Vec::new();
    if modifiers.contains(ModifierMask::CTRL) {
        prefixes.push("Ctrl");
    }
    if modifiers.contains(ModifierMask::SHIFT) {
        prefixes.push("Shift");
    }
    if modifiers.contains(ModifierMask::ALT) {
        prefixes.push("Alt");
    }
    if prefixes.is_empty() {
        key.to_string()
    } else {
        format!("{}+{}", prefixes.join("+"), key)
    }
}

fn modifier_group_label(group: &ModifierGroup) -> String {
    if group.modifiers.is_empty() {
        return group.keys.iter().collect();
    }
    let mut prefixes = Vec::new();
    if group.modifiers.contains(ModifierMask::CTRL) {
        prefixes.push("Ctrl");
    }
    if group.modifiers.contains(ModifierMask::SHIFT) {
        prefixes.push("Shift");
    }
    if group.modifiers.contains(ModifierMask::ALT) {
        prefixes.push("Alt");
    }
    format!("{}+{}", prefixes.join("+"), group.keys.iter().collect::<String>())
}

fn round_ties_even(value: f64) -> i32 {
    if !value.is_finite() {
        return 0;
    }
    let lower = value.floor();
    let fraction = value - lower;
    // Floating-point duration arithmetic can turn an exact decimal half
    // (for example 87.5%) into 87.49999999999999 on some targets.
    // Normalize only sub-nanopoint noise before applying ties-to-even.
    let half_delta = fraction - 0.5;
    let rounded = if half_delta.abs() <= 1e-9 {
        if (lower as i64) % 2 == 0 {
            lower
        } else {
            lower + 1.0
        }
    } else if half_delta < 0.0 {
        lower
    } else {
        lower + 1.0
    };
    rounded as i32
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extracts_single_notes_and_chords() {
        let notes = extract_practice_notes("q [we] r", 0, None);
        assert_eq!(
            notes.iter().map(|note| note.keys.clone()).collect::<Vec<_>>(),
            vec![vec!['q'], vec!['w', 'e'], vec!['r']]
        );
    }

    #[test]
    fn timed_extraction_keeps_press_events_and_onsets_only() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{120ms release}} [we] {{150ms press}} [we] {{300ms release}} r {{350ms press}}"
        );
        let notes = extract_practice_notes(&song, 0, None);
        assert_eq!(
            notes.iter().map(|note| note.keys.clone()).collect::<Vec<_>>(),
            vec![vec!['q'], vec!['w', 'e'], vec!['r']]
        );
        assert_eq!(
            notes.iter().map(|note| note.time_seconds).collect::<Vec<_>>(),
            vec![Some(0.0), Some(0.15), Some(0.35)]
        );
    }

    #[test]
    fn selected_fragments_are_sliced_after_extraction() {
        let notes = extract_practice_notes("q w e r t", 2, Some(2));
        assert_eq!(
            notes.iter().map(|note| note.label()).collect::<Vec<_>>(),
            vec!["e", "r"]
        );
    }

    #[test]
    fn plain_characters_are_separate_notes_unless_bracketed() {
        assert_eq!(extract_practice_notes("qwe", 0, None).len(), 3);
        assert_eq!(extract_practice_notes("[qwe]", 0, None).len(), 1);
    }

    #[test]
    fn selected_fragments_preserve_original_source_positions_in_wrong_key_reports() {
        let notes = extract_practice_notes("q w e r", 2, Some(2));
        assert_eq!(notes.iter().map(|note| note.source_index).collect::<Vec<_>>(), vec![2, 3]);

        let mut session = TrainerSession::new(notes, 160.0);
        assert_eq!(
            session.press('x', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Wrong
        );
        assert_eq!(session.mistakes()[0].note_number, 3);
        assert_eq!(session.mistakes()[0].expected, "e");
    }

    #[test]
    fn selected_timed_fragments_preserve_original_source_positions_in_hold_reports() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{100ms release}} w {{200ms press}} w {{300ms release}} e {{400ms press}} e {{520ms release}}"
        );
        let notes = extract_practice_notes(&song, 2, Some(1));
        assert_eq!(notes[0].source_index, 2);

        let mut session = TrainerSession::new(notes, 160.0);
        assert_eq!(
            session.press('e', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.release('e', 1.095), HoldDurationResult::TooShort);
        assert_eq!(session.mistakes()[0].note_number, 3);
    }

    #[test]
    fn session_scores_single_notes_chords_and_wrong_attempts() {
        let mut session = TrainerSession::new(
            extract_practice_notes("q [we] r", 0, None),
            160.0,
        );
        assert_eq!(session.accuracy(), None);
        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('w', 2.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('e', 2.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('x', 3.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.press('r', 4.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert!(session.completed());
        assert_eq!(session.correct(), 3);
        assert_eq!(session.wrong(), 1);
        assert_eq!(session.progress(), 100);
        assert_eq!(session.accuracy(), Some(75));
    }

    #[test]
    fn duplicate_chord_keys_are_not_scored_and_restart_resets_state() {
        let mut session =
            TrainerSession::new(extract_practice_notes("[we]", 0, None), 160.0);
        assert_eq!(
            session.press('w', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('w', 1.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Duplicate
        );
        assert_eq!(
            session.press('e', 1.2, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        session.restart();
        assert_eq!(session.index(), 0);
        assert_eq!(session.correct(), 0);
        assert_eq!(session.wrong(), 0);
        assert_eq!(
            session.press('x', 2.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.press('w', 2.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('e', 2.2, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
    }

    #[test]
    fn wrong_next_note_does_not_invalidate_previous_held_note_duration() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{100ms release}} w {{200ms press}} w {{300ms release}}"
        );
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        // q is intentionally still physically held after the first note.
        assert_eq!(
            session.press('x', 1.05, TrainerInputModifiers::InferFromKey),
            PracticeResult::Wrong
        );
        assert_eq!(session.release('q', 1.105), HoldDurationResult::WithinTolerance);
        assert_eq!(session.duration_scored(), 1);
    }

    #[test]
    fn wrong_key_invalidates_hold_scores_for_an_incomplete_chord() {
        let song = format!(
            "{TIMED_MARKER}[qw] {{0ms press}} [qw] {{300ms release}}"
        );
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('x', 1.05, TrainerInputModifiers::InferFromKey),
            PracticeResult::Wrong
        );
        assert_eq!(session.release('q', 1.12), HoldDurationResult::Released);
        assert_eq!(session.duration_scored(), 0);

        // The chord can be retried after the held key has actually been released.
        assert_eq!(
            session.press('q', 2.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('w', 2.05, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
    }

    #[test]
    fn released_key_from_incomplete_chord_is_not_scored_if_attempt_fails() {
        let song = format!("{TIMED_MARKER}[qw] {{0ms press}} [qw] {{300ms release}}");
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(session.release('q', 1.095), HoldDurationResult::Released);
        assert_eq!(session.duration_scored(), 0);
        assert!(session.mistakes().is_empty());

        assert_eq!(
            session.press('x', 1.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Wrong
        );
        assert_eq!(session.duration_scored(), 0);
        assert_eq!(session.mistakes().len(), 1);
        assert_eq!(session.mistakes()[0].kind, TrainerMistakeKind::WrongKey);

        assert_eq!(
            session.press('q', 2.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('w', 2.05, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.duration_scored(), 0);
    }

    #[test]
    fn released_key_from_successful_chord_is_scored_when_chord_completes() {
        let song = format!("{TIMED_MARKER}[qw] {{0ms press}} [qw] {{300ms release}}");
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(session.release('q', 1.3), HoldDurationResult::Released);
        assert_eq!(session.duration_scored(), 0);

        assert_eq!(
            session.press('w', 1.31, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.duration_scored(), 1);
        assert_eq!(session.duration_accuracy(), Some(100));
        assert!(session.mistakes().is_empty());
    }

    #[test]
    fn focus_loss_clears_partial_chord_and_stale_held_key_state() {
        let mut session = TrainerSession::new(extract_practice_notes("[qw]", 0, None), 160.0);
        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );

        session.cancel_active_input();

        assert!(session.pending_keys().is_empty());
        assert_eq!(session.release('q', 1.2), HoldDurationResult::Ignored);
        assert_eq!(
            session.press('q', 2.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('w', 2.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.wrong(), 0);
    }

    #[test]
    fn pausing_discards_partial_chord_input_and_resume_keeps_progress() {
        let mut session = TrainerSession::new(extract_practice_notes("q [we]", 0, None), 160.0);
        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('w', 1.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );

        session.pause();
        assert!(session.is_paused());
        assert_eq!(session.progress(), 50);
        assert!(session.pending_keys().is_empty());
        assert_eq!(
            session.press('e', 1.2, TrainerInputModifiers::InferFromKey),
            PracticeResult::Ignored
        );
        assert_eq!(session.release('w', 1.3), HoldDurationResult::Ignored);

        session.resume();
        assert!(!session.is_paused());
        assert_eq!(
            session.press('w', 5.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('e', 5.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.correct(), 2);
        assert_eq!(session.wrong(), 0);
    }

    #[test]
    fn pause_discards_held_timed_keyso_stale_release_after_resume_is_ignored() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{120ms release}} w {{300ms press}} w {{420ms release}}"
        );
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(session.duration_scored(), 0);

        session.pause();
        session.resume();

        // This is the key-up for a physical key held before the pause.
        assert_eq!(session.release('q', 2.0), HoldDurationResult::Ignored);
        assert_eq!(session.duration_scored(), 0);
        assert!(session.mistakes().is_empty());

        assert_eq!(
            session.press('w', 2.5, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.release('w', 2.62), HoldDurationResult::WithinTolerance);
        assert_eq!(session.duration_scored(), 1);
        assert_eq!(session.mistakes().len(), 0);
    }

    #[test]
    fn focus_loss_rebases_rhythm_without_scoring_the_time_away() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{120ms release}} w {{500ms press}} w {{620ms release}} e {{1000ms press}} e {{1120ms release}}"
        );
        let mut session =
            TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 10.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        session.cancel_active_input();
        assert_eq!(
            session.press('w', 20.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(session.timing_scored(), 0);
        assert_eq!(session.timing_accuracy(), None);
        assert_eq!(
            session.press('e', 20.5, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.timing_scored(), 1);
        assert_eq!(session.timing_accuracy(), Some(100));
        assert_eq!(session.timing_errors_ms(), &[0.0]);
    }

    #[test]
    fn round_ties_even_normalizes_floating_point_halfway_noise() {
        assert_eq!(round_ties_even(87.49999999999999), 88);
        assert_eq!(round_ties_even(86.49999999999999), 86);
        assert_eq!(round_ties_even(87.50000000000001), 88);
        assert_eq!(round_ties_even(88.50000000000001), 88);
    }

    #[test]
    fn timed_extraction_preserves_expected_key_hold_duration() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{120ms release}} w {{300ms press}} w {{450ms release}}"
        );
        let notes = extract_practice_notes(&song, 0, None);

        assert_eq!(notes.len(), 2);
        assert!((notes[0].duration_seconds.unwrap() - 0.12).abs() < 0.0001);
        assert!((notes[1].duration_seconds.unwrap() - 0.15).abs() < 0.0001);
    }

    #[test]
    fn timed_chord_extraction_keeps_per_key_hold_durations_for_partial_releases() {
        let song = format!(
            "{TIMED_MARKER}[qwe] {{0ms press}} e {{200ms release}} [qw] {{300ms release}}"
        );
        let notes = extract_practice_notes(&song, 0, None);
        assert_eq!(notes.len(), 1);
        assert_eq!(notes[0].keys, vec!['q', 'w', 'e']);
        assert_eq!(
            notes[0].key_duration_seconds,
            vec![Some(0.3), Some(0.3), Some(0.2)]
        );
        assert_eq!(notes[0].duration_seconds, None);

        let mut session = TrainerSession::new(notes, 160.0);
        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('w', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('e', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.release('e', 1.2), HoldDurationResult::WithinTolerance);
        assert_eq!(session.release('q', 1.3), HoldDurationResult::WithinTolerance);
        assert_eq!(session.release('w', 1.3), HoldDurationResult::WithinTolerance);
        assert_eq!(session.duration_scored(), 3);
        assert_eq!(session.duration_accuracy(), Some(100));
        assert!(session.mistakes().is_empty());
    }

    #[test]
    fn timed_hold_pairing_keeps_modifier_on_press_without_requiring_it_on_release() {
        let song = format!(
            "{TIMED_MARKER}~q {{0ms press}} q {{120ms release}}"
        );
        let notes = extract_practice_notes(&song, 0, None);

        assert_eq!(notes.len(), 1);
        assert!(notes[0].key_modifiers[0].contains(ModifierMask::CTRL));
        assert!((notes[0].duration_seconds.unwrap() - 0.12).abs() < 0.0001);
    }

    #[test]
    fn hold_duration_within_fifteen_percent_scores_as_accurate() {
        let song = format!("{TIMED_MARKER}q {{0ms press}} q {{120ms release}}");
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.release('q', 1.105), HoldDurationResult::WithinTolerance);
        assert_eq!(session.duration_scored(), 1);
        assert_eq!(session.duration_accuracy(), Some(88));
    }

    #[test]
    fn hold_duration_outside_fifteen_percent_is_marked_too_short_or_too_long() {
        let short_song = format!("{TIMED_MARKER}q {{0ms press}} q {{120ms release}}");
        let mut short = TrainerSession::new(extract_practice_notes(&short_song, 0, None), 160.0);
        short.press('q', 1.0, TrainerInputModifiers::InferFromKey);
        assert_eq!(short.release('q', 1.095), HoldDurationResult::TooShort);
        assert_eq!(short.duration_accuracy(), Some(79));

        let long_song = format!("{TIMED_MARKER}q {{0ms press}} q {{120ms release}}");
        let mut long = TrainerSession::new(extract_practice_notes(&long_song, 0, None), 160.0);
        long.press('q', 1.0, TrainerInputModifiers::InferFromKey);
        assert_eq!(long.release('q', 1.145), HoldDurationResult::TooLong);
        assert_eq!(long.duration_accuracy(), Some(79));
    }

    #[test]
    fn untimed_notes_do_not_create_hold_duration_scores() {
        let mut session = TrainerSession::new(extract_practice_notes("q", 0, None), 160.0);
        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.release('q', 1.3), HoldDurationResult::Released);
        assert_eq!(session.duration_scored(), 0);
        assert_eq!(session.duration_accuracy(), None);
    }

    #[test]
    fn one_timed_note_establishes_a_baseline_without_scoring_rhythm() {
        let song = format!(
            "{TIMED_MARKER}q {{250ms press}} q {{400ms release}}"
        );
        let mut session =
            TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);

        assert_eq!(
            session.press('q', 12.5, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert!(session.timing_errors_ms().is_empty());
        assert_eq!(session.timing_scored(), 0);
        assert_eq!(session.timing_accuracy(), None);
        assert_eq!(session.last_timing_error_ms(), None);
    }

    #[test]
    fn ready_and_duplicate_results_preserve_python_trainer_state_semantics() {
        let mut session =
            TrainerSession::new(extract_practice_notes("[we]", 0, None), 160.0);

        assert_eq!(session.last_result(), PracticeResult::Ready);
        assert_eq!(
            session.press('w', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(session.last_result(), PracticeResult::Partial);
        assert_eq!(
            session.press('w', 1.1, TrainerInputModifiers::InferFromKey),
            PracticeResult::Duplicate
        );
        // Python returns "duplicate" without mutating last_result.
        assert_eq!(session.last_result(), PracticeResult::Partial);

        session.restart();
        assert_eq!(session.last_result(), PracticeResult::Ready);
    }

    #[test]
    fn empty_session_is_completed_and_has_zero_progress() {
        let mut session = TrainerSession::new(Vec::new(), 160.0);
        assert!(session.completed());
        assert_eq!(session.progress(), 0);
        assert_eq!(session.accuracy(), None);
        assert_eq!(
            session.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
    }

    #[test]
    fn timed_training_scores_relative_rhythm() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{100ms release}} w {{500ms press}} w {{600ms release}}"
        );
        let mut session =
            TrainerSession::new(extract_practice_notes(&song, 0, None), 100.0);
        assert_eq!(
            session.press('q', 10.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('w', 10.5, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.timing_errors_ms(), &[0.0]);
        assert_eq!(session.timing_scored(), 1);
        assert_eq!(session.timing_accuracy(), Some(100));
    }

    #[test]
    fn rhythm_onset_uses_first_key_across_sequential_modifier_groups() {
        let notes = vec![
            PracticeNote {
                keys: vec!['e'],
                source_index: 0,
                time_seconds: Some(0.0),
                duration_seconds: None,
                key_duration_seconds: Vec::new(),
                key_modifiers: vec![ModifierMask::default()],
            },
            PracticeNote {
                keys: vec!['q', 'w'],
                source_index: 1,
                time_seconds: Some(1.0),
                duration_seconds: None,
                key_duration_seconds: Vec::new(),
                key_modifiers: vec![ModifierMask::CTRL, ModifierMask::default()],
            },
        ];
        let mut session = TrainerSession::new(notes, 160.0);

        assert_eq!(
            session.press('e', 10.0, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('q', 11.0, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Partial
        );
        assert_eq!(session.current_group_index(), 1);
        assert_eq!(
            session.press('w', 12.0, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Completed
        );
        assert_eq!(session.timing_errors_ms(), &[0.0]);
        assert_eq!(session.timing_accuracy(), Some(100));
        assert!(session.mistakes().is_empty());
    }

    #[test]
    fn late_or_early_notes_reduce_relative_rhythm_score() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{100ms release}} w {{500ms press}} w {{600ms release}}"
        );
        let mut session =
            TrainerSession::new(extract_practice_notes(&song, 0, None), 100.0);
        session.press('q', 10.0, TrainerInputModifiers::InferFromKey);
        session.press('w', 10.2, TrainerInputModifiers::InferFromKey);
        assert!((session.last_timing_error_ms().unwrap() + 300.0).abs() < 0.001);
        assert_eq!(session.timing_scored(), 1);
        assert_eq!(session.timing_accuracy(), Some(0));
    }

    #[test]
    fn chord_timing_uses_first_key_as_the_actual_onset() {
        let song = format!(
            "{TIMED_MARKER}[we] {{0ms press}} [we] {{250ms release}} q {{500ms press}} q {{600ms release}}"
        );
        let mut session =
            TrainerSession::new(extract_practice_notes(&song, 0, None), 100.0);
        assert_eq!(
            session.press('w', 20.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('e', 20.03, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('q', 20.5, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.timing_scored(), 1);
        assert_eq!(session.timing_accuracy(), Some(100));
    }

    #[test]
    fn plain_text_practice_does_not_claim_rhythm_scoring() {
        let mut session =
            TrainerSession::new(extract_practice_notes("q w e", 0, None), 160.0);
        session.press('q', 1.0, TrainerInputModifiers::InferFromKey);
        session.press('w', 10.0, TrainerInputModifiers::InferFromKey);
        assert_eq!(session.timing_accuracy(), None);
    }

    #[test]
    fn impossible_modifier_chord_is_split_into_sequential_groups() {
        let note = extract_practice_notes("[d~sJG]", 0, None).remove(0);
        assert_eq!(note.keys, vec!['s', 'J', 'G', 'd']);
        assert_eq!(
            note.modifier_groups(),
            vec![
                ModifierGroup {
                    modifiers: ModifierMask::CTRL,
                    keys: vec!['s'],
                },
                ModifierGroup {
                    modifiers: ModifierMask::SHIFT,
                    keys: vec!['J', 'G'],
                },
                ModifierGroup {
                    modifiers: ModifierMask::default(),
                    keys: vec!['d'],
                },
            ]
        );
    }

    #[test]
    fn trainer_requires_modifier_groups_in_sequence() {
        let mut session =
            TrainerSession::new(extract_practice_notes("[d~sJG]", 0, None), 160.0);

        assert_eq!(
            session.press('d', 1.0, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.current_group().modifiers,
            ModifierMask::CTRL
        );

        assert_eq!(
            session.press('s', 2.0, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Partial
        );
        assert_eq!(
            session.current_group().modifiers,
            ModifierMask::SHIFT
        );
        assert_eq!(
            session.press('J', 3.0, TrainerInputModifiers::Explicit(ModifierMask::SHIFT)),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('G', 3.1, TrainerInputModifiers::Explicit(ModifierMask::SHIFT)),
            PracticeResult::Partial
        );
        assert_eq!(
            session.current_group().modifiers,
            ModifierMask::default()
        );
        assert_eq!(
            session.press('d', 4.0, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Completed
        );
        assert_eq!(session.correct(), 1);
        assert_eq!(session.wrong(), 1);
    }

    #[test]
    fn trainer_rejects_correct_key_with_wrong_modifier_state() {
        let mut session = TrainerSession::new(extract_practice_notes("~s", 0, None), 160.0);
        assert_eq!(
            session.press('s', 1.0, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.press('s', 2.0, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Completed
        );
    }

    #[test]
    fn uppercase_note_requires_shift_modifier() {
        let mut session = TrainerSession::new(extract_practice_notes("J", 0, None), 160.0);
        assert_eq!(
            session.current_group().modifiers,
            ModifierMask::SHIFT
        );
        assert_eq!(
            session.press('J', 1.0, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.press('J', 2.0, TrainerInputModifiers::Explicit(ModifierMask::SHIFT)),
            PracticeResult::Completed
        );
    }

    #[test]
    fn invalid_timestamps_are_ignored_and_pending_keys_are_exposed() {
        let mut session = TrainerSession::new(extract_practice_notes("[we]", 0, None), 160.0);
        assert_eq!(
            session.press('w', f64::NAN, TrainerInputModifiers::InferFromKey),
            PracticeResult::Ignored
        );
        assert_eq!(
            session.press('w', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Partial
        );
        assert_eq!(session.pending_keys(), vec!['w']);
        assert_eq!(session.upcoming().len(), 1);
    }
    
    #[test]
    fn empty_and_completed_sessions_expose_an_empty_modifier_group() {
        let empty = TrainerSession::new(Vec::new(), 160.0);
        assert_eq!(empty.current_group(), ModifierGroup::default());

        let mut completed =
            TrainerSession::new(extract_practice_notes("q", 0, None), 160.0);
        assert_eq!(
            completed.press('q', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(completed.current_group(), ModifierGroup::default());
    }
    #[test]
    fn wrong_inputs_are_recorded_with_note_position_and_modifier_context() {
        let mut session = TrainerSession::new(extract_practice_notes("~q r", 0, None), 160.0);
        assert_eq!(
            session.press('x', 1.0, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.press('q', 1.1, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.press('q', 1.2, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('r', 1.3, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.mistakes().len(), 2);
        assert_eq!(session.mistakes()[0].note_number, 1);
        assert_eq!(session.mistakes()[0].kind, TrainerMistakeKind::WrongKey);
        assert_eq!(session.mistakes()[0].expected, "Ctrl+q");
        assert_eq!(session.mistakes()[0].actual, "Ctrl+x");
        assert_eq!(session.mistakes()[1].kind, TrainerMistakeKind::WrongModifier);
        assert_eq!(session.mistakes()[1].actual, "q");
        assert_eq!(session.summary().mistake_count, 2);
        session.restart();
        assert!(session.mistakes().is_empty());
        assert_eq!(session.summary().mistake_count, 0);
    }

    #[test]
    fn summary_reports_completed_notes_attempts_and_accuracy() {
        let mut session = TrainerSession::new(extract_practice_notes("q w", 0, None), 160.0);
        session.press('x', 1.0, TrainerInputModifiers::InferFromKey);
        session.press('q', 1.1, TrainerInputModifiers::InferFromKey);
        session.press('w', 1.2, TrainerInputModifiers::InferFromKey);
        let summary = session.summary();
        assert_eq!(summary.total_notes, 2);
        assert_eq!(summary.completed_notes, 2);
        assert_eq!(summary.correct_notes, 2);
        assert_eq!(summary.wrong_attempts, 1);
        assert_eq!(summary.mistake_count, 1);
        assert_eq!(summary.accuracy_percent, Some(67));
        assert_eq!(summary.rhythm_accuracy_percent, None);
        assert_eq!(summary.hold_accuracy_percent, None);
    }

    #[test]
    fn hold_mistakes_capture_expected_and_actual_duration() {
        let song = format!("{TIMED_MARKER}q {{0ms press}} q {{120ms release}}");
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);
        session.press('q', 1.0, TrainerInputModifiers::InferFromKey);
        assert_eq!(session.release('q', 1.095), HoldDurationResult::TooShort);
        let mistake = session.mistakes().last().unwrap();
        assert_eq!(mistake.note_number, 1);
        assert_eq!(mistake.kind, TrainerMistakeKind::HoldTooShort);
        assert_eq!(mistake.expected, "q · 120 ms hold");
        assert_eq!(mistake.actual, "q · 95 ms hold");
        assert!((mistake.error_ms.unwrap() + 25.0).abs() < 0.001);
    }

    #[test]
    fn rhythm_error_at_the_tolerance_boundary_is_recorded() {
        let notes = vec![
            PracticeNote {
                keys: vec!['q'],
                source_index: 0,
                time_seconds: Some(0.0),
                duration_seconds: None,
                key_duration_seconds: Vec::new(),
                key_modifiers: vec![ModifierMask::default()],
            },
            PracticeNote {
                keys: vec!['w'],
                source_index: 1,
                time_seconds: Some(0.5),
                duration_seconds: None,
                key_duration_seconds: Vec::new(),
                key_modifiers: vec![ModifierMask::default()],
            },
        ];
        let mut session = TrainerSession::new(notes, 156.25);

        assert_eq!(
            session.press('q', 10.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('w', 10.65625, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.timing_accuracy(), Some(0));
        assert_eq!(session.mistakes().len(), 1);
        assert_eq!(session.mistakes()[0].kind, TrainerMistakeKind::RhythmLate);
        assert_eq!(session.mistakes()[0].error_ms, Some(156.25));
    }

    #[test]
    fn rhythm_mistakes_capture_the_note_and_signed_offset() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{100ms release}} w {{500ms press}} w {{600ms release}}"
        );
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 100.0);
        session.press('q', 5.0, TrainerInputModifiers::InferFromKey);
        session.press('w', 5.8, TrainerInputModifiers::InferFromKey);
        let mistake = session.mistakes().last().unwrap();
        assert_eq!(mistake.note_number, 2);
        assert_eq!(mistake.kind, TrainerMistakeKind::RhythmLate);
        assert_eq!(mistake.expected, "+500 ms from first note");
        assert_eq!(mistake.actual, "+800 ms from first note");
        assert!((mistake.error_ms.unwrap() - 300.0).abs() < 0.001);
    }

    #[test]
    fn sliced_practice_range_retains_full_song_note_positions_for_mistakes() {
        let notes = extract_practice_notes("q w e r", 1, Some(2));
        assert_eq!(
            notes.iter().map(|note| note.source_index).collect::<Vec<_>>(),
            vec![1, 2]
        );

        let mut session = TrainerSession::new(notes, 160.0);
        assert_eq!(
            session.press('x', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Wrong
        );
        assert_eq!(session.mistakes()[0].note_number, 2);
    }

    #[test]
    fn sliced_timed_practice_range_keeps_hold_duration_and_original_position() {
        let song = format!(
            "{TIMED_MARKER}q {{0ms press}} q {{100ms release}} w {{150ms press}} w {{300ms release}} e {{400ms press}} e {{500ms release}}"
        );
        let notes = extract_practice_notes(&song, 1, Some(1));
        assert_eq!(notes.len(), 1);
        assert_eq!(notes[0].source_index, 1);
        assert!((notes[0].duration_seconds.unwrap() - 0.15).abs() < 0.0001);

        let mut session = TrainerSession::new(notes, 160.0);
        assert_eq!(
            session.press('w', 1.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(session.release('w', 1.10), HoldDurationResult::TooShort);
        assert_eq!(session.mistakes().last().unwrap().note_number, 2);
    }

    #[test]
    fn completed_session_summary_keeps_full_error_history_after_later_correct_notes() {
        let mut session = TrainerSession::new(extract_practice_notes("q w e", 0, None), 160.0);
        session.press('x', 1.0, TrainerInputModifiers::InferFromKey);
        session.press('q', 1.1, TrainerInputModifiers::InferFromKey);
        session.press('w', 1.2, TrainerInputModifiers::InferFromKey);
        session.press('e', 1.3, TrainerInputModifiers::InferFromKey);
        assert!(session.completed());
        assert_eq!(session.mistakes().len(), 1);
        assert_eq!(session.mistakes()[0].note_number, 1);
        assert_eq!(session.mistakes()[0].actual, "x");
    }


    #[test]
    fn interleaved_modifier_states_are_grouped_without_repeating_a_modifier() {
        let notes = extract_practice_notes("[d~sJ~fG]", 0, None);
        assert_eq!(notes.len(), 1);
        let note = &notes[0];
        assert_eq!(note.keys, vec!['s', 'f', 'J', 'G', 'd']);
        assert_eq!(
            note.modifier_groups(),
            vec![
                ModifierGroup {
                    modifiers: ModifierMask::CTRL,
                    keys: vec!['s', 'f'],
                },
                ModifierGroup {
                    modifiers: ModifierMask::SHIFT,
                    keys: vec!['J', 'G'],
                },
                ModifierGroup {
                    modifiers: ModifierMask::default(),
                    keys: vec!['d'],
                },
            ]
        );

        let mut session = TrainerSession::new(notes, 150.0);
        assert_eq!(
            session.press('s', 1.0, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('f', 1.1, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Partial
        );
        assert_eq!(session.current_group().modifiers, ModifierMask::SHIFT);
        assert_eq!(
            session.press('J', 1.2, TrainerInputModifiers::Explicit(ModifierMask::SHIFT)),
            PracticeResult::Partial
        );
        assert_eq!(
            session.press('G', 1.3, TrainerInputModifiers::Explicit(ModifierMask::SHIFT)),
            PracticeResult::Partial
        );
        assert!(session.current_group().modifiers.is_empty());
        assert_eq!(
            session.press('d', 1.4, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Completed
        );
    }


    #[test]
    fn wrong_input_in_later_modifier_group_preserves_original_note_onset() {
        let notes = vec![
            PracticeNote {
                keys: vec!['q', 'W'],
                source_index: 0,
                time_seconds: Some(0.0),
                duration_seconds: None,
                key_duration_seconds: Vec::new(),
                key_modifiers: vec![ModifierMask::CTRL, ModifierMask::SHIFT],
            },
            PracticeNote {
                keys: vec!['e'],
                source_index: 1,
                time_seconds: Some(0.5),
                duration_seconds: None,
                key_duration_seconds: Vec::new(),
                key_modifiers: vec![ModifierMask::default()],
            },
        ];
        let mut session = TrainerSession::new(notes, 160.0);

        // The Ctrl group establishes the note onset.
        assert_eq!(
            session.press('q', 10.0, TrainerInputModifiers::Explicit(ModifierMask::CTRL)),
            PracticeResult::Partial
        );
        assert_eq!(session.current_group().modifiers, ModifierMask::SHIFT);

        // A typo in the Shift group must not move that onset forward.
        assert_eq!(
            session.press('x', 10.1, TrainerInputModifiers::Explicit(ModifierMask::SHIFT)),
            PracticeResult::Wrong
        );
        assert_eq!(
            session.press('W', 10.2, TrainerInputModifiers::Explicit(ModifierMask::SHIFT)),
            PracticeResult::Correct
        );
        assert_eq!(
            session.press('e', 10.5, TrainerInputModifiers::Explicit(ModifierMask::default())),
            PracticeResult::Completed
        );

        assert_eq!(session.timing_errors_ms(), &[0.0]);
        assert_eq!(session.mistakes().len(), 1);
        assert_eq!(session.mistakes()[0].kind, TrainerMistakeKind::WrongKey);
    }


    #[test]
    fn ctrl_marker_is_consumed_by_a_duplicate_chord_key() {
        let notes = extract_practice_notes("[q~qw]", 0, None);
        assert_eq!(notes.len(), 1);
        assert_eq!(notes[0].keys, vec!['q', 'w']);
        assert_eq!(
            notes[0].modifier_groups(),
            vec![ModifierGroup {
                modifiers: ModifierMask::default(),
                keys: vec!['q', 'w'],
            }]
        );
    }


    #[test]
    fn outer_ctrl_marker_applies_to_chord_without_treating_inner_marker_as_a_key() {
        let notes = extract_practice_notes("~[q~we]", 0, None);
        assert_eq!(notes.len(), 1);
        assert_eq!(notes[0].keys, vec!['q', 'w', 'e']);
        assert_eq!(
            notes[0].modifier_groups(),
            vec![ModifierGroup {
                modifiers: ModifierMask::CTRL,
                keys: vec!['q', 'w', 'e'],
            }]
        );
    }


    #[test]
    fn exact_eighty_five_and_one_hundred_fifteen_percent_hold_boundaries_are_accepted() {
        let song = format!("{TIMED_MARKER}q {{0ms press}} q {{120ms release}}");

        let mut lower = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);
        assert_eq!(
            lower.press('q', 0.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(
            lower.release('q', 0.102),
            HoldDurationResult::WithinTolerance
        );

        let mut upper = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);
        assert_eq!(
            upper.press('q', 0.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(
            upper.release('q', 0.138),
            HoldDurationResult::WithinTolerance
        );
    }

    #[test]
    fn hold_just_below_eighty_five_percent_is_still_too_short() {
        let song = format!("{TIMED_MARKER}q {{0ms press}} q {{120ms release}}");
        let mut session = TrainerSession::new(extract_practice_notes(&song, 0, None), 160.0);
        assert_eq!(
            session.press('q', 0.0, TrainerInputModifiers::InferFromKey),
            PracticeResult::Completed
        );
        assert_eq!(
            session.release('q', 0.1019),
            HoldDurationResult::TooShort
        );
    }

}

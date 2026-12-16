//! Cross-platform key-down/key-up output with reference-counted modifiers.
//!
//! The production adapter is intentionally separated from notation and the
//! playback scheduler. This lets the scheduler be tested with a fake emitter
//! without sending input to the user's active application.

use std::collections::{HashMap, HashSet};
use std::thread;
use std::time::Duration;

use enigo::{Direction, Enigo, Key as EnigoKey, Keyboard, Settings};

use crate::notation::{get_keyboard_parts, is_valid_key};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum OutputKey {
    Character(char),
    Control,
    Shift,
    Alt,
    ArrowUp,
    ArrowDown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum KeyDirection {
    Press,
    Release,
}

pub trait KeyEmitter {
    fn emit(&mut self, key: OutputKey, direction: KeyDirection) -> Result<(), String>;
}

pub struct EnigoEmitter {
    enigo: Enigo,
}

impl EnigoEmitter {
    pub fn new() -> Result<Self, String> {
        let enigo = Enigo::new(&Settings::default()).map_err(|error| error.to_string())?;
        Ok(Self { enigo })
    }
}

impl KeyEmitter for EnigoEmitter {
    fn emit(&mut self, key: OutputKey, direction: KeyDirection) -> Result<(), String> {
        let key = match key {
            OutputKey::Character(character) => EnigoKey::Unicode(character),
            OutputKey::Control => EnigoKey::Control,
            OutputKey::Shift => EnigoKey::Shift,
            OutputKey::Alt => EnigoKey::Alt,
            OutputKey::ArrowUp => EnigoKey::UpArrow,
            OutputKey::ArrowDown => EnigoKey::DownArrow,
        };
        let direction = match direction {
            KeyDirection::Press => Direction::Press,
            KeyDirection::Release => Direction::Release,
        };
        self.enigo
            .key(key, direction)
            .map_err(|error| error.to_string())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct KeyboardOutputError(pub String);

impl std::fmt::Display for KeyboardOutputError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for KeyboardOutputError {}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Modifier {
    Control,
    Shift,
    Alt,
}

impl Modifier {
    const ALL: [Self; 3] = [Self::Control, Self::Shift, Self::Alt];

    fn key(self) -> OutputKey {
        match self {
            Self::Control => OutputKey::Control,
            Self::Shift => OutputKey::Shift,
            Self::Alt => OutputKey::Alt,
        }
    }

    fn index(self) -> usize {
        match self {
            Self::Control => 0,
            Self::Shift => 1,
            Self::Alt => 2,
        }
    }
}

#[derive(Debug, Clone, Copy, Default)]
struct ModifierState {
    users: usize,
    is_down: bool,
}

#[derive(Debug, Clone)]
struct HeldKey {
    modifiers: Vec<Modifier>,
    /// Number of overlapping note instances that still own this physical key.
    press_count: usize,
}

#[derive(Debug, Clone, Copy)]
struct PreparedKey {
    base: char,
    shifted: bool,
}

pub struct KeyboardOutput<E: KeyEmitter> {
    emitter: E,
    held: HashMap<char, HeldKey>,
    held_special_keys: HashSet<OutputKey>,
    modifiers: [ModifierState; 3],
}

impl<E: KeyEmitter> KeyboardOutput<E> {
    pub fn new(emitter: E) -> Self {
        Self {
            emitter,
            held: HashMap::new(),
            held_special_keys: HashSet::new(),
            modifiers: [ModifierState::default(); 3],
        }
    }

    pub fn emitter(&self) -> &E {
        &self.emitter
    }

    pub fn held_key_count(&self) -> usize {
        self.held.len()
    }

    pub fn held_special_key_count(&self) -> usize {
        self.held_special_keys.len()
    }

    /// Tap an arrow key used by the legacy piano transpose control.
    ///
    /// The arrow is tracked until key-up succeeds, so release_all and Drop can
    /// retry cleanup if the platform reports a transient release failure.
    pub fn tap_key(&mut self, key: OutputKey) -> Result<(), KeyboardOutputError> {
        if !matches!(key, OutputKey::ArrowUp | OutputKey::ArrowDown) {
            return Err(KeyboardOutputError(
                "Only navigation keys can be tapped through this method.".to_owned(),
            ));
        }
        if !self.held_special_keys.insert(key) {
            return Err(KeyboardOutputError(
                "The navigation key is already held.".to_owned(),
            ));
        }
        if let Err(error) = self.emitter.emit(key, KeyDirection::Press) {
            self.held_special_keys.remove(&key);
            return Err(KeyboardOutputError(error));
        }

        // Match the legacy adapter's short physical key-down interval.
        thread::sleep(Duration::from_millis(2));
        self.emitter
            .emit(key, KeyDirection::Release)
            .map_err(KeyboardOutputError)?;
        self.held_special_keys.remove(&key);
        Ok(())
    }

    /// Press a notation chord. Ctrl applies to every key; Shift is inferred
    /// from uppercase letters and shifted symbols in the existing key map.
    ///
    /// Overlapping instances of the same physical key are reference-counted;
    /// the OS key-up is sent only after the final matching release. Conflicting
    /// modifier states for an already-held physical key are rejected. If any OS
    /// event fails, references acquired by this call are rolled back.
    pub fn press_chord(
        &mut self,
        keys: &str,
        ctrl: bool,
    ) -> Result<(), KeyboardOutputError> {
        let mut prepared = Vec::new();
        let mut seen: HashMap<char, bool> = HashMap::new();

        for character in keys.chars() {
            if !is_valid_key(character) {
                return Err(KeyboardOutputError(format!(
                    "Unsupported AstraKeys character: {character:?}"
                )));
            }
            let (base, shifted) = get_keyboard_parts(character);
            if let Some(previous_shifted) = seen.get(&base) {
                if *previous_shifted != shifted {
                    return Err(KeyboardOutputError(format!(
                        "Chord contains conflicting variants of physical key {base:?}"
                    )));
                }
                continue;
            }
            seen.insert(base, shifted);
            prepared.push(PreparedKey { base, shifted });
        }

        if prepared.is_empty() {
            return Err(KeyboardOutputError("Chord contains no keys.".to_owned()));
        }

        let mut acquired_keys = Vec::new();
        for key in prepared {
            let mut required = Vec::with_capacity(2);
            if ctrl {
                required.push(Modifier::Control);
            }
            if key.shifted {
                required.push(Modifier::Shift);
            }

            if let Some(existing) = self.held.get(&key.base) {
                if existing.modifiers != required {
                    self.rollback_press_refs(&acquired_keys);
                    return Err(KeyboardOutputError(format!(
                        "Cannot overlap physical key {:?} with different modifier states",
                        key.base
                    )));
                }
                let Some(next_count) = existing.press_count.checked_add(1) else {
                    self.rollback_press_refs(&acquired_keys);
                    return Err(KeyboardOutputError(
                        "Too many overlapping presses for one physical key.".to_owned()
                    ));
                };
                if let Some(held) = self.held.get_mut(&key.base) {
                    held.press_count = next_count;
                }
                acquired_keys.push(key.base);
                continue;
            }

            let mut acquired = Vec::new();
            for modifier in required.iter().copied() {
                if let Err(error) = self.acquire_modifier(modifier) {
                    self.rollback_modifiers(&acquired);
                    self.rollback_press_refs(&acquired_keys);
                    return Err(error);
                }
                acquired.push(modifier);
            }

            if let Err(error) = self.emitter.emit(
                OutputKey::Character(key.base),
                KeyDirection::Press,
            ) {
                self.rollback_modifiers(&acquired);
                self.rollback_press_refs(&acquired_keys);
                return Err(KeyboardOutputError(error));
            }

            self.held.insert(
                key.base,
                HeldKey {
                    modifiers: acquired,
                    press_count: 1,
                },
            );
            acquired_keys.push(key.base);
        }

        Ok(())
    }

    /// Release the physical keys named by a notation chord. Modifier state is
    /// taken from the matching key-down event rather than inferred from the
    /// key-up character, because Shift may already have changed.
    pub fn release_chord(&mut self, keys: &str) -> Result<(), KeyboardOutputError> {
        let mut seen = HashSet::new();
        let mut first_error = None;

        for character in keys.chars() {
            if !is_valid_key(character) {
                continue;
            }
            let (base, _) = get_keyboard_parts(character);
            if !seen.insert(base) {
                continue;
            }
            if let Err(error) = self.release_physical_key(base) {
                first_error.get_or_insert(error);
            }
        }

        match first_error {
            Some(error) => Err(error),
            None => Ok(()),
        }
    }

    /// Release every key and modifier still owned by this output object.
    /// This must be called on stop, cancellation, and application shutdown.
    pub fn release_all(&mut self) -> Result<(), KeyboardOutputError> {
        let mut keys: Vec<char> = self.held.keys().copied().collect();
        keys.sort_unstable();
        let mut first_error = None;

        for key in keys {
            let Some(held) = self.held.get(&key).cloned() else {
                continue;
            };

            match self.emitter.emit(
                OutputKey::Character(key),
                KeyDirection::Release,
            ) {
                Ok(()) => {
                    self.held.remove(&key);
                    for modifier in held.modifiers.into_iter().rev() {
                        let state = &mut self.modifiers[modifier.index()];
                        state.users = state.users.saturating_sub(1);
                    }
                }
                Err(error) => {
                    // Keep the key in the held map. Drop (or a caller retry)
                    // can issue another key-up instead of forgetting it.
                    first_error.get_or_insert(KeyboardOutputError(error));
                }
            }
        }

        // Even when a key-up failed, always try every modifier-up. Leaving
        // Shift/Ctrl/Alt held is worse than returning a cleanup error.
        for modifier in Modifier::ALL {
            let state = &mut self.modifiers[modifier.index()];
            state.users = 0;
            if state.is_down {
                match self.emitter.emit(modifier.key(), KeyDirection::Release) {
                    Ok(()) => state.is_down = false,
                    Err(error) => {
                        first_error.get_or_insert(KeyboardOutputError(error));
                    }
                }
            }
        }

        // Retry special navigation-key releases as well. These are used for
        // transpose markers and must not be left logically held on errors.
        let special_keys: Vec<OutputKey> = self.held_special_keys.iter().copied().collect();
        for key in special_keys {
            match self.emitter.emit(key, KeyDirection::Release) {
                Ok(()) => {
                    self.held_special_keys.remove(&key);
                }
                Err(error) => {
                    first_error.get_or_insert(KeyboardOutputError(error));
                }
            }
        }

        match first_error {
            Some(error) => Err(error),
            None => Ok(()),
        }
    }

    fn acquire_modifier(&mut self, modifier: Modifier) -> Result<(), KeyboardOutputError> {
        let index = modifier.index();
        let state = self.modifiers[index];
        if !state.is_down {
            self.emitter
                .emit(modifier.key(), KeyDirection::Press)
                .map_err(KeyboardOutputError)?;
            self.modifiers[index].is_down = true;
        }
        self.modifiers[index].users += 1;
        Ok(())
    }

    fn release_modifier(&mut self, modifier: Modifier) -> Result<(), KeyboardOutputError> {
        let index = modifier.index();
        if self.modifiers[index].users == 0 {
            return Ok(());
        }
        self.modifiers[index].users -= 1;
        if self.modifiers[index].users == 0 && self.modifiers[index].is_down {
            self.emitter
                .emit(modifier.key(), KeyDirection::Release)
                .map_err(KeyboardOutputError)?;
            self.modifiers[index].is_down = false;
        }
        Ok(())
    }

    fn release_physical_key(&mut self, key: char) -> Result<(), KeyboardOutputError> {
        let Some(held) = self.held.get(&key).cloned() else {
            return Ok(());
        };
        if held.press_count > 1 {
            if let Some(current) = self.held.get_mut(&key) {
                current.press_count -= 1;
            }
            return Ok(());
        }

        self.emitter
            .emit(OutputKey::Character(key), KeyDirection::Release)
            .map_err(KeyboardOutputError)?;
        self.held.remove(&key);

        let mut first_error = None;
        for modifier in held.modifiers.into_iter().rev() {
            if let Err(error) = self.release_modifier(modifier) {
                first_error.get_or_insert(error);
            }
        }
        match first_error {
            Some(error) => Err(error),
            None => Ok(()),
        }
    }

    fn rollback_modifiers(&mut self, modifiers: &[Modifier]) {
        for modifier in modifiers.iter().copied().rev() {
            let _ = self.release_modifier(modifier);
        }
    }

    fn rollback_press_refs(&mut self, keys: &[char]) {
        for key in keys.iter().copied().rev() {
            let should_release = match self.held.get_mut(&key) {
                Some(held) if held.press_count > 1 => {
                    held.press_count -= 1;
                    false
                }
                Some(_) => true,
                None => false,
            };
            if should_release {
                let _ = self.release_physical_key(key);
            }
        }
    }
}

impl<E: KeyEmitter> Drop for KeyboardOutput<E> {
    fn drop(&mut self) {
        let _ = self.release_all();
    }
}

pub type NativeKeyboardOutput = KeyboardOutput<EnigoEmitter>;

impl NativeKeyboardOutput {
    pub fn connect() -> Result<Self, KeyboardOutputError> {
        EnigoEmitter::new()
            .map(Self::new)
            .map_err(KeyboardOutputError)
    }
}

#[cfg(test)]
mod tests {
    use super::{KeyDirection, KeyEmitter, KeyboardOutput, OutputKey};

    #[derive(Default)]
    struct FakeEmitter {
        events: Vec<(OutputKey, KeyDirection)>,
        attempts: usize,
        fail_on_attempt: Option<usize>,
    }

    impl KeyEmitter for FakeEmitter {
        fn emit(&mut self, key: OutputKey, direction: KeyDirection) -> Result<(), String> {
            self.attempts += 1;
            if self.fail_on_attempt == Some(self.attempts) {
                return Err("simulated input failure".to_owned());
            }
            self.events.push((key, direction));
            Ok(())
        }
    }

    #[test]
    fn shared_shift_and_ctrl_are_held_until_every_dependent_key_is_released() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());

        output.press_chord("Q!", true).unwrap();
        output.release_chord("Q").unwrap();

        let emitter = output.emitter();
        assert_eq!(
            emitter.events,
            vec![
                (OutputKey::Control, KeyDirection::Press),
                (OutputKey::Shift, KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('1'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );

        output.release_chord("1").unwrap();
        let events = &output.emitter().events;
        assert_eq!(
            &events[5..],
            &[
                (OutputKey::Character('1'), KeyDirection::Release),
                (OutputKey::Shift, KeyDirection::Release),
                (OutputKey::Control, KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_key_count(), 0);
    }

    #[test]
    fn key_up_uses_press_time_modifiers_even_when_release_symbol_is_unshifted() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());

        output.press_chord("!", false).unwrap();
        output.release_chord("1").unwrap();

        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Shift, KeyDirection::Press),
                (OutputKey::Character('1'), KeyDirection::Press),
                (OutputKey::Character('1'), KeyDirection::Release),
                (OutputKey::Shift, KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn overlapping_same_key_instances_release_only_after_the_last_note_ends() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());
        output.press_chord("qq", false).unwrap();
        output.press_chord("q", false).unwrap();
        assert_eq!(
            output.emitter().events,
            vec![(OutputKey::Character('q'), KeyDirection::Press)]
        );
        output.release_chord("q").unwrap();
        assert_eq!(output.held_key_count(), 1);
        assert_eq!(output.emitter().events.len(), 1);

        output.release_chord("q").unwrap();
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
    fn overlapping_shifted_key_keeps_ctrl_and_shift_until_the_final_release() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());
        output.press_chord("Q", true).unwrap();
        output.press_chord("Q", true).unwrap();

        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Control, KeyDirection::Press),
                (OutputKey::Shift, KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Press),
            ]
        );

        output.release_chord("Q").unwrap();
        assert_eq!(output.held_key_count(), 1);
        assert_eq!(output.emitter().events.len(), 3);

        output.release_chord("Q").unwrap();
        assert_eq!(output.held_key_count(), 0);
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Control, KeyDirection::Press),
                (OutputKey::Shift, KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
                (OutputKey::Shift, KeyDirection::Release),
                (OutputKey::Control, KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn overlapping_same_key_with_different_modifiers_is_rejected_safely() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());
        output.press_chord("q", false).unwrap();
        assert!(output.press_chord("q", true).is_err());
        assert_eq!(output.held_key_count(), 1);
        output.release_chord("q").unwrap();
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn failed_chord_rolls_back_duplicate_key_reference_without_releasing_original_note() {
        let emitter = FakeEmitter {
            fail_on_attempt: Some(2),
            ..FakeEmitter::default()
        };
        let mut output = KeyboardOutput::new(emitter);
        output.press_chord("q", false).unwrap();

        assert!(output.press_chord("qw", false).is_err());
        assert_eq!(output.held_key_count(), 1);
        output.release_chord("q").unwrap();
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
    fn conflicting_shifted_variants_of_one_physical_key_are_rejected() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());
        assert!(output.press_chord("qQ", false).is_err());
        assert!(output.emitter().events.is_empty());
    }

    #[test]
    fn failed_key_press_rolls_back_modifier_state() {
        let mut emitter = FakeEmitter {
            fail_on_attempt: Some(3),
            ..FakeEmitter::default()
        };
        let mut output = KeyboardOutput::new(emitter);
        assert!(output.press_chord("Q", true).is_err());

        let emitter = output.emitter();
        assert_eq!(
            emitter.events,
            vec![
                (OutputKey::Control, KeyDirection::Press),
                (OutputKey::Shift, KeyDirection::Press),
                (OutputKey::Shift, KeyDirection::Release),
                (OutputKey::Control, KeyDirection::Release),
            ]
        );
        assert_eq!(output.held_key_count(), 0);
    }

    #[test]
    fn release_all_attempts_modifier_release_even_when_a_key_up_fails() {
        let mut emitter = FakeEmitter {
            // Shift-down, Q-down, then fail Q-up during release_all.
            fail_on_attempt: Some(3),
            ..FakeEmitter::default()
        };
        let mut output = KeyboardOutput::new(emitter);
        output.press_chord("Q", false).unwrap();

        assert!(output.release_all().is_err());
        assert_eq!(output.held_key_count(), 1);
        assert!(output.emitter().events.ends_with(&[
            (OutputKey::Shift, KeyDirection::Release),
        ]));
    }

    #[test]
    fn dropping_keyboard_output_releases_still_held_keys() {
        use std::sync::{Arc, Mutex};

        #[derive(Clone, Default)]
        struct SharedEmitter(Arc<Mutex<Vec<(OutputKey, KeyDirection)>>>);

        impl KeyEmitter for SharedEmitter {
            fn emit(&mut self, key: OutputKey, direction: KeyDirection) -> Result<(), String> {
                self.0.lock().unwrap().push((key, direction));
                Ok(())
            }
        }

        let emitter = SharedEmitter::default();
        let events = emitter.0.clone();
        let mut output = KeyboardOutput::new(emitter);
        output.press_chord("q", false).unwrap();
        drop(output);

        assert_eq!(
            *events.lock().unwrap(),
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn failed_key_up_is_retried_when_keyboard_output_is_dropped() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        use std::sync::{Arc, Mutex};

        #[derive(Clone, Default)]
        struct RetryEmitter {
            attempts: Arc<AtomicUsize>,
            events: Arc<Mutex<Vec<(OutputKey, KeyDirection)>>>,
        }

        impl KeyEmitter for RetryEmitter {
            fn emit(&mut self, key: OutputKey, direction: KeyDirection) -> Result<(), String> {
                let attempt = self.attempts.fetch_add(1, Ordering::SeqCst) + 1;
                if attempt == 2 && direction == KeyDirection::Release {
                    return Err("temporary key-up failure".to_owned());
                }
                self.events.lock().unwrap().push((key, direction));
                Ok(())
            }
        }

        let emitter = RetryEmitter::default();
        let attempts = emitter.attempts.clone();
        let events = emitter.events.clone();
        let mut output = KeyboardOutput::new(emitter);
        output.press_chord("q", false).unwrap();

        assert!(output.release_all().is_err());
        assert_eq!(output.held_key_count(), 1);

        drop(output);

        assert_eq!(attempts.load(Ordering::SeqCst), 3);
        assert_eq!(
            *events.lock().unwrap(),
            vec![
                (OutputKey::Character('q'), KeyDirection::Press),
                (OutputKey::Character('q'), KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn arrow_tap_emits_a_short_press_and_release_pair() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());
        output.tap_key(OutputKey::ArrowUp).unwrap();
        output.tap_key(OutputKey::ArrowDown).unwrap();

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
    }

    #[test]
    fn release_all_retries_a_failed_transpose_arrow_key_up() {
        let emitter = FakeEmitter {
            // Arrow-down, then fail its first key-up.
            fail_on_attempt: Some(2),
            ..FakeEmitter::default()
        };
        let mut output = KeyboardOutput::new(emitter);

        assert!(output.tap_key(OutputKey::ArrowDown).is_err());
        assert_eq!(output.held_special_key_count(), 1);
        output.release_all().unwrap();

        assert_eq!(output.held_special_key_count(), 0);
        assert_eq!(
            output.emitter().events,
            vec![
                (OutputKey::ArrowDown, KeyDirection::Press),
                (OutputKey::ArrowDown, KeyDirection::Release),
            ]
        );
    }

    #[test]
    fn release_all_clears_a_chord_and_all_modifiers() {
        let mut output = KeyboardOutput::new(FakeEmitter::default());
        output.press_chord("qwe", true).unwrap();
        output.release_all().unwrap();

        let emitter = output.emitter();
        assert_eq!(output.held_key_count(), 0);
        assert!(emitter.events.ends_with(&[
            (OutputKey::Character('e'), KeyDirection::Release),
            (OutputKey::Character('q'), KeyDirection::Release),
            (OutputKey::Character('w'), KeyDirection::Release),
            (OutputKey::Control, KeyDirection::Release),
        ]));
    }
}

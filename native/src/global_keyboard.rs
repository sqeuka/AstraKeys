//! Opt-in global keyboard input for the native Trainer.
//!
//! The listener observes events without suppressing them. Printable keyboard
//! keys are forwarded while capture is enabled; the Trainer applies its own
//! stricter Virtual Piano note filter and the Player handles configured pedals.

use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Instant;

use rdev::{listen, Event, EventType, Key};

use crate::settings::is_valid_pedal_key;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GlobalKeyboardAction {
    Press,
    Release,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct GlobalKeyboardInput {
    pub key: char,
    pub action: GlobalKeyboardAction,
    pub ctrl: bool,
    pub shift: bool,
    pub alt: bool,
    /// Seconds since this Trainer session started.
    pub timestamp: f64,
}

#[derive(Debug, Clone, PartialEq)]
pub enum GlobalKeyboardMessage {
    Input(GlobalKeyboardInput),
    Unavailable(String),
}

#[derive(Debug, Clone, Copy)]
struct HeldKey {
    character: char,
    modifiers: ModifierState,
    forwarded: bool,
}

#[derive(Debug, Clone, Copy, Default)]
struct ModifierState {
    ctrl: bool,
    shift: bool,
    alt: bool,
}

#[derive(Debug, Default)]
pub struct GlobalKeyboardNormalizer {
    modifiers: ModifierState,
    pressed_modifiers: HashSet<Key>,
    held: HashMap<Key, HeldKey>,
    /// Keys first pressed while capture was off are ignored until their real
    /// key-up, so enabling capture mid-hold cannot mistake OS repeat for input.
    ignored_until_release: HashSet<Key>,
}

impl GlobalKeyboardNormalizer {
    /// Normalize one OS event and pair every emitted key-down with its key-up.
    pub fn handle_event(
        &mut self,
        event: Event,
        timestamp: f64,
        enabled: bool,
    ) -> Option<GlobalKeyboardInput> {
        if !timestamp.is_finite() || timestamp < 0.0 {
            return None;
        }

        match event.event_type {
            EventType::KeyPress(key) => {
                if self.update_modifier(key, true) {
                    return None;
                }
                if self.ignored_until_release.contains(&key) {
                    // This key was already down when capture was disabled (or
                    // became enabled). Ignore repeats until its physical key-up.
                    return None;
                }
                if self.held.contains_key(&key) {
                    // Ignore key-repeat events until the physical key is released.
                    return None;
                }
                if !enabled {
                    // Do not retain note/modifier metadata while capture is off.
                    // Keep only a physical-key barrier to prevent a held key's
                    // auto-repeat from becoming a false new note after enabling.
                    self.ignored_until_release.insert(key);
                    return None;
                }

                // Prefer the character resolved by the active layout when it is
                // a supported piano symbol. Fall back to the physical QWERTY
                // position for layouts that report a non-ASCII character.
                let character = event
                    .name
                    .as_deref()
                    .and_then(single_supported_character)
                    .or_else(|| physical_key_character(key, self.modifiers.shift))?;
                let held = HeldKey {
                    character,
                    modifiers: self.modifiers,
                    forwarded: enabled,
                };
                self.held.insert(key, held);

                enabled.then_some(GlobalKeyboardInput {
                    key: held.character,
                    action: GlobalKeyboardAction::Press,
                    ctrl: held.modifiers.ctrl,
                    shift: held.modifiers.shift,
                    alt: held.modifiers.alt,
                    timestamp,
                })
            }
            EventType::KeyRelease(key) => {
                if self.update_modifier(key, false) {
                    return None;
                }
                if self.ignored_until_release.remove(&key) {
                    return None;
                }
                let held = self.held.remove(&key)?;
                if !held.forwarded || !enabled {
                    return None;
                }

                Some(GlobalKeyboardInput {
                    key: held.character,
                    action: GlobalKeyboardAction::Release,
                    ctrl: held.modifiers.ctrl,
                    shift: held.modifiers.shift,
                    alt: held.modifiers.alt,
                    timestamp,
                })
            }
            _ => None,
        }
    }

    fn update_modifier(&mut self, key: Key, pressed: bool) -> bool {
        let is_modifier = matches!(
            key,
            Key::ControlLeft
                | Key::ControlRight
                | Key::ShiftLeft
                | Key::ShiftRight
                | Key::Alt
                | Key::AltGr
        );
        if !is_modifier {
            return false;
        }

        if pressed {
            self.pressed_modifiers.insert(key);
        } else {
            self.pressed_modifiers.remove(&key);
        }

        self.modifiers.ctrl = self.pressed_modifiers.contains(&Key::ControlLeft)
            || self.pressed_modifiers.contains(&Key::ControlRight);
        self.modifiers.shift = self.pressed_modifiers.contains(&Key::ShiftLeft)
            || self.pressed_modifiers.contains(&Key::ShiftRight);
        self.modifiers.alt = self.pressed_modifiers.contains(&Key::Alt)
            || self.pressed_modifiers.contains(&Key::AltGr);
        true
    }
}

fn single_supported_character(name: &str) -> Option<char> {
    let mut chars = name.chars();
    let character = chars.next()?;
    if chars.next().is_some() || !is_valid_pedal_key(character) {
        return None;
    }
    Some(character)
}

fn shifted_character(base: char) -> char {
    match base {
        'a'..='z' => base.to_ascii_uppercase(),
        '1' => '!',
        '2' => '@',
        '3' => '#',
        '4' => '$',
        '5' => '%',
        '6' => '^',
        '7' => '&',
        '8' => '*',
        '9' => '(',
        '0' => ')',
        '-' => '_',
        '=' => '+',
        '[' => '{',
        ']' => '}',
        '\\' => '|',
        ';' => ':',
        '\'' => '"',
        ',' => '<',
        '.' => '>',
        '/' => '?',
        '`' => '~',
        other => other,
    }
}

fn physical_key_character(key: Key, shift: bool) -> Option<char> {
    let base = match key {
        Key::Num1 => '1',
        Key::Num2 => '2',
        Key::Num3 => '3',
        Key::Num4 => '4',
        Key::Num5 => '5',
        Key::Num6 => '6',
        Key::Num7 => '7',
        Key::Num8 => '8',
        Key::Num9 => '9',
        Key::Num0 => '0',
        Key::KeyQ => 'q',
        Key::KeyW => 'w',
        Key::KeyE => 'e',
        Key::KeyR => 'r',
        Key::KeyT => 't',
        Key::KeyY => 'y',
        Key::KeyU => 'u',
        Key::KeyI => 'i',
        Key::KeyO => 'o',
        Key::KeyP => 'p',
        Key::KeyA => 'a',
        Key::KeyS => 's',
        Key::KeyD => 'd',
        Key::KeyF => 'f',
        Key::KeyG => 'g',
        Key::KeyH => 'h',
        Key::KeyJ => 'j',
        Key::KeyK => 'k',
        Key::KeyL => 'l',
        Key::KeyZ => 'z',
        Key::KeyX => 'x',
        Key::KeyC => 'c',
        Key::KeyV => 'v',
        Key::KeyB => 'b',
        Key::KeyN => 'n',
        Key::KeyM => 'm',
        Key::BackQuote => '`',
        Key::Minus => '-',
        Key::Equal => '=',
        Key::LeftBracket => '[',
        Key::RightBracket => ']',
        Key::BackSlash | Key::IntlBackslash => '\\',
        Key::SemiColon => ';',
        Key::Quote => '\'',
        Key::Comma => ',',
        Key::Dot => '.',
        Key::Slash => '/',
        _ => return None,
    };
    let character = if shift {
        shifted_character(base)
    } else {
        base
    };
    is_valid_pedal_key(character).then_some(character)
}

/// Start the platform hook on a detached thread.
///
/// rdev's listen API is blocking and has no stop handle. Once started, the hook
/// remains installed until the process exits, but this callback forwards notes
/// only while the UI's explicit enable flag is true.
pub fn start_global_keyboard_listener(
    sender: Sender<GlobalKeyboardMessage>,
    enabled: Arc<AtomicBool>,
    session_epoch: Arc<Mutex<Instant>>,
) -> std::io::Result<()> {
    thread::Builder::new()
        .name("astrakeys-global-keyboard".to_owned())
        .spawn(move || {
            let error_sender = sender.clone();
            let mut normalizer = GlobalKeyboardNormalizer::default();
            let result = listen(move |event| {
                let timestamp = session_epoch
                    .lock()
                    .map(|epoch| Instant::now().duration_since(*epoch).as_secs_f64())
                    .unwrap_or(0.0);
                let is_enabled = enabled.load(Ordering::Acquire);
                if let Some(input) = normalizer.handle_event(event, timestamp, is_enabled) {
                    let _ = sender.send(GlobalKeyboardMessage::Input(input));
                }
            });
            if let Err(error) = result {
                let _ = error_sender.send(GlobalKeyboardMessage::Unavailable(format!("{error:?}")));
            }
        })?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::SystemTime;

    fn event(name: Option<&str>, event_type: EventType) -> Event {
        Event {
            time: SystemTime::now(),
            name: name.map(str::to_owned),
            event_type,
        }
    }

    #[test]
    fn pairs_key_release_with_the_original_character_and_modifiers() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        assert_eq!(
            normalizer.handle_event(
                event(None, EventType::KeyPress(Key::ShiftLeft)),
                0.01,
                true,
            ),
            None
        );
        let pressed = normalizer
            .handle_event(
                event(Some("Q"), EventType::KeyPress(Key::KeyQ)),
                0.02,
                true,
            )
            .unwrap();
        assert_eq!(pressed.key, 'Q');
        assert_eq!(pressed.action, GlobalKeyboardAction::Press);
        assert!(pressed.shift);

        normalizer.handle_event(
            event(None, EventType::KeyRelease(Key::ShiftLeft)),
            0.03,
            true,
        );
        let released = normalizer
            .handle_event(
                event(None, EventType::KeyRelease(Key::KeyQ)),
                0.04,
                true,
            )
            .unwrap();
        assert_eq!(released.key, 'Q');
        assert_eq!(released.action, GlobalKeyboardAction::Release);
        assert!(released.shift);
    }

    #[test]
    fn physical_qwerty_fallback_handles_non_ascii_active_layout_names() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        let input = normalizer
            .handle_event(
                event(Some("й"), EventType::KeyPress(Key::KeyQ)),
                0.01,
                true,
            )
            .unwrap();
        assert_eq!(input.key, 'q');
    }

    #[test]
    fn default_pedal_symbols_are_forwarded_as_global_keyboard_events() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        for (character, key) in [
            ('-', Key::Minus),
            ('=', Key::Equal),
            ('[', Key::LeftBracket),
            (']', Key::RightBracket),
        ] {
            let press = normalizer
                .handle_event(
                    event(Some(&character.to_string()), EventType::KeyPress(key)),
                    0.01,
                    true,
                )
                .expect("pedal key-down should be forwarded");
            assert_eq!(press.key, character);
            assert_eq!(press.action, GlobalKeyboardAction::Press);

            let release = normalizer
                .handle_event(
                    event(None, EventType::KeyRelease(key)),
                    0.02,
                    true,
                )
                .expect("pedal key-up should be forwarded");
            assert_eq!(release.key, character);
            assert_eq!(release.action, GlobalKeyboardAction::Release);
        }
    }

    #[test]
    fn shifted_physical_digits_are_normalized() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        normalizer.handle_event(
            event(None, EventType::KeyPress(Key::ShiftLeft)),
            0.0,
            true,
        );
        let input = normalizer
            .handle_event(
                event(Some("й"), EventType::KeyPress(Key::Num2)),
                0.01,
                true,
            )
            .unwrap();
        assert_eq!(input.key, '@');
        assert!(input.shift);
    }

    #[test]
    fn duplicate_key_downs_are_ignored_until_release() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        assert!(normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.0,
                true,
            )
            .is_some());
        assert!(normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.01,
                true,
            )
            .is_none());
        assert!(normalizer
            .handle_event(
                event(None, EventType::KeyRelease(Key::KeyQ)),
                0.02,
                true,
            )
            .is_some());
    }

    #[test]
    fn disabled_key_down_is_not_retained_and_cannot_create_an_orphan_release() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        assert!(normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.0,
                false,
            )
            .is_none());
        assert!(normalizer.held.is_empty());

        assert!(normalizer
            .handle_event(
                event(None, EventType::KeyRelease(Key::KeyQ)),
                0.01,
                true,
            )
            .is_none());
        assert!(normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.02,
                true,
            )
            .is_some());
    }

    #[test]
    fn enabling_capture_mid_hold_ignores_repeats_until_physical_release() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        assert!(normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.0,
                false,
            )
            .is_none());

        // The key is still physically held; this is an OS repeat after the
        // user enables global capture, not a fresh piano-key press.
        assert!(normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.01,
                true,
            )
            .is_none());

        assert!(normalizer
            .handle_event(
                event(None, EventType::KeyRelease(Key::KeyQ)),
                0.02,
                true,
            )
            .is_none());

        // The next genuine press is forwarded normally.
        assert!(normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.03,
                true,
            )
            .is_some());
    }

    #[test]
    fn releasing_one_shift_side_keeps_the_other_side_active() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        normalizer.handle_event(event(None, EventType::KeyPress(Key::ShiftLeft)), 0.0, true);
        normalizer.handle_event(event(None, EventType::KeyPress(Key::ShiftRight)), 0.01, true);
        normalizer.handle_event(event(None, EventType::KeyRelease(Key::ShiftLeft)), 0.02, true);

        let input = normalizer
            .handle_event(
                event(Some("Q"), EventType::KeyPress(Key::KeyQ)),
                0.03,
                true,
            )
            .unwrap();
        assert_eq!(input.key, 'Q');
        assert!(input.shift);
    }

    #[test]
    fn releasing_one_ctrl_side_keeps_ctrl_active_until_both_sides_are_released() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        normalizer.handle_event(event(None, EventType::KeyPress(Key::ControlLeft)), 0.0, true);
        normalizer.handle_event(event(None, EventType::KeyPress(Key::ControlRight)), 0.01, true);
        normalizer.handle_event(event(None, EventType::KeyRelease(Key::ControlLeft)), 0.02, true);

        let input = normalizer
            .handle_event(
                event(Some("q"), EventType::KeyPress(Key::KeyQ)),
                0.03,
                true,
            )
            .unwrap();
        assert!(input.ctrl);
    }

    #[test]
    fn non_piano_keys_and_non_ascii_names_are_not_falsely_forwarded() {
        let mut normalizer = GlobalKeyboardNormalizer::default();
        assert!(normalizer
            .handle_event(
                event(Some("F1"), EventType::KeyPress(Key::F1)),
                0.0,
                true,
            )
            .is_none());
        assert!(normalizer
            .handle_event(
                event(None, EventType::KeyPress(Key::CapsLock)),
                0.01,
                true,
            )
            .is_none());
    }
}

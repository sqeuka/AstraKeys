use astrakeys_core::KeyPress;
use std::fmt;

#[cfg(windows)]
mod windows_input;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum KeyboardError {
    UnsupportedPlatform,
    InvalidCharacter,
    UnmappedCharacter,
    UnsupportedLayoutModifiers(u8),
    DuplicateKeyDown,
    InputInjectionFailed { expected: u32, sent: u32 },
}

impl fmt::Display for KeyboardError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::UnsupportedPlatform => {
                formatter.write_str("native keyboard output is not implemented for this platform")
            }
            Self::InvalidCharacter => {
                formatter.write_str("keyboard output expects one UTF-16 character")
            }
            Self::UnmappedCharacter => {
                formatter.write_str("the active Windows keyboard layout cannot map this character")
            }
            Self::UnsupportedLayoutModifiers(modifiers) => write!(
                formatter,
                "the active keyboard layout requires unsupported modifier flags: {modifiers:#04x}"
            ),
            Self::DuplicateKeyDown => {
                formatter.write_str("the requested key is already held by the native backend")
            }
            Self::InputInjectionFailed { expected, sent } => write!(
                formatter,
                "Windows accepted only {sent} of {expected} synthetic keyboard events"
            ),
        }
    }
}

impl std::error::Error for KeyboardError {}

#[cfg(windows)]
pub struct KeyboardOutput {
    inner: windows_input::WindowsKeyboardOutput,
}

#[cfg(windows)]
impl KeyboardOutput {
    pub fn new() -> Self {
        Self {
            inner: windows_input::WindowsKeyboardOutput::new(),
        }
    }

    pub fn is_supported(&self) -> bool {
        true
    }

    pub fn backend_name(&self) -> &'static str {
        "Windows SendInput (active keyboard layout)"
    }

    pub fn key_down(&self, note: KeyPress) -> Result<(), KeyboardError> {
        self.inner.key_down(note)
    }

    pub fn key_up(&self, key: char) -> Result<(), KeyboardError> {
        self.inner.key_up(key)
    }

    pub fn release_all(&self) -> Result<(), KeyboardError> {
        self.inner.release_all()
    }
}

#[cfg(windows)]
impl Default for KeyboardOutput {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(not(windows))]
pub struct KeyboardOutput;

#[cfg(not(windows))]
impl KeyboardOutput {
    pub fn new() -> Self {
        Self
    }

    pub fn is_supported(&self) -> bool {
        false
    }

    pub fn backend_name(&self) -> &'static str {
        "Unavailable on this platform"
    }

    pub fn key_down(&self, _note: KeyPress) -> Result<(), KeyboardError> {
        Err(KeyboardError::UnsupportedPlatform)
    }

    pub fn key_up(&self, _key: char) -> Result<(), KeyboardError> {
        Err(KeyboardError::UnsupportedPlatform)
    }

    pub fn release_all(&self) -> Result<(), KeyboardError> {
        Ok(())
    }
}

#[cfg(not(windows))]
impl Default for KeyboardOutput {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::{KeyboardError, KeyboardOutput};

    #[test]
    fn native_backend_capability_matches_the_target_platform() {
        let backend = KeyboardOutput::new();

        #[cfg(windows)]
        assert!(backend.is_supported());

        #[cfg(not(windows))]
        {
            assert!(!backend.is_supported());
            assert_eq!(
                backend.key_down(astrakeys_core::KeyPress {
                    key: 'a',
                    shift: false,
                    ctrl: false,
                }),
                Err(KeyboardError::UnsupportedPlatform)
            );
            assert_eq!(
                backend.key_up('a'),
                Err(KeyboardError::UnsupportedPlatform)
            );
            assert!(backend.release_all().is_ok());
        }
    }
}

use super::KeyboardError;
use astrakeys_core::KeyPress;
use std::collections::BTreeMap;
use std::ffi::c_void;
use std::mem::size_of;
use std::sync::{Mutex, MutexGuard};

const INPUT_KEYBOARD: u32 = 1;
const KEYEVENTF_KEYUP: u32 = 0x0002;

const VK_SHIFT: u16 = 0x10;
const VK_CONTROL: u16 = 0x11;
const VK_MENU: u16 = 0x12;

#[repr(C)]
#[derive(Clone, Copy)]
struct MouseInput {
    dx: i32,
    dy: i32,
    mouse_data: u32,
    flags: u32,
    time: u32,
    extra_info: usize,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct KeyboardInput {
    virtual_key: u16,
    scan_code: u16,
    flags: u32,
    time: u32,
    extra_info: usize,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct HardwareInput {
    message: u32,
    parameter_low: u16,
    parameter_high: u16,
}

#[repr(C)]
#[derive(Clone, Copy)]
union InputPayload {
    mouse: MouseInput,
    keyboard: KeyboardInput,
    hardware: HardwareInput,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Input {
    input_type: u32,
    payload: InputPayload,
}

#[link(name = "user32")]
extern "system" {
    fn SendInput(input_count: u32, inputs: *const Input, input_size: i32) -> u32;
    fn VkKeyScanExW(character: u16, keyboard_layout: *mut c_void) -> i16;
    fn GetForegroundWindow() -> *mut c_void;
    fn GetWindowThreadProcessId(window: *mut c_void, process_id: *mut u32) -> u32;
    fn GetKeyboardLayout(thread_id: u32) -> *mut c_void;
}

#[derive(Clone, Copy, Debug)]
struct ResolvedKey {
    virtual_key: u16,
    shift: bool,
    ctrl: bool,
    alt: bool,
}

pub(super) struct WindowsKeyboardOutput {
    pressed: Mutex<BTreeMap<char, u16>>,
}

impl WindowsKeyboardOutput {
    pub(super) fn new() -> Self {
        Self {
            pressed: Mutex::new(BTreeMap::new()),
        }
    }

    fn pressed_lock(&self) -> MutexGuard<'_, BTreeMap<char, u16>> {
        self.pressed
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    pub(super) fn key_down(&self, note: KeyPress) -> Result<(), KeyboardError> {
        let mut pressed = self.pressed_lock();
        if pressed.contains_key(&note.key) {
            return Ok(());
        }

        let resolved = resolve_key(note.key)?;
        let wants_shift = note.shift || resolved.shift;
        let wants_ctrl = note.ctrl || resolved.ctrl;

        let mut inputs = Vec::with_capacity(8);
        if wants_ctrl {
            inputs.push(keyboard_input(VK_CONTROL, false));
        }
        if resolved.alt {
            inputs.push(keyboard_input(VK_MENU, false));
        }
        if wants_shift {
            inputs.push(keyboard_input(VK_SHIFT, false));
        }

        inputs.push(keyboard_input(resolved.virtual_key, false));

        if wants_shift {
            inputs.push(keyboard_input(VK_SHIFT, true));
        }
        if resolved.alt {
            inputs.push(keyboard_input(VK_MENU, true));
        }
        if wants_ctrl {
            inputs.push(keyboard_input(VK_CONTROL, true));
        }

        if let Err(error) = send_inputs(&inputs) {
            // Recover from a partial SendInput batch so a modifier cannot remain
            // logically down after Windows accepted only part of the batch.
            let cleanup = [
                keyboard_input(resolved.virtual_key, true),
                keyboard_input(VK_SHIFT, true),
                keyboard_input(VK_MENU, true),
                keyboard_input(VK_CONTROL, true),
            ];
            let _ = send_inputs(&cleanup);
            return Err(error);
        }

        pressed.insert(note.key, resolved.virtual_key);
        Ok(())
    }

    pub(super) fn key_up(&self, key: char) -> Result<(), KeyboardError> {
        let mut pressed = self.pressed_lock();
        let Some(virtual_key) = pressed.get(&key).copied() else {
            return Ok(());
        };

        send_inputs(&[keyboard_input(virtual_key, true)])?;
        pressed.remove(&key);
        Ok(())
    }

    pub(super) fn release_all(&self) -> Result<(), KeyboardError> {
        let mut pressed = self.pressed_lock();
        if pressed.is_empty() {
            return Ok(());
        }

        let mut inputs = Vec::with_capacity(pressed.len());
        for virtual_key in pressed.values().copied() {
            inputs.push(keyboard_input(virtual_key, true));
        }

        let result = send_inputs(&inputs);
        if result.is_ok() {
            pressed.clear();
        }
        result
    }
}

impl Drop for WindowsKeyboardOutput {
    fn drop(&mut self) {
        let _ = self.release_all();
    }
}

fn resolve_key(character: char) -> Result<ResolvedKey, KeyboardError> {
    if character as u32 > u16::MAX as u32 {
        return Err(KeyboardError::InvalidCharacter);
    }

    // Resolve against the foreground application's active layout. This keeps
    // punctuation and QWERTZ/AZERTY letter keys consistent with Windows input.
    let layout = unsafe {
        let foreground = GetForegroundWindow();
        let thread_id = if foreground.is_null() {
            0
        } else {
            GetWindowThreadProcessId(foreground, std::ptr::null_mut())
        };
        GetKeyboardLayout(thread_id)
    };

    let mapped = unsafe { VkKeyScanExW(character as u16, layout) };
    if mapped == -1 {
        return Err(KeyboardError::UnmappedCharacter);
    }

    let encoded = mapped as u16;
    let virtual_key = encoded & 0x00ff;
    let required_modifiers = (encoded >> 8) as u8;
    if required_modifiers & !0x07 != 0 {
        return Err(KeyboardError::UnsupportedLayoutModifiers(
            required_modifiers,
        ));
    }

    Ok(ResolvedKey {
        virtual_key,
        shift: required_modifiers & 0x01 != 0,
        ctrl: required_modifiers & 0x02 != 0,
        alt: required_modifiers & 0x04 != 0,
    })
}

fn keyboard_input(virtual_key: u16, key_up: bool) -> Input {
    Input {
        input_type: INPUT_KEYBOARD,
        payload: InputPayload {
            keyboard: KeyboardInput {
                virtual_key,
                scan_code: 0,
                flags: if key_up { KEYEVENTF_KEYUP } else { 0 },
                time: 0,
                extra_info: 0,
            },
        },
    }
}

fn send_inputs(inputs: &[Input]) -> Result<(), KeyboardError> {
    if inputs.is_empty() {
        return Ok(());
    }

    let expected = inputs.len() as u32;
    let sent = unsafe {
        SendInput(
            expected,
            inputs.as_ptr(),
            size_of::<Input>() as i32,
        )
    };
    if sent == expected {
        Ok(())
    } else {
        Err(KeyboardError::InputInjectionFailed { expected, sent })
    }
}

#[cfg(test)]
mod tests {
    use super::{keyboard_input, Input, INPUT_KEYBOARD, KEYEVENTF_KEYUP};
    use std::mem::size_of;

    #[test]
    fn input_structure_matches_the_windows_sdk_abi() {
        #[cfg(target_pointer_width = "64")]
        assert_eq!(size_of::<Input>(), 40);

        #[cfg(target_pointer_width = "32")]
        assert_eq!(size_of::<Input>(), 28);
    }

    #[test]
    fn keyboard_input_builds_down_and_up_events() {
        let down = keyboard_input(0x41, false);
        let up = keyboard_input(0x41, true);

        assert_eq!(down.input_type, INPUT_KEYBOARD);
        assert_eq!(up.input_type, INPUT_KEYBOARD);
        unsafe {
            assert_eq!(down.payload.keyboard.virtual_key, 0x41);
            assert_eq!(down.payload.keyboard.flags, 0);
            assert_eq!(up.payload.keyboard.virtual_key, 0x41);
            assert_eq!(up.payload.keyboard.flags, KEYEVENTF_KEYUP);
        }
    }
}

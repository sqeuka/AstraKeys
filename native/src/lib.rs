//! Native AstraKeys domain core.
//!
//! The Rust core is introduced incrementally. Public behavior is ported against
//! the existing Python implementation's regression cases before UI migration.

pub mod notation;
pub mod playback;
pub mod playlist;
pub mod trainer;
pub mod audio_output;
pub mod keyboard_output;
pub mod global_keyboard;
pub mod midi_export;
pub mod midi_import;
pub mod midi_converter_settings;
pub mod settings;
pub mod trainer_settings;

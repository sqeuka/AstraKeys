//! Persistent MIDI converter preferences for the isolated native preview.
//!
//! The native converter imports the production sidecar once, then stores
//! changes only under AstraKeys-Native-Preview. Legacy defaults mirror the
//! Python converter dialog (including sustain enabled in the UI).

use serde_json::{json, Map, Value};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};

use crate::midi_import::{
    MidiConversionOptions, MidiImportError, MidiImportOptions, MidiRangeMode, MidiTimingMode,
};

static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);
const MAX_TEMP_ATTEMPTS: usize = 32;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct MidiConverterSettings {
    pub import_options: MidiImportOptions,
    pub conversion_options: MidiConversionOptions,
}

impl Default for MidiConverterSettings {
    fn default() -> Self {
        Self {
            import_options: MidiImportOptions {
                include_drums: false,
                // The Python converter dialog defaults sustain to enabled,
                // even though the lower-level conversion API defaults false.
                respect_sustain: true,
            },
            conversion_options: MidiConversionOptions::default(),
        }
    }
}

fn object_value<'a>(object: &'a Map<String, Value>, key: &str) -> Option<&'a Value> {
    object.get(key)
}

fn number_f64(object: &Map<String, Value>, key: &str, fallback: f64) -> f64 {
    object_value(object, key)
        .and_then(Value::as_f64)
        .filter(|value| value.is_finite())
        .unwrap_or(fallback)
}

fn number_u64(object: &Map<String, Value>, key: &str, fallback: u64) -> u64 {
    object_value(object, key)
        .and_then(Value::as_u64)
        .unwrap_or(fallback)
}

fn boolean(object: &Map<String, Value>, key: &str, fallback: bool) -> bool {
    object_value(object, key)
        .and_then(Value::as_bool)
        .unwrap_or(fallback)
}

fn string<'a>(object: &'a Map<String, Value>, key: &str, fallback: &'a str) -> &'a str {
    object_value(object, key)
        .and_then(Value::as_str)
        .unwrap_or(fallback)
}

fn bounded_f64(value: f64, fallback: f64, min: f64, max: f64) -> f64 {
    if value.is_finite() && (min..=max).contains(&value) {
        value
    } else {
        fallback
    }
}

fn bounded_u8(value: u64, fallback: u8, min: u8, max: u8) -> u8 {
    u8::try_from(value)
        .ok()
        .filter(|value| (min..=max).contains(value))
        .unwrap_or(fallback)
}

fn bounded_u16(value: u64, fallback: u16, max: u16) -> u16 {
    u16::try_from(value)
        .ok()
        .filter(|value| *value <= max)
        .unwrap_or(fallback)
}

fn parse_settings(value: &Value) -> MidiConverterSettings {
    let defaults = MidiConverterSettings::default();
    let Some(object) = value.as_object() else {
        return defaults;
    };
    let default_conversion = defaults.conversion_options;

    let range_mode = match string(object, "range_mode", "ctrl") {
        "fold" => MidiRangeMode::Fold,
        "drop" => MidiRangeMode::Drop,
        _ => MidiRangeMode::Ctrl,
    };
    let timing_mode = match string(object, "timing_mode", "pedal_grid") {
        "exact" => MidiTimingMode::Exact,
        "grid" => MidiTimingMode::Grid,
        _ => MidiTimingMode::PedalGrid,
    };

    let conversion_options = MidiConversionOptions {
        bpm: bounded_f64(
            number_f64(object, "bpm", default_conversion.bpm),
            default_conversion.bpm,
            20.0,
            400.0,
        ),
        subdivisions: bounded_u8(
            number_u64(object, "div", u64::from(default_conversion.subdivisions)),
            default_conversion.subdivisions,
            1,
            16,
        ),
        chord_window_ms: bounded_f64(
            number_f64(object, "cw_ms", default_conversion.chord_window_ms),
            default_conversion.chord_window_ms,
            0.0,
            500.0,
        ),
        max_chord: bounded_u8(
            number_u64(object, "max_chord", u64::from(default_conversion.max_chord)),
            default_conversion.max_chord,
            0,
            10,
        ),
        range_mode,
        wrap: bounded_u16(
            number_u64(object, "wrap", u64::from(default_conversion.wrap)),
            default_conversion.wrap,
            500,
        ),
        rests: boolean(object, "rests", default_conversion.rests),
        timing_mode,
        min_velocity: bounded_u8(
            number_u64(object, "min_vel", u64::from(default_conversion.min_velocity)),
            default_conversion.min_velocity,
            0,
            127,
        ),
        min_duration_ms: bounded_f64(
            number_f64(object, "min_dur_ms", default_conversion.min_duration_ms),
            default_conversion.min_duration_ms,
            0.0,
            5000.0,
        ),
    };

    MidiConverterSettings {
        import_options: MidiImportOptions {
            include_drums: boolean(object, "include_drums", defaults.import_options.include_drums),
            respect_sustain: boolean(
                object,
                "respect_sustain",
                defaults.import_options.respect_sustain,
            ),
        },
        conversion_options,
    }
}

/// Read a converter sidecar. Missing, malformed or invalid fields fall back
/// independently to the legacy-compatible UI defaults.
pub fn load_midi_converter_settings(path: &Path) -> MidiConverterSettings {
    let Ok(bytes) = fs::read(path) else {
        return MidiConverterSettings::default();
    };
    let Ok(value) = serde_json::from_slice::<Value>(&bytes) else {
        return MidiConverterSettings::default();
    };
    parse_settings(&value)
}

/// Save settings using the same JSON keys as the existing Python dialog.
/// Atomic replacement prevents a crash from leaving a partial preferences file.
pub fn save_midi_converter_settings(
    path: &Path,
    settings: &MidiConverterSettings,
) -> Result<(), String> {
    settings.conversion_options.validate().map_err(|error| error.to_string())?;
    let range_mode = match settings.conversion_options.range_mode {
        MidiRangeMode::Ctrl => "ctrl",
        MidiRangeMode::Fold => "fold",
        MidiRangeMode::Drop => "drop",
    };
    let timing_mode = match settings.conversion_options.timing_mode {
        MidiTimingMode::PedalGrid => "pedal_grid",
        MidiTimingMode::Exact => "exact",
        MidiTimingMode::Grid => "grid",
    };
    let options = settings.conversion_options;
    let payload = json!({
        "bpm": options.bpm,
        "div": options.subdivisions,
        "cw_ms": options.chord_window_ms,
        "max_chord": options.max_chord,
        "range_mode": range_mode,
        "wrap": options.wrap,
        "rests": options.rests,
        "timing_mode": timing_mode,
        "min_vel": options.min_velocity,
        "min_dur_ms": options.min_duration_ms,
        "include_drums": settings.import_options.include_drums,
        "respect_sustain": settings.import_options.respect_sustain,
    });
    let mut bytes = serde_json::to_vec_pretty(&payload)
        .map_err(|error| format!("Could not serialize converter settings: {error}"))?;
    bytes.push(b'\n');

    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)
        .map_err(|error| format!("Could not create {}: {error}", parent.display()))?;
    let file_name = path
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("converter_settings.json");

    let mut temporary_path = None;
    let mut temporary_file = None;
    for _ in 0..MAX_TEMP_ATTEMPTS {
        let sequence = TEMP_COUNTER.fetch_add(1, Ordering::Relaxed);
        let candidate = parent.join(format!(
            ".{file_name}.{}.{}.tmp",
            std::process::id(),
            sequence
        ));
        match OpenOptions::new().write(true).create_new(true).open(&candidate) {
            Ok(file) => {
                temporary_path = Some(candidate);
                temporary_file = Some(file);
                break;
            }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(format!("Could not create converter settings temp file: {error}")),
        }
    }

    let temporary_path = temporary_path
        .ok_or_else(|| "Could not allocate a temporary converter settings file.".to_owned())?;
    let mut file = temporary_file.expect("temporary path is set with its open file");
    let write_result = file.write_all(&bytes).and_then(|()| file.sync_all());
    drop(file);
    if let Err(error) = write_result {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!("Could not write converter settings: {error}"));
    }
    if let Err(error) = fs::rename(&temporary_path, path) {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!(
            "Could not replace converter settings {}: {error}",
            path.display()
        ));
    }
    Ok(())
}

/// Import the old application's converter preferences once. Future reads use
/// only the preview sidecar and never write to the production settings folder.
pub fn load_or_import_midi_converter_settings(
    preview_path: &Path,
    legacy_path: &Path,
) -> MidiConverterSettings {
    if preview_path.exists() {
        return load_midi_converter_settings(preview_path);
    }
    let settings = if legacy_path.is_file() {
        load_midi_converter_settings(legacy_path)
    } else {
        MidiConverterSettings::default()
    };
    let _ = save_midi_converter_settings(preview_path, &settings);
    settings
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn test_directory(label: &str) -> std::path::PathBuf {
        let nonce = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        std::env::temp_dir().join(format!(
            "astrakeys-midi-converter-settings-{label}-{}-{nonce}",
            std::process::id()
        ))
    }

    #[test]
    fn defaults_match_the_legacy_converter_dialog_not_the_low_level_api() {
        let settings = MidiConverterSettings::default();
        assert!(!settings.import_options.include_drums);
        assert!(settings.import_options.respect_sustain);
        assert!(!MidiImportOptions::default().respect_sustain);
        assert_eq!(settings.conversion_options, MidiConversionOptions::default());
    }

    #[test]
    fn malformed_files_and_invalid_fields_fall_back_safely() {
        let directory = test_directory("fallback");
        let path = directory.join("converter_settings.json");
        assert_eq!(load_midi_converter_settings(&path), MidiConverterSettings::default());

        fs::create_dir_all(&directory).unwrap();
        fs::write(&path, b"not-json").unwrap();
        assert_eq!(load_midi_converter_settings(&path), MidiConverterSettings::default());

        fs::write(
            &path,
            br##"{"bpm":9999,"div":0,"max_chord":30,"min_vel":255,"range_mode":"wrong","timing_mode":"wrong","respect_sustain":false}"##,
        ).unwrap();
        let loaded = load_midi_converter_settings(&path);
        assert_eq!(loaded.conversion_options.bpm, 120.0);
        assert_eq!(loaded.conversion_options.subdivisions, 4);
        assert_eq!(loaded.conversion_options.max_chord, 0);
        assert_eq!(loaded.conversion_options.min_velocity, 0);
        assert_eq!(loaded.conversion_options.range_mode, MidiRangeMode::Ctrl);
        assert_eq!(loaded.conversion_options.timing_mode, MidiTimingMode::PedalGrid);
        assert!(!loaded.import_options.respect_sustain);
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn save_round_trips_all_options_and_replaces_existing_file() {
        let directory = test_directory("roundtrip");
        let path = directory.join("nested").join("converter_settings.json");
        let settings = MidiConverterSettings {
            import_options: MidiImportOptions {
                include_drums: true,
                respect_sustain: false,
            },
            conversion_options: MidiConversionOptions {
                bpm: 132.0,
                subdivisions: 8,
                chord_window_ms: 42.0,
                max_chord: 5,
                range_mode: MidiRangeMode::Fold,
                wrap: 40,
                rests: true,
                timing_mode: MidiTimingMode::Grid,
                min_velocity: 10,
                min_duration_ms: 25.0,
            },
        };
        save_midi_converter_settings(&path, &settings).unwrap();
        assert_eq!(load_midi_converter_settings(&path), settings);

        let replacement = MidiConverterSettings {
            conversion_options: MidiConversionOptions {
                timing_mode: MidiTimingMode::Exact,
                ..MidiConversionOptions::default()
            },
            ..MidiConverterSettings::default()
        };
        save_midi_converter_settings(&path, &replacement).unwrap();
        assert_eq!(load_midi_converter_settings(&path), replacement);
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn legacy_preferences_are_imported_once_without_modifying_source() {
        let directory = test_directory("migration");
        let legacy = directory.join("AstraKeys").join("converter_settings.json");
        let preview = directory
            .join("AstraKeys-Native-Preview")
            .join("converter_settings.json");
        fs::create_dir_all(legacy.parent().unwrap()).unwrap();
        let legacy_bytes = br##"{"bpm":140,"div":8,"range_mode":"fold","respect_sustain":true}"##;
        fs::write(&legacy, legacy_bytes).unwrap();

        let loaded = load_or_import_midi_converter_settings(&preview, &legacy);
        assert_eq!(loaded.conversion_options.bpm, 140.0);
        assert_eq!(loaded.conversion_options.subdivisions, 8);
        assert_eq!(loaded.conversion_options.range_mode, MidiRangeMode::Fold);
        assert!(loaded.import_options.respect_sustain);
        assert_eq!(fs::read(&legacy).unwrap(), legacy_bytes);

        fs::write(&legacy, br##"{"bpm":180,"respect_sustain":false}"##).unwrap();
        assert_eq!(
            load_or_import_midi_converter_settings(&preview, &legacy)
                .conversion_options.bpm,
            140.0
        );
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn invalid_options_are_rejected_without_overwriting_existing_data() {
        let directory = test_directory("reject");
        let path = directory.join("converter_settings.json");
        let valid = MidiConverterSettings::default();
        save_midi_converter_settings(&path, &valid).unwrap();
        let original = fs::read(&path).unwrap();

        let invalid = MidiConverterSettings {
            conversion_options: MidiConversionOptions {
                bpm: 0.0,
                ..MidiConversionOptions::default()
            },
            ..MidiConverterSettings::default()
        };
        assert!(save_midi_converter_settings(&path, &invalid).is_err());
        assert_eq!(fs::read(&path).unwrap(), original);
        let _ = fs::remove_dir_all(directory);
    }
}

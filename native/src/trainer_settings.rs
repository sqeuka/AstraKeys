//! Persistent feedback preferences for the isolated native preview.
//!
//! The native prototype imports an older settings file once when present, then
//! keeps future changes beside its preview playlist. It never writes to the
//! production application's settings.

use serde_json::{json, Value};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};

static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);

pub const DEFAULT_FEEDBACK_MODE: i32 = 0;
pub const DEFAULT_FLASH_COLOR_HEX: &str = "#D9B45F";
const MAX_TEMP_ATTEMPTS: usize = 32;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TrainerSettings {
    /// 0 = inline text, 1 = translucent flash, 2 = silent.
    pub feedback_mode: i32,
    /// Normalized six-digit RGB color, including the leading '#'.
    pub flash_color_hex: String,
}

impl Default for TrainerSettings {
    fn default() -> Self {
        Self {
            feedback_mode: DEFAULT_FEEDBACK_MODE,
            flash_color_hex: DEFAULT_FLASH_COLOR_HEX.to_owned(),
        }
    }
}

/// Validate and normalize a six-digit RGB color.
pub fn normalize_hex_color(value: &str) -> Option<String> {
    let value = value.trim();
    let digits = value.strip_prefix('#').unwrap_or(value);
    if digits.len() != 6 || !digits.is_ascii() {
        return None;
    }
    u32::from_str_radix(digits, 16).ok()?;
    Some(format!("#{digits}").to_ascii_uppercase())
}

/// Read feedback preferences. Invalid individual fields fall back safely.
pub fn load_trainer_settings(path: &Path) -> TrainerSettings {
    let Ok(bytes) = fs::read(path) else {
        return TrainerSettings::default();
    };
    let Ok(value) = serde_json::from_slice::<Value>(&bytes) else {
        return TrainerSettings::default();
    };
    let Some(object) = value.as_object() else {
        return TrainerSettings::default();
    };

    let feedback_mode = object
        .get("feedback_mode")
        .and_then(Value::as_i64)
        .and_then(|mode| i32::try_from(mode).ok())
        .filter(|mode| (0..=2).contains(mode))
        .unwrap_or(DEFAULT_FEEDBACK_MODE);
    let flash_color_hex = object
        .get("flash_color_hex")
        .and_then(Value::as_str)
        .and_then(normalize_hex_color)
        .unwrap_or_else(|| DEFAULT_FLASH_COLOR_HEX.to_owned());

    TrainerSettings {
        feedback_mode,
        flash_color_hex,
    }
}

/// Save preferences atomically so a crash cannot leave a partial JSON file.
pub fn save_trainer_settings(
    path: &Path,
    settings: &TrainerSettings,
) -> Result<(), String> {
    if !(0..=2).contains(&settings.feedback_mode) {
        return Err("Unsupported trainer feedback mode.".to_owned());
    }
    let flash_color_hex = normalize_hex_color(&settings.flash_color_hex)
        .ok_or_else(|| "Trainer flash color must be a six-digit HEX RGB value.".to_owned())?;
    let payload = json!({
        "feedback_mode": settings.feedback_mode,
        "flash_color_hex": flash_color_hex,
    });
    let mut bytes = serde_json::to_vec_pretty(&payload)
        .map_err(|error| format!("Could not serialize trainer settings: {error}"))?;
    bytes.push(b'\n');

    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)
        .map_err(|error| format!("Could not create {}: {error}", parent.display()))?;
    let file_name = path
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("trainer_settings.json");
    let mut temporary_path = None;
    let mut temporary_file = None;

    for _ in 0..MAX_TEMP_ATTEMPTS {
        let sequence = TEMP_COUNTER.fetch_add(1, Ordering::Relaxed);
        let candidate = parent.join(format!(
            ".{file_name}.{}.{}.tmp",
            std::process::id(),
            sequence
        ));
        match OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&candidate)
        {
            Ok(file) => {
                temporary_path = Some(candidate);
                temporary_file = Some(file);
                break;
            }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(error) => {
                return Err(format!("Could not create trainer settings temp file: {error}"));
            }
        }
    }

    let temporary_path = temporary_path.ok_or_else(|| {
        "Could not allocate a temporary trainer settings file.".to_owned()
    })?;
    let mut file = temporary_file.expect("temporary path is set with its open file");
    let write_result = file.write_all(&bytes).and_then(|()| file.sync_all());
    drop(file);
    if let Err(error) = write_result {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!("Could not write trainer settings: {error}"));
    }
    if let Err(error) = fs::rename(&temporary_path, path) {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!(
            "Could not replace trainer settings {}: {error}",
            path.display()
        ));
    }
    Ok(())
}

/// Import a legacy sidecar once. The original file remains read-only.
pub fn load_or_import_trainer_settings(
    preview_path: &Path,
    legacy_path: &Path,
) -> TrainerSettings {
    if preview_path.exists() {
        return load_trainer_settings(preview_path);
    }
    let settings = if legacy_path.is_file() {
        load_trainer_settings(legacy_path)
    } else {
        TrainerSettings::default()
    };
    let _ = save_trainer_settings(preview_path, &settings);
    settings
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn test_directory(label: &str) -> std::path::PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!(
            "astrakeys-trainer-settings-{label}-{}-{nonce}",
            std::process::id()
        ))
    }

    #[test]
    fn defaults_are_used_for_missing_or_malformed_settings() {
        let directory = test_directory("defaults");
        let path = directory.join("trainer_settings.json");
        assert_eq!(load_trainer_settings(&path), TrainerSettings::default());

        fs::create_dir_all(&directory).unwrap();
        fs::write(&path, b"not-json").unwrap();
        assert_eq!(load_trainer_settings(&path), TrainerSettings::default());

        fs::write(
            &path,
            br##"{"feedback_mode":99,"flash_color_hex":"#123"}"##,
        )
        .unwrap();
        assert_eq!(load_trainer_settings(&path), TrainerSettings::default());
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn color_normalization_accepts_hex_with_or_without_hash() {
        assert_eq!(normalize_hex_color("#d9b45f"), Some("#D9B45F".to_owned()));
        assert_eq!(normalize_hex_color("00aB7f"), Some("#00AB7F".to_owned()));
        assert_eq!(normalize_hex_color("#123"), None);
        assert_eq!(normalize_hex_color("GG0000"), None);
        assert_eq!(normalize_hex_color("#１２３４５６"), None);
    }

    #[test]
    fn save_round_trips_and_replaces_existing_settings() {
        let directory = test_directory("roundtrip");
        let path = directory.join("nested").join("trainer_settings.json");
        let first = TrainerSettings {
            feedback_mode: 1,
            flash_color_hex: "#aabbcc".to_owned(),
        };
        save_trainer_settings(&path, &first).unwrap();
        assert_eq!(
            load_trainer_settings(&path),
            TrainerSettings {
                feedback_mode: 1,
                flash_color_hex: "#AABBCC".to_owned(),
            }
        );

        let second = TrainerSettings {
            feedback_mode: 2,
            flash_color_hex: "#123456".to_owned(),
        };
        save_trainer_settings(&path, &second).unwrap();
        assert_eq!(load_trainer_settings(&path), second);
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn invalid_settings_are_rejected_without_overwriting_existing_data() {
        let directory = test_directory("reject");
        let path = directory.join("trainer_settings.json");
        let valid = TrainerSettings::default();
        save_trainer_settings(&path, &valid).unwrap();
        let original = fs::read(&path).unwrap();

        assert!(save_trainer_settings(
            &path,
            &TrainerSettings {
                feedback_mode: 3,
                flash_color_hex: "#D9B45F".to_owned(),
            }
        )
        .is_err());
        assert!(save_trainer_settings(
            &path,
            &TrainerSettings {
                feedback_mode: 1,
                flash_color_hex: "not-a-color".to_owned(),
            }
        )
        .is_err());
        assert_eq!(fs::read(&path).unwrap(), original);
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn legacy_settings_are_imported_once_without_modifying_the_source() {
        let directory = test_directory("migration");
        let legacy = directory.join("AstraKeys").join("trainer_settings.json");
        let preview = directory
            .join("AstraKeys-Native-Preview")
            .join("trainer_settings.json");
        fs::create_dir_all(legacy.parent().unwrap()).unwrap();
        let legacy_bytes =
            br##"{"feedback_mode":1,"flash_color_hex":"#12abef"}"##;
        fs::write(&legacy, legacy_bytes).unwrap();

        assert_eq!(
            load_or_import_trainer_settings(&preview, &legacy),
            TrainerSettings {
                feedback_mode: 1,
                flash_color_hex: "#12ABEF".to_owned(),
            }
        );
        assert_eq!(fs::read(&legacy).unwrap(), legacy_bytes);

        fs::write(
            &legacy,
            br##"{"feedback_mode":2,"flash_color_hex":"#000000"}"##,
        )
        .unwrap();
        assert_eq!(
            load_or_import_trainer_settings(&preview, &legacy).feedback_mode,
            1
        );
        let _ = fs::remove_dir_all(directory);
    }
}

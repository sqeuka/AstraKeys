//! Persistent user-configurable pedal key settings for the native preview.
//!
//! The native preview imports the legacy pedal key set once, then stores any
//! future edits beside its isolated preview playlist. It never writes to the
//! production settings file.

use serde_json::Value;
use std::collections::BTreeSet;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};

static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);

pub const DEFAULT_PEDAL_KEYS: &[char] = &['-', '=', '[', ']'];
const MAX_TEMP_ATTEMPTS: usize = 32;

/// A pedal trigger must be a single printable ASCII key that the global
/// keyboard hook can resolve, not necessarily a piano-note character.
pub fn is_valid_pedal_key(key: char) -> bool {
    key.is_ascii_graphic()
}

/// Validate, sort, and deduplicate pedal keys supported by Virtual Piano.
pub fn normalize_pedal_keys(keys: &[char]) -> Result<Vec<char>, String> {
    let mut normalized = BTreeSet::new();
    for key in keys {
        if !is_valid_pedal_key(*key) {
            return Err(format!("Unsupported Virtual Piano pedal key: {key:?}."));
        }
        normalized.insert(*key);
    }
    if normalized.is_empty() {
        return Err("At least one pedal key must be configured.".to_owned());
    }
    Ok(normalized.into_iter().collect())
}

/// Load an array of one-character strings. Missing, malformed, empty, or
/// entirely unsupported settings fall back to the legacy default key set.
pub fn load_pedal_keys(path: &Path) -> Vec<char> {
    let bytes = match fs::read(path) {
        Ok(bytes) => bytes,
        Err(_) => return DEFAULT_PEDAL_KEYS.to_vec(),
    };
    let value: Value = match serde_json::from_slice(&bytes) {
        Ok(value) => value,
        Err(_) => return DEFAULT_PEDAL_KEYS.to_vec(),
    };
    let Some(entries) = value.as_array() else {
        return DEFAULT_PEDAL_KEYS.to_vec();
    };

    let mut keys = BTreeSet::new();
    for entry in entries {
        let Some(text) = entry.as_str() else { continue };
        let mut chars = text.chars();
        let Some(key) = chars.next() else { continue };
        if chars.next().is_none() && is_valid_pedal_key(key) {
            keys.insert(key);
        }
    }

    if keys.is_empty() { DEFAULT_PEDAL_KEYS.to_vec() } else { keys.into_iter().collect() }
}

/// Save deterministic Python-compatible JSON atomically.
pub fn save_pedal_keys(path: &Path, keys: &[char]) -> Result<(), String> {
    let keys = normalize_pedal_keys(keys)?;
    let payload: Vec<String> = keys.iter().map(char::to_string).collect();
    let mut bytes = serde_json::to_vec_pretty(&payload)
        .map_err(|error| format!("Could not serialize pedal settings: {error}"))?;
    bytes.push(b'\n');

    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)
        .map_err(|error| format!("Could not create {}: {error}", parent.display()))?;
    let file_name = path.file_name().and_then(|value| value.to_str()).unwrap_or("pedal_settings.json");
    let mut temporary_path = None;
    let mut temporary_file = None;

    for _ in 0..MAX_TEMP_ATTEMPTS {
        let sequence = TEMP_COUNTER.fetch_add(1, Ordering::Relaxed);
        let candidate = parent.join(format!(".{file_name}.{}.{}.tmp", std::process::id(), sequence));
        match OpenOptions::new().write(true).create_new(true).open(&candidate) {
            Ok(file) => { temporary_path = Some(candidate); temporary_file = Some(file); break; }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(format!("Could not create pedal settings temp file: {error}")),
        }
    }

    let temporary_path = temporary_path.ok_or_else(|| "Could not allocate a temporary pedal settings file.".to_owned())?;
    let mut file = temporary_file.expect("temporary path is set with its open file");
    let write_result = file.write_all(&bytes).and_then(|()| file.sync_all());
    drop(file);
    if let Err(error) = write_result {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!("Could not write pedal settings: {error}"));
    }
    if let Err(error) = fs::rename(&temporary_path, path) {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!("Could not replace pedal settings {}: {error}", path.display()));
    }
    Ok(())
}

/// Import the legacy per-user file only once. It remains read-only.
pub fn load_or_import_pedal_keys(preview_path: &Path, legacy_path: &Path) -> Vec<char> {
    if preview_path.exists() {
        return load_pedal_keys(preview_path);
    }
    let keys = if legacy_path.is_file() { load_pedal_keys(legacy_path) } else { DEFAULT_PEDAL_KEYS.to_vec() };
    let _ = save_pedal_keys(preview_path, &keys);
    keys
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn test_directory(label: &str) -> std::path::PathBuf {
        let nonce = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        std::env::temp_dir().join(format!("astrakeys-pedal-{label}-{}-{nonce}", std::process::id()))
    }

    #[test]
    fn missing_or_broken_settings_fall_back_to_defaults() {
        let directory = test_directory("fallback");
        let path = directory.join("pedal_settings.json");
        assert_eq!(load_pedal_keys(&path), DEFAULT_PEDAL_KEYS);
        fs::create_dir_all(&directory).unwrap();
        fs::write(&path, b"not-json").unwrap();
        assert_eq!(load_pedal_keys(&path), DEFAULT_PEDAL_KEYS);
        fs::write(&path, br#"{"wrong":"shape"}"#).unwrap();
        assert_eq!(load_pedal_keys(&path), DEFAULT_PEDAL_KEYS);
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn load_filters_unsupported_entries_and_deduplicates_keys() {
        let directory = test_directory("sanitize");
        fs::create_dir_all(&directory).unwrap();
        let path = directory.join("pedal_settings.json");
        fs::write(&path, br#"["q", "q", "!", "too-long", "", 4, "\u00e9"]"#).unwrap();
        assert_eq!(load_pedal_keys(&path), vec!['!', 'q']);
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn save_round_trips_sorted_python_compatible_json() {
        let directory = test_directory("roundtrip");
        let path = directory.join("nested").join("pedal_settings.json");
        save_pedal_keys(&path, &['q', '-', 'q', '[']).unwrap();
        assert_eq!(load_pedal_keys(&path), vec!['-', '[', 'q']);

        let text = fs::read_to_string(&path).unwrap();
        assert!(text.contains("\"-\""));
        assert!(text.contains("\"[\""));

        // Saving again replaces the existing file without a partial write.
        save_pedal_keys(&path, &['x', 'w']).unwrap();
        assert_eq!(load_pedal_keys(&path), vec!['w', 'x']);
        let replaced = fs::read_to_string(&path).unwrap();
        assert!(replaced.contains("\"w\""));
        assert!(replaced.contains("\"x\""));
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn invalid_or_empty_keys_are_rejected_without_overwriting_existing_data() {
        let directory = test_directory("reject");
        let path = directory.join("pedal_settings.json");
        save_pedal_keys(&path, DEFAULT_PEDAL_KEYS).unwrap();
        let original = fs::read(&path).unwrap();
        assert!(save_pedal_keys(&path, &[]).is_err());
        assert!(save_pedal_keys(&path, &['é']).is_err());
        assert_eq!(fs::read(&path).unwrap(), original);
        let _ = fs::remove_dir_all(directory);
    }

    #[test]
    fn legacy_settings_are_imported_once_and_never_modified() {
        let directory = test_directory("migration");
        let legacy = directory.join("AstraKeys").join("pedal_settings.json");
        let preview = directory.join("AstraKeys-Native-Preview").join("pedal_settings.json");
        fs::create_dir_all(legacy.parent().unwrap()).unwrap();
        let legacy_bytes = br#"["q", "w", "e"]"#;
        fs::write(&legacy, legacy_bytes).unwrap();
        assert_eq!(load_or_import_pedal_keys(&preview, &legacy), vec!['e', 'q', 'w']);
        assert_eq!(fs::read(&legacy).unwrap(), legacy_bytes);
        assert_eq!(load_pedal_keys(&preview), vec!['e', 'q', 'w']);
        fs::write(&legacy, br#"["x"]"#).unwrap();
        assert_eq!(load_or_import_pedal_keys(&preview, &legacy), vec!['e', 'q', 'w']);
        let _ = fs::remove_dir_all(directory);
    }
}

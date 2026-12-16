//! Isolated native-preview playlist storage with AstraKeys JSON compatibility.
//!
//! The native experiment imports the existing desktop playlist once, then
//! writes only to AstraKeys-Native-Preview. The production playlist is never
//! modified by this prototype.

use serde_json::{json, Value};
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

const MAX_PLAYLIST_BYTES: u64 = 256 * 1024 * 1024;
const MAX_PLAYLIST_SONGS: usize = 20_000;
static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SongRecord {
    pub name: String,
    pub content: String,
}

/// Check path absoluteness using the operating system whose policy is tested.
fn is_absolute_for_os(path: &Path, operating_system: &str) -> bool {
    if operating_system.eq_ignore_ascii_case("windows") {
        path.is_absolute()
    } else {
        // XDG_DATA_HOME is a POSIX path even when this policy is tested from
        // a Windows runner that emulates Linux or macOS.
        path.to_string_lossy().starts_with('/')
    }
}

/// Resolve the platform's per-user data root without creating directories.
pub fn resolve_data_root(
    operating_system: &str,
    home: &Path,
    appdata: Option<&Path>,
    xdg_data_home: Option<&Path>,
) -> PathBuf {
    if operating_system.eq_ignore_ascii_case("windows") {
        appdata
            .filter(|path| !path.as_os_str().is_empty())
            .map(Path::to_path_buf)
            .unwrap_or_else(|| home.join("AppData").join("Roaming"))
    } else if operating_system.eq_ignore_ascii_case("macos")
        || operating_system.eq_ignore_ascii_case("darwin")
    {
        home.join("Library").join("Application Support")
    } else {
        xdg_data_home
            .filter(|path| is_absolute_for_os(path, operating_system))
            .map(Path::to_path_buf)
            .unwrap_or_else(|| home.join(".local").join("share"))
    }
}

/// Return the legacy production playlist and isolated native-preview playlist.
pub fn default_playlist_paths() -> (PathBuf, PathBuf) {
    let operating_system = if cfg!(target_os = "windows") {
        "windows"
    } else if cfg!(target_os = "macos") {
        "macos"
    } else {
        "linux"
    };

    let home = std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
        });
    let appdata = std::env::var_os("APPDATA").map(PathBuf::from);
    let xdg_data_home = std::env::var_os("XDG_DATA_HOME").map(PathBuf::from);
    let root = resolve_data_root(
        operating_system,
        &home,
        appdata.as_deref(),
        xdg_data_home.as_deref(),
    );

    (
        root.join("AstraKeys").join("playlist.json"),
        root.join("AstraKeys-Native-Preview").join("playlist.json"),
    )
}

fn decode_playlist(bytes: &[u8]) -> Result<Vec<SongRecord>, String> {
    let payload: Value = serde_json::from_slice(bytes)
        .map_err(|error| format!("Playlist JSON is invalid: {error}"))?;
    let entries = payload
        .as_array()
        .ok_or_else(|| "Playlist must contain a JSON array.".to_owned())?;

    if entries.len() > MAX_PLAYLIST_SONGS {
        return Err(format!(
            "Playlist exceeds the safety limit of {MAX_PLAYLIST_SONGS} entries."
        ));
    }

    let mut songs = Vec::with_capacity(entries.len());
    for (index, entry) in entries.iter().enumerate() {
        let Some(object) = entry.as_object() else {
            // Match the desktop loader: malformed non-object entries are skipped.
            continue;
        };

        let name = object
            .get("name")
            .and_then(Value::as_str)
            .filter(|value| !value.trim().is_empty())
            .map(str::to_owned)
            .unwrap_or_else(|| format!("Song {}", index + 1));
        let content = object
            .get("content")
            .or_else(|| object.get("song"))
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_owned();

        songs.push(SongRecord { name, content });
    }

    Ok(songs)
}

/// Read an existing playlist. A missing file is a valid empty playlist;
/// malformed files return an error and are never silently replaced.
pub fn load_playlist(path: &Path) -> Result<Vec<SongRecord>, String> {
    let bytes = match fs::read(path) {
        Ok(bytes) => bytes,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            return Ok(Vec::new());
        }
        Err(error) => {
            return Err(format!("Could not read {}: {error}", path.display()));
        }
    };

    if bytes.len() as u64 > MAX_PLAYLIST_BYTES {
        return Err(format!(
            "Playlist exceeds the safety limit of {} MiB.",
            MAX_PLAYLIST_BYTES / (1024 * 1024)
        ));
    }

    decode_playlist(&bytes)
}

/// Save with the established [{"name": "...", "content": "..."}] schema.
/// A same-directory temporary file and rename keep the old file intact if
/// serialization or writing fails.
pub fn save_playlist(path: &Path, songs: &[SongRecord]) -> Result<(), String> {
    if songs.len() > MAX_PLAYLIST_SONGS {
        return Err(format!(
            "Playlist exceeds the safety limit of {MAX_PLAYLIST_SONGS} entries."
        ));
    }

    let payload: Vec<Value> = songs
        .iter()
        .map(|song| json!({"name": &song.name, "content": &song.content}))
        .collect();
    let mut bytes = serde_json::to_vec_pretty(&payload)
        .map_err(|error| format!("Could not serialize playlist: {error}"))?;
    bytes.push(b'\n');

    if bytes.len() as u64 > MAX_PLAYLIST_BYTES {
        return Err(format!(
            "Playlist exceeds the safety limit of {} MiB.",
            MAX_PLAYLIST_BYTES / (1024 * 1024)
        ));
    }

    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)
        .map_err(|error| format!("Could not create {}: {error}", parent.display()))?;

    let file_name = path
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("playlist.json");
    let mut temporary_path = None;
    let mut temporary_file: Option<File> = None;

    for _ in 0..32 {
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
                return Err(format!("Could not create playlist temp file: {error}"));
            }
        }
    }

    let temporary_path = temporary_path
        .ok_or_else(|| "Could not allocate a temporary playlist file.".to_owned())?;
    let mut file = temporary_file.expect("temporary path is set with its open file");

    let write_result = file
        .write_all(&bytes)
        .and_then(|()| file.sync_all());
    drop(file);

    if let Err(error) = write_result {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!("Could not write playlist: {error}"));
    }

    if let Err(error) = fs::rename(&temporary_path, path) {
        let _ = fs::remove_file(&temporary_path);
        return Err(format!("Could not replace playlist {}: {error}", path.display()));
    }

    Ok(())
}

/// Import the desktop playlist once, keeping the production source untouched.
/// Existing preview data always takes precedence over the production file.
pub fn load_or_import_preview_playlist(
    production_path: &Path,
    preview_path: &Path,
) -> Result<Vec<SongRecord>, String> {
    match fs::metadata(preview_path) {
        Ok(metadata) if metadata.is_file() => return load_playlist(preview_path),
        Ok(_) => {
            return Err(format!(
                "Native preview path is not a file: {}",
                preview_path.display()
            ));
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(error) => {
            return Err(format!(
                "Could not inspect native preview playlist {}: {error}",
                preview_path.display()
            ));
        }
    }

    let production_exists = match fs::metadata(production_path) {
        Ok(metadata) => metadata.is_file(),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => false,
        Err(error) => {
            return Err(format!(
                "Could not inspect desktop playlist {}: {error}",
                production_path.display()
            ));
        }
    };

    if !production_exists {
        return Ok(Vec::new());
    }

    let imported = load_playlist(production_path)?;
    save_playlist(preview_path, &imported)?;
    Ok(imported)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn test_directory(label: &str) -> PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!(
            "astrakeys-native-playlist-{label}-{}-{nonce}",
            std::process::id()
        ))
    }

    #[test]
    fn platform_data_roots_follow_existing_desktop_locations() {
        let home = Path::new("/home/test-user");
        assert_eq!(
            resolve_data_root("windows", home, Some(Path::new("C:/Users/test/AppData")), None),
            PathBuf::from("C:/Users/test/AppData")
        );
        assert_eq!(
            resolve_data_root("windows", home, None, None),
            home.join("AppData").join("Roaming")
        );
        assert_eq!(
            resolve_data_root("macos", home, None, None),
            home.join("Library").join("Application Support")
        );
        assert_eq!(
            resolve_data_root("linux", home, None, Some(Path::new("/mnt/data/user"))),
            PathBuf::from("/mnt/data/user")
        );
        assert_eq!(
            resolve_data_root("linux", home, None, Some(Path::new("relative/path"))),
            home.join(".local").join("share")
        );
    }

    #[test]
    fn missing_playlist_is_empty_without_creating_a_file() {
        let directory = test_directory("missing");
        let path = directory.join("playlist.json");

        assert_eq!(load_playlist(&path).unwrap(), Vec::<SongRecord>::new());
        assert!(!directory.exists());
    }

    #[test]
    fn legacy_playlist_schema_and_song_alias_are_read() {
        let directory = test_directory("legacy");
        fs::create_dir_all(&directory).unwrap();
        let path = directory.join("playlist.json");
        fs::write(
            &path,
            br#"[{"name":"First","content":"qwe"},"invalid",{"name":"Second","song":"[rty]"},{"content":"asd"}]"#,
        )
        .unwrap();

        let songs = load_playlist(&path).unwrap();
        assert_eq!(
            songs,
            vec![
                SongRecord { name: "First".into(), content: "qwe".into() },
                SongRecord { name: "Second".into(), content: "[rty]".into() },
                SongRecord { name: "Song 4".into(), content: "asd".into() },
            ]
        );

        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn saving_overwrites_atomically_and_keeps_the_desktop_json_schema() {
        let directory = test_directory("save");
        let path = directory.join("playlist.json");
        let first = vec![SongRecord {
            name: "First".into(),
            content: "qwe".into(),
        }];
        let updated = vec![
            first[0].clone(),
            SongRecord {
                name: "Second".into(),
                content: "[rty]".into(),
            },
        ];

        save_playlist(&path, &first).unwrap();
        save_playlist(&path, &updated).unwrap();

        let json: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        assert_eq!(
            json,
            json!([
                {"name": "First", "content": "qwe"},
                {"name": "Second", "content": "[rty]"}
            ])
        );
        assert!(fs::read_dir(&directory)
            .unwrap()
            .all(|entry| !entry.unwrap().file_name().to_string_lossy().ends_with(".tmp")));

        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn malformed_playlist_is_not_rewritten() {
        let directory = test_directory("corrupt");
        fs::create_dir_all(&directory).unwrap();
        let path = directory.join("playlist.json");
        let original = b"{ broken json";
        fs::write(&path, original).unwrap();

        assert!(load_playlist(&path).is_err());
        assert_eq!(fs::read(&path).unwrap(), original);
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn first_run_import_copies_production_playlist_but_never_changes_it() {
        let directory = test_directory("import");
        let production = directory.join("AstraKeys").join("playlist.json");
        let preview = directory.join("AstraKeys-Native-Preview").join("playlist.json");
        let original = br#"[{"name":"My song","content":"[qwe]"}]"#;
        fs::create_dir_all(production.parent().unwrap()).unwrap();
        fs::write(&production, original).unwrap();

        let imported = load_or_import_preview_playlist(&production, &preview).unwrap();

        assert_eq!(
            imported,
            vec![SongRecord {
                name: "My song".into(),
                content: "[qwe]".into(),
            }]
        );
        assert_eq!(fs::read(&production).unwrap(), original);
        assert_eq!(load_playlist(&preview).unwrap(), imported);

        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn existing_preview_playlist_wins_over_new_production_changes() {
        let directory = test_directory("precedence");
        let production = directory.join("AstraKeys").join("playlist.json");
        let preview = directory.join("AstraKeys-Native-Preview").join("playlist.json");
        save_playlist(
            &production,
            &[SongRecord { name: "Production".into(), content: "q".into() }],
        )
        .unwrap();
        save_playlist(
            &preview,
            &[SongRecord { name: "Preview".into(), content: "w".into() }],
        )
        .unwrap();

        let loaded = load_or_import_preview_playlist(&production, &preview).unwrap();
        assert_eq!(loaded[0].name, "Preview");

        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn invalid_production_playlist_is_preserved_and_not_imported() {
        let directory = test_directory("invalid-import");
        let production = directory.join("AstraKeys").join("playlist.json");
        let preview = directory.join("AstraKeys-Native-Preview").join("playlist.json");
        let original = b"not-json";
        fs::create_dir_all(production.parent().unwrap()).unwrap();
        fs::write(&production, original).unwrap();

        assert!(load_or_import_preview_playlist(&production, &preview).is_err());
        assert_eq!(fs::read(&production).unwrap(), original);
        assert!(!preview.exists());

        fs::remove_dir_all(directory).unwrap();
    }
}

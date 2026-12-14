use slint::{ComponentHandle, SharedString, VecModel};
use std::cell::RefCell;
use std::rc::Rc;

use astrakeys_native_spike::playlist::{
    default_playlist_paths, load_or_import_preview_playlist, save_playlist, SongRecord,
};

slint::include_modules!();

struct AppState {
    songs: Vec<SongRecord>,
    preview_path: std::path::PathBuf,
    writes_enabled: bool,
}

impl AppState {
    fn save(&self) -> Result<(), String> {
        if !self.writes_enabled {
            return Err(
                "Saving is disabled because the source playlist could not be read safely."
                    .to_owned(),
            );
        }
        save_playlist(&self.preview_path, &self.songs)
    }

    fn add_song(&mut self) -> Result<usize, String> {
        if !self.writes_enabled {
            return Err("Saving is disabled to protect the existing playlist.".into());
        }

        let base = "New song";
        let mut name = base.to_owned();
        let mut suffix = 2;
        while self
            .songs
            .iter()
            .any(|song| song.name.eq_ignore_ascii_case(&name))
        {
            name = format!("{base} {suffix}");
            suffix += 1;
        }

        self.songs.push(SongRecord {
            name,
            content: String::new(),
        });
        let index = self.songs.len() - 1;

        if let Err(error) = self.save() {
            self.songs.pop();
            return Err(error);
        }
        Ok(index)
    }

    fn update_song(
        &mut self,
        index: usize,
        name: String,
        content: String,
    ) -> Result<(), String> {
        if !self.writes_enabled {
            return Err("Saving is disabled to protect the existing playlist.".into());
        }
        let Some(song) = self.songs.get_mut(index) else {
            return Err("Select a song before saving.".into());
        };

        let previous = song.clone();
        let clean_name = name.trim();
        song.name = if clean_name.is_empty() {
            "Untitled".to_owned()
        } else {
            clean_name.to_owned()
        };
        song.content = content;

        if let Err(error) = self.save() {
            self.songs[index] = previous;
            return Err(error);
        }
        Ok(())
    }

    fn remove_song(&mut self, index: usize) -> Result<Option<usize>, String> {
        if !self.writes_enabled {
            return Err("Saving is disabled to protect the existing playlist.".into());
        }
        if index >= self.songs.len() {
            return Err("Select a song before removing it.".into());
        }

        let removed = self.songs.remove(index);
        if let Err(error) = self.save() {
            self.songs.insert(index, removed);
            return Err(error);
        }

        if self.songs.is_empty() {
            Ok(None)
        } else {
            Ok(Some(index.min(self.songs.len() - 1)))
        }
    }
}

fn song_draft_is_dirty(song: &SongRecord, title: &str, content: &str) -> bool {
    song.name != title || song.content != content
}

fn has_unsaved_edits(ui: &MainWindow, state: &AppState) -> bool {
    let index = ui.get_selected_song();
    let Some(song) = usize::try_from(index)
        .ok()
        .and_then(|index| state.songs.get(index))
    else {
        return false;
    };

    let title = ui.get_edit_title().to_string();
    let content = ui.get_edit_content().to_string();
    song_draft_is_dirty(song, &title, &content)
}

fn song_items(songs: &[SongRecord]) -> Vec<SongItem> {
    songs
        .iter()
        .map(|song| SongItem {
            title: SharedString::from(song.name.as_str()),
            detail: SharedString::from(format!("{} characters", song.content.chars().count())),
        })
        .collect()
}

fn refresh_playlist_ui(
    ui: &MainWindow,
    state: &AppState,
    selected: Option<usize>,
    status: &str,
) {
    let model = Rc::new(VecModel::from(song_items(&state.songs)));
    ui.set_songs(model.into());
    ui.set_song_count(format!("{} SONGS", state.songs.len()).into());
    ui.set_has_songs(!state.songs.is_empty());

    match selected.and_then(|index| state.songs.get(index).map(|song| (index, song))) {
        Some((index, song)) => {
            ui.set_selected_song(index as i32);
            ui.set_edit_title(song.name.clone().into());
            ui.set_edit_content(song.content.clone().into());
        }
        None => {
            ui.set_selected_song(-1);
            ui.set_edit_title("".into());
            ui.set_edit_content("".into());
        }
    }

    ui.set_content_count(format!("{} chars", ui.get_edit_content().chars().count()).into());
    ui.set_save_enabled(state.writes_enabled);
    ui.set_status(status.into());
}

fn main() -> Result<(), slint::PlatformError> {
    let (production_path, preview_path) = default_playlist_paths();
    let (songs, writes_enabled, initial_status) =
        match load_or_import_preview_playlist(&production_path, &preview_path) {
            Ok(songs) => {
                let status = if production_path.is_file() && preview_path.is_file() {
                    "Local songs loaded. Native edits are stored separately from the production app."
                } else {
                    "Native preview playlist ready. Add a song or import your desktop playlist."
                };
                (songs, true, status.to_owned())
            }
            Err(error) => (
                Vec::new(),
                false,
                format!("Playlist was not changed: {error}"),
            ),
        };

    let state = Rc::new(RefCell::new(AppState {
        songs,
        preview_path,
        writes_enabled,
    }));
    let ui = MainWindow::new()?;

    {
        let state = state.borrow();
        let selected = if state.songs.is_empty() { None } else { Some(0) };
        refresh_playlist_ui(&ui, &state, selected, &initial_status);
    }

    let weak = ui.as_weak();
    ui.on_section_selected(move |section| {
        if let Some(ui) = weak.upgrade() {
            let message = match section.as_str() {
                "player" => "Player workspace selected. Keyboard playback is not connected in this preview.",
                "trainer" => "Trainer workspace selected. Native scoring is in the core; live keyboard input is not connected yet.",
                "editor" => "Editor workspace selected. Songs can be edited in the native playlist panel.",
                "converter" => "Converter workspace selected. MIDI device and conversion workflows remain in the production app.",
                _ => "Workspace selected.",
            };
            ui.set_status(message.into());
        }
    });

    let weak = ui.as_weak();
    let add_state = state.clone();
    ui.on_add_song_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let (selected, status, refresh) = {
                let mut state = add_state.borrow_mut();
                if has_unsaved_edits(&ui, &state) {
                    (
                        None,
                        "Save the current song before adding another one.".to_owned(),
                        false,
                    )
                } else {
                    match state.add_song() {
                        Ok(index) => (
                            Some(index),
                            "New song added. Enter its title and notes, then save.".to_owned(),
                            true,
                        ),
                        Err(error) => (None, error, false),
                    }
                }
            };

            if refresh {
                let state = add_state.borrow();
                refresh_playlist_ui(&ui, &state, selected, &status);
            } else {
                // Preserve the unsaved draft when an operation is blocked or fails.
                ui.set_status(status.into());
            }
        }
    });

    let weak = ui.as_weak();
    let save_state = state.clone();
    ui.on_save_song_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let index = ui.get_selected_song();
            let title = ui.get_edit_title().to_string();
            let content = ui.get_edit_content().to_string();
            let (selected, status, refresh) = {
                let mut state = save_state.borrow_mut();
                if index < 0 {
                    (None, "Select a song before saving.".to_owned(), false)
                } else {
                    match state.update_song(index as usize, title, content) {
                        Ok(()) => (
                            Some(index as usize),
                            "Song saved to the native preview playlist.".to_owned(),
                            true,
                        ),
                        Err(error) => (Some(index as usize), error, false),
                    }
                }
            };

            if refresh {
                let state = save_state.borrow();
                refresh_playlist_ui(&ui, &state, selected, &status);
            } else {
                // A failed disk write must not erase the user's text from the editor.
                ui.set_status(status.into());
            }
        }
    });

    let weak = ui.as_weak();
    let remove_state = state.clone();
    ui.on_remove_song_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let index = ui.get_selected_song();
            let (selected, status, refresh) = {
                let mut state = remove_state.borrow_mut();
                if has_unsaved_edits(&ui, &state) {
                    (
                        None,
                        "Save the current song before removing it.".to_owned(),
                        false,
                    )
                } else if index < 0 {
                    (None, "Select a song before removing it.".to_owned(), false)
                } else {
                    match state.remove_song(index as usize) {
                        Ok(next) => (
                            next,
                            "Song removed from the native preview playlist.".to_owned(),
                            true,
                        ),
                        Err(error) => (Some(index as usize), error, false),
                    }
                }
            };

            if refresh {
                let state = remove_state.borrow();
                refresh_playlist_ui(&ui, &state, selected, &status);
            } else {
                ui.set_status(status.into());
            }
        }
    });

    let weak = ui.as_weak();
    let select_state = state.clone();
    ui.on_song_selected(move |index| {
        if let Some(ui) = weak.upgrade() {
            let state = select_state.borrow();
            if has_unsaved_edits(&ui, &state) {
                ui.set_status("Save the current song before switching to another one.".into());
                return;
            }

            let selected = usize::try_from(index)
                .ok()
                .filter(|value| *value < state.songs.len());
            if let Some(selected) = selected {
                refresh_playlist_ui(
                    &ui,
                    &state,
                    Some(selected),
                    "Song selected. Edit its title or notation, then save.",
                );
            } else {
                ui.set_status("No song is selected.".into());
            }
        }
    });

    let weak = ui.as_weak();
    let play_state = state.clone();
    ui.on_play_requested(move || {
        if let Some(ui) = weak.upgrade() {
            let state = play_state.borrow();
            let message = if state.songs.is_empty() {
                "Playlist is empty. Add a song before playback can be tested."
            } else {
                "The selected song is stored locally. Live keyboard playback is not connected in this preview."
            };
            ui.set_status(message.into());
        }
    });

    let weak = ui.as_weak();
    ui.on_about_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status(
                "AstraKeys native preview · Rust + Slint · production playlist is read-only and imported into a separate folder."
                    .into(),
            );
        }
    });

    ui.run()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn editor_draft_is_only_dirty_when_title_or_notation_changes() {
        let song = SongRecord {
            name: "Original".into(),
            content: "[qwe] rty".into(),
        };

        assert!(!song_draft_is_dirty(&song, "Original", "[qwe] rty"));
        assert!(song_draft_is_dirty(&song, "Renamed", "[qwe] rty"));
        assert!(song_draft_is_dirty(&song, "Original", "[qwe] asd"));
    }
}

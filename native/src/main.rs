use slint::ComponentHandle;

slint::include_modules!();

fn main() -> Result<(), slint::PlatformError> {
    let ui = MainWindow::new()?;

    let weak = ui.as_weak();
    ui.on_section_selected(move |section| {
        if let Some(ui) = weak.upgrade() {
            let message = match section.as_str() {
                "player" => "Player workspace selected. Playback engine is not connected in this prototype.",
                "trainer" => "Trainer workspace selected. Existing practice engine remains in AstraKeys Python.",
                "editor" => "Editor workspace selected. MIDI editing is not connected in this prototype.",
                "converter" => "Converter workspace selected. Conversion engine is not connected in this prototype.",
                _ => "Workspace selected.",
            };
            ui.set_status(message.into());
        }
    });

    let weak = ui.as_weak();
    ui.on_play_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status(
                "Native UI prototype: playback is not connected yet. The production player remains unchanged."
                    .into(),
            );
        }
    });

    let weak = ui.as_weak();
    ui.on_add_song_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status(
                "Native UI prototype: playlist storage is not connected yet. No user data is modified."
                    .into(),
            );
        }
    });

    let weak = ui.as_weak();
    ui.on_about_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status(
                "AstraKeys native shell prototype · Rust + Slint 1.19.1 · Existing app and data are untouched."
                    .into(),
            );
        }
    });

    ui.run()
}

# Native desktop experiment

## Why a separate native prototype exists

The production desktop app currently packages Python, PyQt6, and platform/device
libraries with Nuitka. The Full build also contains Qt WebEngine's Chromium
runtime. This experiment evaluates a different packaging architecture without
changing the production release or overwriting its user data.

The prototype uses Rust + Slint 1.19.1:

- Slint supports Windows, macOS, and Linux desktop targets.
- The Winit backend supports X11 and Wayland.
- The software renderer avoids adding a bundled browser runtime or Qt.
- The prototype explicitly uses Slint's royalty-free desktop application
  license and includes the required attribution.

Official references:
- https://slint.dev/faqs
- https://docs.slint.dev/latest/docs/slint/guide/backends-and-renderers/backend_winit/
- https://www.slint.dev/agreements/slint-royalty-free-license.pdf

## Current preview features

- Imports the existing desktop \`playlist.json\` once, preserving its
  \`name\`/\`content\` schema (and accepting the legacy \`song\` field).
- Stores the imported copy under \`AstraKeys-Native-Preview/playlist.json\`.
  It never writes to the production \`AstraKeys/playlist.json\`.
- Adds, edits, renames, selects, and removes local songs.
- Writes through a same-directory temporary file and atomic rename.
- Refuses to replace an unreadable or malformed playlist and keeps editor
  drafts when a save or other operation fails.
- Keeps the native notation, timed-event, playback-scheduling, and trainer
  logic in a platform-independent Rust core.
- Provides a dedicated Trainer workspace with current/upcoming notes, progress,
  key accuracy and relative rhythm feedback.
- Scores key presses from the focused in-window practice area, including
  Ctrl/Shift/Alt requirements and shifted symbols.
- Measures key hold duration for timed notes, with a ±15% target tolerance and
  separate too-short/too-long feedback.
- Clears incomplete chord and held-key state when the practice area loses focus.

## Still not implemented

This is not a production replacement. The Trainer reads keys only while its
practice area is focused inside the app; global/background keyboard capture is
not connected. MIDI device I/O, audio output, and actual playback are also not
implemented in the prototype. The current Trainer scores correct keys/modifiers,
relative onset timing, and hold duration for timed notation. The
production Python/PyQt app remains the only complete application.

## Build and test

Install the stable Rust toolchain, then run:

\`\`\`sh
cargo run --manifest-path native/Cargo.toml
cargo test --manifest-path native/Cargo.toml
cargo build --release --manifest-path native/Cargo.toml
\`\`\`

The experiment is successful only if it produces a materially smaller,
reliable release build without dropping current functionality. Keep the
production Python build available until feature parity and real
Windows/macOS/Linux testing are demonstrated.

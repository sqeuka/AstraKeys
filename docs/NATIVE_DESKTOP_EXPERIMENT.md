# AstraKeys native desktop shell — experiment

This is a non-production Rust + Slint desktop preview. It measures a possible
long-term replacement for the Python/PyQt packaging stack without replacing
the current production application.

## Current implementation

- Cross-platform Slint shell with the black/gold design direction.
- Rust note-notation, timed-event, playback-scheduling, and trainer domain core.
- Local playlist UI with add, edit, rename, select, and remove operations.
- First-run read-only import of the existing desktop \`playlist.json\`.
- Compatible \`name\`/\`content\` storage under a separate
  \`AstraKeys-Native-Preview\` data folder.
- Atomic persistence and failure handling that leaves the production playlist
  untouched and preserves unsaved editor text after failed operations.
- Dedicated native Trainer workspace that loads the selected playlist song,
  shows the current/upcoming notes and live accuracy/progress/rhythm counters.
- Focused, in-window keyboard scoring with Ctrl/Shift/Alt handling.
- Separate hold-duration accuracy for timed notes, with a ±15% target-duration
  tolerance and feedback for holds that are too short or too long.
- Input-state cleanup when the practice area loses focus; this is not a global
  keyboard hook and only receives key events while its practice area has focus.

## Isolation and limitations

The native preview never writes to the production \`AstraKeys/playlist.json\`.
It copies the file once into \`AstraKeys-Native-Preview/playlist.json\`; all
subsequent mutations are confined to that preview copy.

This is not yet a production replacement. Global/background keyboard input,
MIDI device I/O, audio output, playback orchestration, full editor workflows,
MIDI conversion, and update support are still missing. The in-window Trainer
scores key/modifier correctness, relative onset timing, and timed-note hold
duration; hold scores are discarded when the practice area loses focus.
The Python/PyQt application remains the only complete production application.

## Build

Install the stable Rust toolchain, then run:

\`\`\`sh
cargo run --manifest-path native/Cargo.toml
cargo test --manifest-path native/Cargo.toml
cargo build --release --manifest-path native/Cargo.toml
\`\`\`

The preview uses Slint 1.19.1 with the Winit backend and software renderer.
Slint attribution is documented in \`native/README.md\`, alongside its
royalty-free desktop application license reference.

Migration remains incremental: preserve notation and timing compatibility,
port a global keyboard adapter plus MIDI/audio and playback orchestration behind
explicit platform interfaces, then validate real Windows/macOS/Linux playback
and feature parity before a release replacement is promoted to production.

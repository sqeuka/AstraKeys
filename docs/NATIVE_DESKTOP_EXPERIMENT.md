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
- Native no-pedal playback for ordinary notes/chords and timed notation, sent
  through Enigo after a three-second countdown; tempo is adjustable from
  40–300 BPM in 5 BPM steps, and Stop cancels and releases keys.
- Built-in synth audio preview through CPAL on the default audio device, with
  preallocated callback buffers, lock-free command dispatch and a cancellable
  frame-clock scheduler.
- Standard MIDI import (.mid/.midi/.kar) into timed notation on a 0.1 ms grid,
  with tempo-map timing, simultaneous notes and extended Ctrl-range key mapping.
  Percussion is filtered by default; sustain CC64 is ignored by default.
- Standard MIDI export from saved notation, preserving chord timing and explicit
  timed-note press/release durations.

## Isolation and limitations

The native preview never writes to the production \`AstraKeys/playlist.json\`.
It copies the file once into \`AstraKeys-Native-Preview/playlist.json\`; all
subsequent mutations are confined to that preview copy.

This is not yet a production replacement. Global/background keyboard input,
global hotkeys, pedal-bound playback, MIDI device I/O, sample-based piano
instruments, audio/video transcription, sustain-pedal import options, transpose
support, and update support are still missing. Standard MIDI import and export are available in the Converter workspace.
Standard MIDI export is available from the Converter workspace. Player
playback currently supports no-pedal mode only. Keyboard output uses Enigo's
default Linux X11 backend; Linux Wayland is not enabled. macOS may require
Accessibility permission, and Windows UIPI can block input into a higher-
integrity target application.

The in-window Trainer scores key/modifier correctness, relative onset timing,
and timed-note hold duration; hold scores are discarded when the practice area
loses focus. The Python/PyQt application remains the only complete production
application.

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

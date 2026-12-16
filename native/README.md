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
- Trainer supports one-based inclusive note ranges (or all notes) for focused
  practice; restart preserves the last valid range, invalid draft input reverts
  safely, and mistake entries retain their original full-song note positions.
  Timed-note hold targets are preserved when a fragment is selected.
- Trainer pause/resume preserves the current note and accumulated scores while
  clearing partial chords and held-key state; key-up events from before a pause
  cannot be mistaken for new hold-duration measurements after resume.
- Scores key presses from the focused in-window practice area, including
  Ctrl/Shift/Alt requirements and shifted symbols.
- Provides opt-in global keyboard capture for the Trainer and pedal-driven Player.
  Recognized piano keys are forwarded to the Trainer; while pedal playback is
  active, the default pedal keys (-, =, [, ]) are routed as pedal edges instead.
  The OS key events are not suppressed, so the target game still receives them.
- Measures key hold duration for timed notes, with a ±15% target tolerance and
  separate too-short/too-long feedback.
- Records wrong keys, wrong modifiers, early/late rhythm and inaccurate holds
  with the original song position plus expected and actual input values, even
  when training starts from a selected fragment.
- Shows a completed-session summary with note progress, accuracy, rhythm and
  hold scores; the full mistake history remains scrollable.
- Offers inline-text, brief translucent-flash, and silent immediate feedback
  modes. The flash uses a user-entered six-digit HEX color. Detailed mistakes
  stay hidden until the session ends and are then shown in the final report.
- Persists the feedback mode and normalized HEX flash color atomically in
  preview-only `trainer_settings.json`. A legacy sidecar is imported once when
  present; settings and playlist data remain separate from the production app.
- On Windows, offers a separate always-on-top Trainer quick view while
  global input is enabled. It shows the current note, active modifier group,
  upcoming notes, and progress; it is created as non-activating and positioned
  in the upper-right of its monitor. Text mode mirrors the immediate feedback
  message, flash mode mirrors the configured brief color flash, and silent mode
  stays quiet. It hides when global input is disabled, the Trainer workspace is
  left, or the session completes. macOS and Linux continue to use the in-window
  Trainer until equivalent focus-safe native overlay behavior is validated.
- Clears incomplete chord and held-key state when the practice area loses focus.
- Provides a CPAL built-in synth audio preview through the default output device,
  using the Rust block synthesizer with preallocated callback buffers and a
  lock-free command queue.
- Provides no-pedal playback for ordinary notes/chords and timed notation, with a
  three-second focus-switch countdown, adjustable 40–300 BPM tempo (5 BPM steps),
  and a Stop control.
- Ordinary keyboard playback supports inline `Transpose by: ±N` markers as
  absolute in-game transpose targets. It taps the required Up/Down steps and
  restores the starting transpose on completion, cancellation, or error.
  Targets are bounded to ±127 steps. Transpose markers inside timed notation
  and transpose-aware built-in synth playback are not yet supported.
- Provides pedal-driven playback that follows source note-edge order: pedal-down
  triggers note presses and pedal-up triggers note releases. Recorded timestamps,
  speed and BPM are ignored in this mode, and the BPM controls are hidden.
  Pedal keys can be edited in Player as a space-separated list and reset to
  - = [ ]. The settings are atomically saved in preview-only pedal_settings.json;
  the legacy per-user file is imported once if the preview settings do not exist.
  A queued edge buffer preserves quick pedal taps and waits until all configured
  physical pedal keys are released before raising the pedal. Stop/error cleanup
  releases all active output keys.
- Imports Standard MIDI/KAR files while preserving tempo-map timing and note
  durations on a 0.1 ms grid by default. The low-level Rust import API keeps
  drums and sustain off by default; the native Converter UI mirrors the Python
  dialog defaults (drums off, sustain CC64 on). CC64 is tracked per channel and
  CC120/121/123 follow the desktop converter's note-release semantics.
- Ports the desktop MIDI conversion controls: BPM and subdivisions for optional
  onset quantization, chord grouping and maximum chord size, rests, tokens per
  line, minimum velocity and duration filters, plus full/fold/drop keyboard
  range modes. Exact-millisecond and 0.1 ms timed modes preserve individual note
  releases; BPM-grid mode intentionally produces untimed keyboard notation.
  Line wrapping applies to all modes and timing uses Python-compatible
  ties-to-even rounding. MIDI 97 maps to the standard shifted key; the high Ctrl
  extension begins at MIDI 98.
- Converter preferences are migrated once from the desktop `converter_settings.json`
  and then saved atomically to the isolated `AstraKeys-Native-Preview` folder.
  BPM, subdivision, chord, range, filter, drum, sustain and timing-mode choices
  survive restarts without writing to production settings.
- Exports saved songs as Standard MIDI files, preserving chord simultaneity and
  explicit timed-note durations; exports live in a separate preview folder and
  never alter the production playlist.

## Still not implemented

This is not a production replacement. Global keyboard capture is opt-in and
works through the platform hook on Windows, macOS (Accessibility permission may
be required), and Linux/X11. Linux Wayland global capture is not supported by
this listener. The floating Trainer quick view is currently Windows-only;
macOS and Linux use the in-window Trainer. Global hotkeys, MIDI device I/O,
sample-based piano instruments,
audio/video transcription, transpose markers inside timed notation,
transpose-aware built-in synth playback, and release/update workflows are still
missing.
Standard MIDI import (.mid/.midi/.kar) and export are implemented.
The Player supports experimental pedal and no-pedal keyboard playback plus a
built-in synth audio preview. The synth is not a sampled piano instrument and
does not send MIDI to external devices.

Keyboard output currently uses Enigo's default Linux X11 backend; Linux Wayland
output is not enabled. Global keyboard capture uses rdev and is disabled until
the user enables the Trainer's Global input control or starts pedal playback.
After first activation the OS hook remains installed until the preview exits,
but events are forwarded only while one of those features is active. In pedal
mode the four default pedal keys are observed without suppressing their OS events.
macOS may require Accessibility
permission; Linux capture requires an X11/XRecord session and is not supported
on Wayland. Windows User Interface Privilege Isolation (UIPI) can block keyboard
output into a higher-integrity target application when AstraKeys is not running
at the same privilege level.
See the Enigo platform and permissions notes:
https://docs.rs/crate/enigo/0.6.1

The production Python/PyQt app remains the only complete application.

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

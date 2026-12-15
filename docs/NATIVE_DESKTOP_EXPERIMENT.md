# AstraKeys native desktop shell — experiment

This is a non-production Rust + Slint prototype for evaluating a smaller
cross-platform desktop architecture. It does not replace the Python/PyQt
production application, overwrite its playlist, or write native-preview changes
back into production user data.

## Implemented preview features

The maintained feature inventory, known limitations, platform permissions, and
build instructions live in [`native/README.md`](../native/README.md). That file
is the canonical source so this document does not drift from the implementation.

At a high level, the preview currently includes:

- A Rust + Slint desktop shell and a platform-independent notation/playback core.
- An isolated, compatible playlist copy with add/edit/rename/remove operations.
- A native Trainer with note-range practice, modifier/chord checking, relative
  rhythm and timed hold scoring, pause/resume, mistake history, selectable
  feedback, and opt-in global keyboard input.
- Player support for no-pedal and pedal-driven keyboard playback, adjustable
  tempo, stop/cancellation cleanup, and a built-in synth audio preview.
- Standard MIDI/KAR import and Standard MIDI export.
- Separate preview-only persistence for playlist data, pedal-key settings, and
  Trainer feedback preferences.

## Safety and migration boundary

The prototype stores its editable playlist and settings under the separate
`AstraKeys-Native-Preview` data folder. Existing production files remain
read-only. Keep the existing Python/PyQt application and release workflow
available until feature parity, package verification, and real hardware tests
on Windows, macOS, and Linux are complete.

Global input and keyboard output have platform restrictions. In particular,
Linux global input/output support is limited to X11 in the current adapter;
macOS may require Accessibility permission, and Windows UIPI can block output
into a higher-integrity target application. See `native/README.md` for details.

## Build and test

Install the stable Rust toolchain, then run:

```sh
cargo run --manifest-path native/Cargo.toml
cargo test --manifest-path native/Cargo.toml
cargo build --release --manifest-path native/Cargo.toml
```

The prototype is not a production replacement until the platform builds,
package behavior, feature parity, and real Windows/macOS/Linux playback have
been verified.

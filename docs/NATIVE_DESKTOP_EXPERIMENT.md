# Native desktop experiment

## Why a separate native prototype exists

The production desktop app currently packages Python, PyQt6, and platform/device
libraries with Nuitka. The Full build also contains Qt WebEngine's Chromium
runtime. This experiment evaluates a different packaging architecture without
changing the production release or user-data formats.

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

## Migration rule

This is not a replacement for the existing application. It has no production
playback, keyboard injection, MIDI, trainer, editor, converter, persistence, or
update support.

Any migration must be incremental:

1. Reproduce the current note notation and timed-event semantics in a tested
   Rust core, using existing Python fixtures as compatibility vectors.
2. Implement native keyboard and MIDI adapters behind explicit platform
   interfaces.
3. Rebuild the playlist/player first and validate timing against the current
   Python engine.
4. Port trainer, editor, and converter only after import/export and user-data
   compatibility tests pass.
5. Keep the existing Python build available until native feature parity and
   real Windows/macOS/Linux testing are demonstrated.

The experiment is successful only if it produces a materially smaller,
reliable release build without dropping current functionality.

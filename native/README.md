# AstraKeys native desktop shell — experiment

This is a non-production prototype exploring a Rust + Slint desktop shell as a
possible long-term replacement for the Python/PyQt packaging stack.

It is deliberately isolated from the production application:

- It does not import, migrate, or modify AstraKeys user data.
- It does not send keyboard events, open MIDI ports, or run playback.
- Its three demo songs are hard-coded visual placeholders.
- The Python/PyQt app remains the only production desktop application.

## Build

Install the stable Rust toolchain, then run:

```sh
cargo run --manifest-path native/Cargo.toml
cargo test --manifest-path native/Cargo.toml
cargo build --release --manifest-path native/Cargo.toml
```

The prototype uses Slint 1.19.1 with the Winit backend and software renderer.
The intended comparison is the actual stripped release executable size on
Windows, Linux, and macOS—not an estimate from crate sizes.

Slint attribution is shown in the About/status area, in line with its
royalty-free desktop application license. See the Slint license terms:
https://www.slint.dev/agreements/slint-royalty-free-license.pdf

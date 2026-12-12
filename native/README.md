# Native desktop migration

This isolated migration prototype is not the shipped AstraKeys app and does not replace v1.5.7.

## Direction
- Rust owns note-domain logic, timing, input/output adapters and playback.
- Tauri hosts the UI in the operating system WebView: WebView2 on Windows, WKWebView on macOS, WebKitGTK on Linux.
- Static HTML/CSS/JavaScript is used for the UI; no Node runtime is shipped.
- The current Python/Qt app remains production until the replacement reaches tested feature parity.

## First vertical slice
A small Tauri shell and Rust notation preview validate the build/runtime footprint and establish the native core boundary. This does not claim playback, MIDI or trainer parity.

## Migration order
1. Note parsing and modifier semantics with shared golden fixtures.
2. Keyboard input/output and pedal state, starting with Windows.
3. Timed event scheduling and deterministic playback tests.
4. MIDI import/export and audio output.
5. Trainer session, then editor and playlist persistence.
6. Windows Full/Lite releases; retain current macOS/Linux builds until native ports are tested.

Do not delete Python modules, change the stable release workflow, or migrate user data until feature parity and migration tests pass.

# Native desktop migration

This isolated migration prototype is not the shipped AstraKeys app and does not replace v1.5.7.

## Direction
- Rust owns note-domain logic, timing, input/output adapters and playback.
- Tauri hosts the UI in the operating system WebView: WebView2 on Windows, WKWebView on macOS, WebKitGTK on Linux.
- Static HTML/CSS/JavaScript is used for the UI; no Node runtime is shipped.
- The current Python/Qt app remains production until the replacement reaches tested feature parity.
- The first Windows platform adapter uses Win32 `SendInput` and `VkKeyScanExW` for active-layout mapping; Tauri exposes key-down, key-up, release-all and backend capability commands. It is not yet a complete global input listener or game-window targeting implementation.

## First vertical slice
A Tauri shell and Rust notation preview validate the build/runtime footprint and establish the native core boundary. The independent Rust core now handles untimed notation, timed-note anchors, press/release pairing, interpolation, implicit release generation, grid timing, Ctrl markers and construction of speed-adjusted playback deadlines. The desktop preview can display parsed timed events and the resulting schedule. This still does not claim real keyboard output, pedal polling, MIDI I/O or trainer parity.

## Migration order
1. Note parsing and modifier semantics with shared golden fixtures.
2. Keyboard input/output and pedal state, starting with Windows.
3. Timed event scheduling and deterministic playback tests.
4. MIDI import/export and audio output.
5. Trainer session, then editor and playlist persistence.
6. Windows Full/Lite releases; retain current macOS/Linux builds until native ports are tested.

Do not delete Python modules, change the stable release workflow, or migrate user data until feature parity and migration tests pass.


## First Windows size measurement

The first optimized Windows x64 prototype build completed on 2026-12-12:

- Executable: `astrakeys-native.exe`
- Size: **2,942,976 bytes (2.81 MiB)**
- SHA-256: `b5c7299bcb08455a1ef512b649b65dd548e4240d03d96187bfd57af29ab1fa2c`

This is the Rust/Tauri shell plus the current notation preview. It is not feature-equivalent to AstraKeys 1.5.7. The executable does **not** bundle the WebView2 Evergreen Runtime; Windows must have that system runtime installed. A public installer will need a runtime-detection/bootstrap step before this packaging can be used broadly.

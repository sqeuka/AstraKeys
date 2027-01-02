# Changelog

## Unreleased

- Preserve synthetic Ctrl ownership when a key-up fails; retry via the controller's held-key ledger on pedal-up and Stop/shutdown, clearing bot state only after the controller confirms successful release.

- Add a dense Timed Notes regression test proving no-pedal playback follows recorded timestamps at the selected speed without inserting BPM intervals.

- Anchor no-pedal BPM playback to planned note-start deadlines to prevent cumulative tempo drift from per-note UI and dispatch overhead.
- Prevent playlist backup snapshots from overwriting one another when created within the same second; stage backup files and publish them atomically.
- Detect duplicate hotkey assignments independent of case and modifier order, reject conflicting captures/saves, and restore safe defaults for conflicting persisted settings.
- Cancelled Add Song dialogs now leave the draft and playlist untouched; invalid saved playlist rows are skipped instead of aborting the entire load.
- Make bulk imports roll back the playlist for unexpected storage exceptions, and commit converted MIDI songs before changing the active track.
- Flush the note-list debounce before saving edits, preserve selected-note tracking while notes are inserted, detect timed notation entered in the editor, and reject marker-only timed songs.
- Restore the previous current-song cursor and progress when saving an edited song fails; pass the application translator into the notes editor.
- Make the Python MIDI writer round half-ticks exactly like the Rust writer, preserving identical note timing across native and fallback builds.
- Reject non-boolean conversion flags and validate conversion options before opening a MIDI file.
- Guarantee timed playback key-release and transport cleanup even when closing the native precision timer fails; log the timer error without skipping final release.

- Treat MIDI note-off failures as playback-output failures; keep note references active until the driver accepts the release, and retain failed pitches from partial all-notes-off operations for retry.
- Keep application note state active when a keyboard key-up fails; retry MIDI-wide and controller-owned key releases during global cleanup rather than silently clearing them.
- Treat a failed synthetic Shift key-up as a fatal playback-output error; retry the tracked modifier during global cleanup rather than silently continuing with Shift held.
- Retain Roblox-focused controller key-down records when a key-up fails, and retry those exact key-ups during subsequent controller cleanup.
- Make global release-all request cleanup of every controller-owned injected key, including temporary modifiers that are no longer in the active-note map.
- Pin the Windows release compiler to Nuitka 4.4.4, the current stable hotfix line, instead of building with the older 4.4 release.
- Track left and right Ctrl, Shift and Alt independently so releasing one side cannot clear a modifier that is still physically held on the other side.
- Treat keyboard, MIDI and audio note-on failures as fatal playback-output errors; stop the transport and release active notes instead of continuing as if a note was emitted.
- Abort Timed Notes chord dispatch when Ctrl cannot be held; never fall through and send the chord as unmodified notes.
- Send best-effort key-up after a failed note or modifier press to prevent partial key-down failures from leaving stuck keys.
- Recheck Roblox foreground focus after each key press and undo the press if focus changed during dispatch; stop rather than continuing into another app.
- Keep recording previews focus-safe: do not activate or steal focus from Roblox, and return a failed result when the playback worker cannot start.
- Propagate targeted Roblox keyboard failures to the playback engine instead of swallowing them as successful note presses; stop and release held notes when focus is lost.
- Release temporary Shift/Ctrl modifiers in guaranteed cleanup paths when a chord dispatch fails, avoiding unmodified or shifted phantom notes.
- Mark the legacy HWND PostMessage controller as unsupported for background playback; do not present its unreliable messages as a working Roblox input mode.
- Keep the text-playback pedal wait active until the actual pedal-up edge; a held pedal is not a cancellation signal, and a fast release/repress cycle is detected by its generation change.
- Serialize playlist replacement with final key dispatch so an old chord cannot start after a new track selection completes; clear stale Freeze, Restart, Skip and force-release state on track change.
- Stop the active text or Timed Notes worker when a different playlist song is selected; release the old chord, reset the transport cursor and resume from the selected song's beginning when playback was active.
- Keep pedal-driven chords atomic in randomized mode: the physical pedal is the timing authority, so random per-key start offsets no longer split a chord or leave partial notes when the pedal is released.
- Remove the automatic ten-second key-release timer from pedal-driven text playback; pedal-up, Stop, song changes and mode changes now control release.
- Reduce Timed Notes pedal-edge polling from 10 ms to 2 ms so physical pedal presses and releases are observed sooner without changing MIDI note timing.

- Simplify the player screen: collapse note entry by default, group playlist management and secondary playback actions into menus, and make Play/Stop controls explicit.
- Reduce the visible theme selector to three curated palettes: Original, Graphite and Light.
- Add an opt-in Windows Roblox-only output mode that uses the normal keyboard input path only while the verified Roblox window is focused; playback stops rather than sending notes to another foreground app.
- Suppress physical pedal-key events at the Windows keyboard hook so the pedal's own key cannot momentarily trigger a Roblox piano note; injected AstraKeys note events are exempt from the filter.
- Stop text-song playback and release held notes immediately when the targeted Roblox window disappears, instead of retrying against the wrong foreground app.
- Make pedal/automatic mode changes take effect during active text songs and Timed Notes; release the current chord safely and rebuild the remaining schedule from the next unplayed event.
- Treat the selected mode as authoritative: a physically held pedal no longer overrides automatic BPM playback, and a pedal-up race cannot silently skip a note.
- Keep the pedal state synchronized with physical input during both playback and idle, route Stop through the same pedal-edge handler, and synchronize the checkbox and BPM controls from one state.
- Add regression tests for switching in both directions, randomized note starts, held-key cleanup, pedal watchdog recovery and Stop-state reset.

## 1.6.0

- Preserve converted MIDI note-on/note-off positions with a 1-microsecond notation grid; continue reading legacy 0.1-millisecond `g` playlists.
- Group simultaneous converted note events into chord dispatches so all notes in one chord share one delay origin instead of creating independent delay cycles for each note.
- Preserve source order when simultaneous notes require different modifiers, and release same-time key groups together.
- In pedal-driven Timed Notes, discard MIDI note-off events and note durations; keep each same-time note-on group held as a chord until pedal-up, then wait for the next pedal-down.
- Guard regular and randomized pedal note dispatch against stale pedal generations so a fast pedal transition cannot start a note in the wrong cycle.
- Add regression coverage for microsecond high-PPQN MIDI round-trips, legacy notation compatibility, Ctrl ordering, pedal-driven chord grouping and pedal-cycle transitions.

- Publish Windows Full and Lite as separate downloads, each with a SHA-256 checksum and build manifest.
## 1.5.9


- Move Standard MIDI File import and export into the native Rust core, retaining multi-track tempo maps, SMPTE timing, running status, sustain pedal and controller handling; source runs retain a standard-library fallback.
- Switch MIDI device output to python-rtmidi directly and remove Mido and MIDIUtil from runtime dependencies.
- Replace requests with a standard-library HTTP client and remove the unused requests/urllib3 dependency stack and bundled certifi data.
- Exclude unused Qt WebEngine DevTools resources from packages while preserving the browser resources required by Full.
- Reduce package sizes versus v1.5.8 by approximately 1.3 MiB per Windows edition, 1.6 MiB per Linux edition, 12.8 MiB for macOS Full and 1.7 MiB for macOS Lite.

## 1.5.8

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.7

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.6

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.5

- Normalize bulk-import deduplication across letter case and whitespace; display result summaries and file errors with real line breaks.
- Harden user palette registration: reject malformed color values and prevent custom themes from overwriting built-in palettes.
- Initialize the playback start cursor when a VP Sheets song becomes the first local playlist entry, and reuse the atomic playlist commit path.
- Add rhythm scoring to the trainer and a Piano Roll composition editor with standard MIDI export and direct playlist insertion.
- Fix trainer rhythm scoring so the first correct note establishes a timing baseline instead of being counted as an automatic perfect hit.
- Show practice accuracy as undefined until the learner makes an attempt.
- Fall back to a standard Windows waitable timer when high-resolution timer creation is unavailable.
- Use the precision deadline waiter for ordinary text-song timing as well as timed recordings, with cancellation-aware short slices and a final 2 ms precision window.
- Close native timing resources only after managed playback workers have exited.
- Clarify that the Android companion is attached to the latest public GitHub Release rather than pinning documentation to an old version.
- Extract release checking, download verification and restart orchestration into platform, worker and UI modules; preserve the existing BotGUI update methods as compatibility delegates.
- Restrict automatic self-update to recognized Windows Full/Lite executables, validate staging and target filenames, and show localized guidance on macOS/Linux.
- Move the community catalogue and VP Sheets import flow into a GUI-thread controller, and move bulk collection import into the local playlist controller.
- Make playlist add, remove, rename, reorder and bulk-import mutations roll back when atomic persistence fails; do not stop active playback before a requested removal is safely saved.
- Extract cached note-preview rendering into its own UI module and test timed-note previews, transpose markers, cursor caching and HTML escaping.
- Simplify the title bar with palette and overflow menus, combine player metadata into one compact status strip, and replace blinking recording animation with a stable recording indicator.
- Localize bulk-import results and file-error summaries in Russian and English.
- Extract the palette catalog and stylesheet engine into a Qt-independent module, validate custom theme registration and color handling, and consolidate duplicate menu styles.

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.4

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.3

- Add a shared event timeline for timed playback and expand regression coverage for note scheduling.
- Make Windows piano input follow physical keyboard keys across Russian and English layouts; keep press/release pairs matched when modifier state changes.
- Improve Android permission onboarding and make first playback startup safer.
- Present VP Sheets imports as a clean title list and focus searches on the selected title field.
- Add bounded, sanitized `.log` / `.txt` attachments to bug reports, with credential and local-path redaction.
- Update repository, catalogue, issue and release links to the canonical `sqeuka/AstraKeys` location.
- Add feedback automation that groups incoming issues and suggestions into batches of three.

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.2

- Paginate the recording editor in 500-note pages and cache note-pair indexes between page changes, so large recordings do not create a huge widget list or repeatedly rebuild event pairs.
- Preserve legacy recording note durations up to the supported 24-hour limit instead of truncating long notes at one minute.

- Rework recording capture to be thread-safe and finalize real press/release pairs at stop time, including repeated and still-held notes.
- Add a pair-aware recording editor: edit the note key and start time, preserve note duration, delete both press/release events together, quantize without changing note lengths, undo/redo, preview, save changes in place, or save a separate copy.
- Save recording JSON and its index atomically, roll back failed edits, normalize damaged legacy index entries, and use unique case-insensitive recording names.
- Fix recording ZIP export so its archive layout round-trips through the built-in importer; skip unsafe paths and unrelated temporary files.
- Add a one-click in-app bug report shortcut (Ctrl+Shift+B) that opens a prefilled public GitHub issue; diagnostics are optional and limited to app/system versions and feature availability.
- Keep only Russian and English UI translations, align translation keys and placeholders, and localize bulk-import progress.
- Skip oversized application icons during packaging; the icon must not exceed 20 MB.
- Improve recording management with case-insensitive search, shown/total count, batched rendering, responsive selection, and rollback when index updates fail.

- Normalize blank or missing legacy playlist titles so search, rename and duplicate-name handling remain safe.

- Keep local search results synchronized after manual add, VP Sheets import, delete and rename; preserve the selected song when deleting or reordering, stop playback when deleting the active song, and persist drag order.

- Add debounced, case-insensitive local playlist title search with a live shown/total count; pause drag reordering while the list is filtered.

- Speed up large playlist imports by allocating duplicate titles incrementally and batching the playlist widget refresh.

- Handle MIDI All Notes Off, All Sound Off and Reset All Controllers so sustained notes close at the correct event time.

- Harden EXE updates: validate the release asset size, cap downloads, and remove partial files after failed or cancelled transfers.

- Add an optional exact-time MIDI conversion mode that preserves individual note starts and releases without running grid quantization.
- Add optional MIDI sustain-pedal (CC64) handling; keep legacy note-off behavior as the default and respect pedal events in audio-transcription MIDI output.
- Verify the ByteDance piano checkpoint against its pinned SHA-256 digest and exact file size before use; cache successful verification for the current process.
- Fix timed-note editor navigation so the note list excludes release events and playback can start directly at the selected note.
- Use monotonic clocks for recording and playback timing, and scope Ctrl to the note-on event during timed playback.
- Add regression tests for exact MIDI timing, overlapping repeated notes, sustain-pedal behavior, checkpoint integrity and timed-note seeking.

- Repair VP Sheets imports when song titles contain transpose prefixes or partial Markdown emphasis; clean the playlist title and move transpose into the note stream.
- Prefer actual sheet/editor/API data over selected page text so a song heading is not imported as a sequence of playable keys.
- Add a direct search bar and focused title search to the embedded VP Sheets browser, while keeping an external-browser fallback.
- Add a note editor with a clickable note list for choosing the playback start position.
- Add a themed, pausable and cancellable update progress window with checksum verification.
- Match the native Windows title bar to the selected application theme.
- Show F6 freeze and play-with-mistakes controls in Lite; streamline pedal/BPM controls, remove Initial Transpose and remove the Check Updates option.
- Add separate AstraKeys Full and Lite Windows executables. Lite excludes Qt WebEngine and uses a simpler game-focused interface.
- Keep local playlists, playback, speed and transpose controls, pedal/auto-play settings, the app-following notes overlay, external VP Sheets import and automatic updates in Lite.
- Keep advanced recording, recording history, MIDI tools, the converter and the shared community catalogue in Full.
- Improve VP Sheets import: strip song and artist labels, recognize `trans:`, `trans`, `transpose`, and other words containing `trans`, and apply early transpose instructions before the first note.
- Let the floating notes overlay follow a selected open Windows application and dock to one of its four corners.
- Add edition- and version-aware update selection, automatic same-edition updates, and mandatory SHA-256 verification before replacing the running executable.
- Publish both editions, checksums and per-edition build manifests in one release.

- Include the native Android companion as one APK alongside the Windows Full and Lite builds in this release.
## 1.5.1

- Release build for AstraKeys v1.5.1.


## 1.5.0

- Release build for AstraKeys v1.5.0.


## 1.4.9

- Release build for AstraKeys v1.4.9.


## 1.4.8

- Release build for AstraKeys v1.4.8.


## 1.4.7

- Keep BPM controls limited to no-pedal playback. BPM now sets the interval between notes; notes are released after a short tap instead of being held for a full beat.
- Remove the obsolete automatic-hold timer and retain pedal-controlled note duration only in pedal mode.
- Make the embedded VP Sheets browser more reliable with JavaScript/local storage, a normalized browser user agent and an automatic external-browser fallback if the embedded page fails.
- Retry the AstraKeys community catalogue through public CDN mirrors and clearly distinguish its approved-song list from VP Sheets.
- Prefer GitHub's public Releases Atom feed for update checks, verify EXE downloads against SHA-256 sidecars and cache release metadata to avoid REST API rate limits.
- Fix the same-version release workflow so it can safely replace the existing v1.4.7 assets after a successful Windows build.


## 1.4.6

- Release build for AstraKeys v1.4.6.


## 1.4.5

- Add a public, shared community song catalogue with on-demand refresh and search.
- Allow users to submit local songs for review; only maintainer-approved, rights-confirmed submissions are published.
- Keep local playlists isolated from the shared catalogue and preserve VP Sheets search/import.


## 1.4.4

- Release build for AstraKeys v1.4.4.


## 1.4.3

- Release build for AstraKeys v1.4.3.


## 1.4.2

- Release build for AstraKeys v1.4.2.


## 1.4.0

- Integrate AstraConv into AstraKeys as a built-in MIDI-to-Roblox keyboard converter.
- Add MIDI/KAR parsing with tempo-map support, chord grouping, rhythm quantization and pitch-range handling.
- Add note filters, pause markers, chord-size limits, output formatting and direct import into the AstraKeys playlist.
- Preserve the original AstraConv keyboard layout and extended-range Ctrl markers.
- Add optional audio/video transcription through Transkun or ByteDance with FFmpeg; neural backends and model weights are not bundled in the standard EXE.
- Store converter preferences alongside other AstraKeys user data in AppData.
- Add isolated regression tests for MIDI reading, tempo changes, quantization, chord trimming and output tokens.


- Replace the PyInstaller one-file packer with Nuitka native compilation for the Windows x64 executable.
- Keep the EXE self-contained and independent of the Python installation on the target computer.
- Detect Nuitka-built applications correctly so AppData paths and self-updates continue to work.
- Verify the packaged executable can load PyQt6, audio, MIDI, keyboard input, Windows APIs, and the modular core.
- Add optional Authenticode signing through protected GitHub repository secrets.
- Publish releases automatically for matching semantic-version tags after the Windows build and smoke test pass.
- Generate a GitHub build-provenance attestation and publish the EXE, SHA-256 checksum, and build manifest.

- Extract note parsing, key mapping and transposition helpers into `astrakeys_core/notes.py`.
- Extract safe recording archive validation into `astrakeys_core/recordings.py`.
- Extract MIDI export event conversion into `astrakeys_core/midi.py`.
- Extract deterministic stereo synthesis into `astrakeys_core/audio.py`.
- Add isolated unit tests for MIDI timing, legacy recording import and generated audio samples.
- Build the Windows executable through a dedicated, repeatable Nuitka compiler script.
- Stamp the EXE with the application version and product metadata shown in Windows file properties.
- Run a self-test against the packaged EXE before the build can be published.
- Publish a build manifest and SHA-256 checksum with every Windows build.
- Generate the README version badge and release summary from `CURRENT_VERSION` and this changelog.

## 1.3.2

- Store settings, playlists, recordings, logs, and backups in the user's AppData directory.
- Migrate existing user data from the application directory without deleting the originals.
- Validate recording ZIP archives before importing; reject unsafe paths and oversized archives.
- Prevent imported recordings from overwriting existing files.
- Fix duplicate release events and partial-chord matching in timed notation.
- Restore the missing ampersand key mapping.
- Restrict self-updates to packaged EXE builds and verify GitHub SHA-256 asset digests when provided.
- Add automated regression tests and dependency manifests.

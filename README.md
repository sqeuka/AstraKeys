<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0a0a0a,40:1a1a1a,70:2b2418,100:d4af37&height=220&section=header&text=AstraKeys&fontSize=96&fontColor=d4af37&fontAlignY=38&fontFamily=Georgia&desc=Automatic%20pianist%20for%20Roblox&descAlignY=62&descSize=17&descColor=a8a8a8&animation=fadeIn" width="100%"/>

<br>

**✨ Play · Convert · Record · Edit · Export ✨**

<sub>English / Русский</sub>

<br><br>

<a href="https://github.com/sqeuka/AstraKeys/releases/latest">
  <img src="https://img.shields.io/badge/⬇_Download_Full_%2F_Lite-d4af37?style=for-the-badge&labelColor=0a0a0a&logo=windows&logoColor=d4af37" alt="Download AstraKeys Full or Lite from Releases">
</a>
<a href="#-quick-start">
  <img src="https://img.shields.io/badge/⚡_Quick_Start-5cb85c?style=for-the-badge&labelColor=0a0a0a" alt="Quick start">
</a>
<a href="#-preview">
  <img src="https://img.shields.io/badge/▶_Watch_Demo-8a8a8a?style=for-the-badge&labelColor=0a0a0a" alt="Watch demo">
</a>
<a href="https://github.com/sqeuka/AstraKeys/issues/new/choose">
  <img src="https://img.shields.io/badge/🐛_Report_Bug_/_Suggest-e05a4d?style=for-the-badge&labelColor=0a0a0a" alt="Report a bug or suggest a feature">
</a>
<a href="https://github.com/sqeuka/AstraKeys/stargazers">
  <img src="https://img.shields.io/badge/⭐_Star-d4af37?style=for-the-badge&labelColor=0a0a0a" alt="Star on GitHub">
</a>

<br><br>

<sub>
<!-- ASTRAKEYS:VERSION:START -->
<img src="https://img.shields.io/badge/version-v1.6.0-d4af37?style=flat-square&labelColor=0a0a0a" alt="Version v1.6.0">
<!-- ASTRAKEYS:VERSION:END -->
<img src="https://img.shields.io/badge/Windows_10/11-0078D6?style=flat-square&logo=windows11&logoColor=white&labelColor=0a0a0a" alt="Windows 10/11">
<img src="https://img.shields.io/badge/Python_3.10+-3776AB?style=flat-square&logo=python&logoColor=white&labelColor=0a0a0a" alt="Python 3.10+">
<img src="https://img.shields.io/badge/MIT-5cb85c?style=flat-square&label=license&labelColor=0a0a0a" alt="MIT license">
<img src="https://img.shields.io/github/downloads/sqeuka/AstraKeys/total-d4af37?style=flat-square&label=downloads&labelColor=0a0a0a" alt="Total downloads">
<img src="https://img.shields.io/github/stars/sqeuka/AstraKeys?style=flat-square&label=stars&color=d4af37&labelColor=0a0a0a" alt="GitHub stars">
</sub>

</div>

<br>

> [!IMPORTANT]
> **Before you download — read this:**
> - This is roblox piano autoplayer, NOT script!
> - 🔒 **No telemetry.** Your local songs, settings and recordings stay on your PC unless you explicitly submit one. Opening the shared catalogue downloads its public song list from this repository. A submitted song appears in a public GitHub issue immediately; a maintainer reviews it before it is added to the catalogue. VP Sheets is loaded from its official website only when you open its browser.
> - 🛡 **Security checks.** Windows may warn about a new or unsigned EXE. Download only from the official Releases page and verify its SHA-256 checksum; see [FAQ](#-faq).
> - ⚠️ **Use at your own risk.** Автоматизация может нарушать ToS Roblox. Используй в соло-режимах и личных проектах. Подробнее — в [Disclaimer](#-disclaimer).

<br>

---

## 🖼 Preview

<div align="center">

<!-- TODO: заменить на реальный GIF/MP4 (10–15 сек, <10 МБ) -->
<img src="docs/screenshot_main.png" alt="AstraKeys main window preview" width="80%"/>

<sub><i>Open Roblox → choose a song → press Play</i></sub>

</div>

<br>

---

## 🆕 What's new

<!-- ASTRAKEYS:CHANGELOG:START -->
<p><strong>Current version: <code>v1.6.0</code></strong> · <a href="CHANGELOG.md">Full changelog</a></p>

### 🚧 Unreleased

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

### v1.6.0

- Preserve converted MIDI note-on/note-off positions with a 1-microsecond notation grid; continue reading legacy 0.1-millisecond `g` playlists.
- Group simultaneous converted note events into chord dispatches so all notes in one chord share one delay origin instead of creating independent delay cycles for each note.
- Preserve source order when simultaneous notes require different modifiers, and release same-time key groups together.
- In pedal-driven Timed Notes, discard MIDI note-off events and note durations; keep each same-time note-on group held as a chord until pedal-up, then wait for the next pedal-down.
- Guard regular and randomized pedal note dispatch against stale pedal generations so a fast pedal transition cannot start a note in the wrong cycle.
- Add regression coverage for microsecond high-PPQN MIDI round-trips, legacy notation compatibility, Ctrl ordering, pedal-driven chord grouping and pedal-cycle transitions.

- Publish Windows Full and Lite as separate downloads, each with a SHA-256 checksum and build manifest.
<!-- ASTRAKEYS:CHANGELOG:END -->

<br>

---

## 🎯 What is AstraKeys

**AstraKeys** — desktop-студия для Roblox Piano. **Windows 10/11 — единственная платформа, для которой сейчас публикуются готовые релизы Full и Lite.** Воспроизведение и запись нот, редактирование композиций и записей, работа с MIDI-устройствами, импорт/экспорт MIDI/KAR и преобразование в нотацию клавиатуры Roblox доступны в настольном приложении. Поддержка других платформ остаётся отдельным направлением разработки и не входит в текущие релизы.

Теперь в одном приложении доступны обе части проекта:
- 🎹 Плеер, запись, редактор и экспорт MIDI
- 🎼 Конвертер MIDI/KAR → Roblox Piano с квантованием, аккордами и фильтрами
- 🎧 Опциональное распознавание аудио/видео в MIDI через внешние нейросетевые backend

<br>

---

## 🌟 Features

<table>
<tr>
<td width="50%" valign="top">

### 🎵 Playback
- 📜 Локальный плейлист с импортом и экспортом
- 🌐 Общий каталог одобренных песен *(Full)*
- ☁️ Публикация выбранных локальных песен на проверку *(Full)*
- 🔎 VP Sheets: встроенный браузер *(Full)* или внешний браузер *(Lite)*
- ➕ Импорт открытой композиции *(Full)* или нот из буфера обмена *(Lite)*
- 🎹 Аккорды в Roblox-нотации
- 🎯 Защищённый Windows-ввод: ноты отправляются только при активном окне Roblox; воспроизведение останавливается при потере фокуса. Фоновый ввод в Roblox не поддерживается.
- 🎯 Два режима тайминга: детерминированное воспроизведение / рандомизированная humanization
- 🎚️ Скорость **0.5× – 2.0×**
- 🎼 Настройка **BPM** при игре без педали
- 🪟 Плавающее окно с нотами поверх выбранного приложения

### 📝 Recording *(Full only)*
- 🔴 Live-запись `F12`
- ✂️ Trim, concat, undo/redo
- 🎯 Квантизация `1/4` – `1/32`
- ⭐ Избранное, поиск, сортировка
- 📦 Import / export ZIP

</td>
<td width="50%" valign="top">

### 🎼 MIDI & Audio *(Full only)*
- 🎼 Встроенный **MIDI → Roblox-конвертер**
- 🔗 Квантование, умная группировка аккордов и фильтры
- 🎹 MIDI out для FreePiano / loopMIDI
- 💾 Экспорт `.mid`
- 🔊 Встроенный синтезатор *(ADSR)*
- 🎹 Playback **без педали** с настройкой BPM

### 🎨 Interface
- 🎨 **3 темы:** Original, Graphite и Light
- 🌍 Локализация **RU / EN / UK**
- 🪟 Плавающий overlay, который можно закрепить поверх выбранного приложения
- 📊 История прослушиваний *(Full)*
- 🔄 Авто-обновления в обеих редакциях

</td>
</tr>
</table>

### 🎓 Trainer and composition editor

- **Practice mode:** выбрать локальную песню, начальную ноту и длину упражнения; видеть текущие и следующие ноты/аккорды.
- Проверка правильных и ошибочных нажатий, прогресса и точности; для песен с явными временными метками доступна отдельная оценка относительного ритма.
- **Piano Roll:** визуальная клавиатура и сетка с шагом в четверть доли; добавление нот, аккорды через Ctrl-click, перемещение по времени и высоте, изменение длительности, undo/delete/clear.
- Сохранение созданной композиции в стандартный MIDI-файл `.mid` с выбранным BPM или добавление её непосредственно в локальный плейлист.

> Эти возможности описывают проверяемый исходный код текущей ветки. Содержимое публичного установщика определяется последним опубликованным релизом; CI-артефакты pull request не являются публичным релизом.

### Editions

| Feature | Full | Lite |
|:---|:---:|:---:|
| Local playlist and playback | ✓ | ✓ |
| VP Sheets | Embedded browser + direct import | System browser + clipboard import |
| Floating notes overlay over a selected app | ✓ | ✓ |
| Speed, transpose, pedal and auto-play controls | ✓ | ✓ |
| Automatic updates and Full/Lite selection | ✓ | ✓ |
| Recording, history, MIDI and converter | ✓ | — |
| Shared community catalogue | ✓ | — |

Lite is designed for comfortable gameplay. It keeps the local playlist, playback and essential settings visible while hiding secondary studio tools.

### 📱 Android companion (development-only; not in current releases)

- One APK only — there are no Android Full/Lite editions.
- Local MIDI/KAR import with tempo changes and sustain CC64 support.
- MP3/WAV import with offline spectral note estimation. Audio transcription is approximate, not a trained piano-recognition model.
- Playback speed from **0.1× to 5×**.
- Manual C2–C7 screen-key calibration with a movable marker; the pedal coordinate is configured separately.
- Timed note presses and releases, including overlapping notes and holds continued across Android gesture segments.
- Requires Android 8.0+ and the user to enable AstraKeys' Accessibility Service. The service sends touches only to user-calibrated coordinates; it does not read another app's content.

The Android module remains a separate development target in the repository. **The Android APK is not included in current public releases**: the official release workflow publishes Windows Full and Lite only. A separate Android CI build does not make the APK a supported public release. Android's simultaneous-gesture limit still applies; oversized chords are reported and excess notes are skipped rather than silently shifted.

<details>
<summary><b>📑 Full feature list</b></summary>

<br>

- 🎹 Точная эмуляция нажатий (`pynput`)
- 🎼 Timed format с абсолютными метками
- 🎼 Конвертация MIDI/KAR в Roblox-клавиши с сохранением темпа и группировкой аккордов
- 🌐 Встроенный браузер VP Sheets с поиском и импортом открытой композиции
- ☁️ Общий каталог AstraKeys: просмотр одобренных песен и публикация собственных композиций через проверку
- 📚 Большие пользовательские коллекции в ZIP/TXT/JSON/MIDI/KAR
- 🎚️ Volume control + выбор устройства вывода
- 🪟 Overlay: прозрачность, позиция, размер
- 📁 Профили песен (`song_profiles.json`)
- ⌨️ Кастомные хоткеи (`hotkeys.json`)
- 🗂 Бэкапы плейлиста
- 📊 Статистика: сколько сыграно, сколько записано

</details>

<br>

---

## ⚡ Quick Start

```mermaid
graph LR
    A[📥 Download .exe]:::step --> B[▶ Run as admin]:::step
    B --> C[📝 Paste notes]:::step
    C --> D[🎹 Press F1]:::final

    classDef step fill:#1a1a1a,stroke:#d4af37,color:#d4af37,stroke-width:2px
    classDef final fill:#1a1a1a,stroke:#5cb85c,color:#5cb85c,stroke-width:2px
```

1. Скачай **только одну** редакцию со страницы [**Releases**](https://github.com/sqeuka/AstraKeys/releases/latest). Full и Lite — отдельные файлы, скачивать обе не нужно.

   | Платформа | Full | Lite |
   |---|---|---|
   | Windows x64 | [Скачать Full](https://github.com/sqeuka/AstraKeys/releases/latest/download/AstraKeys-full.exe) | [Скачать Lite](https://github.com/sqeuka/AstraKeys/releases/latest/download/AstraKeys-lite.exe) |

   **Lite** не содержит встроенный Chromium/Qt WebEngine и комплектный каталог песен — VP Sheets открывается во внешнем браузере. Поэтому Lite должен загружаться быстрее и занимать меньше места.
2. Запусти **от имени администратора** (иначе Roblox не увидит нажатия).
3. Вставь ноты в поле ввода → открой Roblox Piano → нажми <kbd>F1</kbd>

> 💡 **Full** — полная студия со встроенным VP Sheets, записью, MIDI, конвертером и общим каталогом сообщества. **Lite** — упрощённый игровой вариант: локальный плейлист, воспроизведение, скорость, транспозиция, педаль и режим игры без неё с настройкой BPM и оверлей. VP Sheets открывается во внешнем браузере, а ноты импортируются из буфера. Автообновления работают в обеих редакциях.
>
> 💡 Первый запуск? Вставь свои ноты в поле ввода или открой MIDI-конвертер.

<br>

### 💻 System requirements

| | |
|:---|:---|
| **Supported release platform** | Windows 10 / 11 (x64), Full and Lite EXE |
| **Other platforms** | Not included in current public releases |
| **Права** | Windows: необходимые права для игры |
| **Место на диске** | ~80 МБ for the Windows executable |
| **Игра** | Roblox Piano или любая игра с раскладкой `1234567890 qwerty...` |

> [!NOTE]
> Сейчас официально распространяются только Windows x64 Full и Lite. Наличие исходников или отдельных CI-проверок для других платформ не означает, что для них опубликован поддерживаемый пользовательский релиз.

<br>

---

## 📸 Screenshots

<div align="center">

<table>
<tr>
<td align="center" width="50%">
<img src="docs/screenshot_main.png" alt="AstraKeys main window with playlist and player" width="100%"/>
<br><br>
<b>🎹 Main window</b>
<br>
<sub>Playlist, player, settings</sub>
</td>
<td align="center" width="50%">
<img src="docs/%D0%A1%D0%BD%D0%B8%D0%BC%D0%BE%D0%BA%20%D1%8D%D0%BA%D1%80%D0%B0%D0%BD%D0%B0%202026-09-26%20093008.png" alt="AstraKeys notes overlay on top of Roblox" width="100%"/>
<br><br>
<b>🎼 Notes overlay</b>
<br>
<sub>Live notes on top of the game</sub>
</td>
</tr>
<tr>
<td align="center" width="50%">
<img src="docs/%D0%A1%D0%BD%D0%B8%D0%BC%D0%BE%D0%BA%20%D1%8D%D0%BA%D1%80%D0%B0%D0%BD%D0%B0%202026-09-26%20094607.png" alt="AstraKeys recording editor with trim and quantize" width="100%"/>
<br><br>
<b>✂️ Recording editor</b>
<br>
<sub>Trim, concat, quantize</sub>
</td>
<td align="center" width="50%">
<img src="docs/%D0%A1%D0%BD%D0%B8%D0%BC%D0%BE%D0%BA%20%D1%8D%D0%BA%D1%80%D0%B0%D0%BD%D0%B0%202026-09-26%20094637.png" alt="AstraKeys recordings manager with search and favorites" width="100%"/>
<br><br>
<b>📚 Recordings manager</b>
<br>
<sub>Search, favorites, export</sub>
</td>
</tr>
</table>

</div>

<br>

---

## 🎮 Hotkeys

<div align="center">

| | | | |
|:---:|:---|:---:|:---|
| <kbd>F1</kbd> | ▶ Play / Pause | <kbd>F7</kbd> | 🔀 Switch mode |
| <kbd>F2</kbd> | 🔄 Restart song | <kbd>F8</kbd> | ⏭ Next song |
| <kbd>F3</kbd> | ⏩ +25 notes | <kbd>F9</kbd> | ⏹ Stop playback |
| <kbd>F4</kbd> | ⏪ −25 notes | <kbd>F10</kbd> | 🎵 Last recording |
| <kbd>F5</kbd> | ⏸ Pause recording | <kbd>F12</kbd> | 🔴 Start / stop recording |
| <kbd>F6</kbd> | ❄ Freeze position | <kbd>Ctrl</kbd>+<kbd>↑↓</kbd> | ⚡ Speed ± |

</div>

> 💡 **Pedal keys:** `-` `=` `[` `]` — удерживают ноту, пока зажаты.

<br>

---

## 🎼 Song format

Стандартная Roblox-нотация:

```text
[eT] [eT] [6eT] [ey] [6eT] [4qe] [qe] [6qe] [qE] 4 [6qe] 6 [QPS] C [Sc]
```

### 📖 Syntax

| Symbol | Meaning |
|:---:|:---|
| `q` | Нота — lowercase (белая клавиша) |
| `Q` | Нота — uppercase (чёрная клавиша) |
| `[qwe]` | Аккорд — ноты одновременно |
| `-` `=` `[` `]` | Педаль — удержание |
| _space_ | Игнорируется |

### 🎹 Key map

```text
1 2 3 4 5 6 7 8 9 0   →   C D E F G A B C D E
q w e r t y u i o p   →   F G A B C D E F G A
a s d f g h j k l     →   B C D E F G A B C
z x c v b n m         →   D E F G A B C
```

> 🔥 Uppercase и символы `!@#$%^&*()` — **диезы** (чёрные клавиши).

### ⏱ Timed format *(добавлено в v1.3.0)*

Формат с абсолютными метками времени для точного тайминга:

```text
C {1441ms release}   I   [Q I] {214842ms press}
```

| Part | Meaning |
|:---|:---|
| `{NNNms press}` | Нота **нажата** через N мс от начала |
| `{NNNms release}` | Нота **отпущена** через N мс от начала |
| _без `{}`_ | Интерполируется между ближайшими метками |

<br>

---

## 🎹 MIDI (FreePiano / loopMIDI)

```mermaid
graph LR
    A[AstraKeys] -->|MIDI OUT| B[loopMIDI]
    B -->|Virtual Port| C[FreePiano]
    C --> D[🔊 Audio]

    classDef app fill:#1a1a1a,stroke:#d4af37,color:#d4af37,stroke-width:2px
    classDef mid fill:#1a1a1a,stroke:#d4af37,color:#d4af37,stroke-width:1.5px
    classDef out fill:#1a1a1a,stroke:#5cb85c,color:#5cb85c,stroke-width:2px
    class A app
    class B,C mid
    class D out
```

1. Установи [**loopMIDI**](https://www.tobias-erichsen.de/software/loopmidi.html)
2. Создай виртуальный порт *(например `AstraKeys`)*
3. AstraKeys → вкладка **MIDI** → включи **MIDI output** → выбери порт → **Test**
4. В FreePiano выбери тот же порт как input

<br>

---

## 🎼 MIDI → Roblox Piano

Нажми **🎼 MIDI-конвертер** в левой панели AstraKeys:

1. Открой MIDI/KAR, аудио- или видеофайл.
2. При необходимости настрой диапазон клавиш и фильтры velocity/длительности.
3. **Точный тайминг включён всегда.** Каждое нажатие и отпускание сохраняется отдельным событием с разрешением 1 мкс. События не подгоняются к одному BPM, поэтому сохраняются смены темпа, свинг и ноты между долями.
4. Для MIDI по умолчанию учитывается sustain-педаль CC64: ноты продолжаются до отпускания педали.
5. Нажми **Конвертировать**. Результат можно скопировать, сохранить в TXT или сразу добавить в плейлист AstraKeys. Новый формат `us` автоматически расшифровывается проигрывателем в абсолютные времена событий; старый формат `g` (0,1 мс на шаг) также поддерживается для совместимости с сохранёнными песнями. Режим игры с педалью отдельно ждёт нажатия/отпускания педали.

Настройки конвертера хранятся отдельно в `%APPDATA%\\AstraKeys\\converter_settings.json`. MIDI/KAR-конвертация доступна в обычном EXE и не требует нейросетевых моделей.

### Аудио и видео → MIDI

Распознавание `.mp3`, `.wav`, `.flac`, `.mp4` и других медиаформатов — дополнительная возможность AstraConv. Для него нужны FFmpeg и один из backend — **Transkun** или **ByteDance**. Нейросетевые зависимости и веса модели не входят в стандартный EXE. Контрольная сумма модели ByteDance проверяется перед использованием; уже проверенная копия повторно не хешируется при каждом запуске приложения.

<br>

---

## 🧩 Internal structure

The desktop application is split into four cooperating layers, while `AstraKeys.py` remains the composition root and compatibility surface:

- `astrakeys_core/` — reusable domain logic: note parsing, timed events, MIDI conversion, composition data, recordings and trainer scoring.
- `astrakeys_app/` — application services: playback scheduling, playlist workflows, runtime/task ownership and transport state.
- `astrakeys_platform/` — operating-system and device adapters: keyboard input, window management, permissions, audio, MIDI, persistence and precision waiting.
- `astrakeys_ui/` — PyQt presentation: main-window composition, playlist controller, Piano Roll editor, trainer, dialogs and widgets.
- `AstraKeys.py` — connects the application, services and UI; some legacy orchestration and compatibility methods remain here.
- `android/` — separate native Android development target, not a Python UI port or part of current public releases.

The reusable core is designed to be testable without starting the GUI. Platform adapters isolate OS-specific behaviour so unsupported capabilities can be reported explicitly rather than assumed to work everywhere. The extraction of legacy UI/application responsibilities is ongoing; this structure is not a claim that the monolithic entry module has disappeared.

For an evidence-based external assessment, see [Independent technical review guide](docs/INDEPENDENT_REVIEW.md).

## ⚙️ How it works

```text
Roblox notation ──► parser ──► scheduler ──┬─► pynput        (клавиши в игру)
                                          ├─► python-rtmidi + loopMIDI (MIDI out)
                                          └─► sounddevice    (локальный синтез)
```

- **UI** — PyQt6
- **Input emulation** — `pynput` (`keyboard._win32`)
- **MIDI** — Rust SMF parser/writer + `python-rtmidi` (pure-Python stdlib fallback for source runs)
- **Audio** — `sounddevice` + native Rust ADSR synthesizer (NumPy is not required)
- **Overlay** — `pywin32` (`win32gui` / `win32con`)

<br>

---

## 📁 Config files

Начиная с v1.3.2 пользовательские данные хранятся в
`%APPDATA%\\AstraKeys`. При первом запуске новая версия копирует старые настройки,
плейлист, записи и резервные копии из папки приложения, не удаляя оригиналы.



Настройки и записи хранятся отдельно от EXE — в `%APPDATA%\\AstraKeys`. Основные файлы представлены ниже:

| 📄 File | 🗂 Contents |
|:---|:---|
| `app_settings.json` | Language, theme, MIDI, delays, speed, BPM |
| `playlist.json` | Сохранённый плейлист |
| `pedal_settings.json` | Символы педали |
| `recordings_index.json` | Индекс записей |
| `overlay_settings.json` | Настройки overlay |
| `window_state.json` | Позиция и размер окна |
| `hotkeys.json` | Кастомные хоткеи |
| `play_history.json` | История прослушиваний |
| `song_profiles.json` | Профили песен |
| `draft.txt` | Автосохранение поля ввода |
| `recordings/` | Записи `.json` + `.mid` |
| `backups/` | Бэкапы плейлиста |
| `converter_settings.json` | Параметры MIDI-конвертера |

<br>

---

## 🚀 Installation from source

```bash
# 1. Clone
git clone https://github.com/sqeuka/AstraKeys.git
cd AstraKeys

# 2. Install dependencies
pip install -r requirements-full.txt  # Full source build with embedded VP Sheets browser

# 3. Run
python AstraKeys.py
```

<details>
<summary><b>🛠️ Build the Windows .exe</b></summary>

Build on Windows x64 with Python 3.11 and Visual Studio 2022 C++ Build Tools. Nuitka compiles the app into a self-contained one-file executable; users do not need Python installed. The build writes version metadata, runs the packaged self-test, and creates a SHA-256 checksum, build manifest, and compilation report.

```bat
python -m pip install -r requirements-build.txt
python scripts/update_readme.py
python scripts/build_windows.py
```

Files are written to `dist/`:

- `AstraKeys-full.exe`, `AstraKeys-lite.exe` — the two portable editions
- `AstraKeys-full.exe.sha256`, `AstraKeys-lite.exe.sha256` — per-file SHA-256 checksums
- `AstraKeys-full-build.json`, `AstraKeys-lite-build.json` — build environment and self-test reports

The Full build includes Qt WebEngine for the embedded VP Sheets browser. Lite excludes the Chromium-based WebEngine packages; its VP Sheets button opens the official site in the system browser. The Lite self-test verifies that WebEngine was not bundled.

The `Build and Release AstraKeys` workflow can be started manually from `main`, or by an explicit versioned `release-request: vMAJOR.MINOR.PATCH` marker commit on `main`. The marker starts the release workflow directly; that workflow runs compilation, lint, regression tests and the Windows package checks before publishing. A normal push, passing PR checks, merging a PR, or processing feedback never publishes a release. The workflow builds and smoke-tests **Windows Full and Lite EXEs only**, then attaches their separate SHA-256 files, build manifests and provenance attestations. Android, Linux and macOS source/build targets are not attached to current public releases. See [release policy](docs/RELEASE_AUTOMATION.md).

</details>

<br>

---

## ❓ FAQ

<details>
<summary><b>🛡 Antivirus flags an AstraKeys executable</b></summary>
<br>

A new executable can receive a SmartScreen reputation warning, and antivirus vendors can occasionally report false positives for compiled applications. This build uses Nuitka instead of PyInstaller, but no compiler can guarantee zero detections.

1. Download either Full or Lite only from the [official GitHub Releases](https://github.com/sqeuka/AstraKeys/releases).
2. Verify the matching sidecar checksum. For Full, run `Get-FileHash .\\AstraKeys-full.exe -Algorithm SHA256` in PowerShell and compare it with `AstraKeys-full.exe.sha256`. For Lite, use the corresponding `lite` names.
3. Do not disable antivirus protection or add exclusions just to run an unknown file. If the warning persists, do not run it; report a suspected false positive to the security vendor.

The release manifest shows whether the executable was Authenticode-signed. Signing requires a trusted code-signing certificate and still does not guarantee that every security product will show no warning.

</details>

<details>
<summary><b>🔄 How do auto-updates work?</b></summary>
<br>

- The **Updates** button lets you choose a compatible release version and the Full/Lite edition.
- The **Check updates** setting checks on startup and updates the same edition currently installed.
- Lite has the same updater as Full. Updating Lite does not install WebEngine or silently change the app to Full.
- A release is offered only when it contains the selected edition and its SHA-256 checksum.
- The current v1.4.5 build uses the old `AstraKeys.exe` name and cannot understand the new Full/Lite asset names. The first move from v1.4.5 to the dual-edition release therefore requires one manual download; after that, automatic updates work for both editions.

</details>

<details>
<summary><b>⌨ Keys don't register in Roblox</b></summary>
<br>

Запусти AstraKeys **от имени администратора**. Roblox и AstraKeys должны иметь одинаковые привилегии.

</details>

<details>
<summary><b>🎹 MIDI port doesn't appear</b></summary>
<br>

Установи loopMIDI и создай порт **до** запуска AstraKeys. Затем нажми **⟳** на вкладке MIDI.

</details>

<details>
<summary><b>🔊 No audio from speakers</b></summary>
<br>

```bash
pip install sounddevice
```

Затем включи **"Speaker audio"** на вкладке Parameters.

</details>

<details>
<summary><b>⏱ Recording timing is off</b></summary>
<br>

Открой **Editor → Trim** в менеджере записей. Также проверь режим:

- 🎯 **"No delays"** — детерминированный
- 🎲 **"With delays"** — рандомизированный

</details>

<details>
<summary><b>🎮 Can I use it with other games?</b></summary>
<br>

Да — любая игра, где ноты играются через `1234567890 qwerty...`. Убедись, что окно игры в фокусе.

</details>

<details>
<summary><b>🚫 Will I get banned in Roblox?</b></summary>
<br>

Автоматизация может нарушать ToS Roblox. **Используй на свой риск**, лучше в соло-режимах и личных проектах. AstraKeys не гарантирует безопасность аккаунта.

</details>

<br>


---

## 💬 Feedback, bugs and suggestions

Your feedback helps improve AstraKeys.

For external code assessments, use the [independent review guide](docs/INDEPENDENT_REVIEW.md) and ask the reviewer to inspect the exact commit rather than assuming the latest release contains unmerged changes.

- **Report a bug:** [Open the bug report form](https://github.com/sqeuka/AstraKeys/issues/new?template=bug_report.yml).
- **Suggest a feature:** [Open the suggestion form](https://github.com/sqeuka/AstraKeys/issues/new?template=feature_request.yml).
- **From the app:** press **Ctrl+Shift+B**, choose Bug, Crash or Suggestion, review the draft, then submit it on GitHub.

Issues are public. Include the app version, Full/Lite edition and steps to reproduce. Never attach passwords, access tokens, private messages, personal file paths or private song files. Screenshots and short videos are useful when they contain no personal information.


---

## 🗺 Roadmap

- [ ] End-to-end native verification and platform hardening for Linux/macOS, including permission UX and supported desktop-session coverage
- [ ] CLI-режим
- [ ] Пресеты раскладок для других игр
- [ ] Плагины для кастомных раскладок
- [ ] Прямое воспроизведение MIDI из плейлиста без предварительной конвертации в Roblox-нотацию

Есть идея? [Открой issue](https://github.com/sqeuka/AstraKeys/issues/new/choose).

<br>

---

## ⚠️ Known Issues

- Обновления Roblox иногда ломают эмуляцию — следи за релизами.
- Новый неподписанный EXE может вызвать предупреждение SmartScreen или ложное срабатывание антивируса. Проверяй источник и SHA-256; не отключай защиту.
- На ноутбуках с включённой фильтрацией клавиатуры (некоторые Logitech/HP) нажатия могут не доходить — отключи фильтр в драйвере.

<br>

---

## 🛠 Stack

<div align="center">

<p>
<img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white&labelColor=0a0a0a" alt="Python">
<img src="https://img.shields.io/badge/PyQt6-41CD52?style=for-the-badge&logo=qt&logoColor=white&labelColor=0a0a0a" alt="PyQt6">
<img src="https://img.shields.io/badge/pynput-e05a4d?style=for-the-badge&labelColor=0a0a0a" alt="pynput">
<img src="https://img.shields.io/badge/sounddevice-5cb85c?style=for-the-badge&labelColor=0a0a0a" alt="sounddevice">
<img src="https://img.shields.io/badge/Rust%20MIDI-core-d4af37?style=for-the-badge&labelColor=0a0a0a" alt="Rust MIDI core">
<img src="https://img.shields.io/badge/Nuitka-FFD43B?style=for-the-badge&logo=python&logoColor=0a0a0a&labelColor=0a0a0a" alt="Nuitka">
</p>

</div>

<br>

---

## 📊 Statistics

<div align="center">

<img src="https://img.shields.io/github/v/release/sqeuka/AstraKeys?style=for-the-badge&color=d4af37&labelColor=0a0a0a&label=Release" alt="Latest release">
<img src="https://img.shields.io/github/release-date/sqeuka/AstraKeys?style=for-the-badge&color=d4af37&labelColor=0a0a0a&label=Updated" alt="Last updated">
<img src="https://img.shields.io/github/commit-activity/m/sqeuka/AstraKeys?style=for-the-badge&color=d4af37&labelColor=0a0a0a&label=Commits" alt="Commits per month">
<img src="https://img.shields.io/github/issues/sqeuka/AstraKeys?style=for-the-badge&color=e05a4d&labelColor=0a0a0a&label=Issues" alt="Open issues">

<br><br>

<a href="https://star-history.com/#sqeuka/AstraKeys&Date">
  <img src="https://api.star-history.com/svg?repos=sqeuka/AstraKeys&type=Date&theme=dark" alt="Star history" width="600">
</a>

</div>

<br>

---

## 🤝 Contributing

**Pull requests welcome!** 🎉
Для крупных изменений — сначала [открой issue](https://github.com/sqeuka/AstraKeys/issues/new/choose).

```bash
# Fork → Branch → PR
git checkout -b feature/amazing-feature
git commit -m "feat: add amazing feature"
git push origin feature/amazing-feature
```

Перед PR:
```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

Нашёл ошибку? [Сообщи о ней через Issues](https://github.com/sqeuka/AstraKeys/issues/new/choose).

### Automatic feedback processing

Eligible reports are collected in groups of three. Bug and crash reports from all users are included; feature suggestions are automatically implemented only when reported by the repository owner (`sqeuka`) or the legacy `SMisha2` login. GitHub Copilot prepares a pull request for review; nothing is merged or released automatically. See [feedback automation setup](docs/FEEDBACK_AUTOMATION.md).

<br>

---

## ⚠️ Disclaimer

> AstraKeys — инструмент для обучения и развлечения.
> Автоматизация может нарушать условия использования Roblox и других игр.
> Автор **не несёт ответственности** за баны аккаунтов и любые другие последствия.
> Используй на свой риск — предпочтительно в соло-режимах и личных проектах.

<br>

---

## 📜 License

MIT — используй, форкай, меняй свободно.

<img src="https://img.shields.io/badge/License-MIT-5cb85c?style=for-the-badge&logo=opensourceinitiative&logoColor=white&labelColor=0a0a0a" alt="MIT license">

<br>

---

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:d4af37,50:2b2418,100:0a0a0a&height=140&section=footer&text=Made%20with%20love%20for%20music&fontSize=20&fontColor=d4af37&fontAlignY=70&animation=twinkling" width="100%"/>

<div align="center">

<sub>
<b>Author:</b> <a href="https://github.com/SMisha2">SMisha2</a>
&nbsp;·&nbsp;
<b>Version:</b> <code>1.5.4</code>
&nbsp;·&nbsp;
<b>Updated:</b> 2026
</sub>

<br><br>

<a href="https://github.com/sqeuka/AstraKeys/stargazers">
  <img src="https://img.shields.io/badge/⭐_Star_this_repository-d4af37?style=for-the-badge&labelColor=0a0a0a" alt="Star the repository">
</a>

<br><br>

<sub>⬆ <a href="#top">Back to top</a></sub>

</div>

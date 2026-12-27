# AstraKeys — план стабилизации Windows

**Рабочая ветка:** `fix/windows-release-and-runtime-hardening`  
**Pull request:** #59  
**Целевая публикация:** Windows x64, отдельные Full и Lite EXE  
**Правило:** не публиковать релиз до прохождения всех release-gates.

Документ — рабочий чек-лист. Отметка пункта означает, что исправление внесено и покрыто проверкой; зелёный unit-test сам по себе не подтверждает поведение реального Windows API или MIDI/keyboard устройства.

## Правила работы

1. Сначала воспроизвести/описать отказ и определить инвариант.
2. Исправлять одну связанную область за раз.
3. Добавлять регрессионный тест, который падает на прежнем поведении.
4. Запускать релевантные тесты, compile/lint и CI.
5. Не удалять совместимые API и форматы пользовательских данных без миграции.
6. Не сливать в `main` код, который не прошёл обязательные проверки.
7. Изменения на Rust принимать только при доказанном выигрыше и паритетных тестах.

## План работ

### 1. Базовое состояние и управление изменениями
- [x] Зафиксировать базу PR #59 и проверять точный SHA CI.
- [x] Ограничить текущую публикацию Windows Full/Lite.
- [ ] Проверить все открытые PR, пересечения файлов и порядок интеграции.
- [ ] Инвентаризировать неиспользуемые ветки; удалять только ветки без уникальной полезной работы, открытого PR и защищённых экспериментов.
- [ ] Сверить README, CURRENT_VERSION, changelog, теги и реальные Release assets.

### 2. Клавиатурный ввод Windows
- [x] Ввести строгую пару key-down/key-up: unmatched key-up не создаёт ноту или педальный edge.
- [x] Проверить scan-code mapping, extended keys и ABI структуры Win32 INPUT unit-тестами.
- [x] Проверить Shift/Ctrl/Alt и основные модификаторы в scan-code backend.
- [x] Не считать нажатие успешным при отказе SendInput.
- [x] Игнорировать auto-repeat и дублирующие key-down без потери настоящего key-up.
- [x] Сохранять неподтверждённые synthetic key-up в backend и повторять их при emergency release.
- [x] Возвращать статус полного освобождения клавиш, включая временные модификаторы.
- [x] Сохранять Windows waitable timer handle при неудаче CloseHandle, чтобы повторная остановка могла освободить его.
- [x] Игнорировать synthetic key-up для scan-code, которым этот controller не владеет.
- [ ] Проверить аппаратные гонки listener, playback, stop и физического key-up на реальной Windows-сессии.

### 3. Плеер и управление транспортом
- [x] Сериализовать полные play/stop transitions из UI и global hotkeys одним re-entrant command lock.
- [x] При исключении в середине chord construction запускать общий release_all, даже если current_chord ещё не присвоен.
- [x] Сериализовать timed start/stop через одну блокировку и не допускать гонку stop между валидацией и созданием worker.
- [x] Сериализовать прямые timed start/stop и Trainer practice через одну re-entrant transport lock; блокировать оба playback режима, пока Trainer владеет транспортом.
- [x] Блокировать text/timed/practice start, если `release_all()` не подтвердил освобождение предыдущих output routes.
- [x] Прерывать timed restart и не продолжать playback, если emergency release старых нот не прошёл.
- [x] Повторять `release_all()` при каждом shutdown retry; не закрывать MIDI/audio resources до подтверждённого освобождения всех routes.
- [x] Повторять close MIDI/audio/precision resources, если сам backend не подтвердил закрытие handle.
- [ ] Проверить переходы stopped/playing/paused/frozen/restarting.
- [ ] Согласовать состояние курсора при pause/resume/restart/skip/seek/next song.
- [ ] Проверить аккорды Ctrl → Ctrl+Shift → Shift → обычные клавиши.
- [ ] Не продолжать группу аккорда с неверным состоянием модификаторов.
- [ ] Проверить регулярный и timed playback, пустые и повреждённые песни.
- [ ] Проверить все горячие клавиши и конфликты с глобальными hooks.

### 4. Тайминг и расписание
- [ ] Использовать монотонные часы во всех deadline-путях.
- [ ] Проверить speed scaling, selected-event rebasing и лимиты относительно выбранной позиции.
- [ ] Проверить равные timestamp и стабильный порядок press/release.
- [ ] Проверить отмену ожиданий при stop/pause/freeze/pedal edges.
- [ ] Проверить длинные композиции, сотни тысяч событий и отсутствие линейной работы на каждом wake-up.
- [ ] Замерить jitter на Windows; не обещать нулевую задержку.

### 5. Педаль и режимы воспроизведения
- [ ] Проверить физический VK mapping с точным Shift/Ctrl/Alt state.
- [x] Запускать pedal watchdog при text playback и timed playback, не только при `playing=True`.
- [ ] Проверить polling + keyboard hook race и однократную обработку edge.
- [ ] В pedal mode игнорировать временные метки и соблюдать физическое удержание педали.
- [ ] В no-pedal mode соблюдать BPM и короткий key-down независимо от длительности доли.
- [ ] Проверить pause/freeze/restart при нажатой и отпущенной педали.

### 6. MIDI output
- [x] Не терять старый рабочий порт при ошибке открытия нового.
- [x] Не закрывать порт, если note-off не был подтверждён.
- [x] Сохранять ref-count и маршруты для повторной попытки освобождения.
- [ ] Проверить быстрые повторы одной MIDI-ноты и несколько источников одного pitch.
- [ ] Проверить отключение устройства во время note-on/note-off/all-notes-off.
- [ ] Проверить смену порта при удерживаемых нотах и одновременных запросах.
- [ ] Проверить CC64 sustain и controller reset semantics.
- [ ] Проверить GUI состояние при недоступном backend/порте.

### 7. Audio output
- [x] Сериализовать start/close lifecycle stream и создание голосов.
- [x] Возвращать явный bool из `note_off()`/`all_notes_off()` и сохранять маршруты при отказе освобождения.
- [x] Сохранять stream handle при отказе close, включая неудачный первоначальный start.
- [ ] Проверить ref-count одинаковых pitch от нескольких источников.
- [ ] Проверить voice cap, stealing policy и освобождение старого голоса.
- [ ] Проверить callback errors, stream start failure и fallback renderer.
- [ ] Проверить all-notes-off/close в гонке с note-on и callback.
- [x] Ограничить и валидировать note/velocity values и нормализовать volume с отбрасыванием NaN/Inf.

### 8. Тренажёр
- [x] Проверять duration по физическим key-up событиям с порогом 85%.
- [x] Не считать accuracy до первой попытки.
- [x] Сбрасывать старые результаты при смене песни.
- [x] Блокировать старт/restart тренировки и grading событий, пока предыдущий playback worker фактически не завершился.
- [x] Устанавливать общий trainer-active state под transport lock; блокировать прямой preview и обычный play на время практики.
- [x] Перед началом и рестартом практики требовать успешного освобождения оставшихся синтетических/MIDI/audio маршрутов.
- [ ] Проверить повторные нажатия, частичные аккорды и отпускание в неверном порядке.
- [ ] Проверить reset/cancel/deactivate во время удержания.
- [ ] Проверить одиночные ноты, timed chord, modifier chord и ноты без duration.
- [ ] Проверить точность статистики, rhythm baseline и ошибки по конкретным нотам.
- [ ] Проверить все режимы feedback и overlay поверх целевого окна.

### 9. Композиционный редактор
- [x] Не допускать пересекающиеся интервалы одинаковой физической клавиши и shifted aliases.
- [x] Применять те же правила overlap/range validation к timed export и MIDI export.
- [x] Отклонять non-finite и выходящие за пределы композиции end timestamps.
- [ ] Проверить drag, duration resize, copy/paste, delete, undo/redo.
- [ ] Проверить аккорды, Ctrl-маркеры и временную сетку.
- [ ] Проверить BPM, MIDI export/import и сохранение в playlist.
- [ ] Сохранить round-trip нот, длительностей, темпа и overlapping разных клавиш.

### 10. Плейлист и записи
- [x] Атомарно сохранять операции плейлиста и откатывать неудачную транзакцию.
- [x] Блокировать перезапись повреждённого recordings index, если backup сделать не удалось.
- [x] Удалять частичный MIDI sidecar и сохранять JSON-запись при исключении MIDI exporter.
- [x] Отклонять Windows-reserved filenames и запрещённые символы в архивных именах записей.
- [x] Не показывать успешное сохранение плейлиста при false/exception от persistence store.
- [ ] Проверить add/rename/delete/reorder/duplicate/import/export.
- [ ] Проверить большие наборы и повреждённые элементы.
- [ ] Проверить JSON и ZIP path traversal, размер архивов и восстановление backup.
- [ ] Сохранить текущую композицию, позицию и активное воспроизведение при неудачном сохранении.
- [ ] Проверить редактор записей, undo/redo, длительности и экспорт/импорт ZIP.

### 11. Overlay
- [x] Выбирать только настоящий Roblox Player по точному имени процесса; не доверять одному заголовку окна.
- [x] Проверять foreground PID перед каждым Windows synthetic key-down без повторного OpenProcess/GetModuleFileNameEx на каждый key; имя EXE подтверждается при выборе окна, PID сравнивается на каждом событии.
- [ ] Проверить координаты, размеры, DPI scaling, docking и исчезновение окна.
- [ ] Проверить прозрачность, click-through, topmost и сохранение настроек.
- [ ] Проверить корректное закрытие и отсутствие orphan window.

### 12. UI и локализация
- [x] Упакованный GUI smoke test открывает четыре модуля, возвращает в меню, меняет тему и сохраняет скриншоты.
- [ ] Проверить все четыре workspace на Full и Lite.
- [ ] Проверить три официальные палитры и миграцию старых theme keys.
- [ ] Проверить RU/EN строки, placeholders, динамическое обновление текста.
- [ ] Проверить минимальные размеры, HiDPI, обрезку текста и окна диалогов.
- [ ] Проверить отсутствие блокировки GUI при долгих операциях.

### 13. Настройки и пользовательские данные
- [x] Ввести валидацию значений и допустимых профилей.
- [x] Делать `.corrupt-*.bak` перед восстановительной записью повреждённого/non-object settings JSON.
- [x] Блокировать save/update, если повреждённый или нечитаемый settings file не удалось безопасно сохранить в backup.
- [ ] Проверить пустые, повреждённые, частично записанные и старые settings files.
- [ ] Проверить атомарную запись, backup/rollback и восстановление defaults.
- [ ] Проверить пути AppData, доступ без admin, read-only и недостаток места.
- [ ] Проверить миграцию без удаления исходных данных.

### 14. Runtime и конкурентность
- [x] Управлять жизненным циклом долгоживущих потоков через ApplicationRuntime.
- [x] Не закрывать MIDI/audio ресурсы, пока рабочие потоки ещё используют их.
- [ ] Проверить повторные start/stop, stop из worker и зависшие backend calls.
- [ ] Проверить порядок lock acquisition и отсутствие deadlock.
- [ ] Проверить race между release_all, port close, audio close и callbacks.
- [ ] Проверить завершение с активными таймерами, listener и overlay.

### 15. Updater
- [x] Ограничить цели обновления официальными Full/Lite EXE.
- [x] Запретить замену Full на Lite и Lite на Full.
- [x] Проверять соответствие имени временного EXE целевой редакции.
- [x] Отклонять symlink, отсутствующий и превышающий лимит размера временный EXE до создания batch helper.
- [x] Проверять SHA-256 и лимитировать размер download.
- [x] Использовать temp staging, PID wait, GUI-ready marker и rollback.
- [ ] Проверить отмену/паузы, сетевые разрывы и дисковое заполнение.
- [ ] Проверить обновление Full→Full и Lite→Lite; исключить неверный cross-edition update.
- [ ] Проверить backup retention и очистку orphan temp files.
- [ ] Проверить failure на каждом шаге и восстановление запуска старой версии.

### 16. Безопасность
- [x] Добавить Windows named mutex для Full/Lite single-instance.
- [ ] Проверить ACL, временные файлы и quoting путей с пробелами/Unicode.
- [ ] Проверить HTTP redirect/timeout/size bounds и отсутствие секретов в логах.
- [ ] Проверить недоверенные имена песен, архивные пути, JSON и ссылки.
- [ ] Проверить, что диагностика не отправляет личные файлы или локальные пути.

### 17. Производительность и размер
- [ ] Замерить cold start, warm start, память idle/large playlist/overlay.
- [ ] Замерить event scheduling jitter и нагрузку CPU на длинном треке.
- [ ] Проверить list virtualization и большой редактор записей.
- [ ] Сравнить реальные Full/Lite sizes по build manifests, не по оценкам.
- [ ] Удалять зависимости и ресурсы только после проверки полного feature parity.

### 18. Архитектура и Rust
- [ ] Проверить все Python↔Rust ABI контракты и fallback при недоступном native library.
- [ ] Проверить поведение при неверной версии/отсутствии Rust DLL.
- [ ] Сравнить Python и Rust на одних golden fixtures и fuzz/property cases.
- [ ] Не переносить GUI, hooks или Windows device lifecycle в ядро расписания без причины.
- [ ] Разбивать AstraKeys.py только по одной границе за раз, сохраняя facade API.

### 19. Качество тестирования
- [x] Windows/Linux/macOS shared tests в CI.
- [x] Отдельный Windows Full/Lite packaged GUI smoke test.
- [ ] Установить/поддерживать coverage floors для core/platform и проверять новые ветви.
- [ ] Добавить stress/race tests для runtime, output routes и updater.
- [ ] Поддерживать golden fixtures для notation/MIDI/timed playback.
- [ ] Ручной Windows checklist на чистом профиле перед release.

### 20. Документация
- [x] Согласовать Quick Start и system requirements по Windows privileges: не требовать admin без необходимости.
- [ ] Синхронизировать README, CHANGELOG, version badge и release assets.
- [ ] Обновить требования Windows 10/11, права, MIDI и WebView2.
- [ ] Добавить FAQ по SmartScreen, зависанию ввода, разрешениям и восстановлению.
- [ ] Описать Full/Lite различия без обещаний отсутствующих функций.

### 21. Релиз Windows
- [ ] Release gate требует успешных tests, compile/lint, обеих упаковок и GUI smoke.
- [ ] Опубликовать только отдельные `AstraKeys-full.exe` и `AstraKeys-lite.exe`.
- [ ] Прикрепить SHA-256 sidecar и build manifest к каждой редакции.
- [ ] Прикрепить provenance attestations.
- [ ] Проверить скачивание обоих assets из публичного Release.
- [ ] Только после публикационной проверки обновить release/latest и README links.

## Текущая очередь

1. Проверить завершение CI для последнего HEAD PR #59, включая Windows Full/Lite package job.
2. Довести тесты MIDI close/retry и audio stream lifecycle до зелёного CI.
3. Добавить race/stress tests для runtime shutdown и MIDI/audio close.
4. Проверить полный press/release lifecycle с временными модификаторами и отменой в середине chord.
5. Проверить transport state machine и педальные edge cases.
6. Продолжить по остальным разделам плана, каждый раз обновляя этот документ и CI.

## Выполнено в текущей итерации

- KeyboardInputRouter игнорирует unmatched/duplicate key-up, чтобы не записывать orphan release и педальные edge.
- SongPlaybackService выполняет полный emergency release при исключении до присвоения current_chord.
- Pedal-up использует route-aware release_all, не отправляет keyboard key-up для MIDI-only нот и сохраняет source→target retry mapping после частичного отказа.
- ApplicationRuntime закрывает общие устройства только после успешного route release; повторные stop повторяют освобождение и повторяют закрытие ресурсов, если backend вернул failure. Окно предлагает безопасный выбор, если маршруты не удалось освободить.
- AudioNotePlayer сохраняет stream handle при false/exception от close и при провале cleanup после stream.start failure.
- Audio note-off/all-notes-off сообщают явный результат; release/rollback/disable-monitoring не очищают audio route при отказе.
- PrecisionWaiter сохраняет handle, если CloseHandle вернул failure; повторная runtime cleanup может освободить его.
- PrecisionWaiter сохраняет native handle до успешного CloseHandle, чтобы failed close оставался повторяемым.
- При аварийном сбросе поздний физический key-up поглощается для уже освобождённых target keys, а не перенаправляется на исходную клавишу.
- TimedPlaybackService пропускает Ctrl-группу, если физический Ctrl не удалось нажать; неверные обычные клавиши не отправляются.
- TimedPlaybackService хранит временные ref-count для отправленных нажатий: orphan release игнорируется, overlapping same-key hold освобождается после последнего события.
- Delayed pedal press возвращает реально нажатые ноты в тот же ref-count; restart очищает их после emergency release.
- Повторные старты timed playback защищены отдельной блокировкой; ещё живой previous worker не переиспользуется.
- Trainer и прямые start/stop playback теперь используют общий transport lock; бот не запускает обычный или timed playback поверх активной практики.
- Новый timed/text playback и ручная практика не стартуют при неподтверждённом `release_all`; timed restart прерывается при отказе освобождения старых нот.
- README больше не советует безусловно запускать AstraKeys от администратора; требуются одинаковые привилегии только когда Roblox уже повышен.
- Windows physical pedal watchdog теперь наблюдает timed playback (`is_playback=True`) и не пропускает pedal-up при неактивном text player.
- Play/stop commands текстового и timed transport сериализованы; concurrent hotkey и UI stop не могут перезаписать друг другу состояние.
- Composition timed/MIDI export использует общий validator, отклоняет overlap на одной физической клавише/алиасе и ограничивает конечный timestamp.
- Playlist Save теперь проверяет bool результата persistence и не показывает ложное сообщение об успехе.
- SettingsStore сохраняет backup повреждённого JSON до восстановления; при отказе чтения/backup блокирует перезапись исходного файла.
- Overlay settings валидируются до применения к Qt style/геометрии и записываются атомарно; размер окна ограничивается границами target app.
- Desktop theme registry и menu используют ровно Original/Graphite/Light; legacy saved keys мигрируются в память без активации старых custom palettes.
- RecordingIndexStore не перезаписывает повреждённый индекс без успешного backup, RecordingFileStore чистит partial MIDI export при исключениях, ZIP filename validator отклоняет CON/NUL/COM/LPT и Windows-invalid symbols.
- Updater дополнительно связывает временный binary с Full/Lite target и проверяет regular-file type и допустимый размер до запуска Windows replacement batch.
- Preview запись не обходит Roblox focus guard, если доступна физическая клавиатура или MIDI; исключение только для audio-only preview.
- MIDI output switching теперь транзакционный: не закрывает старый порт, если новый недоступен или старые ноты не удалось освободить.
- MIDI close/retry возвращает результат закрытия; фасад бота не очищает note routes при неудаче.
- AudioNotePlayer сериализует `note_on()` с `close()`, закрывает неудачно запустившийся stream candidate, валидирует note/velocity и безопасно нормализует NaN/Inf volume.
- `_release_key_direct()` сохраняет аудиомаршрут, если `note_off()` вернул `False` без исключения; физическая клавиатура и MIDI при этом освобождаются независимо.
- Windows window discovery требует точный процесс `RobloxPlayerBeta.exe`; title-only fallback удалён.
- Windows scan-code output ведёт учёт синтетически нажатых клавиш, поддерживает ref-count перекрывающихся владельцев, игнорирует unmatched key-up и повторяет неудачные key-up при emergency release.
- Self-updater запрещает замену Full на Lite и Lite на Full.
- Windows Full/Lite package job запускается не только в pull_request, но и при push в рабочую ветку.

Точный статус доказательств: тесты внесены в ветку; CI считается завершённым только для SHA, который совпадает с текущим PR HEAD.

## Definition of Done

Windows Full и Lite готовы к выпуску, когда:
- все обязательные проверки PR зелёные на одном и том же HEAD SHA;
- оба EXE проходят packaged capability + GUI self-test;
- нет известных blocker/critical регрессий;
- настройки и пользовательские данные совместимы и сохраняются безопасно;
- release assets, checksum, manifests и attestations соответствуют одному source commit.

Ни один пункт не считается завершённым только по факту наличия кода: нужны тесты и соответствующий CI/ручной evidence.

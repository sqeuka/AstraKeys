const copy = {
  ru: {
    navigation: {
      home: "Главная",
      player: "Автоплеер",
      trainer: "Тренажёр",
      editor: "Редактор",
      converter: "Конвертер"
    },
    pageTitle: "Рабочее пространство",
    navCaption: "РАБОЧАЯ ОБЛАСТЬ",
    statusTitle: "Экспериментальная сборка",
    statusText: "Не заменяет стабильную версию 1.5.7.",
    heroKicker: "НОВАЯ АРХИТЕКТУРА",
    heroLineOne: "Меньше лишнего.",
    heroLineTwo: "Больше контроля.",
    heroDescription: "Проверяем компактный нативный движок, не затрагивая рабочую версию.",
    homeSectionKicker: "МОДУЛИ",
    homeSectionTitle: "Выбери рабочую область",
    cardDescriptions: {
      player: "Ввод нот и движок воспроизведения",
      trainer: "Ноты, модификаторы и обратная связь",
      editor: "Композиции и MIDI",
      converter: "Импорт и преобразование файлов"
    },
    workspaceKicker: "МОДУЛЬ ПРОТОТИПА",
    backHome: "← В меню",
    noticeTitle: "Это проверочный прототип",
    noticeText: "Пока работают только оболочка и Rust-парсер. Полное воспроизведение и другие модули ещё не перенесены.",
    parserKicker: "ЯДРО RUST",
    parserTitle: "Проверка нотной записи",
    parserLabel: "Текст нот",
    parseButton: "Разобрать ноты",
    parseTimedButton: "Разобрать таймлайн",
    scheduleButton: "Построить расписание",
    scheduleParsing: "Строю расписание воспроизведения…",
    scheduleParsed: "Событий в расписании: ",
    parseTimedParsing: "Разбираю временные события…",
    parseTimedParsed: "Временных событий: ",
    parseReady: "Результат обрабатывается Rust-функцией",
    parseInitial: "Нажми «Разобрать ноты», чтобы увидеть структуру.",
    parsing: "Обрабатываю…",
    parsed: "Распознано элементов: ",
    parseError: "Ошибка вызова Rust",
    footer: "AstraKeys · Предпросмотр нативной версии",
    localPreview: "Локальный предпросмотр"
  },
  en: {
    navigation: {
      home: "Home",
      player: "Auto-player",
      trainer: "Trainer",
      editor: "Editor",
      converter: "Converter"
    },
    pageTitle: "Workspace",
    navCaption: "WORKSPACE",
    statusTitle: "Experimental build",
    statusText: "Does not replace stable version 1.5.7.",
    heroKicker: "A NEW ARCHITECTURE",
    heroLineOne: "Less overhead.",
    heroLineTwo: "More control.",
    heroDescription: "Testing a compact native engine without touching the production app.",
    homeSectionKicker: "MODULES",
    homeSectionTitle: "Choose a workspace",
    cardDescriptions: {
      player: "Note input and playback engine",
      trainer: "Notes, modifiers and feedback",
      editor: "Compositions and MIDI",
      converter: "Import and file conversion"
    },
    workspaceKicker: "PROTOTYPE MODULE",
    backHome: "← Home",
    noticeTitle: "This is a test prototype",
    noticeText: "Only the shell and Rust parser work so far. Playback and the other modules have not been ported yet.",
    parserKicker: "RUST CORE",
    parserTitle: "Notation parser preview",
    parserLabel: "Note text",
    parseButton: "Parse notes",
    parseTimedButton: "Parse timed notes",
    scheduleButton: "Build playback schedule",
    scheduleParsing: "Building playback schedule…",
    scheduleParsed: "Scheduled events: ",
    parseTimedParsing: "Parsing timed events…",
    parseTimedParsed: "Timed events: ",
    parseReady: "The result is processed by a Rust function",
    parseInitial: "Press “Parse notes” to inspect the parsed structure.",
    parsing: "Parsing…",
    parsed: "Parsed tokens: ",
    parseError: "Rust invocation failed",
    footer: "AstraKeys · Native migration preview",
    localPreview: "Local preview"
  }
};

const icons = {
  home: "⌂",
  player: "▶",
  trainer: "♫",
  editor: "✎",
  converter: "⇄"
};

let language = "ru";
let currentSection = "home";
const byId = (id) => document.getElementById(id);
const invoke = window.__TAURI__ && window.__TAURI__.core && window.__TAURI__.core.invoke;

function setSection(section) {
  currentSection = Object.prototype.hasOwnProperty.call(icons, section) ? section : "home";
  const home = currentSection === "home";

  byId("home-view").classList.toggle("active", home);
  byId("workspace-view").classList.toggle("active", !home);
  byId("page-title").textContent = home
    ? copy[language].pageTitle
    : copy[language].navigation[currentSection];

  if (!home) {
    byId("workspace-title").textContent = copy[language].navigation[currentSection];
  }

  document.querySelectorAll(".nav, .card").forEach((button) => {
    button.classList.toggle("active", button.dataset.section === currentSection);
  });
}

function applyLanguage() {
  const text = copy[language];
  document.documentElement.lang = language;

  byId("language-toggle").textContent = language === "ru" ? "RU / EN" : "EN / RU";
  byId("nav-caption").textContent = text.navCaption;
  byId("status-title").textContent = text.statusTitle;
  byId("status-text").textContent = text.statusText;
  byId("hero-kicker").textContent = text.heroKicker;
  byId("hero-title-one").textContent = text.heroLineOne;
  byId("hero-title-two").textContent = text.heroLineTwo;
  byId("hero-description").textContent = text.heroDescription;
  byId("home-section-kicker").textContent = text.homeSectionKicker;
  byId("home-section-title").textContent = text.homeSectionTitle;
  byId("workspace-kicker").textContent = text.workspaceKicker;
  byId("back-home").textContent = text.backHome;
  byId("notice-title").textContent = text.noticeTitle;
  byId("notice-text").textContent = text.noticeText;
  byId("parser-kicker").textContent = text.parserKicker;
  byId("parser-title").textContent = text.parserTitle;
  byId("parser-label").textContent = text.parserLabel;
  byId("parse-button").textContent = text.parseButton;
  byId("parse-timed-button").textContent = text.parseTimedButton;
  byId("schedule-button").textContent = text.scheduleButton;
  byId("footer-label").textContent = text.footer;

  document.querySelectorAll(".nav").forEach((button) => {
    const key = button.dataset.section;
    button.textContent = icons[key] + "　" + text.navigation[key];
  });

  document.querySelectorAll(".card").forEach((button) => {
    const key = button.dataset.section;
    button.querySelector("b").textContent = text.navigation[key];
    button.querySelector("small").textContent = text.cardDescriptions[key];
  });

  if (byId("parse-output").dataset.hasResult !== "true") {
    byId("parse-output").textContent = text.parseInitial;
    byId("parse-status").textContent = text.parseReady;
  }

  setSection(currentSection);
}

document.querySelectorAll("[data-section]").forEach((button) => {
  button.addEventListener("click", () => setSection(button.dataset.section));
});

byId("back-home").addEventListener("click", () => setSection("home"));

byId("language-toggle").addEventListener("click", () => {
  language = language === "ru" ? "en" : "ru";
  applyLanguage();
});

byId("parse-timed-button").addEventListener("click", async () => {
  const text = copy[language];
  byId("parse-status").textContent = text.parseTimedParsing;

  try {
    if (!invoke) {
      throw new Error("Tauri bridge is unavailable");
    }

    const result = await invoke("parse_timed_song_text_preview", {
      text: byId("song-input").value,
      defaultGapMs: 150,
      holdMs: 120
    });

    byId("parse-output").textContent = JSON.stringify(result, null, 2);
    byId("parse-output").dataset.hasResult = "true";
    byId("parse-status").textContent = text.parseTimedParsed + (result ? result.length : 0);
  } catch (error) {
    byId("parse-output").textContent = String(error);
    byId("parse-output").dataset.hasResult = "true";
    byId("parse-status").textContent = text.parseError;
  }
});

byId("schedule-button").addEventListener("click", async () => {
  const text = copy[language];
  byId("parse-status").textContent = text.scheduleParsing;

  try {
    if (!invoke) {
      throw new Error("Tauri bridge is unavailable");
    }

    const result = await invoke("build_timed_schedule_preview", {
      text: byId("song-input").value,
      defaultGapMs: 150,
      holdMs: 120,
      speed: 1.0,
      startIndex: 0,
      limitSeconds: 0
    });

    byId("parse-output").textContent = JSON.stringify(result, null, 2);
    byId("parse-output").dataset.hasResult = "true";
    byId("parse-status").textContent = text.scheduleParsed + (result ? result.length : 0);
  } catch (error) {
    byId("parse-output").textContent = String(error);
    byId("parse-output").dataset.hasResult = "true";
    byId("parse-status").textContent = text.parseError;
  }
});

byId("parse-button").addEventListener("click", async () => {
  const text = copy[language];
  byId("parse-status").textContent = text.parsing;

  try {
    if (!invoke) {
      throw new Error("Tauri bridge is unavailable");
    }

    const result = await invoke("parse_song_text_preview", {
      text: byId("song-input").value
    });

    byId("parse-output").textContent = JSON.stringify(result, null, 2);
    byId("parse-output").dataset.hasResult = "true";
    byId("parse-status").textContent = text.parsed + result.length;
  } catch (error) {
    byId("parse-output").textContent = String(error);
    byId("parse-output").dataset.hasResult = "true";
    byId("parse-status").textContent = text.parseError;
  }
});

(async () => {
  try {
    if (!invoke) {
      throw new Error("Tauri bridge is unavailable");
    }

    const info = await invoke("native_app_info");
    const keyboard = await invoke("keyboard_backend_info");
    byId("build-info").textContent =
      info.version + " · " + info.target + " · " + info.runtime +
      " · " + keyboard[0] + (keyboard[1] ? " · ready" : " · unavailable");
  } catch (_) {
    byId("build-info").textContent = copy[language].localPreview;
  }
})();

applyLanguage();

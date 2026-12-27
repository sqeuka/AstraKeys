from PyQt6 import QtWidgets

from astrakeys_ui.playlist_controller import PlaylistController


def test_playlist_controller_uses_injected_backup_and_playlist_store():
    from types import SimpleNamespace



    class FakePlaylistStore:
        def __init__(self):
            self.saved = None

        def save(self, songs):
            self.saved = list(songs)
            return True

    store = FakePlaylistStore()
    host = SimpleNamespace(
        bot=SimpleNamespace(playlist=[("Moonlight", "qwe")]),
        playlist_store=store,
    )
    backups = []
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key,
        backup_playlist=lambda: backups.append("backup"),
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
        bulk_worker_factory=lambda _paths: None,
    )

    assert controller._save_playlist_silent() is True
    assert backups == ["backup"]
    assert store.saved == [("Moonlight", "qwe")]


def test_playlist_controller_import_does_not_load_application_composition_root():
    import subprocess
    import sys

    script = (
        "import sys; "
        "import astrakeys_ui.playlist_controller; "
        "assert 'AstraKeys' not in sys.modules"
    )

    subprocess.run([sys.executable, "-c", script], check=True)

def _bulk_controller_host(existing, *, save_result=True):
    from types import SimpleNamespace

    class FakeBot:
        def __init__(self):
            self.playlist = list(existing)
            self.song_index = 0
            self.song_name = existing[0][0] if existing else ""
            self.song = existing[0][1] if existing else ""
            self.note_index = 0
            self.frozen_note_index = 0
            self.playback_start_index = 0
            self.progress = 0
            self.reset_count = 0
            self.profile_count = 0

        def sanitize_song(self, content):
            return str(content or "")

        def _reset_ctrl_state(self):
            self.reset_count += 1

        def _apply_song_profile(self):
            self.profile_count += 1

    class FakeControl:
        def __init__(self):
            self.text = ""
            self.row = -1

        def clear(self):
            self.text = ""

        def setCurrentRow(self, row):
            self.row = row

    class FakeStatus:
        def setText(self, value):
            self.text = value

    bot = FakeBot()
    host = SimpleNamespace(
        bot=bot,
        _save_playlist_silent=lambda: save_result,
        refresh_list=lambda: setattr(host, "refresh_count", host.refresh_count + 1),
        refresh_count=0,
        local_search_input=FakeControl(),
        _local_playlist_search_timer=SimpleNamespace(stop=lambda: None),
        song_list=FakeControl(),
        status_label=FakeStatus(),
        trainer_panel=SimpleNamespace(refresh_songs=lambda: None),
    )
    return host


def test_bulk_import_deduplicates_content_and_allocates_unique_names(monkeypatch):


    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *_args: None)
    host = _bulk_controller_host([("Existing", "q w e")])
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    assert controller._finish_bulk_import(
        [
            ("Existing", "r t y"),
            ("Duplicate content", "q w e"),
            ("Another", "u i o"),
            ("Empty", ""),
        ],
        [],
    )
    assert [content for _name, content in host.bot.playlist] == [
        "q w e",
        "r t y",
        "u i o",
    ]
    names = [name.casefold() for name, _content in host.bot.playlist]
    assert len(names) == len(set(names))
    assert host.refresh_count == 1
    assert host.status_label.text == "playlist.bulk_added"


def test_bulk_import_rolls_back_playlist_when_atomic_save_fails(monkeypatch):


    warnings = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *args: warnings.append(args))
    host = _bulk_controller_host([("Existing", "q w e")], save_result=False)
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )
    before = list(host.bot.playlist)

    assert controller._finish_bulk_import([("New", "r t y")], []) is False
    assert host.bot.playlist == before
    assert host.refresh_count == 1
    assert len(warnings) == 1


def test_bulk_import_initializes_active_song_only_after_successful_save(monkeypatch):


    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *_args: None)
    host = _bulk_controller_host([])
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    assert controller._finish_bulk_import([("First", "q w e")], [])
    assert host.bot.song == "q w e"
    assert host.bot.song_name == "First"
    assert host.bot.song_index == 0
    assert host.bot.reset_count == 1
    assert host.song_list.row == 0


def test_playlist_controller_is_a_gui_affine_qobject_when_host_is_qt_widget():


    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    host = QtWidgets.QWidget()
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    assert controller.parent() is host
    assert controller.thread() == application.thread()
    host.close()

def test_playlist_controller_commit_rolls_back_failed_persistence():
    from types import SimpleNamespace


    original = [("Before", "q w e")]
    host = SimpleNamespace(
        bot=SimpleNamespace(playlist=list(original)),
        _save_playlist_silent=lambda: False,
        refresh_count=0,
        refresh_list=lambda: setattr(host, "refresh_count", host.refresh_count + 1),
    )
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    assert not controller._commit_playlist([("After", "r t y")])
    assert host.bot.playlist == original
    assert host.refresh_count == 1


def test_playlist_controller_commit_keeps_candidate_after_successful_save():
    from types import SimpleNamespace


    host = SimpleNamespace(
        bot=SimpleNamespace(playlist=[("Before", "q w e")]),
        _save_playlist_silent=lambda: True,
        refresh_list=lambda: None,
    )
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    candidate = [("After", "r t y")]
    assert controller._commit_playlist(candidate)
    assert host.bot.playlist == candidate


def test_playlist_controller_add_does_not_change_playlist_when_save_fails(monkeypatch):
    from types import SimpleNamespace



    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *_a, **_k: ("New", True))
    warnings = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *args: warnings.append(args))

    original = [("Existing", "q w e")]
    host = SimpleNamespace(
        bot=SimpleNamespace(playlist=list(original)),
        song_input=SimpleNamespace(toPlainText=lambda: "r t y"),
        playlist_service=SimpleNamespace(
            add_song=lambda *_a, **_k: SimpleNamespace(
                reason=None,
                songs=original + [("New", "r t y")],
                was_empty=False,
                index=1,
                name="New",
                content="r t y",
            )
        ),
        _save_playlist_silent=lambda: False,
        refresh_count=0,
        refresh_list=lambda: setattr(host, "refresh_count", host.refresh_count + 1),
    )
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    controller.add_song()

    assert host.bot.playlist == original
    assert host.refresh_count == 1
    assert len(warnings) == 1

def test_remove_song_keeps_playback_untouched_when_playlist_save_fails(monkeypatch):
    from types import SimpleNamespace



    original = [("Current", "q w e"), ("Next", "r t y")]
    calls = {"stop": 0, "release": 0, "refresh": 0, "warning": 0}
    bot = SimpleNamespace(
        playlist=list(original),
        song_index=0,
        is_playback=True,
        playing=True,
        stop_playback=lambda: calls.__setitem__("stop", calls["stop"] + 1),
        release_all=lambda: calls.__setitem__("release", calls["release"] + 1),
    )
    host = SimpleNamespace(
        bot=bot,
        song_list=SimpleNamespace(currentRow=lambda: 0),
        playlist_service=SimpleNamespace(
            remove_song=lambda *_args: SimpleNamespace(
                songs=[("Next", "r t y")],
                selected_index=0,
                removed_current=True,
            )
        ),
        _save_playlist_silent=lambda: False,
        refresh_list=lambda: calls.__setitem__("refresh", calls["refresh"] + 1),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *_args: QtWidgets.QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *_args: calls.__setitem__("warning", calls["warning"] + 1),
    )
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    controller.remove_song()

    assert bot.playlist == original
    assert bot.is_playback is True
    assert bot.playing is True
    assert calls == {"stop": 0, "release": 0, "refresh": 1, "warning": 1}


def test_bulk_import_deduplicates_case_and_whitespace_variants(monkeypatch):
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *_args: None)
    host = _bulk_controller_host([("Existing", "q  w e")])
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )
    assert controller._finish_bulk_import(
        [("Duplicate", "Q W   E"), ("New", "r t y")], []
    )
    assert [content for _name, content in host.bot.playlist] == ["q  w e", "r t y"]


def test_bulk_import_summary_translation_contains_real_line_breaks():
    from astrakeys_ui.translations import LANGUAGES

    for language in ("ru", "en"):
        summary = LANGUAGES[language]["playlist.bulk_summary"].format(
            added=1, skipped=2, errors=3
        )
        first_errors = LANGUAGES[language]["playlist.bulk_first_errors"].format(
            details="broken.mid"
        )
        assert summary.splitlines() == [
            "Добавлено: 1" if language == "ru" else "Added: 1",
            "Пропущено: 2" if language == "ru" else "Skipped: 2",
            "Ошибок файлов: 3" if language == "ru" else "File errors: 3",
        ]
        assert first_errors.startswith("\n\n")
        assert "broken.mid" in first_errors
        assert "\\n" not in summary


def test_save_playlist_does_not_report_success_when_persistence_returns_false(
    monkeypatch,
):
    from types import SimpleNamespace

    warnings = []
    information = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: warnings.append(args),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "information",
        lambda *args: information.append(args),
    )
    host = SimpleNamespace(_save_playlist_silent=lambda: False)
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    assert controller.save_playlist() is False
    assert len(warnings) == 1
    assert warnings[0][2] == "playlist.save_failed"
    assert information == []


def test_save_playlist_reports_success_only_after_persistence_succeeds(
    monkeypatch,
):
    from types import SimpleNamespace

    warnings = []
    information = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: warnings.append(args),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "information",
        lambda *args: information.append(args),
    )
    host = SimpleNamespace(_save_playlist_silent=lambda: True)
    controller = PlaylistController(
        host,
        translate=lambda key, **values: key,
        backup_playlist=lambda: None,
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

    assert controller.save_playlist() is True
    assert warnings == []
    assert len(information) == 1


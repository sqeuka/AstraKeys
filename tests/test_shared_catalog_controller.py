from __future__ import annotations

from types import SimpleNamespace

from PyQt6 import QtWidgets

from astrakeys_ui.shared_catalog_controller import SharedCatalogController


class FakeList:
    def __init__(self):
        self.items = []
        self.signals_blocked = False

    def blockSignals(self, value):
        old = self.signals_blocked
        self.signals_blocked = bool(value)
        return old

    def clear(self):
        self.items.clear()

    def addItem(self, item):
        self.items.append(item)


class FakeSearch:
    def __init__(self, value=""):
        self.value = value

    def text(self):
        return self.value


class FakeLabel:
    def __init__(self):
        self.value = ""

    def setText(self, value):
        self.value = value


_APP = None


def _application():
    global _APP
    if _APP is None:
        _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    return _APP


def _controller(*, search="", webengine=False):
    _application()
    host = SimpleNamespace(
        bot=SimpleNamespace(
            sanitize_song=lambda value: str(value or ""),
            playlist=[],
        ),
        bundled_shared_catalog=[
            ("Bundled", "q w e"),
            ("Duplicate bundled", "r t y"),
        ],
        online_shared_catalog=[
            ("Duplicate online", "q w e"),
            ("Online", "a s d"),
        ],
        shared_catalog=[],
        _online_catalog_loaded=True,
        shared_search_input=FakeSearch(search),
        shared_song_list=FakeList(),
        shared_catalog_info=FakeLabel(),
    )
    controller = SharedCatalogController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        has_webengine=webengine,
        vp_sheets_url="https://example.invalid/vp",
        app_data_dir="/tmp/astrakeys",
        bundled_playlist_file="/tmp/catalog.json",
        browser_dialog_factory=lambda **_kwargs: None,
        catalog_worker_factory=lambda: None,
    )
    return host, controller


def test_catalog_controller_merges_bundled_and_online_songs_without_duplicates():
    host, controller = _controller()

    controller._combine_shared_catalogs()

    assert host.shared_catalog == [
        ("Bundled", "q w e"),
        ("Duplicate bundled", "r t y"),
        ("Online", "a s d"),
    ]
    assert [item.text() for item in host.shared_song_list.items] == [
        "Bundled",
        "Duplicate bundled",
        "Online",
    ]
    assert host.shared_catalog_info.value == "playlist.shared_count"


def test_catalog_controller_filters_visible_songs_without_mutating_catalog():
    host, controller = _controller(search="online")

    controller._combine_shared_catalogs()

    assert len(host.shared_catalog) == 3
    assert [item.text() for item in host.shared_song_list.items] == ["Online"]
    assert host.shared_catalog_info.value == "playlist.shared_count"


def test_catalog_controller_reports_empty_catalogue_after_successful_load():
    host, controller = _controller()
    host.bundled_shared_catalog = []
    host.online_shared_catalog = []

    controller._combine_shared_catalogs()

    assert host.shared_catalog == []
    assert host.shared_catalog_info.value == "playlist.online_empty"


def test_catalog_controller_restores_list_signals_after_refresh():
    host, controller = _controller()

    controller.refresh_shared_catalog()

    assert host.shared_song_list.signals_blocked is False


def test_catalog_controller_import_does_not_load_application_composition_root():
    import subprocess
    import sys

    script = (
        "import sys; "
        "import astrakeys_ui.shared_catalog_controller; "
        "assert 'AstraKeys' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], check=True)

def test_catalog_controller_is_affine_to_its_host_gui_thread():
    application = _application()
    host = QtWidgets.QWidget()
    controller = SharedCatalogController(
        host,
        translate=lambda key, **values: key,
        has_webengine=False,
        vp_sheets_url="https://example.invalid/vp",
        app_data_dir="/tmp/astrakeys",
        bundled_playlist_file="/tmp/catalog.json",
        browser_dialog_factory=lambda **_kwargs: None,
        catalog_worker_factory=lambda: None,
    )

    assert controller.parent() is host
    assert controller.thread() == application.thread()
    host.close()

def test_catalog_controller_releases_thread_and_worker_references_after_finish():
    host, controller = _controller()
    host._shared_catalog_thread = object()
    host._shared_catalog_worker = object()

    controller._on_catalog_thread_finished()

    assert host._shared_catalog_thread is None
    assert host._shared_catalog_worker is None


def test_importing_shared_catalog_controller_does_not_load_application_composition_root():
    import subprocess
    import sys

    script = (
        "import sys; "
        "import astrakeys_ui.shared_catalog_controller; "
        "assert 'AstraKeys' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], check=True)


def test_importing_first_vp_song_resets_playback_start_index():
    host, controller = _controller()
    bot = SimpleNamespace(
        playlist=[],
        sanitize_song=lambda value: str(value or ""),
        song_index=0,
        song_name="",
        song="",
        note_index=18,
        frozen_note_index=18,
        playback_start_index=18,
        progress=0.8,
        _reset_ctrl_state=lambda: None,
        _apply_song_profile=lambda: None,
    )
    host.bot = bot
    host.playlist_service = SimpleNamespace(
        add_song=lambda *_args, **_kwargs: SimpleNamespace(
            reason=None,
            songs=[("Imported", "q w e")],
            name="Imported",
            content="q w e",
            was_empty=True,
        )
    )
    host.playlist_controller = SimpleNamespace(
        _commit_playlist=lambda songs: setattr(bot, "playlist", list(songs)) or True
    )
    host.local_search_input = SimpleNamespace(clear=lambda: None)
    host._local_playlist_search_timer = SimpleNamespace(stop=lambda: None)
    host.refresh_list = lambda: None
    host.playlist_tabs = SimpleNamespace(setCurrentIndex=lambda _index: None)
    host.song_list = SimpleNamespace(setCurrentRow=lambda _row: None)
    host.refresh = lambda: None
    host.status_label = SimpleNamespace(setText=lambda _text: None)

    assert controller._add_song_to_local("Imported", "q w e") is True
    assert bot.song == "q w e"
    assert bot.playback_start_index == 0
    assert bot.note_index == 0

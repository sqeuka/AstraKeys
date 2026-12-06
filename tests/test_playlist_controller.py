def test_playlist_controller_uses_injected_backup_and_playlist_store():
    from types import SimpleNamespace

    from astrakeys_ui.playlist_controller import PlaylistController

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

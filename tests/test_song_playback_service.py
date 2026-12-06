from __future__ import annotations

import subprocess
import sys


def test_song_playback_service_import_does_not_load_qt_or_main_module():
    script = (
        "import sys; "
        "import astrakeys_app.song_playback_service; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert not any(name == 'PyQt6' or name.startswith('PyQt6.') "
        "for name in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", script], check=True)


def test_legacy_play_song_method_delegates_to_application_service(monkeypatch):
    from AstraKeys import RobloxPianoBot
    from astrakeys_app.song_playback_service import SongPlaybackService

    host = object()
    called = []
    monkeypatch.setattr(
        SongPlaybackService,
        "run",
        staticmethod(lambda actual_host: called.append(actual_host)),
    )

    RobloxPianoBot.play_song(host)

    assert called == [host]

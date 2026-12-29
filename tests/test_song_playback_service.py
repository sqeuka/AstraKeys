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



def test_song_playback_service_exits_when_shutdown_is_requested(monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService

    stop_event = Event()
    calls = []
    host = SimpleNamespace(
        _current_chord_ctrl=False,
        _release_ctrl=lambda: calls.append("release_ctrl"),
        release_all=lambda: calls.append("release_all"),
    )
    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        lambda _seconds: stop_event.set(),
    )

    SongPlaybackService.run(host, stop_event=stop_event)

    assert stop_event.is_set()
    assert calls == ["release_ctrl", "release_all"]



def test_targeted_output_failure_stops_song_loop_and_releases_notes(monkeypatch):
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService
    from astrakeys_platform.roblox_input import RobloxInputTargetError

    calls = []
    host = SimpleNamespace(
        song="a",
        is_playback=False,
        restart=False,
        note_index=0,
        frozen_note_index=0,
        progress=0,
        current_transpose=0,
        initial_transpose=0,
        playing=True,
        skip_notes=0,
        _ctrl_pending=False,
        freeze_note=False,
        hold_star=False,
        _pedal_generation=0,
        _pedal_pressed_generation=0,
        _pedal_released_at=None,
        auto_play_no_pedal=True,
        bpm=120,
        speed=1.0,
        _current_chord_ctrl=False,
        mode=1,
        _force_release_all=False,
        keyboard=SimpleNamespace(requires_target_window=True),
        _consume_restart_request=lambda: False,
        _consume_skip_request=lambda: 0,
        _update_overlay_notes=lambda: None,
        _release_ctrl=lambda: calls.append("release_ctrl"),
        release_all=lambda: calls.append("release_all"),
        _record_event=lambda *_args, **_kwargs: None,
        _press_chord_groups=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RobloxInputTargetError("Roblox Player was closed")
        ),
        _log_play_end=lambda: calls.append("log_end"),
        _gui_update=lambda: calls.append("gui_update"),
    )
    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        lambda _seconds: None,
    )

    SongPlaybackService.run(host)

    assert host.playing is False
    assert "release_all" in calls
    assert "log_end" in calls
    assert "gui_update" in calls

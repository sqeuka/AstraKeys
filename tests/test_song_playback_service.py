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


def test_playback_recovery_releases_partially_pressed_chord_before_cursor_advances(
    monkeypatch,
):
    from threading import Event
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService

    stop_event = Event()
    calls = []

    def press_chord_then_fail(*_args, **_kwargs):
        calls.append("partial_note_press")
        raise RuntimeError("simulated failure after first key-down")

    def release_all():
        calls.append("release_all")
        stop_event.set()

    host = SimpleNamespace(
        song="q",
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
        _consume_restart_request=lambda: False,
        _consume_skip_request=lambda: 0,
        _update_overlay_notes=lambda: None,
        _release_active_chord=lambda *_args, **_kwargs: calls.append(
            "release_active_chord"
        ),
        _release_ctrl=lambda: calls.append("release_ctrl"),
        release_all=release_all,
        _handle_transpose=lambda _target: None,
        _gui_update=lambda: None,
        _log_play_end=lambda: None,
        _frozen_loop=lambda *_args: None,
        _get_pedal_release_time=lambda _generation: None,
        _record_event=lambda *_args, **_kwargs: None,
        _press_chord_groups=press_chord_then_fail,
        _wait_pedal_release=lambda **_kwargs: None,
        _wait_until=lambda *_args, **_kwargs: None,
        _release_chord_with_delays=lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        lambda _seconds: None,
    )

    SongPlaybackService.run(host, stop_event=stop_event)

    assert stop_event.is_set()
    assert calls.count("partial_note_press") == 1
    # One emergency flush handles the exception; the worker's finalizer may
    # call it again while exiting, so repeated release-all must be harmless.
    assert calls.count("release_all") >= 1


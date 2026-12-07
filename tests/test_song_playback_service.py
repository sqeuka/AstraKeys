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




def test_playback_exception_releases_all_even_before_chord_state_is_returned(monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService

    stop_event = Event()
    calls = []

    def fail_during_press(*_args, **_kwargs):
        calls.append("partial_press")
        raise RuntimeError("keyboard failed during chord press")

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
        hold_star=True,
        _pedal_generation=1,
        _pedal_pressed_generation=1,
        _pedal_released_at=None,
        auto_play_no_pedal=False,
        bpm=120,
        speed=1.0,
        _current_chord_ctrl=False,
        mode=1,
        _force_release_all=False,
        _consume_restart_request=lambda: False,
        _consume_skip_request=lambda: 0,
        _update_overlay_notes=lambda: None,
        _record_event=lambda *_args, **_kwargs: None,
        _press_chord_groups=fail_during_press,
        _release_active_chord=lambda *_args, **_kwargs: calls.append("release_chord"),
        _release_ctrl=lambda: calls.append("release_ctrl"),
        release_all=lambda: calls.append("release_all"),
        _handle_transpose=lambda *_args: None,
        _gui_update=lambda: None,
        _log_play_end=lambda: None,
        _frozen_loop=lambda *_args: None,
        _get_pedal_release_time=lambda _generation: None,
        _wait_pedal_release=lambda **_kwargs: None,
        _wait_until=lambda *_args, **_kwargs: None,
    )

    def stop_after_recovery(delay):
        if delay == 0.05:
            stop_event.set()

    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        stop_after_recovery,
    )

    SongPlaybackService.run(host, stop_event=stop_event)

    assert stop_event.is_set()
    assert calls.count("partial_press") == 1
    assert calls.count("release_all") >= 2


def test_timed_song_mode_releases_any_previous_text_chord(monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService
    from astrakeys_core.notes import TIMED_MARKER

    stop_event = Event()
    calls = []
    host = SimpleNamespace(
        song=TIMED_MARKER + "q {0ms press}",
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
        auto_play_no_pedal=False,
        bpm=120,
        speed=1.0,
        _current_chord_ctrl=False,
        mode=1,
        _force_release_all=False,
        _release_ctrl=lambda: calls.append("release_ctrl"),
        release_all=lambda: calls.append("release_all"),
    )

    def stop_after_timed_wait(delay):
        if delay == 0.1:
            stop_event.set()

    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        stop_after_timed_wait,
    )
    SongPlaybackService.run(host, stop_event=stop_event)

    assert stop_event.is_set()
    assert calls == ["release_ctrl", "release_ctrl", "release_all"]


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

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
    sleep_calls = []
    host = SimpleNamespace(
        song="",
        is_playback=False,
        playing=False,
        _current_chord_ctrl=False,
        _force_release_all=False,
        _consume_restart_request=lambda: False,
        _update_overlay_notes=lambda: None,
        _release_ctrl=lambda: calls.append("release_ctrl"),
        release_all=lambda: calls.append("release_all"),
    )

    def request_shutdown(seconds):
        sleep_calls.append(seconds)
        stop_event.set()

    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        request_shutdown,
    )

    SongPlaybackService.run(host, stop_event=stop_event)

    assert stop_event.is_set()
    assert sleep_calls == [0.05]
    assert calls == ["release_ctrl", "release_ctrl", "release_all"]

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



def test_pedal_playback_waits_for_the_pedal_up_edge(monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService

    stop_event = Event()
    calls = []
    cancellation_states = []
    host = SimpleNamespace(
        song="q w",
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
        _pedal_generation=7,
        _pedal_pressed_generation=7,
        _pedal_released_at=None,
        auto_play_no_pedal=False,
        bpm=120,
        speed=1.0,
        _current_chord_ctrl=False,
        mode=1,
        _force_release_all=False,
        _song_generation=0,
        keyboard=None,
        _consume_restart_request=lambda: False,
        _consume_skip_request=lambda: 0,
        _update_overlay_notes=lambda: None,
        _release_ctrl=lambda: None,
        release_all=lambda: calls.append(("release_all",)),
        _record_event=lambda *_args, **_kwargs: None,
        _press_chord_groups=lambda no_ctrl, with_ctrl, **_kwargs: {
            key: 0.0 for key in (*no_ctrl, *with_ctrl)
        },
        _release_active_chord=lambda chord, ctrl=False: calls.append(
            ("release_chord", tuple(chord), ctrl)
        ),
        _handle_transpose=lambda _target: None,
        _gui_update=lambda: None,
        _log_play_end=lambda: None,
        _frozen_loop=lambda *_args: None,
        _get_pedal_release_time=lambda _generation: None,
        _wait_until=lambda *_args, **_kwargs: True,
        _release_chord_with_delays=lambda *_args, **_kwargs: None,
    )

    def wait_for_pedal_up(*, timeout=None, cancel_fn=None):
        # The pedal is still down here. That state is the thing we are waiting
        # for, not a reason to cancel the wait.
        cancellation_states.append(cancel_fn())
        host.hold_star = False
        host._pedal_generation += 1
        stop_event.set()

    host._wait_pedal_release = wait_for_pedal_up
    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        lambda _seconds: None,
    )

    SongPlaybackService.run(host, stop_event=stop_event)

    assert cancellation_states == [False]
    assert ("release_chord", ("q",), False) in calls


def test_pedal_wait_detects_a_fast_release_and_repress_between_polls(monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService

    stop_event = Event()
    cancellation_states = []
    host = SimpleNamespace(
        song="q w",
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
        _pedal_generation=11,
        _pedal_pressed_generation=11,
        _pedal_released_at=None,
        auto_play_no_pedal=False,
        bpm=120,
        speed=1.0,
        _current_chord_ctrl=False,
        mode=1,
        _force_release_all=False,
        _song_generation=0,
        keyboard=None,
        _consume_restart_request=lambda: False,
        _consume_skip_request=lambda: 0,
        _update_overlay_notes=lambda: None,
        _release_ctrl=lambda: None,
        release_all=lambda: None,
        _record_event=lambda *_args, **_kwargs: None,
        _press_chord_groups=lambda no_ctrl, with_ctrl, **_kwargs: {
            key: 0.0 for key in (*no_ctrl, *with_ctrl)
        },
        _release_active_chord=lambda *_args, **_kwargs: None,
        _handle_transpose=lambda _target: None,
        _gui_update=lambda: None,
        _log_play_end=lambda: None,
        _frozen_loop=lambda *_args: None,
        _get_pedal_release_time=lambda _generation: None,
        _wait_until=lambda *_args, **_kwargs: True,
        _release_chord_with_delays=lambda *_args, **_kwargs: None,
    )

    def simulate_missed_complete_pedal_cycle(*, timeout=None, cancel_fn=None):
        cancellation_states.append(cancel_fn())
        # Physical release and repress happen between watchdog polls. The
        # final down state matches the initial one, but the generation differs.
        host.hold_star = False
        host._pedal_generation += 1
        assert cancel_fn() is True
        host.hold_star = True
        host._pedal_generation += 1
        stop_event.set()

    host._wait_pedal_release = simulate_missed_complete_pedal_cycle
    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        lambda _seconds: None,
    )

    SongPlaybackService.run(host, stop_event=stop_event)

    assert cancellation_states == [False]


def test_generic_output_failure_stops_song_instead_of_retrying(monkeypatch):
    from types import SimpleNamespace

    from astrakeys_app.song_playback_service import SongPlaybackService
    from astrakeys_platform.keyboard import PlaybackOutputError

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
        _song_generation=0,
        keyboard=SimpleNamespace(requires_target_window=False),
        _consume_restart_request=lambda: False,
        _consume_skip_request=lambda: 0,
        _update_overlay_notes=lambda: None,
        _release_ctrl=lambda: calls.append("release_ctrl"),
        release_all=lambda: calls.append("release_all"),
        _record_event=lambda *_args, **_kwargs: None,
        _press_chord_groups=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            PlaybackOutputError("keyboard driver rejected key-down")
        ),
        _log_play_end=lambda: calls.append("log_end"),
        _gui_update=lambda: calls.append("gui_update"),
    )
    monkeypatch.setattr(
        "astrakeys_app.song_playback_service.time.sleep",
        lambda _seconds: calls.append("sleep"),
    )

    SongPlaybackService.run(host)

    assert host.playing is False
    assert calls.count("release_all") == 1
    assert calls.count("release_ctrl") == 1
    assert "log_end" in calls
    assert "gui_update" in calls
    assert "sleep" not in calls

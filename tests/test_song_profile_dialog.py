from __future__ import annotations

from PyQt6 import QtWidgets

from astrakeys_ui.song_profile import SongProfileDialog


class FakeBot:
    def __init__(self):
        self.song_profiles = {}
        self.bpm = 120
        self.speed = 1.0
        self.auto_play_no_pedal = True


_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


def _create_dialog(bot, saved):
    return SongProfileDialog(
        bot,
        "Example",
        translate=lambda key: key,
        button_factory=QtWidgets.QPushButton,
        normalize_bpm=lambda value: max(1, min(1000, int(value))),
        save_callback=lambda profiles: saved.append(dict(profiles)),
    )


def test_song_profile_dialog_loads_bot_defaults_when_profile_is_missing():
    _get_application()
    dialog = _create_dialog(FakeBot(), [])

    assert dialog.use_chk.isChecked() is False
    assert dialog.mode_cb.currentIndex() == 0
    assert dialog.bpm.value() == 120
    assert dialog.speed.value() == 1.0
    dialog.close()


def test_song_profile_dialog_loads_existing_profile_and_clamps_mode():
    _get_application()
    bot = FakeBot()
    bot.song_profiles["Example"] = {"mode": 9, "bpm": 1200, "speed": 1.25}
    saved = []
    dialog = _create_dialog(bot, saved)

    assert dialog.use_chk.isChecked() is True
    assert dialog.mode_cb.currentIndex() == 1
    assert dialog.bpm.value() == 1000
    assert dialog.speed.value() == 1.25
    dialog.close()


def test_song_profile_dialog_saves_enabled_profile_and_calls_callback():
    _get_application()
    bot = FakeBot()
    saved = []
    dialog = _create_dialog(bot, saved)
    dialog.use_chk.setChecked(True)
    dialog.mode_cb.setCurrentIndex(1)
    dialog.bpm.setValue(156)
    dialog.speed.setValue(1.35)

    dialog._save()

    assert bot.song_profiles["Example"] == {
        "mode": 2,
        "bpm": 156,
        "speed": 1.35,
    }
    assert saved == [bot.song_profiles]
    assert dialog.result() == QtWidgets.QDialog.DialogCode.Accepted
    dialog.close()


def test_song_profile_dialog_removes_disabled_and_deleted_profiles():
    _get_application()
    bot = FakeBot()
    bot.song_profiles["Example"] = {"mode": 2, "bpm": 150, "speed": 1.2}
    saved = []
    dialog = _create_dialog(bot, saved)
    dialog.use_chk.setChecked(False)

    dialog._save()
    assert "Example" not in bot.song_profiles
    assert saved[-1] == {}

    bot.song_profiles["Example"] = {"mode": 2, "bpm": 150, "speed": 1.2}
    dialog._delete()
    assert "Example" not in bot.song_profiles
    assert saved[-1] == {}
    dialog.close()


def test_song_profile_dialog_hides_tempo_controls_when_bot_is_no_pedal():
    _get_application()
    bot = FakeBot()
    bot.auto_play_no_pedal = False
    dialog = _create_dialog(bot, [])

    assert dialog.bpm.isHidden()
    assert dialog.bpm_label.isHidden()
    dialog.close()

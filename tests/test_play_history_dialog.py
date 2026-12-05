from __future__ import annotations

from PyQt6 import QtWidgets

from astrakeys_ui.play_history import PlayHistoryDialog


class FakeBot:
    def __init__(self, play_history):
        self.play_history = list(play_history)


_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


def _create_dialog(bot, saved):
    return PlayHistoryDialog(
        bot,
        translate=lambda key: {
            "history.title": "Playback history",
            "history.clear": "Clear",
            "history.stopped_after": "stopped after",
            "history.empty": "History is empty",
            "ui.close": "Close",
        }.get(key, key),
        button_factory=QtWidgets.QPushButton,
        save_callback=lambda entries: saved.append(list(entries)),
    )


def test_play_history_dialog_displays_newest_entries_first_and_formats_duration():
    _get_application()
    bot = FakeBot(
        [
            {"name": "First", "start": "2026-12-01T10:15:00", "duration": 0},
            {"name": "Second", "start": "2026-12-02T11:30:00", "duration": 42.8},
        ]
    )
    dialog = _create_dialog(bot, [])

    assert dialog.list.count() == 2
    assert dialog.list.item(0).text() == "02.12 11:30 — Second  ·  stopped after 42с"
    assert dialog.list.item(1).text() == "01.12 10:15 — First"
    dialog.close()


def test_play_history_dialog_shows_only_the_newest_300_entries():
    _get_application()
    entries = [
        {"name": f"Song {index}", "start": "", "duration": 0}
        for index in range(305)
    ]
    dialog = _create_dialog(FakeBot(entries), [])

    assert dialog.list.count() == 300
    assert dialog.list.item(0).text() == " — Song 304"
    assert dialog.list.item(299).text() == " — Song 5"
    dialog.close()


def test_play_history_dialog_uses_empty_message_and_clears_through_callback():
    _get_application()
    bot = FakeBot([])
    saved = []
    dialog = _create_dialog(bot, saved)

    assert dialog.list.count() == 1
    assert dialog.list.item(0).text() == "History is empty"

    bot.play_history = [{"name": "Song", "start": "", "duration": 0}]
    dialog._clear()

    assert bot.play_history == []
    assert saved == [[]]
    assert dialog.list.count() == 1
    assert dialog.list.item(0).text() == "History is empty"
    dialog.close()

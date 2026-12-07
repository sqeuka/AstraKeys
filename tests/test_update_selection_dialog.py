from __future__ import annotations

from PyQt6 import QtWidgets

from astrakeys_ui.update_selection import UpdateSelectionDialog


def _application():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _translate(key: str, **kwargs) -> str:
    return key.format(**kwargs) if kwargs else key


def _releases():
    return [
        {
            "version": "2.0.0",
            "published_at": "2026-12-01T10:00:00Z",
            "variants": {"full": {"filename": "AstraKeys-full.exe"}, "lite": {"filename": "AstraKeys-lite.exe"}},
        },
        {
            "version": "1.9.0",
            "published_at": "2026-11-01T10:00:00Z",
            "variants": {"full": {"filename": "AstraKeys-full.exe"}},
        },
    ]


def test_update_selection_dialog_preserves_edition_and_release_selection():
    app = _application()
    dialog = UpdateSelectionDialog(
        _releases(), "lite", translate=_translate, update_flavors=("full", "lite")
    )

    release, flavor = dialog.selected_update()

    assert release["version"] == "2.0.0"
    assert flavor == "lite"
    assert dialog.flavor_combo.count() == 2

    dialog.version_combo.setCurrentIndex(1)
    release, flavor = dialog.selected_update()

    assert release["version"] == "1.9.0"
    assert flavor == "full"
    dialog.close()
    app.processEvents()


def test_update_selection_dialog_handles_empty_and_invalid_flavor():
    app = _application()
    dialog = UpdateSelectionDialog(
        [], "unknown", translate=_translate, update_flavors=("full", "lite")
    )

    assert dialog.selected_update() == (None, None)
    assert dialog.note_label.text() == "update.no_compatible"
    dialog.close()
    app.processEvents()

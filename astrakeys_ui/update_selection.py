"""Release edition selection dialog with injected application localization."""

from __future__ import annotations

from PyQt6 import QtWidgets


class UpdateSelectionDialog(QtWidgets.QDialog):
    """Let a user choose a stable release and the Full/Lite edition."""

    def __init__(self, releases, current_flavor, parent=None, *, translate, update_flavors):
        super().__init__(parent)
        if not callable(translate):
            raise TypeError("translate must be callable")
        self._tr = translate
        self._update_flavors = tuple(update_flavors)
        self.releases = list(releases)
        self.current_flavor = current_flavor if current_flavor in self._update_flavors else "full"
        self.setWindowTitle(self._tr("update.choose_title"))
        self.setMinimumWidth(420)

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.version_combo = QtWidgets.QComboBox()
        for release in self.releases:
            published = sself._tr(release.get("published_at") or "")[:10]
            label = f"v{release['version']}"
            if published:
                label += f"  ·  {published}"
            self.version_combo.addItem(label, release)
        self.flavor_combo = QtWidgets.QComboBox()
        form.addRow(self._tr("update.choose_version"), self.version_combo)
        form.addRow(self._tr("update.choose_edition"), self.flavor_combo)
        layout.addLayout(form)

        self.note_label = QtWidgets.QLabel()
        self.note_label.setWordWrap(True)
        self.note_label.setObjectName("status_normal")
        layout.addWidget(self.note_label)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.version_combo.currentIndexChanged.connect(self._sync_editions)
        self._sync_editions()

    def _sync_editions(self):
        release = self.version_combo.currentData()
        self.flavor_combo.clear()
        if not release:
            self.note_label.setText(self._tr("update.no_compatible"))
            return
        variants = release.get("variants", {})
        for flavor in self._update_flavors:
            if flavor not in variants:
                continue
            label = self._tr("update.full") if flavor == "full" else self._tr("update.lite")
            self.flavor_combo.addItem(label, flavor)
        preferred_index = self.flavor_combo.findData(self.current_flavor)
        if preferred_index >= 0:
            self.flavor_combo.setCurrentIndex(preferred_index)
        self.note_label.setText(
            self._tr("update.selected_edition", version=release["version"])
        )

    def selected_update(self):
        release = self.version_combo.currentData()
        flavor = self.flavor_combo.currentData()
        if not release or flavor not in release.get("variants", {}):
            return None, None
        return release, flavor

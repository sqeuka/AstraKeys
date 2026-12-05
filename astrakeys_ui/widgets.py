"""Small reusable AstraKeys Qt widgets."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets


class HoverButton(QtWidgets.QPushButton):
    """Push button with a subtle opacity transition on hover."""

    HOVER_OPACITY = 0.82
    ANIMATION_DURATION_MS = 140

    def __init__(self, text: str = "", parent: QtWidgets.QWidget | None = None):
        super().__init__(text, parent)
        self._hover_effect = QtWidgets.QGraphicsOpacityEffect(self)
        self._hover_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._hover_effect)
        self._hover_animation = QtWidgets.QPropertyAnimation(
            self._hover_effect, b"opacity"
        )
        self._hover_animation.setDuration(self.ANIMATION_DURATION_MS)
        self._hover_animation.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)

    def _animate_opacity(self, target: float) -> None:
        self._hover_animation.stop()
        self._hover_animation.setStartValue(self._hover_effect.opacity())
        self._hover_animation.setEndValue(target)
        self._hover_animation.start()

    def enterEvent(self, event) -> None:
        self._animate_opacity(self.HOVER_OPACITY)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_opacity(1.0)
        super().leaveEvent(event)

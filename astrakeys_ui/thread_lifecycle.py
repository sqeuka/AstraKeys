"""Small Qt helper that defers widget closure until child workers have exited."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PyQt6 import QtCore


class ThreadShutdownGate(QtCore.QObject):
    """Keep an owner alive until every QThread involved in its work has stopped.

    The gate is parented to the owner, connects to QThread.finished using a
    GUI-affine QObject slot, and invokes the supplied close callback only after
    all captured workers have exited.
    """

    def __init__(self, owner: QtCore.QObject, on_ready: Callable[[], object]):
        if not isinstance(owner, QtCore.QObject):
            raise TypeError("owner must be a QObject")
        if not callable(on_ready):
            raise TypeError("on_ready must be callable")
        super().__init__(owner)
        self._on_ready = on_ready
        self._threads: tuple[QtCore.QThread, ...] = ()
        self._waiting = False

    @property
    def waiting(self) -> bool:
        return self._waiting

    def defer(self, event, threads: Iterable[object]) -> bool:
        """Ignore this close event while any supplied QThread is running."""
        unique_threads = []
        seen = set()
        for thread in threads:
            if not isinstance(thread, QtCore.QThread) or id(thread) in seen:
                continue
            seen.add(id(thread))
            try:
                if thread.isRunning():
                    unique_threads.append(thread)
            except RuntimeError:
                # A thread wrapper may already have been deleted by Qt.
                continue

        if not unique_threads:
            return False

        event.ignore()
        if self._waiting:
            return True

        self._waiting = True
        self._threads = tuple(unique_threads)
        for thread in self._threads:
            thread.finished.connect(self._check_threads)
        self._check_threads()
        return True

    @QtCore.pyqtSlot()
    def _check_threads(self) -> None:
        if not self._waiting:
            return
        for thread in self._threads:
            try:
                if thread.isRunning():
                    return
            except RuntimeError:
                continue

        self._waiting = False
        self._threads = ()
        self._on_ready()

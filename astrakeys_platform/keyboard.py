"""Keyboard I/O adapter boundary for desktop AstraKeys.

The application talks to this small interface rather than importing pynput
throughout the playback engine. Platform-specific implementations can replace
this adapter without changing note scheduling or recording logic.
"""

import logging
import os
import platform
from collections.abc import Callable, Mapping
from threading import Lock
from typing import Any, Protocol

from .keyboard_permissions import (
    KeyboardPermissionReport,
    inspect_keyboard_permissions,
    load_macos_permission_probes,
)

logger = logging.getLogger("AstraKeys.keyboard")

_DEFAULT_KEYBOARD_MODULE = object()



class PlaybackOutputError(RuntimeError):
    """Raised when an output device fails to emit a playback note."""


class KeyboardBackend(Protocol):
    """Contract consumed by the playback/input controller."""

    controller: Any | None
    key: Any | None

    @property
    def listener_available(self) -> bool: ...

    def listen(
        self,
        *,
        on_press: Callable[[Any], Any],
        on_release: Callable[[Any], Any],
        win32_event_filter: Callable[[int, Any], bool] | None = None,
    ) -> bool: ...

    def permission_status(self) -> KeyboardPermissionReport: ...

    def stop_listening(self) -> bool: ...


class PynputKeyboardBackend:
    """Thin, optional adapter around pynput.keyboard.

    Controller creation and global-listener availability are tracked
    independently. This matters on desktop platforms where a listener can be
    available while synthetic input is blocked, or vice versa.
    """

    name = "pynput"

    def __init__(
        self,
        *,
        keyboard_module: Any = _DEFAULT_KEYBOARD_MODULE,
        platform_name: str | None = None,
        environ: Mapping[str, str] | None = None,
        permission_probes: Mapping[str, Callable[[], object]] | None = None,
    ):
        self._platform_name = platform_name or platform.system()
        self._environ = dict(os.environ if environ is None else environ)
        self._permission_probes = permission_probes
        if keyboard_module is _DEFAULT_KEYBOARD_MODULE:
            try:
                from pynput import keyboard as keyboard_module
            except Exception as exc:  # noqa: BLE001 - platform/display/permission failures vary
                self.import_error: Exception | None = exc
                keyboard_module = None
            else:
                self.import_error = None
        else:
            self.import_error = None

        self.key = None
        self.controller = None
        self._listener_factory = None
        self.controller_error: Exception | None = None
        self._listener_lock = Lock()
        self._active_listener: Any | None = None

        if keyboard_module is None:
            return

        self.key = getattr(keyboard_module, "Key", None)
        self._listener_factory = getattr(keyboard_module, "Listener", None)
        controller_factory = getattr(keyboard_module, "Controller", None)

        if callable(controller_factory):
            try:
                self.controller = controller_factory()
            except Exception as exc:  # noqa: BLE001 - backend may reject synthetic input
                self.controller_error = exc

    @property
    def controller_available(self) -> bool:
        return self.controller is not None and self.key is not None

    @property
    def listener_available(self) -> bool:
        return self.key is not None and callable(self._listener_factory)

    @property
    def supports_selective_suppression(self) -> bool:
        return (
            self._platform_name.casefold() in {"windows", "nt"}
            and self.listener_available
        )

    @property
    def available(self) -> bool:
        return self.controller_available and self.listener_available

    def listen(
        self,
        *,
        on_press: Callable[[Any], Any],
        on_release: Callable[[Any], Any],
        win32_event_filter: Callable[[int, Any], bool] | None = None,
    ) -> bool:
        """Run the global listener until it is stopped.

        Returns False when the platform backend is not available. Listener
        startup errors intentionally propagate so the application can log the
        actual platform/permission problem instead of silently hiding it.
        """
        if not self.listener_available:
            return False

        listener_kwargs: dict[str, Any] = {
            "on_press": on_press,
            "on_release": on_release,
        }
        listener_ref: dict[str, Any] = {}
        if callable(win32_event_filter) and self.supports_selective_suppression:
            def filter_windows_event(message: int, data: Any) -> bool:
                should_suppress_system_wide = bool(
                    win32_event_filter(message, data)
                )
                if should_suppress_system_wide:
                    listener = listener_ref.get("listener")
                    suppress = getattr(listener, "suppress_event", None)
                    if callable(suppress):
                        # Pynput raises its internal suppression signal here;
                        # the low-level hook blocks the physical pedal key from
                        # reaching Roblox or any other foreground application.
                        suppress()
                    else:
                        logger.error(
                            "The keyboard listener cannot suppress a configured pedal key."
                        )
                    # Hide it from this listener as well. If the backend lacks
                    # suppress_event, the physical key may still reach Windows.
                    return False

                # Pynput dispatches Controller/SendInput events back to listeners
                # in the same process. Hide those synthetic events from our
                # physical-key router while allowing them through to Roblox.
                flags = int(getattr(data, "flags", 0) or 0)
                # False hides injected events from this listener but still
                # forwards them to Windows/Roblox. Physical keys reach callbacks.
                return not bool(flags & 0x12)  # LLKHF_LOWER_IL_INJECTED | LLKHF_INJECTED

            listener_kwargs["win32_event_filter"] = filter_windows_event

        listener = self._listener_factory(**listener_kwargs)
        listener_ref["listener"] = listener
        with self._listener_lock:
            self._active_listener = listener
        try:
            with listener as active_listener:
                active_listener.join()
            return True
        finally:
            with self._listener_lock:
                if self._active_listener is listener:
                    self._active_listener = None

    def stop_listening(self) -> bool:
        """Stop the active global listener when one is running."""
        with self._listener_lock:
            listener = self._active_listener
        if listener is None:
            return False
        stop = getattr(listener, "stop", None)
        if not callable(stop):
            return False
        stop()
        return True

    def permission_status(self) -> KeyboardPermissionReport:
        """Return a read-only report about capture and synthetic-input access."""
        probes = self._permission_probes
        if probes is None and self._platform_name == "Darwin":
            probes = load_macos_permission_probes()
        listener_trusted = getattr(self._listener_factory, "IS_TRUSTED", None)
        return inspect_keyboard_permissions(
            system=self._platform_name,
            listener_available=self.listener_available,
            controller_available=self.controller_available,
            environ=self._environ,
            probes=probes,
            listener_trusted=(
                listener_trusted if isinstance(listener_trusted, bool) else None
            ),
        )

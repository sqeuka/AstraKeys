"""Read-only, platform-aware diagnostics for keyboard capture and key output."""

from __future__ import annotations

import logging
import os
import platform
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any


logger = logging.getLogger("AstraKeys.keyboard_permissions")


@dataclass(frozen=True, slots=True)
class KeyboardPermissionReport:
    """Separate status for physical-key capture and synthetic key output."""

    platform: str
    listener_state: str
    output_state: str
    listener_details: str
    output_details: str
    guidance: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return self.listener_state == "ready" and self.output_state == "ready"

    def as_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["guidance"] = list(self.guidance)
        result["ready"] = self.ready
        return result


def _probe(probes: Mapping[str, Callable[[], object]], name: str) -> bool | None:
    callback = probes.get(name)
    if not callable(callback):
        return None
    try:
        return bool(callback())
    except Exception:  # noqa: BLE001 - optional OS permission APIs can fail
        return None


def inspect_keyboard_permissions(
    *,
    system: str | None = None,
    listener_available: bool,
    controller_available: bool,
    environ: Mapping[str, str] | None = None,
    probes: Mapping[str, Callable[[], object]] | None = None,
    listener_trusted: bool | None = None,
) -> KeyboardPermissionReport:
    """Describe capture/output readiness without requesting operating-system access."""
    operating_system = (system or platform.system()).strip()
    environment = os.environ if environ is None else environ
    permission_probes = {} if probes is None else probes
    guidance: list[str] = []

    if operating_system == "Darwin":
        listen_granted = _probe(permission_probes, "listen")
        if listen_granted is None and listener_trusted is not None:
            listen_granted = bool(listener_trusted)

        post_granted = _probe(permission_probes, "post")
        if post_granted is None:
            post_granted = _probe(permission_probes, "accessibility")

        if not listener_available:
            listener_state = "unavailable"
            listener_details = "The global keyboard listener could not be initialized."
        elif listen_granted is True:
            listener_state = "ready"
            listener_details = "macOS Input Monitoring access is available."
        elif listen_granted is False:
            listener_state = "permission_required"
            listener_details = "macOS Input Monitoring access is not granted."
            guidance.append(
                "Allow AstraKeys (or the app launching Python) in "
                "System Settings > Privacy & Security > Input Monitoring, then restart it."
            )
        else:
            listener_state = "unknown"
            listener_details = "Input Monitoring status could not be queried."

        if not controller_available:
            output_state = "unavailable"
            output_details = "The keyboard controller could not be initialized."
        elif post_granted is True:
            output_state = "ready"
            output_details = "macOS synthetic keyboard input access is available."
        elif post_granted is False:
            output_state = "permission_required"
            output_details = "macOS Accessibility/input-posting access is not granted."
            guidance.append(
                "Allow AstraKeys (or the app launching Python) in "
                "System Settings > Privacy & Security > Accessibility, then restart it."
            )
        else:
            output_state = "unknown"
            output_details = "Accessibility/input-posting status could not be queried."

    elif operating_system == "Linux":
        display = bool(str(environment.get("DISPLAY", "")).strip())
        wayland = bool(str(environment.get("WAYLAND_DISPLAY", "")).strip())

        if not listener_available:
            listener_state = "unavailable"
            listener_details = "The global keyboard listener could not be initialized."
        elif not display and wayland:
            listener_state = "unsupported"
            listener_details = (
                "No X11 DISPLAY is available. This pynput backend cannot capture "
                "native Wayland desktop input."
            )
            guidance.append(
                "Use an X11 session or an XWayland session that exposes DISPLAY. "
                "Under XWayland, only input from XWayland applications may be visible."
            )
        elif not display:
            listener_state = "unavailable"
            listener_details = "No X11 DISPLAY is available for pynput."
            guidance.append("Start AstraKeys inside a graphical X11/XWayland desktop session.")
        elif wayland:
            listener_state = "limited"
            listener_details = (
                "pynput is using the XWayland display; native Wayland applications "
                "may not deliver global keyboard events."
            )
            guidance.append(
                "For full desktop-wide capture, use an X11 session. XWayland support is limited."
            )
        else:
            listener_state = "ready"
            listener_details = "An X11 display is available for global keyboard capture."

        if not controller_available:
            output_state = "unavailable"
            output_details = "The synthetic keyboard controller could not be initialized."
        elif not display and wayland:
            output_state = "unsupported"
            output_details = "No X11/XWayland display is available for pynput keyboard output."
        elif not display:
            output_state = "unavailable"
            output_details = "No X11 DISPLAY is available for pynput keyboard output."
        elif wayland:
            output_state = "limited"
            output_details = (
                "Synthetic input is routed through XWayland and may not reach "
                "native Wayland applications."
            )
        else:
            output_state = "ready"
            output_details = "An X11 display is available for synthetic keyboard input."

    elif operating_system == "Windows":
        listener_state = "ready" if listener_available else "unavailable"
        output_state = "ready" if controller_available else "unavailable"
        listener_details = (
            "The global keyboard listener is initialized."
            if listener_available
            else "The global keyboard listener could not be initialized."
        )
        output_details = (
            "The synthetic keyboard controller is initialized."
            if controller_available
            else "The synthetic keyboard controller could not be initialized."
        )

    else:
        listener_state = "ready" if listener_available else "unsupported"
        output_state = "ready" if controller_available else "unsupported"
        listener_details = (
            "The keyboard listener is initialized."
            if listener_available
            else f"Keyboard capture is not verified for platform {operating_system!r}."
        )
        output_details = (
            "The keyboard controller is initialized."
            if controller_available
            else f"Keyboard output is not verified for platform {operating_system!r}."
        )

    return KeyboardPermissionReport(
        platform=operating_system,
        listener_state=listener_state,
        output_state=output_state,
        listener_details=listener_details,
        output_details=output_details,
        guidance=tuple(guidance),
    )


def load_macos_permission_probes() -> dict[str, Callable[[], object]]:
    """Load available read-only CoreGraphics and Accessibility permission probes."""
    probes: dict[str, Callable[[], object]] = {}
    try:
        import Quartz

        listen_probe = getattr(Quartz, "CGPreflightListenEventAccess", None)
        post_probe = getattr(Quartz, "CGPreflightPostEventAccess", None)
        if callable(listen_probe):
            probes["listen"] = listen_probe
        if callable(post_probe):
            probes["post"] = post_probe
    except Exception as exc:  # noqa: BLE001 - PyObjC is optional
        logger.debug("CoreGraphics permission probes are unavailable: %s", exc)

    try:
        import ApplicationServices

        accessibility_probe = getattr(ApplicationServices, "AXIsProcessTrusted", None)
        if callable(accessibility_probe):
            probes["accessibility"] = accessibility_probe
    except Exception as exc:  # noqa: BLE001 - PyObjC is optional
        logger.debug("Accessibility permission probe is unavailable: %s", exc)
    return probes

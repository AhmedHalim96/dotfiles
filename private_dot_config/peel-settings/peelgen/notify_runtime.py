"""Lifecycle helpers for the notification backend switch.

``gtk`` selects the native Peel notification daemon (``peel-notify.service``)
and ``swaync`` selects SwayNC (``swaync.service``). Only one daemon may own
``org.freedesktop.Notifications`` at a time, so switching disables the old
unit and activates the target. Pure standard-library code keeps this testable
without GTK.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .schema import TargetDirs

GTK_BACKEND = "gtk"
SWAYNC_BACKEND = "swaync"
GTK_UNIT = "peel-notify.service"
GTK_UI_UNIT = "peel-notify-ui.service"
SWAYNC_UNIT = "swaync.service"
EWW_RUNTIME = "eww"
GTK_RUNTIME = "gtk"
PACKAGE_UNIT_DIRS = (
    Path("/usr/lib/systemd/user"),
    Path("/usr/share/systemd/user"),
    Path("/etc/systemd/user"),
)


def backend_of(settings: dict) -> str:
    value = ((settings or {}).get("notifications") or {}).get("backend")
    return value if value in (GTK_BACKEND, SWAYNC_BACKEND) else GTK_BACKEND


def runtime_of(settings: dict) -> str:
    value = ((settings or {}).get("bar") or {}).get("runtime")
    return value if value in (EWW_RUNTIME, GTK_RUNTIME) else EWW_RUNTIME


def overlay_required(runtime: str | None, backend: str | None) -> bool:
    """Return whether the standalone notification overlay must be running."""
    return (runtime or EWW_RUNTIME) != GTK_RUNTIME and (
        backend or GTK_BACKEND
    ) == GTK_BACKEND


def ui_unit_required(settings: dict) -> bool:
    return overlay_required(runtime_of(settings), backend_of(settings))


def _systemctl() -> str | None:
    return shutil.which("systemctl")


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _run(args: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _unit_state(systemctl: str, unit: str) -> dict[str, str] | None:
    result = _run(
        [
            systemctl,
            "--user",
            "show",
            "-p",
            "LoadState",
            "-p",
            "ActiveState",
            "-p",
            "SubState",
            "-p",
            "UnitFileState",
            unit,
        ],
        timeout=8,
    )
    if result is None or result.returncode != 0:
        return None
    state: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            state[key.strip()] = value.strip()
    return state or None


def _service_failure(result: subprocess.CompletedProcess | None, action: str) -> str:
    if result is None:
        return f"systemctl {action} timed out"
    detail = _last_line(result.stderr or result.stdout)
    return f"systemctl {action} failed: {detail or f'exit {result.returncode}'}"


def is_masked(dirs: TargetDirs, unit: str) -> bool:
    path = dirs.systemd_user / unit
    try:
        if path.is_symlink() and os.readlink(path) == "/dev/null":
            return True
    except OSError:
        pass
    systemctl = _systemctl()
    if systemctl is None:
        return False
    state = _unit_state(systemctl, unit)
    return bool(state and state.get("LoadState") == "masked")


def package_unit_path(unit: str) -> Path:
    """Return the installed package unit path, or the conventional location."""
    for directory in PACKAGE_UNIT_DIRS:
        candidate = directory / unit
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return PACKAGE_UNIT_DIRS[0] / unit


def unit_file_available(dirs: TargetDirs, unit: str) -> bool:
    candidates = (
        dirs.systemd_user / unit,
        *(directory / unit for directory in PACKAGE_UNIT_DIRS),
    )
    for path in candidates:
        try:
            if path.is_file():
                return True
        except OSError:
            continue
    return False


def _stop_disable(
    systemctl: str, unit: str, state: dict[str, str] | None
) -> tuple[bool, str]:
    if not state:
        return True, ""
    if state.get("ActiveState") in ("active", "activating", "reloading", "deactivating"):
        result = _run([systemctl, "--user", "stop", unit], timeout=20)
        if result is None or result.returncode != 0:
            return False, _service_failure(result, "stop")
    if state.get("UnitFileState") == "enabled":
        result = _run([systemctl, "--user", "disable", unit], timeout=15)
        if result is None or result.returncode != 0:
            return False, _service_failure(result, "disable")
    return True, ""


def _enable_restart(
    systemctl: str, unit: str, *, missing_detail: str
) -> tuple[bool, str]:
    _run([systemctl, "--user", "daemon-reload"], timeout=15)
    _run([systemctl, "--user", "reset-failed", unit], timeout=10)
    result = _run([systemctl, "--user", "enable", unit], timeout=15)
    if result is None or result.returncode != 0:
        return False, _service_failure(result, "enable")
    result = _run([systemctl, "--user", "restart", unit], timeout=30)
    if result is None or result.returncode != 0:
        _run([systemctl, "--user", "reset-failed", unit], timeout=10)
        result = _run([systemctl, "--user", "start", unit], timeout=30)
        if result is None or result.returncode != 0:
            return False, _service_failure(result, "start")
    state = _unit_state(systemctl, unit)
    if state is not None and state.get("ActiveState") not in (None, "active"):
        return False, f"{unit} is {state.get('ActiveState', 'not active')}"
    if unit == GTK_UNIT:
        other = SWAYNC_UNIT
    elif unit == SWAYNC_UNIT:
        other = GTK_UNIT
    else:
        other = SWAYNC_UNIT
    other_state = _unit_state(systemctl, other)
    if other_state is not None and other_state.get("ActiveState") in (
        "active",
        "activating",
    ):
        return False, f"{other} is still active"
    return True, missing_detail


def _activate_gtk(dirs: TargetDirs) -> tuple[bool, str]:
    unit_path = dirs.systemd_user / GTK_UNIT
    if not unit_path.is_file():
        return False, f"{GTK_UNIT} is missing from {dirs.systemd_user}"
    systemctl = _systemctl()
    if systemctl is None:
        return False, "systemctl was not found on PATH"

    swaync_state = _unit_state(systemctl, SWAYNC_UNIT)
    if swaync_state is not None and swaync_state.get("LoadState") != "masked":
        stopped, detail = _stop_disable(systemctl, SWAYNC_UNIT, swaync_state)
        if not stopped:
            return False, detail
        if not is_masked(dirs, SWAYNC_UNIT):
            result = _run([systemctl, "--user", "mask", SWAYNC_UNIT], timeout=15)
            if result is None or result.returncode != 0:
                return False, _service_failure(result, "mask")
            _run([systemctl, "--user", "daemon-reload"], timeout=15)

    return _enable_restart(systemctl, GTK_UNIT, missing_detail="")


def _activate_swaync(dirs: TargetDirs) -> tuple[bool, str]:
    if shutil.which("swaync") is None:
        return False, "swaync was not found on PATH"
    if shutil.which("swaync-client") is None:
        return False, "swaync-client was not found on PATH"
    if not unit_file_available(dirs, SWAYNC_UNIT) and not is_masked(
        dirs, SWAYNC_UNIT
    ):
        return False, f"{SWAYNC_UNIT} is not available"
    systemctl = _systemctl()
    if systemctl is None:
        return False, "systemctl was not found on PATH"

    ui_state = _unit_state(systemctl, GTK_UI_UNIT)
    stopped, detail = _stop_disable(systemctl, GTK_UI_UNIT, ui_state)
    if not stopped:
        return False, detail

    peel_state = _unit_state(systemctl, GTK_UNIT)
    stopped, detail = _stop_disable(systemctl, GTK_UNIT, peel_state)
    if not stopped:
        return False, detail

    if is_masked(dirs, SWAYNC_UNIT):
        result = _run([systemctl, "--user", "unmask", SWAYNC_UNIT], timeout=15)
        if result is None or result.returncode != 0:
            return False, _service_failure(result, "unmask")
        _run([systemctl, "--user", "daemon-reload"], timeout=15)

    return _enable_restart(systemctl, SWAYNC_UNIT, missing_detail="")


def set_overlay_enabled(dirs: TargetDirs, enabled: bool) -> tuple[bool, str]:
    """Enable/restart or stop/disable the standalone eww notification overlay."""
    systemctl = _systemctl()
    unit_path = dirs.systemd_user / GTK_UI_UNIT
    if systemctl is None:
        if not enabled and not unit_path.is_file():
            return True, ""
        return False, "systemctl was not found on PATH"
    state = _unit_state(systemctl, GTK_UI_UNIT)
    if not enabled:
        if state is None:
            return True, ""
        return _stop_disable(systemctl, GTK_UI_UNIT, state)
    if not unit_path.is_file():
        return False, f"{GTK_UI_UNIT} is missing from {dirs.systemd_user}"
    return _enable_restart(systemctl, GTK_UI_UNIT, missing_detail="")


def sync_overlay(
    dirs: TargetDirs, runtime: str | None, backend: str | None
) -> tuple[bool, str]:
    return set_overlay_enabled(dirs, overlay_required(runtime, backend))


def switch_backend(dirs: TargetDirs, backend: str) -> tuple[bool, str]:
    """Activate the selected notification daemon and disable the other one."""
    if backend == SWAYNC_BACKEND:
        return _activate_swaync(dirs)
    if backend == GTK_BACKEND:
        return _activate_gtk(dirs)
    return False, f"unknown notification backend: {backend}"


__all__ = [
    "EWW_RUNTIME",
    "GTK_BACKEND",
    "GTK_RUNTIME",
    "GTK_UI_UNIT",
    "GTK_UNIT",
    "SWAYNC_BACKEND",
    "SWAYNC_UNIT",
    "backend_of",
    "is_masked",
    "overlay_required",
    "package_unit_path",
    "runtime_of",
    "set_overlay_enabled",
    "switch_backend",
    "sync_overlay",
    "ui_unit_required",
    "unit_file_available",
]

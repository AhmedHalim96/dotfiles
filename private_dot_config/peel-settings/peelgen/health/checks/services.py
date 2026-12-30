"""Systemd user service and timer health checks."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..common import run_tool
from ..context import _last_line
from ..models import CheckResult, _Context, _ExpectedUnit, _check
from ... import notify_runtime
from ...schema import TargetDirs


def _expected_units(settings: dict, dirs: TargetDirs) -> list[_ExpectedUnit]:
    runtime = ((settings.get("bar") or {}).get("runtime") or "eww")
    if runtime == "gtk":
        units = [
            _ExpectedUnit(
                name="peel-bar.service",
                unit_path=dirs.systemd_user / "peel-bar.service",
                title="GTK bar service",
                description="Generated unit that runs the experimental GTK bar",
            )
        ]
    else:
        units = [
            _ExpectedUnit(
                name="eww-bar.service",
                unit_path=dirs.systemd_user / "eww-bar.service",
                title="EWW bar service",
                description="Hand-written unit that supervises eww and the bar",
            )
        ]
    if notify_runtime.backend_of(settings) == notify_runtime.SWAYNC_BACKEND:
        units.append(
            _ExpectedUnit(
                name=notify_runtime.SWAYNC_UNIT,
                unit_path=notify_runtime.package_unit_path(
                    notify_runtime.SWAYNC_UNIT
                ),
                title="SwayNC notification service",
                description="Owns freedesktop notifications while SwayNC is selected",
                package_unit=True,
            )
        )
    else:
        units.append(
            _ExpectedUnit(
                name=notify_runtime.GTK_UNIT,
                unit_path=dirs.systemd_user / notify_runtime.GTK_UNIT,
                title="Notification daemon service",
                description="Owns freedesktop notifications for the Peel bar",
            )
        )
    if notify_runtime.ui_unit_required(settings):
        units.append(
            _ExpectedUnit(
                name=notify_runtime.GTK_UI_UNIT,
                unit_path=dirs.systemd_user / notify_runtime.GTK_UI_UNIT,
                title="Notification overlay service",
                description=(
                    "Runs the standalone notification overlay for the eww bar"
                ),
            )
        )
    if settings["dock"]["enabled"]:
        units.append(
            _ExpectedUnit(
                name="peel-dock.service",
                unit_path=dirs.systemd_user / "peel-dock.service",
                title="Peel dock service",
                description="Runs the multi-monitor Peel dock",
            )
        )
    if settings["apps"]["gtklock"]["enabled"]:
        units.append(
            _ExpectedUnit(
                name="peel-lock.service",
                unit_path=dirs.systemd_user / "peel-lock.service",
                title="Lock bridge service",
                description="Bridges logind Lock to gtklock",
            )
        )
    if ((settings.get("launcher") or {}).get("backend") or "fuzzel") == "peel":
        units.append(
            _ExpectedUnit(
                name="peel-launcher.service",
                unit_path=dirs.systemd_user / "peel-launcher.service",
                title="Warm launcher service",
                description="Keeps the native Peel launcher warm between invocations",
            )
        )
    if settings["wallpaper"]["auto_sync"]:
        units.append(
            _ExpectedUnit(
                name="peel-wallpaper.path",
                unit_path=dirs.systemd_user / "peel-wallpaper.path",
                title="Wallpaper sync watcher",
                description="Watches Variety wallpaper changes",
                companion=dirs.systemd_user / "peel-wallpaper.service",
            )
        )
    return units

def _unit_state(
    systemctl: str, unit: str
) -> tuple[dict[str, str] | None, str]:
    result = run_tool(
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
    if result is None:
        return None, "systemctl did not respond"
    if result.returncode != 0:
        return None, _last_line(result.stderr or result.stdout) or "systemctl show failed"
    state: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            state[key.strip()] = value.strip()
    if not state:
        return None, "systemctl returned no state"
    return state, ""

def _unit_slug(name: str) -> str:
    if name.endswith(".service"):
        return name[: -len(".service")]
    if name.endswith(".path"):
        return name[: -len(".path")]
    return name

def _service_checks(ctx: _Context) -> list[CheckResult]:
    systemctl = shutil.which("systemctl")
    results: list[CheckResult] = []
    if not systemctl:
        results.append(
            _check(
                "services.systemd",
                "services",
                "systemd user manager",
                "systemctl was not found on PATH",
                "unknown",
                detail="User services cannot be inspected without systemctl.",
            )
        )
    else:
        result = run_tool([systemctl, "--user", "is-system-running"], timeout=6)
        if result is None:
            results.append(
                _check(
                    "services.systemd",
                    "services",
                    "systemd user manager",
                    "systemd user manager did not respond",
                    "unknown",
                    detail="systemctl --user is-system-running timed out",
                )
            )
        else:
            state = (result.stdout or "").strip()
            if result.returncode == 0 and state == "running":
                results.append(
                    _check(
                        "services.systemd",
                        "services",
                        "systemd user manager",
                        "systemd user manager is running",
                    )
                )
            elif state == "degraded":
                failed = _failed_user_units(systemctl)
                detail = "systemctl --user is-system-running reported degraded"
                if failed:
                    detail += "\nFailed: " + ", ".join(failed)
                results.append(
                    _check(
                        "services.systemd",
                        "services",
                        "systemd user manager",
                        "systemd user manager is degraded",
                        "warn",
                        detail=detail,
                    )
                )
            else:
                detail = _last_line(result.stderr or result.stdout) or state
                results.append(
                    _check(
                        "services.systemd",
                        "services",
                        "systemd user manager",
                        "systemd user manager is unavailable",
                        "unknown",
                        detail=detail or "User bus is not reachable",
                    )
                )

    expected = _expected_units(ctx.settings, ctx.dirs)
    for unit in expected:
        results.append(_service_unit_check(systemctl, unit))

    conflict = _notification_conflict(ctx, systemctl)
    if conflict is not None:
        results.append(conflict)
    overlay_conflict = _notification_overlay_conflict(ctx, systemctl)
    if overlay_conflict is not None:
        results.append(overlay_conflict)

    return results


def _notification_conflict(ctx: _Context, systemctl: str | None) -> CheckResult | None:
    """Report when the unselected notification daemon is still active/enabled."""
    if not systemctl:
        return None
    backend = notify_runtime.backend_of(ctx.settings)
    other = (
        notify_runtime.GTK_UNIT
        if backend == notify_runtime.SWAYNC_BACKEND
        else notify_runtime.SWAYNC_UNIT
    )
    if not notify_runtime.unit_file_available(ctx.dirs, other):
        return None
    state, _error = _unit_state(systemctl, other)
    if state is None:
        return None
    if (
        state.get("ActiveState") != "active"
        and state.get("UnitFileState") != "enabled"
    ):
        return None
    chosen = (
        notify_runtime.SWAYNC_UNIT
        if backend == notify_runtime.SWAYNC_BACKEND
        else notify_runtime.GTK_UNIT
    )
    return _check(
        "services.notifications_conflict",
        "services",
        "Notification service ownership",
        f"{other} is still active or enabled while {chosen} is selected",
        "warn",
        detail=(
            f"ActiveState={state.get('ActiveState', 'unknown')}, "
            f"UnitFileState={state.get('UnitFileState', 'unknown')}"
        ),
        fix_id="fix_services",
    )

def _failed_user_units(systemctl: str) -> list[str]:
    result = run_tool(
        [systemctl, "--user", "--failed", "--no-legend", "--plain"], timeout=6
    )
    if result is None or result.returncode != 0:
        return []
    names: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if parts:
            names.append(parts[0])
    return names[:8]

def _notification_overlay_conflict(
    ctx: _Context, systemctl: str | None
) -> CheckResult | None:
    """Report when the standalone overlay runs in a mode that embeds its own."""
    if not systemctl or notify_runtime.ui_unit_required(ctx.settings):
        return None
    unit = notify_runtime.GTK_UI_UNIT
    if not notify_runtime.unit_file_available(ctx.dirs, unit):
        return None
    state, _error = _unit_state(systemctl, unit)
    if state is None:
        return None
    if (
        state.get("ActiveState") != "active"
        and state.get("UnitFileState") != "enabled"
    ):
        return None
    runtime = notify_runtime.runtime_of(ctx.settings)
    backend = notify_runtime.backend_of(ctx.settings)
    reason = (
        "the GTK bar embeds its own notification overlay"
        if runtime == notify_runtime.GTK_RUNTIME
        else "SwayNC owns notifications"
    )
    return _check(
        "services.notifications_overlay_conflict",
        "services",
        "Notification overlay service",
        f"{unit} is still active or enabled while {reason}",
        "warn",
        detail=(
            f"ActiveState={state.get('ActiveState', 'unknown')}, "
            f"UnitFileState={state.get('UnitFileState', 'unknown')}"
        ),
        fix_id="fix_services",
    )


def _service_unit_check(
    systemctl: str | None, unit: _ExpectedUnit
) -> CheckResult:
    check_id = "services." + _unit_slug(unit.name)
    if not unit.package_unit and not unit.unit_path.is_file():
        generated = unit.name in (
            "peel-dock.service",
            "peel-lock.service",
            "peel-bar.service",
            "peel-notify.service",
            "peel-notify-ui.service",
            "peel-launcher.service",
        )
        fix_id = "fix_regenerate" if generated else None
        if unit.name == "peel-wallpaper.path":
            detail = (
                "Enable automatic wallpaper sync on the Wallpaper page and "
                "press Apply."
            )
            fix_id = None
        elif unit.name == "eww-bar.service":
            detail = f"Expected unit file at {unit.unit_path}"
            fix_id = None
        else:
            detail = f"Expected unit file at {unit.unit_path}"
        return _check(
            check_id,
            "services",
            unit.title,
            "Unit file is missing",
            "warn",
            detail=detail,
            fix_id=fix_id,
        )

    if not systemctl:
        return _check(
            check_id,
            "services",
            unit.title,
            "Cannot inspect service without systemctl",
            "unknown",
            detail=str(unit.unit_path),
        )

    state, error = _unit_state(systemctl, unit.name)
    if state is None:
        return _check(
            check_id,
            "services",
            unit.title,
            "Could not query user service",
            "unknown",
            detail=error,
        )

    active = state.get("ActiveState", "unknown")
    sub = state.get("SubState", "")
    unit_file_state = state.get("UnitFileState", "unknown")
    load_state = state.get("LoadState", "unknown")
    enabled = unit_file_state == "enabled"
    running = active == "active"

    detail_lines = [
        f"Unit file: {unit.unit_path}",
        (
            f"LoadState={load_state}, ActiveState={active}"
            + (f" ({sub})" if sub else "")
            + f", UnitFileState={unit_file_state}"
        ),
    ]
    companion_missing = False
    if unit.companion is not None and not unit.companion.is_file():
        companion_missing = True
        detail_lines.append(f"Companion unit is missing: {unit.companion}")

    if companion_missing:
        return _check(
            check_id,
            "services",
            unit.title,
            "Path unit exists but its companion unit is missing",
            "warn",
            detail="\n".join(detail_lines),
            fix_id="fix_regenerate",
        )

    if load_state != "loaded":
        return _check(
            check_id,
            "services",
            unit.title,
            f"Unit is not loaded ({load_state})",
            "error",
            detail="\n".join(detail_lines),
            fix_id="fix_services",
        )

    if enabled and running:
        return _check(
            check_id,
            "services",
            unit.title,
            "enabled, active",
            detail="\n".join(detail_lines),
        )

    fix_id = "fix_services"
    if active == "failed":
        status = "error"
        summary = "failed"
    elif running and not enabled:
        status = "warn"
        summary = "active but not enabled"
    elif enabled and not running:
        status = "warn"
        summary = f"enabled but {active}"
    else:
        status = "warn"
        summary = f"{active}, not enabled"
    return _check(
        check_id,
        "services",
        unit.title,
        summary,
        status,
        detail="\n".join(detail_lines),
        fix_id=fix_id,
    )

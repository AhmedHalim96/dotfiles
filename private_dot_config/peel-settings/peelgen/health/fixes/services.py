"""User-service fix and wallpaper unit installation helpers."""

from __future__ import annotations

import os
import shutil

from ..common import run_tool
from ..checks.services import _expected_units, _failed_user_units, _unit_state
from ..context import _last_line
from ..models import FIXES, FixResult, _Context, _ExpectedUnit
from ...schema import TargetDirs


def _fix_services(ctx: _Context) -> FixResult:
    fix_id = "fix_services"
    if not ctx.settings_valid:
        return FixResult(
            fix_id,
            False,
            "Refusing to change services while settings.json is invalid: "
            + (ctx.settings_error or "unknown error"),
            [],
            FIXES[fix_id]["risk"],
        )
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return FixResult(
            fix_id,
            False,
            "systemctl was not found on PATH",
            [],
            FIXES[fix_id]["risk"],
        )
    units = _expected_units(ctx.settings, ctx.dirs)
    changed: list[str] = []
    errors: list[str] = []
    pending: list[tuple[_ExpectedUnit, dict[str, str]]] = []
    for unit in units:
        if not unit.unit_path.is_file():
            errors.append(f"{unit.name}: unit file is missing")
            continue
        state, error = _unit_state(systemctl, unit.name)
        if state is None:
            errors.append(f"{unit.name}: {error}")
            continue
        needs_enable = state.get("UnitFileState") != "enabled"
        needs_start = state.get("ActiveState") != "active"
        if needs_enable or needs_start:
            pending.append((unit, state))
    runtime = ((ctx.settings.get("bar") or {}).get("runtime") or "eww")
    other_unit = "peel-bar.service" if runtime == "eww" else "eww-bar.service"
    conflict_state: dict[str, str] | None = None
    if (ctx.dirs.systemd_user / other_unit).is_file():
        state, error = _unit_state(systemctl, other_unit)
        if state is None:
            errors.append(f"{other_unit}: {error}")
        elif (
            state.get("UnitFileState") == "enabled"
            or state.get("ActiveState") == "active"
        ):
            conflict_state = state
    if not pending and conflict_state is None:
        if errors:
            return FixResult(
                fix_id,
                False,
                "; ".join(errors),
                changed,
                FIXES[fix_id]["risk"],
            )
        return FixResult(
            fix_id,
            True,
            "Expected user services are already enabled and active",
            changed,
            FIXES[fix_id]["risk"],
        )

    reload_result = run_tool(
        [systemctl, "--user", "daemon-reload"], timeout=15
    )
    if reload_result is None or reload_result.returncode != 0:
        detail = (
            "daemon-reload timed out"
            if reload_result is None
            else (
                _last_line(reload_result.stderr or reload_result.stdout)
                or f"exit {reload_result.returncode}"
            )
        )
        errors.append(f"daemon-reload failed: {detail}")
        return FixResult(
            fix_id,
            False,
            "; ".join(errors),
            changed,
            FIXES[fix_id]["risk"],
        )
    changed.append("systemd user units reloaded")

    if conflict_state is not None:
        if conflict_state.get("ActiveState") == "active":
            result = run_tool(
                [systemctl, "--user", "stop", other_unit], timeout=20
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"stop {other_unit}: {detail}")
            else:
                changed.append(f"stopped {other_unit}")
        if conflict_state.get("UnitFileState") == "enabled":
            result = run_tool(
                [systemctl, "--user", "disable", other_unit], timeout=15
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"disable {other_unit}: {detail}")
            else:
                changed.append(f"disabled {other_unit}")

    for unit, state in pending:
        if state.get("UnitFileState") != "enabled":
            result = run_tool(
                [systemctl, "--user", "enable", unit.name], timeout=15
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"enable {unit.name}: {detail}")
            else:
                changed.append(f"enabled {unit.name}")
        if state.get("ActiveState") != "active":
            if state.get("ActiveState") == "failed":
                run_tool(
                    [systemctl, "--user", "reset-failed", unit.name],
                    timeout=10,
                )
                action = "restart"
            else:
                action = "start"
            result = run_tool(
                [systemctl, "--user", action, unit.name], timeout=20
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"{action} {unit.name}: {detail}")
            else:
                changed.append(f"{action}ed {unit.name}")

    if errors:
        return FixResult(
            fix_id,
            False,
            "; ".join(errors),
            changed,
            FIXES[fix_id]["risk"],
        )
    updated = len(pending) + (1 if conflict_state is not None else 0)
    return FixResult(
        fix_id,
        True,
        f"Updated {updated} user service(s)",
        changed,
        FIXES[fix_id]["risk"],
    )

def _wallpaper_unit_contents() -> dict[str, str]:
    service = "\n".join(
        [
            "[Unit]",
            "Description=Apply Variety wallpaper colours to Peel Settings",
            "",
            "[Service]",
            "Type=oneshot",
            "KillMode=process",
            "TimeoutStartSec=180",
            "ExecStart=%h/.local/bin/peel-settings --sync-wallpaper",
            "",
        ]
    )
    path = "\n".join(
        [
            "[Unit]",
            "Description=Watch Variety wallpaper changes for Peel Settings",
            "",
            "[Path]",
            "PathChanged=%h/.config/variety/wallpaper/wallpaper.jpg.txt",
            "Unit=peel-wallpaper.service",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )
    return {"peel-wallpaper.service": service, "peel-wallpaper.path": path}

def _install_wallpaper_units(dirs: TargetDirs) -> list[Path]:
    written: list[Path] = []
    for name, content in _wallpaper_unit_contents().items():
        path = dirs.systemd_user / name
        try:
            if path.read_text(encoding="utf-8") == content:
                continue
        except OSError:
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written

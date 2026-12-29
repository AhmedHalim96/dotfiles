"""Settings, directory and config-file health checks."""

from __future__ import annotations

import os
from pathlib import Path

from ...generators.commands import COMMANDS_CONFIG_FILE, peel_commands_config
from ..context import _load_settings_file
from ..models import CheckResult, _Context, _check
from ...schema import TargetDirs
from .outputs import _check_generated_outputs, _check_validation


def _safe_symlink_target(path: Path) -> str:
    try:
        return os.readlink(path)
    except OSError:
        return "unreadable link target"

def _peel_directories(dirs: TargetDirs) -> list[Path]:
    return [
        dirs.eww,
        dirs.mango,
        dirs.kitty,
        dirs.fuzzel,
        dirs.strata,
        dirs.yazi,
        dirs.nvim,
        dirs.zed,
        dirs.copyq,
        dirs.swaync,
        dirs.bar,
        dirs.dock,
        dirs.launcher,
        dirs.peel,
        dirs.kvantum,
        dirs.gtklock,
        dirs.themes,
        dirs.gtk4,
        dirs.systemd_user,
        dirs.runtime,
        dirs.runtime / "system",
        dirs.runtime / "wallpaper",
    ]

def _check_settings_file(ctx: _Context) -> CheckResult:
    path = ctx.settings_path
    if not path.exists():
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            "settings.json is missing",
            "error",
            detail=str(path),
        )
    if not path.is_file():
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            "settings path is not a regular file",
            "error",
            detail=str(path),
        )
    loaded, error = _load_settings_file(path)
    if error:
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            error,
            "error",
            detail=str(path),
        )
    if not os.access(path, os.W_OK):
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            "settings.json is not writable",
            "error",
            detail=str(path),
        )
    version = (loaded or {}).get("version", "?")
    return _check(
        "config.settings_file",
        "config",
        "Peel settings file",
        f"Valid settings (version {version})",
        detail=str(path),
    )

def _check_directories(dirs: TargetDirs) -> CheckResult:
    missing = [path for path in _peel_directories(dirs) if not path.is_dir()]
    if missing:
        return _check(
            "config.directories",
            "config",
            "Peel directories",
            f"{len(missing)} Peel config/runtime director"
            f"{'y is' if len(missing) == 1 else 'ies are'} missing",
            "warn",
            detail="\n".join(str(path) for path in missing),
            fix_id="fix_create_dirs",
        )
    return _check(
        "config.directories",
        "config",
        "Peel directories",
        "All Peel config and runtime directories exist",
    )

def _check_peel_config(ctx: _Context) -> CheckResult:
    path = ctx.dirs.peel / COMMANDS_CONFIG_FILE
    try:
        expected = peel_commands_config(ctx.settings)
    except Exception as exc:  # noqa: BLE001 - render failure is a real finding
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "Could not render expected config.toml",
            "error",
            detail=str(exc),
        )
    if not path.is_file():
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "config.toml is missing",
            "warn",
            detail=str(path),
            fix_id="fix_regenerate",
        )
    try:
        current = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "config.toml cannot be read",
            "error",
            detail=str(exc),
        )
    if current != expected:
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "config.toml does not match settings",
            "warn",
            detail=str(path),
            fix_id="fix_regenerate",
        )
    return _check(
        "config.peel_config",
        "config",
        "Peel command config",
        "config.toml matches settings",
        detail=str(path),
    )

def _file_differs(path: Path) -> tuple[str | None, str | None]:
    """Return (kind, message) where kind is 'missing' or 'mismatch'."""
    if not path.is_file():
        return "missing", None
    try:
        return "ok", path.read_text(encoding="utf-8")
    except OSError as exc:
        return "mismatch", str(exc)

def _config_checks(ctx: _Context) -> list[CheckResult]:
    results = [
        _check_settings_file(ctx),
        _check_directories(ctx.dirs),
        _check_peel_config(ctx),
        _check_generated_outputs(ctx),
    ]
    if ctx.settings["apps"]["floorp"]["enabled"]:
        if ctx.dirs.floorp is None:
            results.append(
                _check(
                    "config.floorp_profile",
                    "config",
                    "Floorp profile",
                    "Floorp profile was not found",
                    "warn",
                    detail=(
                        "Launch Floorp once or set an explicit profile path "
                        "on the Apps page."
                    ),
                )
            )
        else:
            results.append(
                _check(
                    "config.floorp_profile",
                    "config",
                    "Floorp profile",
                    "Floorp profile resolved",
                    detail=str(ctx.dirs.floorp),
                )
            )
    results.append(_check_validation(ctx))
    return results

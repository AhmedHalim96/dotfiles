"""Root helper, account mapping, age-key and sync health checks."""

from __future__ import annotations

import os
import re
import shlex
import stat

from ..common import helper_path, repo_dir, system_sync_path_unit, system_sync_service_unit
from ..models import CheckResult, _Context, _check
from .sync import _check_stage, _check_sync_status


def _system_checks(ctx: _Context) -> list[CheckResult]:
    settings = ctx.settings
    dirs = ctx.dirs
    results: list[CheckResult] = []

    helper_issues: list[str] = []
    if not helper_path().is_file():
        helper_issues.append(f"Helper missing: {helper_path()}")
    elif not os.access(helper_path(), os.X_OK):
        helper_issues.append(f"Helper is not executable: {helper_path()}")
    for unit in (system_sync_path_unit(), system_sync_service_unit()):
        if not unit.is_file():
            helper_issues.append(f"Unit missing: {unit}")
    install_command = (
        f"sudo {shlex.quote(str(repo_dir() / 'system/install-root-helper.sh'))}"
    )
    if helper_issues:
        results.append(
            _check(
                "system.root_helper",
                "system",
                "Root sync helper",
                "Root helper is not fully installed",
                "warn",
                detail="\n".join(helper_issues),
                command=install_command,
                fix_label="Install root helper",
                fix_risk="needs_root",
            )
        )
    else:
        results.append(
            _check(
                "system.root_helper",
                "system",
                "Root sync helper",
                "Root helper and units are installed",
                detail=str(helper_path()),
            )
        )

    results.append(_check_sync_status(ctx))

    results.append(_check_stage(ctx, settings, dirs))

    helper_source = (
        helper_path()
        if helper_path().is_file()
        else repo_dir() / "system/peel-system-sync.py"
    )
    try:
        source_text = helper_source.read_text(encoding="utf-8")
    except OSError as exc:
        results.append(
            _check(
                "system.home_assumptions",
                "system",
                "Root helper account mapping",
                "Could not read root helper source",
                "unknown",
                detail=str(exc),
            )
        )
    else:
        user_match = re.search(
            r'^TARGET_USER\s*=\s*["\']([^"\']+)["\']', source_text, re.M
        )
        home_match = re.search(
            r'^TARGET_HOME\s*=\s*Path\(\s*["\']([^"\']+)["\']\s*\)',
            source_text,
            re.M,
        )
        target_user = user_match.group(1) if user_match else None
        target_home = home_match.group(1) if home_match else None
        current_user = _current_user()
        current_home = str(ctx.home)
        if target_user is None or target_home is None:
            results.append(
                _check(
                    "system.home_assumptions",
                    "system",
                    "Root helper account mapping",
                    "Could not parse root helper account paths",
                    "unknown",
                    detail=str(helper_source),
                )
            )
        elif target_user != current_user or target_home != current_home:
            results.append(
                _check(
                    "system.home_assumptions",
                    "system",
                    "Root helper account mapping",
                    "Root helper paths do not match this account",
                    "warn",
                    detail=(
                        f"Helper targets user {target_user!r} at {target_home}; "
                        f"this account is {current_user!r} at {current_home}.\n"
                        f"Update system/peel-system-sync.py before reinstalling."
                    ),
                )
            )
        else:
            results.append(
                _check(
                    "system.home_assumptions",
                    "system",
                    "Root helper account mapping",
                    f"Targets {target_user} at {target_home}",
                    detail=str(helper_source),
                )
            )

    key_path = ctx.home / ".config/chezmoi/key.txt"
    if not key_path.exists():
        results.append(
            _check(
                "system.age_key",
                "system",
                "Chezmoi age key",
                "No key file found",
                "warn",
                detail=(
                    f"{key_path}\nEncrypted dotfiles cannot be decrypted "
                    "until the key is restored."
                ),
            )
        )
    elif not key_path.is_file():
        results.append(
            _check(
                "system.age_key",
                "system",
                "Chezmoi age key",
                "Key path is not a regular file",
                "error",
                detail=str(key_path),
            )
        )
    else:
        try:
            mode = stat.S_IMODE(key_path.stat().st_mode)
        except OSError as exc:
            results.append(
                _check(
                    "system.age_key",
                    "system",
                    "Chezmoi age key",
                    "Could not inspect key permissions",
                    "unknown",
                    detail=str(exc),
                )
            )
        else:
            if mode & 0o077:
                results.append(
                    _check(
                        "system.age_key",
                        "system",
                        "Chezmoi age key",
                        f"Permissions are too open ({mode:o})",
                        "error",
                        detail=str(key_path),
                        fix_id="fix_age_key_perms",
                    )
                )
            else:
                results.append(
                    _check(
                        "system.age_key",
                        "system",
                        "Chezmoi age key",
                        f"Permissions are restricted ({mode:o})",
                        detail=str(key_path),
                    )
                )
    return results

def _current_user() -> str:
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_name
    except Exception:  # noqa: BLE001
        return os.environ.get("USER", "")

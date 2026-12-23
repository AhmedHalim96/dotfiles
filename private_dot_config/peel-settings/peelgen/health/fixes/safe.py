"""Safe allowlisted fixes: directories and age-key permissions."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from ..models import FIXES, FixResult, _Context
from ..checks.config import _peel_directories


def _fix_create_dirs(ctx: _Context) -> FixResult:
    fix_id = "fix_create_dirs"
    changed: list[str] = []
    errors: list[str] = []
    for directory in _peel_directories(ctx.dirs):
        if directory.is_dir():
            continue
        try:
            directory.mkdir(parents=True, exist_ok=True)
            changed.append(str(directory))
        except OSError as exc:
            errors.append(f"{directory}: {exc}")
    if errors:
        return FixResult(
            fix_id,
            False,
            f"Could not create {len(errors)} director"
            f"{'y' if len(errors) == 1 else 'ies'}: " + "; ".join(errors),
            changed,
            FIXES[fix_id]["risk"],
        )
    message = (
        f"Created {len(changed)} director"
        f"{'y' if len(changed) == 1 else 'ies'}"
        if changed
        else "All Peel directories already exist"
    )
    return FixResult(fix_id, True, message, changed, FIXES[fix_id]["risk"])

def _fix_age_key_perms(ctx: _Context) -> FixResult:
    fix_id = "fix_age_key_perms"
    path = ctx.home / ".config/chezmoi/key.txt"
    if not path.exists():
        return FixResult(
            fix_id,
            False,
            f"Key file does not exist: {path}",
            [],
            FIXES[fix_id]["risk"],
        )
    if not path.is_file():
        return FixResult(
            fix_id,
            False,
            f"Key path is not a regular file: {path}",
            [],
            FIXES[fix_id]["risk"],
        )
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode == 0o600:
            return FixResult(
                fix_id,
                True,
                f"{path} already has permissions 600",
                [],
                FIXES[fix_id]["risk"],
            )
        os.chmod(path, 0o600)
        new_mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        return FixResult(
            fix_id,
            False,
            f"Could not change permissions on {path}: {exc}",
            [],
            FIXES[fix_id]["risk"],
        )
    if new_mode != 0o600:
        return FixResult(
            fix_id,
            False,
            f"Permissions on {path} are still {new_mode:o}",
            [],
            FIXES[fix_id]["risk"],
        )
    return FixResult(
        fix_id,
        True,
        f"Set {path} permissions from {mode:o} to 600",
        [f"{path} ({mode:o} -> 600)"],
        FIXES[fix_id]["risk"],
    )

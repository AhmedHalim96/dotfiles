"""Allowlisted doctor fixes and their registry."""

from __future__ import annotations

from pathlib import Path

from ..context import _make_context
from ..models import FIXES, FixResult
from ...schema import TargetDirs
from .chezmoi import _fix_chezmoi_from_repo, _fix_chezmoi_to_repo
from .regenerate import _fix_regenerate
from .safe import _fix_age_key_perms, _fix_create_dirs
from .services import _fix_services


_FIX_HANDLERS = {
    "fix_create_dirs": _fix_create_dirs,
    "fix_services": _fix_services,
    "fix_age_key_perms": _fix_age_key_perms,
    "fix_regenerate": _fix_regenerate,
    "fix_chezmoi_from_repo": _fix_chezmoi_from_repo,
    "fix_chezmoi_to_repo": _fix_chezmoi_to_repo,
}

def apply_fix(
    fix_id: str,
    settings_path: Path | str | None = None,
    *,
    dirs: TargetDirs | None = None,
    home: Path | str | None = None,
) -> FixResult:
    """Run one allowlisted fix. Unknown fix ids fail without changing anything."""
    if fix_id not in FIXES:
        return FixResult(fix_id, False, f"Unknown fix: {fix_id}", [], "")
    ctx = _make_context(settings_path, None, dirs, home)
    try:
        return _FIX_HANDLERS[fix_id](ctx)
    except Exception as exc:  # noqa: BLE001 - never leave UI/CLI with a crash
        return FixResult(
            fix_id,
            False,
            f"Unexpected fix error: {exc}",
            [],
            FIXES[fix_id]["risk"],
        )

FIX_HANDLERS = _FIX_HANDLERS

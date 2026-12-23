"""Chezmoi sync fixes in both directions."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from ..common import run_tool
from ..context import _last_line
from ..models import FIXES, FixResult, _Context


def _chezmoi_source(ctx: _Context) -> tuple[Path, str | None]:
    source = ctx.home / ".local/share/chezmoi"
    if not source.is_dir():
        return source, f"Chezmoi source tree was not found: {source}"
    return source, None

def _output_changes(result: subprocess.CompletedProcess) -> list[str]:
    output_lines = [
        line.strip()
        for line in (result.stdout + "\n" + result.stderr).splitlines()
        if line.strip()
    ]
    changed = output_lines[:20]
    if len(output_lines) > len(changed):
        changed.append(f"... and {len(output_lines) - len(changed)} more line(s)")
    return changed

def _fix_chezmoi_from_repo(ctx: _Context) -> FixResult:
    fix_id = "fix_chezmoi_from_repo"
    risk = FIXES[fix_id]["risk"]
    chezmoi = shutil.which("chezmoi")
    if not chezmoi:
        return FixResult(fix_id, False, "chezmoi was not found on PATH", [], risk)
    source, error = _chezmoi_source(ctx)
    if error:
        return FixResult(fix_id, False, error, [], risk)
    result = run_tool([chezmoi, "update", "--force"], timeout=180)
    if result is None:
        return FixResult(fix_id, False, "chezmoi update timed out", [], risk)
    changed = _output_changes(result)
    if result.returncode != 0:
        detail = (
            _last_line(result.stderr or result.stdout)
            or f"exit {result.returncode}"
        )
        return FixResult(
            fix_id,
            False,
            f"chezmoi update failed: {detail}",
            changed,
            risk,
        )
    message = (
        "Synced dotfiles from the chezmoi repository"
        if changed
        else "Dotfiles are already up to date"
    )
    return FixResult(fix_id, True, message, changed, risk)

def _fix_chezmoi_to_repo(ctx: _Context) -> FixResult:
    fix_id = "fix_chezmoi_to_repo"
    risk = FIXES[fix_id]["risk"]
    source, error = _chezmoi_source(ctx)
    if error:
        return FixResult(fix_id, False, error, [], risk)
    if not shutil.which("chezmoi"):
        return FixResult(fix_id, False, "chezmoi was not found on PATH", [], risk)
    script = ctx.home / ".local/bin/chezmoi-sync"
    if not script.is_file():
        found = shutil.which("chezmoi-sync")
        if not found:
            return FixResult(
                fix_id,
                False,
                f"chezmoi-sync script was not found at {script}",
                [],
                risk,
            )
        script = Path(found)
    if not os.access(script, os.X_OK):
        return FixResult(
            fix_id,
            False,
            f"chezmoi-sync script is not executable: {script}",
            [],
            risk,
        )
    result = run_tool([str(script)], timeout=300)
    if result is None:
        return FixResult(fix_id, False, "chezmoi-sync timed out", [], risk)
    changed = _output_changes(result)
    if result.returncode != 0:
        detail = (
            _last_line(result.stderr or result.stdout)
            or f"exit {result.returncode}"
        )
        return FixResult(
            fix_id,
            False,
            f"chezmoi-sync failed: {detail}",
            changed,
            risk,
        )
    message = (
        "Synced local dotfiles to the chezmoi repository"
        if changed
        else "Dotfiles repository is already up to date"
    )
    return FixResult(fix_id, True, message, changed, risk)

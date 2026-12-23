"""Chezmoi and dotfiles repository health checks."""

from __future__ import annotations

import shlex
import shutil

from ..common import run_tool
from ..context import _last_line, _package_install_hint
from ..models import CheckResult, _Context, _check


def _dotfiles_checks(ctx: _Context) -> list[CheckResult]:
    results: list[CheckResult] = []
    source = ctx.home / ".local/share/chezmoi"
    if not source.is_dir():
        results.append(
            _check(
                "dotfiles.source",
                "dotfiles",
                "Chezmoi source",
                "Chezmoi source tree was not found",
                "warn",
                detail=str(source),
                command=(
                    "git clone https://github.com/AhmedHalim96/dotfiles.git "
                    + shlex.quote(str(source))
                ),
                fix_label="Clone dotfiles repository",
                fix_risk="manual",
            )
        )
    else:
        detail = str(source)
        git = shutil.which("git")
        if git and (source / ".git").exists():
            result = run_tool(
                [git, "-C", str(source), "rev-parse", "--short", "HEAD"],
                timeout=5,
            )
            if result is not None and result.returncode == 0:
                detail += f"\nHEAD {result.stdout.strip()}"
        results.append(
            _check(
                "dotfiles.source",
                "dotfiles",
                "Chezmoi source",
                "Chezmoi source tree is present",
                detail=detail,
            )
        )

    chezmoi = shutil.which("chezmoi")
    if not chezmoi:
        chezmoi_command, _chezmoi_label = _package_install_hint(["chezmoi"])
        results.append(
            _check(
                "dotfiles.status",
                "dotfiles",
                "Chezmoi status",
                "chezmoi was not found on PATH",
                "warn",
                detail="Install chezmoi to compare the home directory with the source tree.",
                command=chezmoi_command,
                fix_label="Install chezmoi",
                fix_risk="needs_root",
            )
        )
    elif not source.is_dir():
        results.append(
            _check(
                "dotfiles.status",
                "dotfiles",
                "Chezmoi status",
                "Skipped because the source tree is missing",
                "unknown",
                detail=str(source),
            )
        )
    else:
        result = run_tool([chezmoi, "status"], timeout=12)
        if result is None:
            results.append(
                _check(
                    "dotfiles.status",
                    "dotfiles",
                    "Chezmoi status",
                    "chezmoi status timed out",
                    "unknown",
                )
            )
        elif result.returncode != 0:
            results.append(
                _check(
                    "dotfiles.status",
                    "dotfiles",
                    "Chezmoi status",
                    "chezmoi status failed",
                    "unknown",
                    detail=_last_line(result.stderr or result.stdout)
                    or f"exit {result.returncode}",
                )
            )
        else:
            lines = [
                line for line in result.stdout.splitlines() if line.strip()
            ]
            if lines:
                shown = lines[:20]
                detail = "\n".join(shown)
                if len(lines) > len(shown):
                    detail += f"\n... and {len(lines) - len(shown)} more"
                results.append(
                    _check(
                        "dotfiles.status",
                        "dotfiles",
                        "Chezmoi status",
                        f"{len(lines)} file(s) differ from chezmoi source",
                        "warn",
                        detail=detail,
                        fix_id="fix_chezmoi_to_repo",
                    )
                )
            else:
                results.append(
                    _check(
                        "dotfiles.status",
                        "dotfiles",
                        "Chezmoi status",
                        "No pending chezmoi changes",
                        fix_id="fix_chezmoi_from_repo",
                    )
                )
    return results

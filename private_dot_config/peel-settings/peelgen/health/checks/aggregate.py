"""Top-level check runner, summary counts and overall status."""

from __future__ import annotations

from ...schema import TargetDirs
from ..constants import STATUSES
from ..context import _make_context
from ..models import CheckResult
from .config import _config_checks
from .dotfiles import _dotfiles_checks
from .environment import _environment_checks
from .fonts import _fonts_check
from .runtime import _runtime_checks
from .services import _service_checks
from .system import _system_checks


def run_checks(
    settings_path: Path | str | None = None,
    settings: dict | None = None,
    dirs: TargetDirs | None = None,
    *,
    home: Path | str | None = None,
) -> list[CheckResult]:
    """Run every read-only check and return a deterministically ordered list."""
    ctx = _make_context(settings_path, settings, dirs, home)
    results: list[CheckResult] = []
    results.extend(_runtime_checks(ctx))
    results.extend(_config_checks(ctx))
    results.extend(_service_checks(ctx))
    results.extend(_system_checks(ctx))
    results.extend(_environment_checks(ctx))
    results.append(_fonts_check(ctx.settings))
    results.extend(_dotfiles_checks(ctx))
    return results

def summarize(checks: list[CheckResult]) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for item in checks:
        counts[item.status] = counts.get(item.status, 0) + 1
    counts["total"] = len(checks)
    return counts

def overall_status(checks: list[CheckResult]) -> str:
    counts = summarize(checks)
    if counts.get("error"):
        return "error"
    if counts.get("warn") or counts.get("unknown"):
        return "warn"
    return "ok"

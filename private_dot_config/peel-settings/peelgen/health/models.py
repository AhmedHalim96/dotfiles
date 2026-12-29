"""Result models and the helper that builds check results."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..schema import TargetDirs
from .constants import FIXES, STATUSES


@dataclass(frozen=True)
class CheckResult:
    id: str
    category: str
    title: str
    summary: str
    detail: str = ""
    status: str = "ok"
    fix_id: str | None = None
    fix_label: str = ""
    fix_risk: str = ""
    command: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "category": self.category,
            "title": self.title,
            "summary": self.summary,
            "detail": self.detail,
            "status": self.status,
            "fix_id": self.fix_id,
            "fix_label": self.fix_label,
            "fix_risk": self.fix_risk,
            "command": self.command,
        }

@dataclass(frozen=True)
class FixResult:
    fix_id: str
    ok: bool
    message: str
    changed: list[str] = field(default_factory=list)
    risk: str = ""

    def to_dict(self) -> dict:
        return {
            "fix_id": self.fix_id,
            "ok": self.ok,
            "message": self.message,
            "changed": list(self.changed),
            "risk": self.risk,
        }

@dataclass(frozen=True)
class _Context:
    settings_path: Path
    settings: dict
    settings_valid: bool
    settings_error: str | None
    dirs: TargetDirs
    home: Path

@dataclass(frozen=True)
class _ExpectedUnit:
    name: str
    unit_path: Path
    title: str
    description: str
    companion: Path | None = None
    package_unit: bool = False

def fix_meta(fix_id: str | None) -> dict[str, str]:
    if not fix_id:
        return {}
    return dict(FIXES.get(fix_id, {}))

def fix_description(fix_id: str | None) -> str:
    if not fix_id:
        return ""
    return FIXES.get(fix_id, {}).get("description", "")

def _check(
    check_id: str,
    category: str,
    title: str,
    summary: str,
    status: str = "ok",
    *,
    detail: str = "",
    fix_id: str | None = None,
    command: str = "",
    fix_label: str = "",
    fix_risk: str = "",
) -> CheckResult:
    meta = fix_meta(fix_id)
    if meta:
        fix_label = fix_label or meta.get("label", "")
        fix_risk = fix_risk or meta.get("risk", "")
    if fix_risk and not fix_label:
        fix_label = "Fix"
    return CheckResult(
        id=check_id,
        category=category,
        title=title,
        summary=summary,
        detail=detail,
        status=status if status in STATUSES else "unknown",
        fix_id=fix_id,
        fix_label=fix_label,
        fix_risk=fix_risk,
        command=command,
    )

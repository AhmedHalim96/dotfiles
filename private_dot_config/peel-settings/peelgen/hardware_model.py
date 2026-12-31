"""Shared status constants and result model for hardware health checks."""

from __future__ import annotations

from dataclasses import dataclass

STATUSES = ("ok", "warn", "error", "unknown")
STATUS_LABELS = {
    "ok": "Healthy",
    "warn": "Warnings",
    "error": "Issues found",
    "unknown": "Limited visibility",
}
STATUS_ORDER = {"ok": 0, "unknown": 1, "warn": 2, "error": 3}


@dataclass(frozen=True)
class HardwareCheck:
    id: str
    title: str
    summary: str
    detail: str = ""
    status: str = "ok"
    command: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "summary": self.summary,
            "detail": self.detail,
            "status": self.status,
            "command": self.command,
        }


def summarize(checks: list[HardwareCheck]) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1
    counts["total"] = len(checks)
    return counts


def overall_status(checks: list[HardwareCheck]) -> str:
    """Return the most important status, treating unknown as limited visibility."""
    statuses = {check.status for check in checks}
    if "error" in statuses:
        return "error"
    if "warn" in statuses:
        return "warn"
    if "unknown" in statuses:
        return "unknown"
    return "ok"

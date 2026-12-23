"""CLI implementation of ``peel doctor``."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import TextIO

from peelgen import health


_STATUS_LABELS = {
    "ok": "Healthy",
    "warn": "Warnings",
    "error": "Issues found",
    "unknown": "Limited visibility",
}


def _write_fixes(fixes: list[health.FixResult], out: TextIO) -> None:
    if not fixes:
        return
    print("Fixes", file=out)
    for result in fixes:
        tag = "ok" if result.ok else "error"
        print(f"  [{tag}] {result.fix_id}: {result.message}", file=out)
        for change in result.changed:
            print(f"      - {change}", file=out)
    print("", file=out)


def _write_checks(checks: list[health.CheckResult], out: TextIO) -> None:
    by_category: dict[str, list[health.CheckResult]] = {}
    for check in checks:
        by_category.setdefault(check.category, []).append(check)

    for category in health.CATEGORY_ORDER:
        items = by_category.get(category)
        if not items:
            continue
        print(health.CATEGORY_TITLES.get(category, category), file=out)
        for check in items:
            print(
                f"  [{check.status}] {check.title} — {check.summary}",
                file=out,
            )
            for line in check.detail.splitlines():
                print(f"        {line}", file=out)
            if check.fix_id:
                risk = f" ({check.fix_risk})" if check.fix_risk else ""
                label = check.fix_label or "Fix"
                print(
                    f"        Fix: {label}{risk} — "
                    f"peel doctor --fix-id {check.fix_id}",
                    file=out,
                )
            elif check.fix_label:
                risk = f" ({check.fix_risk})" if check.fix_risk else ""
                print(f"        Action: {check.fix_label}{risk}", file=out)
            if check.command:
                print(f"        Command: {check.command}", file=out)
        print("", file=out)


def _settings_path_text(settings_path: str | Path | None) -> str:
    if settings_path is None:
        return str(health.DEFAULT_SETTINGS_PATH)
    return str(Path(settings_path).expanduser())


def run_doctor(
    settings_path: str | Path | None = None,
    *,
    as_json: bool = False,
    category: str | None = None,
    fix_safe: bool = False,
    fix_id: str | None = None,
    sync_chezmoi_from: bool = False,
    sync_chezmoi_to: bool = False,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    out = out or sys.stdout
    err = err or sys.stderr

    if sync_chezmoi_from and sync_chezmoi_to:
        print(
            "Use only one of --sync-chezmoi-from and --sync-chezmoi-to",
            file=err,
        )
        return 2
    sync_fix_id = (
        "fix_chezmoi_from_repo"
        if sync_chezmoi_from
        else ("fix_chezmoi_to_repo" if sync_chezmoi_to else None)
    )
    if sync_fix_id is not None:
        if fix_id is not None and fix_id != sync_fix_id:
            print(
                "Use only one of --fix-id and --sync-chezmoi-from/--sync-chezmoi-to",
                file=err,
            )
            return 2
        fix_id = sync_fix_id
    if category is not None and category not in health.CATEGORY_ORDER:
        print(
            f"Unknown category {category!r}; choose from: "
            + ", ".join(health.CATEGORY_ORDER),
            file=err,
        )
        return 2
    if fix_id is not None and fix_id not in health.FIXES:
        print(
            f"Unknown fix {fix_id!r}; choose from: "
            + ", ".join(health.FIXES),
            file=err,
        )
        return 2

    checks = health.run_checks(settings_path)
    fixes: list[health.FixResult] = []

    if fix_id is not None:
        fixes.append(health.apply_fix(fix_id, settings_path))
    elif fix_safe:
        seen: set[str] = set()
        candidates = (
            [check for check in checks if check.category == category]
            if category is not None
            else checks
        )
        for check in candidates:
            if (
                check.fix_id
                and check.fix_risk == "safe"
                and check.fix_id not in seen
                and check.fix_id in health.FIXES
            ):
                seen.add(check.fix_id)
                fixes.append(health.apply_fix(check.fix_id, settings_path))

    if fixes:
        checks = health.run_checks(settings_path)

    filtered = (
        [check for check in checks if check.category == category]
        if category is not None
        else checks
    )
    summary = health.summarize(filtered)
    overall = health.overall_status(filtered)
    return_code = 1 if summary.get("error") else 0
    if any(not result.ok for result in fixes):
        return_code = 1

    if as_json:
        payload = {
            "version": 1,
            "generated_at": int(time.time()),
            "settings_path": _settings_path_text(settings_path),
            "overall": overall,
            "summary": summary,
            "fixes": [result.to_dict() for result in fixes],
            "checks": [check.to_dict() for check in filtered],
        }
        print(json.dumps(payload, indent=2), file=out)
        return return_code

    heading = f"Peel doctor — {_STATUS_LABELS.get(overall, overall)}"
    if category is not None:
        heading += f" ({health.CATEGORY_TITLES.get(category, category)})"
    print(heading, file=out)
    print(
        f"{summary['ok']} ok, {summary['warn']} warn, "
        f"{summary['error']} error, {summary['unknown']} unknown",
        file=out,
    )
    print("", file=out)
    _write_fixes(fixes, out)
    _write_checks(filtered, out)
    return return_code


__all__ = ["run_doctor"]

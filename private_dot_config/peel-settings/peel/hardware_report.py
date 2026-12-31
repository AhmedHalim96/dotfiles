"""User-timer entry point for periodic hardware health reports.

Run as ``python3 -m peel.hardware_report`` from the Peel Settings checkout by
``peel-hardware-report.timer``.  It respects ``periodic_report`` and
``notify_on_issues`` in ``~/.config/peel/hardware.json``, writes timestamped
text/JSON reports under ``~/.local/state/peel/hardware-reports`` and sends a
desktop notification only when warnings or errors are found.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time

from peelgen import hardware


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run and save a Peel hardware health report."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run even when periodic reports are disabled",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the report instead of saving or notifying",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the report payload as JSON",
    )
    return parser.parse_args(argv)


def _notification_text(
    checks: list[hardware.HardwareCheck], report_path: str
) -> tuple[str, str]:
    summary = hardware.summarize(checks)
    overall = hardware.overall_status(checks)
    if overall == "error":
        title = "Hardware health: issues found"
    else:
        title = "Hardware health: warnings"
    counts = (
        f"{summary['error']} issue"
        f"{'s' if summary['error'] != 1 else ''}, "
        f"{summary['warn']} warning"
        f"{'s' if summary['warn'] != 1 else ''}"
    )
    problems = [
        f"{check.title}: {check.summary}"
        for check in checks
        if check.status in ("warn", "error")
    ]
    lines = [counts]
    lines.extend(problems[:3])
    if len(problems) > 3:
        lines.append(f"+{len(problems) - 3} more")
    lines.append(f"Report: {report_path}")
    return title, "\n".join(lines)


def _send_notification(
    checks: list[hardware.HardwareCheck], report_path: str
) -> bool:
    notify = shutil.which("notify-send")
    if not notify:
        return False
    title, body = _notification_text(checks, report_path)
    icon = (
        "dialog-error-symbolic"
        if hardware.overall_status(checks) == "error"
        else "dialog-warning-symbolic"
    )
    try:
        completed = subprocess.run(
            [
                notify,
                "--app-name",
                "Peel Settings",
                "--icon",
                icon,
                "--urgency",
                "normal",
                title,
                body,
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Could not send notification: {exc}", file=sys.stderr)
        return False
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        print(
            "notify-send failed: "
            + (detail or f"exit {completed.returncode}"),
            file=sys.stderr,
        )
        return False
    return True


def interactive_sudo_runner(*, on_output=None):
    """Authenticate with the shared askpass/sudo cache for interactive checks.

    Returns ``(runner, error_message)``.  ``runner`` is ``None`` when smartctl,
    sudo or an askpass provider is unavailable, or when the user cancels
    authentication; in that case the checks still run unprivileged.
    """
    if not shutil.which("smartctl"):
        return None, ""
    sudo = shutil.which("sudo")
    if not sudo:
        return None, ""
    try:
        from peelui import packages as packages_mod
    except Exception:  # noqa: BLE001 - hardware checks can run unprivileged
        return None, ""
    found = packages_mod.find_askpass_tool()
    if found is None:
        return None, ""
    result = packages_mod.authenticate_sudo(
        sudo_path=sudo,
        askpass_tool=found[1],
        on_output=on_output,
    )
    if not result.ok:
        return None, result.message
    return hardware.sudo_smartctl_runner(sudo), ""


def record_report(
    checks: list[hardware.HardwareCheck],
    *,
    prefs: dict | None = None,
    generated_at: float | None = None,
) -> hardware.SavedReport:
    """Save a report and send the configured notification when needed."""
    if prefs is None:
        prefs = hardware.read_report_prefs()
    saved = hardware.write_report(checks, generated_at=generated_at)
    if (
        prefs.get("notify_on_issues")
        and hardware.overall_status(checks) in ("warn", "error")
    ):
        _send_notification(checks, str(saved.text_path))
    return saved


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    prefs = hardware.read_report_prefs()
    if not prefs["periodic_report"] and not args.force:
        return 0
    timestamp = time.time()
    runner = hardware.cached_sudo_runner()
    checks = hardware.run_checks(runner=runner)
    overall = hardware.overall_status(checks)
    if args.dry_run:
        if args.json:
            print(
                json.dumps(
                    hardware.report_payload(checks, generated_at=timestamp),
                    indent=2,
                )
            )
        else:
            sys.stdout.write(
                hardware.format_report(checks, generated_at=timestamp)
            )
        return 0

    saved = record_report(checks, prefs=prefs, generated_at=timestamp)
    if args.json:
        print(
            json.dumps(
                hardware.report_payload(checks, generated_at=timestamp),
                indent=2,
            )
        )
    else:
        summary = hardware.summarize(checks)
        print(
            f"{hardware.STATUS_LABELS.get(overall, overall)}: "
            f"{summary['ok']} ok, {summary['warn']} warn, "
            f"{summary['error']} error, {summary['unknown']} unknown"
        )
        print(saved.text_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

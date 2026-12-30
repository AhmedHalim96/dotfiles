"""User-timer entry point for package update reminders.

Run as ``python3 -m peel.update_reminder`` from the Peel Settings checkout by
``peel-update-reminder.timer``.  It respects ``update_reminder`` in
``~/.config/peel/packages.json`` and sends one desktop notification when
package updates are pending.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys

from peelui import packages as packages_mod


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Show a desktop notification for pending package updates."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Notify even when reminders are disabled (also reports up to date)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the notification instead of sending it",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    prefs = packages_mod.read_package_prefs()
    if not prefs["update_reminder"] and not args.force:
        return 0
    pacman = shutil.which("pacman")
    if not pacman:
        print("pacman was not found on PATH", file=sys.stderr)
        return 1
    try:
        updates = packages_mod.list_updates(pacman)
    except Exception as exc:  # noqa: BLE001 - timer job reports failure
        print(f"Could not check package updates: {exc}", file=sys.stderr)
        return 1
    title, body = packages_mod.format_update_reminder(updates, test=args.force)
    if not title:
        return 0
    if args.dry_run:
        print(title)
        print(body)
        return 0
    notify = shutil.which("notify-send")
    if not notify:
        print("notify-send was not found on PATH", file=sys.stderr)
        return 1
    try:
        result = subprocess.run(
            [
                notify,
                "--app-name",
                "Peel Settings",
                "--icon",
                "software-update-available-symbolic",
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
        return 1
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        print(
            f"notify-send failed: {detail or f'exit {result.returncode}'}",
            file=sys.stderr,
        )
        return result.returncode
    print(title)
    return 0


if __name__ == "__main__":
    sys.exit(main())

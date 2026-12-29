"""Notification status probe backed by the Peel notification daemon state."""

from __future__ import annotations

from pathlib import Path

from peelgen.notifications import read_notification_status


def read_notifications(
    state_path: Path | str | None = None, backend: str = "gtk"
) -> dict:
    """Read the persisted Peel notification daemon snapshot.

    The daemon writes history and DND state atomically on every change, so
    reading the state file gives the status monitor the same count/DND state
    without shelling out to a separate notification client. When SwayNC owns
    notifications this probe stays neutral and SwayNC manages its own UI.
    """
    if backend == "swaync":
        return {
            "icon": "",
            "count": 0,
            "dnd": False,
            "tooltip": "Notifications (SwayNC)",
        }
    try:
        return read_notification_status(state_path)
    except Exception:  # noqa: BLE001 - keep status polling alive
        return {
            "icon": "",
            "count": 0,
            "dnd": False,
            "tooltip": "Notifications unavailable",
        }


__all__ = ["read_notifications"]

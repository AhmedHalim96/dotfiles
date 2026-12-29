"""Backend-aware bridge used by the eww control center.

The eww bar can run with either ``notifications.backend = "gtk"`` (Peel's
native notification daemon and overlay) or ``"swaync"``.  Its status stream
and action scripts delegate here so they read the active backend, stream the
same JSON shape eww expects and route clicks to the right service.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from peelgen.notifications import (
    UI_BUS_NAME,
    UI_INTERFACE,
    UI_PATH,
)

DEFAULT_SETTINGS = Path.home() / ".config/peel-settings/settings.json"

ICON_MAP = {
    "notification": "",
    "none": "",
    "dnd-notification": "",
    "dnd-none": "",
    "inhibited-notification": "",
    "inhibited-none": "",
    "dnd-inhibited-notification": "",
    "dnd-inhibited-none": "",
}

ACTIONS = (
    "toggle-dnd",
    "clear-all",
    "toggle-drawer",
    "open-drawer",
    "close-drawer",
)


def current_backend(path: Path | str | None = None) -> str:
    settings_path = Path(path) if path is not None else Path(
        os.environ.get("PEEL_SETTINGS_PATH", DEFAULT_SETTINGS)
    )
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return "gtk"
    notifications = data.get("notifications") if isinstance(data, dict) else None
    value = (
        notifications.get("backend")
        if isinstance(notifications, dict)
        else None
    )
    return value if value in ("gtk", "swaync") else "gtk"


def eww_status_from_state(state: dict | None) -> dict:
    """Convert a Peel daemon snapshot into the payload eww controls expect."""
    if not isinstance(state, dict):
        state = {}
    notifications = state.get("notifications")
    if not isinstance(notifications, list):
        notifications = []
    count = len(notifications)
    dnd = bool(state.get("dnd"))
    if dnd:
        alt = "dnd-none"
    elif count:
        alt = "notification"
    else:
        alt = "none"
    return {
        "icon": ICON_MAP.get(alt, ""),
        "alt": alt,
        "count": count,
        "dnd": dnd,
        "tooltip": "Do Not Disturb" if dnd else f"{count} unread",
    }


def _status_swaync() -> int:
    if shutil.which("swaync-client") is None:
        print(
            json.dumps(
                {
                    "icon": "",
                    "alt": "none",
                    "count": 0,
                    "dnd": False,
                    "tooltip": "swaync-client missing",
                }
            ),
            flush=True,
        )
        return 0
    proc = subprocess.Popen(
        ["swaync-client", "-swb"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    assert proc.stdout is not None
    for line in iter(proc.stdout.readline, ""):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
            alt = str(data.get("alt", "none"))
            payload = {
                "icon": ICON_MAP.get(alt, ""),
                "alt": alt,
                "count": int(data.get("count", 0) or 0),
                "dnd": alt.startswith("dnd"),
                "tooltip": data.get(
                    "tooltip", f"{int(data.get('count', 0) or 0)} Notifications"
                ),
            }
            print(json.dumps(payload), flush=True)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    return 0


def _status_gtk() -> int:
    from .client import NotificationClient

    last: list[str | None] = [None]

    def emit(state: dict) -> None:
        encoded = json.dumps(eww_status_from_state(state))
        if encoded == last[0]:
            return
        last[0] = encoded
        print(encoded, flush=True)

    client = NotificationClient(emit)
    client.start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        client.stop()
    return 0


def status_main() -> int:
    if current_backend() == "swaync":
        return _status_swaync()
    return _status_gtk()


def _gtk_action(action: str) -> bool:
    if action == "toggle-dnd":
        member, signature, body = "ToggleDnd", "", []
    elif action == "clear-all":
        member, signature, body = "ClearAll", "", []
    elif action in ("toggle-drawer", "open-drawer", "close-drawer"):
        member = "RequestDrawer"
        signature = "s"
        body = [action[: -len("-drawer")]]
    else:
        return False

    async def call() -> bool:
        try:
            from dbus_next.aio import MessageBus
            from dbus_next.constants import BusType, MessageType
            from dbus_next.message import Message
        except Exception:  # noqa: BLE001 - optional dependency
            return False
        try:
            bus = await MessageBus(bus_type=BusType.SESSION).connect()
        except Exception:  # noqa: BLE001 - no session bus
            return False
        try:
            reply = await asyncio.wait_for(
                bus.call(
                    Message(
                        destination=UI_BUS_NAME,
                        path=UI_PATH,
                        interface=UI_INTERFACE,
                        member=member,
                        signature=signature,
                        body=body,
                    )
                ),
                timeout=3.0,
            )
            if reply is None:
                return False
            return reply.message_type != MessageType.ERROR
        except Exception:  # noqa: BLE001 - daemon missing or call failed
            return False
        finally:
            try:
                bus.disconnect()
            except Exception:  # noqa: BLE001
                pass

    try:
        return asyncio.run(call())
    except Exception:  # noqa: BLE001
        return False


def _swaync_action(action: str) -> bool:
    client = shutil.which("swaync-client")
    if client is None:
        return False
    args = {
        "toggle-dnd": ["--toggle-dnd"],
        "clear-all": ["--close-all"],
        "toggle-drawer": ["--toggle-panel"],
        "open-drawer": ["--open-panel"],
        "close-drawer": ["--close-panel"],
    }.get(action)
    if args is None:
        return False
    try:
        result = subprocess.run(
            [client, *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def perform_action(action: str, backend: str | None = None) -> bool:
    if action not in ACTIONS:
        return False
    chosen = backend if backend in ("gtk", "swaync") else current_backend()
    if chosen == "swaync":
        return _swaync_action(action)
    return _gtk_action(action)


def action_main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ACTIONS:
        print(
            "usage: notify-ctl.py {" + ",".join(ACTIONS) + "}",
            file=sys.stderr,
        )
        return 2
    return 0 if perform_action(args[0]) else 1


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: bridge.py status|<action>", file=sys.stderr)
        return 2
    if args[0] == "status":
        return status_main()
    return action_main(args)


__all__ = [
    "ACTIONS",
    "current_backend",
    "eww_status_from_state",
    "main",
    "perform_action",
    "status_main",
]


if __name__ == "__main__":
    raise SystemExit(main())

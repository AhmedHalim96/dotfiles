#!/usr/bin/env python3
"""Peel notification daemon.

Owns ``org.freedesktop.Notifications`` for freedesktop notification clients
and exposes a small JSON-over-D-Bus API for the Peel bar's toast stack and
notification drawer. State is persisted by :mod:`peelgen.notifications`.
"""

from __future__ import annotations

import asyncio
import json
import signal
import sys
import time
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from peelgen.notifications import (  # noqa: E402
    APP_NAME,
    CAPABILITIES,
    DAEMON_VERSION,
    DBUS_NAME,
    DBUS_PATH,
    NotificationStore,
    SPEC_VERSION,
    UI_BUS_NAME,
    UI_INTERFACE,
    UI_PATH,
)


def _log(message: str) -> None:
    print(f"peel-notify: {message}", file=sys.stderr, flush=True)


def _import_dbus():
    try:
        from dbus_next.aio import MessageBus
        from dbus_next.constants import BusType, NameFlag, RequestNameReply
        from dbus_next.service import ServiceInterface, method, signal
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"dbus-next is required for peel-notify: {exc}") from exc
    return (
        MessageBus,
        BusType,
        NameFlag,
        RequestNameReply,
        ServiceInterface,
        method,
        signal,
    )


def build_interfaces(store: NotificationStore):
    """Create the two D-Bus service objects (factored out for tests)."""
    (
        _MessageBus,
        _BusType,
        _NameFlag,
        _RequestNameReply,
        ServiceInterface,
        method,
        signal,
    ) = _import_dbus()

    class NotificationsService(ServiceInterface):
        def __init__(self):
            super().__init__(DBUS_NAME)
            self.store = store
            self.ui = None  # linked by build_interfaces below
            self.deadlines: dict[int, float] = {}
            self.paused: dict[int, float] = {}

        # -- standard org.freedesktop.Notifications ---------------------
        @method()
        def GetCapabilities(self) -> "as":
            return list(CAPABILITIES)

        @method()
        def GetServerInformation(self) -> "ssss":
            return [APP_NAME, "Peel", DAEMON_VERSION, SPEC_VERSION]

        @method()
        def Notify(
            self,
            app_name: "s",
            replaces_id: "u",
            app_icon: "s",
            summary: "s",
            body: "s",
            actions: "as",
            hints: "a{sv}",
            expire_timeout: "i",
        ) -> "u":
            notification_id, record, _replaced = self.store.add(
                app_name=app_name,
                replaces_id=int(replaces_id or 0),
                app_icon=app_icon,
                summary=summary,
                body=body,
                actions=actions,
                hints=hints,
                expire_timeout=int(expire_timeout),
            )
            self._forget(notification_id)
            self._schedule_expiry(notification_id, record)
            self._broadcast_state()
            return int(notification_id)

        @method()
        def CloseNotification(self, notification_id: "u") -> "":
            cid = int(notification_id)
            _record, was_active = self.store.close(cid, 3)
            if was_active:
                self._forget(cid)
                self.NotificationClosed(cid, 3)
                self._broadcast_state()
            return None

        @signal()
        def NotificationClosed(self, notification_id: "u", reason: "u") -> "uu":
            return [int(notification_id), int(reason)]

        @signal()
        def ActionInvoked(self, notification_id: "u", action_key: "s") -> "us":
            return [int(notification_id), str(action_key)]

        # -- internal expiry / pause helpers ----------------------------
        def _schedule_expiry(self, notification_id: int, record: dict) -> None:
            self.deadlines.pop(notification_id, None)
            self.paused.pop(notification_id, None)
            timeout = int(record.get("expire_timeout") or 0)
            if timeout <= 0:
                return
            if self.store.dnd:
                self.paused[notification_id] = timeout / 1000.0
            else:
                self.deadlines[notification_id] = (
                    time.monotonic() + timeout / 1000.0
                )

        def _forget(self, notification_id: int) -> None:
            self.deadlines.pop(notification_id, None)
            self.paused.pop(notification_id, None)

        def expire_due(self) -> list[int]:
            now = time.monotonic()
            due = [
                cid
                for cid, deadline in list(self.deadlines.items())
                if deadline <= now
            ]
            closed: list[int] = []
            for cid in due:
                _record, was_active = self.store.close(cid, 1)
                self._forget(cid)
                if was_active:
                    self.NotificationClosed(cid, 1)
                    closed.append(cid)
            if closed:
                self._broadcast_state()
            return closed

        def _broadcast_state(self) -> None:
            if self.ui is not None:
                self.ui._emit_state()

    class UIDataService(ServiceInterface):
        def __init__(self, notifications: NotificationsService):
            super().__init__(UI_INTERFACE)
            self.store = store
            self.notifications = notifications

        @method()
        def GetState(self) -> "s":
            return json.dumps(self.store.snapshot(), ensure_ascii=False)

        def _apply_dnd(self, value: bool) -> None:
            changed = self.store.set_dnd(value)
            service = self.notifications
            if value:
                # Hold expiry deadlines while DND is enabled; notifications
                # added during DND start paused too.
                now = time.monotonic()
                for cid, deadline in list(service.deadlines.items()):
                    service.paused[cid] = max(0.0, deadline - now)
                service.deadlines.clear()
            else:
                now = time.monotonic()
                for cid, remaining in list(service.paused.items()):
                    if cid in self.store.active_ids and remaining > 0:
                        service.deadlines[cid] = (
                            now + max(0.05, float(remaining))
                        )
                service.paused.clear()
            if changed:
                self._emit_state()

        @method()
        def SetDnd(self, enabled: "b") -> "":
            self._apply_dnd(bool(enabled))
            return None

        @method()
        def ToggleDnd(self) -> "b":
            value = not bool(self.store.dnd)
            self._apply_dnd(value)
            return bool(value)

        @method()
        def ClearAll(self) -> "":
            had_notifications = bool(self.store.notifications)
            closed = self.store.clear_all(2)
            for cid in closed:
                self.notifications._forget(cid)
                self.notifications.NotificationClosed(cid, 2)
            if had_notifications or closed:
                self._emit_state()
            return None

        @method()
        def Dismiss(self, notification_id: "u") -> "":
            cid = int(notification_id)
            record, was_active = self.store.remove(cid)
            if record is None:
                return None
            self.notifications._forget(cid)
            if was_active:
                self.notifications.NotificationClosed(cid, 2)
            self._emit_state()
            return None

        @method()
        def Activate(self, notification_id: "u") -> "":
            cid = int(notification_id)
            record = self.store.get(cid)
            if record is None:
                return None
            keys = {
                str(action.get("key") or "")
                for action in (record.get("actions") or [])
                if isinstance(action, dict)
            }
            if "default" in keys:
                self.InvokeAction(cid, "default")
                return None
            if cid in self.store.active_ids:
                _record, was_active = self.store.close(cid, 2)
                self.notifications._forget(cid)
                if was_active:
                    self.notifications.NotificationClosed(cid, 2)
                self._emit_state()
            return None

        @method()
        def InvokeAction(self, notification_id: "u", action_key: "s") -> "":
            cid = int(notification_id)
            record = self.store.get(cid)
            if record is None:
                return None
            key = str(action_key or "default")
            keys = {
                str(action.get("key") or "")
                for action in (record.get("actions") or [])
                if isinstance(action, dict)
            }
            if key not in keys:
                return None
            service = self.notifications
            service.ActionInvoked(cid, key)
            changed = False
            if cid in self.store.active_ids and not record.get("resident"):
                _record, was_active = self.store.close(cid, 2)
                service._forget(cid)
                if was_active:
                    service.NotificationClosed(cid, 2)
                    changed = True
            if changed:
                self._emit_state()
            return None

        @method()
        def Pause(self, notification_id: "u") -> "":
            cid = int(notification_id)
            deadline = self.notifications.deadlines.pop(cid, None)
            if deadline is not None:
                remaining = max(0.0, deadline - time.monotonic())
                self.notifications.paused[cid] = remaining
            return None

        @method()
        def Resume(self, notification_id: "u") -> "":
            cid = int(notification_id)
            remaining = self.notifications.paused.pop(cid, None)
            if remaining is not None and cid in self.store.active_ids:
                self.notifications.deadlines[cid] = (
                    time.monotonic() + max(0.05, float(remaining))
                )
            return None

        @method()
        def Refresh(self) -> "":
            self._emit_state()
            return None

        @method()
        def RequestDrawer(self, action: "s") -> "":
            kind = str(action or "toggle").strip().lower()
            if kind not in ("toggle", "open", "close"):
                kind = "toggle"
            self.DrawerRequested(kind)
            return None

        @signal()
        def Changed(self, state_json: "s") -> "s":
            return state_json

        @signal()
        def DrawerRequested(self, action: "s") -> "s":
            return str(action)

        def _emit_state(self) -> None:
            self.Changed(json.dumps(self.store.snapshot(), ensure_ascii=False))

    notifications = NotificationsService()
    ui = UIDataService(notifications)
    notifications.ui = ui
    return notifications, ui


async def _run() -> int:
    (
        MessageBus,
        BusType,
        NameFlag,
        RequestNameReply,
        _ServiceInterface,
        _method,
        _signal,
    ) = _import_dbus()
    store = NotificationStore()
    notifications, ui = build_interfaces(store)
    bus = await MessageBus(bus_type=BusType.SESSION).connect()
    bus.export(DBUS_PATH, notifications)
    bus.export(UI_PATH, ui)
    try:
        reply = await bus.request_name(DBUS_NAME, NameFlag.DO_NOT_QUEUE)
    except Exception as exc:  # noqa: BLE001 - another daemon owns the name
        _log(f"could not own {DBUS_NAME}: {exc}")
        bus.disconnect()
        return 1
    if reply != RequestNameReply.PRIMARY_OWNER:
        _log(f"{DBUS_NAME} is already owned by another notification daemon")
        bus.disconnect()
        return 1
    await bus.request_name(UI_BUS_NAME, NameFlag.REPLACE_EXISTING)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop.set)
        except (NotImplementedError, RuntimeError):
            pass

    async def expiry_loop() -> None:
        while not stop.is_set():
            try:
                notifications.expire_due()
            except Exception as exc:  # noqa: BLE001 - keep daemon alive
                _log(f"expiry error: {exc}")
            try:
                await asyncio.wait_for(stop.wait(), timeout=0.25)
            except asyncio.TimeoutError:
                pass

    task = asyncio.create_task(expiry_loop())
    _log(f"ready on {DBUS_NAME} (state: {store.state_path})")
    try:
        await stop.wait()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        store.save()
        try:
            bus.disconnect()
        except Exception:  # noqa: BLE001
            pass
    return 0


def main() -> int:
    try:
        return asyncio.run(_run())
    except KeyboardInterrupt:
        return 0
    except Exception as exc:  # noqa: BLE001
        _log(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Background D-Bus client for the Peel notification daemon.

The bar uses this instead of the legacy ``swaync-client`` calls. It runs an
asyncio ``dbus-next`` loop in a worker thread, survives daemon restarts, and
delivers full JSON snapshots to the GTK thread through the callback.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading

from peelgen.notifications import UI_BUS_NAME, UI_INTERFACE, UI_PATH


def decode_state(body) -> dict | None:
    if isinstance(body, (list, tuple)) and body:
        value = body[0]
    else:
        value = body
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(value, str):
        return None
    try:
        payload = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


class NotificationClient:
    """Threaded D-Bus client with auto-reconnect."""

    def __init__(self, callback, on_connection=None, on_drawer=None):
        self.callback = callback
        self.on_connection = on_connection
        self.on_drawer = on_drawer
        self.connected = False
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._queue: asyncio.Queue | None = None
        self._stop_requested = False
        self._started = False

    def start(self) -> bool:
        if self._thread is not None:
            return True
        self._started = True
        self._thread = threading.Thread(
            target=self._thread_main, name="peel-notify-client", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_requested = True
        loop = self._loop
        event = self._stop_event
        if loop is not None and event is not None:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.5)

    # ------------------------------------------------------------------
    # Public actions (thread-safe)
    # ------------------------------------------------------------------

    def _submit(self, member: str, signature: str = "", body=None) -> bool:
        loop = self._loop
        queue = self._queue
        if loop is None or queue is None or not self.connected:
            return False
        try:
            loop.call_soon_threadsafe(
                queue.put_nowait, (member, signature, [] if body is None else list(body))
            )
            return True
        except RuntimeError:
            return False

    def refresh(self) -> bool:
        return self._submit("Refresh")

    def set_dnd(self, enabled: bool) -> bool:
        return self._submit("SetDnd", "b", [bool(enabled)])

    def clear_all(self) -> bool:
        return self._submit("ClearAll")

    def dismiss(self, notification_id: int) -> bool:
        return self._submit("Dismiss", "u", [int(notification_id)])

    def activate(self, notification_id: int) -> bool:
        return self._submit("Activate", "u", [int(notification_id)])

    def invoke_action(self, notification_id: int, key: str) -> bool:
        return self._submit("InvokeAction", "us", [int(notification_id), str(key)])

    def pause(self, notification_id: int) -> bool:
        return self._submit("Pause", "u", [int(notification_id)])

    def resume(self, notification_id: int) -> bool:
        return self._submit("Resume", "u", [int(notification_id)])

    def request_drawer(self, action: str = "toggle") -> bool:
        return self._submit("RequestDrawer", "s", [str(action)])

    # ------------------------------------------------------------------
    # Worker loop
    # ------------------------------------------------------------------

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._async_main())
        except Exception as exc:  # noqa: BLE001 - UI simply stays unavailable
            print(
                f"peel-bar: notification client stopped: {exc}",
                file=sys.stderr,
                flush=True,
            )

    async def _async_main(self) -> None:
        try:
            from dbus_next.aio import MessageBus
            from dbus_next.constants import BusType, MessageType
            from dbus_next.message import Message
        except Exception as exc:  # noqa: BLE001 - optional dependency
            print(
                f"peel-bar: notification D-Bus unavailable: {exc}",
                file=sys.stderr,
                flush=True,
            )
            return
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        self._queue = asyncio.Queue()
        if self._stop_requested:
            return
        while not self._stop_event.is_set() and not self._stop_requested:
            bus = None
            try:
                bus = await MessageBus(bus_type=BusType.SESSION).connect()
                bus.add_message_handler(self._on_message)
                await self._call(
                    bus,
                    Message,
                    MessageType,
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="AddMatch",
                    signature="s",
                    body=[
                        "type='signal',interface='"
                        + UI_INTERFACE
                        + "',path='"
                        + UI_PATH
                        + "'"
                    ],
                )
                state = await self._get_state(bus, Message, MessageType)
                if state is None:
                    # Daemon is not ready yet; retry without blocking startup.
                    bus.disconnect()
                    await self._sleep(1.0)
                    continue
                self.connected = True
                if self.on_connection is not None:
                    try:
                        self.on_connection(True)
                    except Exception:  # noqa: BLE001
                        pass
                self._deliver(state)
                worker = asyncio.create_task(
                    self._worker(bus, Message, MessageType)
                )
                stopper = asyncio.create_task(self._stop_event.wait())
                done, pending = await asyncio.wait(
                    {worker, stopper}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for task in done:
                    try:
                        task.result()
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:  # noqa: BLE001 - retry when daemon starts
                pass
            finally:
                if self.connected:
                    self.connected = False
                    if self.on_connection is not None:
                        try:
                            self.on_connection(False)
                        except Exception:  # noqa: BLE001
                            pass
                if bus is not None:
                    try:
                        bus.disconnect()
                    except Exception:  # noqa: BLE001
                        pass
            if not self._stop_event.is_set() and not self._stop_requested:
                await self._sleep(1.0)

    async def _sleep(self, seconds: float) -> None:
        event = self._stop_event
        if event is None:
            await asyncio.sleep(seconds)
            return
        try:
            await asyncio.wait_for(event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def _worker(self, bus, Message, MessageType) -> None:
        queue = self._queue
        assert queue is not None
        while not self._stop_event.is_set():
            member, signature, body = await queue.get()
            try:
                await self._call(
                    bus,
                    Message,
                    MessageType,
                    destination=UI_BUS_NAME,
                    path=UI_PATH,
                    interface=UI_INTERFACE,
                    member=member,
                    signature=signature or "",
                    body=body or [],
                )
            except Exception:  # noqa: BLE001 - disconnect triggers reconnect
                return

    async def _get_state(self, bus, Message, MessageType) -> dict | None:
        try:
            body = await self._call(
                bus,
                Message,
                MessageType,
                destination=UI_BUS_NAME,
                path=UI_PATH,
                interface=UI_INTERFACE,
                member="GetState",
            )
        except Exception:  # noqa: BLE001
            return None
        return decode_state(body)

    async def _call(
        self,
        bus,
        Message,
        MessageType,
        *,
        destination: str,
        path: str,
        interface: str,
        member: str,
        signature: str | None = None,
        body=None,
    ):
        message = Message(
            destination=destination,
            path=path,
            interface=interface,
            member=member,
            signature=signature or "",
            body=body if body is not None else [],
        )
        reply = await bus.call(message)
        if reply is None:
            raise RuntimeError("no D-Bus reply")
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(reply.error_name or "D-Bus error")
        if reply.message_type != MessageType.METHOD_RETURN:
            return None
        return reply.body

    def _on_message(self, message) -> bool:
        try:
            if (
                message.message_type.name != "SIGNAL"
                or message.interface != UI_INTERFACE
            ):
                return False
            if message.member == "Changed":
                state = decode_state(message.body)
                if state is not None:
                    self._deliver(state)
            elif message.member == "DrawerRequested":
                action = "toggle"
                body = message.body
                if isinstance(body, (list, tuple)) and body:
                    action = str(body[0] or "toggle")
                elif isinstance(body, str):
                    action = body or "toggle"
                if self.on_drawer is not None:
                    try:
                        self.on_drawer(action)
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001 - never break the bus loop
            pass
        return False

    def _deliver(self, state: dict) -> None:
        try:
            self.callback(state)
        except Exception as exc:  # noqa: BLE001
            print(
                f"peel-bar: notification callback failed: {exc}",
                file=sys.stderr,
                flush=True,
            )


__all__ = ["NotificationClient", "decode_state"]

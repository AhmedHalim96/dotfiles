"""Event-driven status watchers on the system D-Bus.

NetworkManager, power-profiles-daemon and UPower all publish change signals on
the system bus.  Listening to those signals keeps the bar and control center
up to date immediately instead of waiting for a multi-second polling loop.
The watcher is optional: when ``dbus-next`` or a service is unavailable the
status monitor's slower polling fallback keeps working.
"""

from __future__ import annotations

import asyncio
import socket
import struct
import threading

from .constants import PROFILE_ICONS, PROFILES
from .wifi import _empty_wifi, wifi_icon

NM_SERVICE = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
NM_DEVICE_IFACE = "org.freedesktop.NetworkManager.Device"
NM_WIRELESS_IFACE = "org.freedesktop.NetworkManager.Device.Wireless"
NM_AP_IFACE = "org.freedesktop.NetworkManager.AccessPoint"
NM_IP4_IFACE = "org.freedesktop.NetworkManager.IP4Config"
NM_DEVICE_TYPE_WIFI = 2
PP_SERVICE = "net.hadess.PowerProfiles"
PP_PATHS = (
    "/net/hadess/PowerProfiles",
    "/org/freedesktop/UPower/PowerProfiles",
)
PP_IFACES = (
    "net.hadess.PowerProfiles",
    "org.freedesktop.UPower.PowerProfiles",
)


def unwrap(value):
    """Recursively unwrap D-Bus variants into native Python values."""
    if hasattr(value, "value"):
        return unwrap(value.value)
    if isinstance(value, dict):
        return {unwrap(key): unwrap(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unwrap(item) for item in value]
    return value


def decode_ssid(value) -> str:
    """Decode the ``Ssid`` byte array returned by NetworkManager."""
    value = unwrap(value)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "ignore").strip()
    if isinstance(value, (list, tuple)):
        try:
            raw = bytes(int(item) & 0xFF for item in value)
        except (TypeError, ValueError):
            return ""
        return raw.decode("utf-8", "ignore").strip()
    return ""


def access_point_network(path: str, props: dict, active_path: str) -> dict | None:
    """Convert one NetworkManager access-point property map to UI state."""
    props = unwrap(props or {})
    if not isinstance(props, dict):
        return None
    ssid = decode_ssid(props.get("Ssid"))
    if not ssid:
        return None
    try:
        signal = max(0, min(100, int(props.get("Strength") or 0)))
    except (TypeError, ValueError):
        signal = 0
    try:
        flags = int(props.get("Flags") or 0)
        wpa_flags = int(props.get("WpaFlags") or 0)
        rsn_flags = int(props.get("RsnFlags") or 0)
    except (TypeError, ValueError):
        flags = wpa_flags = rsn_flags = 0
    security = "WPA/WPA2" if (flags & 1) or wpa_flags or rsn_flags else "Open"
    return {
        "ssid": ssid,
        "signal": signal,
        "active": path == active_path,
        "security": security,
        "icon": wifi_icon(signal, True),
    }


def build_wifi_state(
    enabled: bool,
    active_path: str,
    access_points: dict[str, dict] | None,
    ip: str = "",
) -> dict:
    """Build the same wifi dict as ``read_wifi`` from D-Bus properties."""
    state = _empty_wifi(bool(enabled))
    if not enabled:
        return state
    by_ssid: dict[str, dict] = {}
    for path, props in (access_points or {}).items():
        item = access_point_network(path, props, active_path)
        if item is None:
            continue
        previous = by_ssid.get(item["ssid"])
        if (
            previous is None
            or item["active"]
            or (not previous["active"] and item["signal"] > previous["signal"])
        ):
            by_ssid[item["ssid"]] = item
    networks = sorted(
        by_ssid.values(),
        key=lambda item: (not item["active"], -item["signal"], item["ssid"]),
    )
    active = next((item for item in networks if item["active"]), None)
    state["networks"] = networks
    state["connected"] = active is not None
    if active is not None:
        state["ssid"] = active["ssid"]
        state["signal"] = active["signal"]
        state["ip"] = ip or ""
    state["icon"] = wifi_icon(state["signal"], state["connected"])
    return state


def build_profile_state(active: str) -> dict:
    name = str(active or "balanced")
    if name not in PROFILE_ICONS:
        name = "balanced"
    return {
        "active": name,
        "icon": PROFILE_ICONS.get(name, "󰾅"),
        "profiles": [dict(item) for item in PROFILES],
    }


class SystemStatusWatcher:
    """Push NetworkManager and power-profile changes from the system bus."""

    def __init__(self, callback, debounce: float = 0.12):
        self.callback = callback
        self.debounce = debounce
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._bus = None
        self._message_cls = None
        self._message_type = None
        self._wifi_timer = None
        self._wifi_building = False
        self._wifi_dirty = False
        self._profile_timer = None
        self._profile_building = False
        self._profile_dirty = False
        self.active = False

    def start(self) -> None:
        if self._thread is not None:
            return
        try:
            import dbus_next  # noqa: F401
        except Exception:  # noqa: BLE001 - status polling fallback remains
            return
        self._thread = threading.Thread(
            target=self._thread_main, name="peelbar-status-events", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        loop = self._loop
        event = self._stop_event
        if loop is not None and event is not None:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=0.8)

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._async_main())
        except Exception as exc:  # noqa: BLE001 - fallback polling remains
            if not self._stop.is_set():
                print(f"peel-bar: status watcher stopped: {exc}", flush=True)

    async def _call(
        self,
        *,
        destination: str,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        body=None,
    ):
        if self._bus is None or self._message_cls is None:
            return None
        message = self._message_cls(
            destination=destination,
            path=path,
            interface=interface,
            member=member,
            signature=signature,
            body=body if body is not None else [],
        )
        try:
            reply = await asyncio.wait_for(self._bus.call(message), 1.5)
        except Exception:
            return None
        if (
            reply is not None
            and self._message_type is not None
            and reply.message_type == self._message_type.METHOD_RETURN
        ):
            return reply.body
        return None

    async def _get_property(self, path: str, interface: str, prop: str):
        body = await self._call(
            destination=NM_SERVICE,
            path=path,
            interface="org.freedesktop.DBus.Properties",
            member="Get",
            signature="ss",
            body=[interface, prop],
        )
        if not body:
            return None
        return unwrap(body[0])

    async def _get_all(self, path: str, interface: str) -> dict:
        body = await self._call(
            destination=NM_SERVICE,
            path=path,
            interface="org.freedesktop.DBus.Properties",
            member="GetAll",
            signature="s",
            body=[interface],
        )
        if not body:
            return {}
        value = unwrap(body[0])
        return value if isinstance(value, dict) else {}

    async def _get_profile_property(self, prop: str):
        for path in PP_PATHS:
            for interface in PP_IFACES:
                body = await self._call(
                    destination=PP_SERVICE,
                    path=path,
                    interface="org.freedesktop.DBus.Properties",
                    member="Get",
                    signature="ss",
                    body=[interface, prop],
                )
                if body:
                    value = unwrap(body[0])
                    if value is not None:
                        return value
        return None

    @staticmethod
    def _ip_from_addresses(addresses) -> str:
        addresses = unwrap(addresses)
        if not isinstance(addresses, list) or not addresses:
            return ""
        entry = addresses[0]
        if isinstance(entry, (list, tuple)) and entry:
            try:
                return socket.inet_ntoa(struct.pack("<I", int(entry[0])))
            except (OSError, TypeError, ValueError, struct.error):
                return ""
        return ""

    async def _build_wifi_state(self) -> dict | None:
        enabled = await self._get_property(NM_PATH, NM_SERVICE, "WirelessEnabled")
        if enabled is None:
            return None
        if not enabled:
            return build_wifi_state(False, "/", {})

        devices_body = await self._call(
            destination=NM_SERVICE,
            path=NM_PATH,
            interface=NM_SERVICE,
            member="GetDevices",
        )
        devices = unwrap(devices_body[0]) if devices_body else []
        if not isinstance(devices, list):
            devices = []
        device_types = await asyncio.gather(
            *(
                self._get_property(str(path), NM_DEVICE_IFACE, "DeviceType")
                for path in devices
            ),
            return_exceptions=True,
        )
        wifi_path = next(
            (
                str(path)
                for path, device_type in zip(devices, device_types)
                if device_type == NM_DEVICE_TYPE_WIFI
            ),
            None,
        )
        if wifi_path is None:
            state = build_wifi_state(True, "/", {})
            state["icon"] = wifi_icon(0, False)
            return state

        active_path = await self._get_property(
            wifi_path, NM_WIRELESS_IFACE, "ActiveAccessPoint"
        )
        active_path = str(active_path or "/")
        ap_body = await self._call(
            destination=NM_SERVICE,
            path=wifi_path,
            interface=NM_WIRELESS_IFACE,
            member="GetAllAccessPoints",
        )
        ap_paths = unwrap(ap_body[0]) if ap_body else []
        if not isinstance(ap_paths, list):
            ap_paths = []
        ap_paths = [str(path) for path in ap_paths if str(path) != "/"][:64]
        props_list = await asyncio.gather(
            *(self._get_all(path, NM_AP_IFACE) for path in ap_paths),
            return_exceptions=True,
        )
        access_points = {
            path: props
            for path, props in zip(ap_paths, props_list)
            if isinstance(props, dict) and props
        }

        ip = ""
        if active_path != "/":
            ip4_path = await self._get_property(
                wifi_path, NM_DEVICE_IFACE, "Ip4Config"
            )
            if ip4_path and str(ip4_path) != "/":
                data = await self._get_property(
                    str(ip4_path), NM_IP4_IFACE, "AddressData"
                )
                if isinstance(data, list) and data and isinstance(data[0], dict):
                    ip = str(data[0].get("address") or "")
                if not ip:
                    ip = self._ip_from_addresses(
                        await self._get_property(
                            str(ip4_path), NM_IP4_IFACE, "Addresses"
                        )
                    )
        return build_wifi_state(True, active_path, access_points, ip)

    async def _build_profile_state(self) -> dict:
        active = await self._get_profile_property("ActiveProfile")
        if active is None:
            return build_profile_state("balanced")
        return build_profile_state(str(active))

    async def _async_main(self) -> None:
        from dbus_next.aio import MessageBus
        from dbus_next.constants import BusType
        from dbus_next.message import Message, MessageType

        self._message_cls = Message
        self._message_type = MessageType
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        if self._stop.is_set():
            return
        try:
            bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        except Exception as exc:  # noqa: BLE001 - fallback polling remains
            print(f"peel-bar: status D-Bus unavailable: {exc}", flush=True)
            return
        self._bus = bus
        rules = [
            "type='signal',sender='org.freedesktop.NetworkManager'",
        ]
        for path in PP_PATHS:
            rules.append(
                "type='signal',interface='org.freedesktop.DBus.Properties',"
                f"member='PropertiesChanged',path='{path}'"
            )
        for rule in rules:
            try:
                await self._call(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="AddMatch",
                    signature="s",
                    body=[rule],
                )
            except Exception:  # noqa: BLE001 - best effort
                pass
        bus.add_message_handler(self._on_message)
        self.active = True
        try:
            self._emit_now("wifi")
            self._emit_now("profile")
            await self._stop_event.wait()
        finally:
            for timer in (self._wifi_timer, self._profile_timer):
                if timer is not None:
                    timer.cancel()
            self._wifi_timer = None
            self._profile_timer = None
            self.active = False
            try:
                bus.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self._bus = None

    def _emit_now(self, kind: str) -> None:
        if kind == "wifi":
            self._wifi_building = True
            task = self._loop.create_task(self._run_wifi_emit())
        else:
            self._profile_building = True
            task = self._loop.create_task(self._run_profile_emit())
        # Keep a reference so the task is not garbage collected mid-flight.
        setattr(self, f"_{kind}_task", task)

    def _on_message(self, message) -> bool:
        try:
            if message.message_type.name != "SIGNAL":
                return False
            path = str(message.path or "")
            interface = str(message.interface or "")
            member = str(message.member or "")
            loop = self._loop
            if loop is None:
                return False
            if path.startswith("/org/freedesktop/NetworkManager"):
                loop.call_soon_threadsafe(self._schedule_wifi)
            elif (
                path in PP_PATHS
                and interface == "org.freedesktop.DBus.Properties"
                and member == "PropertiesChanged"
            ):
                body = message.body or []
                changed_iface = str(unwrap(body[0])) if body else ""
                changed = unwrap(body[1]) if len(body) > 1 else {}
                if changed_iface in PP_IFACES and (
                    not isinstance(changed, dict)
                    or "ActiveProfile" in changed
                ):
                    loop.call_soon_threadsafe(self._schedule_profile)
        except Exception:  # noqa: BLE001 - never break the bus loop
            pass
        return False

    def _schedule_wifi(self) -> None:
        loop = self._loop
        if loop is None or self._stop.is_set():
            return
        if self._wifi_building:
            self._wifi_dirty = True
            return
        if self._wifi_timer is not None:
            return
        self._wifi_timer = loop.call_later(self.debounce, self._start_wifi_emit)

    def _schedule_profile(self) -> None:
        loop = self._loop
        if loop is None or self._stop.is_set():
            return
        if self._profile_building:
            self._profile_dirty = True
            return
        if self._profile_timer is not None:
            return
        self._profile_timer = loop.call_later(
            self.debounce, self._start_profile_emit
        )

    def _start_wifi_emit(self) -> None:
        self._wifi_timer = None
        if self._stop.is_set() or self._loop is None:
            return
        self._wifi_building = True
        task = self._loop.create_task(self._run_wifi_emit())
        self._wifi_task = task

    def _start_profile_emit(self) -> None:
        self._profile_timer = None
        if self._stop.is_set() or self._loop is None:
            return
        self._profile_building = True
        task = self._loop.create_task(self._run_profile_emit())
        self._profile_task = task

    async def _run_wifi_emit(self) -> None:
        try:
            state = await self._build_wifi_state()
            if state is not None and not self._stop.is_set():
                self.callback("wifi", state)
        except Exception as exc:  # noqa: BLE001 - keep watcher alive
            if not self._stop.is_set():
                print(f"peel-bar: Wi-Fi watcher refresh failed: {exc}", flush=True)
        finally:
            self._wifi_building = False
            if self._wifi_dirty and not self._stop.is_set():
                self._wifi_dirty = False
                self._schedule_wifi()

    async def _run_profile_emit(self) -> None:
        try:
            state = await self._build_profile_state()
            if not self._stop.is_set():
                self.callback("profile", state)
        except Exception as exc:  # noqa: BLE001 - keep watcher alive
            if not self._stop.is_set():
                print(
                    f"peel-bar: power-profile watcher refresh failed: {exc}",
                    flush=True,
                )
        finally:
            self._profile_building = False
            if self._profile_dirty and not self._stop.is_set():
                self._profile_dirty = False
                self._schedule_profile()


__all__ = [
    "SystemStatusWatcher",
    "access_point_network",
    "build_profile_state",
    "build_wifi_state",
    "decode_ssid",
    "unwrap",
]

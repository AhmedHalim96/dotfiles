"""Transient system HUDs: keyboard layout, volume/mute, Bluetooth, brightness
and power/battery events.

The pure :class:`HudTracker` suppresses the initial state and only emits a HUD
when a meaningful property changes.  The watchers are background event
sources (``pactl subscribe``, BlueZ/UPower D-Bus signals and a sysfs backlight
poller) with debouncing; the status poller also feeds the same tracker as a
fallback, so duplicate events collapse into a single HUD update.
"""

from __future__ import annotations

import asyncio
import os
import re
import select
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import data

AUDIO_DEBOUNCE = 0.14
BLUETOOTH_DEBOUNCE = 0.35
BLUETOOTH_BATTERY_STEP = 5
POWER_DEBOUNCE = 0.25
BRIGHTNESS_POLL = 0.12
BRIGHTNESS_DEBOUNCE = 0.08

_BLUETOOTH_IGNORED_TITLES = {"", "connected", "disconnected", "disabled", "unknown"}


def _battery_percent(value: str) -> int | None:
    match = re.search(r"\d+", str(value or ""))
    return int(match.group(0)) if match else None


def keyboard_hud(full_layout: str) -> dict:
    full = " ".join(str(full_layout or "English (US)").split()) or "English (US)"
    return {
        "kind": "keyboard",
        "icon": "󰌌",
        "title": full,
        "subtitle": f"Keyboard Layout · {data.short_layout(full)}",
    }


def audio_hud(state: dict) -> dict:
    audio = state if isinstance(state, dict) else {}
    volume = max(0, min(150, int(audio.get("volume") or 0)))
    muted = bool(audio.get("is_muted"))
    icon = str(audio.get("icon") or ("󰝟" if muted else "󰕿"))
    sink = str(audio.get("active_sink") or "").strip()
    subtitle = sink if sink and sink.lower() != "unknown" else "Volume"
    return {
        "kind": "volume",
        "icon": icon,
        "title": "Muted" if muted else f"{volume}%",
        "subtitle": subtitle,
        "progress": max(0.0, min(1.0, volume / 100.0)),
        "muted": muted,
    }


def bluetooth_hud(state: dict) -> dict:
    bt = state if isinstance(state, dict) else {}
    enabled = bool(bt.get("enabled"))
    connected = bool(bt.get("connected"))
    name = str(bt.get("connected_name") or "").strip()
    battery = str(bt.get("connected_battery") or "").strip()
    icon = str(bt.get("icon") or ("󰂱" if connected else "󰂯"))
    if connected:
        title = name if name.casefold() not in _BLUETOOTH_IGNORED_TITLES else "Bluetooth"
        subtitle = f"Connected · {battery}" if battery else "Connected"
    else:
        title = "Bluetooth"
        subtitle = "On" if enabled else "Off"
    return {
        "kind": "bluetooth",
        "icon": icon,
        "title": title,
        "subtitle": subtitle,
    }


def brightness_hud(state: dict) -> dict:
    brightness = state if isinstance(state, dict) else {}
    pct = max(0, min(100, int(brightness.get("pct") or 0)))
    return {
        "kind": "brightness",
        "icon": str(brightness.get("icon") or "󰃠"),
        "title": f"{pct}%",
        "subtitle": "Brightness",
        "progress": pct / 100.0,
    }


def _power_alert(state_name: str) -> int:
    if state_name == "critical":
        return 2
    if state_name == "low":
        return 1
    return 0


def power_hud(state: dict) -> dict:
    battery = state if isinstance(state, dict) else {}
    capacity = max(0, min(100, int(battery.get("capacity") or 0)))
    state_name = str(battery.get("state") or "unknown")
    connected = bool(battery.get("connected"))
    icon = str(battery.get("icon") or "󰂑")
    alert = _power_alert(state_name)
    if alert == 2:
        title = "Critical battery"
        subtitle = f"{capacity}% remaining"
        tone = "critical"
    elif alert == 1:
        title = "Low battery"
        subtitle = f"{capacity}% remaining"
        tone = "low"
    elif connected:
        if state_name == "charging":
            title = "Charging"
            subtitle = f"{capacity}%"
            tone = "charging"
        elif state_name == "full":
            title = "Fully charged"
            subtitle = f"{capacity}%"
            tone = "connected"
        else:
            title = "Power connected"
            subtitle = f"{capacity}%"
            tone = "connected"
    else:
        title = "On battery"
        subtitle = f"{capacity}% remaining"
        tone = "battery"
    return {
        "kind": "power",
        "icon": icon,
        "title": title,
        "subtitle": subtitle,
        "progress": capacity / 100.0,
        "tone": tone,
    }


def backlight_signature(root: Path | str | None = None) -> tuple:
    """Return a cheap snapshot of backlight sysfs values for change polling."""
    base = Path(root) if root is not None else Path("/sys/class/backlight")
    values: list[tuple[str, int, int]] = []
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return ()
    for entry in entries:
        try:
            brightness = int((entry / "brightness").read_text().strip())
            maximum = int((entry / "max_brightness").read_text().strip())
        except (OSError, ValueError):
            continue
        if maximum > 0:
            values.append((entry.name, brightness, maximum))
    return tuple(values)


class HudTracker:
    """Change detector shared by the event watchers and status poller."""

    def __init__(self) -> None:
        self._keyboard: str | None = None
        self._audio: tuple | None = None
        self._bluetooth: tuple | None = None
        self._bluetooth_battery: int | None = None
        self._bluetooth_seen = False
        self._brightness: tuple | None = None
        self._power: tuple | None = None

    def keyboard(self, full_layout: str) -> dict | None:
        full = " ".join(str(full_layout or "").split()) or "English (US)"
        if full == self._keyboard:
            return None
        first = self._keyboard is None
        self._keyboard = full
        return None if first else keyboard_hud(full)

    def audio(self, state: dict) -> dict | None:
        audio = state if isinstance(state, dict) else {}
        signature = (
            int(audio.get("volume") or 0),
            bool(audio.get("is_muted")),
            str(audio.get("active_sink") or ""),
        )
        if signature == self._audio:
            return None
        first = self._audio is None
        self._audio = signature
        return None if first else audio_hud(audio)

    def bluetooth(self, state: dict) -> dict | None:
        bt = state if isinstance(state, dict) else {}
        enabled = bool(bt.get("enabled"))
        connected = bool(bt.get("connected"))
        name = str(bt.get("connected_name") or "") if connected else ""
        battery = str(bt.get("connected_battery") or "") if connected else ""
        battery_pct = _battery_percent(battery)
        signature = (enabled, connected, name)
        if signature != self._bluetooth:
            first = not self._bluetooth_seen
            self._bluetooth = signature
            self._bluetooth_battery = battery_pct
            self._bluetooth_seen = True
            return None if first else bluetooth_hud(bt)
        # Battery-only updates are coalesced: report the first reading and
        # then only when the percentage moves by at least the configured step.
        if battery_pct is None:
            return None
        if battery_pct == self._bluetooth_battery:
            return None
        if (
            self._bluetooth_battery is not None
            and abs(battery_pct - self._bluetooth_battery)
            < BLUETOOTH_BATTERY_STEP
        ):
            return None
        self._bluetooth_battery = battery_pct
        return bluetooth_hud(bt)

    def brightness(self, state: dict) -> dict | None:
        brightness = state if isinstance(state, dict) else {}
        pct = max(0, min(100, int(brightness.get("pct") or 0)))
        signature = (pct,)
        if signature == self._brightness:
            return None
        first = self._brightness is None
        self._brightness = signature
        return None if first else brightness_hud(brightness)

    def power(self, state: dict) -> dict | None:
        battery = state if isinstance(state, dict) else {}
        enabled = bool(battery.get("connected"))
        state_name = str(battery.get("state") or "unknown")
        charge_state = (
            state_name if enabled and state_name in {"charging", "full"} else ""
        )
        signature = (enabled, charge_state, _power_alert(state_name))
        if signature == self._power:
            return None
        first = self._power is None
        self._power = signature
        return None if first else power_hud(battery)


class AudioWatcher:
    """Follow PulseAudio/PipeWire events via ``pactl subscribe``."""

    def __init__(self, callback, debounce: float = AUDIO_DEBOUNCE):
        self.callback = callback
        self.debounce = debounce
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name="peelbar-hud-audio", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=0.5)

    def _emit(self) -> None:
        if self._stop.is_set():
            return
        try:
            from .status.audio import read_audio

            self.callback(read_audio())
        except Exception as exc:  # noqa: BLE001 - keep watcher alive
            print(f"peel-bar: audio HUD refresh failed: {exc}", flush=True)

    def _run(self) -> None:
        if shutil.which("pactl") is None:
            return
        while not self._stop.is_set():
            proc = None
            try:
                proc = subprocess.Popen(
                    ["pactl", "subscribe"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    bufsize=0,
                )
            except OSError:
                self._stop.wait(2.0)
                continue
            with self._lock:
                self._proc = proc
            assert proc.stdout is not None
            fd = proc.stdout.fileno()
            buffer = b""
            dirty = False
            deadline = 0.0
            try:
                while not self._stop.is_set():
                    timeout = 0.2
                    if dirty:
                        timeout = max(0.0, min(0.2, deadline - time.monotonic()))
                    ready, _, _ = select.select([fd], [], [], timeout)
                    if ready:
                        try:
                            chunk = os.read(fd, 4096)
                        except OSError:
                            chunk = b""
                        if not chunk:
                            break
                        buffer += chunk
                        while b"\n" in buffer:
                            line, buffer = buffer.split(b"\n", 1)
                            text = line.decode("utf-8", "replace")
                            if "Event" in text and any(
                                token in text
                                for token in ("sink", "server", "card", "input")
                            ):
                                dirty = True
                                deadline = time.monotonic() + self.debounce
                    now = time.monotonic()
                    if dirty and now >= deadline and not ready:
                        dirty = False
                        self._emit()
                    if proc.poll() is not None and not ready and not dirty:
                        break
                if dirty and not self._stop.is_set():
                    self._emit()
            except Exception as exc:  # noqa: BLE001 - retry subscription
                if not self._stop.is_set():
                    print(f"peel-bar: audio watcher stopped: {exc}", flush=True)
            finally:
                with self._lock:
                    if self._proc is proc:
                        self._proc = None
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=0.5)
                    except Exception:
                        try:
                            proc.kill()
                        except OSError:
                            pass
            if not self._stop.is_set():
                self._stop.wait(1.5)


class BluetoothWatcher:
    """Listen for BlueZ device/adapter changes on the system D-Bus."""

    def __init__(self, callback, debounce: float = BLUETOOTH_DEBOUNCE):
        self.callback = callback
        self.debounce = debounce
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._bus = None
        self._timer = None
        self.active = False

    def start(self) -> None:
        if self._thread is not None:
            return
        try:
            import dbus_next  # noqa: F401
        except Exception:  # noqa: BLE001 - status polling fallback remains
            return
        self._thread = threading.Thread(
            target=self._thread_main, name="peelbar-hud-bluetooth", daemon=True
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
        except Exception as exc:  # noqa: BLE001 - polling fallback remains
            if not self._stop.is_set():
                print(f"peel-bar: Bluetooth watcher stopped: {exc}", flush=True)

    async def _call(self, Message, MessageType, **kwargs):
        if self._bus is None:
            return None
        reply = await self._bus.call(Message(**kwargs))
        if reply is not None and reply.message_type == MessageType.METHOD_RETURN:
            return reply.body
        return None

    async def _async_main(self) -> None:
        from dbus_next.aio import MessageBus
        from dbus_next.constants import BusType
        from dbus_next.message import Message, MessageType

        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        if self._stop.is_set():
            return
        try:
            bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        except Exception as exc:  # noqa: BLE001 - no system bus
            print(f"peel-bar: Bluetooth D-Bus unavailable: {exc}", flush=True)
            return
        self._bus = bus
        self.active = True
        for rule in (
            "type='signal',sender='org.bluez',"
            "interface='org.freedesktop.DBus.Properties',"
            "member='PropertiesChanged',arg0='org.bluez.Device1'",
            "type='signal',sender='org.bluez',"
            "interface='org.freedesktop.DBus.Properties',"
            "member='PropertiesChanged',arg0='org.bluez.Adapter1'",
            "type='signal',sender='org.bluez',"
            "interface='org.freedesktop.DBus.Properties',"
            "member='PropertiesChanged',arg0='org.bluez.Battery1'",
            "type='signal',sender='org.bluez',"
            "interface='org.freedesktop.DBus.ObjectManager',"
            "member='InterfacesAdded'",
            "type='signal',sender='org.bluez',"
            "interface='org.freedesktop.DBus.ObjectManager',"
            "member='InterfacesRemoved'",
        ):
            try:
                await self._call(
                    Message,
                    MessageType,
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
        try:
            await self._stop_event.wait()
        finally:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self.active = False
            try:
                bus.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self._bus = None

    def _on_message(self, message) -> bool:
        try:
            if not message.message_type.name == "SIGNAL":
                return False
            if not str(message.path or "").startswith("/org/bluez"):
                return False
            member = str(message.member or "")
            interface = str(message.interface or "")
            if interface == "org.freedesktop.DBus.Properties":
                if member != "PropertiesChanged":
                    return False
                body = message.body or []
                changed_iface = str(body[0]) if body else ""
                if changed_iface not in (
                    "org.bluez.Device1",
                    "org.bluez.Adapter1",
                    "org.bluez.Battery1",
                ):
                    return False
            elif interface != "org.freedesktop.DBus.ObjectManager":
                return False
            loop = self._loop
            if loop is None:
                return False
            loop.call_soon_threadsafe(self._schedule_emit)
        except Exception:  # noqa: BLE001 - never break the bus loop
            pass
        return False

    def _schedule_emit(self) -> None:
        loop = self._loop
        if loop is None or self._stop.is_set():
            return
        if self._timer is not None:
            self._timer.cancel()
        self._timer = loop.call_later(self.debounce, self._emit)

    def _emit(self) -> None:
        self._timer = None
        if self._stop.is_set():
            return

        async def run() -> None:
            try:
                from .status.bluetooth import read_bluetooth

                state = await asyncio.to_thread(read_bluetooth, True)
                if not self._stop.is_set():
                    self.callback(state)
            except Exception as exc:  # noqa: BLE001 - keep watcher alive
                print(f"peel-bar: Bluetooth HUD refresh failed: {exc}", flush=True)

        self._loop.create_task(run())


class BrightnessWatcher:
    """Poll sysfs backlight files and emit after brightness settles."""

    def __init__(
        self,
        callback,
        *,
        debounce: float = BRIGHTNESS_DEBOUNCE,
        interval: float = BRIGHTNESS_POLL,
        root: Path | str | None = None,
    ):
        self.callback = callback
        self.debounce = debounce
        self.interval = interval
        self.root = root
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: tuple = ()

    def start(self) -> None:
        if self._thread is not None:
            return
        # Snapshot synchronously so a change between start() and the first
        # poll cannot be mistaken for the initial baseline.
        self._last = backlight_signature(self.root)
        self._thread = threading.Thread(
            target=self._run, name="peelbar-hud-brightness", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)

    def _emit(self) -> None:
        if self._stop.is_set():
            return
        try:
            from .status.audio import read_brightness

            self.callback(read_brightness(self.root))
        except Exception as exc:  # noqa: BLE001 - keep watcher alive
            print(f"peel-bar: brightness HUD refresh failed: {exc}", flush=True)

    def _run(self) -> None:
        last = self._last
        dirty = False
        deadline = 0.0
        while not self._stop.is_set():
            current = backlight_signature(self.root)
            now = time.monotonic()
            if current != last:
                last = current
                self._last = current
                dirty = True
                deadline = now + self.debounce
            if dirty and now >= deadline:
                dirty = False
                if current:
                    self._emit()
            self._stop.wait(self.interval)


class PowerWatcher:
    """Listen for UPower AC/battery changes on the system D-Bus."""

    def __init__(self, callback, debounce: float = POWER_DEBOUNCE):
        self.callback = callback
        self.debounce = debounce
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._bus = None
        self._timer = None
        self.active = False

    def start(self) -> None:
        if self._thread is not None:
            return
        try:
            import dbus_next  # noqa: F401
        except Exception:  # noqa: BLE001 - status polling fallback remains
            return
        self._thread = threading.Thread(
            target=self._thread_main, name="peelbar-hud-power", daemon=True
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
        except Exception as exc:  # noqa: BLE001 - polling fallback remains
            if not self._stop.is_set():
                print(f"peel-bar: power watcher stopped: {exc}", flush=True)

    async def _call(self, Message, MessageType, **kwargs):
        if self._bus is None:
            return None
        reply = await self._bus.call(Message(**kwargs))
        if reply is not None and reply.message_type == MessageType.METHOD_RETURN:
            return reply.body
        return None

    async def _async_main(self) -> None:
        from dbus_next.aio import MessageBus
        from dbus_next.constants import BusType
        from dbus_next.message import Message, MessageType

        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        if self._stop.is_set():
            return
        try:
            bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        except Exception as exc:  # noqa: BLE001 - no system bus
            print(f"peel-bar: power D-Bus unavailable: {exc}", flush=True)
            return
        self._bus = bus
        self.active = True
        for rule in (
            "type='signal',sender='org.freedesktop.UPower',"
            "interface='org.freedesktop.DBus.Properties',"
            "member='PropertiesChanged',arg0='org.freedesktop.UPower.Device'",
            "type='signal',sender='org.freedesktop.UPower',"
            "interface='org.freedesktop.DBus.Properties',"
            "member='PropertiesChanged',arg0='org.freedesktop.UPower'",
            "type='signal',sender='org.freedesktop.UPower',"
            "interface='org.freedesktop.UPower',member='DeviceAdded'",
            "type='signal',sender='org.freedesktop.UPower',"
            "interface='org.freedesktop.UPower',member='DeviceRemoved'",
        ):
            try:
                await self._call(
                    Message,
                    MessageType,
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
        try:
            await self._stop_event.wait()
        finally:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self.active = False
            try:
                bus.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self._bus = None

    def _on_message(self, message) -> bool:
        try:
            if not message.message_type.name == "SIGNAL":
                return False
            if not str(message.path or "").startswith("/org/freedesktop/UPower"):
                return False
            member = str(message.member or "")
            interface = str(message.interface or "")
            if interface == "org.freedesktop.DBus.Properties":
                if member != "PropertiesChanged":
                    return False
                body = message.body or []
                changed_iface = str(body[0]) if body else ""
                if changed_iface not in (
                    "org.freedesktop.UPower.Device",
                    "org.freedesktop.UPower",
                ):
                    return False
            elif interface != "org.freedesktop.UPower" or member not in (
                "DeviceAdded",
                "DeviceRemoved",
            ):
                return False
            loop = self._loop
            if loop is None:
                return False
            loop.call_soon_threadsafe(self._schedule_emit)
        except Exception:  # noqa: BLE001 - never break the bus loop
            pass
        return False

    def _schedule_emit(self) -> None:
        loop = self._loop
        if loop is None or self._stop.is_set():
            return
        if self._timer is not None:
            self._timer.cancel()
        self._timer = loop.call_later(self.debounce, self._emit)

    def _emit(self) -> None:
        self._timer = None
        if self._stop.is_set():
            return

        async def run() -> None:
            try:
                from .status.battery import read_battery

                state = await asyncio.to_thread(read_battery)
                if not self._stop.is_set():
                    self.callback(state)
            except Exception as exc:  # noqa: BLE001 - keep watcher alive
                print(f"peel-bar: power HUD refresh failed: {exc}", flush=True)

        self._loop.create_task(run())


__all__ = [
    "AudioWatcher",
    "BluetoothWatcher",
    "BrightnessWatcher",
    "HudTracker",
    "PowerWatcher",
    "audio_hud",
    "backlight_signature",
    "bluetooth_hud",
    "brightness_hud",
    "keyboard_hud",
    "power_hud",
]

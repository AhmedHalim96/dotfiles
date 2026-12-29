#!/usr/bin/env python3
"""Standalone GTK notification overlay for the eww bar.

When ``bar.runtime`` is ``eww`` and ``notifications.backend`` is ``gtk`` the
GTK bar is not running, so this small service owns Peel's native toast stack,
notification drawer and system HUDs. It shares the exact same UI and generated
stylesheet as the embedded GTK bar overlay. The GTK bar keeps its embedded
overlay when ``bar.runtime == "gtk"`` so only one overlay is ever active.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))


def ensure_layer_shell_preload() -> None:
    """Re-exec once with gtk4-layer-shell preloaded when needed."""
    if "libgtk4-layer-shell" in os.environ.get("LD_PRELOAD", ""):
        return
    if os.environ.get("PEEL_BAR_NO_PRELOAD"):
        return
    for candidate in (
        Path("/usr/lib/libgtk4-layer-shell.so"),
        Path("/usr/lib64/libgtk4-layer-shell.so"),
    ):
        if candidate.is_file():
            env = os.environ.copy()
            existing = env.get("LD_PRELOAD", "").strip()
            env["LD_PRELOAD"] = (
                f"{existing}:{candidate}" if existing else str(candidate)
            )
            os.execve(
                sys.executable,
                [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]],
                env,
            )
            return


if __name__ == "__main__":
    ensure_layer_shell_preload()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell  # noqa: E402

from peelbar import data, hud, status  # noqa: E402
from peelbar.notifications.client import NotificationClient  # noqa: E402
from peelbar.notifications.ui import PeelNotificationsUI  # noqa: E402

APP_ID = "dev.ahmed.PeelNotifyOverlay"
DEFAULT_CONFIG = Path.home() / ".config/peel-bar/config.json"
DEFAULT_STYLE = Path.home() / ".config/peel-bar/style.css"


def load_config(path: Path) -> dict:
    data_json = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data_json, dict):
        raise ValueError("bar config must be a JSON object")
    return data_json


def monitor_connector(monitor) -> str:
    getter = getattr(monitor, "get_connector", None)
    if getter is None:
        return ""
    try:
        return getter() or ""
    except Exception:  # noqa: BLE001 - connector is optional across GDK versions
        return ""


class NotifyOverlayApplication(Gtk.Application):
    def __init__(self, config: dict):
        super().__init__(
            application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE
        )
        self.config = config
        self.monitor_windows: dict[str, object] = {}
        self.monitor_gdk: dict[str, object] = {}
        self.focused_monitor: str | None = None
        self.popups = None
        self._closing = False
        self._started = False
        self._last_notification_active: set[int] = set()
        self.keyboard_stream: data.MangoStream | None = None
        self.hud_tracker = hud.HudTracker()
        self.notification_client = NotificationClient(
            self._notification_callback,
            on_drawer=self._notification_drawer_request,
        )
        self.notifications_ui = PeelNotificationsUI(
            self, self.notification_client
        )
        self.audio_watcher = hud.AudioWatcher(self._audio_hud_event)
        self.bluetooth_watcher = hud.BluetoothWatcher(
            self._bluetooth_hud_event
        )
        self.brightness_watcher = hud.BrightnessWatcher(
            self._brightness_hud_event
        )
        self.power_watcher = hud.PowerWatcher(self._power_hud_event)

    # ------------------------------------------------------------------
    # Application lifecycle
    # ------------------------------------------------------------------

    def do_activate(self) -> None:  # noqa: N802 - GObject vfunc
        if self._started:
            return
        self._started = True
        # Keep the application alive even while no toast/drawer/HUD window is
        # visible; Gtk.Application otherwise quits when the last window goes.
        self.hold()

        display = Gdk.Display.get_default()
        if display is None:
            print("peel-notify-ui: no Wayland display", file=sys.stderr)
            self.quit()
            return
        if not Gtk4LayerShell.is_supported():
            print("peel-notify-ui: layer shell is not supported", file=sys.stderr)
            self.quit()
            return

        style_path = Path(os.environ.get("PEEL_BAR_STYLE", DEFAULT_STYLE))
        provider = Gtk.CssProvider()
        try:
            css = style_path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"peel-notify-ui: cannot read style: {exc}", file=sys.stderr)
            self.quit()
            return
        provider.load_from_data(css.encode("utf-8"), -1)
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self._discover_monitors(display)
        self._prime_huds()
        self._start_watchers()
        self.notification_client.start()

    def _discover_monitors(self, display) -> None:
        configured = list(self.config.get("monitors") or [])
        by_name = {
            str(item.get("name") or ""): item
            for item in configured
            if str(item.get("name") or "")
        }
        monitors = []
        model = display.get_monitors()
        for index in range(model.get_n_items()):
            monitors.append(model.get_item(index))
        if not monitors:
            monitors = [None]
        for index, gdk_monitor in enumerate(monitors):
            connector = monitor_connector(gdk_monitor) if gdk_monitor else ""
            monitor_cfg = by_name.get(connector)
            if monitor_cfg is None and index < len(configured):
                monitor_cfg = configured[index]
            monitor_cfg = monitor_cfg or {}
            name = str(
                monitor_cfg.get("name") or connector or f"Monitor {index}"
            )
            if name in self.monitor_windows:
                continue
            self.monitor_windows[name] = None
            if gdk_monitor is not None:
                self.monitor_gdk[name] = gdk_monitor
        if not self.monitor_windows:
            self.monitor_windows["Monitor 0"] = None
        self.focused_monitor = next(iter(self.monitor_windows), None)
        self._update_focused_monitor()

    def _update_focused_monitor(self) -> None:
        if not self.monitor_windows:
            return
        if self.focused_monitor not in self.monitor_windows:
            self.focused_monitor = next(iter(self.monitor_windows), None)
        if shutil.which("mmsg") is None:
            return
        try:
            result = subprocess.run(
                ["mmsg", "get", "cursorpos"],
                capture_output=True,
                text=True,
                timeout=0.4,
            )
            payload = json.loads(result.stdout or "{}")
            monitor = str(payload.get("monitor") or "")
            if monitor in self.monitor_windows:
                self.focused_monitor = monitor
        except Exception:  # noqa: BLE001 - keep the last known monitor
            pass

    def _prime_huds(self) -> None:
        """Seed the HUD tracker so startup state does not flash HUDs."""
        try:
            readers = (
                (self.hud_tracker.audio, status.read_audio),
                (self.hud_tracker.brightness, status.read_brightness),
                (self.hud_tracker.power, status.read_battery),
                (self.hud_tracker.bluetooth, status.read_bluetooth),
            )
            for tracker, reader in readers:
                try:
                    tracker(reader())
                except Exception:  # noqa: BLE001 - individual probe failed
                    pass
        except Exception:  # noqa: BLE001 - HUDs stay optional
            pass

    def _start_watchers(self) -> None:
        def keyboard_callback(payload) -> None:
            GLib.idle_add(self._keyboard_hud_event, payload)

        self.keyboard_stream = data.MangoStream(
            "keyboardlayout", keyboard_callback
        )
        self.keyboard_stream.start()
        self.audio_watcher.start()
        self.bluetooth_watcher.start()
        self.brightness_watcher.start()
        self.power_watcher.start()

    def shutdown_watchers(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.notification_client.stop()
        if self.keyboard_stream is not None:
            self.keyboard_stream.stop()
            self.keyboard_stream = None
        self.audio_watcher.stop()
        self.bluetooth_watcher.stop()
        self.brightness_watcher.stop()
        self.power_watcher.stop()
        try:
            self.notifications_ui.close()
        except Exception:  # noqa: BLE001 - teardown must not raise
            pass

    # ------------------------------------------------------------------
    # Notification and HUD events
    # ------------------------------------------------------------------

    def _notification_callback(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        active = {
            int(cid)
            for cid in (state.get("active_ids") or [])
            if isinstance(cid, int) or str(cid).isdigit()
        }

        def apply() -> bool:
            if self._closing:
                return False
            if active - self._last_notification_active:
                self._update_focused_monitor()
            self._last_notification_active = active
            self.notifications_ui.apply_state(state)
            return False

        GLib.idle_add(apply)

    def _notification_drawer_request(self, action: str) -> None:
        def apply() -> bool:
            if self._closing:
                return False
            if action == "open":
                self._update_focused_monitor()
                self.notifications_ui.open_drawer(self.focused_monitor)
            elif action == "close":
                self.notifications_ui.close_drawer()
            elif self.notifications_ui.drawer_open:
                self.notifications_ui.close_drawer()
            else:
                self._update_focused_monitor()
                self.notifications_ui.open_drawer(self.focused_monitor)
            return False

        GLib.idle_add(apply)

    def _audio_hud_event(self, state: dict) -> None:
        GLib.idle_add(self._hud_event, "audio", state)

    def _brightness_hud_event(self, state: dict) -> None:
        GLib.idle_add(self._hud_event, "brightness", state)

    def _power_hud_event(self, state: dict) -> None:
        GLib.idle_add(self._hud_event, "power", state)

    def _bluetooth_hud_event(self, state: dict) -> None:
        GLib.idle_add(self._hud_event, "bluetooth", state)

    def _keyboard_hud_event(self, payload) -> bool:
        if self._closing:
            return False
        state = data.build_keyboard_state(payload)
        self._show_hud(self.hud_tracker.keyboard(state["full"]))
        return False

    def _hud_event(self, kind: str, state: dict) -> bool:
        if self._closing or not isinstance(state, dict):
            return False
        if kind == "audio":
            spec = self.hud_tracker.audio(state)
        elif kind == "brightness":
            spec = self.hud_tracker.brightness(state)
        elif kind == "power":
            spec = self.hud_tracker.power(state)
        elif kind == "bluetooth":
            spec = self.hud_tracker.bluetooth(state)
        else:
            spec = None
        self._show_hud(spec)
        return False

    def _show_hud(self, spec: dict | None) -> None:
        if not spec:
            return
        self._update_focused_monitor()
        try:
            self.notifications_ui.show_hud(**spec)
        except Exception as exc:  # noqa: BLE001 - HUD failures stay transient
            print(f"peel-notify-ui: HUD failed: {exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    config_path = Path(os.environ.get("PEEL_BAR_CONFIG", DEFAULT_CONFIG))
    try:
        config = load_config(config_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"peel-notify-ui: cannot load config: {exc}", file=sys.stderr)
        return 1
    if args == ["--print-config"]:
        print(json.dumps(config, indent=2))
        return 0

    app = NotifyOverlayApplication(config)

    def on_shutdown(*_args) -> None:
        app.shutdown_watchers()

    app.connect("shutdown", on_shutdown)
    return app.run([args[0] if args else sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())

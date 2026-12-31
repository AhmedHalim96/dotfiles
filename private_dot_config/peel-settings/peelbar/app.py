#!/usr/bin/env python3
"""Experimental native GTK4 layer-shell bar for Peel.

One layer-shell surface is created per monitor. Layouts come from the same
settings.json as the eww bar, and the data probes live in peelbar.data so
they can be tested without GTK. The bar stays additive while eww remains the
default runtime.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))


def ensure_layer_shell_preload() -> None:
    """Re-exec once with gtk4-layer-shell preloaded when needed.

    ``gtk4-layer-shell`` must be loaded before libwayland-client. The systemd
    unit sets LD_PRELOAD, and this fallback keeps manual runs working too.
    """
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
from peelbar.control_center import ControlCenter  # noqa: E402
from peelbar.notifications.client import NotificationClient  # noqa: E402
from peelbar.notifications.ui import PeelNotificationsUI  # noqa: E402
from peelbar.popups import (  # noqa: E402
    PopupManager,
    build_calendar_popup,
    build_layout_popup,
)
from peelgen.notifications import notification_status_from_state  # noqa: E402
from peelbar.app_common import (  # noqa: E402
    APP_ID,
    DEFAULT_CONFIG,
    DEFAULT_READY,
    DEFAULT_STYLE,
    load_config,
    load_style,
    monitor_connector,
    run_command,
)
from peelbar.app_runtime import _PeelBarRuntimeMixin  # noqa: E402
from peelbar.app_ui import _PeelBarUIMixin  # noqa: E402

class PeelBarApplication(_PeelBarRuntimeMixin, _PeelBarUIMixin, Gtk.Application):
    def __init__(self, config: dict, ready_path: Path):
        super().__init__(
            application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE
        )
        self.config = config
        self.ready_path = ready_path
        self.windows: list[Gtk.Window] = []
        self._closing = False
        notifications = config.get("notifications") or {}
        self.notifications_backend = (
            "swaync"
            if isinstance(notifications, dict)
            and notifications.get("backend") == "swaync"
            else "gtk"
        )
        self.notifications_native = self.notifications_backend != "swaync"

        self.tags_state = {"tags": {}, "active_layout": {}}
        self.tag_containers: dict[str, Gtk.Box] = {}
        self.tag_signatures: dict[str, tuple] = {}
        self.layout_labels: list[tuple[str, Gtk.Label]] = []
        self.clock_labels: list[Gtk.Label] = []
        self.keymode_widgets: list[tuple[Gtk.Box, Gtk.Label, Gtk.Label]] = []
        self.caps_widgets: list[Gtk.Box] = []
        self.kbd_widgets: list[tuple[Gtk.Box, Gtk.Label]] = []
        self.network_widgets: list[dict] = []
        self.ram_widgets: list[tuple[Gtk.Box, Gtk.Label]] = []
        self.cpu_widgets: list[tuple[Gtk.Box, Gtk.Label]] = []
        self.weather_widgets: list[tuple[Gtk.Box, Gtk.Label, Gtk.Label]] = []
        self.timer_widgets: list[tuple[Gtk.Box, Gtk.Label]] = []
        self.weather_state = dict(data.DEFAULT_WEATHER)
        self.monitor_windows: dict[str, Gtk.Window] = {}
        self.monitor_gdk: dict[str, object] = {}

        self.streams: list[data.MangoStream] = []
        self.caps_watcher: data.CapsWatcher | None = None
        self.network_monitor = data.NetworkMonitor()
        self.cpu_monitor = data.CpuMonitor()
        self.status_monitor = status.StatusMonitor(
            self._status_callback,
            notifications_backend=self.notifications_backend,
        )
        self.popups = PopupManager(self)
        self.control_center = ControlCenter(self)
        self.focused_monitor: str | None = None
        self._last_notification_active: set[int] = set()
        self.hud_tracker = hud.HudTracker()
        self.notification_client = NotificationClient(
            self._notification_callback,
            on_drawer=self._notification_drawer_request,
        )
        self.notifications_ui = PeelNotificationsUI(self, self.notification_client)
        self.system_status_watcher = status.SystemStatusWatcher(
            self._system_status_event
        )
        self.audio_watcher = hud.AudioWatcher(self._audio_hud_event)
        self.bluetooth_watcher = hud.BluetoothWatcher(self._bluetooth_hud_event)
        self.brightness_watcher = hud.BrightnessWatcher(self._brightness_hud_event)
        self.power_watcher = hud.PowerWatcher(self._power_hud_event)
        self.timer_stream = data.TimerStream(self._timer_event)
        self._timer_signature: tuple | None = None
        self._weather_busy = False

def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    config_path = Path(os.environ.get("PEEL_BAR_CONFIG", DEFAULT_CONFIG))
    ready_path = Path(os.environ.get("PEEL_BAR_READY", DEFAULT_READY))
    if args == ["--print-config"]:
        print(json.dumps(load_config(config_path), indent=2))
        return 0
    try:
        config = load_config(config_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"peel-bar: cannot load config: {exc}", file=sys.stderr)
        return 1

    def on_shutdown(*_args) -> None:
        app.shutdown_watchers()
        try:
            ready_path.unlink()
        except OSError:
            pass

    app = PeelBarApplication(config, ready_path)
    app.connect("shutdown", on_shutdown)
    return app.run([args[0] if args else sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())

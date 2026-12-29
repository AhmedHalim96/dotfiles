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

APP_ID = "dev.ahmed.PeelBar"
DEFAULT_CONFIG = Path.home() / ".config/peel-bar/config.json"
DEFAULT_STYLE = Path.home() / ".config/peel-bar/style.css"
DEFAULT_READY = (
    Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    / "peel-bar/ready"
)


def load_config(path: Path) -> dict:
    data_json = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data_json, dict):
        raise ValueError("bar config must be a JSON object")
    return data_json


def load_style(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def monitor_connector(monitor) -> str:
    getter = getattr(monitor, "get_connector", None)
    if getter is None:
        return ""
    try:
        return getter() or ""
    except Exception:  # noqa: BLE001 - connector is optional across GDK versions
        return ""


def run_command(args: list[str]) -> None:
    try:
        subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        print(f"peel-bar: command failed ({' '.join(args)}): {exc}", file=sys.stderr)


class PeelBarApplication(Gtk.Application):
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

    # ------------------------------------------------------------------
    # Application lifecycle
    # ------------------------------------------------------------------

    def do_activate(self) -> None:  # noqa: N802 - GObject vfunc
        if self.windows:
            for window in self.windows:
                window.present()
            return
        display = Gdk.Display.get_default()
        if display is None:
            print("peel-bar: no Wayland display", file=sys.stderr)
            self.quit()
            return
        if not Gtk4LayerShell.is_supported():
            print("peel-bar: layer shell is not supported", file=sys.stderr)
            self.quit()
            return

        style_path = Path(os.environ.get("PEEL_BAR_STYLE", DEFAULT_STYLE))
        provider = Gtk.CssProvider()
        try:
            css = load_style(style_path)
        except OSError as exc:
            print(f"peel-bar: cannot read style: {exc}", file=sys.stderr)
            self.quit()
            return
        provider.load_from_data(css.encode("utf-8"), -1)
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        appearance = self.config.get("appearance") or {}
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

        built: set[str] = set()
        for index, gdk_monitor in enumerate(monitors):
            connector = monitor_connector(gdk_monitor) if gdk_monitor else ""
            monitor_cfg = by_name.get(connector)
            if monitor_cfg is None and index < len(configured):
                monitor_cfg = configured[index]
            monitor_cfg = monitor_cfg or {}
            monitor_name = str(
                monitor_cfg.get("name") or connector or f"Monitor {index}"
            )
            if monitor_name in built:
                continue
            built.add(monitor_name)
            self._build_window(
                display, gdk_monitor, monitor_name, monitor_cfg, appearance
            )
        if not self.windows:
            self._build_window(display, None, "Monitor 0", {}, appearance)

        self.focused_monitor = next(iter(self.monitor_windows), None)
        self._update_focused_monitor()
        self._start_watchers()
        self.status_monitor.start()
        self.system_status_watcher.start()
        if self.notifications_native:
            self.notification_client.start()
        self.audio_watcher.start()
        self.bluetooth_watcher.start()
        self.brightness_watcher.start()
        self.power_watcher.start()
        self.timer_stream.start()
        self._tick()
        self._update_network()
        self._update_stats()
        self._update_timer()
        GLib.timeout_add_seconds(1, self._tick)
        GLib.timeout_add_seconds(2, self._update_network)
        GLib.timeout_add_seconds(2, self._update_stats)
        self._refresh_weather()
        GLib.timeout_add_seconds(900, self._weather_timeout)
        GLib.timeout_add(250, self._write_ready)

    def shutdown_watchers(self) -> None:
        self._closing = True
        try:
            self.popups.close()
        except Exception:  # noqa: BLE001 - teardown must not raise
            pass
        self.control_center.cancel_pending()
        self.status_monitor.stop()
        self.system_status_watcher.stop()
        self.notification_client.stop()
        self.audio_watcher.stop()
        self.bluetooth_watcher.stop()
        self.brightness_watcher.stop()
        self.power_watcher.stop()
        self.timer_stream.stop()
        try:
            self.notifications_ui.close()
        except Exception:  # noqa: BLE001 - teardown must not raise
            pass
        for stream in self.streams:
            stream.stop()
        self.streams.clear()
        if self.caps_watcher is not None:
            self.caps_watcher.stop()
            self.caps_watcher = None

    def _status_callback(self, state: dict) -> None:
        def apply() -> bool:
            if not self._closing:
                self.control_center.apply_status(state)
                self._apply_status_huds(state)
            return False

        GLib.idle_add(apply)

    def _notification_callback(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        status_payload = notification_status_from_state(state)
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
            self.control_center.apply_notification_status(status_payload)
            # Keep the status snapshot in sync too, so later partial updates
            # (audio, brightness, ...) cannot revert the bar to a stale
            # notification count between fallback polls.
            self.status_monitor.apply_partial("notifications", status_payload)
            return False

        GLib.idle_add(apply)

    def _notification_drawer_request(self, action: str) -> None:
        def apply() -> bool:
            if self._closing or not self.notifications_native:
                return False
            if action == "open":
                self.open_notification_drawer()
            elif action == "close":
                self.close_notification_drawer()
            else:
                self.toggle_notification_drawer()
            return False

        GLib.idle_add(apply)

    def _apply_status_huds(self, state: dict) -> None:
        audio_state = state.get("audio")
        if isinstance(audio_state, dict):
            self._show_hud(self.hud_tracker.audio(audio_state))
        brightness_state = state.get("brightness")
        if isinstance(brightness_state, dict):
            self._show_hud(self.hud_tracker.brightness(brightness_state))
        battery_state = state.get("battery")
        if isinstance(battery_state, dict):
            self._show_hud(self.hud_tracker.power(battery_state))
        bluetooth_state = state.get("bluetooth")
        if isinstance(bluetooth_state, dict):
            self._show_hud(self.hud_tracker.bluetooth(bluetooth_state))

    def _system_status_event(self, kind: str, state: dict) -> None:
        self.status_monitor.apply_partial(kind, state)

    def _audio_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("audio", state)

    def _brightness_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("brightness", state)

    def _power_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("battery", state)

    def _bluetooth_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("bluetooth", state)

    def _show_hud(self, spec: dict | None) -> None:
        if not spec:
            return
        self._update_focused_monitor()
        try:
            self.notifications_ui.show_hud(**spec)
        except Exception as exc:  # noqa: BLE001 - HUD failures stay transient
            print(f"peel-bar: HUD failed: {exc}", file=sys.stderr)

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

    def _swaync_client(self, *args: str) -> bool:
        if shutil.which("swaync-client") is None:
            return False
        run_command(["swaync-client", *args])
        return True

    def toggle_notifications_dnd(self) -> None:
        if not self.notifications_native:
            self._swaync_client("--toggle-dnd")
            return
        if self.notification_client.connected:
            dnd = bool((self.notifications_ui.state or {}).get("dnd"))
            self.notification_client.set_dnd(not dnd)

    def clear_notifications(self) -> None:
        if not self.notifications_native:
            self._swaync_client("--close-all")
            return
        if self.notification_client.connected:
            self.notification_client.clear_all()

    def toggle_notification_drawer(self, monitor_name: str | None = None) -> None:
        if not self.notifications_native:
            self._swaync_client("--toggle-panel")
            return
        if self.notifications_ui.drawer_open:
            self.notifications_ui.close_drawer()
        else:
            self.open_notification_drawer(monitor_name)

    def open_notification_drawer(self, monitor_name: str | None = None) -> None:
        if not self.notifications_native:
            self._swaync_client("--open-panel")
            return
        self._update_focused_monitor()
        if monitor_name not in self.monitor_windows:
            monitor_name = self.focused_monitor
        self.notifications_ui.open_drawer(monitor_name)

    def close_notification_drawer(self) -> None:
        if not self.notifications_native:
            self._swaync_client("--close-panel")
            return
        try:
            self.notifications_ui.close_drawer()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    # Data streams
    # ------------------------------------------------------------------

    def _schedule(self, handler, payload) -> None:
        def run() -> bool:
            if not self._closing:
                handler(payload)
            return False

        GLib.idle_add(run)

    def _start_watchers(self) -> None:
        for topic, handler in (
            ("all-tags", self._apply_tags),
            ("keymode", self._apply_keymode),
            ("keyboardlayout", self._apply_keyboard),
        ):
            stream = data.MangoStream(
                topic, lambda payload, h=handler: self._schedule(h, payload)
            )
            stream.start()
            self.streams.append(stream)

        def caps_callback(active: bool) -> None:
            def run() -> bool:
                if not self._closing:
                    self._apply_caps(active)
                return False

            GLib.idle_add(run)

        self.caps_watcher = data.CapsWatcher(caps_callback)
        self.caps_watcher.start()

    def _apply_tags(self, payload) -> None:
        state = data.build_tags_state(payload)
        self.tags_state = state
        for monitor_name in self.tag_containers:
            self._render_tags(monitor_name)
        for monitor_name, label in self.layout_labels:
            symbol = state["active_layout"].get(monitor_name, "T")
            text = f"{data.layout_icon(symbol)} {symbol}"
            if label.get_label() != text:
                label.set_label(text)
            tooltip = f"Active layout: {symbol} (click to switch)"
            parent = label.get_parent()
            if parent is not None and parent.get_tooltip_text() != tooltip:
                parent.set_tooltip_text(tooltip)

    def _apply_keymode(self, payload) -> None:
        state = data.build_keymode_state(payload)
        for box, icon, label in self.keymode_widgets:
            for name in ("media", "apps", "passthrough"):
                box.remove_css_class(name)
            if state["visible"]:
                box.add_css_class(state["name"])
            icon.set_label(state["icon"])
            label.set_label(state["label"])
            box.set_visible(bool(state["visible"]))
            box.set_tooltip_text(f"Active key mode: {state['name']}")

    def _apply_caps(self, active: bool) -> None:
        for box in self.caps_widgets:
            box.set_visible(bool(active))

    def _apply_keyboard(self, payload) -> None:
        state = data.build_keyboard_state(payload)
        for box, label in self.kbd_widgets:
            label.set_label(state["short"])
            box.set_tooltip_text(
                f"Layout: {state['full']} (click to switch)"
            )
        self._show_hud(self.hud_tracker.keyboard(state["full"]))

    def _apply_weather(self, result: dict) -> None:
        self.weather_state = result
        for box, icon, temp in self.weather_widgets:
            for name in (
                "temp-cold",
                "temp-warm",
                "temp-hot",
                "temp-unknown",
            ):
                box.remove_css_class(name)
            box.add_css_class(str(result.get("temp_class") or "temp-unknown"))
            icon.set_label(str(result.get("icon") or ""))
            temp.set_label(str(result.get("temp") or "--"))
            box.set_tooltip_text(
                f"{result.get('desc', '')} (feels like {result.get('feels', '--')})"
            )

    # ------------------------------------------------------------------
    # Window and module construction
    # ------------------------------------------------------------------

    def _build_window(
        self,
        display,
        gdk_monitor,
        monitor_name: str,
        monitor_cfg: dict,
        appearance: dict,
    ) -> None:
        window = Gtk.Window(application=self)
        window.set_decorated(False)
        window.set_resizable(False)
        window.add_css_class("peel-bar-window")

        height = int(appearance.get("height", 28))
        margin = int(appearance.get("margin", 5))
        margin_bottom = int(appearance.get("margin_bottom", 0))
        # Layer-shell anchors stretch the surface only when the window has an
        # explicit width; otherwise GTK keeps the natural content width and
        # the bar becomes a small card in the corner.
        width = 0
        if gdk_monitor is not None:
            try:
                width = int(gdk_monitor.get_geometry().width)
            except Exception:  # noqa: BLE001 - geometry may be unavailable
                width = 0
        if width > 0:
            window.set_default_size(width, height)
        window.set_size_request(width if width > 0 else -1, height)

        card = Gtk.CenterBox()
        card.add_css_class("peel-bar-card")
        card.set_hexpand(True)
        card.set_vexpand(True)
        card.set_margin_top(margin)
        card.set_margin_bottom(margin_bottom)
        card.set_margin_start(margin)
        card.set_margin_end(margin)

        layout = monitor_cfg.get("layout") or {}
        left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        left.set_valign(Gtk.Align.CENTER)
        left.set_halign(Gtk.Align.START)
        center = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        center.set_valign(Gtk.Align.CENTER)
        right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        right.set_valign(Gtk.Align.CENTER)
        right.set_halign(Gtk.Align.END)
        for slot, container in (("left", left), ("center", center), ("right", right)):
            for key in layout.get(slot, []) or []:
                widget = self._build_module(str(key), monitor_name)
                if widget is not None:
                    container.append(widget)
        if center.get_first_child() is not None:
            card.set_center_widget(center)
        card.set_start_widget(left)
        card.set_end_widget(right)
        window.set_child(card)

        Gtk4LayerShell.init_for_window(window)
        Gtk4LayerShell.set_namespace(window, "peel-bar")
        Gtk4LayerShell.set_layer(window, Gtk4LayerShell.Layer.TOP)
        Gtk4LayerShell.set_keyboard_mode(window, Gtk4LayerShell.KeyboardMode.NONE)
        Gtk4LayerShell.set_exclusive_zone(window, height)
        for edge in (
            Gtk4LayerShell.Edge.TOP,
            Gtk4LayerShell.Edge.LEFT,
            Gtk4LayerShell.Edge.RIGHT,
        ):
            Gtk4LayerShell.set_anchor(window, edge, True)
        if gdk_monitor is not None:
            try:
                Gtk4LayerShell.set_monitor(window, gdk_monitor)
            except Exception:  # noqa: BLE001 - monitor handle remains optional
                pass
        window.present()
        self.windows.append(window)
        self.monitor_windows[monitor_name] = window
        self.monitor_gdk[monitor_name] = gdk_monitor

    def _pill(self, *classes: str) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        box.add_css_class("peel-pill")
        for name in classes:
            box.add_css_class(name)
        box.set_valign(Gtk.Align.CENTER)
        return box

    @staticmethod
    def _label(text: str = "", *classes: str) -> Gtk.Label:
        label = Gtk.Label(label=text)
        for name in classes:
            label.add_css_class(name)
        label.set_valign(Gtk.Align.CENTER)
        return label

    @staticmethod
    def _on_click(widget: Gtk.Widget, callback, button: int = 1) -> None:
        gesture = Gtk.GestureClick()
        gesture.set_button(button)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        gesture.connect("pressed", lambda *_args: callback())
        widget.add_controller(gesture)

    @staticmethod
    def _on_scroll(widget: Gtk.Widget, callback) -> None:
        controller = Gtk.EventControllerScroll.new(
            Gtk.EventControllerScrollFlags.VERTICAL
        )
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def on_scroll(_controller, _dx, dy):
            if dy:
                callback("up" if dy < 0 else "down")
            return True

        controller.connect("scroll", on_scroll)
        widget.add_controller(controller)

    def _build_module(self, key: str, monitor_name: str) -> Gtk.Widget | None:
        if key == "workspaces":
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            box.add_css_class("peel-tags")
            box.set_valign(Gtk.Align.CENTER)
            self.tag_containers[monitor_name] = box
            self._on_scroll(
                box,
                lambda direction: self._mmsg_dispatch(
                    "viewtoright" if direction == "up" else "viewtoleft"
                ),
            )
            self._render_tags(monitor_name)
            return box
        if key == "clock":
            box = self._pill("peel-clock-box")
            label = self._label("--:--", "peel-clock")
            box.append(label)
            box.set_tooltip_text("Open calendar")
            self._on_click(
                box,
                lambda monitor=monitor_name, anchor=box: self._open_calendar(
                    monitor, anchor
                ),
            )
            self.clock_labels.append(label)
            return box
        if key == "keymode":
            box = self._pill("peel-keymode")
            icon = self._label("", "peel-keymode-icon")
            label = self._label("", "peel-keymode-text")
            box.append(icon)
            box.append(label)
            box.set_visible(False)
            self._on_click(
                box, lambda: self._mmsg_dispatch("setkeymode,default")
            )
            self.keymode_widgets.append((box, icon, label))
            return box
        if key == "caps":
            box = self._pill("peel-caps")
            box.append(self._label("󰘲", "peel-caps-icon"))
            box.append(self._label("CAPS", "peel-caps-text"))
            box.set_tooltip_text("Caps Lock enabled")
            box.set_visible(False)
            self.caps_widgets.append(box)
            return box
        if key == "kbd":
            box = self._pill("peel-kbd")
            icon = self._label("󰌌", "peel-kbd-icon")
            label = self._label("US", "peel-kbd-text")
            box.append(icon)
            box.append(label)
            box.set_tooltip_text("Layout: English (US) (click to switch)")
            self._on_click(
                box, lambda: self._mmsg_dispatch("switch_keyboard_layout")
            )
            self.kbd_widgets.append((box, label))
            return box
        if key == "network":
            box = self._pill("peel-network")
            down = self._label("󰁅 0 B/s", "peel-net-down")
            up = self._label("󰁝 0 B/s", "peel-net-up")
            box.append(down)
            box.append(up)
            self.network_widgets.append(
                {"box": box, "down": down, "up": up}
            )
            return box
        if key == "ram":
            box = self._pill("peel-stat")
            icon = self._label("󰍛", "peel-stat-icon", "peel-cyan")
            label = self._label("0%", "peel-stat-text")
            box.append(icon)
            box.append(label)
            self.ram_widgets.append((box, label))
            return box
        if key == "cpu":
            box = self._pill("peel-stat")
            icon = self._label("", "peel-stat-icon", "peel-magenta")
            label = self._label("0%", "peel-stat-text")
            box.append(icon)
            box.append(label)
            self.cpu_widgets.append((box, label))
            return box
        if key == "weather":
            box = self._pill("peel-weather")
            icon = self._label(data.DEFAULT_WEATHER["icon"], "peel-weather-icon")
            temp = self._label(data.DEFAULT_WEATHER["temp"], "peel-weather-temp")
            box.append(icon)
            box.append(temp)
            self._apply_weather_to_widget(box, icon, temp, self.weather_state)
            self.weather_widgets.append((box, icon, temp))
            return box
        if key == "timer":
            box = self._pill("peel-timer")
            label = self._label("󰔟 25:00", "peel-timer-text")
            box.append(label)
            box.set_tooltip_text(
                "Click to toggle · right-click skip · middle-click reset · scroll to adjust"
            )
            self._on_click(box, lambda: self._timer_action("toggle"))
            self._on_click(box, lambda: self._timer_action("skip"), button=3)
            self._on_click(box, lambda: self._timer_action("reset"), button=2)
            self._on_scroll(
                box,
                lambda direction: self._timer_action(
                    "add" if direction == "up" else "sub", "60"
                ),
            )
            self.timer_widgets.append((box, label))
            return box
        if key == "layout":
            box = self._pill("peel-layout")
            label = self._label("󰕰 T", "peel-layout-text")
            box.append(label)
            box.set_tooltip_text("Active layout: T (click to switch)")
            self._on_click(
                box,
                lambda monitor=monitor_name, anchor=box: self._open_layout(
                    monitor, anchor
                ),
            )
            self.layout_labels.append((monitor_name, label))
            return box
        if key == "control_center":
            return self.control_center.build_bar(monitor_name)
        # Unknown or retired modules are skipped without breaking the bar.
        return None

    def _render_tags(self, monitor_name: str) -> None:
        container = self.tag_containers.get(monitor_name)
        if container is None:
            return
        tags = self.tags_state["tags"].get(monitor_name, [])
        signature = tuple(
            (
                int(tag.get("index") or 0),
                bool(tag.get("is_active")),
                bool(tag.get("is_urgent")),
                int(tag.get("client_count") or 0),
                str(tag.get("layout") or ""),
            )
            for tag in tags
        )
        if self.tag_signatures.get(monitor_name) == signature:
            return
        self.tag_signatures[monitor_name] = signature
        child = container.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            container.remove(child)
            child = next_child
        for tag in tags:
            index = int(tag.get("index") or 0)
            active = bool(tag.get("is_active"))
            urgent = bool(tag.get("is_urgent"))
            count = int(tag.get("client_count") or 0)
            button = Gtk.Button()
            button.add_css_class("peel-tag")
            button.set_valign(Gtk.Align.CENTER)
            button.set_focus_on_click(False)
            if active:
                button.add_css_class("active")
            if urgent:
                button.add_css_class("urgent")
            button.add_css_class("occupied" if count > 0 else "empty")
            label = Gtk.Label(label=str(index))
            label.add_css_class("peel-tag-index")
            label.set_valign(Gtk.Align.CENTER)
            button.set_child(label)
            tooltip = f"Workspace {index}"
            if active:
                tooltip += " · active"
            if count:
                tooltip += f" · {count} window{'s' if count != 1 else ''}"
            if urgent:
                tooltip += " · urgent"
            button.set_tooltip_text(tooltip)
            button.connect(
                "clicked",
                lambda _button, idx=index: self._mmsg_dispatch(
                    f"view,{idx}"
                ),
            )
            self._on_click(
                button,
                lambda idx=index: self._mmsg_dispatch(f"toggleview,{idx}"),
                button=3,
            )
            container.append(button)

    # ------------------------------------------------------------------
    # Actions and periodic updates
    # ------------------------------------------------------------------

    def _mmsg_dispatch(self, function: str) -> None:
        if shutil.which("mmsg") is None:
            return
        run_command(["mmsg", "dispatch", function])

    def _timer_action(self, action: str, arg: str | None = None) -> None:
        if shutil.which("timerctl") is None:
            return
        args = ["timerctl", action]
        if arg is not None:
            args.append(arg)
        run_command(args)

    def _toggle_notifications(self) -> None:
        self.toggle_notification_drawer()

    def _open_calendar(self, monitor_name: str, anchor: Gtk.Widget) -> None:
        self.popups.open(
            "calendar",
            monitor_name,
            anchor,
            build_calendar_popup,
            304,
        )

    def _open_layout(self, monitor_name: str, anchor: Gtk.Widget) -> None:
        active = self.tags_state.get("active_layout", {}).get(monitor_name, "T")
        layouts = status.read_layouts()
        self.popups.open(
            "layout",
            monitor_name,
            anchor,
            lambda: build_layout_popup(active, layouts, self._select_layout),
            236,
        )

    def _select_layout(self, layout_name: str) -> None:
        self.popups.close()
        self._mmsg_dispatch(f"setlayout,{layout_name}")

    def _tick(self) -> bool:
        now = time.localtime()
        clock_text = time.strftime("%H:%M %a %b %d", now)
        for label in self.clock_labels:
            if label.get_label() != clock_text:
                label.set_label(clock_text)
        if not self.timer_stream.active:
            self._update_timer()
        return True

    def _update_network(self) -> bool:
        sample = self.network_monitor.sample()
        for widget in self.network_widgets:
            widget["down"].set_label(f"󰁅 {sample['down']}")
            widget["up"].set_label(f"󰁝 {sample['up']}")
            widget["box"].set_tooltip_text(
                f"{sample['icon']} {sample['label']} · ↓ {sample['down']} ↑ {sample['up']}"
            )
        return True

    def _update_stats(self) -> bool:
        ram = data.read_ram_percent()
        ram_text = f"{ram:.0f}%" if ram is not None else "--"
        for box, label in self.ram_widgets:
            label.set_label(ram_text)
            box.set_tooltip_text(f"RAM usage: {ram_text}")
        cpu = self.cpu_monitor.sample()
        cpu_text = f"{cpu:.0f}%" if cpu is not None else "--"
        for box, label in self.cpu_widgets:
            label.set_label(cpu_text)
            box.set_tooltip_text(f"CPU load: {cpu_text}")
        return True

    def _timer_event(self, state: dict) -> None:
        self._schedule(self._apply_timer_state, state)

    def _apply_timer_state(self, state: dict) -> None:
        signature = (state["text"], state["class"])
        if signature == self._timer_signature:
            return
        self._timer_signature = signature
        for box, label in self.timer_widgets:
            label.set_label(state["text"])
            for name in (
                "work",
                "short-break",
                "long-break",
                "idle",
                "running",
                "paused",
            ):
                box.remove_css_class(name)
            for name in state["class"].split():
                box.add_css_class(name)

    def _update_timer(self) -> bool:
        state = data.read_timer_state()
        if state is not None:
            self._apply_timer_state(state)
        return True

    def _weather_timeout(self) -> bool:
        self._refresh_weather()
        return True

    def _refresh_weather(self) -> None:
        if self._weather_busy:
            return
        self._weather_busy = True

        def worker() -> None:
            result = data.fetch_weather()
            self._weather_busy = False

            def apply() -> bool:
                if not self._closing:
                    for box, icon, temp in self.weather_widgets:
                        self._apply_weather_to_widget(box, icon, temp, result)
                    self.weather_state = result
                return False

            GLib.idle_add(apply)

        threading.Thread(
            target=worker, name="peelbar-weather", daemon=True
        ).start()

    def _apply_weather_to_widget(
        self, box: Gtk.Box, icon: Gtk.Label, temp: Gtk.Label, result: dict
    ) -> None:
        for name in ("temp-cold", "temp-warm", "temp-hot", "temp-unknown"):
            box.remove_css_class(name)
        box.add_css_class(str(result.get("temp_class") or "temp-unknown"))
        icon.set_label(str(result.get("icon") or ""))
        temp.set_label(str(result.get("temp") or "--"))
        box.set_tooltip_text(
            f"{result.get('desc', '')} (feels like {result.get('feels', '--')})"
        )

    def _write_ready(self) -> bool:
        try:
            self.ready_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "pid": os.getpid(),
                "monitors": len(self.windows),
                "started": int(time.time()),
            }
            temp_path = self.ready_path.with_name(self.ready_path.name + ".tmp")
            temp_path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
            os.replace(temp_path, self.ready_path)
        except OSError as exc:
            print(f"peel-bar: cannot write ready marker: {exc}", file=sys.stderr)
        return False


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

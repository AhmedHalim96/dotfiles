"""GTK bar window, module construction and rendering callbacks."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell  # noqa: E402

from peelbar import data, hud, status  # noqa: E402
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
from peelbar.control_center import ControlCenter  # noqa: E402
from peelbar.notifications.client import NotificationClient  # noqa: E402
from peelbar.notifications.ui import PeelNotificationsUI  # noqa: E402
from peelbar.popups import (  # noqa: E402
    PopupManager,
    build_calendar_popup,
    build_layout_popup,
)
from peelgen.notifications import notification_status_from_state  # noqa: E402

class _PeelBarUIMixin:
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

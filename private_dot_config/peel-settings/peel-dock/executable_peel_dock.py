#!/usr/bin/env python3
"""Peel dock: a GTK3 + gtk-layer-shell bottom dock for the Mango desktop.

The dock is a layer-shell service controlled by Peel Settings. It stays out of
the way (only a thin bottom reveal strip is mapped while hidden), slides in on
bottom-edge hover, magnifies icons under the pointer and writes nothing to disk.
Configuration and palette are reloaded live with SIGHUP.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, GtkLayerShell  # noqa: E402

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from peelgen.dock_entries import (  # noqa: E402
    DesktopEntry,
    desktop_entries,
    entry_match_keys,
    executable_basename,
    find_desktop_entry,
)

CONFIG_PATH = Path(
    os.environ.get("PEEL_DOCK_CONFIG", str(Path.home() / ".config/peel-dock/config.json"))
).expanduser()
THEME_PATH = Path(
    os.environ.get("PEEL_DOCK_THEME", str(Path.home() / ".config/peel-dock/theme.css"))
).expanduser()

DEFAULT_ITEMS = [
    {"type": "app", "id": "floorp.desktop"},
    {"type": "app", "id": "org.gnome.Nautilus.desktop"},
    {"type": "app", "id": "kitty.desktop"},
    {"type": "separator"},
    {"type": "app", "id": "dev.ahmed.PeelSettings.desktop"},
]
DEFAULT_DOCK = {
    "monitor": "auto",
    "icon_size": 48,
    "autohide": True,
    "hide_delay": 3.0,
    "reveal_zone": 3,
    "opacity": 0.88,
    "magnify": True,
    "magnify_scale": 1.35,
    "running_dots": True,
    "items": DEFAULT_ITEMS,
}

FALLBACK_COLORS = {
    "dock_background": "rgba(24, 28, 30, 0.9)",
    "dock_border": "rgba(68, 104, 125, 0.6)",
    "dock_highlight": "rgba(49, 53, 55, 0.6)",
    "dock_hover": "rgba(132, 207, 250, 0.2)",
    "dock_hover_border": "rgba(132, 207, 250, 0.6)",
    "dock_fg": "#e0e3e6",
    "dock_primary": "#84cffa",
    "dock_secondary": "#afcadd",
    "dock_dim": "rgba(137, 146, 152, 0.72)",
    "dock_separator": "rgba(224, 227, 230, 0.22)",
    "dock_indicator": "#84cffa",
    "dock_shadow": "rgba(0, 0, 0, 0.48)",
}

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
RGBA_RE = re.compile(r"^rgba?\(([^)]+)\)$", re.IGNORECASE)
DEFINE_RE = re.compile(r"@define-color\s+([A-Za-z0-9_-]+)\s+([^;]+);")


def log(message: str) -> None:
    print(f"peel-dock: {message}", file=sys.stderr, flush=True)


def clamp_int(value, low: int, high: int, default: int) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def clamp_float(value, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def normalize_config(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    items_raw = raw.get("items")
    items: list[dict] = []
    if isinstance(items_raw, list):
        seen_apps: set[str] = set()
        for item in items_raw[:64]:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "separator":
                items.append({"type": "separator"})
            elif kind == "app":
                desktop_id = item.get("id")
                if not isinstance(desktop_id, str):
                    continue
                desktop_id = desktop_id.strip()
                if (
                    not desktop_id
                    or "/" in desktop_id
                    or "\\" in desktop_id
                    or "\n" in desktop_id
                    or "\r" in desktop_id
                    or not desktop_id.endswith(".desktop")
                    or desktop_id in seen_apps
                ):
                    continue
                seen_apps.add(desktop_id)
                items.append({"type": "app", "id": desktop_id})
            elif kind == "command":
                command = item.get("command")
                if not isinstance(command, str) or not command.strip():
                    continue
                command = command.strip()
                if "\n" in command or "\r" in command:
                    continue
                items.append(
                    {
                        "type": "command",
                        "name": str(item.get("name") or "Command")[:80],
                        "icon": str(item.get("icon") or "application-x-executable")[:200],
                        "command": command[:500],
                    }
                )
    else:
        items = [dict(item) for item in DEFAULT_ITEMS]
    monitor = raw.get("monitor", "auto")
    if not isinstance(monitor, str) or not monitor.strip() or "\n" in monitor or "\r" in monitor:
        monitor = "auto"
    margin = 0.0
    return {
        "monitor": monitor.strip()[:80],
        "icon_size": clamp_int(raw.get("icon_size"), 16, 96, 48),
        "autohide": bool(raw.get("autohide", True)),
        "hide_delay": round(clamp_float(raw.get("hide_delay"), 0.5, 30.0, 3.0), 1),
        "reveal_zone": clamp_int(raw.get("reveal_zone"), 1, 12, 3),
        "opacity": round(clamp_float(raw.get("opacity"), 0.3, 1.0, 0.88), 2),
        "magnify": bool(raw.get("magnify", True)),
        "magnify_scale": round(clamp_float(raw.get("magnify_scale"), 1.0, 1.8, 1.35), 2),
        "running_dots": bool(raw.get("running_dots", True)),
        "items": items,
    }


def parse_color(value: str, fallback: tuple[float, float, float, float]):
    value = value.strip()
    if HEX_RE.match(value):
        return (
            int(value[1:3], 16) / 255.0,
            int(value[3:5], 16) / 255.0,
            int(value[5:7], 16) / 255.0,
            1.0,
        )
    match = RGBA_RE.match(value)
    if match:
        parts = [part.strip() for part in re.split(r"[,\s]+", match.group(1)) if part.strip()]
        if len(parts) in (3, 4):
            try:
                channels = [float(part) for part in parts[:3]]
                alpha = float(parts[3]) if len(parts) == 4 else 1.0
                if any(channel > 1.0 for channel in channels):
                    channels = [channel / 255.0 for channel in channels]
                return (
                    max(0.0, min(1.0, channels[0])),
                    max(0.0, min(1.0, channels[1])),
                    max(0.0, min(1.0, channels[2])),
                    max(0.0, min(1.0, alpha)),
                )
            except ValueError:
                pass
    return fallback


def ease_out_cubic(value: float) -> float:
    return 1.0 - (1.0 - value) ** 3


def ease_in_cubic(value: float) -> float:
    return value ** 3


def rounded_rect(cr, x, y, width, height, radius):
    radius = max(0.0, min(radius, width / 2.0, height / 2.0))
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2.0, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2.0)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2.0, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


def set_rgba(cr, color, alpha=None):
    red, green, blue, base_alpha = color
    cr.set_source_rgba(red, green, blue, base_alpha if alpha is None else alpha)


class PeelDock:
    def __init__(self):
        self.running = True
        self.ready = False
        self.config = normalize_config({})
        self.dock = self.config
        self.colors: dict[str, tuple[float, float, float, float]] = {}
        self.css_provider = None
        self.entries: dict[str, DesktopEntry] = {}
        self.icon_theme = Gtk.IconTheme.get_default()
        self.pixbuf_cache: dict[tuple[str, int], GdkPixbuf.Pixbuf | None] = {}
        self.icon_cache: dict[int, GdkPixbuf.Pixbuf | None] = {}

        self.clients: dict[int, dict] = {}
        self.mru: list[int] = []
        self.item_matches: dict[int, list[dict]] = {}
        self.monitors: dict[str, dict] = {}
        self.monitor_signature = None
        self.active_monitor: str | None = None
        self.focused_monitor: str | None = None

        self.display = None
        self.monitor = None
        self.monitor_key = None
        self.monitor_check_id = None
        self.trigger_win = None
        self.trigger_area = None
        self.dock_win = None
        self.dock_area = None

        self.metrics: dict = {}
        self.icon_size = 48
        self.win_w = 1
        self.win_h = 1
        self.monitor_width = 1920
        self.left_margin = 0
        self.base_centers: dict[int, float] = {}
        self.base_intervals: dict[int, tuple[float, float]] = {}
        self.scales: dict[int, float] = {}
        self.pointer_x: float | None = None
        self.pointer_y: float | None = None
        self.pointer_inside = False
        self.trigger_hovered = False
        self.hover_index: int | None = None
        self.offset = 0.0
        self.state = "hidden"
        self.state_start = 0.0
        self.state_from = 0.0
        self.state_to = 0.0
        self.state_duration = 0.2
        self.hide_timer_id = None
        self.anim_id = None
        self.last_tick = 0.0
        self.last_input_rect = None
        self.destroying = False

        self.stop_event = threading.Event()
        self.watcher_lock = threading.Lock()
        self.watcher_procs: list[subprocess.Popen] = []
        self.watcher_threads: list[threading.Thread] = []
        self.logged_missing_mmsg = False

    # ------------------------------------------------------------------
    # Config, palette and desktop entries
    # ------------------------------------------------------------------

    def load_config(self) -> None:
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"using default config ({exc})")
            raw = {}
        self.config = normalize_config(raw)
        self.dock = self.config

    def load_theme(self) -> None:
        colors = {
            key: parse_color(value, (1.0, 1.0, 1.0, 1.0))
            for key, value in FALLBACK_COLORS.items()
        }
        try:
            text = THEME_PATH.read_text(encoding="utf-8")
        except OSError as exc:
            log(f"using fallback palette ({exc})")
            text = ""
        for name, value in DEFINE_RE.findall(text):
            if name in colors:
                colors[name] = parse_color(value, colors[name])
        self.colors = colors
        self.install_css(text)

    def install_css(self, text: str) -> None:
        screen = Gdk.Screen.get_default()
        if screen is None:
            return
        if self.css_provider is not None:
            try:
                Gtk.StyleContext.remove_provider_for_screen(screen, self.css_provider)
            except Exception:
                pass
            self.css_provider = None
        if not text.strip():
            return
        provider = Gtk.CssProvider()
        try:
            provider.load_from_data(text.encode("utf-8"))
        except GLib.Error as exc:
            log(f"theme.css could not be loaded: {exc}")
            return
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.css_provider = provider

    def load_entries(self) -> None:
        try:
            self.entries = desktop_entries()
        except Exception as exc:  # noqa: BLE001 - keep the dock alive on bad files
            log(f"desktop entry scan failed: {exc}")
            self.entries = {}
        self.icon_cache.clear()
        self.pixbuf_cache.clear()

    # ------------------------------------------------------------------
    # mmsg queries and watcher threads
    # ------------------------------------------------------------------

    def mmsg_json(self, *args, timeout: float = 5.0):
        mmsg = shutil.which("mmsg")
        if not mmsg:
            return None
        try:
            result = subprocess.run(
                [mmsg, *args], capture_output=True, text=True, timeout=timeout
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            return None

    def mmsg_dispatch(self, function: str, client_id: int) -> bool:
        mmsg = shutil.which("mmsg")
        if not mmsg:
            return False
        try:
            result = subprocess.run(
                [mmsg, "dispatch", function, f"client,{client_id}"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0

    def initial_state(self) -> None:
        if not shutil.which("mmsg"):
            return
        monitors = self.mmsg_json("get", "all-monitors")
        if monitors:
            self.store_monitors(monitors, refresh=False)
        clients = self.mmsg_json("get", "all-clients")
        if clients:
            self.store_clients(clients)
        focus = self.mmsg_json("get", "focusing-client")
        if focus:
            self.store_focus(focus, refresh=False)

    def start_watchers(self) -> None:
        if not shutil.which("mmsg"):
            return
        for args, handler in (
            (("watch", "all-clients"), self.store_clients),
            (("watch", "focusing-client"), self.store_focus),
            (("watch", "all-monitors"), self.store_monitors),
        ):
            thread = threading.Thread(
                target=self.watch_loop, args=(args, handler), daemon=True
            )
            thread.start()
            self.watcher_threads.append(thread)

    def watch_loop(self, args: tuple[str, ...], handler) -> None:
        while not self.stop_event.is_set():
            proc = None
            try:
                proc = subprocess.Popen(
                    ["mmsg", *args],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
                with self.watcher_lock:
                    self.watcher_procs.append(proc)
                assert proc.stdout is not None
                for line in proc.stdout:
                    if self.stop_event.is_set():
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if self.stop_event.is_set():
                        break
                    GLib.idle_add(self.dispatch_stream, handler, payload)
            except FileNotFoundError:
                if not self.logged_missing_mmsg:
                    log("mmsg was not found; running indicators are unavailable")
                    self.logged_missing_mmsg = True
                self.stop_event.wait(5.0)
            except Exception as exc:  # noqa: BLE001 - watchers retry forever
                if not self.stop_event.is_set():
                    log(f"{' '.join(args)} watcher stopped: {exc}")
            finally:
                if proc is not None:
                    with self.watcher_lock:
                        if proc in self.watcher_procs:
                            self.watcher_procs.remove(proc)
                    if proc.poll() is None:
                        try:
                            proc.terminate()
                            proc.wait(timeout=1)
                        except Exception:
                            proc.kill()
            if not self.stop_event.is_set():
                self.stop_event.wait(1.0)

    def dispatch_stream(self, handler, payload) -> bool:
        if self.running:
            try:
                handler(payload)
            except Exception as exc:  # noqa: BLE001 - never kill the GLib loop
                log(f"stream update failed: {exc}")
        return False

    # ------------------------------------------------------------------
    # Mango client / monitor state
    # ------------------------------------------------------------------

    def store_clients(self, payload, refresh: bool = True) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("clients"), list):
            return
        clients: dict[int, dict] = {}
        for client in payload["clients"]:
            if isinstance(client, dict) and isinstance(client.get("id"), int):
                clients[client["id"]] = client
        self.clients = clients
        self.mru = [client_id for client_id in self.mru if client_id in clients]
        self.rebuild_matches()
        if refresh and self.ready:
            self.queue_draw()

    def store_focus(self, payload, refresh: bool = True) -> None:
        if not isinstance(payload, dict):
            return
        client_id = payload.get("id")
        if isinstance(client_id, int):
            self.mru = [client_id] + [item for item in self.mru if item != client_id][:127]
        monitor = payload.get("monitor")
        monitor = monitor if isinstance(monitor, str) and monitor else None
        if monitor != self.focused_monitor:
            self.focused_monitor = monitor
            if refresh:
                self.schedule_monitor_check()
        self.rebuild_matches()
        if refresh and self.ready:
            self.queue_draw()

    def store_monitors(self, payload, refresh: bool = True) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("monitors"), list):
            return
        monitors: dict[str, dict] = {}
        active = None
        for monitor in payload["monitors"]:
            if not isinstance(monitor, dict):
                continue
            name = monitor.get("name")
            if not isinstance(name, str) or not name:
                continue
            monitors[name] = monitor
            if monitor.get("active"):
                active = name
        signature = tuple(
            sorted(
                (
                    name,
                    monitor.get("active"),
                    monitor.get("x"),
                    monitor.get("y"),
                    monitor.get("width"),
                    monitor.get("height"),
                    monitor.get("scale"),
                )
                for name, monitor in monitors.items()
            )
        )
        changed = signature != self.monitor_signature
        self.monitors = monitors
        self.active_monitor = active
        self.monitor_signature = signature
        if changed and refresh:
            self.schedule_monitor_check()

    def rebuild_matches(self) -> None:
        mru_rank = {client_id: index for index, client_id in enumerate(self.mru)}
        matches: dict[int, list[dict]] = {}
        for index, item in enumerate(self.dock["items"]):
            kind = item.get("type")
            found: list[dict] = []
            if kind == "app":
                entry = self.entries.get(item.get("id", ""))
                keys = (
                    entry_match_keys(entry)
                    if entry is not None
                    else {str(item.get("id", "")).removesuffix(".desktop").casefold()}
                )
                for client in self.clients.values():
                    appid = str(client.get("appid") or "").casefold()
                    if appid and appid in keys:
                        found.append(client)
            elif kind == "command":
                executable = executable_basename(str(item.get("command") or "")).casefold()
                if executable:
                    for client in self.clients.values():
                        if str(client.get("appid") or "").casefold() == executable:
                            found.append(client)
            if found:
                found.sort(
                    key=lambda client: (
                        mru_rank.get(client.get("id", -1), 10**9),
                        -int(client.get("id", 0)),
                    )
                )
                matches[index] = found
        self.item_matches = matches

    # ------------------------------------------------------------------
    # Monitor resolution
    # ------------------------------------------------------------------

    def schedule_monitor_check(self) -> None:
        if not self.ready or not self.running or self.monitor_check_id is not None:
            return
        self.monitor_check_id = GLib.idle_add(self.monitor_check)

    def monitor_check(self) -> bool:
        self.monitor_check_id = None
        if not self.running or not self.ready:
            return False
        monitor, key = self.resolve_monitor()
        if monitor is None:
            return False
        if key != self.monitor_key:
            self.build_windows()
        return False

    def resolve_monitor(self):
        if self.display is None:
            self.display = Gdk.Display.get_default()
        if self.display is None:
            return None, None
        count = self.display.get_n_monitors()
        gdk_monitors = [self.display.get_monitor(index) for index in range(count)]
        if not gdk_monitors:
            return None, None

        target = None
        if self.dock["monitor"] != "auto":
            target = self.dock["monitor"]
        elif self.focused_monitor and self.focused_monitor in self.monitors:
            target = self.focused_monitor
        elif self.active_monitor and self.active_monitor in self.monitors:
            target = self.active_monitor
        else:
            active = [
                name for name, monitor in self.monitors.items() if monitor.get("active")
            ]
            if active:
                target = active[0]

        if target and target in self.monitors:
            source = self.monitors[target]
            try:
                want = (
                    int(source.get("x", 0)),
                    int(source.get("y", 0)),
                    int(source.get("width", 0)),
                    int(source.get("height", 0)),
                )
            except (TypeError, ValueError):
                want = None
            if want is not None:
                for monitor in gdk_monitors:
                    geometry = monitor.get_geometry()
                    if (
                        geometry.x,
                        geometry.y,
                        geometry.width,
                        geometry.height,
                    ) == want:
                        return monitor, (target, want)
                for monitor in gdk_monitors:
                    geometry = monitor.get_geometry()
                    if (geometry.width, geometry.height) == (want[2], want[3]):
                        return monitor, (
                            target,
                            geometry.x,
                            geometry.y,
                            geometry.width,
                            geometry.height,
                        )

        primary = self.display.get_primary_monitor()
        monitor = primary or gdk_monitors[0]
        geometry = monitor.get_geometry()
        return monitor, (
            "fallback",
            self.dock["monitor"],
            geometry.x,
            geometry.y,
            geometry.width,
            geometry.height,
        )

    # ------------------------------------------------------------------
    # Geometry, layout and icon loading
    # ------------------------------------------------------------------

    def compute_metrics(self, monitor_width: int) -> None:
        icon = self.dock["icon_size"]
        self.icon_size = icon
        max_scale = self.dock["magnify_scale"] if self.dock["magnify"] else 1.0
        max_scale = max(1.0, max_scale)
        gap = max(4, round(icon * 0.24))
        hpad = max(10, round(icon * 0.26))
        sep_margin = max(6, round(icon * 0.18))
        sep_width = 1 + 2 * sep_margin
        top_pad = max(6, round(icon * 0.17))
        bottom_pad = max(10, round(icon * 0.33))
        panel_h = icon + top_pad + bottom_pad
        bottom_gap = max(6, round(icon * 0.16))
        shadow_x = max(10, round(icon * 0.34))
        shadow_top = max(10, round(icon * 0.32))
        max_extra = round(icon * (max(1.0, max_scale) - 1.0)) + 2
        panel_top = shadow_top + max_extra
        win_h = panel_top + panel_h + bottom_gap

        items = self.dock["items"]
        base_widths = [
            sep_width if item.get("type") == "separator" else icon for item in items
        ]
        base_row = sum(base_widths) + gap * max(0, len(items) - 1)
        max_widths = [
            sep_width if item.get("type") == "separator" else icon * max_scale
            for item in items
        ]
        max_row = sum(max_widths) + gap * max(0, len(items) - 1)
        available = max(1, monitor_width - 2 * shadow_x)
        max_panel_w = min(max_row + 2 * hpad, available)
        min_panel_w = min(base_row + 2 * hpad, available)
        win_w = int(math.ceil(max(max_panel_w, min_panel_w) + 2 * shadow_x))
        win_w = max(1, min(win_w, monitor_width))

        self.metrics = {
            "icon": icon,
            "max_scale": max_scale,
            "gap": gap,
            "hpad": hpad,
            "sep_width": sep_width,
            "top_pad": top_pad,
            "bottom_pad": bottom_pad,
            "panel_h": panel_h,
            "bottom_gap": bottom_gap,
            "shadow_x": shadow_x,
            "shadow_top": shadow_top,
            "panel_top": panel_top,
            "max_extra": max_extra,
        }
        self.win_w = win_w
        self.win_h = win_h
        self.monitor_width = monitor_width
        self.left_margin = max(0, (monitor_width - win_w) // 2)
        self.max_offset = float(panel_h + bottom_gap)
        self.icon_bottom_base = float(panel_top + top_pad + icon)

        base_row = sum(base_widths) + gap * max(0, len(items) - 1)
        centers: dict[int, float] = {}
        intervals: dict[int, tuple[float, float]] = {}
        cursor = (win_w - base_row) / 2.0
        for index, width in enumerate(base_widths):
            centers[index] = cursor + width / 2.0
            intervals[index] = (cursor, cursor + width)
            cursor += width + gap
        self.base_centers = centers
        self.base_intervals = intervals

    def icon_indices(self) -> list[int]:
        return [
            index
            for index, item in enumerate(self.dock["items"])
            if item.get("type") != "separator"
        ]

    def compute_layout(self, offset: float) -> dict:
        metrics = self.metrics
        items = self.dock["items"]
        gap = metrics["gap"]
        widths = []
        for index, item in enumerate(items):
            if item.get("type") == "separator":
                widths.append(float(metrics["sep_width"]))
            else:
                widths.append(self.icon_size * self.scales.get(index, 1.0))
        row_w = sum(widths) + gap * max(0, len(items) - 1)
        panel_w = min(row_w + 2 * metrics["hpad"], float(self.win_w))
        panel_x = (self.win_w - panel_w) / 2.0
        panel_top = metrics["panel_top"] + offset
        panel_bottom = panel_top + metrics["panel_h"]
        icon_bottom = self.icon_bottom_base + offset
        cursor = (self.win_w - row_w) / 2.0
        entries = []
        for index, width in enumerate(widths):
            x0 = cursor
            x1 = cursor + width
            entries.append(
                {
                    "index": index,
                    "x0": x0,
                    "x1": x1,
                    "center": (x0 + x1) / 2.0,
                    "width": width,
                    "scale": self.scales.get(index, 1.0),
                }
            )
            cursor += width + gap
        return {
            "row_w": row_w,
            "panel_x": panel_x,
            "panel_w": panel_w,
            "panel_top": panel_top,
            "panel_bottom": panel_bottom,
            "icon_bottom": icon_bottom,
            "entries": entries,
        }

    def item_top(self, index: int, layout: dict) -> float:
        item = self.dock["items"][index]
        if item.get("type") == "separator":
            return layout["panel_top"]
        entry = layout["entries"][index]
        return layout["icon_bottom"] - self.icon_size * entry["scale"]

    def hit_test(self, x: float, y: float, layout: dict) -> int | None:
        for entry in layout["entries"]:
            index = entry["index"]
            top = self.item_top(index, layout)
            if (
                entry["x0"] <= x <= entry["x1"]
                and top - 4.0 <= y <= layout["panel_bottom"] + 2.0
            ):
                return index
        return None

    def update_hover(self) -> None:
        if not self.pointer_inside or self.pointer_x is None or self.pointer_y is None:
            self.hover_index = None
            return
        layout = self.compute_layout(self.offset)
        self.hover_index = self.hit_test(self.pointer_x, self.pointer_y, layout)

    def load_pixbuf(self, icon_name: str):
        scale_factor = 1
        if self.monitor is not None:
            try:
                scale_factor = max(1, self.monitor.get_scale_factor())
            except Exception:
                scale_factor = 1
        pixel = int(
            round(self.icon_size * max(1.0, self.metrics.get("max_scale", 1.0)) * scale_factor)
        )
        pixel = max(64, min(256, pixel))
        icon_name = (icon_name or "application-x-executable").strip()
        key = (icon_name, pixel)
        if key in self.pixbuf_cache:
            return self.pixbuf_cache[key]

        pixbuf = None
        if icon_name.startswith(("/", "~")):
            path = Path(icon_name).expanduser()
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(
                    str(path), pixel, pixel
                )
            except GLib.Error:
                pixbuf = None
        else:
            info = self.icon_theme.lookup_icon(
                icon_name, pixel, Gtk.IconLookupFlags.FORCE_SIZE
            )
            if info is not None:
                try:
                    pixbuf = info.load_icon()
                except GLib.Error:
                    pixbuf = None
        if pixbuf is None and icon_name != "application-x-executable":
            info = self.icon_theme.lookup_icon(
                "application-x-executable", pixel, Gtk.IconLookupFlags.FORCE_SIZE
            )
            if info is not None:
                try:
                    pixbuf = info.load_icon()
                except GLib.Error:
                    pixbuf = None
        self.pixbuf_cache[key] = pixbuf
        return pixbuf

    def icon_for_item(self, index: int):
        if index in self.icon_cache:
            return self.icon_cache[index]
        item = self.dock["items"][index]
        name = "application-x-executable"
        if item.get("type") == "app":
            entry = self.entries.get(item.get("id", ""))
            if entry is not None and entry.icon:
                name = entry.icon
        elif item.get("type") == "command":
            name = item.get("icon") or "application-x-executable"
        pixbuf = self.load_pixbuf(name)
        self.icon_cache[index] = pixbuf
        return pixbuf

    # ------------------------------------------------------------------
    # Windows and layer shell setup
    # ------------------------------------------------------------------

    def make_layer_window(self, monitor, namespace: str, title: str):
        win = Gtk.Window(title=title)
        win.set_decorated(False)
        win.set_app_paintable(True)
        screen = win.get_screen()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                win.set_visual(visual)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        win.set_resizable(False)
        win.connect("delete-event", lambda *_: True)
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, namespace)
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.TOP)
        GtkLayerShell.set_monitor(win, monitor)
        GtkLayerShell.set_exclusive_zone(win, 0)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
        return win

    def create_trigger(self, monitor) -> None:
        reveal_zone = self.dock["reveal_zone"]
        win = self.make_layer_window(monitor, "peel-dock-trigger", "Peel dock trigger")
        for edge in (
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.BOTTOM,
        ):
            GtkLayerShell.set_anchor(win, edge, True)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, 0)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.RIGHT, 0)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.BOTTOM, 0)
        area = Gtk.DrawingArea()
        area.set_size_request(1, reveal_zone)
        area.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
        )
        area.connect("draw", self.on_trigger_draw)
        area.connect("enter-notify-event", self.on_trigger_enter)
        area.connect("motion-notify-event", self.on_trigger_motion)
        area.connect("leave-notify-event", self.on_trigger_leave)
        area.connect("button-press-event", self.on_trigger_button)
        win.add(area)
        win.set_default_size(1, reveal_zone)
        self.trigger_win = win
        self.trigger_area = area
        win.show_all()

    def create_dock_window(self, monitor) -> None:
        win = self.make_layer_window(monitor, "peel-dock", "Peel dock")
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, self.left_margin)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.BOTTOM, 0)
        area = Gtk.DrawingArea()
        area.set_size_request(self.win_w, self.win_h)
        area.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
        )
        area.connect("draw", self.on_dock_draw)
        area.connect("size-allocate", self.on_dock_allocate)
        area.connect("enter-notify-event", self.on_dock_enter)
        area.connect("motion-notify-event", self.on_dock_motion)
        area.connect("leave-notify-event", self.on_dock_leave)
        area.connect("button-press-event", self.on_dock_button)
        win.add(area)
        win.set_default_size(self.win_w, self.win_h)
        win.resize(self.win_w, self.win_h)
        self.dock_win = win
        self.dock_area = area

    def destroy_windows(self) -> None:
        self.destroying = True
        for attr in ("dock_win", "trigger_win"):
            win = getattr(self, attr, None)
            if win is not None:
                try:
                    win.hide()
                    win.destroy()
                except Exception:
                    pass
            setattr(self, attr, None)
        self.dock_area = None
        self.trigger_area = None
        self.destroying = False

    def build_windows(self) -> bool:
        self.cancel_hide_timer()
        self.stop_animation()
        self.destroy_windows()
        monitor, key = self.resolve_monitor()
        if monitor is None:
            log("no monitor is available yet")
            return False
        self.monitor = monitor
        self.monitor_key = key
        geometry = monitor.get_geometry()
        self.compute_metrics(max(1, geometry.width))
        self.scales = {index: 1.0 for index in self.icon_indices()}
        self.icon_cache.clear()
        self.pointer_x = None
        self.pointer_y = None
        self.pointer_inside = False
        self.trigger_hovered = False
        self.hover_index = None
        self.last_input_rect = None
        self.rebuild_matches()

        self.create_dock_window(monitor)
        if self.dock["autohide"]:
            self.create_trigger(monitor)
            self.offset = float(self.max_offset)
            self.state = "hidden"
        else:
            self.offset = 0.0
            self.state = "visible"
            if self.dock_win is not None:
                self.dock_win.show_all()
            GLib.idle_add(self.finish_initial_show)
        return True

    def finish_initial_show(self) -> bool:
        if self.running and not self.dock["autohide"] and self.dock_win is not None:
            self.update_input_region()
            self.queue_draw()
        return False

    # ------------------------------------------------------------------
    # Show / hide / animation
    # ------------------------------------------------------------------

    def cancel_hide_timer(self) -> None:
        if self.hide_timer_id is not None:
            try:
                GLib.source_remove(self.hide_timer_id)
            except Exception:
                pass
            self.hide_timer_id = None

    def schedule_hide(self) -> None:
        if not self.dock["autohide"] or self.state in ("hidden", "hiding"):
            return
        self.cancel_hide_timer()
        delay_ms = max(50, int(round(self.dock["hide_delay"] * 1000)))
        self.hide_timer_id = GLib.timeout_add(delay_ms, self.hide_timeout)

    def hide_timeout(self) -> bool:
        self.hide_timer_id = None
        if not self.dock["autohide"]:
            return False
        if self.pointer_inside or self.trigger_hovered:
            return False
        if self.state in ("hidden", "hiding"):
            return False
        self.start_hide()
        return False

    def stop_animation(self) -> None:
        if self.anim_id is not None:
            try:
                GLib.source_remove(self.anim_id)
            except Exception:
                pass
            self.anim_id = None

    def ensure_animation(self) -> None:
        if self.anim_id is None and self.running:
            self.last_tick = time.monotonic()
            self.anim_id = GLib.timeout_add(16, self.animation_tick)

    def start_show(self) -> None:
        if not self.dock["autohide"] or self.dock_win is None:
            return
        self.cancel_hide_timer()
        now = time.monotonic()
        if self.state == "hidden":
            self.offset = float(self.max_offset)
            self.state = "showing"
            self.state_start = now
            self.state_from = float(self.max_offset)
            self.state_to = 0.0
            self.state_duration = 0.20
            self.dock_win.show_all()
            GLib.idle_add(self.after_show_map)
            self.ensure_animation()
            self.queue_draw()
        elif self.state == "hiding":
            remaining = max(0.0, 1.0 - self.offset / max(1.0, self.max_offset))
            self.state = "showing"
            self.state_start = now
            self.state_from = self.offset
            self.state_to = 0.0
            self.state_duration = max(0.06, 0.20 * remaining)
            self.ensure_animation()

    def after_show_map(self) -> bool:
        if self.running and self.dock_win is not None and self.state != "hidden":
            self.update_input_region()
        return False

    def start_hide(self) -> None:
        if self.state in ("hidden", "hiding"):
            return
        self.cancel_hide_timer()
        self.pointer_inside = False
        self.pointer_x = None
        self.pointer_y = None
        self.hover_index = None
        now = time.monotonic()
        self.state = "hiding"
        self.state_start = now
        self.state_from = self.offset
        self.state_to = float(self.max_offset)
        self.state_duration = max(0.06, 0.18 * (1.0 - self.offset / max(1.0, self.max_offset)))
        self.ensure_animation()

    def animation_tick(self) -> bool:
        self.anim_id = None
        if not self.running:
            return False
        now = time.monotonic()
        delta = min(0.1, max(0.001, now - self.last_tick))
        self.last_tick = now
        active = False

        if self.state in ("showing", "hiding"):
            active = True
            progress = 1.0
            if self.state_duration > 0:
                progress = min(1.0, (now - self.state_start) / self.state_duration)
            if self.state == "showing":
                eased = ease_out_cubic(progress)
            else:
                eased = ease_in_cubic(progress)
            self.offset = self.state_from + (self.state_to - self.state_from) * eased
            if progress >= 1.0:
                self.offset = self.state_to
                if self.state == "showing":
                    self.state = "visible"
                else:
                    self.state = "hidden"
                    if self.dock_win is not None:
                        self.dock_win.hide()
                    self.pointer_inside = False
                    self.trigger_hovered = False
                    self.hover_index = None
                    self.scales = {index: 1.0 for index in self.icon_indices()}
                    active = False

        if self.state in ("hidden",):
            # Nothing else to animate while fully unmapped.
            self.queue_draw()
            return False

        icon_indices = self.icon_indices()
        max_scale = self.metrics.get("max_scale", 1.0)
        radius = self.icon_size * 2.25
        if (
            self.state in ("showing", "visible")
            and self.pointer_inside
            and self.pointer_x is not None
            and self.dock["magnify"]
            and max_scale > 1.0
        ):
            target = {}
            for index in icon_indices:
                center = self.base_centers.get(index, self.win_w / 2.0)
                distance = abs(self.pointer_x - center)
                if distance < radius:
                    t = 1.0 - distance / radius
                    bump = t * t * (3.0 - 2.0 * t)
                    target[index] = 1.0 + (max_scale - 1.0) * bump
                else:
                    target[index] = 1.0
        else:
            target = {index: 1.0 for index in icon_indices}

        factor = 1.0 - math.exp(-delta / 0.055)
        for index in icon_indices:
            old = self.scales.get(index, 1.0)
            new = old + (target[index] - old) * factor
            if abs(new - target[index]) < 0.0008:
                new = target[index]
            if abs(new - old) > 1e-6:
                active = True
            self.scales[index] = new

        self.update_input_region()
        self.queue_draw()
        if active and self.running:
            self.anim_id = GLib.timeout_add(16, self.animation_tick)
        return False

    # ------------------------------------------------------------------
    # Drawing
    # ------------------------------------------------------------------

    def queue_draw(self) -> None:
        if self.dock_area is not None and self.dock_win is not None and self.dock_win.get_visible():
            self.dock_area.queue_draw()

    def on_trigger_draw(self, _widget, cr):
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        cr.paint()
        cr.restore()
        return False

    def draw_shadow(self, cr, layout: dict) -> None:
        color = self.colors["dock_shadow"]
        red, green, blue, base_alpha = color
        x = layout["panel_x"]
        y = layout["panel_top"]
        width = layout["panel_w"]
        height = self.metrics["panel_h"]
        radius = min(18.0, height * 0.28)
        for step in range(10, 0, -1):
            spread = step * 1.25
            alpha = base_alpha * 0.16 * (1.0 - step / 11.0) ** 1.4
            if alpha <= 0.002:
                continue
            rounded_rect(
                cr,
                x - spread,
                y - spread * 0.35 + 2.0,
                width + spread * 2.0,
                height + spread * 0.9 + 2.0,
                radius + spread,
            )
            cr.set_source_rgba(red, green, blue, alpha)
            cr.fill()

    def on_dock_draw(self, _widget, cr):
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        cr.paint()
        cr.restore()

        if self.state == "hidden":
            return False

        layout = self.compute_layout(self.offset)
        if self.offset >= self.max_offset - 0.01:
            return False

        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
        self.draw_shadow(cr, layout)

        metrics = self.metrics
        radius = min(18.0, metrics["panel_h"] * 0.28)
        x = layout["panel_x"]
        y = layout["panel_top"]
        width = layout["panel_w"]
        height = metrics["panel_h"]

        rounded_rect(cr, x, y, width, height, radius)
        set_rgba(cr, self.colors["dock_background"])
        cr.fill_preserve()
        set_rgba(cr, self.colors["dock_border"])
        cr.set_line_width(1.2)
        cr.stroke()

        # A faint top highlight gives the floating panel a crisp Peel edge.
        cr.save()
        rounded_rect(cr, x + 1.0, y + 1.0, max(0.0, width - 2.0), height, radius)
        cr.clip()
        cr.move_to(x + radius, y + 1.4)
        cr.line_to(x + width - radius, y + 1.4)
        set_rgba(cr, self.colors["dock_highlight"])
        cr.set_line_width(1.0)
        cr.stroke()
        cr.restore()

        items = self.dock["items"]
        icon = self.icon_size
        hovered = self.hover_index if self.pointer_inside else None
        for entry in layout["entries"]:
            index = entry["index"]
            if index >= len(items):
                continue
            item = items[index]
            if item.get("type") == "separator":
                cx = entry["center"]
                top = layout["panel_top"] + metrics["top_pad"] + icon * 0.14
                bottom = layout["panel_bottom"] - metrics["bottom_pad"] - 1.0
                cr.set_line_width(1.0)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                set_rgba(cr, self.colors["dock_separator"])
                cr.move_to(cx, top)
                cr.line_to(cx, bottom)
                cr.stroke()
                continue

            scale = entry["scale"]
            draw_size = icon * scale
            ix = entry["center"] - draw_size / 2.0
            iy = layout["icon_bottom"] - draw_size

            if hovered == index:
                pad = max(4.0, icon * 0.11)
                radius_icon = max(8.0, icon * 0.24) * scale
                rounded_rect(
                    cr,
                    ix - pad,
                    iy - pad,
                    draw_size + 2 * pad,
                    draw_size + 2 * pad,
                    radius_icon,
                )
                set_rgba(cr, self.colors["dock_hover"])
                cr.fill_preserve()
                set_rgba(cr, self.colors["dock_hover_border"])
                cr.set_line_width(1.0)
                cr.stroke()

            pixbuf = self.icon_for_item(index)
            if pixbuf is not None:
                pbw = pixbuf.get_width()
                pbh = pixbuf.get_height()
                if pbw > 0 and pbh > 0:
                    cr.save()
                    cr.translate(ix, iy)
                    cr.scale(draw_size / pbw, draw_size / pbh)
                    Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0.0, 0.0)
                    try:
                        cr.get_source().set_filter(cairo.FILTER_GOOD)
                    except Exception:
                        pass
                    cr.rectangle(0.0, 0.0, pbw, pbh)
                    cr.fill()
                    cr.restore()
            else:
                rounded_rect(cr, ix, iy, draw_size, draw_size, max(8.0, icon * 0.22))
                set_rgba(cr, self.colors["dock_secondary"], 0.75)
                cr.fill()

            if self.dock["running_dots"] and self.item_matches.get(index):
                dot_radius = max(1.8, icon * 0.045)
                dot_x = entry["center"]
                dot_y = layout["panel_bottom"] - metrics["bottom_pad"] * 0.56
                cr.arc(dot_x, dot_y, dot_radius, 0.0, 2.0 * math.pi)
                set_rgba(cr, self.colors["dock_indicator"])
                cr.fill()

        self.update_input_region(layout)
        return False

    def update_input_region(self, layout: dict | None = None) -> None:
        if (
            self.dock_win is None
            or self.state == "hidden"
            or not self.dock_win.get_realized()
        ):
            return
        if layout is None:
            layout = self.compute_layout(self.offset)
        top = layout["panel_top"]
        for entry in layout["entries"]:
            index = entry["index"]
            if index >= len(self.dock["items"]):
                continue
            if self.dock["items"][index].get("type") != "separator":
                top = min(top, layout["icon_bottom"] - self.icon_size * entry["scale"])
        x = int(math.floor(layout["panel_x"] - 2.0))
        y = max(0, int(math.floor(top - 4.0)))
        width = int(math.ceil(layout["panel_w"] + 4.0))
        bottom = min(self.win_h, int(math.ceil(layout["panel_bottom"] + 2.0)))
        if width <= 0 or bottom <= y:
            return
        rect = (x, y, width, bottom - y)
        if rect == self.last_input_rect:
            return
        self.last_input_rect = rect
        try:
            region = cairo.Region(cairo.RectangleInt(*rect))
            self.dock_win.input_shape_combine_region(None)
            self.dock_win.input_shape_combine_region(region)
        except Exception:
            # Input shaping is an optimisation; never break drawing because of it.
            pass

    # ------------------------------------------------------------------
    # Pointer events
    # ------------------------------------------------------------------

    def on_dock_allocate(self, _widget, allocation) -> None:
        # Layer-shell should give us exactly the configured size; keep the
        # cached values honest if a compositor allocates a different one.
        if allocation.width > 0 and allocation.width != self.win_w:
            self.win_w = allocation.width
            self.left_margin = max(0, (self.monitor_width - self.win_w) // 2)

    def pointer_position(self, event) -> tuple[float, float]:
        return float(event.x), float(event.y)

    def on_dock_enter(self, _widget, event):
        if self.destroying:
            return False
        self.pointer_inside = True
        self.pointer_x, self.pointer_y = self.pointer_position(event)
        self.cancel_hide_timer()
        if self.dock["autohide"] and self.state in ("hidden", "hiding"):
            self.start_show()
        self.update_hover()
        self.ensure_animation()
        self.queue_draw()
        return False

    def on_dock_motion(self, _widget, event):
        if self.destroying:
            return False
        self.pointer_inside = True
        self.pointer_x, self.pointer_y = self.pointer_position(event)
        self.cancel_hide_timer()
        if self.dock["autohide"] and self.state in ("hidden", "hiding"):
            self.start_show()
        self.update_hover()
        self.ensure_animation()
        self.queue_draw()
        return False

    def on_dock_leave(self, _widget, event):
        if self.destroying:
            return False
        if event.detail in (
            Gdk.NotifyType.INFERIOR,
            Gdk.NotifyType.ANCESTOR,
        ):
            return False
        self.pointer_inside = False
        self.pointer_x = None
        self.pointer_y = None
        self.hover_index = None
        self.ensure_animation()
        if self.dock["autohide"] and not self.trigger_hovered:
            self.schedule_hide()
        self.queue_draw()
        return False

    def on_dock_button(self, _widget, event):
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 1:
            return False
        if self.state not in ("visible", "showing") or self.pointer_inside is False:
            return False
        layout = self.compute_layout(self.offset)
        index = self.hit_test(float(event.x), float(event.y), layout)
        if index is not None:
            self.activate_item(index)
            return True
        return False

    def on_trigger_enter(self, _widget, _event):
        if self.destroying:
            return False
        self.trigger_hovered = True
        self.cancel_hide_timer()
        if self.dock["autohide"] and self.state in ("hidden", "hiding"):
            self.start_show()
        return False

    def on_trigger_motion(self, _widget, _event):
        if self.destroying:
            return False
        self.trigger_hovered = True
        self.cancel_hide_timer()
        if self.dock["autohide"] and self.state in ("hidden", "hiding"):
            self.start_show()
        return False

    def on_trigger_leave(self, _widget, event):
        if self.destroying:
            return False
        if event.detail in (
            Gdk.NotifyType.INFERIOR,
            Gdk.NotifyType.ANCESTOR,
        ):
            return False
        self.trigger_hovered = False
        if self.dock["autohide"] and not self.pointer_inside and self.state not in ("hidden", "hiding"):
            self.schedule_hide()
        return False

    def on_trigger_button(self, _widget, _event):
        if self.destroying:
            return False
        self.cancel_hide_timer()
        if self.dock["autohide"] and self.state in ("hidden", "hiding"):
            self.start_show()
        return True

    # ------------------------------------------------------------------
    # Activation and launch
    # ------------------------------------------------------------------

    def activate_item(self, index: int) -> None:
        if index < 0 or index >= len(self.dock["items"]):
            return
        item = dict(self.dock["items"][index])
        if item.get("type") == "separator":
            return
        matches = list(self.item_matches.get(index, []))
        if item.get("type") == "app":
            if matches:
                client_id = matches[0].get("id")
                if isinstance(client_id, int):
                    threading.Thread(
                        target=self.focus_client_worker,
                        args=(client_id, item.get("id", "")),
                        daemon=True,
                    ).start()
                    return
            entry = self.entries.get(item.get("id", "")) or find_desktop_entry(
                item.get("id", ""), self.entries
            )
            if entry is None:
                log(f"desktop entry not found: {item.get('id')}")
                return
            self.launch_entry(entry)
        elif item.get("type") == "command":
            command = item.get("command") or ""
            if not command:
                return
            try:
                subprocess.Popen(
                    ["/bin/sh", "-c", command],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError as exc:
                log(f"custom command failed to start: {exc}")

    def focus_client_worker(self, client_id: int, desktop_id: str) -> None:
        client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            # The window disappeared between the click and the dispatch; bring
            # the application back instead of doing nothing.
            entry = self.entries.get(desktop_id)
            if entry is not None:
                GLib.idle_add(self.launch_entry_idle, entry)
            return
        if client.get("is_minimized"):
            was_floating = bool(client.get("is_floating"))
            self.mmsg_dispatch("focusid", client_id)
            if was_floating:
                self.mmsg_dispatch("toggleglobal", client_id)
            else:
                time.sleep(0.05)
                self.mmsg_dispatch("togglefloating", client_id)
        else:
            self.mmsg_dispatch("focusid", client_id)

    def launch_entry_idle(self, entry: DesktopEntry) -> bool:
        if self.running:
            self.launch_entry(entry)
        return False

    def launch_entry(self, entry: DesktopEntry) -> None:
        try:
            info = Gio.DesktopAppInfo.new_from_filename(str(entry.path))
            if info is not None:
                info.launch([], None)
                return
        except Exception as exc:  # noqa: BLE001 - fall back to gtk-launch
            log(f"GIO launch failed for {entry.id}: {exc}")
        gtk_launch = shutil.which("gtk-launch")
        if gtk_launch:
            try:
                subprocess.Popen(
                    [gtk_launch, entry.id],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return
            except OSError as exc:
                log(f"gtk-launch failed for {entry.id}: {exc}")
        log(f"could not launch {entry.id}")

    # ------------------------------------------------------------------
    # Reload and shutdown
    # ------------------------------------------------------------------

    def reload(self) -> None:
        if not self.running:
            return
        old_config = self.config
        self.load_config()
        self.load_theme()
        new_config = self.config
        if new_config != old_config:
            self.load_entries()
            self.icon_cache.clear()
            self.pixbuf_cache.clear()
            if not self.dock_win or self.monitor is None:
                self.build_windows()
            else:
                self.build_windows()
        else:
            self.queue_draw()

    def shutdown(self) -> None:
        if not self.running:
            return
        self.running = False
        self.cancel_hide_timer()
        self.stop_animation()
        self.stop_event.set()
        with self.watcher_lock:
            procs = list(self.watcher_procs)
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        self.destroy_windows()
        try:
            Gtk.main_quit()
        except Exception:
            pass

    def signal_quit(self):
        GLib.idle_add(self.shutdown_idle)
        return False

    def shutdown_idle(self) -> bool:
        if self.running:
            self.shutdown()
        return False

    def signal_reload(self):
        if self.running:
            self.reload()
        return True

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> bool:
        if not GtkLayerShell.is_supported():
            log("gtk-layer-shell is not supported by this compositor")
            return False
        self.display = Gdk.Display.get_default()
        if self.display is None:
            log("no Wayland display is available")
            return False
        self.load_config()
        self.load_theme()
        self.load_entries()
        self.initial_state()
        self.ready = False
        if not self.build_windows():
            return False
        self.ready = True
        try:
            self.display.connect("monitor-added", lambda *_: self.schedule_monitor_check())
            self.display.connect("monitor-removed", lambda *_: self.schedule_monitor_check())
        except Exception:
            pass

        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.signal_quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self.signal_quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGHUP, self.signal_reload)
        self.start_watchers()
        return True


def main(argv: list[str] | None = None) -> int:
    del argv
    dock = PeelDock()
    if not dock.start():
        return 1
    Gtk.main()
    dock.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Peel dock application composition and entry point."""

from __future__ import annotations

import subprocess
import threading

from gi.repository import GdkPixbuf, Gtk

from peelgen.dock_entries import DesktopEntry

from .actions import ActionsMixin
from .animation import AnimationMixin
from .config import normalize_config
from .lifecycle import LifecycleMixin
from .loaders import LoadersMixin
from .mango import MangoMixin
from .pointer import PointerMixin
from .render import RenderMixin
from .windows import WindowsMixin


class PeelDock(
    LoadersMixin,
    MangoMixin,
    RenderMixin,
    WindowsMixin,
    AnimationMixin,
    PointerMixin,
    ActionsMixin,
    LifecycleMixin,
):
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
        self.reveal_timer_id = None
        self.anim_id = None
        self.last_tick = 0.0
        self.last_input_rect = None
        self.destroying = False

        self.stop_event = threading.Event()
        self.watcher_lock = threading.Lock()
        self.watcher_procs: list[subprocess.Popen] = []
        self.watcher_threads: list[threading.Thread] = []
        self.logged_missing_mmsg = False


def main(argv: list[str] | None = None) -> int:
    del argv
    dock = PeelDock()
    if not dock.start():
        return 1
    Gtk.main()
    dock.shutdown()
    return 0

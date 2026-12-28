"""Peel dock application composition and entry point."""

from __future__ import annotations

import subprocess
import threading

from gi.repository import GdkPixbuf, Gtk

from peelgen.dock_entries import DesktopEntry

from .actions import ActionsMixin
from .context_menu import ContextMenuMixin
from .config import normalize_config
from .lifecycle import LifecycleMixin
from .loaders import LoadersMixin
from .mango import MangoMixin
from .panel import DockPanel
from .previews import PreviewMixin


class PeelDock(
    LoadersMixin,
    MangoMixin,
    ActionsMixin,
    ContextMenuMixin,
    PreviewMixin,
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
        self.focused_client_id: int | None = None
        self.item_matches: dict[int, list[dict]] = {}
        self.client_icons: dict[str, str] = {}
        self.active_tags: dict[str, frozenset[int]] = {}
        self.monitor_tag_indices: dict[str, tuple[int, ...]] = {}
        self.tag_signature = None
        self.remembered_client_tags: dict[int, tuple[int, ...]] = {}
        self.menu_win = None
        self.menu_closer = None
        self.menu_client_id: int | None = None
        self.menu_data: dict | None = None
        self.menu_from_preview = False
        self.preview_pointer_inside = False
        self.preview_win = None
        self.preview_area = None
        self.preview_panel = None
        self.preview_identity = None
        self.preview_clients: list[dict] = []
        self.preview_pixbufs: dict = {}
        self.preview_unavailable: set[int] = set()
        self.preview_layout = None
        self.preview_hover = None
        self.preview_close_timer_id = None
        self.preview_refresh_timer_id = None
        self.preview_focus_timer_id = None
        self.preview_focus_client_id = None
        self.preview_generation = 0
        self.preview_left = 0
        self.preview_bottom = 0
        self.preview_width = 0
        self.preview_height = 0
        self.preview_monitor_w = 1920
        self.preview_monitor_h = 1080
        self.thumbnail_cache: dict[int, tuple] = {}
        self.thumbnail_loading: set[int] = set()
        self.monitors: dict[str, dict] = {}
        self.monitor_signature = None
        self.active_monitor: str | None = None
        self.focused_monitor: str | None = None

        self.display = None
        self.monitor_check_id = None
        self.monitor_retry_id = None
        self.panels: dict[tuple, DockPanel] = {}

        self.stop_event = threading.Event()
        self.pin_lock = threading.Lock()
        self.watcher_lock = threading.Lock()
        self.watcher_procs: list[subprocess.Popen] = []
        self.watcher_threads: list[threading.Thread] = []
        self.logged_missing_mmsg = False

    def queue_draw(self) -> None:
        for panel in list(self.panels.values()):
            panel.queue_draw()

    def rebuild_panels(self) -> bool:
        """Recreate every panel after dock config or desktop entries change."""
        if not self.running:
            return False
        for panel in list(self.panels.values()):
            panel.destroy()
        self.panels.clear()
        return self.sync_panels()

    def sync_panels(self) -> bool:
        """Match the live set of layer-shell panels to the configured targets."""
        if not self.running:
            return False
        targets = self.resolve_monitors()
        wanted: dict[tuple, object] = {}
        for monitor, key in targets:
            wanted[key] = monitor

        for key in list(self.panels):
            if key not in wanted:
                self.panels.pop(key).destroy()

        built = 0
        for key, monitor in wanted.items():
            panel = self.panels.get(key)
            if panel is not None and panel.monitor is not monitor:
                panel.destroy()
                panel = None
            if panel is None:
                panel = DockPanel(self, monitor, key)
                self.panels[key] = panel
                panel.build()
            built += 1
        if built == 0:
            from .config import log

            log("no monitor is available yet")
        return built > 0


def main(argv: list[str] | None = None) -> int:
    del argv
    dock = PeelDock()
    if not dock.start():
        return 1
    Gtk.main()
    dock.shutdown()
    return 0

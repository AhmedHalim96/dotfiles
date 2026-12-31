"""The Peel Settings window and its apply pipeline."""

from __future__ import annotations

import copy
import json
import shutil
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

import gen_config as gen
import wallpaper as wp
from peelgen import bar_runtime, notify_runtime
from peelgen.settings_pages import SETTINGS_PAGES

from .common import (
    APP_ICON_NAME,
    DIRTY_SECTIONS,
    GEN_SCRIPT,
    LAUNCHER,
    PRESETS_DIR,
    run,
)
from .eww import (
    acquire_apply_lock,
    eww_binary,
    file_revision,
    ping_eww,
    release_apply_lock,
    restart_bar,
    stop_bar,
)
from .integrations import (
    apply_copyq_theme,
    apply_dock,
    apply_gtk,
    apply_gtklock,
    apply_neovim_theme,
    floorp_running,
    reload_dock,
    reload_mango,
    reload_swaync,
    restart_strata,
    system_sync_installed,
    validate_generated,
)
from .pages import (
    AppearancePageMixin,
    AppsPageMixin,
    BarPageMixin,
    CommandsPageMixin,
    DisplaysPageMixin,
    DockPageMixin,
    DroidCamPageMixin,
    HardwarePageMixin,
    LauncherPageMixin,
    MangoPageMixin,
    NotificationsPageMixin,
    PackagesPageMixin,
    SystemPageMixin,
    WallpaperPageMixin,
)
from .widgets import ColorRow, NumberRow, TextRow
from .window_apply import _WindowApplyMixin
from .window_pages import _WindowPagesMixin
from .window_ui import _AnimatedCollapsible, _WindowUIMixin


class PeelSettingsWindow(
    _WindowUIMixin,
    _WindowPagesMixin,
    _WindowApplyMixin,
    AppearancePageMixin,
    BarPageMixin,
    MangoPageMixin,
    NotificationsPageMixin,
    DisplaysPageMixin,
    AppsPageMixin,
    LauncherPageMixin,
    CommandsPageMixin,
    DroidCamPageMixin,
    DockPageMixin,
    WallpaperPageMixin,
    SystemPageMixin,
    HardwarePageMixin,
    PackagesPageMixin,
    Adw.ApplicationWindow,
):
    def __init__(self, app: Gtk.Application, settings_path: Path):
        super().__init__(application=app, title="Peel Settings")
        self.set_icon_name(APP_ICON_NAME)
        self.set_default_size(1040, 840)
        self.settings_path = settings_path
        self.presets = self.load_presets()
        self.dirty = {key: False for key in DIRTY_SECTIONS}
        self.color_rows: dict[str, ColorRow] = {}
        self.number_rows: dict[str, NumberRow] = {}
        self.layouts: list[dict[str, list[str]]] = []
        self.layout_monitor_index = 0
        self.layout_columns: dict[str, Gtk.ListBox] = {}
        self.layout_empty_labels: dict[str, Gtk.Label] = {}
        self._layout_guard = False
        self._layout_render_pending = False
        self.mango_color_rows: dict[str, ColorRow] = {}
        self.mango_number_rows: dict[str, NumberRow] = {}
        self.mango_switch_rows: dict[str, Adw.SwitchRow] = {}
        self.kitty_number_rows: dict[str, NumberRow] = {}
        self.kitty_text_rows: dict[str, TextRow] = {}
        self.settings = gen.load_settings(self.settings_path)
        self.saved_text = json.dumps(self.settings, indent=2) + "\n"
        self.wallpaper_path = wp.read_variety_wallpaper()

        self.connect("close-request", self._on_close_request)
        self._install_app_css()
        self.build_ui()
        self.populate(self.settings)

    def _on_close_request(self, *_args):
        self._shutdown_commands()
        self._shutdown_droidcam()
        return False

    # ---- data ---------------------------------------------------------
    @staticmethod
    def load_presets() -> list[dict]:
        presets = []
        if PRESETS_DIR.exists():
            for path in sorted(PRESETS_DIR.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(data.get("colors"), dict):
                    presets.append(data)
        return presets

    def mark_dirty(self, section: str):
        self.dirty[section] = True
        self.apply_button.add_css_class("suggested-action")

"""Launcher window creation, placement and sizing."""

from __future__ import annotations

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell, Pango  # noqa: E402

from .layout import placement_margins, resolve_placement  # noqa: E402
from . import options as launcher_options  # noqa: E402
from .options import LauncherOptions, UsageError  # noqa: E402

from .ui_common import (  # noqa: E402
    APP_ID,
    DEFAULT_CONFIG,
    DEFAULT_STYLE,
    DEFAULT_LAUNCHER,
    FALLBACK_CSS,
    ROW_HEIGHT,
    DMENU_ROW_HEIGHT,
    RESULT_BATCH_SIZE,
    PANEL_CHROME_ALLOWANCE,
    PANEL_BOTTOM_MARGIN,
    _css_escape,
    configure_password_entry,
    font_override_css,
    _ANCHOR_ALIGN,
    load_launcher_config,
    _connector,
    _mmsg_socket_cursor_monitor,
    cursor_monitor_name,
)


class _LauncherWindowMixin:
    def show_launcher(self) -> None:
        if not Gtk4LayerShell.is_supported():
            print("peel-launcher: layer shell is not supported", file=sys.stderr)
            self.quit()
            return
        if self.window is not None and not self.service_mode:
            self.window.destroy()
            self.window = None
        self._entries_loaded = False
        self._arm_pointer_guard()
        self._clear_result_rows()
        self.results = []
        self.selected_index = 0
        if self._load_source_id is not None:
            GLib.source_remove(self._load_source_id)
            self._load_source_id = None
        monitor, monitor_w, monitor_h = self._monitor_and_size()
        if self.window is None:
            self._create_window()
        self._configure_window(
            monitor, monitor_w, monitor_h, _connector(monitor)
        )
        assert self.window is not None
        self.window.present()
        if self.entry is not None:
            self.entry.grab_focus()
        # Let GTK paint the prompt first, matching fuzzel's perceived startup:
        # the window appears immediately and rows populate on the next idle.
        self._load_source_id = GLib.idle_add(self._begin_load_entries)

    def _placement_for(self, monitor_name: str) -> dict:
        """Return configured placement, including a per-monitor override."""
        return resolve_placement(self.config, monitor_name)

    def _layout_margins(
        self, monitor_h: int, monitor_name: str = ""
    ) -> tuple[Gtk.Align, Gtk.Align, int, int, int, int]:
        if self.options.layout_explicit:
            anchor = self.options.anchor or "center"
            x_margin = max(0, int(self.options.x_margin))
            y_margin = max(0, int(self.options.y_margin))
        else:
            placement = self._placement_for(monitor_name)
            anchor = placement["anchor"]
            x_margin = placement["x_margin"]
            y_margin = placement["y_margin"]
        halign, valign = _ANCHOR_ALIGN[anchor]
        margin_start, margin_end, margin_top, margin_bottom = (
            placement_margins(
                {
                    "anchor": anchor,
                    "x_margin": x_margin,
                    "y_margin": y_margin,
                }
            )
        )
        return (
            halign,
            valign,
            margin_start,
            margin_end,
            margin_top,
            margin_bottom,
        )

    def _create_window(self) -> None:
        window = Gtk.Window()
        window.set_decorated(False)
        window.set_resizable(False)
        window.add_css_class("peel-launcher-window")
        Gtk4LayerShell.init_for_window(window)
        Gtk4LayerShell.set_exclusive_zone(window, 0)
        Gtk4LayerShell.set_keyboard_mode(
            window, Gtk4LayerShell.KeyboardMode.EXCLUSIVE
        )
        for edge in (
            Gtk4LayerShell.Edge.LEFT,
            Gtk4LayerShell.Edge.RIGHT,
            Gtk4LayerShell.Edge.TOP,
            Gtk4LayerShell.Edge.BOTTOM,
        ):
            Gtk4LayerShell.set_anchor(window, edge, True)
            Gtk4LayerShell.set_margin(window, edge, 0)

        overlay = Gtk.Overlay()
        overlay.set_hexpand(True)
        overlay.set_vexpand(True)
        background = Gtk.Box()
        background.set_hexpand(True)
        background.set_vexpand(True)
        bg_click = Gtk.GestureClick()
        bg_click.set_button(0)
        bg_click.connect("pressed", lambda *_args: self._cancel())
        background.add_controller(bg_click)
        overlay.set_child(background)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.add_css_class("peel-launcher-panel")
        self.panel = panel

        search_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8
        )
        prompt = Gtk.Label()
        prompt.add_css_class("peel-launcher-prompt")
        prompt.set_valign(Gtk.Align.CENTER)
        self.prompt_label = prompt
        entry = Gtk.Entry()
        entry.add_css_class("peel-launcher-entry")
        entry.set_hexpand(True)
        entry.set_has_frame(False)
        entry.connect("changed", lambda *_: self._refresh_results())
        entry.connect("activate", lambda *_: self._launch_selected())
        self.entry = entry
        search_row.append(prompt)
        search_row.append(entry)
        panel.append(search_row)
        self.search_row = search_row

        separator = Gtk.Box()
        separator.add_css_class("peel-launcher-separator")
        self.separator = separator
        panel.append(separator)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_overlay_scrolling(False)
        scroller.set_hexpand(True)
        scroller.add_css_class("peel-launcher-scroll")
        scroller.get_vadjustment().connect(
            "value-changed", self._on_scroll_changed
        )
        listbox = Gtk.ListBox()
        listbox.add_css_class("peel-launcher-list")
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.set_activate_on_single_click(True)
        listbox.connect("row-activated", self._on_row_activated)
        scroller.set_child(listbox)
        panel.append(scroller)
        self.scroller = scroller
        self.listbox = listbox

        empty_label = Gtk.Label(label="No applications found")
        empty_label.add_css_class("peel-launcher-empty")
        empty_label.set_visible(False)
        panel.append(empty_label)
        self.empty_label = empty_label

        footer = Gtk.Label()
        footer.add_css_class("peel-launcher-footer")
        footer.set_xalign(0.0)
        self.footer_label = footer
        panel.append(footer)

        overlay.add_overlay(panel)

        key = Gtk.EventControllerKey()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self._on_key_pressed)
        window.add_controller(key)
        window.connect("map", self._on_window_mapped)
        window.connect("close-request", self._on_close_request)

        window.set_child(overlay)
        self.window = window

    def _on_close_request(self, *_args) -> bool:
        if self.window is not None and (
            self.service_mode or self.window.get_visible()
        ):
            self._cancel()
            return True
        return False

    def _configure_window(
        self, monitor, monitor_w: int, monitor_h: int, monitor_name: str = ""
    ) -> None:
        window = self.window
        panel = self.panel
        prompt = self.prompt_label
        entry = self.entry
        separator = self.separator
        footer = self.footer_label
        scroller = self.scroller
        empty_label = self.empty_label
        search_row = self.search_row
        if (
            window is None
            or panel is None
            or prompt is None
            or entry is None
            or separator is None
            or footer is None
            or scroller is None
            or empty_label is None
            or search_row is None
        ):
            return
        window.set_default_size(max(1, monitor_w), max(1, monitor_h))
        try:
            Gtk4LayerShell.set_namespace(
                window, self.options.namespace or "peel-launcher"
            )
        except Exception:  # noqa: BLE001 - namespace is fixed after realize on some builds
            pass
        layer = (
            Gtk4LayerShell.Layer.TOP
            if self.options.layer == "top"
            else Gtk4LayerShell.Layer.OVERLAY
        )
        try:
            Gtk4LayerShell.set_layer(window, layer)
        except Exception:  # noqa: BLE001
            pass
        if monitor is not None:
            try:
                Gtk4LayerShell.set_monitor(window, monitor)
            except Exception:  # noqa: BLE001
                pass

        width = max(300, min(int(self.config.get("width", 560)), monitor_w - 32))
        halign, valign, margin_start, margin_end, margin_top, margin_bottom = (
            self._layout_margins(monitor_h, monitor_name)
        )
        panel.set_size_request(width, -1)
        panel.set_halign(halign)
        panel.set_valign(valign)
        panel.set_margin_top(margin_top)
        panel.set_margin_bottom(margin_bottom)
        panel.set_margin_start(margin_start)
        panel.set_margin_end(margin_end)

        try:
            configured_lines = max(0, int(self.config.get("lines", 12)))
        except (TypeError, ValueError):
            configured_lines = 12
        self._configured_lines = configured_lines
        self._visible_lines = configured_lines
        self._vertical_available = max(
            1,
            monitor_h
            - margin_top
            - margin_bottom
            - PANEL_BOTTOM_MARGIN,
        )

        prompt.set_label(launcher_options.initial_prompt(self.options))
        prompt.set_visible(not self.options.hide_prompt)
        entry.set_placeholder_text(
            launcher_options.initial_placeholder(self.options)
        )
        entry.set_text(self.options.search or "")
        configure_password_entry(entry, self.options.password)

        list_enabled = configured_lines > 0
        separator.set_visible(list_enabled)
        footer.set_label(
            "Enter select  ·  ↑↓ navigate  ·  Esc cancel"
            if self.options.mode == "dmenu"
            else "Enter launch  ·  ↑↓ select  ·  Esc close"
        )
        footer.set_visible(list_enabled)
        empty_label.set_visible(False)
        scroller.set_visible(list_enabled)

        row_estimate = self._row_height_estimate()
        chrome_height = 0
        measured_chrome = False
        for child in (search_row, separator, footer):
            if not child.get_visible():
                continue
            _minimum, natural, _minimum_base, _natural_base = child.measure(
                Gtk.Orientation.VERTICAL, width
            )
            if natural > 0:
                measured_chrome = True
                chrome_height += int(natural)
        if not measured_chrome:
            chrome_height = PANEL_CHROME_ALLOWANCE
        if configured_lines <= 0:
            list_height = 0
        else:
            available = max(
                row_estimate, self._vertical_available - chrome_height
            )
            visible_lines = max(
                1, min(configured_lines, int(available // row_estimate))
            )
            self._visible_lines = visible_lines
            list_height = visible_lines * row_estimate
        scroller.set_min_content_height(-1)
        scroller.set_max_content_height(max(1, int(list_height)))
        if configured_lines > 0 and list_height > 0:
            # Reserve the fitted list area during the first frame so the
            # window opens at its final size before rows are populated.
            scroller.set_min_content_height(max(1, int(list_height)))
        scroller.get_vadjustment().set_value(0.0)

    def _on_window_mapped(self, *_args) -> None:
        # Fit synchronously on map so the first painted frame uses the real
        # panel chrome height, then keep an idle pass for late style updates.
        self._fit_list_height()
        GLib.idle_add(self._fit_list_height)

    def _icon_size(self) -> int:
        try:
            value = int(self.config.get("icon_size", 30))
        except (TypeError, ValueError):
            value = 30
        return max(16, min(64, value))

    def _icon_position(self) -> str:
        value = str(self.config.get("icon_position") or "left").strip().lower()
        return value if value in ("left", "right", "hidden") else "left"

    def _row_height_estimate(self) -> int:
        if self.options.mode == "dmenu":
            has_icons = any(
                bool(getattr(entry, "icon", ""))
                for entry in self.dmenu_entries
            )
            if (
                not has_icons
                or self._icon_position() == "hidden"
                or self.options.no_icons
            ):
                return DMENU_ROW_HEIGHT
            return max(DMENU_ROW_HEIGHT, self._icon_size() + 14)
        if self._icon_position() == "hidden" or self.options.no_icons:
            return ROW_HEIGHT
        return max(ROW_HEIGHT, self._icon_size() + 14)

    def _fit_list_height(self) -> bool:
        """Size the result list from the real row/chrome heights on this output.

        ``lines`` is an upper bound. The list may occupy only the logical
        monitor height left over after the launcher header/footer and safe
        margins, so fractional scaling cannot push the panel off-screen.
        """
        panel = self.panel
        scroller = self.scroller
        listbox = self.listbox
        if panel is None or scroller is None or listbox is None:
            return False
        if self._configured_lines <= 0:
            return False
        if not panel.get_mapped() or panel.get_height() <= 0:
            return False

        row_step = 0.0
        if self.rows:
            # Rows can differ by whether they have a subtitle, so size the
            # list for the tallest currently loaded row. Using the first two
            # rows could underestimate the height and cause spurious jumps
            # when a later row has a comment/description.
            for row in self.rows:
                _min_height, natural, _min_base, _nat_base = (
                    row.measure(Gtk.Orientation.VERTICAL, -1)
                )
                if natural > row_step:
                    row_step = float(natural)
            if row_step <= 0:
                _ok, bounds = self.rows[0].compute_bounds(listbox)
                if bounds.size.height > 0:
                    row_step = float(bounds.size.height)
        if row_step <= 0:
            row_step = float(self._row_height_estimate())

        chrome = max(0.0, float(panel.get_height() - scroller.get_height()))
        available = max(
            row_step,
            self._vertical_available - chrome,
        )
        visible_lines = max(
            1, min(self._configured_lines, int(available // row_step))
        )
        self._visible_lines = visible_lines
        limit = max(1, int(round(visible_lines * row_step)))
        if scroller.get_max_content_height() != limit:
            scroller.set_max_content_height(limit)
        if not self._entries_loaded:
            # Keep the reserved height in sync with the fitted height so the
            # panel does not jump when rows arrive.
            scroller.set_min_content_height(limit)
        return False

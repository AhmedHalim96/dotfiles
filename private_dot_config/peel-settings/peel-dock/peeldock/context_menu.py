"""Cursor context menu for dock client icons (traditional vertical GTK menu)."""

from __future__ import annotations

from pathlib import Path

import cairo
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell, Pango

from peelgen.dock_clients import (
    client_context_data,
    client_context_menu_sections,
)

from .windows import create_layer_window


MENU_PAD = 8
MENU_GAP = 4
MENU_MARGIN = 14
MENU_ICON_SIZE = 28
MAIN_MENU_MIN_WIDTH = 220
SUBMENU_MIN_WIDTH = 164


class ContextMenuMixin:
    @property
    def context_menu_open(self) -> bool:
        return getattr(self, "menu_win", None) is not None

    def tag_indices_for(self, monitor_name: str) -> tuple[int, ...]:
        indices = getattr(self, "monitor_tag_indices", {}).get(monitor_name)
        if indices:
            return tuple(indices)
        source = getattr(self, "monitors", {}).get(monitor_name) or {}
        tags = source.get("tags") if isinstance(source, dict) else None
        parsed: list[int] = []
        if isinstance(tags, list):
            for tag in tags:
                if not isinstance(tag, dict):
                    continue
                try:
                    index = int(tag.get("index"))
                except (TypeError, ValueError):
                    continue
                if index > 0 and index not in parsed:
                    parsed.append(index)
        if parsed:
            return tuple(sorted(parsed))
        try:
            count = int(source.get("tag_num") or 0) if isinstance(source, dict) else 0
        except (TypeError, ValueError):
            count = 0
        return tuple(range(1, count + 1))

    def grouped_windows_for_client(self, client_id: int) -> list[dict]:
        """Return the dock item's grouped windows containing ``client_id``."""
        for panel in list(getattr(self, "panels", {}).values()):
            try:
                items = panel.items()
            except Exception:
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                windows = item.get("windows")
                if not isinstance(windows, list):
                    continue
                for window in windows:
                    if not isinstance(window, dict):
                        continue
                    window_id = window.get("client_id", window.get("id"))
                    if (
                        isinstance(window_id, int)
                        and not isinstance(window_id, bool)
                        and window_id == client_id
                    ):
                        return [dict(entry) for entry in windows if isinstance(entry, dict)]
        return []

    def context_menu_data_for_client(
        self, client_id: int, from_preview: bool = False
    ) -> dict | None:
        client = self.clients.get(client_id)
        if not isinstance(client, dict):
            return None
        monitor_name = str(client.get("monitor") or "")
        remembered = getattr(self, "remembered_client_tags", {}).get(client_id)
        entry = None
        desktop_id = self.desktop_id_for_client(client)
        if desktop_id:
            entry = self.entries.get(desktop_id)
        pinned = False
        try:
            pinned = bool(self.client_is_pinned(client))
        except Exception:
            pinned = False
        return client_context_data(
            client,
            icon=self.client_icon_name(client.get("appid")),
            tag_indices=self.tag_indices_for(monitor_name),
            monitor_names=list(self.monitors.keys()),
            remembered_tags=remembered,
            entry=entry,
            windows=self.grouped_windows_for_client(client_id),
            pinned=pinned,
            from_preview=from_preview,
        )

    def _load_menu_icon(self, icon_name: str, pixel: int = MENU_ICON_SIZE):
        clean = str(icon_name or "").strip() or "application-x-executable"
        key = (clean, pixel)
        if key in self.pixbuf_cache:
            return self.pixbuf_cache[key]
        pixbuf = None
        if clean.startswith(("/", "~")):
            path = Path(clean).expanduser()
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(
                    str(path), pixel, pixel
                )
            except GLib.Error:
                pixbuf = None
        else:
            info = self.icon_theme.lookup_icon(
                clean, pixel, Gtk.IconLookupFlags.FORCE_SIZE
            )
            if info is not None:
                try:
                    pixbuf = info.load_icon()
                except GLib.Error:
                    pixbuf = None
        if pixbuf is None and clean != "application-x-executable":
            info = self.icon_theme.lookup_icon(
                "application-x-executable",
                pixel,
                Gtk.IconLookupFlags.FORCE_SIZE,
            )
            if info is not None:
                try:
                    pixbuf = info.load_icon()
                except GLib.Error:
                    pixbuf = None
        if pixbuf is not None and (
            pixbuf.get_width() != pixel or pixbuf.get_height() != pixel
        ):
            pixbuf = pixbuf.scale_simple(
                pixel, pixel, GdkPixbuf.InterpType.BILINEAR
            )
        self.pixbuf_cache[key] = pixbuf
        return pixbuf

    def _menu_label(
        self,
        text: str,
        *classes: str,
        max_chars: int | None = None,
        ellipsize: bool = False,
        tooltip: str | None = None,
    ) -> Gtk.Label:
        label = Gtk.Label(label=text)
        label.set_xalign(0.0)
        if ellipsize:
            label.set_ellipsize(Pango.EllipsizeMode.END)
        if max_chars is not None:
            label.set_max_width_chars(max_chars)
        if tooltip:
            label.set_tooltip_text(tooltip)
        context = label.get_style_context()
        for name in classes:
            context.add_class(name)
        return label

    def _menu_item(self, spec: dict) -> Gtk.Button:
        button = Gtk.Button()
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_can_focus(False)
        style = button.get_style_context()
        style.add_class("peel-menu-item")
        if spec.get("active"):
            style.add_class("active")
        if spec.get("danger"):
            style.add_class("danger")
        if spec.get("submenu"):
            style.add_class("submenu")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        symbol_slot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        symbol_slot.set_size_request(14, 14)
        if spec.get("active"):
            check = Gtk.Label(label="✓")
            check.set_valign(Gtk.Align.CENTER)
            check.get_style_context().add_class("peel-menu-check")
            symbol_slot.pack_start(check, True, True, 0)
        row.pack_start(symbol_slot, False, False, 0)

        label = self._menu_label(
            str(spec.get("label") or ""),
            "peel-menu-item-label",
            max_chars=30,
            ellipsize=True,
        )
        label.set_hexpand(True)
        row.pack_start(label, True, True, 0)

        if spec.get("submenu"):
            arrow = Gtk.Label(label="▸")
            arrow.set_valign(Gtk.Align.CENTER)
            arrow.get_style_context().add_class("peel-menu-arrow")
            row.pack_start(arrow, False, False, 0)

        button.add(row)
        return button

    def _add_menu_divider(self, box: Gtk.Box) -> None:
        divider = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        divider.get_style_context().add_class("peel-menu-divider")
        box.pack_start(divider, False, False, 0)

    def _build_context_menu_content(self, data: dict) -> Gtk.Box:
        self.menu_rows = {}
        self.menu_submenu_specs = {}
        self.menu_submenus = {}
        self.menu_active_submenu = None

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        style = content.get_style_context()
        style.add_class("peel-menu")
        style.add_class("peel-menu-main")
        content.set_size_request(MAIN_MENU_MIN_WIDTH, -1)

        # ---- header ---------------------------------------------------
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.get_style_context().add_class("peel-menu-header")
        icon = Gtk.Image()
        pixbuf = self._load_menu_icon(data.get("icon"), MENU_ICON_SIZE)
        if pixbuf is not None:
            icon.set_from_pixbuf(pixbuf)
        else:
            icon.set_from_icon_name(
                "application-x-executable", Gtk.IconSize.DIALOG
            )
        icon.set_valign(Gtk.Align.CENTER)
        icon.get_style_context().add_class("peel-menu-icon")
        header.pack_start(icon, False, False, 0)

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title_box.pack_start(
            self._menu_label(
                data.get("title", ""),
                "peel-menu-title",
                max_chars=26,
                ellipsize=True,
                tooltip=data.get("title", ""),
            ),
            False,
            False,
            0,
        )
        subtitle = str(data.get("appid") or "")
        try:
            window_count = int(data.get("window_count") or 0)
        except (TypeError, ValueError):
            window_count = 0
        if window_count > 1:
            subtitle = (
                f"{subtitle} · {window_count} windows"
                if subtitle
                else f"{window_count} windows"
            )
        title_box.pack_start(
            self._menu_label(
                subtitle,
                "peel-menu-sub",
                max_chars=26,
                ellipsize=True,
            ),
            False,
            False,
            0,
        )
        header.pack_start(title_box, True, True, 0)
        content.pack_start(header, False, False, 0)
        self._add_menu_divider(content)

        def pack_item(spec: dict) -> None:
            button = self._menu_item(spec)
            key = spec.get("submenu")
            if key:
                self.menu_rows[key] = button
                button.connect("enter-notify-event", self._on_main_row_enter, key)
                button.connect("clicked", self._on_submenu_button_clicked, key)
            else:
                button.connect("enter-notify-event", self._on_main_row_enter, None)
                button.connect(
                    "clicked",
                    self._on_context_menu_action,
                    str(spec.get("action") or ""),
                    str(spec.get("argument") or ""),
                )
            content.pack_start(button, False, False, 0)

        # ---- vertical menu sections ----------------------------------
        for section in client_context_menu_sections(data):
            if section.get("separator"):
                self._add_menu_divider(content)
                continue
            key = section.get("submenu")
            if key:
                self.menu_submenu_specs[key] = list(section.get("items") or [])
            pack_item(section)

        return content

    def _build_submenu_content(self, specs: list[dict]) -> Gtk.Box:
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        style = content.get_style_context()
        style.add_class("peel-menu")
        style.add_class("peel-menu-submenu")
        content.set_size_request(SUBMENU_MIN_WIDTH, -1)
        for spec in specs:
            if spec.get("separator"):
                self._add_menu_divider(content)
                continue
            button = self._menu_item(spec)
            button.connect(
                "clicked",
                self._on_context_menu_action,
                str(spec.get("action") or ""),
                str(spec.get("argument") or ""),
            )
            content.pack_start(button, False, False, 0)
        return content

    # ------------------------------------------------------------------
    # Vertical submenu popups
    # ------------------------------------------------------------------

    def _on_main_row_enter(self, _widget, _event, key) -> bool:
        if key:
            self._open_submenu(key)
        else:
            self._close_submenu()
        return False

    def _on_submenu_button_clicked(self, _button, key: str) -> None:
        self._open_submenu(key)

    def _close_submenu(self) -> None:
        key = getattr(self, "menu_active_submenu", None)
        if not key:
            return
        row = (getattr(self, "menu_rows", None) or {}).get(key)
        if row is not None:
            row.get_style_context().remove_class("open")
        entry = (getattr(self, "menu_submenus", None) or {}).pop(key, None)
        if entry:
            win = entry.get("win")
            if win is not None:
                try:
                    win.hide()
                    win.destroy()
                except Exception:
                    pass
        self.menu_active_submenu = None

    def _open_submenu(self, key: str) -> None:
        if (
            getattr(self, "menu_active_submenu", None) == key
            and key in (getattr(self, "menu_submenus", None) or {})
        ):
            return
        self._close_submenu()
        specs = (getattr(self, "menu_submenu_specs", None) or {}).get(key)
        row = (getattr(self, "menu_rows", None) or {}).get(key)
        monitor = getattr(self, "menu_monitor", None)
        if not specs or row is None or monitor is None:
            return
        if getattr(self, "menu_win", None) is None:
            return

        content = self._build_submenu_content(specs)
        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.set_border_width(MENU_PAD)
        wrapper.pack_start(content, True, True, 0)
        content.show_all()
        try:
            _min_w, natural_w = content.get_preferred_width()
            _min_h, natural_h = content.get_preferred_height()
        except Exception:
            natural_w, natural_h = SUBMENU_MIN_WIDTH, 160
        inner_w = max(SUBMENU_MIN_WIDTH, int(round(natural_w)))
        inner_h = max(1, int(round(natural_h)))

        try:
            alloc = row.get_allocation()
            row_y = float(alloc.y)
        except Exception:
            row_y = 0.0

        monitor_w = float(getattr(self, "menu_monitor_w", 1920) or 1920)
        monitor_h = float(getattr(self, "menu_monitor_h", 1080) or 1080)
        main_visual_left = float(getattr(self, "menu_left", 0)) + MENU_PAD
        main_visual_right = main_visual_left + float(
            getattr(self, "menu_inner_w", MAIN_MENU_MIN_WIDTH)
        )
        if main_visual_right + inner_w <= monitor_w - MENU_MARGIN:
            visual_left = main_visual_right
        else:
            visual_left = main_visual_left - inner_w
        visual_left = self._clamp(
            visual_left,
            float(MENU_MARGIN),
            max(float(MENU_MARGIN), monitor_w - MENU_MARGIN - inner_w),
        )
        visual_top = (
            float(getattr(self, "menu_top", 0)) + MENU_PAD + row_y
        )
        visual_top = self._clamp(
            visual_top,
            float(MENU_MARGIN),
            max(float(MENU_MARGIN), monitor_h - MENU_MARGIN - inner_h),
        )
        sub_left = max(0, int(round(visual_left - MENU_PAD)))
        sub_top = max(0, int(round(visual_top - MENU_PAD)))

        sub_win = create_layer_window(
            monitor,
            "peel-dock-submenu",
            "Peel dock submenu",
            layer=GtkLayerShell.Layer.OVERLAY,
        )
        GtkLayerShell.set_anchor(sub_win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(sub_win, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_margin(sub_win, GtkLayerShell.Edge.LEFT, sub_left)
        GtkLayerShell.set_margin(sub_win, GtkLayerShell.Edge.TOP, sub_top)
        sub_win.get_style_context().add_class("peel-menu-window")
        sub_win.add(wrapper)
        sub_win.set_default_size(inner_w + 2 * MENU_PAD, inner_h + 2 * MENU_PAD)
        sub_win.show_all()
        self.menu_submenus[key] = {"win": sub_win, "content": content}
        self.menu_active_submenu = key
        row.get_style_context().add_class("open")

    # ------------------------------------------------------------------
    # Menu actions / closer
    # ------------------------------------------------------------------

    def _on_context_menu_action(self, _button, action: str, argument: str) -> None:
        client_id = getattr(self, "menu_client_id", None)
        # Acting on a window from its preview's context menu should dismiss
        # the preview instead of leaving stale cards behind after the window
        # state/title/tag changes.
        self.close_context_menu(keep_preview=False)
        self.close_preview()
        if isinstance(client_id, int):
            self.perform_client_action(client_id, action, argument)

    def _on_menu_closer_button(self, _widget, _event) -> bool:
        self.close_context_menu()
        return True

    def _on_menu_closer_draw(self, _widget, cr) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        cr.paint()
        cr.restore()
        return False

    def _create_menu_closer(self, monitor):
        win = create_layer_window(
            monitor,
            "peel-dock-menu-closer",
            "Peel dock menu closer",
            layer=GtkLayerShell.Layer.OVERLAY,
        )
        for edge in (
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.BOTTOM,
        ):
            GtkLayerShell.set_anchor(win, edge, True)
            GtkLayerShell.set_margin(win, edge, 0)
        win.set_default_size(1, 1)
        win.get_style_context().add_class("peel-menu-closer")
        area = Gtk.DrawingArea()
        area.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
        )
        area.connect("draw", self._on_menu_closer_draw)
        area.connect("button-press-event", self._on_menu_closer_button)
        win.add(area)
        return win

    @staticmethod
    def _clamp(value: float, low: float, high: float) -> float:
        if high < low:
            return low
        return max(low, min(high, value))

    def open_client_context_menu(
        self,
        client_id: int,
        panel,
        cursor_x: float,
        cursor_y: float,
        *,
        preserve_preview: bool = False,
    ) -> None:
        if not isinstance(client_id, int):
            return
        # A context menu owns the pointer until it closes: cancel any pending
        # hover-preview timers so a preview cannot pop up and dismiss the menu.
        for dock_panel in list(getattr(self, "panels", {}).values()):
            try:
                dock_panel.cancel_preview_timer()
            except Exception:
                pass
        self.cancel_preview_close()
        self.close_context_menu(schedule_hide=False, keep_preview=True)
        if not preserve_preview:
            self.close_preview(schedule_panel_hide=False)
        if preserve_preview:
            data = self.context_menu_data_for_client(
                client_id, from_preview=True
            )
        else:
            data = self.context_menu_data_for_client(client_id)
        if data is None:
            return

        content = self._build_context_menu_content(data)
        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.set_border_width(MENU_PAD)
        wrapper.pack_start(content, True, True, 0)
        content.show_all()
        try:
            _min_w, natural_w = content.get_preferred_width()
            _min_h, natural_h = content.get_preferred_height()
        except Exception:
            natural_w, natural_h = MAIN_MENU_MIN_WIDTH, 260
        inner_w = max(MAIN_MENU_MIN_WIDTH, int(round(natural_w)))
        inner_h = max(1, int(round(natural_h)))

        geometry = panel.monitor.get_geometry()
        monitor_w = float(
            geometry.width
            or self.monitors.get(panel.monitor_name, {}).get("width")
            or 1
        )
        monitor_h = float(
            geometry.height
            or self.monitors.get(panel.monitor_name, {}).get("height")
            or 1
        )
        lx = self._clamp(float(cursor_x), 0.0, monitor_w)
        ly = self._clamp(float(cursor_y), 0.0, monitor_h)

        if lx + MENU_GAP + inner_w <= monitor_w - MENU_MARGIN:
            x = lx + MENU_GAP
        else:
            x = lx - MENU_GAP - inner_w
        if ly + MENU_GAP + inner_h <= monitor_h - MENU_MARGIN:
            y = ly + MENU_GAP
        else:
            y = ly - MENU_GAP - inner_h
        x = self._clamp(
            x,
            float(MENU_MARGIN),
            max(float(MENU_MARGIN), monitor_w - MENU_MARGIN - inner_w),
        )
        y = self._clamp(
            y,
            float(MENU_MARGIN),
            max(float(MENU_MARGIN), monitor_h - MENU_MARGIN - inner_h),
        )
        left_margin = max(0, int(round(x - MENU_PAD)))
        top_margin = max(0, int(round(y - MENU_PAD)))

        closer = self._create_menu_closer(panel.monitor)
        menu_win = create_layer_window(
            panel.monitor,
            "peel-dock-menu",
            "Peel dock context menu",
            layer=GtkLayerShell.Layer.OVERLAY,
        )
        GtkLayerShell.set_anchor(menu_win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(menu_win, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_margin(menu_win, GtkLayerShell.Edge.LEFT, left_margin)
        GtkLayerShell.set_margin(menu_win, GtkLayerShell.Edge.TOP, top_margin)
        menu_win.get_style_context().add_class("peel-menu-window")
        menu_win.add(wrapper)
        total_w = inner_w + 2 * MENU_PAD
        total_h = inner_h + 2 * MENU_PAD
        menu_win.set_default_size(total_w, total_h)

        self.menu_client_id = client_id
        self.menu_data = data
        self.menu_closer = closer
        self.menu_win = menu_win
        self.menu_monitor = panel.monitor
        self.menu_monitor_w = monitor_w
        self.menu_monitor_h = monitor_h
        self.menu_left = left_margin
        self.menu_top = top_margin
        self.menu_inner_w = inner_w
        self.menu_inner_h = inner_h
        self.menu_from_preview = bool(
            preserve_preview and getattr(self, "preview_win", None) is not None
        )
        closer.show_all()
        menu_win.show_all()

    def close_context_menu(
        self,
        schedule_hide: bool = True,
        *,
        keep_preview: bool = False,
    ) -> None:
        menu_win = getattr(self, "menu_win", None)
        closer = getattr(self, "menu_closer", None)
        from_preview = bool(getattr(self, "menu_from_preview", False))
        submenus = getattr(self, "menu_submenus", None) or {}
        submenu_wins = [
            entry.get("win")
            for entry in submenus.values()
            if isinstance(entry, dict)
        ]
        rows = getattr(self, "menu_rows", None) or {}
        active_key = getattr(self, "menu_active_submenu", None)
        if active_key and active_key in rows:
            rows[active_key].get_style_context().remove_class("open")
        self.menu_win = None
        self.menu_closer = None
        self.menu_client_id = None
        self.menu_data = None
        self.menu_from_preview = False
        self.menu_submenus = {}
        self.menu_active_submenu = None
        self.menu_rows = {}
        self.menu_submenu_specs = {}
        self.menu_monitor = None
        for win in [menu_win, closer, *submenu_wins]:
            if win is not None:
                try:
                    win.hide()
                    win.destroy()
                except Exception:
                    pass
        if (
            from_preview
            and not keep_preview
            and getattr(self, "preview_win", None) is not None
        ):
            if getattr(self, "preview_pointer_inside", False):
                self.cancel_preview_close()
            else:
                self.schedule_close_preview(200)
        if schedule_hide:
            for panel in list(getattr(self, "panels", {}).values()):
                if (
                    panel.dock.get("autohide")
                    and not panel.pointer_inside
                    and not panel.trigger_hovered
                ):
                    panel.schedule_hide()

    def close_context_menu_if_client_missing(self, clients: dict) -> None:
        if self.menu_win is not None and self.menu_client_id not in clients:
            self.close_context_menu()

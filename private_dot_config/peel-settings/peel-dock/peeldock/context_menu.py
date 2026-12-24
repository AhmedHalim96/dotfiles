"""Cursor context menu for dock client icons (eww port, GNOME/GTK4 styling)."""

from __future__ import annotations

from pathlib import Path

import cairo
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell, Pango

from peelgen.dock_clients import client_context_data

from .windows import create_layer_window


MENU_PAD = 14
MENU_GAP = 6
MENU_MARGIN = 16
MENU_ICON_SIZE = 36

STATE_BUTTONS = (
    ("maximize", "Max", "Maximize", "is_maximized"),
    ("fullscreen", "Full", "Fullscreen", "is_fullscreen"),
    ("global", "Global", "Toggle global", "is_global"),
    ("float", "Float", "Toggle floating", "is_floating"),
    ("minimize", "Min", "Minimize", "is_minimized"),
)

ACTION_BUTTONS = (
    ("copy", "Copy", "Copy window title", False),
    ("close", "Close", "Close window", False),
    ("kill", "Kill", "Force kill window", True),
)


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

    def context_menu_data_for_client(self, client_id: int) -> dict | None:
        client = self.clients.get(client_id)
        if not isinstance(client, dict):
            return None
        monitor_name = str(client.get("monitor") or "")
        remembered = getattr(self, "remembered_client_tags", {}).get(client_id)
        return client_context_data(
            client,
            icon=self.client_icon_name(client.get("appid")),
            tag_indices=self.tag_indices_for(monitor_name),
            monitor_names=list(self.monitors.keys()),
            remembered_tags=remembered,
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

    def _menu_button(
        self,
        text: str,
        tooltip: str,
        *classes: str,
        active: bool = False,
        danger: bool = False,
    ) -> Gtk.Button:
        button = Gtk.Button(label=text)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_can_focus(False)
        button.set_tooltip_text(tooltip)
        context = button.get_style_context()
        context.add_class("peel-menu-button")
        for name in classes:
            context.add_class(name)
        if active:
            context.add_class("on")
        if danger:
            context.add_class("danger")
        return button

    def _build_context_menu_content(self, data: dict) -> Gtk.Box:
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        content.get_style_context().add_class("peel-menu")

        # ---- header ---------------------------------------------------
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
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
                max_chars=30,
                ellipsize=True,
                tooltip=data.get("title", ""),
            ),
            False,
            False,
            0,
        )
        title_box.pack_start(
            self._menu_label(
                data.get("appid", ""),
                "peel-menu-sub",
                max_chars=30,
                ellipsize=True,
            ),
            False,
            False,
            0,
        )
        header.pack_start(title_box, True, True, 0)
        content.pack_start(header, False, False, 0)

        # ---- window state toggles ------------------------------------
        states = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for action, label, tooltip, flag in STATE_BUTTONS:
            button = self._menu_button(
                label,
                tooltip,
                "peel-menu-toggle",
                active=bool(data.get(flag)),
            )
            button.connect("clicked", self._on_context_menu_action, action, "")
            states.pack_start(button, False, False, 0)
        content.pack_start(states, False, False, 0)

        # ---- window actions ------------------------------------------
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for action, label, tooltip, danger in ACTION_BUTTONS:
            button = self._menu_button(
                label,
                tooltip,
                "peel-menu-action",
                danger=danger,
            )
            button.connect("clicked", self._on_context_menu_action, action, "")
            actions.pack_start(button, False, False, 0)
        content.pack_start(actions, False, False, 0)

        tags = data.get("tags") or []
        monitors = data.get("monitors") or []
        if tags or len(monitors) > 1:
            divider = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            divider.get_style_context().add_class("peel-menu-divider")
            content.pack_start(divider, False, False, 0)

        # ---- move to tag ---------------------------------------------
        if tags:
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            section.pack_start(
                self._menu_label("Move to tag", "peel-menu-section-label"),
                False,
                False,
                0,
            )
            chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            for tag in tags:
                number = tag.get("n")
                button = self._menu_button(
                    str(number),
                    f"Move to tag {number}",
                    "peel-menu-chip",
                    "peel-menu-tag",
                    active=bool(tag.get("active")),
                )
                button.connect(
                    "clicked",
                    self._on_context_menu_action,
                    "tag",
                    str(number),
                )
                chips.pack_start(button, False, False, 0)
            section.pack_start(chips, False, False, 0)
            content.pack_start(section, False, False, 0)

        # ---- move to monitor -----------------------------------------
        if len(monitors) > 1:
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            section.pack_start(
                self._menu_label("Move to monitor", "peel-menu-section-label"),
                False,
                False,
                0,
            )
            chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            for monitor in monitors:
                name = str(monitor.get("name") or "")
                if not name:
                    continue
                button = self._menu_button(
                    name,
                    f"Move to {name}",
                    "peel-menu-chip",
                    "peel-menu-monitor",
                    active=bool(monitor.get("active")),
                )
                button.connect(
                    "clicked",
                    self._on_context_menu_action,
                    "monitor",
                    name,
                )
                chips.pack_start(button, False, False, 0)
            section.pack_start(chips, False, False, 0)
            content.pack_start(section, False, False, 0)

        return content

    def _on_context_menu_action(self, _button, action: str, argument: str) -> None:
        client_id = getattr(self, "menu_client_id", None)
        self.close_context_menu()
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
        self.close_context_menu(schedule_hide=False, keep_preview=True)
        if not preserve_preview:
            self.close_preview(schedule_panel_hide=False)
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
            natural_w, natural_h = 300, 260
        inner_w = max(1, int(round(natural_w)))
        inner_h = max(1, int(round(natural_h)))

        geometry = panel.monitor.get_geometry()
        monitor_w = float(geometry.width or self.monitors.get(panel.monitor_name, {}).get("width") or 1)
        monitor_h = float(geometry.height or self.monitors.get(panel.monitor_name, {}).get("height") or 1)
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
            x, float(MENU_MARGIN), max(float(MENU_MARGIN), monitor_w - MENU_MARGIN - inner_w)
        )
        y = self._clamp(
            y, float(MENU_MARGIN), max(float(MENU_MARGIN), monitor_h - MENU_MARGIN - inner_h)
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
        self.menu_win = None
        self.menu_closer = None
        self.menu_client_id = None
        self.menu_data = None
        self.menu_from_preview = False
        for win in (menu_win, closer):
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

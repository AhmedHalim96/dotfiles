"""GTK4 overlays for notifications: toast stack, drawer and system HUD."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import (  # noqa: E402
    Gdk,
    GLib,
    Gtk,
    Gtk4LayerShell,
    Pango,
)

from peelgen.notifications import group_by_app, relative_time  # noqa: E402
from .images import (  # noqa: E402
    NOTIFICATION_IMAGE_DRAWER_MAX,
    NOTIFICATION_IMAGE_TOAST_MAX,
    fit_notification_image,
)
from .geometry import (  # noqa: E402
    DRAWER_BOTTOM_GAP,
    DRAWER_TOP_GAP,
    HUD_TOP_GAP,
    TOAST_TOP_GAP,
    drawer_height,
)

MAX_TOASTS = 4
HUD_DURATION_MS = 1800
DRAWER_CHROME_HEIGHT = 96


def display_text(value) -> str:
    """Turn freedesktop markup into plain text for Pango labels."""
    text = str(value or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


class PeelNotificationsUI:
    """Owns toast, drawer and HUD layer-shell surfaces for the bar process."""

    def __init__(self, app, client):
        self.app = app
        self.client = client
        self.state: dict = {"dnd": False, "notifications": [], "active_ids": []}
        self._first_state = True
        self._prev_active: set[int] = set()
        self._toast_eligible: set[int] = set()
        self._toast_widgets: dict[int, tuple[str, Gtk.Widget]] = {}
        self.toast_window: Gtk.Window | None = None
        self.toast_monitor: str | None = None
        self.toast_stack: Gtk.Box | None = None

        self.drawer_open = False
        self.drawer_window: Gtk.Window | None = None
        self.drawer_closer: Gtk.Window | None = None
        self.drawer_box: Gtk.Box | None = None
        self.drawer_monitor: str | None = None
        self.drawer_max_content_height: int = 480

        self.hud_window: Gtk.Window | None = None
        self.hud_monitor: str | None = None
        self.hud_box: Gtk.Box | None = None
        self._hud_timeout: int | None = None

    # ------------------------------------------------------------------
    # Geometry / layer shell helpers
    # ------------------------------------------------------------------

    def _bar_reserved_height(self) -> float:
        """Height reserved by the bar's top exclusive zone."""
        appearance = (getattr(self.app, "config", {}) or {}).get("appearance") or {}
        height = float(appearance.get("height", 28))
        return max(0.0, min(120.0, height))

    def _active_monitor_name(self) -> str | None:
        focused = getattr(self.app, "focused_monitor", None)
        windows = getattr(self.app, "monitor_windows", {}) or {}
        if focused in windows:
            return focused
        if windows:
            return next(iter(windows))
        return None

    def _monitor_geometry(self, monitor_name: str | None) -> tuple[int, int]:
        gdk_monitor = (getattr(self.app, "monitor_gdk", {}) or {}).get(
            monitor_name
        )
        width, height = 1920, 1080
        if gdk_monitor is not None:
            try:
                geometry = gdk_monitor.get_geometry()
                width = int(geometry.width or width)
                height = int(geometry.height or height)
            except Exception:  # noqa: BLE001
                pass
        return width, height

    def _layer_window(
        self,
        monitor_name: str | None,
        *,
        namespace: str,
        css_class: str,
        keyboard: Gtk4LayerShell.KeyboardMode,
        width: int,
        height: int = -1,
    ) -> Gtk.Window:
        win = Gtk.Window(application=self.app)
        win.set_decorated(False)
        win.set_resizable(False)
        win.add_css_class(css_class)
        Gtk4LayerShell.init_for_window(win)
        Gtk4LayerShell.set_namespace(win, namespace)
        Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_exclusive_zone(win, 0)
        Gtk4LayerShell.set_keyboard_mode(win, keyboard)
        gdk_monitor = (getattr(self.app, "monitor_gdk", {}) or {}).get(
            monitor_name
        )
        if gdk_monitor is not None:
            try:
                Gtk4LayerShell.set_monitor(win, gdk_monitor)
            except Exception:  # noqa: BLE001
                pass
        if width > 0 or height > 0:
            win.set_default_size(width, height)
        return win

    def _create_closer(self, monitor_name: str | None) -> Gtk.Window:
        width, height = self._monitor_geometry(monitor_name)
        win = self._layer_window(
            monitor_name,
            namespace="peel-notify-drawer-closer",
            css_class="peel-notify-closer",
            keyboard=Gtk4LayerShell.KeyboardMode.NONE,
            width=max(1, width),
            height=max(1, height),
        )
        for edge in (
            Gtk4LayerShell.Edge.LEFT,
            Gtk4LayerShell.Edge.RIGHT,
            Gtk4LayerShell.Edge.TOP,
            Gtk4LayerShell.Edge.BOTTOM,
        ):
            Gtk4LayerShell.set_anchor(win, edge, True)
            Gtk4LayerShell.set_margin(win, edge, 0)
        win.set_default_size(max(1, width), max(1, height))
        area = Gtk.DrawingArea()
        area.set_hexpand(True)
        area.set_vexpand(True)
        area.set_content_width(max(1, width))
        area.set_content_height(max(1, height))
        area.set_draw_func(lambda *_args: None)
        click = Gtk.GestureClick()
        click.set_button(0)
        click.connect("pressed", lambda *_args: self.close_drawer())
        area.add_controller(click)
        win.set_child(area)
        window_click = Gtk.GestureClick()
        window_click.set_button(0)
        window_click.connect("pressed", lambda *_args: self.close_drawer())
        win.add_controller(window_click)
        return win

    # ------------------------------------------------------------------
    # State updates
    # ------------------------------------------------------------------

    def apply_state(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        self.state = state
        notifications = [
            item
            for item in (state.get("notifications") or [])
            if isinstance(item, dict)
        ]
        ids = {int(item.get("id") or 0) for item in notifications}
        active = {
            int(cid)
            for cid in (state.get("active_ids") or [])
            if isinstance(cid, int) or str(cid).isdigit()
        }
        active &= ids
        dnd = bool(state.get("dnd"))
        new_ids = active - self._prev_active
        if self._first_state:
            # Existing active notifications are not replayed as toasts after
            # the bar restarts; only notifications arriving from now on pop.
            self._first_state = False
        elif not dnd:
            self._toast_eligible.update(new_ids)
        if dnd:
            self._toast_eligible.clear()
        for cid in list(self._toast_eligible):
            if cid not in active:
                self._toast_eligible.discard(cid)
        self._prev_active = active
        self._render_toasts()
        if self.drawer_open:
            self._render_drawer()

    # ------------------------------------------------------------------
    # Small widget helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _label(
        text: str,
        *classes: str,
        wrap: bool = False,
        max_lines: int = 0,
        xalign: float = 0.0,
    ) -> Gtk.Label:
        label = Gtk.Label(label=str(text))
        label.set_xalign(xalign)
        for name in classes:
            label.add_css_class(name)
        if wrap:
            label.set_wrap(True)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            if max_lines > 0:
                label.set_lines(max_lines)
                label.set_ellipsize(Pango.EllipsizeMode.END)
        return label

    @classmethod
    def _icon_label(cls, text: str, *classes: str) -> Gtk.Label:
        """A centered glyph label suitable for use as a button child."""
        label = cls._label(text, *classes, xalign=0.5)
        label.set_halign(Gtk.Align.CENTER)
        label.set_valign(Gtk.Align.CENTER)
        return label

    @staticmethod
    def _clear_box(box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            box.remove(child)
            child = next_child

    @staticmethod
    def _button(*classes: str, tooltip: str = "") -> Gtk.Button:
        button = Gtk.Button()
        button.set_focus_on_click(False)
        button.set_valign(Gtk.Align.CENTER)
        button.add_css_class("peel-notify-button")
        for name in classes:
            if name:
                button.add_css_class(name)
        if tooltip:
            button.set_tooltip_text(tooltip)
        return button

    def _notification_icon(self, record: dict, pixel: int) -> Gtk.Widget:
        candidates: list[str] = []
        for key in ("app_icon", "icon"):
            value = str(record.get(key) or "").strip()
            if value:
                candidates.append(value)
        entry = str(record.get("desktop_entry") or "").strip()
        if entry:
            candidates.append(entry.removesuffix(".desktop"))
        for candidate in candidates:
            path = candidate
            if path.startswith("file://"):
                path = path[7:]
            try:
                if Path(path).is_file():
                    image = Gtk.Image.new_from_file(path)
                    image.set_pixel_size(pixel)
                    image.add_css_class("peel-notify-app-icon")
                    return image
            except Exception:  # noqa: BLE001
                pass
            if "/" in candidate:
                continue
            try:
                display = Gdk.Display.get_default()
                theme = (
                    Gtk.IconTheme.get_for_display(display)
                    if display is not None
                    else None
                )
                if theme is not None and not theme.has_icon(candidate):
                    continue
            except Exception:  # noqa: BLE001 - fall back to loading by name
                pass
            image = Gtk.Image.new_from_icon_name(candidate)
            image.set_pixel_size(pixel)
            image.add_css_class("peel-notify-app-icon")
            return image
        image = Gtk.Image.new_from_icon_name("application-x-executable")
        image.set_pixel_size(pixel)
        image.add_css_class("peel-notify-app-icon")
        return image

    def _notification_image(self, record: dict, *, drawer: bool = False) -> Gtk.Widget | None:
        path = str(record.get("image_path") or "")
        if not path or not Path(path).is_file():
            return None
        max_size = (
            NOTIFICATION_IMAGE_DRAWER_MAX if drawer else NOTIFICATION_IMAGE_TOAST_MAX
        )
        pixbuf = fit_notification_image(path, *max_size)
        if pixbuf is None:
            return None
        try:
            picture = Gtk.Picture.new_for_pixbuf(pixbuf)
        except Exception:  # noqa: BLE001
            return None
        picture.set_content_fit(Gtk.ContentFit.COVER)
        picture.set_can_shrink(True)
        picture.set_hexpand(False)
        picture.set_halign(Gtk.Align.CENTER)
        picture.add_css_class("peel-notify-image")
        return picture

    def _build_notification_card(self, record: dict, *, toast: bool) -> Gtk.Widget:
        cid = int(record.get("id") or 0)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.add_css_class("peel-toast" if toast else "peel-drawer-card")
        if cid in set(int(x) for x in (self.state.get("active_ids") or [])):
            outer.add_css_class("active")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        content.add_css_class("peel-notify-card-content")
        main = Gtk.Button()
        main.set_focus_on_click(False)
        main.add_css_class("peel-notify-card-main")
        main.set_child(content)
        main.connect(
            "clicked",
            lambda _button, item_id=cid: self.client.activate(item_id),
        )

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        header.append(self._notification_icon(record, 30 if toast else 24))
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        top_meta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        app_name = display_text(record.get("app_name") or "Application")
        if toast:
            app_label = self._label(app_name, "peel-notify-app")
            app_label.set_hexpand(True)
            app_label.set_ellipsize(Pango.EllipsizeMode.END)
            top_meta.append(app_label)
        else:
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            top_meta.append(spacer)
        stamp = self._label(
            relative_time(record.get("created_at")),
            "peel-notify-time",
        )
        stamp.set_valign(Gtk.Align.CENTER)
        top_meta.append(stamp)
        meta.append(top_meta)
        meta.set_margin_end(26)
        summary_text = display_text(record.get("summary") or "")
        if summary_text:
            meta.append(
                self._label(
                    summary_text,
                    "peel-notify-summary",
                    wrap=True,
                    max_lines=2,
                )
            )
        header.append(meta)
        content.append(header)

        body_text = display_text(record.get("body") or "")
        if body_text:
            content.append(
                self._label(
                    body_text,
                    "peel-notify-body",
                    wrap=True,
                    max_lines=4 if toast else 8,
                )
            )

        image = self._notification_image(record, drawer=not toast)
        if image is not None:
            content.append(image)

        progress = record.get("progress")
        if isinstance(progress, (int, float)):
            bar = Gtk.ProgressBar()
            bar.set_fraction(max(0.0, min(1.0, float(progress) / 100.0)))
            bar.set_show_text(False)
            bar.add_css_class("peel-notify-progress")
            content.append(bar)

        overlay = Gtk.Overlay()
        overlay.set_child(main)
        close = self._button(
            "peel-notify-close", tooltip="Dismiss notification"
        )
        close.set_child(self._icon_label("󰅖", "peel-notify-close-icon"))
        close.set_valign(Gtk.Align.START)
        close.set_halign(Gtk.Align.END)
        close.set_margin_top(4)
        close.set_margin_end(6)
        close.connect(
            "clicked",
            lambda _button, item_id=cid: self.client.dismiss(item_id),
        )
        overlay.add_overlay(close)
        outer.append(overlay)

        actions = [
            action
            for action in (record.get("actions") or [])
            if isinstance(action, dict)
            and str(action.get("key") or "") not in ("", "default")
        ]
        if actions:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            row.add_css_class("peel-notify-actions")
            row.set_halign(Gtk.Align.END)
            for action in actions:
                key = str(action.get("key") or "")
                label = display_text(action.get("label") or key)
                button = self._button("peel-notify-action")
                button.set_label(label)
                button.connect(
                    "clicked",
                    lambda _button, item_id=cid, action_key=key: self.client.invoke_action(
                        item_id, action_key
                    ),
                )
                row.append(button)
            outer.append(row)

        if toast:
            motion = Gtk.EventControllerMotion()
            motion.connect(
                "enter",
                lambda *_args, item_id=cid: self.client.pause(item_id),
            )
            motion.connect(
                "leave",
                lambda *_args, item_id=cid: self.client.resume(item_id),
            )
            outer.add_controller(motion)
        return outer

    # ------------------------------------------------------------------
    # Toast stack
    # ------------------------------------------------------------------

    def _ensure_toast_window(self) -> None:
        monitor = self._active_monitor_name()
        if (
            self.toast_window is not None
            and self.toast_monitor == monitor
            and self.toast_stack is not None
        ):
            return
        self._destroy_toast_window()
        width = 372
        win = self._layer_window(
            monitor,
            namespace="peel-notify-toasts",
            css_class="peel-toast-window",
            keyboard=Gtk4LayerShell.KeyboardMode.NONE,
            width=width,
        )
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.RIGHT, True)
        Gtk4LayerShell.set_margin(
            win, Gtk4LayerShell.Edge.TOP, int(round(TOAST_TOP_GAP))
        )
        Gtk4LayerShell.set_margin(win, Gtk4LayerShell.Edge.RIGHT, 14)
        stack = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        stack.add_css_class("peel-toast-stack")
        stack.set_size_request(width, -1)
        win.set_child(stack)
        self.toast_window = win
        self.toast_monitor = monitor
        self.toast_stack = stack

    def _destroy_toast_window(self) -> None:
        win = self.toast_window
        self.toast_window = None
        self.toast_stack = None
        self.toast_monitor = None
        self._toast_widgets.clear()
        if win is not None:
            try:
                win.hide()
                win.destroy()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _card_signature(record: dict) -> str:
        keys = (
            "id",
            "app_name",
            "app_icon",
            "icon",
            "desktop_entry",
            "summary",
            "body",
            "image_path",
            "actions",
            "progress",
            "created_at",
        )
        try:
            return json.dumps({key: record.get(key) for key in keys}, default=str)
        except (TypeError, ValueError):
            return repr(record)

    def _render_toasts(self) -> None:
        notifications = [
            item
            for item in (self.state.get("notifications") or [])
            if isinstance(item, dict)
        ]
        active_ids = set(int(x) for x in (self.state.get("active_ids") or []))
        eligible = [
            item
            for item in notifications
            if int(item.get("id") or 0) in active_ids
            and int(item.get("id") or 0) in self._toast_eligible
        ]
        if not bool(self.state.get("dnd")):
            eligible = eligible[:MAX_TOASTS]
        else:
            eligible = []
        if not eligible:
            self._destroy_toast_window()
            return
        self._ensure_toast_window()
        stack = self.toast_stack
        if stack is None:
            return
        desired_ids: list[int] = []
        cards: list[Gtk.Widget] = []
        new_widgets: dict[int, tuple[str, Gtk.Widget]] = {}
        for record in eligible:
            cid = int(record.get("id") or 0)
            desired_ids.append(cid)
            signature = self._card_signature(record)
            existing = self._toast_widgets.get(cid)
            if existing is not None and existing[0] == signature:
                widget = existing[1]
            else:
                widget = self._build_notification_card(record, toast=True)
            new_widgets[cid] = (signature, widget)
            cards.append(widget)
        self._toast_widgets = new_widgets
        self._clear_box(stack)
        for card in cards:
            stack.append(card)
        win = self.toast_window
        if win is not None:
            win.set_visible(True)

    # ------------------------------------------------------------------
    # Drawer
    # ------------------------------------------------------------------

    def toggle_drawer(self, monitor_name: str | None = None) -> None:
        if self.drawer_open:
            self.close_drawer()
        else:
            self.open_drawer(monitor_name)

    def open_drawer(self, monitor_name: str | None = None) -> None:
        if self.drawer_open:
            return
        popups = getattr(self.app, "popups", None)
        if popups is not None and popups.is_open:
            try:
                popups.close()
            except Exception:  # noqa: BLE001
                pass
        monitor = monitor_name or self._active_monitor_name()
        self.drawer_open = True
        self.drawer_monitor = monitor
        closer = self._create_closer(monitor)
        _width, monitor_h = self._monitor_geometry(monitor)
        top = int(round(DRAWER_TOP_GAP))
        max_height = drawer_height(
            monitor_h,
            self._bar_reserved_height(),
            top_gap=DRAWER_TOP_GAP,
            bottom_gap=DRAWER_BOTTOM_GAP,
        )
        self.drawer_max_content_height = max(
            80, int(max_height) - DRAWER_CHROME_HEIGHT
        )
        win = self._layer_window(
            monitor,
            namespace="peel-notify-drawer",
            css_class="peel-drawer-window",
            keyboard=Gtk4LayerShell.KeyboardMode.EXCLUSIVE,
            width=392,
        )
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.RIGHT, True)
        Gtk4LayerShell.set_margin(win, Gtk4LayerShell.Edge.TOP, top)
        Gtk4LayerShell.set_margin(win, Gtk4LayerShell.Edge.RIGHT, 10)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.add_css_class("peel-drawer")
        box.set_size_request(392, -1)
        win.set_child(box)
        key = Gtk.EventControllerKey()
        key.connect("key-pressed", self._on_drawer_key)
        win.add_controller(key)
        self.drawer_window = win
        self.drawer_closer = closer
        self.drawer_box = box
        self._render_drawer()
        closer.present()
        win.present()

    def _on_drawer_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close_drawer()
            return True
        return False

    def close_drawer(self) -> None:
        if not self.drawer_open and self.drawer_window is None:
            return
        win = self.drawer_window
        closer = self.drawer_closer
        self.drawer_open = False
        self.drawer_window = None
        self.drawer_closer = None
        self.drawer_box = None
        self.drawer_monitor = None
        self.drawer_max_content_height = 480
        for window in (win, closer):
            if window is None:
                continue
            try:
                window.hide()
                window.destroy()
            except Exception:  # noqa: BLE001
                pass

    def _render_drawer(self) -> None:
        box = self.drawer_box
        if box is None:
            return
        self._clear_box(box)
        notifications = [
            item
            for item in (self.state.get("notifications") or [])
            if isinstance(item, dict)
        ]
        dnd = bool(self.state.get("dnd"))

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("peel-drawer-header")
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        titles.set_hexpand(True)
        title = self._label("Notifications", "peel-drawer-title")
        subtitle = self._label(
            "Do Not Disturb" if dnd else f"{len(notifications)} saved",
            "peel-drawer-subtitle",
        )
        titles.append(title)
        titles.append(subtitle)
        header.append(titles)

        dnd_button = self._button(
            "peel-drawer-icon-button",
            "active" if dnd else "",
            tooltip="Do Not Disturb",
        )
        dnd_button.set_child(
            self._icon_label(
                "" if dnd else "",
                "peel-drawer-header-icon",
            )
        )
        dnd_button.connect(
            "clicked",
            lambda *_args: self.client.set_dnd(not dnd),
        )
        header.append(dnd_button)

        clear_button = self._button(
            "peel-drawer-icon-button", tooltip="Clear all notifications"
        )
        clear_button.set_child(
            self._icon_label("󰎟", "peel-drawer-header-icon")
        )
        clear_button.connect("clicked", lambda *_args: self.client.clear_all())
        clear_button.set_sensitive(bool(notifications))
        header.append(clear_button)

        close_button = self._button(
            "peel-drawer-icon-button", tooltip="Close"
        )
        close_button.set_child(
            self._icon_label("󰅖", "peel-drawer-header-icon")
        )
        close_button.connect("clicked", lambda *_args: self.close_drawer())
        header.append(close_button)
        box.append(header)

        if not notifications:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            empty.add_css_class("peel-drawer-empty")
            empty.set_valign(Gtk.Align.CENTER)
            empty.set_vexpand(True)
            empty.append(
                self._label("", "peel-drawer-empty-icon", xalign=0.5)
            )
            empty.append(
                self._label(
                    "No Notifications", "peel-drawer-empty-title", xalign=0.5
                )
            )
            empty.append(
                self._label(
                    "You're all caught up.",
                    "peel-drawer-empty-sub",
                    xalign=0.5,
                )
            )
            box.append(empty)
            return

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(self.drawer_max_content_height)
        scroller.set_overlay_scrolling(False)
        scroller.set_hexpand(True)
        scroller.add_css_class("peel-drawer-scroll")
        items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        items.add_css_class("peel-drawer-list")
        for group in group_by_app(notifications):
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            section.add_css_class("peel-drawer-group")
            group_header = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=7
            )
            group_header.add_css_class("peel-drawer-group-header")
            group_header.append(
                self._notification_icon(
                    {
                        "app_icon": group.get("app_icon"),
                        "icon": group.get("app_icon"),
                        "app_name": group.get("app_name"),
                    },
                    18,
                )
            )
            name = self._label(
                str(group.get("app_name") or "Application"),
                "peel-drawer-group-name",
            )
            name.set_hexpand(True)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            group_header.append(name)
            group_items = group.get("items") or []
            count = self._label(
                str(len(group_items)), "peel-drawer-group-count"
            )
            count.set_valign(Gtk.Align.CENTER)
            group_header.append(count)
            section.append(group_header)
            for record in group_items:
                section.append(self._build_notification_card(record, toast=False))
            items.append(section)
        scroller.set_child(items)
        box.append(scroller)

    # ------------------------------------------------------------------
    # System HUD (keyboard layout / volume / bluetooth)
    # ------------------------------------------------------------------

    def _close_hud_window(self) -> None:
        win = self.hud_window
        self.hud_window = None
        self.hud_box = None
        self.hud_monitor = None
        if win is not None:
            try:
                win.hide()
                win.destroy()
            except Exception:  # noqa: BLE001
                pass

    def _ensure_hud_window(self) -> None:
        monitor = self._active_monitor_name()
        if (
            self.hud_window is not None
            and self.hud_monitor == monitor
            and self.hud_box is not None
        ):
            return
        self._close_hud_window()
        win = self._layer_window(
            monitor,
            namespace="peel-system-hud",
            css_class="peel-hud-window",
            keyboard=Gtk4LayerShell.KeyboardMode.NONE,
            width=320,
        )
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_margin(
            win, Gtk4LayerShell.Edge.TOP, int(round(HUD_TOP_GAP))
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("peel-hud")
        box.set_size_request(320, -1)
        win.set_child(box)
        self.hud_window = win
        self.hud_monitor = monitor
        self.hud_box = box

    def show_hud(
        self,
        kind: str,
        icon: str,
        title: str,
        subtitle: str = "",
        progress: float | None = None,
        muted: bool = False,
        tone: str = "",
    ) -> None:
        if self._hud_timeout is not None:
            try:
                GLib.source_remove(self._hud_timeout)
            except Exception:  # noqa: BLE001
                pass
            self._hud_timeout = None
        self._ensure_hud_window()
        box = self.hud_box
        win = self.hud_window
        if box is None or win is None:
            return
        self._clear_box(box)
        for name in (
            "keyboard",
            "volume",
            "bluetooth",
            "brightness",
            "power",
            "muted",
        ):
            box.remove_css_class(f"hud-{name}")
        for name in list(box.get_css_classes()):
            if name.startswith("hud-tone-"):
                box.remove_css_class(name)
        box.add_css_class(f"hud-{kind}")
        if muted:
            box.add_css_class("hud-muted")
        if tone:
            box.add_css_class(f"hud-tone-{tone}")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.set_valign(Gtk.Align.CENTER)
        icon_label = self._icon_label(icon, "peel-hud-icon")
        icon_label.set_size_request(34, -1)
        row.append(icon_label)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        text.set_hexpand(True)
        text.set_valign(Gtk.Align.CENTER)
        text.append(self._label(title, "peel-hud-title"))
        if subtitle:
            text.append(self._label(subtitle, "peel-hud-subtitle"))
        row.append(text)
        box.append(row)
        if progress is not None:
            bar = Gtk.ProgressBar()
            bar.set_fraction(max(0.0, min(1.0, float(progress))))
            bar.set_show_text(False)
            bar.add_css_class("peel-hud-progress")
            box.append(bar)
        win.set_visible(True)

        def hide() -> bool:
            self._hud_timeout = None
            if self.hud_window is not None:
                try:
                    self.hud_window.hide()
                except Exception:  # noqa: BLE001
                    pass
            return False

        self._hud_timeout = GLib.timeout_add(HUD_DURATION_MS, hide)

    # ------------------------------------------------------------------
    # Teardown
    # ------------------------------------------------------------------

    def close(self) -> None:
        if self._hud_timeout is not None:
            try:
                GLib.source_remove(self._hud_timeout)
            except Exception:  # noqa: BLE001
                pass
            self._hud_timeout = None
        self.close_drawer()
        self._destroy_toast_window()
        self._close_hud_window()


__all__ = ["PeelNotificationsUI", "display_text"]

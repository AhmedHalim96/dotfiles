"""Small GTK widget builders shared by control-center pages."""

from __future__ import annotations

import shutil

from .gtk import Gdk, Gtk, Pango  # noqa: E402

from .constants import PAGE_HOME  # noqa: E402
from .util import spawn  # noqa: E402


class ControlCenterWidgetsMixin:
    @staticmethod
    def _label(
        text: str,
        *classes: str,
        xalign: float | None = None,
        max_chars: int | None = None,
        ellipsize: bool = True,
        wrap: bool = False,
        hexpand: bool = False,
    ) -> Gtk.Label:
        label = Gtk.Label(label=str(text))
        if xalign is not None:
            label.set_xalign(xalign)
        if max_chars is not None:
            label.set_max_width_chars(max_chars)
        if ellipsize:
            label.set_ellipsize(Pango.EllipsizeMode.END)
        if wrap:
            label.set_wrap(True)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if hexpand:
            label.set_hexpand(True)
        for name in classes:
            label.add_css_class(name)
        return label

    def _button(
        self,
        *classes: str,
        tooltip: str | None = None,
    ) -> Gtk.Button:
        button = Gtk.Button()
        button.add_css_class("peel-cc-button")
        for name in classes:
            if name:
                button.add_css_class(name)
        button.set_focus_on_click(False)
        button.set_valign(Gtk.Align.CENTER)
        if tooltip:
            button.set_tooltip_text(tooltip)
        return button

    @staticmethod
    def _clear_box(box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            box.remove(child)
            child = next_child

    def _scroll(self, child: Gtk.Widget, max_height: int) -> Gtk.ScrolledWindow:
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(max_height)
        scroller.add_css_class("peel-cc-scroll")
        scroller.set_child(child)
        return scroller

    def _empty(self, text: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("peel-cc-empty")
        label = self._label(text, xalign=0.5, ellipsize=False)
        box.append(label)
        return box

    def _section(self, text: str) -> Gtk.Label:
        return self._label(text, "peel-cc-section", xalign=0.0)

    def _toggle_button(
        self,
        active: bool,
        on_click,
        *,
        on_text: str = "ON",
        off_text: str = "OFF",
    ) -> Gtk.Button:
        button = self._button("peel-cc-toggle")
        if active:
            button.add_css_class("active")
        button.set_child(
            self._label(on_text if active else off_text, "peel-cc-toggle-label")
        )
        button.connect("clicked", lambda *_args: on_click())
        return button

    def _control_row(self, title: str, active: bool, on_click) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.add_css_class("peel-cc-control")
        row.set_valign(Gtk.Align.CENTER)
        label = self._label(title, "peel-cc-control-label", xalign=0.0, hexpand=True)
        row.append(label)
        row.append(self._toggle_button(active, on_click))
        return row

    def _page_header(self, icon: str, title: str, subtitle: str = "") -> Gtk.Widget:
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("peel-cc-page-header")
        back = self._button("peel-cc-icon-button", "peel-cc-back", tooltip="Back")
        back.set_child(self._label("󰁍", "peel-cc-back-icon"))
        back.connect("clicked", lambda *_args: self.set_page(PAGE_HOME))
        header.append(back)
        header.append(
            self._label(icon, "peel-cc-page-icon", ellipsize=False)
        )
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        titles.set_hexpand(True)
        titles.set_valign(Gtk.Align.CENTER)
        titles.append(
            self._label(title, "peel-cc-page-title", xalign=0.0)
        )
        if subtitle:
            titles.append(
                self._label(
                    subtitle,
                    "peel-cc-page-sub",
                    xalign=0.0,
                    max_chars=34,
                )
            )
        header.append(titles)
        return header

    def _action(self, args: list[str], *, input_text: str | None = None) -> None:
        spawn(args, input_text=input_text)
        self._after_action()

    def _copy_text(self, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        if shutil.which("clip-copy"):
            spawn(["clip-copy"], input_text=text + "\n")
            return
        try:
            display = Gdk.Display.get_default()
            if display is not None:
                display.get_clipboard().set(text)
        except Exception:  # noqa: BLE001 - clipboard is best effort
            pass

    def _action_row(
        self,
        icon: str,
        title: str,
        subtitle: str,
        on_click,
        *,
        active: bool = False,
        tooltip: str | None = None,
        extra_class: str | None = None,
    ) -> Gtk.Button:
        button = self._button("peel-cc-row", tooltip=tooltip)
        if active:
            button.add_css_class("active")
        if extra_class:
            button.add_css_class(extra_class)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_valign(Gtk.Align.CENTER)
        row.append(self._label(icon, "peel-cc-row-icon", ellipsize=False))
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.append(self._label(title, "peel-cc-row-label", xalign=0.0))
        if subtitle:
            meta.append(
                self._label(
                    subtitle,
                    "peel-cc-row-sub",
                    xalign=0.0,
                    max_chars=36,
                )
            )
        row.append(meta)
        row.append(self._label("󰅂", "peel-cc-row-arrow", ellipsize=False))
        button.set_child(row)
        button.connect("clicked", lambda *_args: on_click())
        return button

    def _tile(
        self,
        icon: str,
        title: str,
        subtitle: str,
        accent: str,
        state_class: str,
        on_click,
        *,
        on_right=None,
        on_scroll=None,
    ) -> Gtk.Button:
        button = self._button("peel-cc-tile", accent)
        if state_class:
            button.add_css_class(state_class)
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        body.set_valign(Gtk.Align.CENTER)
        body.append(
            self._label(icon, "peel-cc-tile-icon", ellipsize=False)
        )
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.append(self._label(title, "peel-cc-tile-title", xalign=0.0))
        meta.append(
            self._label(
                subtitle,
                "peel-cc-tile-sub",
                xalign=0.0,
                max_chars=18,
            )
        )
        body.append(meta)
        button.set_child(body)
        button.connect("clicked", lambda *_args: on_click())
        if on_right is not None:
            self.app._on_click(button, on_right, button=3)
        if on_scroll is not None:
            self.app._on_scroll(button, on_scroll)
        return button

    def _list_button(
        self,
        icon: str,
        name: str,
        meta: str,
        on_click,
        *,
        active: bool = False,
        trailing: str = "",
        tooltip: str | None = None,
    ) -> Gtk.Button:
        button = self._button("peel-cc-list-item", tooltip=tooltip)
        if active:
            button.add_css_class("active")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_valign(Gtk.Align.CENTER)
        row.append(self._label(icon, "peel-cc-list-icon", ellipsize=False))
        row.append(
            self._label(
                name,
                "peel-cc-list-name",
                xalign=0.0,
                hexpand=True,
                max_chars=26,
            )
        )
        if meta:
            row.append(
                self._label(
                    meta,
                    "peel-cc-list-meta",
                    ellipsize=False,
                )
            )
        if trailing:
            row.append(
                self._label(
                    trailing,
                    "peel-cc-list-check",
                    ellipsize=False,
                )
            )
        button.set_child(row)
        button.connect("clicked", lambda *_args: on_click())
        return button

    def _page(self, *classes: str) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for name in ("peel-cc-page", *classes):
            box.add_css_class(name)
        return box

    def _stat_row(self, key: str, value: str) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.add_css_class("peel-cc-stat-row")
        row.append(self._label(key, "peel-cc-k", ellipsize=False))
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        row.append(spacer)
        row.append(
            self._label(value, "peel-cc-v", ellipsize=False)
        )
        return row

    def _mpris_button(self, icon: str, tooltip: str, on_click, *extra: str) -> Gtk.Button:
        button = self._button("peel-cc-mpris-button", *extra, tooltip=tooltip)
        inner = self._label(icon, "peel-cc-mpris-button-label")
        inner.add_css_class("peel-cc-mpris-button-inner")
        button.set_child(inner)
        button.connect("clicked", lambda *_args: on_click())
        return button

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
    LauncherPageMixin,
    MangoPageMixin,
    NotificationsPageMixin,
    PackagesPageMixin,
    SystemPageMixin,
    WallpaperPageMixin,
)
from .widgets import ColorRow, NumberRow, TextRow


class _AnimatedCollapsible(Gtk.Widget):
    """Height-animated container for sidebar subtabs.

    ``Gtk.Revealer`` skips its transition when GTK animations are disabled
    globally (for example via the desktop's enable-animations setting), which
    made the sidebar snap open and closed.  Driving the height with an
    ``Adw.TimedAnimation`` that does not follow that global setting keeps this
    explicit navigation animation working while clipping the child to the
    animated height.
    """

    __gtype_name__ = "PeelAnimatedCollapsible"

    def __init__(self, child: Gtk.Widget, duration: int = 220):
        super().__init__()
        self._child = child
        self._duration = duration
        self._expanded = False
        self._height = 0.0
        self._child.set_parent(self)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_hexpand(True)
        self.set_vexpand(False)
        self.set_visible(True)
        self._target = Adw.CallbackAnimationTarget.new(
            self._on_animation_value, None
        )
        self._animation = Adw.TimedAnimation.new(
            self, 0.0, 0.0, self._duration, self._target
        )
        self._animation.set_follow_enable_animations_setting(False)

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.VERTICAL:
            height = int(round(self._height))
            return (height, height, -1, -1)
        return self._child.measure(orientation, for_size)

    def do_size_allocate(self, width, height, baseline):
        _minimum, natural, _min_baseline, _nat_baseline = self._child.measure(
            Gtk.Orientation.VERTICAL, width
        )
        self._child.allocate(width, max(height, natural), -1, None)

    def get_expanded(self) -> bool:
        return self._expanded

    def _natural_height(self) -> int:
        width = self.get_width()
        _minimum, natural, _min_baseline, _nat_baseline = self._child.measure(
            Gtk.Orientation.VERTICAL, width if width > 0 else -1
        )
        return max(0, natural)

    def set_expanded(self, expanded: bool, animate: bool = True) -> None:
        expanded = bool(expanded)
        if expanded == self._expanded:
            return
        self._expanded = expanded
        target = self._natural_height() if expanded else 0
        if not animate or not self.get_mapped():
            self._set_height(float(target))
            return
        self._animation.set_value_from(self._height)
        self._animation.set_value_to(float(target))
        self._animation.set_duration(self._duration)
        self._animation.set_easing(
            Adw.Easing.EASE_OUT_CUBIC if expanded else Adw.Easing.EASE_IN_CUBIC
        )
        self._animation.play()

    def _on_animation_value(self, value, *_args):
        self._set_height(float(value))

    def _set_height(self, value: float) -> None:
        self._height = max(0.0, float(value))
        self.queue_resize()


class PeelSettingsWindow(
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

    # ---- UI -----------------------------------------------------------
    def _install_app_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(
            b"""
.peel-layout-list {
  padding: 4px;
}
.peel-layout-list.peel-layout-drop {
  box-shadow: inset 0 0 0 2px alpha(@accent_bg_color, 0.85);
}
.peel-nav-box {
  padding: 4px 8px 12px 8px;
}
button.peel-nav-item {
  padding: 7px 10px;
  border-radius: 8px;
  font-weight: 500;
}
button.peel-nav-item:hover {
  background-color: alpha(@window_fg_color, 0.07);
}
button.peel-nav-item.peel-nav-active {
  background-color: alpha(@accent_bg_color, 0.22);
}
button.peel-nav-subitem {
  padding: 5px 10px;
  font-weight: 400;
}
.peel-nav-section {
  padding: 12px 10px 4px 10px;
  font-size: 0.85em;
  font-weight: 700;
  color: alpha(@window_fg_color, 0.55);
}
.peel-display-arrangement-frame {
  background-color: alpha(@window_fg_color, 0.04);
  border: 1px solid alpha(@borders, 0.55);
  border-radius: 10px;
  padding: 4px;
}
"""
        )
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def build_ui(self):
        self.stack = Adw.ViewStack()
        self._subtab_stacks: dict[str, Adw.ViewStack] = {}
        self._subtab_specs: dict[str, list[tuple[str, str]]] = {}
        self._subtab_content: dict[str, dict[str, Gtk.Widget]] = {}
        self._last_subtab: dict[str, str] = {}
        self._page_widgets: dict[str, Gtk.Widget] = {}
        builders = {
            "wallpaper": self.build_wallpaper_page,
            "theme": self.build_theme_page,
            "interface": self.build_interface_page,
            "bar": self.build_bar_page,
            "dock": self.build_dock_page,
            "launcher": self.build_launcher_page,
            "notifications": self.build_notifications_page,
            "mango": self.build_mango_page,
            "displays": self.build_displays_page,
            "apps": self.build_apps_page,
            "droidcam": self.build_droidcam_page,
            "commands": self.build_commands_page,
            "system": self.build_system_page,
            "packages": self.build_packages_page,
        }
        pages = tuple(
            (
                spec.key,
                spec.title,
                spec.icon,
                builders[spec.key],
                spec.category,
            )
            for spec in SETTINGS_PAGES
        )
        default_title = pages[0][1]
        self._page_titles = {name: title for name, title, _, _, _ in pages}
        self._page_categories = {
            name: category for name, _title, _icon, _builder, category in pages
        }
        for name, title, icon_name, builder, _category in pages:
            page = builder()
            self._page_widgets[name] = page
            self.stack.add_titled_with_icon(page, name, title, icon_name)
            subtabs = self._subtab_specs.get(name, [])
            if subtabs:
                self._last_subtab[name] = subtabs[0][0]

        self._search_index = self._build_search_index(pages)
        self.sidebar = self._build_sidebar(pages)
        sidebar_header = Adw.HeaderBar()
        sidebar_header.set_title_widget(Adw.WindowTitle(title="Peel Settings"))
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_toolbar.add_top_bar(sidebar_header)
        sidebar_toolbar.set_content(self.sidebar)
        sidebar_page = Adw.NavigationPage(
            title="Peel Settings",
            tag="sidebar",
            child=sidebar_toolbar,
        )

        content_header = Adw.HeaderBar()
        self.page_title = Adw.WindowTitle(title=default_title)
        content_header.set_title_widget(self.page_title)

        self.apply_button = Gtk.Button(label="Apply")
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.connect("clicked", self.on_apply)
        content_header.pack_end(self.apply_button)

        self.reset_button = Gtk.Button(label="Reset")
        self.reset_button.connect("clicked", self.on_reset)
        content_header.pack_start(self.reset_button)

        content_toolbar = Adw.ToolbarView()
        content_toolbar.add_top_bar(content_header)
        content_toolbar.set_content(self.stack)
        self.content_page = Adw.NavigationPage(
            title=default_title,
            tag="content",
            child=content_toolbar,
        )

        self.split_view = Adw.NavigationSplitView()
        self.split_view.set_min_sidebar_width(210)
        self.split_view.set_max_sidebar_width(260)
        self.split_view.set_sidebar_width_fraction(0.24)
        self.split_view.set_sidebar(sidebar_page)
        self.split_view.set_content(self.content_page)

        self.stack.connect("notify::visible-child", self._on_visible_page_changed)
        self._sync_sidebar_selection()
        self._update_page_title()

        breakpoint = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse("max-width: 700sp")
        )
        breakpoint.add_setter(self.split_view, "collapsed", True)
        self.add_breakpoint(breakpoint)

        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(self.split_view)
        self.set_content(self.toast_overlay)

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", self._on_window_key_pressed)
        self.add_controller(key_controller)

    def _on_window_key_pressed(self, _controller, keyval, _keycode, state):
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in (
            Gdk.KEY_f,
            Gdk.KEY_F,
        ):
            self.search_entry.grab_focus()
            return True
        return False

    @staticmethod
    def _widget_search_text(root: Gtk.Widget) -> str:
        """Collect titles and descriptions of preference rows under a page."""
        parts: list[str] = []

        def get_text(widget, *getters):
            for getter in getters:
                method = getattr(widget, getter, None)
                if method is None:
                    continue
                try:
                    value = method()
                except Exception:  # noqa: BLE001 - best-effort search index
                    value = None
                if value:
                    parts.append(str(value))

        def visit(widget):
            if widget is None:
                return
            if isinstance(widget, Adw.PreferencesGroup):
                get_text(widget, "get_title", "get_description")
            elif isinstance(widget, Adw.PreferencesRow):
                get_text(widget, "get_title", "get_subtitle")
            child = widget.get_first_child()
            while child is not None:
                visit(child)
                child = child.get_next_sibling()

        visit(root)
        return " ".join(parts)

    def _build_search_index(self, pages) -> dict[str, dict]:
        index: dict[str, dict] = {}
        for name, title, _icon, _builder, category in pages:
            specs = self._subtab_specs.get(name, [])
            if specs:
                subtabs = {}
                for sub_name, sub_title in specs:
                    content = self._subtab_content.get(name, {}).get(sub_name)
                    row_text = (
                        self._widget_search_text(content)
                        if content is not None
                        else ""
                    )
                    subtabs[sub_name] = f"{sub_title} {row_text}".strip()
                index[name] = {
                    "title": title,
                    "category": category,
                    "subtabs": subtabs,
                }
            else:
                content = self._page_widgets.get(name)
                row_text = (
                    self._widget_search_text(content)
                    if content is not None
                    else ""
                )
                index[name] = {
                    "title": title,
                    "category": category,
                    "text": row_text,
                    "subtabs": {},
                }
        return index

    @staticmethod
    def _query_tokens(text: str) -> list[str]:
        return " ".join(text.casefold().split()).split()

    @staticmethod
    def _tokens_match(tokens: list[str], haystack: str) -> bool:
        folded = haystack.casefold()
        return all(token in folded for token in tokens)

    def _make_sidebar_button(self, title: str, icon_name: str | None = None,
                             with_arrow: bool = False):
        button = Gtk.Button()
        button.add_css_class("flat")
        button.add_css_class("peel-nav-item")
        button.set_hexpand(True)
        button.set_halign(Gtk.Align.FILL)
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        content.set_valign(Gtk.Align.CENTER)
        if icon_name is not None:
            icon = Gtk.Image.new_from_icon_name(icon_name)
            icon.set_pixel_size(16)
            content.append(icon)
        label = Gtk.Label(label=title)
        label.set_xalign(0.0)
        label.set_hexpand(True)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        content.append(label)
        arrow = None
        if with_arrow:
            arrow = Gtk.Image.new_from_icon_name("pan-end-symbolic")
            arrow.set_pixel_size(16)
            arrow.add_css_class("dim-label")
            content.append(arrow)
        button.set_child(content)
        return button, label, arrow

    def _build_sidebar(self, pages) -> Gtk.Widget:
        self._sidebar_pages: list[dict] = []
        self._sidebar_sections: list[dict] = []
        self._nav_buttons: dict[tuple[str, str | None], Gtk.Button] = {}

        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        search_wrap = Gtk.Box()
        search_wrap.set_margin_top(6)
        search_wrap.set_margin_bottom(4)
        search_wrap.set_margin_start(8)
        search_wrap.set_margin_end(8)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search settings…")
        self.search_entry.set_hexpand(True)
        self.search_entry.set_tooltip_text("Search settings (Ctrl+F)")
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.search_entry.connect("activate", self._on_search_activate)
        self.search_entry.connect("stop-search", self._on_stop_search)
        search_wrap.append(self.search_entry)
        sidebar_box.append(search_wrap)

        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        nav.add_css_class("peel-nav-box")
        current_category = None
        section = None
        for name, title, icon_name, _builder, category in pages:
            if category != current_category:
                current_category = category
                heading = Gtk.Label(label=category, xalign=0.0)
                heading.add_css_class("peel-nav-section")
                if section is not None:
                    heading.set_margin_top(8)
                nav.append(heading)
                section = {"title": category, "heading": heading, "entries": []}
                self._sidebar_sections.append(section)
            specs = self._subtab_specs.get(name, [])
            button, label, arrow = self._make_sidebar_button(
                title, icon_name, with_arrow=bool(specs)
            )
            button.set_tooltip_text(title)
            button.connect("clicked", self._on_nav_button_clicked, name, None)
            nav.append(button)
            self._nav_buttons[(name, None)] = button
            entry = {
                "name": name,
                "title": title,
                "button": button,
                "label": label,
                "arrow": arrow,
                "revealer": None,
                "subtabs": [],
            }
            if specs:
                sub_box = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL, spacing=2
                )
                sub_box.set_margin_top(2)
                sub_box.set_margin_bottom(2)
                for sub_name, sub_title in specs:
                    sub_button, sub_label, _ = self._make_sidebar_button(
                        sub_title
                    )
                    sub_button.add_css_class("peel-nav-subitem")
                    sub_content = sub_button.get_child()
                    if sub_content is not None:
                        sub_content.set_margin_start(28)
                    sub_button.connect(
                        "clicked",
                        self._on_nav_button_clicked,
                        name,
                        sub_name,
                    )
                    sub_box.append(sub_button)
                    self._nav_buttons[(name, sub_name)] = sub_button
                    entry["subtabs"].append(
                        {
                            "name": sub_name,
                            "title": sub_title,
                            "button": sub_button,
                            "label": sub_label,
                        }
                    )
                revealer = _AnimatedCollapsible(sub_box, duration=220)
                nav.append(revealer)
                entry["revealer"] = revealer
                stack = self._subtab_stacks.get(name)
                if stack is not None and not getattr(
                    stack, "_peel_sidebar_connected", False
                ):
                    stack.connect(
                        "notify::visible-child", self._on_subtab_changed
                    )
                    stack._peel_sidebar_connected = True
            self._sidebar_pages.append(entry)
            section["entries"].append(entry)

        self._sidebar_empty_label = Gtk.Label(label="No settings found")
        self._sidebar_empty_label.add_css_class("dim-label")
        self._sidebar_empty_label.set_margin_top(24)
        self._sidebar_empty_label.set_margin_bottom(12)
        self._sidebar_empty_label.set_visible(False)
        nav.append(self._sidebar_empty_label)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        scrolled.set_child(nav)
        sidebar_box.append(scrolled)
        return sidebar_box

    def _on_nav_button_clicked(self, _button, name, sub_name):
        if sub_name is None:
            stack = self._subtab_stacks.get(name)
            specs = self._subtab_specs.get(name, [])
            if stack is not None and specs:
                last = self._last_subtab.get(name, specs[0][0])
                if last not in {sub for sub, _title in specs}:
                    last = specs[0][0]
                sub_name = last
        self._navigate_to(name, sub_name)

    def open_page(self, name: str, sub_name: str | None = None) -> bool:
        """Navigate to a settings page/subtab, used by --page deep links."""
        if name not in self._page_titles:
            return False
        specs = self._subtab_specs.get(name, [])
        valid_subtabs = {sub for sub, _title in specs}
        if sub_name is not None and sub_name not in valid_subtabs:
            return False
        self._navigate_to(name, sub_name)
        return True

    def _navigate_to(self, name: str, sub_name: str | None = None):
        if sub_name is None:
            stack = self._subtab_stacks.get(name)
            specs = self._subtab_specs.get(name, [])
            if stack is not None and specs:
                last = self._last_subtab.get(name, specs[0][0])
                if last not in {sub for sub, _title in specs}:
                    last = specs[0][0]
                stack.set_visible_child_name(last)
                self._last_subtab[name] = last
        else:
            stack = self._subtab_stacks.get(name)
            if stack is not None:
                stack.set_visible_child_name(sub_name)
                self._last_subtab[name] = sub_name
        self.stack.set_visible_child_name(name)
        if self.search_entry.get_text():
            self.search_entry.set_text("")
        self._sync_sidebar_selection()
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)

    def _on_search_changed(self, _entry):
        self._sync_sidebar_selection()

    def _on_stop_search(self, entry):
        if entry.get_text():
            entry.set_text("")
        self._sync_sidebar_selection()

    def _on_search_activate(self, _entry):
        for entry in self._sidebar_pages:
            if not entry["button"].get_visible():
                continue
            for sub in entry["subtabs"]:
                if sub["button"].get_visible():
                    self._navigate_to(entry["name"], sub["name"])
                    return
            self._navigate_to(entry["name"], None)
            return

    def _on_subtab_changed(self, stack, _param):
        name = self.stack.get_visible_child_name()
        if self._subtab_stacks.get(name) is stack:
            self._sync_sidebar_selection()

    def _sync_sidebar_selection(self):
        if not hasattr(self, "_sidebar_pages"):
            return
        name = self.stack.get_visible_child_name()
        page_names = {entry["name"] for entry in self._sidebar_pages}
        if name not in page_names:
            return
        stack = self._subtab_stacks.get(name)
        sub_name = stack.get_visible_child_name() if stack is not None else None
        if sub_name is not None:
            self._last_subtab[name] = sub_name
        active_key = (name, sub_name) if sub_name is not None else (name, None)
        for key, button in self._nav_buttons.items():
            if key == active_key:
                button.add_css_class("peel-nav-active")
            else:
                button.remove_css_class("peel-nav-active")
        self._refresh_sidebar_filter()

    def _refresh_sidebar_filter(self):
        tokens = self._query_tokens(self.search_entry.get_text())
        searching = bool(tokens)
        current_page = self.stack.get_visible_child_name()
        any_visible = False

        for entry in self._sidebar_pages:
            name = entry["name"]
            index = self._search_index.get(name, {})
            title = index.get("title", entry["title"])
            category = index.get("category", "")
            button = entry["button"]

            if not searching:
                page_visible = True
                matched_subs = None
            elif entry["subtabs"]:
                subtabs_index = index.get("subtabs", {})
                matched_subs = {
                    sub["name"]
                    for sub in entry["subtabs"]
                    if self._tokens_match(
                        tokens,
                        f"{category} {title} "
                        f"{subtabs_index.get(sub['name'], sub['title'])}",
                    )
                }
                page_visible = bool(matched_subs)
            else:
                matched_subs = None
                page_visible = self._tokens_match(
                    tokens,
                    f"{category} {title} {index.get('text', '')}",
                )

            button.set_visible(page_visible)
            if page_visible:
                any_visible = True

            revealer = entry["revealer"]
            if revealer is None:
                continue
            for sub in entry["subtabs"]:
                if searching:
                    sub["button"].set_visible(sub["name"] in matched_subs)
                else:
                    sub["button"].set_visible(True)
            reveal = page_visible and (
                searching or name == current_page
            )
            revealer.set_visible(page_visible)
            revealer.set_expanded(reveal)
            if entry["arrow"] is not None:
                entry["arrow"].set_from_icon_name(
                    "pan-down-symbolic" if reveal else "pan-end-symbolic"
                )

        for sidebar_section in getattr(self, "_sidebar_sections", []):
            section_visible = any(
                entry["button"].get_visible()
                for entry in sidebar_section["entries"]
            )
            sidebar_section["heading"].set_visible(section_visible)

        self._sidebar_empty_label.set_visible(searching and not any_visible)

    def _on_visible_page_changed(self, *_args):
        self._sync_sidebar_selection()
        self._update_page_title()

    def _update_page_title(self):
        name = self.stack.get_visible_child_name()
        title = self._page_titles.get(name, "Peel Settings")
        self.page_title.set_title(title)
        self.content_page.set_title(title)
        settings_page = name != "packages"
        self.apply_button.set_visible(settings_page)
        self.reset_button.set_visible(settings_page)

    def make_page(self, groups) -> Gtk.ScrolledWindow:
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        body.set_margin_top(18)
        body.set_margin_bottom(24)
        body.set_margin_start(18)
        body.set_margin_end(18)
        for group in groups:
            body.append(group)

        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=620)
        clamp.set_child(body)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_child(clamp)
        return scrolled

    def make_tabbed_page(self, key: str, tabs) -> Gtk.Widget:
        """Create a page whose module groups live in nested sidebar subtabs.

        ``tabs`` is an iterable of ``(name, title, groups)`` tuples. The
        window builds the vertical sidebar tree from these and switches the
        returned stack; no horizontal switcher is shown in the content area.
        """
        tabs = list(tabs)
        if len(tabs) <= 1:
            groups = tabs[0][2] if tabs else []
            return self.make_page(groups)

        stack = Adw.ViewStack()
        stack.set_hexpand(True)
        stack.set_vexpand(True)
        content = {}
        for name, title, groups in tabs:
            page = self.make_page(groups)
            content[name] = page
            stack.add_titled(page, name, title)
        self._subtab_stacks[key] = stack
        self._subtab_content[key] = content
        self._subtab_specs[key] = [
            (name, title) for name, title, _groups in tabs
        ]
        return stack


    def populate(self, settings: dict):
        self.settings = settings
        self.populate_theme(settings)
        self.populate_interface(settings)
        self.populate_bar(settings)
        self.populate_notifications(settings)
        self.populate_mango(settings)
        self.populate_displays(settings)
        self.populate_droidcam(settings)
        self.populate_apps(settings)
        self.populate_system(settings)
        self.populate_launcher(settings)
        self.populate_commands(settings)
        self.populate_dock(settings)
        self.populate_wallpaper(settings)

        if getattr(self, "preset_dropdown", None):
            self.preset_dropdown.set_selected(0)
        self.dirty = {key: False for key in self.dirty}
        self.apply_button.remove_css_class("suggested-action")

    def on_preset(self, dropdown, _param):
        index = dropdown.get_selected()
        if index <= 0 or index > len(self.presets):
            return
        preset = self.presets[index - 1]
        colors = preset.get("colors", {})
        for key, row in self.color_rows.items():
            if key in colors:
                row.set_hex(colors[key])
        for key, row in self.mango_color_rows.items():
            role = wp.MANGO_FROM_PALETTE.get(key)
            if role and role in colors:
                row.set_hex(colors[role])
        self.mark_dirty("colors")
        self.mark_dirty("mango")
        dropdown.set_selected(0)
        name = preset.get("name", "preset")
        self.toast(f"Applying {name}…")
        self.on_apply(None)

    def on_reset(self):
        self.settings = gen.load_settings(self.settings_path)
        self.saved_text = json.dumps(self.settings, indent=2) + "\n"
        self.populate(self.settings)
        self.toast("Reverted to the saved settings")


    def collect(self) -> dict:
        data = copy.deepcopy(self.settings)
        self.collect_theme(data)
        self.collect_interface(data)
        self.collect_bar(data)
        self.collect_notifications(data)
        self.collect_mango(data)
        self.collect_displays(data)
        self.collect_droidcam(data)
        self.collect_apps(data)
        self.collect_system(data)
        self.collect_launcher(data)
        self.collect_commands(data)
        self.collect_dock(data)
        self.collect_wallpaper(data)
        return gen.sanitize(data)

    def toast(self, message: str):
        toast = Adw.Toast(title=message, timeout=5)
        self.toast_overlay.add_toast(toast)

    def on_apply(self, _button):
        if not self.apply_button.get_sensitive():
            return
        if not any(self.dirty.values()):
            self.toast("Nothing to apply")
            return
        data = self.collect()
        previous_text = self.saved_text
        dirty = dict(self.dirty)
        self.apply_button.set_sensitive(False)
        self.apply_button.set_label("Applying…")
        threading.Thread(
            target=self.apply_worker,
            args=(data, previous_text, dirty),
            daemon=True,
        ).start()

    # ---- wallpaper events ---------------------------------------------

    def apply_worker(self, data: dict, previous_text: str, dirty: dict):
        try:
            success, message = self._apply(data, previous_text, dirty)
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            success, message = False, f"Unexpected error: {exc}"
        GLib.idle_add(self.apply_done, success, message)

    def _restore(self, dirs: gen.TargetDirs, previous_text: str) -> None:
        gen.atomic_write(self.settings_path, previous_text)
        run(
            [
                sys.executable,
                str(GEN_SCRIPT),
                "--settings",
                str(self.settings_path),
                "--restore-backup",
            ]
        )

    def _apply(self, data: dict, previous_text: str, dirty: dict) -> tuple[bool, str]:
        lock = acquire_apply_lock()
        if lock is None:
            return False, "Another Peel apply or wallpaper sync is still running"
        try:
            return self._apply_locked(data, previous_text, dirty)
        finally:
            release_apply_lock(lock)

    def _bar_needs_restart(
        self, dirs: gen.TargetDirs, data: dict, target_runtime: str, eww: str
    ) -> bool:
        if bar_runtime.runtime_of(self.settings) != target_runtime:
            return True
        if bar_runtime.bar_render_changed(self.settings, data):
            return True
        if not bar_runtime.bar_render_files_current(
            dirs, self.settings, target_runtime
        ):
            return True
        if target_runtime == "gtk":
            return not bar_runtime.ready_marker_ok()
        # If eww is not running, let the apply bring the configured bar back.
        return not ping_eww(eww)

    def _apply_locked(
        self, data: dict, previous_text: str, dirty: dict
    ) -> tuple[bool, str]:
        dirs = gen.TargetDirs()
        settings_text = json.dumps(data, indent=2) + "\n"
        previous_runtime = bar_runtime.runtime_of(self.settings)
        target_runtime = bar_runtime.runtime_of(data)
        previous_backend = notify_runtime.backend_of(self.settings)
        target_backend = notify_runtime.backend_of(data)
        notifications_switched = False
        eww = eww_binary()
        eww_available = shutil.which(eww) is not None
        if target_runtime == "eww" and not eww_available:
            return False, "eww was not found on PATH"
        bar_restart = self._bar_needs_restart(dirs, data, target_runtime, eww)

        # When the bar is being restarted, stop it before any generated file
        # changes: eww hot-reloads on write, and the GTK bar is restarted
        # explicitly after validation so a partial config is never rendered.
        if bar_restart:
            if previous_runtime == "gtk":
                stopped, detail = bar_runtime.stop_gtk_bar(dirs)
            elif eww_available:
                stopped = stop_bar(eww)
                detail = "" if stopped else "eww did not stop"
            else:
                stopped, detail = True, ""
            if not stopped:
                return False, (
                    f"Could not stop the {previous_runtime} bar; nothing was changed"
                    + (f": {detail}" if detail else "")
                )

        def recover_old_bar() -> None:
            if not bar_restart:
                return
            if previous_runtime == "gtk":
                bar_runtime.start_gtk_bar(dirs)
            elif eww_available:
                restored_revision = file_revision(dirs.eww)
                if restored_revision is not None:
                    restart_bar(
                        eww, dirs, self.settings, restored_revision, preflight=False
                    )

        def fail_apply(message: str) -> tuple[bool, str]:
            if (
                bar_restart
                and target_runtime == "gtk"
                and previous_runtime != "gtk"
            ):
                # A failed first GTK start may have left the unit enabled.
                bar_runtime.leave_gtk(dirs)
            try:
                self._restore(dirs, previous_text)
            except Exception as exc:  # noqa: BLE001 - always try to revive the bar
                message += f" (restore failed: {exc})"
            if notifications_switched:
                try:
                    notify_runtime.switch_backend(dirs, previous_backend)
                except Exception:
                    pass
            recover_old_bar()
            try:
                notify_runtime.sync_overlay(
                    dirs, previous_runtime, previous_backend
                )
            except Exception:
                pass
            return False, message

        try:
            gen.atomic_write(self.settings_path, settings_text)
            revision = int(time.time() * 1000)
            generator_args = [
                sys.executable,
                str(GEN_SCRIPT),
                "--settings",
                str(self.settings_path),
                "--revision",
                str(revision),
                "--no-system-commit",
            ]
            if not bar_restart:
                generator_args.append("--preserve-bar-revision")
            generated = run(generator_args, timeout=120)
        except Exception as exc:  # noqa: BLE001 - restore the old bar below
            return fail_apply(f"Generator failed: {exc}")
        if generated.returncode != 0:
            return fail_apply(
                f"Generator failed: {generated.stderr.strip() or generated.stdout.strip()}"
            )

        try:
            validation = validate_generated(dirs, data)
        except Exception as exc:  # noqa: BLE001 - restore the old bar below
            return fail_apply(f"Validation failed: {exc}")
        if validation:
            return fail_apply("Rejected: " + "; ".join(validation))

        summary: list[str] = []

        if bar_restart:
            if target_runtime == "gtk":
                applied, detail = bar_runtime.start_gtk_bar(dirs)
                if not applied:
                    return fail_apply("GTK bar did not start: " + detail)
                if previous_runtime == "eww":
                    disabled, detail = bar_runtime.disable_unit(
                        dirs, bar_runtime.EWW_UNIT
                    )
                    if not disabled:
                        return fail_apply(
                            "Could not disable eww-bar.service: " + detail
                        )
                summary.append("Bar (GTK)")
            else:
                if previous_runtime == "gtk":
                    # Stop/disable the GTK backend before eww takes back the bar.
                    left, detail = bar_runtime.leave_gtk(dirs)
                    if not left:
                        return fail_apply(
                            "Could not disable peel-bar.service: " + detail
                        )
                    enabled, detail = bar_runtime.enable_unit(
                        dirs, bar_runtime.EWW_UNIT
                    )
                    if not enabled:
                        return fail_apply(
                            "Could not enable eww-bar.service: " + detail
                        )
                applied, detail = restart_bar(eww, dirs, data, revision)
                if not applied:
                    return fail_apply(
                        "eww did not start with the new config: " + detail
                    )
                summary.append("Bar")

        if target_backend != previous_backend:
            notifications_switched = True
            switched, detail = notify_runtime.switch_backend(dirs, target_backend)
            if not switched:
                return fail_apply("Notification backend did not switch: " + detail)
            summary.append(
                "Notifications (SwayNC)"
                if target_backend == "swaync"
                else "Notifications (Peel GTK)"
            )
        swaync_started = notifications_switched and target_backend == "swaync"

        overlay_ok, overlay_detail = notify_runtime.sync_overlay(
            dirs, target_runtime, target_backend
        )
        if not overlay_ok:
            return fail_apply(
                "Notification overlay did not update: " + overlay_detail
            )

        dock_theme_changed = any(dirty[key] for key in ("colors", "wallpaper"))
        if dirty["dock"]:
            if data["dock"]["enabled"]:
                status = apply_dock(dirs, True)
                summary.append("Dock" if status == "live" else "Dock (saved)")
            else:
                status = apply_dock(dirs, False)
                summary.append("Dock (disabled)" if status == "removed" else "Dock (saved)")
        elif data["dock"]["enabled"] and dock_theme_changed:
            summary.append("Dock" if reload_dock() else "Dock (saved)")

        if any(
            dirty[key] for key in ("mango", "displays", "colors", "wallpaper")
        ):
            reloaded = reload_mango()
            if dirty["displays"]:
                summary.append("Displays" if reloaded else "Displays (saved)")
            if any(dirty[key] for key in ("mango", "colors", "wallpaper")):
                summary.append("Mango" if reloaded else "Mango (saved)")

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")):
            summary.append("kitty")
            summary.append("fuzzel")

        if dirty["launcher"]:
            summary.append("Launcher")

        if dirty["apps"] and data["apps"]["yazi"]["enabled"]:
            summary.append("Yazi (next launch)")

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")) and data["apps"][
            "nvim"
        ]["enabled"]:
            status = apply_neovim_theme(dirs)
            summary.append("Neovim" if status == "live" else "Neovim (next launch)")
        elif (
            dirty["apps"]
            and self.settings["apps"]["nvim"]["enabled"]
            and not data["apps"]["nvim"]["enabled"]
        ):
            summary.append("Neovim (theme removed)")

        if dirty["apps"] and data["apps"]["zed"]["enabled"]:
            summary.append(
                f"Zed (theme ready; pick {gen.zed_theme_name(data)} in Zed)"
            )
        elif dirty["apps"] and self.settings["apps"]["zed"]["enabled"]:
            summary.append("Zed (theme removed)")

        if any(dirty[key] for key in ("colors", "apps")) and data["apps"][
            "starship"
        ]["enabled"]:
            summary.append("Starship prompt (next prompt)")
        elif dirty["apps"] and self.settings["apps"]["starship"]["enabled"]:
            summary.append("Starship prompt (removed)")

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")) and data["apps"][
            "copyq"
        ]["enabled"]:
            status = apply_copyq_theme(dirs)
            if status == "live":
                summary.append("CopyQ")
            elif status == "saved":
                summary.append("CopyQ (next launch)")

        if (
            dirty["apps"]
            and data["apps"]["swaync"]["enabled"]
            and not swaync_started
        ):
            if reload_swaync():
                summary.append("SwayNC")
            else:
                summary.append("SwayNC (next launch)")
        elif (
            dirty["apps"]
            and self.settings["apps"]["swaync"]["enabled"]
            and not swaync_started
        ):
            reload_swaync()
            summary.append("SwayNC (restored)")

        if dirty["apps"] and data["apps"]["strata"]["enabled"]:
            if restart_strata():
                summary.append("Strata")
            else:
                summary.append("Strata (next launch)")

        if dirty["apps"] and data["apps"]["floorp"]["enabled"]:
            floorp_settings = data["apps"]["floorp"]
            pages_status = (
                gen.floorp_extension_status(dirs.floorp)
                if floorp_settings.get("pages", True)
                else "ready"
            )
            if pages_status == "busy":
                summary.append("Floorp (close Floorp and Apply again for page theming)")
            elif pages_status == "pending":
                summary.append("Floorp pages (launch Floorp once, then Apply again)")
            else:
                summary.append(
                    "Floorp (next launch)" if floorp_running() else "Floorp"
                )

        if any(dirty[key] for key in ("apps", "colors")) and data["apps"]["gtk"][
            "enabled"
        ]:
            apply_gtk(data)
            summary.append("GTK (next launch)")

        if any(dirty[key] for key in ("apps", "colors", "wallpaper")):
            if data["apps"].get("kvantum", {}).get("enabled", True):
                summary.append("Qt (next launch)")
            elif self.settings["apps"].get("kvantum", {}).get("enabled", True):
                summary.append("Qt (theme removed)")

        if dirty["apps"] and data["apps"]["gtklock"]["enabled"]:
            status = apply_gtklock(dirs, True)
            summary.append("Lock screen" if status == "live" else "Lock screen (next login)")
        elif dirty["apps"] and self.settings["apps"]["gtklock"]["enabled"]:
            apply_gtklock(dirs, False)
            summary.append("Lock screen (removed)")

        sddm_changed = dirty["apps"] and (
            data["apps"]["sddm"] != self.settings["apps"]["sddm"]
        )
        limine_changed = dirty["apps"] and (
            data["apps"]["limine"] != self.settings["apps"]["limine"]
        )
        system_dirty = (
            any(dirty[key] for key in ("colors", "wallpaper"))
            or sddm_changed
            or limine_changed
        )
        if system_dirty:
            installed = system_sync_installed()
            if data["apps"]["sddm"]["enabled"]:
                summary.append(
                    "SDDM (next logout)" if installed else "SDDM (root setup pending)"
                )
            elif sddm_changed:
                summary.append("SDDM (restored)")
            if data["apps"]["limine"]["enabled"]:
                summary.append(
                    "Limine (next reboot)" if installed else "Limine (root setup pending)"
                )
            elif limine_changed:
                summary.append("Limine (restored)")

        if dirty["wallpaper"]:
            if data["wallpaper"]["auto_sync"]:
                wp.install_units(LAUNCHER)
            else:
                wp.remove_units()

        if dirty["commands"]:
            summary.append("Peel commands")

        if dirty["droidcam"]:
            summary.append("DroidCam")

        if not summary:
            summary.append("settings")
        # The generator rewrites the staged manifest on every run, so commit
        # the marker on every successful apply to keep ready and manifest in
        # sync. The root helper is idempotent.
        try:
            gen.commit_system_stage(dirs, revision)
        except Exception as exc:  # noqa: BLE001 - staged output is optional
            summary.append(f"SDDM/Limine pending ({exc})")
        return True, "Applied: " + ", ".join(summary)

    def apply_done(self, success: bool, message: str):
        self.apply_button.set_sensitive(True)
        self.apply_button.set_label("Apply")
        if success:
            self.saved_text = json.dumps(self.settings, indent=2) + "\n"
            self.settings = gen.load_settings(self.settings_path)
            self.saved_text = json.dumps(self.settings, indent=2) + "\n"
            self.populate(self.settings)
            if hasattr(self, "refresh_system_checks"):
                self.refresh_system_checks()
        else:
            self.apply_button.add_css_class("suggested-action")
        self.toast(message)
        return False

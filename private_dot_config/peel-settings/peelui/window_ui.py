"""Main settings window UI construction, sidebar and navigation."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from peelgen.settings_pages import SETTINGS_PAGES  # noqa: E402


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


class _WindowUIMixin:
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
.peel-nav-section,
.peel-nav-section-label {
  font-size: 0.85em;
  font-weight: 700;
  color: alpha(@window_fg_color, 0.55);
}
button.peel-nav-section {
  padding: 10px 8px 3px 8px;
  min-height: 0;
  border-radius: 6px;
}
button.peel-nav-section:hover {
  background-color: alpha(@window_fg_color, 0.05);
}
button.peel-nav-toggle {
  padding: 4px;
  min-width: 24px;
  min-height: 24px;
  border-radius: 6px;
}
button.peel-nav-toggle:hover {
  background-color: alpha(@window_fg_color, 0.07);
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
            "games": self.build_games_page,
            "commands": self.build_commands_page,
            "system": self.build_system_page,
            "hardware": self.build_hardware_page,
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
                heading = Gtk.Button()
                heading.add_css_class("flat")
                heading.add_css_class("peel-nav-section")
                heading.set_hexpand(True)
                heading.set_halign(Gtk.Align.FILL)
                if section is not None:
                    heading.set_margin_top(8)
                heading_box = Gtk.Box(
                    orientation=Gtk.Orientation.HORIZONTAL, spacing=6
                )
                heading_box.set_valign(Gtk.Align.CENTER)
                heading_arrow = Gtk.Image.new_from_icon_name(
                    "pan-down-symbolic"
                )
                heading_arrow.set_pixel_size(14)
                heading_arrow.add_css_class("dim-label")
                heading_label = Gtk.Label(label=category)
                heading_label.add_css_class("peel-nav-section-label")
                heading_label.set_xalign(0.0)
                heading_label.set_hexpand(True)
                heading_box.append(heading_arrow)
                heading_box.append(heading_label)
                heading.set_child(heading_box)
                heading.set_tooltip_text(f"Collapse {category}")
                heading.connect(
                    "clicked",
                    self._on_sidebar_section_clicked,
                    category,
                )
                nav.append(heading)
                section = {
                    "title": category,
                    "heading": heading,
                    "label": heading_label,
                    "arrow": heading_arrow,
                    "expanded": True,
                    "entries": [],
                }
                self._sidebar_sections.append(section)
            specs = self._subtab_specs.get(name, [])
            button, label, arrow = self._make_sidebar_button(
                title, icon_name, with_arrow=False
            )
            button.set_tooltip_text(title)
            button.connect("clicked", self._on_nav_button_clicked, name, None)
            self._nav_buttons[(name, None)] = button
            toggle_button = None
            if specs:
                row = Gtk.Box(
                    orientation=Gtk.Orientation.HORIZONTAL, spacing=2
                )
                row.set_hexpand(True)
                row.append(button)
                toggle_button = Gtk.Button()
                toggle_button.add_css_class("flat")
                toggle_button.add_css_class("peel-nav-toggle")
                toggle_button.set_valign(Gtk.Align.CENTER)
                toggle_button.set_tooltip_text(f"Collapse {title} menu")
                arrow = Gtk.Image.new_from_icon_name("pan-end-symbolic")
                arrow.set_pixel_size(16)
                arrow.add_css_class("dim-label")
                toggle_button.set_child(arrow)
                toggle_button.connect(
                    "clicked",
                    self._on_subtab_toggle_clicked,
                    name,
                )
                row.append(toggle_button)
                container = row
            else:
                container = button
            nav.append(container)
            entry = {
                "name": name,
                "title": title,
                "button": button,
                "label": label,
                "arrow": arrow,
                "toggle": toggle_button,
                "container": container,
                "section": section,
                "expanded_override": None,
                "page_visible": True,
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

    def _on_sidebar_section_clicked(self, _button, category):
        for sidebar_section in self._sidebar_sections:
            if sidebar_section["title"] == category:
                sidebar_section["expanded"] = not sidebar_section["expanded"]
                break
        self._refresh_sidebar_filter()

    def _on_subtab_toggle_clicked(self, _button, name):
        tokens = self._query_tokens(self.search_entry.get_text())
        searching = bool(tokens)
        current_page = self.stack.get_visible_child_name()
        for entry in self._sidebar_pages:
            if entry["name"] != name or entry["revealer"] is None:
                continue
            if searching:
                expanded = True
            elif entry["expanded_override"] is not None:
                expanded = bool(entry["expanded_override"])
            else:
                expanded = name == current_page
            entry["expanded_override"] = not expanded
            break
        self._refresh_sidebar_filter()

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

            entry["page_visible"] = page_visible
            sidebar_section = entry.get("section")
            section_expanded = (
                searching
                or sidebar_section is None
                or bool(sidebar_section["expanded"])
            )
            entry_visible = page_visible and section_expanded
            button.set_visible(entry_visible)
            entry["container"].set_visible(entry_visible)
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
            if searching:
                sub_expanded = True
            elif entry["expanded_override"] is not None:
                sub_expanded = bool(entry["expanded_override"])
            else:
                sub_expanded = name == current_page
            reveal = entry_visible and sub_expanded
            revealer.set_visible(entry_visible)
            revealer.set_expanded(reveal)
            if entry["arrow"] is not None:
                entry["arrow"].set_from_icon_name(
                    "pan-down-symbolic" if reveal else "pan-end-symbolic"
                )
            if entry.get("toggle") is not None:
                entry["toggle"].set_tooltip_text(
                    f"Collapse {entry['title']} menu"
                    if reveal
                    else f"Expand {entry['title']} menu"
                )

        for sidebar_section in getattr(self, "_sidebar_sections", []):
            section_visible = any(
                entry.get("page_visible", False)
                for entry in sidebar_section["entries"]
            )
            sidebar_section["heading"].set_visible(section_visible)
            expanded = searching or bool(sidebar_section.get("expanded", True))
            sidebar_section["arrow"].set_from_icon_name(
                "pan-down-symbolic" if expanded else "pan-end-symbolic"
            )
            sidebar_section["heading"].set_tooltip_text(
                f"Collapse {sidebar_section['title']}"
                if expanded
                else f"Expand {sidebar_section['title']}"
            )

        self._sidebar_empty_label.set_visible(searching and not any_visible)

    def _on_visible_page_changed(self, *_args):
        self._sync_sidebar_selection()
        self._update_page_title()

    def _update_page_title(self):
        name = self.stack.get_visible_child_name()
        title = self._page_titles.get(name, "Peel Settings")
        self.page_title.set_title(title)
        self.content_page.set_title(title)
        settings_page = name not in ("packages", "hardware", "games")
        self.apply_button.set_visible(settings_page)
        self.reset_button.set_visible(settings_page)

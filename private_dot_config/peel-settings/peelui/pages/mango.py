"""Mango tab: layout, window colours, effects and custom keybindings."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from peelgen.mango_keybinds import (  # noqa: E402
    MODIFIERS,
    action_choices,
    action_hint,
    current_mango_keybindings,
    merge_keybindings,
    mode_choices,
)
from peelgen.schema import TargetDirs, normalize_mango_binding  # noqa: E402

from ..common import MANGO_COLOR_ROWS
from ..widgets import ColorRow, NumberRow, make_dropdown


class MangoPageMixin:
    def build_mango_page(self):
        self.mango_keybindings: list[dict] = [
            dict(item)
            for item in self.settings["mango"].get("keybindings", [])
        ]
        self.mango_binding_widgets: dict[int, dict] = {}
        self._mango_syncing = False
        self._mango_filter_syncing = False
        self._mango_search_timeout = 0
        self.mango_search_text = ""
        self.mango_filter_mode = "All modes"
        self.mango_filter_source = "All sources"
        self._refresh_mango_config_data()
        self.mango_rows = merge_keybindings(
            self.mango_current_bindings, self.mango_keybindings
        )
        return self.make_tabbed_page(
            "mango",
            [
                ("layout", "Layout", [self.build_mango_layout_group()]),
                ("colors", "Colors", [self.build_mango_colors_group()]),
                ("effects", "Effects", [self.build_mango_effects_group()]),
                (
                    "keybindings",
                    "Keybindings",
                    [self.build_mango_keybindings_group()],
                ),
            ]
        )

    def _refresh_mango_config_data(self) -> None:
        self.mango_current_bindings = current_mango_keybindings(
            TargetDirs().mango
        )
        self.mango_action_choices = action_choices(
            [*self.mango_current_bindings, *self.mango_keybindings]
        )
        self.mango_action_titles = {
            item["action"]: item["title"]
            for item in self.mango_action_choices
        }
        self.mango_mode_choices = mode_choices(
            self.mango_current_bindings, self.mango_keybindings
        )


    def build_mango_layout_group(self):
        group = Adw.PreferencesGroup(
            title="Window layout",
            description="Borders, gaps and transparency. Mango reloads its config automatically.",
        )
        mango = self.settings["mango"]

        def number(key, title, subtitle, low, high, step, digits, suffix=""):
            row = NumberRow(
                title,
                subtitle,
                mango[key],
                low,
                high,
                step,
                digits,
                lambda: self.mark_dirty("mango"),
                suffix,
            )
            self.mango_number_rows[key] = row
            group.add(row)

        number("border_width", "Border width", "Focused window outline", 0, 20, 1, 0, "px")
        number("border_radius", "Corner radius", "Window corner rounding", 0, 40, 1, 0, "px")
        number("gaps_inner", "Inner gaps", "Space between tiled windows", 0, 40, 1, 0, "px")
        number("gaps_outer", "Outer gaps", "Space around the layout", 0, 80, 1, 0, "px")

        focused = NumberRow(
            "Focused opacity",
            "Opacity of the focused window",
            mango["focused_opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("mango"),
            "%",
        )
        focused.scale = 0.01
        self.mango_number_rows["focused_opacity"] = focused
        group.add(focused)

        unfocused = NumberRow(
            "Unfocused opacity",
            "Opacity of inactive windows",
            mango["unfocused_opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("mango"),
            "%",
        )
        unfocused.scale = 0.01
        self.mango_number_rows["unfocused_opacity"] = unfocused
        group.add(unfocused)
        return group

    def build_mango_colors_group(self):
        group = Adw.PreferencesGroup(
            title="Window colors",
            description="Applied to Mango, then reloaded with mmsg.",
        )
        for key, title, subtitle in MANGO_COLOR_ROWS:
            row = ColorRow(
                key,
                title,
                subtitle,
                self.settings["mango"]["colors"][key],
                lambda: self.mark_dirty("mango"),
            )
            self.mango_color_rows[key] = row
            group.add(row)
        return group

    def build_mango_effects_group(self):
        group = Adw.PreferencesGroup(title="Effects")
        for key, title, subtitle in (
            ("blur", "Blur", "Blur transparent windows"),
            ("shadow", "Shadows", "Draw window shadows"),
        ):
            row = Adw.SwitchRow(title=title, subtitle=subtitle)
            row.connect("notify::active", lambda *_: self.mark_dirty("mango"))
            self.mango_switch_rows[key] = row
            group.add(row)
        return group

    def build_mango_keybindings_group(self):
        self.mango_keybindings_group = Adw.PreferencesGroup(
            title="Mango keybindings",
            description=(
                "Current Mango keybindings and Peel overrides in one table. "
                "Pick a mode, choose up to two modifiers, click Set key and "
                "press the key, choose an action and enter its value. Editing "
                "a hand-written binding stores an override in the generated "
                "conf.d/peel.conf fragment; keybinds.conf is never modified."
            ),
        )

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.set_margin_top(6)
        toolbar.set_margin_bottom(6)
        toolbar.set_margin_start(8)
        toolbar.set_margin_end(8)

        self.mango_keybinding_search = Gtk.SearchEntry()
        self.mango_keybinding_search.set_placeholder_text(
            "Search key, action, value…"
        )
        self.mango_keybinding_search.set_hexpand(True)
        self.mango_keybinding_search.connect(
            "search-changed", self._on_mango_search_changed
        )
        toolbar.append(self.mango_keybinding_search)

        self.mango_mode_filter = Gtk.DropDown.new_from_strings(
            self._mango_mode_filter_options()
        )
        self.mango_mode_filter.set_valign(Gtk.Align.CENTER)
        self.mango_mode_filter.set_tooltip_text("Filter by key mode")
        self.mango_mode_filter.connect(
            "notify::selected", self._on_mango_mode_filter_changed
        )
        toolbar.append(self.mango_mode_filter)

        self.mango_source_filter = Gtk.DropDown.new_from_strings(
            self._mango_source_filter_options()
        )
        self.mango_source_filter.set_valign(Gtk.Align.CENTER)
        self.mango_source_filter.set_tooltip_text(
            "Filter by binding source"
        )
        self.mango_source_filter.connect(
            "notify::selected", self._on_mango_source_filter_changed
        )
        toolbar.append(self.mango_source_filter)

        self.mango_binding_add_button = Gtk.Button(label="Add")
        self.mango_binding_add_button.set_valign(Gtk.Align.CENTER)
        self.mango_binding_add_button.set_tooltip_text(
            "Add a keybinding at the top of the table"
        )
        self.mango_binding_add_button.connect(
            "clicked", self._add_mango_binding
        )
        toolbar.append(self.mango_binding_add_button)

        toolbar_wrap = Adw.PreferencesRow()
        toolbar_wrap.set_activatable(False)
        toolbar_wrap.set_selectable(False)
        toolbar_wrap.set_child(toolbar)
        self.mango_keybindings_group.add(toolbar_wrap)

        self.mango_bindings_host = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=0
        )
        self.mango_bindings_host.set_hexpand(True)
        table_scroller = Gtk.ScrolledWindow()
        table_scroller.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER
        )
        table_scroller.set_propagate_natural_height(True)
        table_scroller.set_hexpand(True)
        table_scroller.set_child(self.mango_bindings_host)
        table_wrap = Adw.PreferencesRow()
        table_wrap.set_activatable(False)
        table_wrap.set_selectable(False)
        table_wrap.set_child(table_scroller)
        self.mango_keybindings_group.add(table_wrap)

        self._sync_mango_filters()
        self._rebuild_mango_bindings()
        return self.mango_keybindings_group

    def _mango_mode_filter_options(self) -> list[str]:
        return ["All modes", *self.mango_mode_choices]

    @staticmethod
    def _mango_source_filter_options() -> list[str]:
        return ["All sources", "Peel overrides", "Config files"]

    def _sync_mango_filters(self) -> None:
        if not hasattr(self, "mango_mode_filter"):
            return
        self._mango_filter_syncing = True
        try:
            modes = self._mango_mode_filter_options()
            if self.mango_filter_mode not in modes:
                self.mango_filter_mode = "All modes"
            self.mango_mode_filter.set_model(Gtk.StringList.new(modes))
            self.mango_mode_filter.set_selected(
                modes.index(self.mango_filter_mode)
            )
            sources = self._mango_source_filter_options()
            if self.mango_filter_source not in sources:
                self.mango_filter_source = "All sources"
            self.mango_source_filter.set_model(
                Gtk.StringList.new(sources)
            )
            self.mango_source_filter.set_selected(
                sources.index(self.mango_filter_source)
            )
        finally:
            self._mango_filter_syncing = False

    def _cancel_mango_filter_timeout(self) -> None:
        if self._mango_search_timeout:
            GLib.source_remove(self._mango_search_timeout)
            self._mango_search_timeout = 0

    def _on_mango_search_changed(self, entry: Gtk.SearchEntry) -> None:
        if self._mango_filter_syncing:
            return
        self.mango_search_text = entry.get_text().strip()
        self._cancel_mango_filter_timeout()
        self._mango_search_timeout = GLib.timeout_add(
            120, self._apply_mango_filters_timeout
        )

    def _apply_mango_filters_timeout(self) -> bool:
        self._mango_search_timeout = 0
        self._apply_mango_filters()
        return False

    def _apply_mango_filters_now(self) -> None:
        self._cancel_mango_filter_timeout()
        self._apply_mango_filters()

    def _on_mango_mode_filter_changed(
        self, dropdown: Gtk.DropDown, _param
    ) -> None:
        if self._mango_filter_syncing:
            return
        model = dropdown.get_model()
        index = dropdown.get_selected()
        if model is None or not (0 <= index < model.get_n_items()):
            return
        self.mango_filter_mode = model.get_string(index)
        self._apply_mango_filters_now()

    def _on_mango_source_filter_changed(
        self, dropdown: Gtk.DropDown, _param
    ) -> None:
        if self._mango_filter_syncing:
            return
        model = dropdown.get_model()
        index = dropdown.get_selected()
        if model is None or not (0 <= index < model.get_n_items()):
            return
        self.mango_filter_source = model.get_string(index)
        self._apply_mango_filters_now()

    def _apply_mango_filters(self) -> None:
        if not hasattr(self, "mango_bindings_host"):
            return
        visible_count = 0
        for index, row_data in enumerate(self.mango_rows):
            matches = self._mango_row_matches_filters(row_data)
            widgets = self.mango_binding_widgets.get(index)
            if widgets is not None:
                widgets["root"].set_visible(matches)
            if matches:
                visible_count += 1
        if self.mango_no_matches_label is not None:
            self.mango_no_matches_label.set_visible(
                bool(self.mango_rows) and visible_count == 0
            )
        if hasattr(self, "mango_keybindings_group"):
            if visible_count == len(self.mango_rows):
                title = f"Mango keybindings ({len(self.mango_rows)})"
            else:
                title = (
                    f"Mango keybindings ({visible_count} of "
                    f"{len(self.mango_rows)})"
                )
            self.mango_keybindings_group.set_title(title)

    def _mango_row_matches_filters(self, row_data: dict) -> bool:
        binding = row_data["binding"]
        mode = str(binding.get("mode") or "default")
        if (
            self.mango_filter_mode != "All modes"
            and mode != self.mango_filter_mode
        ):
            return False
        if self.mango_filter_source == "Peel overrides":
            if not row_data.get("managed"):
                return False
        elif self.mango_filter_source == "Config files":
            if row_data.get("managed"):
                return False
        tokens = self.mango_search_text.casefold().split()
        if not tokens:
            return True
        action = str(binding.get("action") or "")
        explanation = self.mango_action_titles.get(action, "")
        haystack = " ".join(
            [
                mode,
                str(binding.get("mods") or ""),
                str(binding.get("key") or ""),
                action,
                str(binding.get("args") or ""),
                str(binding.get("label") or ""),
                explanation,
                str(row_data.get("source") or ""),
            ]
        ).casefold()
        return all(token in haystack for token in tokens)

    # ---- Keybinding table helpers -------------------------------------

    def _clear_box(self, box: Gtk.Widget) -> None:
        while (child := box.get_first_child()) is not None:
            box.remove(child)

    @staticmethod
    def _split_mango_mods(value) -> list[str]:
        parts: list[str] = []
        for part in str(value or "NONE").upper().split("+"):
            part = part.strip()
            if part and part != "NONE" and part not in parts:
                parts.append(part)
        return parts

    @classmethod
    def _combine_mango_mods(cls, *values: str) -> str:
        parts: list[str] = []
        for value in values:
            for part in cls._split_mango_mods(value):
                if part not in parts:
                    parts.append(part)
        return "+".join(parts) if parts else "NONE"

    def _rebuild_mango_bindings(self) -> None:
        if not hasattr(self, "mango_bindings_host"):
            return
        self._cancel_mango_filter_timeout()
        self._clear_box(self.mango_bindings_host)
        self.mango_binding_widgets = {}
        self.mango_no_matches_label = None

        self._mango_column_groups = [
            Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
            for _ in range(4)
        ]

        header_grid = Gtk.Grid()
        header_grid.set_column_spacing(6)
        header_grid.set_margin_top(6)
        header_grid.set_margin_bottom(4)
        header_grid.set_margin_start(8)
        header_grid.set_margin_end(8)
        header_grid.set_hexpand(True)
        headers = ("Mode", "Modifiers", "Key", "Action", "Value")
        for column, title in enumerate(headers):
            label = Gtk.Label(label=title, xalign=0)
            label.add_css_class("heading")
            if column < 4:
                self._mango_column_groups[column].add_widget(label)
            else:
                label.set_hexpand(True)
            header_grid.attach(label, column, 0, 1, 1)
        self.mango_bindings_host.append(header_grid)

        body_content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=0
        )
        body_content.set_hexpand(True)

        rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        rows_box.set_margin_start(8)
        rows_box.set_margin_end(8)
        rows_box.set_margin_bottom(6)
        rows_box.set_hexpand(True)
        body_content.append(rows_box)

        if not self.mango_rows:
            empty = Gtk.Label(
                label=(
                    "No Mango keybindings found. Click Add to create one."
                ),
                xalign=0,
            )
            empty.set_wrap(True)
            empty.add_css_class("dim-label")
            empty.set_margin_top(10)
            empty.set_margin_bottom(4)
            empty.set_margin_start(10)
            empty.set_margin_end(10)
            body_content.append(empty)
        else:
            no_matches = Gtk.Label(
                label="No keybindings match the current search or filters.",
                xalign=0,
            )
            no_matches.set_wrap(True)
            no_matches.add_css_class("dim-label")
            no_matches.set_visible(False)
            no_matches.set_margin_top(10)
            no_matches.set_margin_bottom(4)
            no_matches.set_margin_start(10)
            no_matches.set_margin_end(10)
            self.mango_no_matches_label = no_matches
            body_content.append(no_matches)

        body_scroller = Gtk.ScrolledWindow()
        body_scroller.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC
        )
        body_scroller.set_propagate_natural_height(True)
        body_scroller.set_min_content_height(160)
        body_scroller.set_max_content_height(520)
        body_scroller.set_hexpand(True)
        body_scroller.set_child(body_content)
        self.mango_bindings_host.append(body_scroller)

        for index, row_data in enumerate(self.mango_rows):
            binding = row_data["binding"]
            row_grid = Gtk.Grid()
            row_grid.set_column_spacing(6)
            row_grid.set_hexpand(True)
            row_grid.set_valign(Gtk.Align.CENTER)

            mode = str(binding.get("mode") or "default")
            mode_label = Gtk.Label(label=mode, xalign=0)
            mode_label.set_tooltip_text(f"Key mode: {mode}")
            self._mango_column_groups[0].add_widget(mode_label)
            row_grid.attach(mode_label, 0, 0, 1, 1)

            mods = str(binding.get("mods") or "NONE").upper()
            mods_text = (
                "None"
                if mods in ("", "NONE")
                else mods.replace("+", " + ")
            )
            mods_label = Gtk.Label(label=mods_text, xalign=0)
            mods_label.set_tooltip_text(f"Modifiers: {mods_text}")
            self._mango_column_groups[1].add_widget(mods_label)
            row_grid.attach(mods_label, 1, 0, 1, 1)

            key = str(binding.get("key") or "")
            key_label = Gtk.Label(label=key or "Not set", xalign=0.5)
            key_label.set_ellipsize(Pango.EllipsizeMode.END)
            key_label.set_width_chars(8)
            key_label.set_max_width_chars(8)
            key_label.set_tooltip_text(key or "No key set")
            self._mango_column_groups[2].add_widget(key_label)
            row_grid.attach(key_label, 2, 0, 1, 1)

            action = str(binding.get("action") or "")
            explanation = self.mango_action_titles.get(action, "Mango action")
            action_label = Gtk.Label(label=action, xalign=0)
            action_label.set_ellipsize(Pango.EllipsizeMode.END)
            action_label.set_width_chars(20)
            action_label.set_max_width_chars(30)
            action_label.set_tooltip_text(f"{action}: {explanation}")
            self._mango_column_groups[3].add_widget(action_label)
            row_grid.attach(action_label, 3, 0, 1, 1)

            args = str(binding.get("args") or "")
            value_label = Gtk.Label(label=args, xalign=0)
            value_label.set_ellipsize(Pango.EllipsizeMode.END)
            value_label.set_hexpand(True)
            value_label.set_tooltip_text(args or "No value")
            row_grid.attach(value_label, 4, 0, 1, 1)

            edit_button = Gtk.Button.new_from_icon_name(
                "document-edit-symbolic"
            )
            edit_button.add_css_class("flat")
            edit_button.set_valign(Gtk.Align.CENTER)
            edit_button.set_tooltip_text("Edit keybinding")
            edit_button.connect(
                "clicked",
                lambda *_args, i=index: self._edit_mango_binding(i),
            )
            row_grid.attach(edit_button, 5, 0, 1, 1)

            delete_button = Gtk.Button.new_from_icon_name(
                "user-trash-symbolic"
            )
            delete_button.add_css_class("flat")
            delete_button.set_valign(Gtk.Align.CENTER)
            delete_button.set_sensitive(bool(row_data.get("managed")))
            delete_button.set_tooltip_text(
                self._mango_remove_tooltip(row_data)
            )
            delete_button.connect(
                "clicked",
                lambda *_args, i=index: self._remove_mango_binding(i),
            )
            row_grid.attach(delete_button, 6, 0, 1, 1)

            rows_box.append(row_grid)
            self.mango_binding_widgets[index] = {"root": row_grid}

        self._apply_mango_filters()

    @staticmethod
    def _mango_remove_tooltip(row_data: dict) -> str:
        if not row_data.get("managed"):
            return (
                "Defined in keybinds.conf — edit and save to create an "
                "override"
            )
        if row_data.get("original_current") is not None:
            return "Revert override to the original keybinding"
        return "Remove keybinding"

    def _edit_mango_binding(self, index: int) -> None:
        if 0 <= index < len(self.mango_rows):
            self._open_mango_binding_dialog(index)

    def _add_mango_binding(self, *_args) -> None:
        managed_count = sum(
            1 for row in self.mango_rows if row.get("managed")
        )
        if managed_count >= 128:
            self.toast("Peel supports up to 128 managed keybindings")
            return
        self._open_mango_binding_dialog(None)

    def _remove_mango_binding(self, index: int) -> None:
        if not (0 <= index < len(self.mango_rows)):
            return
        row_data = self.mango_rows[index]
        original = row_data.get("original_current")
        if original is not None:
            row_data["binding"] = dict(original)
            row_data["managed"] = False
        else:
            del self.mango_rows[index]
        self._rebuild_mango_bindings()
        self.mark_dirty("mango")

    def _clear_mango_filters(self) -> None:
        self.mango_search_text = ""
        self.mango_filter_mode = "All modes"
        self.mango_filter_source = "All sources"
        if hasattr(self, "mango_keybinding_search"):
            self._mango_filter_syncing = True
            try:
                self.mango_keybinding_search.set_text("")
                self._sync_mango_filters()
            finally:
                self._mango_filter_syncing = False

    def _open_mango_binding_dialog(self, index: int | None) -> None:
        editing = index is not None
        if editing:
            row_data = self.mango_rows[index]
            binding = dict(row_data["binding"])
            source = str(row_data.get("source") or "")
            allow_remove = bool(row_data.get("managed"))
            remove_tooltip = self._mango_remove_tooltip(row_data)
            description = (
                f"Current binding from {source}. Saving creates an "
                "override in conf.d/peel.conf; the original file is "
                "untouched."
                if not row_data.get("managed")
                else (
                    "Peel override saved in conf.d/peel.conf and loaded "
                    "after keybinds.conf."
                )
            )
        else:
            row_data = None
            binding = {
                "mode": "default",
                "mods": "SUPER",
                "key": "",
                "action": "spawn",
                "args": "",
                "label": "",
            }
            source = ""
            allow_remove = False
            remove_tooltip = ""
            description = (
                "Added at the top of the table as a Peel override in "
                "conf.d/peel.conf."
            )

        dialog = Adw.Dialog()
        dialog.set_title("Edit keybinding" if editing else "Add keybinding")
        dialog.set_content_width(580)
        dialog.set_content_height(580)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dialog.close())
        header.pack_start(cancel)
        if allow_remove:
            remove_button = Gtk.Button.new_from_icon_name(
                "user-trash-symbolic"
            )
            remove_button.add_css_class("flat")
            remove_button.set_tooltip_text(remove_tooltip)

            def on_remove(*_args):
                dialog.close()
                if editing:
                    self._remove_mango_binding(index)

            remove_button.connect("clicked", on_remove)
            header.pack_start(remove_button)
        save = Gtk.Button(label="Save" if editing else "Add")
        save.add_css_class("suggested-action")
        header.pack_end(save)
        toolbar.add_top_bar(header)

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Keybinding", description=description
        )

        modes = list(self.mango_mode_choices)
        mode = str(binding.get("mode") or "default")
        if mode not in modes:
            modes.append(mode)
        mode_row = Adw.ComboRow(
            title="Mode", model=Gtk.StringList.new(modes)
        )
        mode_row.set_selected(modes.index(mode))
        mode_row.connect(
            "notify::selected",
            lambda row, _param: binding.__setitem__(
                "mode", modes[row.get_selected()]
            ),
        )
        group.add(mode_row)

        mod_parts = self._split_mango_mods(binding.get("mods"))
        first_mod = mod_parts[0] if len(mod_parts) > 0 else "NONE"
        second_mod = mod_parts[1] if len(mod_parts) > 1 else "NONE"
        third_mod = (
            "+".join(mod_parts[2:]) if len(mod_parts) > 2 else "NONE"
        )
        first_options = [*MODIFIERS, "NONE"]
        if first_mod not in first_options:
            first_options.append(first_mod)
        second_options = ["NONE", *MODIFIERS]
        if second_mod not in second_options:
            second_options.append(second_mod)
        third_options = ["NONE", *MODIFIERS]
        if third_mod not in third_options:
            third_options.append(third_mod)
        first_row = Adw.ComboRow(
            title="First modifier",
            model=Gtk.StringList.new(first_options),
        )
        first_row.set_selected(first_options.index(first_mod))
        second_row = Adw.ComboRow(
            title="Second modifier",
            model=Gtk.StringList.new(second_options),
        )
        second_row.set_selected(second_options.index(second_mod))
        third_row = Adw.ComboRow(
            title="Third modifier",
            model=Gtk.StringList.new(third_options),
        )
        third_row.set_selected(third_options.index(third_mod))

        def update_mods(*_args):
            first_index = first_row.get_selected()
            second_index = second_row.get_selected()
            third_index = third_row.get_selected()
            first = (
                first_options[first_index]
                if 0 <= first_index < len(first_options)
                else "NONE"
            )
            second = (
                second_options[second_index]
                if 0 <= second_index < len(second_options)
                else "NONE"
            )
            third = (
                third_options[third_index]
                if 0 <= third_index < len(third_options)
                else "NONE"
            )
            binding["mods"] = self._combine_mango_mods(
                first, second, third
            )

        first_row.connect("notify::selected", update_mods)
        second_row.connect("notify::selected", update_mods)
        third_row.connect("notify::selected", update_mods)
        group.add(first_row)
        group.add(second_row)
        group.add(third_row)

        key_row = Adw.ActionRow(
            title="Key",
            subtitle=str(binding.get("key") or "No key selected"),
        )
        key_button = Gtk.Button(
            label="Change key…" if binding.get("key") else "Set key…"
        )
        key_button.set_valign(Gtk.Align.CENTER)
        key_row.add_suffix(key_button)
        group.add(key_row)

        error = Gtk.Label(xalign=0)
        error.set_wrap(True)
        error.add_css_class("error")
        error.set_visible(False)

        def set_key(name: str) -> None:
            binding["key"] = name
            key_row.set_subtitle(name)
            key_button.set_label("Change key…")
            error.set_visible(False)

        key_button.connect(
            "clicked",
            lambda *_args: self._capture_mango_key_dialog(
                set_key, parent=dialog
            ),
        )

        action_row = Adw.ActionRow(title="Action")
        action_button = Gtk.MenuButton()
        action_button.set_valign(Gtk.Align.CENTER)
        action_label = Gtk.Label(xalign=0)
        action_label.set_ellipsize(Pango.EllipsizeMode.END)
        action_label.set_width_chars(16)
        action_label.set_max_width_chars(24)
        action_button.set_child(action_label)
        action_row.add_suffix(action_button)
        group.add(action_row)

        value_row = Adw.EntryRow(title="Value")
        value_row.set_text(str(binding.get("args") or ""))
        value_row.connect(
            "changed",
            lambda *_args: binding.__setitem__(
                "args", value_row.get_text()
            ),
        )
        group.add(value_row)
        group.add(error)

        def update_action_display() -> None:
            action = str(binding.get("action") or "spawn")
            explanation = self.mango_action_titles.get(
                action, "Custom Mango action"
            )
            action_label.set_text(action)
            action_button.set_tooltip_text(
                f"Action: {action} — {explanation}"
            )
            hint = action_hint(action)
            value_row.set_tooltip_text(
                f"Example: {hint}" if hint else "No value needed"
            )

        def on_action_chosen(action: str) -> None:
            binding["action"] = action
            binding["args"] = ""
            if action not in self.mango_action_titles:
                self.mango_action_titles[action] = "Custom Mango action"
            if all(
                choice["action"] != action
                for choice in self.mango_action_choices
            ):
                self.mango_action_choices.append(
                    {
                        "action": action,
                        "title": "Custom Mango action",
                        "hint": "",
                        "group": "Custom",
                    }
                )
            update_action_display()
            value_row.set_text("")
            error.set_visible(False)

        update_action_display()
        self._attach_mango_action_popover(action_button, on_action_chosen)

        page.add(group)
        toolbar.set_content(page)
        dialog.set_child(toolbar)

        def on_save(*_args):
            normalized = normalize_mango_binding(binding)
            if normalized is None:
                error.set_label(
                    "Set a key and use a valid mode, modifiers, key and "
                    "action."
                )
                error.set_visible(True)
                return
            if editing:
                row_data["binding"] = normalized
                row_data["managed"] = True
            else:
                self.mango_rows.insert(
                    0,
                    {
                        "binding": normalized,
                        "managed": True,
                        "original_current": None,
                        "source": "peel.conf",
                    },
                )
                self._clear_mango_filters()
            dialog.close()
            self._rebuild_mango_bindings()
            self.mark_dirty("mango")

        save.connect("clicked", on_save)
        dialog.present(self)

    def _capture_mango_key_dialog(self, on_key, parent=None) -> None:
        dialog = Adw.Dialog()
        dialog.set_title("Set key")
        dialog.set_content_width(400)
        dialog.set_content_height(170)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dialog.close())
        header.pack_start(cancel)
        toolbar.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_focusable(True)
        title = Gtk.Label(label="Press a key…")
        title.add_css_class("title-3")
        hint = Gtk.Label(
            label=(
                "Modifiers are chosen with the modifier dropdowns. "
                "Click Cancel to keep the current key."
            )
        )
        hint.set_wrap(True)
        hint.add_css_class("dim-label")
        box.append(title)
        box.append(hint)
        toolbar.set_content(box)
        dialog.set_child(toolbar)

        ignored = {
            "Super_L",
            "Super_R",
            "Control_L",
            "Control_R",
            "Alt_L",
            "Alt_R",
            "Shift_L",
            "Shift_R",
            "Meta_L",
            "Meta_R",
            "ISO_Level3_Shift",
            "Caps_Lock",
            "Num_Lock",
        }

        def on_key_pressed(_controller, keyval, _keycode, _state):
            name = Gdk.keyval_name(keyval)
            if not name or name in ignored:
                return True
            on_key(name)
            dialog.close()
            return True

        controller = Gtk.EventControllerKey.new()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        controller.connect("key-pressed", on_key_pressed)
        box.add_controller(controller)
        dialog.present(parent or self)
        GLib.idle_add(lambda: box.grab_focus() or False)

    def _attach_mango_action_popover(self, button: Gtk.MenuButton, on_choose):
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Filter actions")
        search.set_margin_top(8)
        search.set_margin_bottom(6)
        search.set_margin_start(8)
        search.set_margin_end(8)
        box.append(search)

        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        action_rows: list[tuple[Adw.ActionRow, str]] = []

        for choice in self.mango_action_choices:
            action = choice["action"]
            explanation = choice.get("title") or "Mango action"
            hint = choice.get("hint") or ""
            subtitle = (
                f"{explanation} · example: {hint}"
                if hint
                else explanation
            )
            row = Adw.ActionRow(title=action, subtitle=subtitle)
            listbox.append(row)
            action_rows.append((row, action))

        custom_row = Adw.ActionRow(
            title="Custom action…",
            subtitle="Type a Mango action name that is not listed",
        )
        listbox.append(custom_row)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC
        )
        scrolled.set_min_content_width(360)
        scrolled.set_min_content_height(140)
        scrolled.set_max_content_height(320)
        scrolled.set_propagate_natural_height(True)
        scrolled.set_child(listbox)
        box.append(scrolled)
        popover.set_child(box)

        def on_search(_entry):
            tokens = search.get_text().strip().casefold().split()
            for row, action in action_rows:
                haystack = (
                    f"{row.get_title()} {row.get_subtitle()} {action}"
                ).casefold()
                row.set_visible(all(token in haystack for token in tokens))
            custom_row.set_visible(not tokens)

        search.connect("search-changed", on_search)

        def on_activate(_listbox, row):
            popover.popdown()
            if row is custom_row:
                self._prompt_custom_action(on_choose)
                return
            for candidate, action in action_rows:
                if candidate is row:
                    on_choose(action)
                    return

        listbox.connect("row-activated", on_activate)
        button.set_popover(popover)

    def _prompt_custom_action(self, on_choose) -> None:
        dialog = Adw.Dialog()
        dialog.set_title("Custom action")
        dialog.set_content_width(420)
        dialog.set_content_height(200)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dialog.close())
        header.pack_start(cancel)
        use = Gtk.Button(label="Use")
        use.add_css_class("suggested-action")
        header.pack_end(use)
        toolbar.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        entry = Adw.EntryRow(title="Mango action name")
        box.append(entry)
        error = Gtk.Label(xalign=0)
        error.add_css_class("error")
        error.set_visible(False)
        box.append(error)
        toolbar.set_content(box)
        dialog.set_child(toolbar)

        def on_use(*_args):
            action = entry.get_text().strip()
            if not action or any(
                char in action for char in ", =\t\r\n"
            ):
                error.set_label(
                    "Use a single action name with no spaces or commas."
                )
                error.set_visible(True)
                return
            on_choose(action)
            dialog.close()

        use.connect("clicked", on_use)
        entry.connect("activate", on_use)
        dialog.present(self)

    # ---- Apps groups --------------------------------------------------

    def populate_mango(self, settings: dict):
        for key, row in self.mango_color_rows.items():
            row.set_hex(settings["mango"]["colors"].get(key, "#000000"))
        for key, row in self.mango_number_rows.items():
            row.set_value(settings["mango"].get(key, 0))
        for key, row in self.mango_switch_rows.items():
            row.set_active(bool(settings["mango"].get(key, True)))
        self.mango_keybindings = [
            dict(item)
            for item in settings["mango"].get("keybindings", [])
        ]
        self._refresh_mango_config_data()
        self.mango_rows = merge_keybindings(
            self.mango_current_bindings, self.mango_keybindings
        )
        self._sync_mango_filters()
        self._rebuild_mango_bindings()

    def collect_mango(self, data: dict):
        data["mango"] = {
            "border_width": round(
                self.mango_number_rows["border_width"].get_value()
            ),
            "border_radius": round(
                self.mango_number_rows["border_radius"].get_value()
            ),
            "gaps_inner": round(self.mango_number_rows["gaps_inner"].get_value()),
            "gaps_outer": round(self.mango_number_rows["gaps_outer"].get_value()),
            "focused_opacity": self.mango_number_rows[
                "focused_opacity"
            ].get_value(),
            "unfocused_opacity": self.mango_number_rows[
                "unfocused_opacity"
            ].get_value(),
            "blur": self.mango_switch_rows["blur"].get_active(),
            "shadow": self.mango_switch_rows["shadow"].get_active(),
            "keybindings": [
                normalized
                for normalized in (
                    normalize_mango_binding(row["binding"])
                    for row in self.mango_rows
                    if row.get("managed")
                )
                if normalized is not None
            ],
            "colors": {
                key: row.get_hex() for key, row in self.mango_color_rows.items()
            },
        }

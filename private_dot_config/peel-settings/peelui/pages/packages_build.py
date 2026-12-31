"""Packages page construction: maintenance, graph and table widgets."""

from __future__ import annotations

import threading
import time
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from .. import packages as packages_mod  # noqa: E402
from .packages_shared import (  # noqa: E402
    PACKAGE_CONTEXT_ACTIONS,
    PACKAGE_FILTER_LABELS,
    PACKAGE_FILTER_MODES,
    PACKAGE_PROGRESS_ACTION_KINDS,
    PackageRow,
)

class PackagesBuildMixin:
    def build_packages_page(self):
        self._packages_seq = 0
        self._packages_checking = False
        self._packages_action_running = False
        self._packages_status: packages_mod.PackageStatus | None = None
        self._packages_timestamp = ""
        self._packages_aur_rows: dict[str, tuple[Adw.ActionRow, Gtk.Button]] = {}
        self._packages_rendering = False
        self._packages_catalog: list[packages_mod.PackageInfo] = []
        self._packages_catalog_names: set[str] = set()
        self._packages_rows_by_name: dict[str, PackageRow] = {}
        self._packages_aur_search_rows: list[PackageRow] = []
        self._packages_aur_search_names: set[str] = set()
        self._packages_aur_search_seq = 0
        self._packages_aur_searching = False
        self._packages_aur_search_error = ""
        self._packages_aur_search_query = ""
        self._packages_aur_search_source_id = 0
        self._packages_catalog_seq = 0
        self._packages_catalog_loading = False
        self._packages_catalog_error = ""
        self._packages_catalog_loaded = False
        self._packages_search_tokens: list[str] = []
        self._packages_filter_mode = "all"
        self._packages_progress_dialog = None
        self._packages_progress_title = None
        self._packages_progress_spinner = None
        self._packages_progress_bar = None
        self._packages_progress_elapsed_label = None
        self._packages_progress_close_button = None
        self._packages_progress_text_view = None
        self._packages_progress_started = 0.0
        self._packages_progress_timer_id = 0
        page = self.make_tabbed_page(
            "packages",
            [
                (
                    "maintenance",
                    "Maintenance",
                    [
                        self.build_packages_summary_group(),
                        self.build_pacman_cache_group(),
                        self.build_orphan_packages_group(),
                        self.build_pinned_packages_group(),
                        self.build_aur_cache_group(),
                    ],
                ),
                (
                    "manage",
                    "Manage packages",
                    [self.build_package_manager_widget()],
                ),
                (
                    "updates",
                    "Updates",
                    [
                        self.build_auto_update_group(),
                        self.build_available_updates_group(),
                        self.build_aur_updates_group(),
                        self.build_update_reminder_group(),
                    ],
                ),
            ],
        )
        GLib.idle_add(self._start_initial_packages_refresh)
        return page

    # ---- Maintenance groups -------------------------------------------

    def build_packages_summary_group(self):
        group = Adw.PreferencesGroup()
        self.packages_summary_row = Adw.ActionRow(
            title="Package maintenance",
            subtitle="Not checked yet",
        )
        self.packages_summary_icon = Gtk.Image.new_from_icon_name(
            "system-software-install-symbolic"
        )
        self.packages_summary_icon.set_valign(Gtk.Align.CENTER)
        self.packages_summary_icon.add_css_class("dim-label")
        self.packages_summary_row.add_prefix(self.packages_summary_icon)

        self.packages_recheck_button = Gtk.Button(label="Recheck")
        self.packages_recheck_button.set_valign(Gtk.Align.CENTER)
        self.packages_recheck_button.connect(
            "clicked", lambda *_: self.refresh_package_status()
        )
        self.packages_summary_row.add_suffix(self.packages_recheck_button)
        group.add(self.packages_summary_row)

        self.packages_auth_row = Adw.ActionRow(
            title="Administrator session",
            subtitle="Checking administrator authentication…",
        )
        auth_icon = Gtk.Image.new_from_icon_name("dialog-password-symbolic")
        auth_icon.set_valign(Gtk.Align.CENTER)
        auth_icon.add_css_class("dim-label")
        self.packages_auth_row.add_prefix(auth_icon)
        self.packages_auth_button = Gtk.Button(label="Authenticate")
        self.packages_auth_button.set_valign(Gtk.Align.CENTER)
        self.packages_auth_button.set_tooltip_text(
            "Prompt for your administrator password once and reuse the "
            "temporary sudo session"
        )
        self.packages_auth_button.connect(
            "clicked", self._on_packages_auth_clicked
        )
        self.packages_auth_row.add_suffix(self.packages_auth_button)
        group.add(self.packages_auth_row)
        return group

    def build_pacman_cache_group(self):
        group = Adw.PreferencesGroup(
            title="Pacman cache",
            description=(
                "Cached archives let pacman reinstall or downgrade packages "
                "without downloading them again. Cleaning uses paccache and "
                "asks for administrator authentication; Peel Settings reuses "
                "one temporary sudo session when available."
            ),
        )
        self.packages_cache_row = Adw.ActionRow(
            title="Cache status",
            subtitle="Checking…",
        )
        cache_icon = Gtk.Image.new_from_icon_name("package-x-generic-symbolic")
        cache_icon.set_valign(Gtk.Align.CENTER)
        cache_icon.add_css_class("dim-label")
        self.packages_cache_row.add_prefix(cache_icon)
        group.add(self.packages_cache_row)

        self.packages_keep_row = Adw.ActionRow(
            title="Versions to keep",
            subtitle="Newest cached versions retained per package when cleaning",
        )
        choices = [
            f"{count} version{'s' if count != 1 else ''}"
            for count in packages_mod.PACMAN_KEEP_CHOICES
        ]
        self.packages_keep_dropdown = Gtk.DropDown.new_from_strings(choices)
        self.packages_keep_dropdown.set_valign(Gtk.Align.CENTER)
        self.packages_keep_dropdown.set_selected(0)
        self.packages_keep_row.add_suffix(self.packages_keep_dropdown)
        group.add(self.packages_keep_row)

        self.packages_clean_old_row = Adw.ActionRow(
            title="Clean old cached versions",
            subtitle=(
                "Remove older archives and keep the selected number of "
                "recent versions for each package"
            ),
        )
        self.packages_clean_old_button = Gtk.Button(label="Clean…")
        self.packages_clean_old_button.set_valign(Gtk.Align.CENTER)
        self.packages_clean_old_button.connect(
            "clicked", self._on_packages_clean_old_clicked
        )
        self.packages_clean_old_row.add_suffix(self.packages_clean_old_button)
        group.add(self.packages_clean_old_row)

        self.packages_clean_uninstalled_row = Adw.ActionRow(
            title="Remove uninstalled packages",
            subtitle=(
                "Delete every cached archive for packages that are not "
                "currently installed"
            ),
        )
        self.packages_clean_uninstalled_button = Gtk.Button(label="Remove…")
        self.packages_clean_uninstalled_button.set_valign(Gtk.Align.CENTER)
        self.packages_clean_uninstalled_button.connect(
            "clicked", self._on_packages_clean_uninstalled_clicked
        )
        self.packages_clean_uninstalled_row.add_suffix(
            self.packages_clean_uninstalled_button
        )
        group.add(self.packages_clean_uninstalled_row)
        return group

    def build_orphan_packages_group(self):
        group = Adw.PreferencesGroup(
            title="Orphaned packages",
            description=(
                "Dependencies installed automatically that no installed "
                "package requires anymore. Removal uses pacman -Rns and asks "
                "for administrator authentication; Peel Settings reuses one "
                "temporary sudo session when available."
            ),
        )
        self.packages_orphan_row = Adw.ExpanderRow(
            title="Review orphans",
            subtitle="Checking…",
        )
        orphan_icon = Gtk.Image.new_from_icon_name(
            "application-x-executable-symbolic"
        )
        orphan_icon.set_valign(Gtk.Align.CENTER)
        orphan_icon.add_css_class("dim-label")
        self.packages_orphan_row.add_prefix(orphan_icon)
        self.packages_orphan_button = Gtk.Button(label="Remove…")
        self.packages_orphan_button.set_valign(Gtk.Align.CENTER)
        self.packages_orphan_button.connect(
            "clicked", self._on_packages_remove_orphans_clicked
        )
        self.packages_orphan_row.add_suffix(self.packages_orphan_button)

        self.packages_orphan_label = Gtk.Label(xalign=0)
        self.packages_orphan_label.set_wrap(True)
        self.packages_orphan_label.set_selectable(True)
        self.packages_orphan_label.set_natural_wrap_mode(
            Gtk.NaturalWrapMode.WORD
        )
        self.packages_orphan_label.set_margin_top(8)
        self.packages_orphan_label.set_margin_bottom(10)
        self.packages_orphan_label.set_margin_start(12)
        self.packages_orphan_label.set_margin_end(12)
        self.packages_orphan_row.add_row(self.packages_orphan_label)
        group.add(self.packages_orphan_row)
        return group

    def build_aur_cache_group(self):
        group = Adw.PreferencesGroup(
            title="AUR helper caches",
            description=(
                "yay and paru keep downloaded sources, build trees and built "
                "packages under ~/.cache. Clearing frees disk space; they are "
                "fetched or rebuilt again when needed."
            ),
        )
        for helper in packages_mod.AUR_HELPERS:
            row = Adw.ActionRow(
                title=f"{helper} cache",
                subtitle="",
            )
            icon = Gtk.Image.new_from_icon_name("folder-download-symbolic")
            icon.set_valign(Gtk.Align.CENTER)
            icon.add_css_class("dim-label")
            row.add_prefix(icon)
            button = Gtk.Button(label="Clear…")
            button.set_valign(Gtk.Align.CENTER)
            button.set_tooltip_text(f"Delete cached files for {helper}")
            button.connect(
                "clicked", self._on_packages_clear_aur_clicked, helper
            )
            row.add_suffix(button)
            row.set_visible(False)
            group.add(row)
            self._packages_aur_rows[helper] = (row, button)

        self.packages_aur_empty_row = Adw.ActionRow(
            title="AUR helper caches",
            subtitle="No yay or paru cache directory found",
        )
        self.packages_aur_empty_row.set_visible(False)
        group.add(self.packages_aur_empty_row)
        return group

    # ---- Package management ------------------------------------------

    def build_package_manager_widget(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.packages_search_entry = Gtk.SearchEntry()
        self.packages_search_entry.set_placeholder_text(
            "Search packages by name or description…"
        )
        self.packages_search_entry.set_hexpand(True)
        self.packages_search_entry.set_tooltip_text(
            "Filter packages by name, repository or description and search the AUR"
        )
        self.packages_search_entry.connect(
            "search-changed", self._on_package_search_changed
        )
        toolbar.append(self.packages_search_entry)

        self.packages_filter_dropdown = Gtk.DropDown.new_from_strings(
            list(PACKAGE_FILTER_LABELS)
        )
        self.packages_filter_dropdown.set_valign(Gtk.Align.CENTER)
        self.packages_filter_dropdown.set_selected(0)
        self.packages_filter_dropdown.set_tooltip_text(
            "Filter packages by status"
        )
        self.packages_filter_dropdown.connect(
            "notify::selected", self._on_package_filter_selected
        )
        toolbar.append(self.packages_filter_dropdown)

        self.packages_actions_button = Gtk.MenuButton(label="Actions")
        self.packages_actions_button.set_valign(Gtk.Align.CENTER)
        self.packages_actions_button.set_tooltip_text(
            "Actions for selected packages (also right-click)"
        )
        toolbar.append(self.packages_actions_button)

        self.packages_reload_button = Gtk.Button.new_from_icon_name(
            "view-refresh-symbolic"
        )
        self.packages_reload_button.set_valign(Gtk.Align.CENTER)
        self.packages_reload_button.set_tooltip_text(
            "Reload package list from pacman"
        )
        self.packages_reload_button.connect(
            "clicked", lambda *_: self.load_package_catalog()
        )
        toolbar.append(self.packages_reload_button)
        box.append(toolbar)

        self.packages_table_status_label = Gtk.Label(xalign=0)
        self.packages_table_status_label.add_css_class("dim-label")
        self.packages_table_status_label.set_wrap(True)
        box.append(self.packages_table_status_label)

        self._build_package_table()
        box.append(self._packages_table_scroller)

        self.packages_details_label = Gtk.Label(xalign=0)
        self.packages_details_label.set_wrap(True)
        self.packages_details_label.set_selectable(True)
        self.packages_details_label.set_natural_wrap_mode(
            Gtk.NaturalWrapMode.WORD
        )
        self.packages_details_label.set_margin_top(2)
        box.append(self.packages_details_label)

        self._packages_menu_model = Gio.Menu()
        self._packages_menu_model.append(
            "Install selected", "packages.install"
        )
        self._packages_menu_model.append(
            "Uninstall selected", "packages.uninstall"
        )
        pin_section = Gio.Menu()
        pin_section.append("Pin selected", "packages.pin")
        pin_section.append("Unpin selected", "packages.unpin")
        self._packages_menu_model.append_section(None, pin_section)

        self._packages_action_group = Gio.SimpleActionGroup()
        self._packages_actions: dict[str, Gio.SimpleAction] = {}
        for name in PACKAGE_CONTEXT_ACTIONS:
            action = Gio.SimpleAction.new(name, None)
            action.set_enabled(False)
            action.connect(
                "activate", self._on_package_context_action, name
            )
            self._packages_action_group.add_action(action)
            self._packages_actions[name] = action
        box.insert_action_group("packages", self._packages_action_group)

        self.packages_actions_button.set_menu_model(self._packages_menu_model)
        self.packages_menu_popover = Gtk.PopoverMenu.new_from_model(
            self._packages_menu_model
        )
        self.packages_menu_popover.set_parent(self.packages_column_view)
        self.packages_menu_popover.set_has_arrow(False)

        self._update_package_table_status()
        self._update_package_details()
        self._update_package_manager_controls()
        return box

    def _build_package_table(self):
        self.packages_list_store = Gio.ListStore.new(PackageRow)
        self._packages_filter = Gtk.CustomFilter.new(
            self._package_row_matches
        )
        self._packages_filter_model = Gtk.FilterListModel.new(
            self.packages_list_store, self._packages_filter
        )
        self.packages_column_view = Gtk.ColumnView.new()
        self.packages_column_view.set_hexpand(True)
        self.packages_column_view.set_vexpand(True)
        self.packages_column_view.set_show_row_separators(True)
        self.packages_column_view.set_show_column_separators(True)
        self.packages_column_view.set_reorderable(False)
        specs = (
            (
                "Package",
                lambda row: row.info.name,
                175,
                False,
                lambda row: row.info.name,
            ),
            (
                "Installed",
                lambda row: row.info.installed or "—",
                90,
                False,
                lambda row: row.info.installed,
            ),
            (
                "Available",
                lambda row: row.info.version,
                90,
                False,
                lambda row: row.info.version,
            ),
            (
                "Repository",
                lambda row: row.info.repo,
                72,
                False,
                lambda row: row.info.repo,
            ),
            (
                "Status",
                self._package_row_status_text,
                102,
                False,
                self._package_row_status_text,
            ),
            (
                "Description",
                lambda row: row.info.description,
                140,
                True,
                lambda row: row.info.description,
            ),
        )
        for title, getter, width, expand, key in specs:
            column = Gtk.ColumnViewColumn.new(
                title, self._make_package_cell_factory(getter)
            )
            column.set_resizable(True)
            column.set_expand(expand)
            column.set_fixed_width(width)
            column.set_sorter(
                Gtk.CustomSorter.new(self._make_row_comparator(key))
            )
            self.packages_column_view.append_column(column)
            if title == "Package":
                self._packages_name_column = column

        self._packages_sort_model = Gtk.SortListModel.new(
            self._packages_filter_model, self.packages_column_view.get_sorter()
        )
        self._packages_selection = Gtk.MultiSelection.new(
            self._packages_sort_model
        )
        self._packages_selection.connect(
            "selection-changed", self._on_package_selection_changed
        )
        self.packages_column_view.set_model(self._packages_selection)
        self.packages_column_view.sort_by_column(
            self._packages_name_column, Gtk.SortType.ASCENDING
        )

        self._packages_table_scroller = Gtk.ScrolledWindow()
        self._packages_table_scroller.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC
        )
        self._packages_table_scroller.set_min_content_height(430)
        self._packages_table_scroller.set_vexpand(True)
        self._packages_table_scroller.add_css_class("card")
        self._packages_table_scroller.set_child(self.packages_column_view)

    def _make_package_cell_factory(self, getter):
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_package_cell_setup)
        factory.connect("bind", self._on_package_cell_bind, getter)
        factory.connect("unbind", self._on_package_cell_unbind)
        return factory

    def _on_package_cell_setup(self, _factory, list_item):
        label = Gtk.Label(xalign=0)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_valign(Gtk.Align.CENTER)
        label.set_margin_top(5)
        label.set_margin_bottom(5)
        label.set_margin_start(6)
        label.set_margin_end(6)
        gesture = Gtk.GestureClick()
        gesture.set_button(3)
        gesture.connect("pressed", self._on_package_cell_right_click, label)
        label.add_controller(gesture)
        list_item.set_child(label)

    def _on_package_cell_bind(self, _factory, list_item, getter):
        label = list_item.get_child()
        row = list_item.get_item()
        if label is None or row is None:
            return
        previous = getattr(label, "_peel_handler", None)
        old_row = getattr(label, "_peel_row", None)
        if old_row is not None and previous is not None:
            try:
                old_row.disconnect(previous)
            except Exception:  # noqa: BLE001 - stale binding
                pass
        label._peel_row = row
        label._peel_pos = list_item.get_position()
        label._peel_getter = getter

        def update_label(changed_row, target=label):
            current = getattr(target, "_peel_row", None)
            if current is None:
                return
            text = target._peel_getter(current)
            target.set_text(text)
            target.set_tooltip_text(text or None)

        label._peel_handler = row.connect("changed", update_label)
        update_label(row)

    def _on_package_cell_unbind(self, _factory, list_item):
        label = list_item.get_child()
        if label is None:
            return
        row = getattr(label, "_peel_row", None)
        handler = getattr(label, "_peel_handler", None)
        if row is not None and handler is not None:
            try:
                row.disconnect(handler)
            except Exception:  # noqa: BLE001 - stale binding
                pass
        label._peel_row = None
        label._peel_handler = None

    def _on_package_cell_right_click(
        self, gesture, _n_press, _x, _y, label
    ):
        position = getattr(label, "_peel_pos", None)
        if position is None:
            return
        selection = self._packages_selection
        if not selection.is_selected(position):
            selection.unselect_all()
            selection.select_item(position, False)
        self._on_package_selection_changed()
        ok, bounds = label.compute_bounds(self.packages_column_view)
        rect = Gdk.Rectangle()
        if ok:
            rect.x = int(bounds.get_x())
            rect.y = int(bounds.get_y() + bounds.get_height() / 2)
        else:
            rect.x = 0
            rect.y = 0
        rect.width = 1
        rect.height = 1
        self.packages_menu_popover.set_pointing_to(rect)
        self.packages_menu_popover.popup()

    def _make_row_comparator(self, key):
        def compare(left, right, _data=None):
            a = key(left)
            b = key(right)
            if a is None:
                a = ""
            if b is None:
                b = ""
            if isinstance(a, str):
                a = a.casefold()
            if isinstance(b, str):
                b = b.casefold()
            return (a > b) - (a < b)

        return compare

    def _package_row_status_text(self, row):
        parts = []
        if row.pinned:
            parts.append("Pinned")
        if row.update is not None:
            parts.append("Update")
        if not parts and row.info.installed:
            parts.append("Installed")
        return " · ".join(parts)

    def _package_row_matches(self, row, _data=None):
        if row is None:
            return False
        info = row.info
        mode = self._packages_filter_mode
        if mode == "installed" and not info.installed:
            return False
        if mode == "not-installed" and info.installed:
            return False
        if mode == "pinned" and not row.pinned:
            return False
        if mode == "updates" and row.update is None:
            return False
        if mode == "local" and info.repo not in ("local", "aur"):
            return False
        for token in self._packages_search_tokens:
            if token not in row.haystack:
                return False
        return True

    def _on_package_search_changed(self, entry):
        self._packages_search_tokens = entry.get_text().casefold().split()
        self._apply_package_filter()
        self._schedule_aur_search()

    def _on_package_filter_selected(self, dropdown, _param):
        index = dropdown.get_selected()
        if 0 <= index < len(PACKAGE_FILTER_MODES):
            self._packages_filter_mode = PACKAGE_FILTER_MODES[index]
        self._apply_package_filter()

    def _apply_package_filter(self):
        if not hasattr(self, "_packages_filter"):
            return
        if hasattr(self, "_packages_selection"):
            self._packages_selection.unselect_all()
        self._packages_filter.changed(Gtk.FilterChange.DIFFERENT)
        self._update_package_table_status()
        self._update_package_details()
        self._update_package_manager_controls()

    def _selected_package_rows(self):
        if not hasattr(self, "_packages_selection"):
            return []
        selection = self._packages_selection
        bitset = selection.get_selection()
        rows = []
        for index in range(bitset.get_size()):
            position = bitset.get_nth(index)
            row = selection.get_item(position)
            if row is not None:
                rows.append(row)
        return rows

    def _on_package_selection_changed(self, *_args):
        self._update_package_details()
        self._update_package_table_status()
        self._update_package_manager_controls()

    def _update_package_details(self):
        if not hasattr(self, "packages_details_label"):
            return
        rows = self._selected_package_rows()
        if not rows:
            self.packages_details_label.set_text(
                "Select one or more packages, then right-click or use "
                "Actions to install, uninstall, pin or unpin."
            )
            return
        if len(rows) == 1:
            row = rows[0]
            info = row.info
            parts = [info.name, info.version, info.repo]
            if info.installed:
                parts.append(f"installed {info.installed}")
            if row.pinned:
                parts.append("pinned")
            if row.update is not None:
                parts.append(
                    f"update {row.update.current} → {row.update.available}"
                )
            header = " · ".join(parts)
            description = info.description or "No description available."
            self.packages_details_label.set_text(f"{header}\n{description}")
            return
        names = [row.info.name for row in rows]
        listed = ", ".join(names[:10])
        if len(names) > 10:
            listed += f", … (+{len(names) - 10} more)"
        self.packages_details_label.set_text(
            f"{len(rows)} packages selected: {listed}"
        )

    def _update_package_table_status(self):
        if not hasattr(self, "packages_table_status_label"):
            return
        if self._packages_catalog_error:
            loaded = self.packages_list_store.get_n_items()
            if loaded:
                text = (
                    f"Could not reload package list: "
                    f"{self._packages_catalog_error} · showing "
                    f"{self._packages_filter_model.get_n_items():,} of "
                    f"{loaded:,}"
                )
            else:
                text = (
                    f"Could not load package list: "
                    f"{self._packages_catalog_error}"
                )
            self.packages_table_status_label.set_text(text)
            return
        if self._packages_catalog_loading:
            loaded = self.packages_list_store.get_n_items()
            if loaded:
                self.packages_table_status_label.set_text(
                    f"Reloading package list… showing "
                    f"{self._packages_filter_model.get_n_items():,} of "
                    f"{loaded:,}"
                )
            else:
                self.packages_table_status_label.set_text(
                    "Loading package list from pacman…"
                )
            return
        if not self._packages_catalog_loaded:
            self.packages_table_status_label.set_text(
                "Package list not loaded"
            )
            return
        total = self.packages_list_store.get_n_items()
        shown = self._packages_filter_model.get_n_items()
        selected = self._packages_selection.get_selection().get_size()
        parts = [f"{total:,} packages"]
        if shown != total:
            parts.append(f"{shown:,} shown")
        if selected:
            parts.append(f"{selected} selected")
        if self._packages_aur_searching:
            parts.append("searching AUR…")
        elif self._packages_aur_search_error:
            parts.append(
                f"AUR search failed: {self._packages_aur_search_error}"
            )
        elif self._packages_aur_search_query:
            parts.append(f"AUR results for “{self._packages_aur_search_query}”")
        self.packages_table_status_label.set_text(" · ".join(parts))

    def _update_package_manager_controls(self):
        if not hasattr(self, "_packages_actions"):
            return
        status = self._packages_status
        busy = self._packages_checking or self._packages_action_running
        rows = self._selected_package_rows()
        installable = [row for row in rows if not row.info.installed]
        uninstallable = [row for row in rows if row.info.installed]
        pinnable = [
            row
            for row in rows
            if row.info.installed and not row.pinned
        ]
        unpinnable = [row for row in rows if row.pinned]
        can_pacman = bool(status and status.pacman and status.privileged)
        can_aur = self._aur_install_available(status)
        can_pin = bool(status and status.privileged)
        aur_installable = [
            row for row in installable if row.info.repo == "aur"
        ]
        repo_installable = [
            row for row in installable if row.info.repo != "aur"
        ]
        can_install = bool(installable) and (
            (not repo_installable or can_pacman)
            and (not aur_installable or can_aur)
        )
        self.packages_reload_button.set_sensitive(
            not busy and not self._packages_catalog_loading
        )
        self.packages_actions_button.set_sensitive(not busy and bool(rows))
        self._packages_actions["install"].set_enabled(
            not busy and can_install
        )
        self._packages_actions["uninstall"].set_enabled(
            not busy and can_pacman and bool(uninstallable)
        )
        self._packages_actions["pin"].set_enabled(
            not busy and can_pin and bool(pinnable)
        )
        self._packages_actions["unpin"].set_enabled(
            not busy and can_pin and bool(unpinnable)
        )
        if not rows:
            tip = "Select one or more packages first"
        elif status is None:
            tip = "Package status is not available yet"
        elif aur_installable and not can_aur and not repo_installable:
            tip = (
                "AUR installation requires yay or paru, sudo and a "
                "password prompt"
            )
        elif not status.privileged:
            tip = "Administrator authentication is unavailable"
        else:
            tip = "Actions for selected packages (also right-click)"
        self.packages_actions_button.set_tooltip_text(tip)

    def _aur_install_available(self, status) -> bool:
        return bool(
            status
            and status.aur_helper
            and status.sudo
            and status.askpass_tool
        )

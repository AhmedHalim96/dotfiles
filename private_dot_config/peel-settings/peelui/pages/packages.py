"""Packages page: maintenance, package management, auto updates and reminders."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from .. import packages as packages_mod  # noqa: E402

PACKAGE_FILTER_MODES = (
    "all",
    "installed",
    "not-installed",
    "pinned",
    "updates",
    "local",
)
PACKAGE_FILTER_LABELS = (
    "All packages",
    "Installed",
    "Not installed",
    "Pinned",
    "Updates available",
    "Foreign / local",
)
PACKAGE_CONTEXT_ACTIONS = ("install", "uninstall", "pin", "unpin")
PACKAGE_PROGRESS_ACTION_KINDS = frozenset(
    {
        "paccache_old",
        "paccache_uninstalled",
        "remove_orphans",
        "aur_cache",
        "install_package",
        "install_packages",
        "uninstall_package",
        "uninstall_packages",
        "pin_package",
        "pin_packages",
        "auto_update_mode",
        "auto_update_schedule",
        "run_auto_update",
        "install_updates",
        "reminder_test",
    }
)


class PackageRow(GObject.Object):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, info: packages_mod.PackageInfo):
        super().__init__()
        self.info = info
        self.pinned = False
        self.update: packages_mod.UpdateInfo | None = None
        self.haystack = " ".join(
            (
                info.name,
                info.repo,
                info.version,
                info.installed,
                info.description,
            )
        ).casefold()

    def refresh(
        self,
        *,
        pinned: bool,
        update: packages_mod.UpdateInfo | None,
    ) -> None:
        if self.pinned == pinned and self.update == update:
            return
        self.pinned = pinned
        self.update = update
        self.emit("changed")


class PackagesPageMixin:
    def build_packages_page(self):
        self._packages_seq = 0
        self._packages_checking = False
        self._packages_action_running = False
        self._packages_status: packages_mod.PackageStatus | None = None
        self._packages_timestamp = ""
        self._packages_aur_rows: dict[str, tuple[Adw.ActionRow, Gtk.Button]] = {}
        self._packages_rendering = False
        self._packages_catalog: list[packages_mod.PackageInfo] = []
        self._packages_rows_by_name: dict[str, PackageRow] = {}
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
            "Filter packages by name, repository or description"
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
        if mode == "local" and info.repo != "local":
            return False
        for token in self._packages_search_tokens:
            if token not in row.haystack:
                return False
        return True

    def _on_package_search_changed(self, entry):
        self._packages_search_tokens = entry.get_text().casefold().split()
        self._apply_package_filter()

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
        can_pin = bool(status and status.privileged)
        self.packages_reload_button.set_sensitive(
            not busy and not self._packages_catalog_loading
        )
        self.packages_actions_button.set_sensitive(not busy and bool(rows))
        self._packages_actions["install"].set_enabled(
            not busy and can_pacman and bool(installable)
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
        elif not status.privileged:
            tip = "Administrator authentication is unavailable"
        else:
            tip = "Actions for selected packages (also right-click)"
        self.packages_actions_button.set_tooltip_text(tip)

    def build_pinned_packages_group(self):
        group = Adw.PreferencesGroup(
            title="Pinned versions",
            description=(
                "Packages pinned in IgnorePkg in /etc/pacman.conf are skipped "
                "by upgrades until they are unpinned."
            ),
        )
        self.packages_pinned_row = Adw.ExpanderRow(
            title="Pinned packages",
            subtitle="Checking…",
        )
        icon = Gtk.Image.new_from_icon_name("package-x-generic-symbolic")
        icon.set_valign(Gtk.Align.CENTER)
        icon.add_css_class("dim-label")
        self.packages_pinned_row.add_prefix(icon)
        self.packages_pinned_label = Gtk.Label(xalign=0)
        self.packages_pinned_label.set_wrap(True)
        self.packages_pinned_label.set_selectable(True)
        self.packages_pinned_label.set_natural_wrap_mode(
            Gtk.NaturalWrapMode.WORD
        )
        self.packages_pinned_label.set_margin_top(8)
        self.packages_pinned_label.set_margin_bottom(10)
        self.packages_pinned_label.set_margin_start(12)
        self.packages_pinned_label.set_margin_end(12)
        self.packages_pinned_row.add_row(self.packages_pinned_label)
        group.add(self.packages_pinned_row)
        return group

    # ---- Updates groups -----------------------------------------------

    def build_auto_update_group(self):
        group = Adw.PreferencesGroup(
            title="Automatic updates",
            description=(
                "This system uses paccache-download.timer to run "
                "paccache-download.service. By default it prefetches packages "
                "with pacman -Syuw --noconfirm and does not install them. "
                "Switching to download and install adds a systemd drop-in "
                "override that runs pacman -Syu --noconfirm."
            ),
        )
        self.packages_auto_status_row = Adw.ActionRow(
            title="Scheduled updates",
            subtitle="Checking…",
        )
        icon = Gtk.Image.new_from_icon_name("folder-download-symbolic")
        icon.set_valign(Gtk.Align.CENTER)
        icon.add_css_class("dim-label")
        self.packages_auto_status_row.add_prefix(icon)
        group.add(self.packages_auto_status_row)

        self.packages_auto_mode_row = Adw.ActionRow(
            title="Update mode",
            subtitle="Download packages only, or download and install them automatically",
        )
        self.packages_auto_mode_dropdown = Gtk.DropDown.new_from_strings(
            ["Download only", "Download and install"]
        )
        self.packages_auto_mode_dropdown.set_valign(Gtk.Align.CENTER)
        self.packages_auto_mode_dropdown.set_selected(0)
        self.packages_auto_mode_dropdown.connect(
            "notify::selected", self._on_auto_update_mode_changed
        )
        self.packages_auto_mode_row.add_suffix(
            self.packages_auto_mode_dropdown
        )
        group.add(self.packages_auto_mode_row)

        self.packages_auto_schedule_row = Adw.SwitchRow(
            title="Run on schedule",
            subtitle=f"Controls {packages_mod.AUTO_UPDATE_TIMER}",
        )
        self.packages_auto_schedule_row.connect(
            "notify::active", self._on_auto_update_schedule_toggled
        )
        group.add(self.packages_auto_schedule_row)

        self.packages_auto_run_row = Adw.ActionRow(
            title="Run scheduled task now",
            subtitle=f"Runs {packages_mod.AUTO_UPDATE_SERVICE} immediately",
        )
        self.packages_auto_run_button = Gtk.Button(label="Run now…")
        self.packages_auto_run_button.set_valign(Gtk.Align.CENTER)
        self.packages_auto_run_button.connect(
            "clicked", self._on_auto_update_run_clicked
        )
        self.packages_auto_run_row.add_suffix(self.packages_auto_run_button)
        group.add(self.packages_auto_run_row)
        return group

    def build_available_updates_group(self):
        group = Adw.PreferencesGroup(
            title="Available updates",
            description=(
                "Updates reported by pacman -Qu against the synced package "
                "databases. Download-only mode prefetches archives into the "
                "pacman cache; installing upgrades the system."
            ),
        )
        self.packages_updates_row = Adw.ExpanderRow(
            title="Available updates",
            subtitle="Checking…",
        )
        icon = Gtk.Image.new_from_icon_name("software-update-available-symbolic")
        icon.set_valign(Gtk.Align.CENTER)
        icon.add_css_class("dim-label")
        self.packages_updates_row.add_prefix(icon)

        suffix_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        suffix_box.set_valign(Gtk.Align.CENTER)
        self.packages_updates_recheck_button = Gtk.Button(label="Recheck")
        self.packages_updates_recheck_button.connect(
            "clicked", lambda *_: self.refresh_package_status()
        )
        self.packages_updates_install_button = Gtk.Button(label="Install…")
        self.packages_updates_install_button.add_css_class(
            "destructive-action"
        )
        self.packages_updates_install_button.connect(
            "clicked", self._on_updates_install_clicked
        )
        suffix_box.append(self.packages_updates_recheck_button)
        suffix_box.append(self.packages_updates_install_button)
        self.packages_updates_row.add_suffix(suffix_box)

        self.packages_updates_label = Gtk.Label(xalign=0)
        self.packages_updates_label.set_wrap(True)
        self.packages_updates_label.set_selectable(True)
        self.packages_updates_label.set_natural_wrap_mode(
            Gtk.NaturalWrapMode.WORD
        )
        self.packages_updates_label.set_margin_top(8)
        self.packages_updates_label.set_margin_bottom(10)
        self.packages_updates_label.set_margin_start(12)
        self.packages_updates_label.set_margin_end(12)
        self.packages_updates_row.add_row(self.packages_updates_label)
        group.add(self.packages_updates_row)
        return group

    def build_update_reminder_group(self):
        group = Adw.PreferencesGroup(
            title="Update reminders",
            description=(
                "Periodically checks pacman -Qu with a Peel user timer and "
                "sends a desktop notification while updates are pending. "
                "Preferences are stored in ~/.config/peel/packages.json."
            ),
        )
        self.packages_reminder_switch = Adw.SwitchRow(
            title="Remind me about updates",
            subtitle="Notify when package updates are available",
        )
        self.packages_reminder_switch.connect(
            "notify::active", self._on_reminder_toggled
        )
        group.add(self.packages_reminder_switch)

        self.packages_reminder_interval_row = Adw.ActionRow(
            title="Reminder interval",
            subtitle="How often to check and notify while updates are pending",
        )
        interval_choices = [
            "Every 6 hours",
            "Every 12 hours",
            "Every 24 hours",
            "Every 3 days",
        ]
        self.packages_reminder_interval_dropdown = (
            Gtk.DropDown.new_from_strings(interval_choices)
        )
        self.packages_reminder_interval_dropdown.set_valign(Gtk.Align.CENTER)
        self.packages_reminder_interval_dropdown.set_selected(2)
        self.packages_reminder_interval_dropdown.connect(
            "notify::selected", self._on_reminder_interval_changed
        )
        self.packages_reminder_interval_row.add_suffix(
            self.packages_reminder_interval_dropdown
        )
        group.add(self.packages_reminder_interval_row)

        self.packages_reminder_status_row = Adw.ActionRow(
            title="Reminder timer",
            subtitle="Disabled",
        )
        self.packages_reminder_test_button = Gtk.Button(label="Notify now")
        self.packages_reminder_test_button.set_valign(Gtk.Align.CENTER)
        self.packages_reminder_test_button.set_tooltip_text(
            "Send an update reminder notification now"
        )
        self.packages_reminder_test_button.connect(
            "clicked", self._on_reminder_test_clicked
        )
        self.packages_reminder_status_row.add_suffix(
            self.packages_reminder_test_button
        )
        group.add(self.packages_reminder_status_row)
        return group

    # ---- Table helpers, catalog and actions ---------------------------

    def _gui_set(self, callback):
        previous = self._packages_rendering
        self._packages_rendering = True
        try:
            callback()
        finally:
            self._packages_rendering = previous

    def load_package_catalog(self):
        if not hasattr(self, "packages_list_store"):
            return
        self._packages_catalog_seq += 1
        sequence = self._packages_catalog_seq
        self._packages_catalog_loading = True
        self._packages_catalog_error = ""
        pacman = self._packages_status.pacman if self._packages_status else None
        self._update_package_table_status()
        self._update_package_manager_controls()
        threading.Thread(
            target=self._package_catalog_worker,
            args=(sequence, pacman),
            daemon=True,
        ).start()

    def _package_catalog_worker(self, sequence, pacman):
        items = None
        error = ""
        try:
            items = packages_mod.list_all_packages(pacman)
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(self._package_catalog_done, sequence, items, error)

    def _package_catalog_done(self, sequence, items, error):
        if sequence != self._packages_catalog_seq:
            return False
        self._packages_catalog_loading = False
        if error or items is None:
            self._packages_catalog_error = error or "Unknown error"
            self._update_package_table_status()
            self._update_package_manager_controls()
            return False
        status = self._packages_status
        pinned = set(status.pinned) if status else set()
        updates = (
            {item.name: item for item in status.updates} if status else {}
        )
        rows = []
        by_name = {}
        for item in items:
            row = PackageRow(item)
            row.pinned = item.name in pinned
            row.update = updates.get(item.name)
            rows.append(row)
            by_name[item.name] = row
        self._packages_catalog = list(items)
        self._packages_rows_by_name = by_name
        self._packages_catalog_error = ""
        self._packages_catalog_loaded = True
        self._packages_selection.unselect_all()
        self.packages_list_store.splice(
            0, self.packages_list_store.get_n_items(), rows
        )
        self._packages_filter.changed(Gtk.FilterChange.DIFFERENT)
        sorter = self.packages_column_view.get_sorter()
        if sorter is not None:
            sorter.changed(Gtk.SorterChange.DIFFERENT)
        self._update_package_table_status()
        self._update_package_details()
        self._update_package_manager_controls()
        return False

    def _sync_package_rows(self, status: packages_mod.PackageStatus):
        if not hasattr(self, "_packages_filter"):
            return
        pinned = set(status.pinned)
        updates = {item.name: item for item in status.updates}
        for name, row in self._packages_rows_by_name.items():
            row.refresh(
                pinned=name in pinned,
                update=updates.get(name),
            )
        self._packages_filter.changed(Gtk.FilterChange.DIFFERENT)
        sorter = self.packages_column_view.get_sorter()
        if sorter is not None:
            sorter.changed(Gtk.SorterChange.DIFFERENT)
        self._update_package_details()

    def _format_package_name_list(self, names, limit=15):
        shown = ", ".join(names[:limit])
        if len(names) > limit:
            shown += f", … (+{len(names) - limit} more)"
        return shown

    def _on_package_context_action(self, _action, _param, name):
        if name == "install":
            self._confirm_install_selected_packages()
        elif name == "uninstall":
            self._confirm_uninstall_selected_packages()
        elif name == "pin":
            self._confirm_pin_selected_packages(True)
        elif name == "unpin":
            self._confirm_pin_selected_packages(False)

    def _confirm_install_selected_packages(self):
        status = self._packages_status
        rows = [
            row
            for row in self._selected_package_rows()
            if not row.info.installed
        ]
        if not rows:
            self.toast("Select at least one package that is not installed")
            return
        if not status or not status.pacman or not status.privileged:
            self.toast("Package installation is unavailable")
            return
        names = [row.info.name for row in rows]
        count = len(names)
        noun = "package" if count == 1 else "packages"
        title = (
            f"Install {names[0]}?"
            if count == 1
            else f"Install {count} {noun}?"
        )
        body = (
            f"Install {count} {noun} with pacman -S --needed --noconfirm?"
            "\n\n"
            f"{self._format_package_name_list(names)}\n\n"
            "Administrator authentication will be requested if the sudo session has expired."
        )
        self._confirm_package_action(
            title,
            body,
            "Install",
            lambda: self._start_package_action(
                "install_packages",
                f"Installing {count} {noun}",
                {
                    "names": names,
                    "pacman": status.pacman,
                    "pkexec": status.pkexec,
                },
            ),
            destructive=False,
        )

    def _confirm_uninstall_selected_packages(self):
        status = self._packages_status
        rows = [
            row for row in self._selected_package_rows() if row.info.installed
        ]
        if not rows:
            self.toast("Select at least one installed package")
            return
        if not status or not status.pacman or not status.privileged:
            self.toast("Package removal is unavailable")
            return
        names = [row.info.name for row in rows]
        count = len(names)
        noun = "package" if count == 1 else "packages"
        title = (
            f"Uninstall {names[0]}?"
            if count == 1
            else f"Uninstall {count} {noun}?"
        )
        body = (
            f"Uninstall {count} {noun} with pacman -Rns --noconfirm?"
            "\n\n"
            f"{self._format_package_name_list(names)}\n\n"
            "Dependencies that no other installed package requires will "
            "also be removed.\n\n"
            "Administrator authentication will be requested if the sudo session has expired."
        )
        self._confirm_package_action(
            title,
            body,
            "Uninstall",
            lambda: self._start_package_action(
                "uninstall_packages",
                f"Uninstalling {count} {noun}",
                {
                    "names": names,
                    "pacman": status.pacman,
                    "pkexec": status.pkexec,
                },
            ),
        )

    def _confirm_pin_selected_packages(self, pinned: bool):
        status = self._packages_status
        rows = self._selected_package_rows()
        if pinned:
            rows = [
                row
                for row in rows
                if row.info.installed and not row.pinned
            ]
            if not rows:
                self.toast(
                    "Select at least one installed package that is not pinned"
                )
                return
        else:
            rows = [row for row in rows if row.pinned]
            if not rows:
                self.toast("Select at least one pinned package to unpin")
                return
        if not status or not status.privileged:
            self.toast("Version pinning is unavailable")
            return
        names = [row.info.name for row in rows]
        count = len(names)
        noun = "package" if count == 1 else "packages"
        pronoun = "it" if count == 1 else "them"
        payload = {
            "names": names,
            "pinned": pinned,
            "conf": str(packages_mod.PACMAN_CONF),
            "pkexec": status.pkexec,
            "python": status.python3 or packages_mod._system_python(),
        }
        if pinned:
            title = (
                f"Pin {names[0]}?"
                if count == 1
                else f"Pin {count} {noun}?"
            )
            body = (
                f"Add {count} {noun} to IgnorePkg in /etc/pacman.conf so "
                f"pacman skips upgrades for {pronoun}. You can unpin "
                f"{pronoun} here later.\n\n"
                f"{self._format_package_name_list(names)}\n\n"
                "Administrator authentication will be requested if the sudo session has expired."
            )
            label = "Pin"
            action_label = f"Pinning {count} {noun}"
        else:
            title = (
                f"Unpin {names[0]}?"
                if count == 1
                else f"Unpin {count} {noun}?"
            )
            body = (
                f"Remove {count} {noun} from IgnorePkg in /etc/pacman.conf "
                f"so pacman can upgrade {pronoun} again.\n\n"
                f"{self._format_package_name_list(names)}\n\n"
                "Administrator authentication will be requested if the sudo session has expired."
            )
            label = "Unpin"
            action_label = f"Unpinning {count} {noun}"
        self._confirm_package_action(
            title,
            body,
            label,
            lambda: self._start_package_action(
                "pin_packages",
                action_label,
                payload,
            ),
            destructive=False,
        )

    # ---- Worker / rendering -------------------------------------------

    def _start_initial_packages_refresh(self):
        self.refresh_package_status()
        self.load_package_catalog()
        return False

    def refresh_package_status(self):
        if not hasattr(self, "packages_summary_row"):
            return
        self._packages_seq += 1
        sequence = self._packages_seq
        self._packages_checking = True
        self.packages_summary_row.set_title("Checking packages…")
        self.packages_summary_row.set_subtitle(
            "Inspecting pacman cache, orphans, pinned versions, updates and "
            "update automation"
        )
        self.packages_cache_row.set_subtitle("Checking…")
        self.packages_orphan_row.set_subtitle("Checking…")
        if hasattr(self, "packages_auth_row"):
            self.packages_auth_row.set_subtitle(
                "Checking administrator authentication…"
            )
        if hasattr(self, "packages_auto_status_row"):
            self.packages_auto_status_row.set_subtitle("Checking…")
            self.packages_updates_row.set_subtitle("Checking…")
            self.packages_pinned_row.set_subtitle("Checking…")
        self._update_package_controls()
        threading.Thread(
            target=self._packages_refresh_worker,
            args=(sequence,),
            daemon=True,
        ).start()

    def _packages_refresh_worker(self, sequence: int):
        status = None
        error = ""
        try:
            status = packages_mod.collect_status()
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(
            self._packages_refresh_done, sequence, status, error
        )

    def _packages_refresh_done(
        self,
        sequence: int,
        status: packages_mod.PackageStatus | None,
        error: str,
    ):
        if sequence != self._packages_seq:
            return False
        self._packages_checking = False
        if error or status is None:
            self._packages_status = None
            self.packages_summary_row.set_title("Package check failed")
            self.packages_summary_row.set_subtitle(error or "Unknown error")
            self.packages_cache_row.set_subtitle(
                "Could not inspect package cache"
            )
            self.packages_orphan_row.set_subtitle(
                "Could not list orphaned packages"
            )
            self.packages_orphan_row.set_expanded(False)
            self.packages_orphan_label.set_text("")
            for row, _button in self._packages_aur_rows.values():
                row.set_visible(False)
            self.packages_aur_empty_row.set_visible(False)
            if hasattr(self, "packages_auto_status_row"):
                self.packages_auto_status_row.set_subtitle(
                    "Could not inspect scheduled updates"
                )
                self.packages_updates_row.set_subtitle(
                    "Could not check available updates"
                )
                self.packages_updates_label.set_text("")
                self.packages_pinned_row.set_subtitle(
                    "Could not read pinned packages"
                )
                self.packages_pinned_label.set_text("")
                self.packages_reminder_status_row.set_subtitle(
                    "Could not inspect reminder timer"
                )
            if hasattr(self, "packages_auth_row"):
                self.packages_auth_row.set_subtitle(
                    "Could not inspect administrator authentication"
                )
            self._update_package_details()
            self._update_package_controls()
            return False

        self._packages_status = status
        self._packages_timestamp = time.strftime("%H:%M:%S")
        self._render_package_status(status)
        self._update_package_controls()
        return False

    def _render_package_status(self, status: packages_mod.PackageStatus):
        existing_caches = [info for info in status.cache_dirs if info.exists]
        cache_bytes = sum(info.bytes for info in existing_caches)
        cache_files = sum(info.files for info in existing_caches)
        aur_bytes = sum(cache.bytes for cache in status.aur_caches)

        if not status.pacman:
            self.packages_summary_row.set_title("Package maintenance unavailable")
            self.packages_summary_row.set_subtitle("pacman was not found on PATH")
        else:
            parts = [f"{packages_mod.format_bytes(cache_bytes)} pacman cache"]
            if status.orphans_error:
                parts.append("orphans unknown")
            else:
                count = len(status.orphans)
                parts.append(f"{count} orphan{'s' if count != 1 else ''}")
            if status.updates_error:
                parts.append("updates unknown")
            elif status.updates:
                count = len(status.updates)
                parts.append(f"{count} update{'s' if count != 1 else ''}")
            else:
                parts.append("up to date")
            if status.pinned:
                parts.append(
                    f"{len(status.pinned)} pinned"
                )
            if status.aur_caches:
                parts.append(
                    f"{packages_mod.format_bytes(aur_bytes)} AUR cache"
                )
            else:
                parts.append("no AUR cache")
            if self._packages_timestamp:
                parts.append(f"checked {self._packages_timestamp}")
            self.packages_summary_row.set_title("Package maintenance")
            self.packages_summary_row.set_subtitle(" · ".join(parts))

        if not status.pacman:
            cache_subtitle = "Pacman was not found on PATH"
        elif not existing_caches:
            missing = ", ".join(str(info.path) for info in status.cache_dirs)
            cache_subtitle = f"Cache directory not found: {missing}"
        else:
            paths = ", ".join(str(info.path) for info in existing_caches)
            cache_subtitle = (
                f"{packages_mod.format_bytes(cache_bytes)} in "
                f"{cache_files} files — {paths}"
            )
            if not status.paccache:
                cache_subtitle += (
                    " · paccache (pacman-contrib) is required to clean"
                )
            elif not status.privileged:
                cache_subtitle += " · Administrator authentication is unavailable"
        self.packages_cache_row.set_subtitle(cache_subtitle)

        if status.orphans_error:
            self.packages_orphan_row.set_subtitle(status.orphans_error)
            self.packages_orphan_row.set_expanded(False)
            self.packages_orphan_label.set_text("")
        elif status.orphans:
            count = len(status.orphans)
            self.packages_orphan_row.set_subtitle(
                f"{count} package{'s' if count != 1 else ''} can be removed"
            )
            self.packages_orphan_label.set_text(", ".join(status.orphans))
        else:
            self.packages_orphan_row.set_subtitle("No orphaned packages found")
            self.packages_orphan_row.set_expanded(False)
            self.packages_orphan_label.set_text("")

        by_helper = {cache.helper: cache for cache in status.aur_caches}
        for helper, (row, _button) in self._packages_aur_rows.items():
            cache = by_helper.get(helper)
            if cache is None:
                row.set_visible(False)
                continue
            row.set_visible(True)
            row.set_subtitle(
                f"{packages_mod.format_bytes(cache.bytes)} in "
                f"{cache.files} files — {cache.path}"
            )
        self.packages_aur_empty_row.set_visible(not status.aur_caches)

        if status.pinned_error:
            self.packages_pinned_row.set_subtitle(status.pinned_error)
            self.packages_pinned_row.set_expanded(False)
            self.packages_pinned_label.set_text("")
        elif status.pinned:
            count = len(status.pinned)
            self.packages_pinned_row.set_subtitle(
                f"{count} package{'s' if count != 1 else ''} pinned in IgnorePkg"
            )
            self.packages_pinned_label.set_text(", ".join(status.pinned))
        else:
            self.packages_pinned_row.set_subtitle("No pinned packages")
            self.packages_pinned_row.set_expanded(False)
            self.packages_pinned_label.set_text("")

        self._render_auto_update(status.auto_update)
        self._render_updates(status)
        self._render_reminder(status.reminder)
        self._render_privilege_session(status)
        self._sync_package_rows(status)

    def _render_privilege_session(self, status: packages_mod.PackageStatus):
        if not hasattr(self, "packages_auth_row"):
            return
        if status.sudo and status.askpass_tool:
            self.packages_auth_row.set_subtitle(
                "Authenticate once; sudo's temporary credential cache is "
                "reused for package actions instead of prompting every time"
            )
            self.packages_auth_button.set_visible(True)
            self.packages_auth_button.set_tooltip_text(
                "Prompt for your administrator password now and cache sudo "
                "credentials"
            )
        elif status.pkexec:
            self.packages_auth_row.set_subtitle(
                "Uses polkit (pkexec); each action may request authentication"
            )
            self.packages_auth_button.set_visible(False)
        else:
            self.packages_auth_row.set_subtitle(
                "Administrator authentication is unavailable"
            )
            self.packages_auth_button.set_visible(False)

    def _render_auto_update(self, auto: packages_mod.AutoUpdateStatus | None):
        if not hasattr(self, "packages_auto_status_row"):
            return
        if auto is None or not auto.available:
            error = (
                auto.error
                if auto is not None and auto.error
                else f"{packages_mod.AUTO_UPDATE_TIMER} was not found"
            )
            self.packages_auto_status_row.set_title("Scheduled updates unavailable")
            self.packages_auto_status_row.set_subtitle(error)
            self.packages_auto_status_row.set_tooltip_text(error)
            self.packages_auto_schedule_row.set_subtitle(
                f"{packages_mod.AUTO_UPDATE_TIMER} unavailable"
            )
            self._gui_set(
                lambda: (
                    self.packages_auto_mode_dropdown.set_selected(0),
                    self.packages_auto_schedule_row.set_active(False),
                )
            )
            return
        mode_label = packages_mod.AUTO_UPDATE_MODE_LABELS.get(
            auto.mode, auto.mode
        )
        detail_bits = [mode_label]
        if auto.mode == "download":
            detail_bits.append("packages are prefetched but not installed")
        elif auto.mode == "install":
            detail_bits.append("packages are upgraded automatically")
        else:
            detail_bits.append("unit command is custom")
        detail_bits.append(
            f"timer {'active' if auto.timer_active else 'inactive'}/"
            f"{'enabled' if auto.timer_enabled else 'disabled'}"
        )
        if auto.next_run:
            detail_bits.append(f"next {auto.next_run}")
        if auto.last_run:
            detail_bits.append(f"last {auto.last_run}")
        if auto.detail:
            detail_bits.append(auto.detail)
        subtitle = " · ".join(detail_bits)
        self.packages_auto_status_row.set_title("Scheduled updates")
        self.packages_auto_status_row.set_subtitle(subtitle)
        self.packages_auto_status_row.set_tooltip_text(subtitle)
        self.packages_auto_schedule_row.set_subtitle(
            f"{auto.timer} · "
            f"{'enabled' if auto.timer_enabled else 'disabled'}"
            + (f" · next {auto.next_run}" if auto.next_run else "")
        )
        selected_index = 1 if auto.mode == "install" else 0
        self._gui_set(
            lambda: (
                self.packages_auto_mode_dropdown.set_selected(selected_index),
                self.packages_auto_schedule_row.set_active(auto.timer_enabled),
            )
        )
        run_bits = [f"Runs {auto.service} immediately"]
        if auto.mode == "download":
            run_bits.append("(download only)")
        elif auto.mode == "install":
            run_bits.append("(download and install)")
        if auto.service_active:
            run_bits.append("currently running")
        self.packages_auto_run_row.set_subtitle(" ".join(run_bits))

    def _render_updates(self, status: packages_mod.PackageStatus):
        if not hasattr(self, "packages_updates_row"):
            return
        if status.updates_error:
            subtitle = f"Could not check updates: {status.updates_error}"
            self.packages_updates_row.set_subtitle(subtitle)
            self.packages_updates_row.set_tooltip_text(subtitle)
            self.packages_updates_label.set_text("")
        elif status.updates:
            count = len(status.updates)
            self.packages_updates_row.set_subtitle(
                f"{count} update{'s' if count != 1 else ''} available"
            )
            self.packages_updates_row.set_tooltip_text(
                f"{count} update{'s' if count != 1 else ''} available"
            )
            self.packages_updates_label.set_text(
                "\n".join(
                    f"{item.name}  {item.current} → {item.available}"
                    for item in status.updates
                )
            )
        else:
            self.packages_updates_row.set_subtitle("System is up to date")
            self.packages_updates_row.set_tooltip_text("System is up to date")
            self.packages_updates_label.set_text("")

    def _interval_label(self, hours: int) -> str:
        if hours % 24 == 0 and hours >= 24:
            days = hours // 24
            return f"every {days} day{'s' if days != 1 else ''}"
        return f"every {hours} hours"

    def _render_reminder(
        self, reminder: packages_mod.ReminderStatus | None
    ):
        if not hasattr(self, "packages_reminder_switch"):
            return
        if reminder is None:
            reminder = packages_mod.ReminderStatus(
                False,
                packages_mod.DEFAULT_REMINDER_INTERVAL,
                False,
                False,
                "",
                "",
                "",
            )
        try:
            interval_index = packages_mod.REMINDER_INTERVALS.index(
                reminder.interval_hours
            )
        except ValueError:
            interval_index = 2
        self._gui_set(
            lambda: (
                self.packages_reminder_switch.set_active(reminder.enabled),
                self.packages_reminder_interval_dropdown.set_selected(
                    interval_index
                ),
            )
        )
        interval_label = self._interval_label(reminder.interval_hours)
        if reminder.error:
            subtitle = reminder.error
        elif not reminder.enabled:
            subtitle = "Disabled"
        else:
            bits = [
                f"{packages_mod.REMINDER_TIMER} "
                f"{'active' if reminder.timer_active else 'inactive'}/"
                f"{'enabled' if reminder.timer_enabled else 'not enabled'}",
                interval_label,
            ]
            if reminder.next_run:
                bits.append(f"next {reminder.next_run}")
            if reminder.last_run:
                bits.append(f"last {reminder.last_run}")
            subtitle = " · ".join(bits)
        self.packages_reminder_status_row.set_subtitle(subtitle)
        self.packages_reminder_status_row.set_tooltip_text(subtitle)

    def _update_package_controls(self):
        if not hasattr(self, "packages_recheck_button"):
            return
        status = self._packages_status
        busy = self._packages_checking or self._packages_action_running
        self.packages_recheck_button.set_sensitive(not busy)
        self.packages_recheck_button.set_label(
            "Checking…" if self._packages_checking else "Recheck"
        )
        self.packages_updates_recheck_button.set_sensitive(not busy)
        self.packages_updates_recheck_button.set_label(
            "Checking…" if self._packages_checking else "Recheck"
        )
        can_packman = bool(
            status and status.pacman and status.paccache and status.privileged
        )
        can_orphans = bool(
            status
            and status.pacman
            and status.privileged
            and not status.orphans_error
            and status.orphans
        )
        self.packages_keep_dropdown.set_sensitive(not busy and can_packman)
        self.packages_clean_old_button.set_sensitive(not busy and can_packman)
        self.packages_clean_uninstalled_button.set_sensitive(
            not busy and can_packman
        )
        self.packages_orphan_button.set_sensitive(not busy and can_orphans)

        cache_tip = "Uses paccache with administrator authentication"
        if status and not status.paccache:
            cache_tip = "paccache (pacman-contrib) was not found on PATH"
        elif status and not status.privileged:
            cache_tip = "Administrator authentication is unavailable"
        self.packages_clean_old_button.set_tooltip_text(cache_tip)
        self.packages_clean_uninstalled_button.set_tooltip_text(cache_tip)

        orphan_tip = "Uses pacman -Rns with administrator authentication"
        if status and not status.pacman:
            orphan_tip = "pacman was not found on PATH"
        elif status and status.orphans_error:
            orphan_tip = status.orphans_error
        elif status and not status.orphans:
            orphan_tip = "No orphaned packages found"
        elif status and not status.privileged:
            orphan_tip = "Administrator authentication is unavailable"
        self.packages_orphan_button.set_tooltip_text(orphan_tip)

        available_aur = (
            {cache.helper for cache in status.aur_caches}
            if status is not None
            else set()
        )
        for helper, (_row, button) in self._packages_aur_rows.items():
            button.set_sensitive(not busy and helper in available_aur)

        auto = status.auto_update if status else None
        can_auto = bool(
            status and status.privileged and auto and auto.available
        )
        self.packages_auto_mode_dropdown.set_sensitive(
            not busy and can_auto
        )
        self.packages_auto_schedule_row.set_sensitive(not busy and can_auto)
        self.packages_auto_run_button.set_sensitive(not busy and can_auto)
        auto_tip = (
            f"Controls {packages_mod.AUTO_UPDATE_TIMER} with "
            "administrator authentication"
        )
        if status and not auto:
            auto_tip = "Automatic update status is unavailable"
        elif auto and not auto.available:
            auto_tip = auto.error or f"{packages_mod.AUTO_UPDATE_TIMER} was not found"
        elif status and not status.privileged:
            auto_tip = "Administrator authentication is unavailable"
        self.packages_auto_mode_row.set_tooltip_text(auto_tip)
        self.packages_auto_schedule_row.set_tooltip_text(auto_tip)
        self.packages_auto_run_button.set_tooltip_text(auto_tip)

        can_updates = bool(
            status
            and status.pacman
            and status.privileged
            and not status.updates_error
            and status.updates
        )
        self.packages_updates_install_button.set_sensitive(
            not busy and can_updates
        )
        if status and status.updates_error:
            updates_tip = status.updates_error
        elif status and not status.pacman:
            updates_tip = "pacman was not found on PATH"
        elif status and not status.privileged:
            updates_tip = "Administrator authentication is unavailable"
        elif status and not status.updates:
            updates_tip = "No updates available"
        else:
            updates_tip = (
                "Uses pacman -Su --noconfirm with administrator authentication"
            )
        self.packages_updates_install_button.set_tooltip_text(updates_tip)

        if hasattr(self, "packages_auth_button"):
            can_sudo = bool(
                status and status.sudo and status.askpass_tool
            )
            self.packages_auth_button.set_sensitive(not busy and can_sudo)

        self.packages_reminder_switch.set_sensitive(not busy and status is not None)
        self.packages_reminder_interval_dropdown.set_sensitive(
            not busy and status is not None
        )
        self.packages_reminder_test_button.set_sensitive(
            not busy and bool(status and status.python3)
        )
        self._update_package_manager_controls()

    # ---- Confirmation / actions ---------------------------------------

    def _confirm_package_action(
        self,
        title: str,
        body: str,
        action_label: str,
        on_confirm,
        *,
        destructive: bool = True,
        on_cancel=None,
    ):
        dialog = Adw.AlertDialog.new(title, body)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("action", action_label)
        dialog.set_response_appearance(
            "action",
            (
                Adw.ResponseAppearance.DESTRUCTIVE
                if destructive
                else Adw.ResponseAppearance.SUGGESTED
            ),
        )
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_dialog, response):
            if response == "action":
                on_confirm()
            elif on_cancel is not None:
                on_cancel()
            return False

        dialog.connect("response", on_response)
        dialog.present(self)

    def _on_packages_auth_clicked(self, _button):
        status = self._packages_status
        if not status or not status.sudo or not status.askpass_tool:
            if status and status.pkexec:
                self.toast(
                    "Using polkit (pkexec) for administrator authentication"
                )
            else:
                self.toast("Administrator authentication is unavailable")
            return
        self._start_package_action(
            "sudo_authenticate",
            "Authenticating administrator session",
            {},
        )

    def _on_packages_clean_old_clicked(self, _button):
        status = self._packages_status
        if not status or not status.paccache or not status.privileged:
            self.toast("Package cache cleaning is unavailable")
            return
        selected = self.packages_keep_dropdown.get_selected()
        if not 0 <= selected < len(packages_mod.PACMAN_KEEP_CHOICES):
            selected = 0
        keep = packages_mod.PACMAN_KEEP_CHOICES[selected]
        cache_bytes = sum(info.bytes for info in status.cache_dirs if info.exists)
        body = (
            f"Remove cached package archives except the newest "
            f"{keep} version{'s' if keep != 1 else ''} of each package."
        )
        if cache_bytes:
            body += f"\n\nCurrent cache: {packages_mod.format_bytes(cache_bytes)}."
        body += (
            "\n\nAdministrator authentication will be requested if the sudo session has expired. This keeps "
            "rollback copies for the newest versions."
        )
        self._confirm_package_action(
            "Clean old package cache?",
            body,
            "Clean",
            lambda: self._start_package_action(
                "paccache_old",
                "Cleaning old package cache",
                {
                    "keep": keep,
                    "paccache": status.paccache,
                    "pkexec": status.pkexec,
                },
            ),
        )

    def _on_packages_clean_uninstalled_clicked(self, _button):
        status = self._packages_status
        if not status or not status.paccache or not status.privileged:
            self.toast("Package cache cleaning is unavailable")
            return
        cache_bytes = sum(info.bytes for info in status.cache_dirs if info.exists)
        body = (
            "Remove every cached archive belonging to packages that are not "
            "currently installed."
        )
        if cache_bytes:
            body += f"\n\nCurrent cache: {packages_mod.format_bytes(cache_bytes)}."
        body += (
            "\n\nAdministrator authentication will be requested if the sudo session has expired. These "
            "archives must be downloaded again if needed later."
        )
        self._confirm_package_action(
            "Remove cached uninstalled packages?",
            body,
            "Remove",
            lambda: self._start_package_action(
                "paccache_uninstalled",
                "Removing cached uninstalled packages",
                {
                    "paccache": status.paccache,
                    "pkexec": status.pkexec,
                },
            ),
        )

    def _on_packages_remove_orphans_clicked(self, _button):
        status = self._packages_status
        if not status or not status.pacman or not status.privileged:
            self.toast("Orphan removal is unavailable")
            return
        if not status.orphans:
            self.toast("No orphaned packages found")
            return
        orphans = list(status.orphans)
        names = ", ".join(orphans)
        if len(names) > 1000:
            names = names[:1000].rsplit(", ", 1)[0] + (
                f", … (+{len(orphans)} total)"
            )
        body = (
            f"Remove {len(orphans)} orphaned package"
            f"{'s' if len(orphans) != 1 else ''} with pacman -Rns?\n\n"
            f"{names}\n\nAdministrator authentication will be requested if the sudo session has expired."
        )
        self._confirm_package_action(
            f"Remove {len(orphans)} orphaned package"
            f"{'s' if len(orphans) != 1 else ''}?",
            body,
            "Remove",
            lambda: self._start_package_action(
                "remove_orphans",
                "Removing orphaned packages",
                {
                    "orphans": orphans,
                    "pacman": status.pacman,
                    "pkexec": status.pkexec,
                },
            ),
        )

    def _on_packages_clear_aur_clicked(self, _button, helper: str):
        status = self._packages_status
        cache = (
            next(
                (item for item in status.aur_caches if item.helper == helper),
                None,
            )
            if status is not None
            else None
        )
        if cache is None:
            self.toast(f"{helper} cache was not found")
            return
        body = (
            f"Delete all files in the {helper} cache?\n\n"
            f"{cache.path}\n"
            f"{packages_mod.format_bytes(cache.bytes)} in {cache.files} files\n\n"
            "Downloaded sources and built packages will be fetched or "
            "rebuilt again when next needed."
        )
        self._confirm_package_action(
            f"Clear {helper} cache?",
            body,
            "Clear",
            lambda: self._start_package_action(
                "aur_cache",
                f"Clearing {helper} cache",
                {"path": cache.path},
            ),
        )

    # ---- Auto-update / reminder handlers ------------------------------

    def _restore_auto_update_widgets(
        self, auto: packages_mod.AutoUpdateStatus | None
    ):
        if auto is None:
            return
        selected_index = 1 if auto.mode == "install" else 0
        self._gui_set(
            lambda: (
                self.packages_auto_mode_dropdown.set_selected(selected_index),
                self.packages_auto_schedule_row.set_active(auto.timer_enabled),
            )
        )

    def _on_auto_update_mode_changed(self, dropdown, _param):
        if self._packages_rendering:
            return
        status = self._packages_status
        auto = status.auto_update if status else None
        if not status or not status.privileged or not auto or not auto.available:
            self._restore_auto_update_widgets(auto)
            return
        index = dropdown.get_selected()
        if index not in (0, 1):
            return
        desired = packages_mod.AUTO_UPDATE_MODES[index]
        if auto.mode in packages_mod.AUTO_UPDATE_MODES and desired == auto.mode:
            return
        restore = lambda: self._restore_auto_update_widgets(auto)
        if desired == "install":
            title = "Enable automatic package installation?"
            body = (
                "The system timer will run pacman -Syu --noconfirm instead "
                "of only downloading packages. Updates will be installed "
                "automatically on the next timer run.\n\n"
                "This adds a systemd drop-in override to "
                f"{packages_mod.AUTO_UPDATE_SERVICE} and asks for "
                "administrator authentication."
            )
        else:
            title = "Switch to download-only updates?"
            body = (
                "Remove the Peel drop-in override so the existing "
                f"{packages_mod.AUTO_UPDATE_SERVICE} runs pacman -Syuw "
                "--noconfirm again. Packages will be downloaded but not "
                "installed.\n\nAdministrator authentication will be requested if the sudo session has expired."
            )
        self._confirm_package_action(
            title,
            body,
            "Continue",
            lambda: self._start_package_action(
                "auto_update_mode",
                "Updating automatic update mode",
                {
                    "mode": desired,
                    "pkexec": status.pkexec,
                    "python": status.python3
                    or packages_mod._system_python(),
                    "systemctl": status.systemctl or "/usr/bin/systemctl",
                },
            ),
            destructive=desired == "install",
            on_cancel=restore,
        )

    def _on_auto_update_schedule_toggled(self, row, _param):
        if self._packages_rendering:
            return
        status = self._packages_status
        auto = status.auto_update if status else None
        if not status or not status.privileged or not auto or not auto.available:
            if auto is not None:
                self._gui_set(lambda: row.set_active(auto.timer_enabled))
            return
        desired = row.get_active()
        if desired == auto.timer_enabled:
            return
        restore = lambda: self._gui_set(
            lambda: row.set_active(auto.timer_enabled)
        )
        mode_text = {
            "download": "downloads packages only",
            "install": "downloads and installs packages",
        }.get(auto.mode, "uses the configured service command")
        if desired:
            title = "Enable scheduled updates?"
            body = (
                f"Enable and start {packages_mod.AUTO_UPDATE_TIMER}, which "
                f"runs {packages_mod.AUTO_UPDATE_SERVICE} and {mode_text}."
                "\n\nAdministrator authentication will be requested if the sudo session has expired."
            )
            label = "Enable"
            action_label = "Enabling scheduled updates"
        else:
            title = "Disable scheduled updates?"
            body = (
                f"Disable and stop {packages_mod.AUTO_UPDATE_TIMER}. "
                "Scheduled package updates will no longer run automatically."
                "\n\nAdministrator authentication will be requested if the sudo session has expired."
            )
            label = "Disable"
            action_label = "Disabling scheduled updates"
        self._confirm_package_action(
            title,
            body,
            label,
            lambda: self._start_package_action(
                "auto_update_schedule",
                action_label,
                {
                    "enabled": desired,
                    "pkexec": status.pkexec,
                    "systemctl": status.systemctl or "/usr/bin/systemctl",
                },
            ),
            destructive=not desired,
            on_cancel=restore,
        )

    def _on_auto_update_run_clicked(self, _button):
        status = self._packages_status
        auto = status.auto_update if status else None
        if not status or not status.privileged or not auto or not auto.available:
            self.toast("Scheduled package updates are unavailable")
            return
        if auto.mode == "install":
            what = "download and install package updates"
        elif auto.mode == "download":
            what = "download package updates without installing them"
        else:
            what = "run the configured update command"
        body = (
            f"Run {packages_mod.AUTO_UPDATE_SERVICE} now? It will {what}."
            "\n\nAdministrator authentication will be requested if the sudo session has expired. The "
            "operation may take a while."
        )
        self._confirm_package_action(
            "Run scheduled update now?",
            body,
            "Run now",
            lambda: self._start_package_action(
                "run_auto_update",
                "Running scheduled package update",
                {
                    "pkexec": status.pkexec,
                    "systemctl": status.systemctl or "/usr/bin/systemctl",
                },
            ),
            destructive=auto.mode == "install",
        )

    def _on_updates_install_clicked(self, _button):
        status = self._packages_status
        if not status or not status.pacman or not status.privileged:
            self.toast("Update installation is unavailable")
            return
        if not status.updates:
            self.toast("No updates available")
            return
        updates = list(status.updates)
        names = [
            f"{item.name} {item.current} → {item.available}"
            for item in updates[:10]
        ]
        if len(updates) > 10:
            names.append(f"… and {len(updates) - 10} more")
        body = (
            f"Install {len(updates)} available update"
            f"{'s' if len(updates) != 1 else ''} with pacman -Su "
            "--noconfirm?\n\n"
            + "\n".join(names)
            + "\n\nAdministrator authentication will be requested if the sudo session has expired. "
            "Downloaded archives in the pacman cache are reused."
        )
        self._confirm_package_action(
            f"Install {len(updates)} update"
            f"{'s' if len(updates) != 1 else ''}?",
            body,
            "Install",
            lambda: self._start_package_action(
                "install_updates",
                "Installing package updates",
                {
                    "pacman": status.pacman,
                    "pkexec": status.pkexec,
                    "count": len(updates),
                },
            ),
        )

    def _on_reminder_toggled(self, row, _param):
        if self._packages_rendering:
            return
        status = self._packages_status
        reminder = status.reminder if status else None
        if status is None or reminder is None:
            return
        desired = row.get_active()
        if desired == reminder.enabled:
            return
        self._start_package_action(
            "reminder_configure",
            "Updating update reminders",
            {
                "home": str(Path.home()),
                "enabled": desired,
                "interval": reminder.interval_hours,
                "systemctl": status.systemctl or "",
            },
        )

    def _on_reminder_interval_changed(self, dropdown, _param):
        if self._packages_rendering:
            return
        status = self._packages_status
        reminder = status.reminder if status else None
        if status is None or reminder is None:
            return
        index = dropdown.get_selected()
        if not 0 <= index < len(packages_mod.REMINDER_INTERVALS):
            return
        interval = packages_mod.REMINDER_INTERVALS[index]
        if interval == reminder.interval_hours:
            return
        self._start_package_action(
            "reminder_configure",
            "Updating update reminder interval",
            {
                "home": str(Path.home()),
                "enabled": reminder.enabled,
                "interval": interval,
                "systemctl": status.systemctl or "",
            },
        )

    def _on_reminder_test_clicked(self, _button):
        status = self._packages_status
        if not status or not status.python3:
            self.toast("Update reminder test is unavailable")
            return
        self._start_package_action(
            "reminder_test",
            "Sending test update reminder",
            {
                "python": status.python3,
                "repo": str(Path(__file__).resolve().parents[2]),
            },
        )

    def _stop_package_progress_timer(self):
        if self._packages_progress_timer_id:
            try:
                GLib.source_remove(self._packages_progress_timer_id)
            except Exception:  # noqa: BLE001 - source may already be gone
                pass
            self._packages_progress_timer_id = 0

    def _tick_package_progress(self):
        if self._packages_progress_bar is None:
            self._packages_progress_timer_id = 0
            return False
        self._packages_progress_bar.pulse()
        if self._packages_progress_elapsed_label is not None:
            elapsed = int(
                max(0.0, time.monotonic() - self._packages_progress_started)
            )
            self._packages_progress_elapsed_label.set_text(
                f"{elapsed}s elapsed"
            )
        return True

    def _open_package_progress_dialog(self, title: str):
        self._stop_package_progress_timer()
        dialog = Adw.Dialog()
        dialog.set_title(title)
        dialog.set_content_width(680)
        dialog.set_content_height(540)
        dialog.set_can_close(False)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_start_title_buttons(False)
        header.set_show_end_title_buttons(False)

        spinner = Gtk.Spinner()
        spinner.set_valign(Gtk.Align.CENTER)
        spinner.set_size_request(20, 20)
        spinner.start()
        header.pack_start(spinner)

        window_title = Adw.WindowTitle(
            title=title, subtitle="Waiting for output…"
        )
        header.set_title_widget(window_title)

        close = Gtk.Button(label="Close")
        close.set_valign(Gtk.Align.CENTER)
        close.set_sensitive(False)
        close.connect("clicked", lambda *_: dialog.close())
        header.pack_end(close)
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(12)
        content.set_margin_end(12)

        progress_bar = Gtk.ProgressBar()
        progress_bar.set_pulse_step(0.08)
        progress_bar.pulse()
        content.append(progress_bar)

        elapsed_label = Gtk.Label(xalign=0)
        elapsed_label.add_css_class("dim-label")
        elapsed_label.set_text("0s elapsed")
        content.append(elapsed_label)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC
        )
        scroller.set_vexpand(True)
        scroller.set_min_content_height(340)
        scroller.set_has_frame(True)

        text_view = Gtk.TextView()
        text_view.set_editable(False)
        text_view.set_cursor_visible(False)
        text_view.set_monospace(True)
        text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text_view.set_left_margin(10)
        text_view.set_right_margin(10)
        text_view.set_top_margin(8)
        text_view.set_bottom_margin(8)
        scroller.set_child(text_view)
        content.append(scroller)

        toolbar.set_content(content)
        dialog.set_child(toolbar)
        dialog.connect("closed", self._on_package_progress_closed)

        self._packages_progress_dialog = dialog
        self._packages_progress_title = window_title
        self._packages_progress_spinner = spinner
        self._packages_progress_bar = progress_bar
        self._packages_progress_elapsed_label = elapsed_label
        self._packages_progress_close_button = close
        self._packages_progress_text_view = text_view
        self._packages_progress_started = time.monotonic()
        self._packages_progress_timer_id = GLib.timeout_add(
            200, self._tick_package_progress
        )
        self._append_package_progress("Starting…")
        dialog.present(self)

    def _on_package_progress_closed(self, dialog):
        if self._packages_progress_dialog is not dialog:
            return
        self._stop_package_progress_timer()
        self._packages_progress_dialog = None
        self._packages_progress_title = None
        self._packages_progress_spinner = None
        self._packages_progress_bar = None
        self._packages_progress_elapsed_label = None
        self._packages_progress_close_button = None
        self._packages_progress_text_view = None

    def _append_package_progress(self, line: str):
        text_view = self._packages_progress_text_view
        if text_view is None:
            return False
        cleaned = str(line).rstrip()
        buffer = text_view.get_buffer()
        if buffer.get_line_count() > 4000:
            start = buffer.get_start_iter()
            end = buffer.get_iter_at_line(500)
            buffer.delete(start, end)
        end = buffer.get_end_iter()
        if buffer.get_char_count():
            buffer.insert(end, "\n")
            end = buffer.get_end_iter()
        buffer.insert(end, cleaned)
        mark = buffer.get_mark("peel-progress-end")
        end = buffer.get_end_iter()
        if mark is None:
            mark = buffer.create_mark("peel-progress-end", end, False)
        else:
            buffer.move_mark(mark, end)
        text_view.scroll_to_mark(mark, 0.0, True, 0.0, 0.0)
        if self._packages_progress_title is not None:
            subtitle = cleaned
            if len(subtitle) > 120:
                subtitle = subtitle[:119] + "…"
            if subtitle:
                self._packages_progress_title.set_subtitle(subtitle)
        return False

    def _finish_package_progress(self, ok: bool, message: str):
        self._stop_package_progress_timer()
        if self._packages_progress_dialog is None:
            return False
        if self._packages_progress_spinner is not None:
            self._packages_progress_spinner.stop()
            self._packages_progress_spinner.set_visible(False)
        if self._packages_progress_bar is not None:
            self._packages_progress_bar.set_fraction(1.0 if ok else 0.0)
        elapsed = int(
            max(0.0, time.monotonic() - self._packages_progress_started)
        )
        if self._packages_progress_elapsed_label is not None:
            self._packages_progress_elapsed_label.set_text(
                f"{'Finished' if ok else 'Stopped'} after {elapsed}s"
            )
        self._append_package_progress(
            ("✓ " if ok else "✗ ") + message
        )
        if self._packages_progress_title is not None:
            self._packages_progress_title.set_subtitle(message)
        if self._packages_progress_close_button is not None:
            self._packages_progress_close_button.set_sensitive(True)
        if self._packages_progress_dialog is not None:
            self._packages_progress_dialog.set_can_close(True)
        return False

    def _start_package_action(self, kind: str, label: str, payload: dict):
        if self._packages_action_running:
            self.toast("A package action is already running")
            return
        self._packages_action_running = True
        show_progress = kind in PACKAGE_PROGRESS_ACTION_KINDS
        payload = dict(payload)
        status = self._packages_status
        if status is not None:
            payload.setdefault("pkexec", status.pkexec)
            payload.setdefault("sudo", status.sudo)
            payload.setdefault("askpass_tool", status.askpass_tool)
        self.packages_summary_row.set_title(f"{label}…")
        if show_progress:
            subtitle = "See the progress window for live output"
        elif kind == "sudo_authenticate":
            subtitle = "Waiting for the administrator password prompt"
        else:
            subtitle = "Waiting for the package operation to finish"
        self.packages_summary_row.set_subtitle(subtitle)
        self._update_package_controls()
        if show_progress:
            self._open_package_progress_dialog(label)
        self.toast(f"{label}…")
        threading.Thread(
            target=self._packages_action_worker,
            args=(kind, payload, show_progress),
            daemon=True,
        ).start()

    def _packages_action_worker(
        self, kind: str, payload: dict, show_progress: bool = False
    ):
        ok = False
        message = ""

        def on_output(line: str):
            if show_progress:
                GLib.idle_add(self._append_package_progress, line)

        def run_package_command(
            command: list[str],
            timeout: float = 600.0,
            *,
            cwd: Path | str | None = None,
            privileged: bool = True,
        ):
            if privileged:
                session = packages_mod.PrivilegeSession(
                    sudo_path=payload.get("sudo"),
                    pkexec_path=payload.get("pkexec"),
                    askpass_tool=payload.get("askpass_tool"),
                )
                auth = session.ensure_authenticated(
                    on_output=on_output if show_progress else None
                )
                if not auth.ok:
                    return auth
                command = session.command(command)
            if show_progress:
                on_output(
                    "$ " + packages_mod.format_command_for_progress(command)
                )
            kwargs: dict = {"timeout": timeout}
            if cwd is not None:
                kwargs["cwd"] = cwd
            if show_progress:
                kwargs["on_output"] = on_output
            return packages_mod.run_command(command, **kwargs)

        try:
            if kind == "sudo_authenticate":
                session = packages_mod.PrivilegeSession(
                    sudo_path=payload.get("sudo"),
                    pkexec_path=payload.get("pkexec"),
                    askpass_tool=payload.get("askpass_tool"),
                )
                result = session.ensure_authenticated()
                ok = result.ok
                if ok:
                    message = (
                        "Administrator session authenticated"
                        if session.sudo_available
                        else "pkexec will be used for administrator authentication"
                    )
                else:
                    message = result.message
            elif kind == "paccache_old":
                command = packages_mod.build_paccache_command(
                    int(payload["keep"]),
                    paccache_path=payload["paccache"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command)
                ok, message = result.ok, result.message
            elif kind == "paccache_uninstalled":
                command = packages_mod.build_paccache_command(
                    0,
                    uninstalled=True,
                    paccache_path=payload["paccache"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command)
                ok, message = result.ok, result.message
            elif kind == "remove_orphans":
                orphans = list(payload["orphans"])
                command = packages_mod.build_orphan_remove_command(
                    orphans,
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=900.0)
                ok = result.ok
                if ok:
                    count = len(orphans)
                    message = (
                        f"Removed {count} orphaned package"
                        f"{'s' if count != 1 else ''}"
                    )
                else:
                    message = result.message
            elif kind == "aur_cache":
                freed, errors = packages_mod.clear_aur_caches(
                    [payload["path"]]
                )
                if errors:
                    ok = False
                    message = "Could not remove all cache files: " + "; ".join(
                        errors[:3]
                    )
                else:
                    ok = True
                    message = (
                        f"Cleared AUR cache "
                        f"({packages_mod.format_bytes(freed)})"
                    )
            elif kind in ("install_package", "install_packages"):
                names = payload.get("names")
                if names is None:
                    names = [payload["name"]]
                command = packages_mod.build_install_packages_command(
                    names,
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=1800.0)
                ok = result.ok
                if ok:
                    count = len(names)
                    message = (
                        f"Installed {names[0]}"
                        if count == 1
                        else f"Installed {count} packages"
                    )
                else:
                    message = result.message
            elif kind in ("uninstall_package", "uninstall_packages"):
                names = payload.get("names")
                if names is None:
                    names = [payload["name"]]
                command = packages_mod.build_uninstall_packages_command(
                    names,
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=900.0)
                ok = result.ok
                if ok:
                    count = len(names)
                    message = (
                        f"Uninstalled {names[0]}"
                        if count == 1
                        else f"Uninstalled {count} packages"
                    )
                else:
                    message = result.message
            elif kind in ("pin_package", "pin_packages"):
                names = payload.get("names")
                if names is None:
                    names = [payload["name"]]
                command = packages_mod.build_pin_packages_command(
                    names,
                    payload["pinned"],
                    conf_path=payload["conf"],
                    pkexec_path=payload["pkexec"],
                    python_path=payload["python"],
                )
                result = run_package_command(command, timeout=60.0)
                ok, message = result.ok, result.message
            elif kind == "auto_update_mode":
                command = packages_mod.build_auto_update_mode_command(
                    payload["mode"],
                    pkexec_path=payload["pkexec"],
                    python_path=payload["python"],
                    systemctl_path=payload["systemctl"],
                )
                result = run_package_command(command, timeout=60.0)
                ok, message = result.ok, result.message
            elif kind == "auto_update_schedule":
                command = packages_mod.build_auto_update_schedule_command(
                    bool(payload["enabled"]),
                    pkexec_path=payload["pkexec"],
                    systemctl_path=payload["systemctl"],
                )
                result = run_package_command(command, timeout=60.0)
                ok = result.ok
                if ok:
                    message = (
                        "Scheduled updates enabled"
                        if payload["enabled"]
                        else "Scheduled updates disabled"
                    )
                else:
                    message = result.message
            elif kind == "run_auto_update":
                command = packages_mod.build_auto_update_run_command(
                    pkexec_path=payload["pkexec"],
                    systemctl_path=payload["systemctl"],
                )
                result = run_package_command(command, timeout=3600.0)
                ok = result.ok
                message = (
                    "Scheduled package update finished"
                    if ok
                    else result.message
                )
            elif kind == "install_updates":
                command = packages_mod.build_update_install_command(
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=3600.0)
                ok = result.ok
                if ok:
                    count = int(payload.get("count", 0))
                    message = (
                        f"Installed {count} update"
                        f"{'s' if count != 1 else ''}"
                    )
                else:
                    message = result.message
            elif kind == "reminder_configure":
                result = packages_mod.configure_reminder(
                    payload.get("home"),
                    enabled=bool(payload["enabled"]),
                    interval_hours=int(payload["interval"]),
                    systemctl_path=payload.get("systemctl") or None,
                )
                ok, message = result.ok, result.message
            elif kind == "reminder_test":
                result = run_package_command(
                    [
                        payload["python"],
                        "-m",
                        "peel.update_reminder",
                        "--force",
                    ],
                    timeout=60.0,
                    cwd=payload["repo"],
                    privileged=False,
                )
                ok = result.ok
                message = (
                    "Update reminder notification sent"
                    if ok
                    else result.message
                )
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            ok = False
            message = str(exc)
        if not ok and message and message != "Authentication cancelled":
            message = f"Action failed: {message}"
        if show_progress:
            progress_message = message or (
                "Package action completed" if ok else "Package action failed"
            )
            GLib.idle_add(
                self._finish_package_progress, ok, progress_message
            )
        GLib.idle_add(
            self._packages_action_done, ok, message, kind, payload
        )

    def _packages_action_done(
        self,
        ok: bool,
        message: str,
        kind: str = "",
        payload: dict | None = None,
    ):
        self._packages_action_running = False
        if not message:
            message = (
                "Package action completed" if ok else "Package action failed"
            )
        self.toast(message)
        self.refresh_package_status()
        if kind in (
            "install_package",
            "install_packages",
            "uninstall_package",
            "uninstall_packages",
            "install_updates",
        ):
            self.load_package_catalog()
        return False

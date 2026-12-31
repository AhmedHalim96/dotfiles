"""Packages page catalog loading and AUR search metadata."""

from __future__ import annotations

import threading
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

class PackagesCatalogMixin:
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
            {
                item.name: item
                for item in (*status.updates, *status.aur_updates)
            }
            if status
            else {}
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
        self._packages_catalog_names = {item.name for item in items}
        self._packages_rows_by_name = by_name
        self._packages_aur_search_rows = []
        self._packages_aur_search_names = set()
        self._packages_aur_searching = False
        self._packages_aur_search_error = ""
        self._packages_aur_search_query = ""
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
        self._schedule_aur_search()
        return False

    def _schedule_aur_search(self):
        if not hasattr(self, "_packages_aur_search_source_id"):
            return
        if self._packages_aur_search_source_id:
            GLib.source_remove(self._packages_aur_search_source_id)
            self._packages_aur_search_source_id = 0
        text = (
            self.packages_search_entry.get_text().strip()
            if hasattr(self, "packages_search_entry")
            else ""
        )
        status = self._packages_status
        helper = status.aur_helper if status is not None else None
        if not text or not helper or not self._packages_catalog_loaded:
            self._packages_aur_search_seq += 1
            self._packages_aur_searching = False
            self._packages_aur_search_error = ""
            self._packages_aur_search_query = ""
            self._clear_aur_search_rows()
            self._update_package_table_status()
            return
        self._packages_aur_search_source_id = GLib.timeout_add(
            350, self._start_aur_search_timer
        )

    def _start_aur_search_timer(self):
        self._packages_aur_search_source_id = 0
        self._start_aur_search()
        return False

    def _start_aur_search(self):
        text = self.packages_search_entry.get_text().strip()
        status = self._packages_status
        helper = status.aur_helper if status is not None else None
        if not text or not helper:
            return
        self._packages_aur_search_seq += 1
        sequence = self._packages_aur_search_seq
        self._packages_aur_searching = True
        self._packages_aur_search_error = ""
        self._packages_aur_search_query = text
        self._update_package_table_status()
        threading.Thread(
            target=self._package_aur_search_worker,
            args=(sequence, text, helper),
            daemon=True,
        ).start()

    def _package_aur_search_worker(self, sequence: int, query: str, helper: str):
        items = None
        error = ""
        try:
            items = packages_mod.search_aur_packages(
                query, helper_path=helper
            )
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(
            self._package_aur_search_done, sequence, items, error
        )

    def _package_aur_search_done(self, sequence, items, error):
        if sequence != self._packages_aur_search_seq:
            return False
        self._packages_aur_searching = False
        if error or items is None:
            self._packages_aur_search_error = error or "Unknown error"
            self._clear_aur_search_rows()
            self._update_package_table_status()
            self._update_package_manager_controls()
            return False
        self._packages_aur_search_error = ""
        self._set_aur_search_rows(items)
        return False

    def _clear_aur_search_rows(self):
        if not hasattr(self, "_packages_aur_search_rows"):
            return
        old_rows = self._packages_aur_search_rows
        old_names = self._packages_aur_search_names
        if not old_rows:
            return
        old_set = set(old_rows)
        store = self.packages_list_store
        for index in range(store.get_n_items() - 1, -1, -1):
            if store.get_item(index) in old_set:
                store.remove(index)
        for name in old_names:
            if name not in self._packages_catalog_names:
                self._packages_rows_by_name.pop(name, None)
        self._packages_aur_search_rows = []
        self._packages_aur_search_names = set()
        self._packages_filter.changed(Gtk.FilterChange.DIFFERENT)
        sorter = self.packages_column_view.get_sorter()
        if sorter is not None:
            sorter.changed(Gtk.SorterChange.DIFFERENT)
        self._update_package_details()
        self._update_package_manager_controls()

    def _set_aur_search_rows(self, items):
        self._clear_aur_search_rows()
        if not items:
            self._update_package_table_status()
            self._update_package_manager_controls()
            return
        status = self._packages_status
        pinned = set(status.pinned) if status is not None else set()
        updates = (
            {
                item.name: item
                for item in (*status.updates, *status.aur_updates)
            }
            if status is not None
            else {}
        )
        rows: list[PackageRow] = []
        added_names: set[str] = set()
        for item in items:
            if item.name in self._packages_catalog_names or item.name in added_names:
                continue
            row = PackageRow(item)
            row.pinned = item.name in pinned
            row.update = updates.get(item.name)
            rows.append(row)
            added_names.add(item.name)
            self._packages_rows_by_name[item.name] = row
            self.packages_list_store.append(row)
        self._packages_aur_search_rows = rows
        self._packages_aur_search_names = added_names
        self._packages_filter.changed(Gtk.FilterChange.DIFFERENT)
        sorter = self.packages_column_view.get_sorter()
        if sorter is not None:
            sorter.changed(Gtk.SorterChange.DIFFERENT)
        self._update_package_table_status()
        self._update_package_details()
        self._update_package_manager_controls()

    def _sync_package_rows(self, status: packages_mod.PackageStatus):
        if not hasattr(self, "_packages_filter"):
            return
        pinned = set(status.pinned)
        updates = {
            item.name: item
            for item in (*status.updates, *status.aur_updates)
        }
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

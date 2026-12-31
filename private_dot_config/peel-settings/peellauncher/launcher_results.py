"""Launcher result loading, ranking, row rendering and launching."""

from __future__ import annotations

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell, Pango  # noqa: E402

from .layout import placement_margins, resolve_placement  # noqa: E402
from . import options as launcher_options  # noqa: E402
from .options import LauncherOptions, UsageError  # noqa: E402

from .ui_common import (  # noqa: E402
    APP_ID,
    DEFAULT_CONFIG,
    DEFAULT_STYLE,
    DEFAULT_LAUNCHER,
    FALLBACK_CSS,
    ROW_HEIGHT,
    DMENU_ROW_HEIGHT,
    RESULT_BATCH_SIZE,
    PANEL_CHROME_ALLOWANCE,
    PANEL_BOTTOM_MARGIN,
    _css_escape,
    configure_password_entry,
    font_override_css,
    _ANCHOR_ALIGN,
    load_launcher_config,
    _connector,
    _mmsg_socket_cursor_monitor,
    cursor_monitor_name,
)

POINTER_MOVE_TOLERANCE = 2.0


class _LauncherResultsMixin:
    def _arm_pointer_guard(self) -> None:
        """Ignore pointer hover until the cursor actually moves after launch."""
        self._pointer_guard = True
        self._pointer_guard_pos = None

    def _search_query_active(self) -> bool:
        entry = getattr(self, "entry", None)
        if entry is None:
            return False
        try:
            return bool(entry.get_text().strip())
        except Exception:  # noqa: BLE001 - entry may be torn down during hide
            return False

    def _on_row_motion(self, index: int, x: float, y: float) -> None:
        if getattr(self, "_pointer_guard", False):
            last = getattr(self, "_pointer_guard_pos", None)
            if last is None:
                self._pointer_guard_pos = (float(x), float(y))
                return
            dx = float(x) - last[0]
            dy = float(y) - last[1]
            if dx * dx + dy * dy < POINTER_MOVE_TOLERANCE * POINTER_MOVE_TOLERANCE:
                return
            self._pointer_guard = False
            self._pointer_guard_pos = None
        if self._search_query_active():
            return
        self._select_index(index, scroll=False)

    def _begin_load_entries(self) -> bool:
        self._load_source_id = None
        self._load_entries()
        return False

    def _load_entries(self) -> None:
        if self.window is None or self.entry is None:
            return
        from . import apps, frecency

        self.history_path = frecency.configured_history_path()
        self.history = frecency.load_history(self.history_path)
        if self.options.mode == "dmenu":
            self._entries = []
            self._path_names = set()
        elif self.service_mode:
            self._refresh_warm_index()
            base_entries = self._base_entries or []
            if self.options.show_actions:
                if self._action_entries is None:
                    self._action_entries = apps.expand_desktop_actions(
                        base_entries
                    )
                self._entries = list(self._action_entries)
            else:
                self._entries = list(base_entries)
            if self.options.list_executables:
                self._entries.extend(self._path_entries or [])
                self._path_names = set(self._path_names_cache)
            else:
                self._path_names = set()
        else:
            self._entries = apps.load_entries()
            if self.options.show_actions:
                self._entries = apps.expand_desktop_actions(self._entries)
            if self.options.list_executables:
                path_entries = apps.load_path_executables()
                self._entries.extend(path_entries)
                self._path_names = {entry.name for entry in path_entries}
            else:
                self._path_names = set()
        self._initial_select_pending = True
        self._auto_select_scheduled = False
        self._entries_loaded = True
        self._refresh_results()

    def _on_key_pressed(self, _controller, keyval, _keycode, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if keyval == Gdk.KEY_Escape:
            self._cancel()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.options.mode == "dmenu" and shift:
                self._execute_dmenu_input()
            else:
                self._launch_selected()
            return True
        if keyval == Gdk.KEY_Down or (ctrl and keyval in (Gdk.KEY_n, Gdk.KEY_j)):
            self._move_selection(1)
            return True
        if keyval == Gdk.KEY_Up or (ctrl and keyval in (Gdk.KEY_p, Gdk.KEY_k)):
            self._move_selection(-1)
            return True
        if keyval == Gdk.KEY_Page_Down:
            step = max(1, getattr(self, "_visible_lines", 1) - 1)
            self._move_selection(step)
            return True
        if keyval == Gdk.KEY_Page_Up:
            step = max(1, getattr(self, "_visible_lines", 1) - 1)
            self._move_selection(-step)
            return True
        return False

    def _resolve_initial_index(self) -> int:
        if not self.results:
            return 0
        if self.options.select_index is not None:
            if self.options.mode == "dmenu":
                for index, item in enumerate(self.results):
                    if getattr(item, "index", None) == self.options.select_index:
                        return index
                return 0
            if 0 <= self.options.select_index < len(self.results):
                return self.options.select_index
            return 0
        if self.options.select is not None:
            from . import dmenu

            needle = self.options.select.strip().lower()
            if needle:
                for index, item in enumerate(self.results):
                    if isinstance(item, dmenu.DmenuEntry):
                        haystacks = (
                            item.display,
                            item.raw,
                            item.match_text,
                        )
                    else:
                        haystacks = (
                            item.name,
                            item.comment,
                            item.generic,
                            item.desktop_id,
                        )
                    if any(needle in text.lower() for text in haystacks):
                        return index
        return 0

    def _refresh_results(self) -> None:
        if (
            self.listbox is None
            or self.entry is None
            or self._loading
            or not self._entries_loaded
        ):
            return
        from . import apps, dmenu

        raw_text = self.entry.get_text()
        query = raw_text.strip()
        if self.options.mode == "dmenu":
            initial_count = len(self.dmenu_entries)
            self.results = dmenu.rank_entries(self.dmenu_entries, query)[:200]
        else:
            entries = getattr(self, "_entries", [])
            if not query:
                # Settings pages are search-only: keep them out of the initial
                # all-applications list, like a desktop search provider.
                entries = [
                    entry for entry in entries if not entry.search_only
                ]
            initial_count = len(entries)
            ranked = apps.rank_entries(
                entries,
                query,
                self.history,
                now=time.time(),
                fields=self.options.match_fields,
            )
            self.results = list(ranked[:200])
            # A single typed token already matches the indexed PATH entry;
            # only run `command arg...` or explicit paths through the runner.
            shares_runner = (
                " " in raw_text
                or "\t" in raw_text
                or "/" in query
                or query.startswith("~")
            )
            if self.options.list_executables and query and shares_runner:
                run_entry = apps.run_command_entry(raw_text)
                if run_entry is not None:
                    in_path = (
                        len(run_entry.command) == 1
                        and run_entry.exec in self._path_names
                    )
                    if not in_path:
                        self.results = [run_entry, *self.results][:200]
        self._result_generation += 1
        self._load_more_scheduled = False
        self._row_build_guard = True
        try:
            for row in list(self.rows):
                self.listbox.remove(row)
            self.rows = []
        finally:
            self._row_build_guard = False
        if self._configured_lines > 0:
            initial_batch = max(
                1, min(RESULT_BATCH_SIZE, self._configured_lines + 2)
            )
        else:
            initial_batch = 1
        self._append_result_rows(initial_batch)
        has_results = bool(self.results)
        list_enabled = self._configured_lines > 0
        if self.scroller is not None:
            self.scroller.set_min_content_height(-1)
            self.scroller.set_visible(has_results and list_enabled)
        if self.empty_label is not None:
            self.empty_label.set_visible((not has_results) and list_enabled)
            if not has_results:
                if self.options.mode == "dmenu":
                    if query and self.options.only_match:
                        message = "No matching entries"
                    elif query:
                        message = "Press Enter to use typed text"
                    else:
                        message = "No entries"
                else:
                    message = (
                        "No matching applications"
                        if query
                        else "No applications found"
                    )
                self.empty_label.set_label(message)
        if has_results:
            if self._initial_select_pending:
                index = self._resolve_initial_index()
                self._initial_select_pending = False
            else:
                index = 0
            self._select_index(index, scroll=False)
        else:
            self._initial_select_pending = False
            self.selected_index = 0
        if (
            self.options.auto_select
            and len(self.results) == 1
            and initial_count > 1
            and not self._auto_select_scheduled
        ):
            self._auto_select_scheduled = True
            GLib.idle_add(self._auto_select_if_ready)
        GLib.idle_add(self._fit_list_height)

    def _auto_select_if_ready(self) -> bool:
        if (
            self.window is not None
            and len(self.results) == 1
            and self.entry is not None
        ):
            self._launch_index(0)
        else:
            self._auto_select_scheduled = False
        return False

    def _append_result_rows(self, limit: int) -> None:
        if self.listbox is None:
            return
        target = min(len(self.results), max(0, int(limit)))
        if target <= len(self.rows):
            return
        self._row_build_guard = True
        try:
            for index in range(len(self.rows), target):
                row = self._build_row(self.results[index], index)
                self.rows.append(row)
                self.listbox.append(row)
        finally:
            self._row_build_guard = False

    def _append_more_results(self, generation: int) -> bool:
        if generation != self._result_generation:
            return False
        self._load_more_scheduled = False
        if len(self.rows) >= len(self.results):
            return False
        self._append_result_rows(len(self.rows) + RESULT_BATCH_SIZE)
        if self.scroller is not None and len(self.rows) < len(self.results):
            adjustment = self.scroller.get_vadjustment()
            threshold = max(
                ROW_HEIGHT,
                float(adjustment.get_page_size()) * 0.5,
            )
            if (
                adjustment.get_value() + adjustment.get_page_size()
                >= adjustment.get_upper() - threshold
            ):
                self._schedule_more_results()
        return False

    def _schedule_more_results(self) -> None:
        if (
            self._row_build_guard
            or self._load_more_scheduled
            or len(self.rows) >= len(self.results)
        ):
            return
        self._load_more_scheduled = True
        GLib.idle_add(self._append_more_results, self._result_generation)

    def _on_scroll_changed(self, adjustment) -> None:
        if self._row_build_guard or len(self.rows) >= len(self.results):
            return
        upper = float(adjustment.get_upper())
        page = float(adjustment.get_page_size())
        value = float(adjustment.get_value())
        if upper <= page:
            return
        threshold = max(ROW_HEIGHT, page * 0.5)
        if value + page >= upper - threshold:
            self._schedule_more_results()

    def _build_row(self, item, index: int) -> Gtk.ListBoxRow:
        from . import dmenu

        row = Gtk.ListBoxRow()
        row.add_css_class("peel-launcher-row")
        row.set_activatable(True)
        content = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=12
        )
        if isinstance(item, dmenu.DmenuEntry):
            title = item.display or " "
            subtitle = ""
            icon_name = item.icon
        else:
            title = item.name
            subtitle = item.comment or item.generic
            icon_name = item.icon or "application-x-executable"
        icon_position = self._icon_position()
        icon_widget = None
        if (
            not self.options.no_icons
            and icon_position != "hidden"
            and icon_name
        ):
            resolved = self._resolve_icon(icon_name)
            if resolved is not None:
                icon_widget = Gtk.Image()
                icon_widget.set_pixel_size(self._icon_size())
                icon_widget.add_css_class("peel-launcher-icon")
                icon_widget.set_from_file(resolved)
                if icon_position == "left":
                    content.append(icon_widget)
        labels = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=1,
            valign=Gtk.Align.CENTER,
        )
        labels.set_hexpand(True)
        name = Gtk.Label(label=title)
        name.add_css_class("peel-launcher-name")
        name.set_xalign(0.0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        labels.append(name)
        if subtitle:
            comment = Gtk.Label(label=subtitle)
            comment.add_css_class("peel-launcher-comment")
            comment.set_xalign(0.0)
            comment.set_ellipsize(Pango.EllipsizeMode.END)
            labels.append(comment)
        content.append(labels)
        if icon_widget is not None and icon_position == "right":
            content.append(icon_widget)
        row.set_child(content)
        motion = Gtk.EventControllerMotion()
        motion.connect(
            "motion",
            lambda _controller, x, y, i=index: self._on_row_motion(i, x, y),
        )
        row.add_controller(motion)
        return row

    def _resolve_icon(self, icon_name: str) -> str | None:
        if icon_name in self._icon_cache:
            return self._icon_cache[icon_name]
        if self._icon_resolver is None:
            from .icons import IconResolver

            self._icon_resolver = IconResolver(
                theme=str(self.config.get("icon_theme") or ""),
                size=self._icon_size(),
            )
        resolved: str | None = None
        for raw in str(icon_name).split(","):
            candidate = raw.strip()
            if not candidate:
                continue
            path = Path(candidate).expanduser()
            try:
                if path.is_file():
                    resolved = str(path)
                    break
            except OSError:
                pass
            if candidate.startswith(("/", "~")):
                continue
            resolved = self._icon_resolver.resolve(candidate)
            if resolved is not None:
                break
        self._icon_cache[icon_name] = resolved
        return resolved

    def _on_row_activated(self, _listbox, row) -> None:
        if self._row_build_guard:
            return
        try:
            index = self.rows.index(row)
        except ValueError:
            return
        self._launch_index(index)

    def _select_index(self, index: int, *, scroll: bool = True) -> None:
        if not self.results or self.listbox is None:
            return
        index = max(0, min(index, len(self.results) - 1))
        if index >= len(self.rows):
            self._append_result_rows(index + 1)
        if index >= len(self.rows):
            return
        self.selected_index = index
        row = self.rows[index]
        if self.listbox.get_selected_row() is not row:
            self._row_build_guard = True
            try:
                self.listbox.select_row(row)
            finally:
                self._row_build_guard = False
        if scroll:
            GLib.idle_add(self._scroll_to_selected)

    def _scroll_to_selected(self) -> bool:
        if (
            not self.rows
            or self.scroller is None
            or self.listbox is None
            or self.selected_index >= len(self.rows)
        ):
            return False
        row = self.rows[self.selected_index]
        ok, bounds = row.compute_bounds(self.listbox)
        if not ok:
            return False
        adjustment = self.scroller.get_vadjustment()
        top = float(bounds.origin.y)
        bottom = top + float(bounds.size.height)
        value = float(adjustment.get_value())
        page = float(adjustment.get_page_size())
        if top < value:
            adjustment.set_value(top)
        elif bottom > value + page:
            adjustment.set_value(max(0.0, bottom - page))
        return False

    def _move_selection(self, delta: int) -> None:
        if not self.rows:
            return
        self._select_index(self.selected_index + delta)

    def _launch_selected(self) -> None:
        if (
            self.rows
            and 0 <= self.selected_index < len(self.results)
        ):
            self._launch_index(self.selected_index)
            return
        if self.options.mode != "dmenu" or self.options.only_match:
            return
        if self.entry is None:
            return
        raw_text = self.entry.get_text()
        if not raw_text:
            return
        from . import dmenu

        self._finish_dmenu(
            dmenu.accepted_output(None, raw_text, self.options)
        )

    def _launch_index(self, index: int) -> None:
        if not (0 <= index < len(self.results)):
            return
        from . import dmenu, frecency

        item = self.results[index]
        if isinstance(item, dmenu.DmenuEntry):
            value = dmenu.accepted_output(item, "", self.options)
            self._finish_dmenu(value)
            return
        entry = item
        if self.history_path is not None and not entry.desktop_id.startswith(
            "run:"
        ):
            try:
                self.history = frecency.record_launch(
                    self.history_path, entry.desktop_id
                )
            except OSError:
                pass
        # Keep the held application alive just long enough for the timeout to
        # launch the chosen entry, then release it so the process exits (the
        # warm service keeps its hold and launches while hidden).
        launch_prefix = self.options.launch_prefix
        terminal = self.options.terminal
        self.hide_launcher(quit=False)
        GLib.timeout_add(50, self._do_launch, entry, launch_prefix, terminal)

    def _execute_dmenu_input(self) -> None:
        """Fuzzel's Shift+Enter execute-input: return the typed prompt text."""
        if self.entry is None:
            return
        from . import dmenu

        self._finish_dmenu(
            dmenu.accepted_output(None, self.entry.get_text(), self.options)
        )

    def _finish_dmenu(self, value: str) -> None:
        self.result_text = value
        self.result_code = 0
        self.hide_launcher(quit=True)

    def _do_launch(
        self,
        entry: "apps.AppEntry",
        launch_prefix: tuple[str, ...] | None = None,
        terminal: tuple[str, ...] | None = None,
    ) -> bool:
        from . import apps

        try:
            launched = apps.launch_entry(
                entry,
                action_id=entry.action_id,
                prefix=(
                    self.options.launch_prefix
                    if launch_prefix is None
                    else launch_prefix
                ),
                terminal=(
                    self.options.terminal if terminal is None else terminal
                ),
            )
            if not launched:
                print(
                    f"peel-launcher: could not launch {entry.desktop_id}",
                    file=sys.stderr,
                )
        except Exception as exc:  # noqa: BLE001 - leave a diagnostic in logs
            print(
                f"peel-launcher: could not launch {entry.desktop_id}: {exc}",
                file=sys.stderr,
            )
        if not self.service_mode and self._held:
            self._held = False
            self.release()
        return False

    def _complete_service_hide(self) -> None:
        if self._active_response is None:
            return
        if self.options.mode == "dmenu":
            if self.result_text is None:
                self._complete_active(self.result_code or 1)
            else:
                self._complete_active(
                    0, stdout=self.result_text + "\n"
                )
        else:
            self._complete_active(0)

    def _cancel(self) -> None:
        self.result_text = None
        self.result_code = 2 if self.options.mode == "dmenu" else 0
        self.hide_launcher()

    def hide_launcher(self, *, quit: bool = True) -> None:
        if self.service_mode:
            self._hide_service_window()
            if self._load_source_id is not None:
                GLib.source_remove(self._load_source_id)
                self._load_source_id = None
            self._complete_service_hide()
            self.result_text = None
            return
        window = self.window
        self.window = None
        self.panel = None
        self.search_row = None
        self.separator = None
        self.prompt_label = None
        self.entry = None
        self.footer_label = None
        self.listbox = None
        self.scroller = None
        self.empty_label = None
        self.rows = []
        self.results = []
        self._auto_select_scheduled = False
        self._entries_loaded = False
        if self._load_source_id is not None:
            GLib.source_remove(self._load_source_id)
            self._load_source_id = None
        if window is not None:
            try:
                window.hide()
                window.destroy()
            except Exception:  # noqa: BLE001 - window may already be gone
                pass
        if quit and self._held:
            self._held = False
            self.release()

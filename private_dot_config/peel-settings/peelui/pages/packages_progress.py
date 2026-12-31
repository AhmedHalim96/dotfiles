"""Packages page progress dialog lifecycle and log rendering."""

from __future__ import annotations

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

class PackagesProgressMixin:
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

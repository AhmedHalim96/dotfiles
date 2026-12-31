"""Hardware page: read-only hardware health checks and periodic reports."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from peelgen import hardware  # noqa: E402

_STATUS_ICONS = {
    "ok": "emblem-ok-symbolic",
    "warn": "dialog-warning-symbolic",
    "error": "dialog-error-symbolic",
    "unknown": "help-about-symbolic",
}
_STATUS_CSS = {
    "ok": "success",
    "warn": "warning",
    "error": "error",
    "unknown": "dim-label",
}
_OVERALL_TITLES = {
    "ok": "Hardware healthy",
    "warn": "Hardware warnings",
    "error": "Hardware issues found",
    "unknown": "Limited visibility",
}


class HardwarePageMixin:
    def build_hardware_page(self):
        self._hardware_check_seq = 0
        self._hardware_checking = False
        self._hardware_report_seq = 0
        self._hardware_report_rendering = False
        self._hardware_config_busy = False
        self._hardware_report_busy = False
        self._hardware_results: list[hardware.HardwareCheck] = []
        self._hardware_timestamp = ""
        self._hardware_latest_text_path = ""
        self.hardware_smart_auth_button = None
        self.hardware_groups_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=18
        )
        page = self.make_page(
            [
                self.build_hardware_banner_group(),
                self.hardware_groups_box,
                self.build_hardware_report_group(),
            ]
        )
        GLib.idle_add(self._start_initial_hardware)
        return page

    def build_hardware_banner_group(self):
        group = Adw.PreferencesGroup()
        self.hardware_summary_row = Adw.ActionRow(
            title="Hardware health",
            subtitle="Not checked yet",
        )
        self.hardware_status_icon = Gtk.Image.new_from_icon_name(
            "utilities-system-monitor-symbolic"
        )
        self.hardware_status_icon.set_valign(Gtk.Align.CENTER)
        self.hardware_status_icon.add_css_class("dim-label")
        self.hardware_summary_row.add_prefix(self.hardware_status_icon)

        self.hardware_recheck_button = Gtk.Button(label="Recheck")
        self.hardware_recheck_button.set_valign(Gtk.Align.CENTER)
        self.hardware_recheck_button.connect(
            "clicked", lambda *_: self.refresh_hardware_checks()
        )
        self.hardware_summary_row.add_suffix(self.hardware_recheck_button)
        group.add(self.hardware_summary_row)
        return group

    def build_hardware_report_group(self):
        group = Adw.PreferencesGroup(
            title="Periodic health reports",
            description=(
                "Save hardware health reports with a Peel user timer and "
                "optionally notify when warnings or errors are found. "
                "Preferences are stored in ~/.config/peel/hardware.json."
            ),
        )
        self.hardware_report_switch = Adw.SwitchRow(
            title="Periodic health check reports",
            subtitle="Run the hardware checks on a timer and save a report",
        )
        self.hardware_report_switch.set_sensitive(False)
        self.hardware_report_switch.connect(
            "notify::active", self._on_hardware_report_toggled
        )
        group.add(self.hardware_report_switch)

        self.hardware_report_interval_row = Adw.ActionRow(
            title="Report interval",
            subtitle="How often to run and save a hardware health report",
        )
        interval_choices = [
            hardware.report_interval_label(hours)
            for hours in hardware.REPORT_INTERVALS
        ]
        self.hardware_report_interval_dropdown = (
            Gtk.DropDown.new_from_strings(interval_choices)
        )
        self.hardware_report_interval_dropdown.set_valign(Gtk.Align.CENTER)
        self.hardware_report_interval_dropdown.set_sensitive(False)
        self.hardware_report_interval_dropdown.connect(
            "notify::selected", self._on_hardware_report_interval_changed
        )
        self.hardware_report_interval_row.add_suffix(
            self.hardware_report_interval_dropdown
        )
        group.add(self.hardware_report_interval_row)

        self.hardware_notify_switch = Adw.SwitchRow(
            title="Notify when issues are found",
            subtitle="Send a desktop notification for warnings or errors",
        )
        self.hardware_notify_switch.set_sensitive(False)
        self.hardware_notify_switch.connect(
            "notify::active", self._on_hardware_notify_toggled
        )
        group.add(self.hardware_notify_switch)

        self.hardware_report_status_row = Adw.ActionRow(
            title="Report timer",
            subtitle="Checking…",
        )
        self.hardware_report_run_button = Gtk.Button(label="Run report now")
        self.hardware_report_run_button.set_valign(Gtk.Align.CENTER)
        self.hardware_report_run_button.set_tooltip_text(
            "Run the hardware checks now and save a report"
        )
        self.hardware_report_run_button.set_sensitive(False)
        self.hardware_report_run_button.connect(
            "clicked", self._on_hardware_run_report_clicked
        )
        self.hardware_report_status_row.add_suffix(
            self.hardware_report_run_button
        )
        group.add(self.hardware_report_status_row)

        self.hardware_latest_row = Adw.ActionRow(
            title="Latest report",
            subtitle="No report saved yet",
        )
        self.hardware_latest_view_button = Gtk.Button(label="View")
        self.hardware_latest_view_button.set_valign(Gtk.Align.CENTER)
        self.hardware_latest_view_button.set_sensitive(False)
        self.hardware_latest_view_button.set_tooltip_text(
            "Show the latest saved hardware health report"
        )
        self.hardware_latest_view_button.connect(
            "clicked", self._on_hardware_view_report_clicked
        )
        self.hardware_latest_row.add_suffix(
            self.hardware_latest_view_button
        )
        self.hardware_latest_copy_button = Gtk.Button(label="Copy path")
        self.hardware_latest_copy_button.set_valign(Gtk.Align.CENTER)
        self.hardware_latest_copy_button.set_sensitive(False)
        self.hardware_latest_copy_button.connect(
            "clicked", self._on_hardware_copy_report_path
        )
        self.hardware_latest_row.add_suffix(
            self.hardware_latest_copy_button
        )
        group.add(self.hardware_latest_row)
        return group

    # ---- Initial load and workers --------------------------------------

    def _start_initial_hardware(self):
        self.refresh_hardware_checks()
        self.refresh_hardware_report_status()
        return False

    def refresh_hardware_checks(self, *, authenticate: bool = False):
        if not hasattr(self, "hardware_summary_row"):
            return
        self._hardware_check_seq += 1
        sequence = self._hardware_check_seq
        self._hardware_checking = True
        self.hardware_recheck_button.set_sensitive(False)
        self.hardware_recheck_button.set_label("Checking…")
        if self.hardware_smart_auth_button is not None:
            self.hardware_smart_auth_button.set_sensitive(False)
            self.hardware_smart_auth_button.set_label("Checking…")
        self.hardware_summary_row.set_title("Checking hardware…")
        self.hardware_summary_row.set_subtitle(
            "Waiting for administrator authentication…"
            if authenticate
            else "Reading sensors, storage, battery, fans and memory"
        )
        self._set_hardware_icon("unknown", "view-refresh-symbolic")
        threading.Thread(
            target=self._hardware_checks_worker,
            args=(sequence, authenticate),
            daemon=True,
        ).start()

    def _hardware_auth_output(self, sequence: int, line: str):
        if (
            sequence == self._hardware_check_seq
            and self._hardware_checking
            and hasattr(self, "hardware_summary_row")
        ):
            self.hardware_summary_row.set_subtitle(line)
        return False

    def _prepare_hardware_runner(self, sequence: int | None = None, on_output=None):
        """Prompt for sudo through the shared askpass flow when smartctl exists."""
        from peel import hardware_report

        def report_line(line: str):
            if on_output is not None:
                on_output(line)
            elif sequence is not None:
                GLib.idle_add(self._hardware_auth_output, sequence, line)

        return hardware_report.interactive_sudo_runner(
            on_output=report_line
        )

    def _on_hardware_smart_auth_clicked(self, _button):
        if self._hardware_checking:
            return
        self.refresh_hardware_checks(authenticate=True)

    def _hardware_checks_worker(self, sequence: int, authenticate: bool = False):
        results: list[hardware.HardwareCheck] = []
        error = ""
        auth_error = ""
        try:
            if authenticate:
                runner, auth_error = self._prepare_hardware_runner(sequence)
            else:
                # Startup and normal rechecks never prompt; only reuse an
                # existing sudo timestamp when it is already valid.
                runner = hardware.cached_sudo_runner()
            results = hardware.run_checks(runner=runner)
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(
            self._hardware_checks_done,
            sequence,
            results,
            error,
            auth_error,
        )

    def _hardware_checks_done(
        self,
        sequence: int,
        results,
        error: str,
        auth_error: str = "",
    ):
        if sequence != self._hardware_check_seq:
            return False
        self._hardware_checking = False
        self.hardware_recheck_button.set_sensitive(True)
        self.hardware_recheck_button.set_label("Recheck")
        if auth_error:
            self.toast(auth_error)
        if error:
            self._hardware_results = []
            self.hardware_summary_row.set_title("Hardware checks failed")
            self.hardware_summary_row.set_subtitle(error)
            self._set_hardware_icon("error")
            self._clear_hardware_groups()
            group = Adw.PreferencesGroup(title="Hardware checks")
            group.add(
                Adw.ActionRow(
                    title="Could not run hardware checks", subtitle=error
                )
            )
            self.hardware_groups_box.append(group)
            return False
        self._hardware_results = list(results)
        self._hardware_timestamp = time.strftime("%H:%M:%S")
        self._render_hardware_results(self._hardware_results)
        return False

    # ---- Hardware results rendering ------------------------------------

    def _clear_hardware_groups(self):
        self.hardware_smart_auth_button = None
        child = self.hardware_groups_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self.hardware_groups_box.remove(child)
            child = next_child

    def _set_hardware_icon(
        self, status: str, icon_name: str | None = None
    ):
        for css in set(_STATUS_CSS.values()):
            self.hardware_status_icon.remove_css_class(css)
        icon = icon_name or _STATUS_ICONS.get(
            status, "dialog-information-symbolic"
        )
        self.hardware_status_icon.set_from_icon_name(icon)
        self.hardware_status_icon.add_css_class(
            _STATUS_CSS.get(status, "dim-label")
        )

    def _render_hardware_results(
        self, results: list[hardware.HardwareCheck]
    ):
        summary = hardware.summarize(results)
        overall = hardware.overall_status(results)
        self.hardware_summary_row.set_title(
            _OVERALL_TITLES.get(overall, "Hardware health")
        )
        subtitle = (
            f"{summary['error']} issue"
            f"{'s' if summary['error'] != 1 else ''}, "
            f"{summary['warn']} warning"
            f"{'s' if summary['warn'] != 1 else ''}, "
            f"{summary['ok']} ok"
        )
        if summary.get("unknown"):
            subtitle += f", {summary['unknown']} unknown"
        if self._hardware_timestamp:
            subtitle += f" · checked {self._hardware_timestamp}"
        self.hardware_summary_row.set_subtitle(subtitle)
        self._set_hardware_icon(overall)

        self._clear_hardware_groups()
        group = Adw.PreferencesGroup(title="Hardware checks")
        for check in results:
            group.add(self._build_hardware_check_row(check))
        self.hardware_groups_box.append(group)

    def _build_hardware_check_row(self, check: hardware.HardwareCheck):
        row = Adw.ExpanderRow(title=check.title, subtitle=check.summary)
        icon = Gtk.Image.new_from_icon_name(
            _STATUS_ICONS.get(check.status, "dialog-information-symbolic")
        )
        icon.set_valign(Gtk.Align.CENTER)
        icon.add_css_class(_STATUS_CSS.get(check.status, "dim-label"))
        row.add_prefix(icon)
        if check.id == "hardware.storage":
            auth_button = Gtk.Button(label="Authenticate")
            auth_button.set_valign(Gtk.Align.CENTER)
            auth_button.set_tooltip_text(
                "Prompt for administrator access and recheck SMART health"
            )
            auth_button.set_sensitive(not self._hardware_checking)
            auth_button.connect(
                "clicked", self._on_hardware_smart_auth_clicked
            )
            row.add_suffix(auth_button)
            self.hardware_smart_auth_button = auth_button
        if check.command and check.id != "hardware.storage":
            button = Gtk.Button(label="Copy command")
            button.set_valign(Gtk.Align.CENTER)
            button.connect(
                "clicked",
                lambda *_args, command=check.command: (
                    self._copy_hardware_command(command)
                ),
            )
            row.add_suffix(button)
        if check.detail:
            label = Gtk.Label(label=check.detail, xalign=0)
            label.set_wrap(True)
            label.set_selectable(True)
            label.set_natural_wrap_mode(Gtk.NaturalWrapMode.WORD)
            detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            detail_box.set_margin_top(8)
            detail_box.set_margin_bottom(10)
            detail_box.set_margin_start(12)
            detail_box.set_margin_end(12)
            detail_box.append(label)
            row.add_row(detail_box)
        return row

    def _copy_hardware_command(self, command: str):
        display = Gdk.Display.get_default()
        if display is None:
            self.toast("Clipboard is unavailable")
            return
        try:
            display.get_clipboard().set(command)
        except Exception:  # noqa: BLE001 - clipboard is best effort
            self.toast("Could not copy the command")
            return
        self.toast("Command copied")

    # ---- Periodic report status and configuration ----------------------

    def refresh_hardware_report_status(self):
        if not hasattr(self, "hardware_report_switch"):
            return
        self._hardware_report_seq += 1
        sequence = self._hardware_report_seq
        threading.Thread(
            target=self._hardware_report_status_worker,
            args=(sequence,),
            daemon=True,
        ).start()

    def _hardware_report_status_worker(self, sequence: int):
        prefs = hardware.DEFAULT_REPORT_PREFS
        status: hardware.ReportStatus | None = None
        latest: dict | None = None
        error = ""
        try:
            prefs = hardware.read_report_prefs()
            status = hardware.collect_report_status()
            latest = hardware.read_latest_report()
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(
            self._hardware_report_status_done,
            sequence,
            prefs,
            status,
            latest,
            error,
        )

    def _hardware_report_status_done(
        self,
        sequence: int,
        prefs: dict,
        status,
        latest: dict | None,
        error: str,
    ):
        if sequence != self._hardware_report_seq:
            return False
        if error or status is None:
            self.hardware_report_status_row.set_subtitle(
                error or "Could not inspect the report timer"
            )
            self._update_hardware_report_sensitivity()
            return False
        self._render_hardware_report_status(prefs, status, latest)
        return False

    def _render_hardware_report_status(
        self,
        prefs: dict,
        status: hardware.ReportStatus,
        latest: dict | None,
    ):
        self._hardware_report_rendering = True
        try:
            self.hardware_report_switch.set_active(status.enabled)
            intervals = list(hardware.REPORT_INTERVALS)
            try:
                interval = intervals.index(status.interval_hours)
            except ValueError:
                interval = intervals.index(hardware.DEFAULT_REPORT_INTERVAL)
            self.hardware_report_interval_dropdown.set_selected(interval)
            self.hardware_notify_switch.set_active(
                bool(status.notify_on_issues)
            )
        finally:
            self._hardware_report_rendering = False

        if status.error:
            subtitle = status.error
        elif not status.enabled:
            subtitle = (
                "Disabled · manual reports still save to "
                "~/.local/state/peel/hardware-reports"
            )
        else:
            parts = [
                "timer "
                + ("active" if status.timer_active else "inactive")
                + "/"
                + ("enabled" if status.timer_enabled else "not enabled")
            ]
            if status.next_run:
                parts.append(f"next {status.next_run}")
            if status.last_run:
                parts.append(f"last {status.last_run}")
            subtitle = " · ".join(parts)
        # Use the preferences captured before systemctl ran so a successful
        # change is reflected immediately while the timer state catches up.
        self.hardware_report_status_row.set_subtitle(subtitle)
        self.hardware_report_status_row.set_tooltip_text(subtitle)

        if isinstance(latest, dict):
            overall = str(latest.get("overall") or "unknown")
            summary = latest.get("summary")
            if not isinstance(summary, dict):
                summary = {}
            generated = str(latest.get("generated_at_text") or "")
            bits = [
                hardware.STATUS_LABELS.get(overall, overall),
                f"{summary.get('ok', 0)} ok, "
                f"{summary.get('warn', 0)} warn, "
                f"{summary.get('error', 0)} error, "
                f"{summary.get('unknown', 0)} unknown",
            ]
            if generated:
                bits.insert(0, generated)
            self.hardware_latest_row.set_subtitle(" · ".join(bits))
            _latest_json, latest_text = hardware.latest_report_paths()
            self._hardware_latest_text_path = str(latest_text)
            self.hardware_latest_row.set_tooltip_text(
                str(latest_text)
            )
        else:
            self._hardware_latest_text_path = ""
            self.hardware_latest_row.set_subtitle("No report saved yet")
            self.hardware_latest_row.set_tooltip_text("")
        self._update_hardware_report_sensitivity()

    def _update_hardware_report_sensitivity(self):
        if not hasattr(self, "hardware_report_switch"):
            return
        config_sensitive = not self._hardware_config_busy
        self.hardware_report_switch.set_sensitive(config_sensitive)
        self.hardware_report_interval_dropdown.set_sensitive(
            config_sensitive
        )
        self.hardware_notify_switch.set_sensitive(config_sensitive)
        self.hardware_report_run_button.set_sensitive(
            not self._hardware_report_busy and not self._hardware_config_busy
        )
        has_latest = bool(self._hardware_latest_text_path)
        self.hardware_latest_view_button.set_sensitive(has_latest)
        self.hardware_latest_copy_button.set_sensitive(has_latest)

    def _hardware_report_requested_values(self) -> tuple[bool, int, bool]:
        enabled = self.hardware_report_switch.get_active()
        selected = self.hardware_report_interval_dropdown.get_selected()
        intervals = list(hardware.REPORT_INTERVALS)
        if not (0 <= selected < len(intervals)):
            selected = intervals.index(hardware.DEFAULT_REPORT_INTERVAL)
        interval = intervals[selected]
        notify = self.hardware_notify_switch.get_active()
        return enabled, interval, notify

    def _on_hardware_report_toggled(self, _row, _param):
        if self._hardware_report_rendering or self._hardware_config_busy:
            return
        enabled, interval, notify = self._hardware_report_requested_values()
        self._configure_hardware_report(enabled, interval, notify)

    def _on_hardware_report_interval_changed(self, _dropdown, _param):
        if self._hardware_report_rendering or self._hardware_config_busy:
            return
        enabled, interval, notify = self._hardware_report_requested_values()
        self._configure_hardware_report(enabled, interval, notify)

    def _on_hardware_notify_toggled(self, _row, _param):
        if self._hardware_report_rendering or self._hardware_config_busy:
            return
        enabled, interval, notify = self._hardware_report_requested_values()
        self._configure_hardware_report(enabled, interval, notify)

    def _configure_hardware_report(
        self, enabled: bool, interval: int, notify: bool
    ):
        if self._hardware_config_busy:
            return
        self._hardware_config_busy = True
        self._update_hardware_report_sensitivity()
        self.hardware_report_status_row.set_subtitle("Updating report timer…")
        threading.Thread(
            target=self._configure_hardware_report_worker,
            args=(enabled, interval, notify),
            daemon=True,
        ).start()

    def _configure_hardware_report_worker(
        self, enabled: bool, interval: int, notify: bool
    ):
        result: hardware.ReportActionResult | None = None
        error = ""
        try:
            result = hardware.configure_report(
                None,
                enabled=enabled,
                interval_hours=interval,
                notify_on_issues=notify,
            )
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(
            self._configure_hardware_report_done,
            result,
            error,
        )

    def _configure_hardware_report_done(self, result, error: str):
        self._hardware_config_busy = False
        if error:
            self.toast(f"Hardware report setup failed: {error}")
        elif result is None:
            self.toast("Hardware report setup failed")
        elif result.ok:
            self.toast(result.message)
        else:
            self.toast(f"Hardware report setup failed: {result.message}")
        self.refresh_hardware_report_status()
        return False

    def _on_hardware_copy_report_path(self, _button):
        if not self._hardware_latest_text_path:
            self.toast("No report saved yet")
            return
        display = Gdk.Display.get_default()
        if display is None:
            self.toast("Clipboard is unavailable")
            return
        try:
            display.get_clipboard().set(self._hardware_latest_text_path)
        except Exception:  # noqa: BLE001 - clipboard is best effort
            self.toast("Could not copy the report path")
            return
        self.toast("Report path copied")

    def _on_hardware_view_report_clicked(self, _button):
        if not self._hardware_latest_text_path:
            self.toast("No report saved yet")
            return
        path = Path(self._hardware_latest_text_path)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self.toast(f"Could not read the report: {exc}")
            return
        dialog = Adw.Dialog()
        dialog.set_title("Hardware health report")
        dialog.set_content_width(640)
        dialog.set_content_height(560)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        close = Gtk.Button(label="Close")
        close.set_valign(Gtk.Align.CENTER)
        close.connect("clicked", lambda *_: dialog.close())
        header.pack_end(close)
        toolbar.add_top_bar(header)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC
        )
        scroller.set_vexpand(True)
        text_view = Gtk.TextView()
        text_view.set_editable(False)
        text_view.set_cursor_visible(False)
        text_view.set_monospace(True)
        text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text_view.set_left_margin(14)
        text_view.set_right_margin(14)
        text_view.set_top_margin(14)
        text_view.set_bottom_margin(14)
        text_view.get_buffer().set_text(text)
        scroller.set_child(text_view)
        toolbar.set_content(scroller)
        dialog.set_child(toolbar)
        dialog.present(self)
        self.toast(f"Report: {path}")

    # ---- Manual report action ------------------------------------------

    def _on_hardware_run_report_clicked(self, _button):
        if self._hardware_report_busy or self._hardware_config_busy:
            return
        self._hardware_report_busy = True
        self._update_hardware_report_sensitivity()
        self.hardware_report_run_button.set_label("Running…")
        self.hardware_report_status_row.set_subtitle(
            "Running hardware checks and saving report…"
        )
        threading.Thread(
            target=self._hardware_run_report_worker,
            daemon=True,
        ).start()

    def _hardware_run_report_worker(self):
        ok = False
        message = ""
        try:
            from peel import hardware_report

            # Reports run non-interactively; only reuse an already cached
            # sudo timestamp and never prompt for a password.
            runner = hardware.cached_sudo_runner()
            checks = hardware.run_checks(runner=runner)
            saved = hardware_report.record_report(checks)
            summary = hardware.summarize(checks)
            overall = hardware.overall_status(checks)
            ok = True
            message = (
                "Hardware report saved · "
                f"{hardware.STATUS_LABELS.get(overall, overall)}: "
                f"{summary['ok']} ok, {summary['warn']} warn, "
                f"{summary['error']} error, {summary['unknown']} unknown "
                f"· {saved.text_path.name}"
            )
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            message = str(exc)
        GLib.idle_add(self._hardware_run_report_done, ok, message)

    def _hardware_run_report_done(self, ok: bool, message: str):
        self._hardware_report_busy = False
        self.hardware_report_run_button.set_label("Run report now")
        self._update_hardware_report_sensitivity()
        if ok:
            self.toast(message or "Hardware report saved")
        else:
            self.toast(f"Hardware report failed: {message}")
        self.refresh_hardware_checks()
        self.refresh_hardware_report_status()
        return False

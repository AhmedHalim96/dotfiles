"""Packages page status refresh and result rendering."""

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

class PackagesStatusMixin:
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
            "Inspecting pacman cache, orphans, pinned versions, repo and AUR "
            "updates and update automation"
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
            self.packages_aur_updates_row.set_subtitle("Checking…")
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
                self.packages_aur_updates_row.set_subtitle(
                    "Could not check AUR updates"
                )
                self.packages_aur_updates_label.set_text("")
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
        self._schedule_aur_search()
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
            if status.aur_helper:
                if status.aur_updates_error:
                    parts.append("AUR updates unknown")
                elif status.aur_updates:
                    count = len(status.aur_updates)
                    parts.append(
                        f"{count} AUR update{'s' if count != 1 else ''}"
                    )
                else:
                    parts.append("AUR up to date")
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
        self._render_aur_updates(status)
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

    def _render_aur_updates(self, status: packages_mod.PackageStatus):
        if not hasattr(self, "packages_aur_updates_row"):
            return
        if not status.aur_helper:
            subtitle = "No AUR helper found (install yay or paru)"
            self.packages_aur_updates_row.set_subtitle(subtitle)
            self.packages_aur_updates_row.set_tooltip_text(subtitle)
            self.packages_aur_updates_label.set_text("")
            return
        helper_name = Path(status.aur_helper).name
        if status.aur_updates_error:
            subtitle = (
                f"Could not check AUR updates with {helper_name}: "
                f"{status.aur_updates_error}"
            )
            self.packages_aur_updates_row.set_subtitle(subtitle)
            self.packages_aur_updates_row.set_tooltip_text(subtitle)
            self.packages_aur_updates_label.set_text("")
        elif status.aur_updates:
            count = len(status.aur_updates)
            subtitle = (
                f"{count} AUR update{'s' if count != 1 else ''} available "
                f"({helper_name})"
            )
            self.packages_aur_updates_row.set_subtitle(subtitle)
            self.packages_aur_updates_row.set_tooltip_text(subtitle)
            self.packages_aur_updates_label.set_text(
                "\n".join(
                    f"{item.name}  {item.current} → {item.available}"
                    for item in status.aur_updates
                )
            )
        else:
            subtitle = f"AUR packages are up to date ({helper_name})"
            self.packages_aur_updates_row.set_subtitle(subtitle)
            self.packages_aur_updates_row.set_tooltip_text(subtitle)
            self.packages_aur_updates_label.set_text("")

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

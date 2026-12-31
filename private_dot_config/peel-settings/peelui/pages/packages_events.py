"""Packages page button and configuration event handlers."""

from __future__ import annotations

import threading
from pathlib import Path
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

class PackagesEventsMixin:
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

    def _on_aur_updates_install_clicked(self, _button):
        status = self._packages_status
        if (
            not status
            or not status.aur_helper
            or not status.sudo
            or not status.askpass_tool
        ):
            self.toast("AUR updates are unavailable")
            return
        if not status.aur_updates:
            self.toast("No AUR updates available")
            return
        helper_name = Path(status.aur_helper).name
        updates = list(status.aur_updates)
        names = [
            f"{item.name} {item.current} → {item.available}"
            for item in updates[:10]
        ]
        if len(updates) > 10:
            names.append(f"… and {len(updates) - 10} more")
        body = (
            f"Update {len(updates)} AUR package"
            f"{'s' if len(updates) != 1 else ''} with "
            f"{helper_name} -Sua --noconfirm?\n\n"
            + "\n".join(names)
            + "\n\nThe AUR helper builds packages as your desktop user. "
            "It authenticates once through the same Peel Launcher askpass "
            "prompt and reuses sudo's cached timestamp; --sudoloop keeps "
            "the session alive during long builds."
        )
        self._confirm_package_action(
            f"Update {len(updates)} AUR package"
            f"{'s' if len(updates) != 1 else ''}?",
            body,
            "Update",
            lambda: self._start_package_action(
                "install_aur_updates",
                "Updating AUR packages",
                {
                    "helper": status.aur_helper,
                    "sudo": status.sudo,
                    "askpass_tool": status.askpass_tool,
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

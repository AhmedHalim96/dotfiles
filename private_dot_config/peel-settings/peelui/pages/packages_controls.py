"""Packages page control enablement and summaries."""

from __future__ import annotations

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

class PackagesControlsMixin:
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
        self.packages_aur_updates_recheck_button.set_sensitive(not busy)
        self.packages_aur_updates_recheck_button.set_label(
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

        can_sudo = bool(status and status.sudo and status.askpass_tool)
        can_aur_updates = bool(
            status
            and status.aur_helper
            and can_sudo
            and not status.aur_updates_error
            and status.aur_updates
        )
        self.packages_aur_updates_install_button.set_sensitive(
            not busy and can_aur_updates
        )
        if status and not status.aur_helper:
            aur_updates_tip = "yay or paru was not found on PATH"
        elif status and status.aur_updates_error:
            aur_updates_tip = status.aur_updates_error
        elif status and not can_sudo:
            aur_updates_tip = (
                "sudo and an askpass provider (Peel Launcher, zenity, or "
                "yad) are required for AUR updates"
            )
        elif status and not status.aur_updates:
            aur_updates_tip = "No AUR updates available"
        elif status and status.aur_helper:
            helper_name = Path(status.aur_helper).name
            aur_updates_tip = (
                f"Uses {helper_name} -Sua --noconfirm with administrator "
                "authentication and --sudoloop"
            )
        else:
            aur_updates_tip = "AUR updates are unavailable"
        self.packages_aur_updates_install_button.set_tooltip_text(
            aur_updates_tip
        )

        if hasattr(self, "packages_auth_button"):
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

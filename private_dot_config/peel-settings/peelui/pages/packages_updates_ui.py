"""Packages page update and reminder group builders."""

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

class PackagesUpdatesUIMixin:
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

    def build_aur_updates_group(self):
        group = Adw.PreferencesGroup(
            title="AUR updates",
            description=(
                "Updates reported by yay -Qua (or paru -Qua) for installed "
                "AUR packages. Updating builds and installs with the "
                "configured AUR helper; Peel Launcher (or zenity/yad) supplies "
                "administrator authentication when needed."
            ),
        )
        self.packages_aur_updates_row = Adw.ExpanderRow(
            title="AUR updates",
            subtitle="Checking…",
        )
        icon = Gtk.Image.new_from_icon_name("software-update-available-symbolic")
        icon.set_valign(Gtk.Align.CENTER)
        icon.add_css_class("dim-label")
        self.packages_aur_updates_row.add_prefix(icon)

        suffix_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        suffix_box.set_valign(Gtk.Align.CENTER)
        self.packages_aur_updates_recheck_button = Gtk.Button(label="Recheck")
        self.packages_aur_updates_recheck_button.connect(
            "clicked", lambda *_: self.refresh_package_status()
        )
        self.packages_aur_updates_install_button = Gtk.Button(label="Update…")
        self.packages_aur_updates_install_button.add_css_class(
            "destructive-action"
        )
        self.packages_aur_updates_install_button.connect(
            "clicked", self._on_aur_updates_install_clicked
        )
        suffix_box.append(self.packages_aur_updates_recheck_button)
        suffix_box.append(self.packages_aur_updates_install_button)
        self.packages_aur_updates_row.add_suffix(suffix_box)

        self.packages_aur_updates_label = Gtk.Label(xalign=0)
        self.packages_aur_updates_label.set_wrap(True)
        self.packages_aur_updates_label.set_selectable(True)
        self.packages_aur_updates_label.set_natural_wrap_mode(
            Gtk.NaturalWrapMode.WORD
        )
        self.packages_aur_updates_label.set_margin_top(8)
        self.packages_aur_updates_label.set_margin_bottom(10)
        self.packages_aur_updates_label.set_margin_start(12)
        self.packages_aur_updates_label.set_margin_end(12)
        self.packages_aur_updates_row.add_row(self.packages_aur_updates_label)
        group.add(self.packages_aur_updates_row)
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

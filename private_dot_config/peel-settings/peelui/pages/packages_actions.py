"""Packages page context actions and confirmation dialogs."""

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

class PackagesActionsMixin:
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
        aur_rows = [row for row in rows if row.info.repo == "aur"]
        repo_rows = [row for row in rows if row.info.repo != "aur"]
        if repo_rows and (
            not status or not status.pacman or not status.privileged
        ):
            self.toast("Package installation is unavailable")
            return
        if aur_rows and not self._aur_install_available(status):
            self.toast(
                "AUR installation requires yay or paru, sudo and a "
                "password prompt"
            )
            return
        names = [row.info.name for row in rows]
        aur_names = [row.info.name for row in aur_rows]
        repo_names = [row.info.name for row in repo_rows]
        count = len(names)
        noun = "package" if count == 1 else "packages"
        title = (
            f"Install {names[0]}?"
            if count == 1
            else f"Install {count} {noun}?"
        )
        if aur_rows and not repo_rows:
            helper_name = Path(status.aur_helper).name
            body = (
                f"Install {count} AUR {noun} with {helper_name} -S --aur "
                "--needed --noconfirm?"
                "\n\n"
                f"{self._format_package_name_list(names)}\n\n"
                "AUR packages are built as your desktop user. Administrator "
                "authentication uses the same askpass prompt and sudo "
                "credential cache as other package actions."
            )
            kind = "install_aur_packages"
            payload = {
                "names": names,
                "helper": status.aur_helper,
                "sudo": status.sudo,
                "askpass_tool": status.askpass_tool,
            }
        elif aur_rows:
            helper_name = Path(status.aur_helper).name
            body = (
                f"Install {len(repo_names)} repository package"
                f"{'s' if len(repo_names) != 1 else ''} with pacman and "
                f"{len(aur_names)} AUR package"
                f"{'s' if len(aur_names) != 1 else ''} with {helper_name}?"
                "\n\n"
                f"Repository: {self._format_package_name_list(repo_names)}\n"
                f"AUR: {self._format_package_name_list(aur_names)}\n\n"
                "Administrator authentication uses the same sudo credential "
                "cache as other package actions."
            )
            kind = "install_mixed_packages"
            payload = {
                "names": names,
                "repo_names": repo_names,
                "aur_names": aur_names,
                "pacman": status.pacman,
                "pkexec": status.pkexec,
                "helper": status.aur_helper,
                "sudo": status.sudo,
                "askpass_tool": status.askpass_tool,
            }
        else:
            body = (
                f"Install {count} {noun} with pacman -S --needed --noconfirm?"
                "\n\n"
                f"{self._format_package_name_list(names)}\n\n"
                "Administrator authentication will be requested if the sudo session has expired."
            )
            kind = "install_packages"
            payload = {
                "names": names,
                "pacman": status.pacman,
                "pkexec": status.pkexec,
            }
        self._confirm_package_action(
            title,
            body,
            "Install",
            lambda: self._start_package_action(
                kind,
                f"Installing {count} {noun}",
                payload,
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

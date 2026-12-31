"""Shared models and constants for the Packages settings page."""

from __future__ import annotations

from gi.repository import GObject

from .. import packages as packages_mod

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
    "Foreign / AUR / local",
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
        "install_aur_packages",
        "install_mixed_packages",
        "uninstall_package",
        "uninstall_packages",
        "pin_package",
        "pin_packages",
        "auto_update_mode",
        "auto_update_schedule",
        "run_auto_update",
        "install_updates",
        "install_aur_updates",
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



"""Categories, fix registry metadata and check-result constants."""

from __future__ import annotations

import re

from ..settings_pages import SETTINGS_PAGES

CATEGORY_ORDER = (
    "runtime",
    "config",
    "services",
    "system",
    "environment",
    "fonts",
    "dotfiles",
)

CATEGORY_TITLES = {
    "runtime": "Runtime & tools",
    "config": "Peel config & generated outputs",
    "services": "User services",
    "system": "System integration & permissions",
    "environment": "Desktop session",
    "fonts": "Fonts",
    "dotfiles": "Dotfiles & chezmoi",
}

STATUSES = ("ok", "warn", "error", "unknown")

FIXES: dict[str, dict[str, str]] = {
    "fix_create_dirs": {
        "label": "Create missing directories",
        "risk": "safe",
        "description": "Create missing Peel config and runtime directories.",
    },
    "fix_services": {
        "label": "Enable and start user services",
        "risk": "safe",
        "description": (
            "Reload systemd user units, enable expected services and start "
            "any that are stopped or failed."
        ),
    },
    "fix_age_key_perms": {
        "label": "Set key.txt permissions to 600",
        "risk": "safe",
        "description": "Restrict the chezmoi age key to the current user.",
    },
    "fix_regenerate": {
        "label": "Regenerate Peel outputs",
        "risk": "needs_apply",
        "description": (
            "Run the Peel generator to refresh generated config and theme "
            "files from settings.json, then mark the system stage ready."
        ),
    },
    "fix_chezmoi_from_repo": {
        "label": "Sync from repo",
        "risk": "needs_apply",
        "description": (
            "Pull the chezmoi source repository and apply its tracked state "
            "to the home directory with chezmoi update. Local pending diffs "
            "in managed files are overwritten; capture them first with "
            "Sync to repo if needed."
        ),
    },
    "fix_chezmoi_to_repo": {
        "label": "Sync to repo",
        "risk": "needs_apply",
        "description": (
            "Run ~/.local/bin/chezmoi-sync to capture local dotfile changes "
            "(re-add tracked files, add new files, refresh package lists), "
            "commit them and push to the chezmoi repository."
        ),
    },
}

DOTFILES_SYNC_FIXES = ("fix_chezmoi_to_repo", "fix_chezmoi_from_repo")

_OUTPUT_LABELS = {
    "eww_tokens": "EWW tokens",
    "eww_settings": "EWW settings",
    "eww_windows": "EWW windows",
    "notify_overlay_config": "Notification overlay config",
    "notify_overlay_style": "Notification overlay style",
    "notify_service": "Notification service",
    "notify_ui_service": "Notification overlay service",
    "mango": "Mango config",
    "mango_displays": "Mango displays config",
    "kitty": "kitty theme",
    "fuzzel": "fuzzel theme",
    "launcher_config": "Launcher config",
    "launcher_style": "Launcher style",
    "launcher_service": "Launcher service",
    "strata": "Strata theme",
    "yazi": "Yazi theme",
    "copyq": "CopyQ theme",
    "gtk_overrides": "GTK overrides",
    "peel_commands": "Peel command config",
    "dock_config": "Dock config",
    "dock_theme": "Dock theme",
    "dock_service": "Dock service",
    "floorp_css": "Floorp theme",
    "floorp_pages_css": "Floorp page theme",
    "gtklock_config": "gtklock config",
    "gtklock_style": "gtklock style",
    "gtklock_service": "Lock bridge service",
    "nvim_colors": "Neovim colorscheme",
    "nvim_loader": "Neovim loader",
    "zed_theme": "Zed theme",
    "starship": "Starship prompt",
}
_OUTPUT_LABELS.update(
    {
        f"settings_page_{page.key}": f"{page.title} search entry"
        for page in SETTINGS_PAGES
    }
)

_REVISION_RE = re.compile(r"(\(defvar eww_config_revision )\d+(\))")

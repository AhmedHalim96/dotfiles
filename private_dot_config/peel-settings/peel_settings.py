#!/usr/bin/env python3
"""Peel Settings: one GTK4/libadwaita editor for the Mango session.

The app owns ~/.config/peel-settings/settings.json. One shared palette is
rendered into generated fragments for eww, Mango, kitty, fuzzel, Strata,
CopyQ, Yazi, LazyVim, SwayNC, Floorp, gtklock, SDDM, Limine and the peel
CLI command modules, with optional wallpaper-derived colours from Variety + matugen.

The implementation lives in the ``peelui`` package. This module stays as the
stable launcher and re-exports the names used by scripts and tests.
"""

from __future__ import annotations

import sys

from peelui.app import (  # noqa: F401
    PeelSettingsApp,
    _sync_wallpaper,
    main,
    sync_wallpaper,
    wait_for_stable_wallpaper,
    wallpaper_signature,
)
from peelui.common import (  # noqa: F401
    APP_ID,
    BASE_DIR,
    COLOR_ROWS,
    DEFAULT_SETTINGS,
    DIRTY_SECTIONS,
    EXTRA_COLOR_ROWS,
    GEN_SCRIPT,
    LAUNCHER,
    MANGO_COLOR_ROWS,
    MODULE_ROWS,
    MODULE_VARS,
    PRESETS_DIR,
    hex_to_rgba,
    process_running,
    rgba_to_hex,
    run,
)
from peelui.eww import (  # noqa: F401
    acquire_apply_lock,
    active_windows,
    current_revision,
    ensure_daemon,
    eww_binary,
    eww_config_compiles,
    eww_window_names,
    file_revision,
    live_windows,
    ping_eww,
    release_apply_lock,
    reload_eww,
    reopen_windows,
    restart_bar,
    stop_bar,
    wait_for_ping,
    wait_for_revision,
    wait_for_windows,
)
from peelui.integrations import (  # noqa: F401
    apply_copyq_theme,
    apply_gtk,
    apply_neovim_theme,
    copyq_running,
    floorp_running,
    neovim_running,
    neovim_servers,
    reload_mango,
    reload_swaync,
    restart_strata,
    validate_generated,
)
from peelui.widgets import (  # noqa: F401
    ColorRow,
    NumberRow,
    TextRow,
    installed_gtk_themes,
    make_dropdown,
)
from peelui.window import PeelSettingsWindow  # noqa: F401

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

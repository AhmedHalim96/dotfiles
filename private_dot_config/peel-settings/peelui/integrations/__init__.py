"""Reload/apply helpers, dock supervision and generated-output validation.

The implementation is split by domain into small modules. Public names are
re-exported here so callers can keep using ``peelui.integrations``.
"""

from __future__ import annotations

from .bar_validation import (
    _expected_module_call,
    _validate_eww_layout_windows,
    _yuck_section,
)
from .copyq import (
    _backup_copyq_conf,
    _patch_copyq_conf,
    apply_copyq_theme,
)
from .dock import (
    DOCK_UNIT,
    _dock_active,
    _signal_dock_hup,
    apply_dock,
    reload_dock,
)
from .gtk import (
    GNOME_ACCENTS,
    _update_ini,
    apply_gtk,
    nearest_gnome_accent,
)
from .gtk_validation import (
    CORE_CONTRAST_PAIRS,
    GTK_CSS_PARSER,
    GTK_DEFINE_RE,
    GTK_RGB_RE,
    GTK_URL_RE,
    OVERRIDE_CONTRAST_PAIRS,
    _gtk_parse_css_files,
    _solid_css_color,
    _validate_gtk_theme,
)
from .kvantum_validation import (
    KVANTUM_BASE_SIGNATURE_COLORS,
    KVANTUM_KVCONFIG_CONTRAST_PAIRS,
    KVANTUM_PALETTE_CONTRAST_PAIRS,
    KVANTUM_REQUIRED_GENERAL_COLORS,
    _validate_kvantum,
)
from .neovim import (
    apply_neovim_theme,
    neovim_servers,
)
from .services import (
    apply_gtklock,
    copyq_running,
    floorp_running,
    neovim_running,
    reload_mango,
    reload_swaync,
    restart_strata,
    system_sync_installed,
    system_sync_status,
)
from .validate import validate_generated

__all__ = [
    "GNOME_ACCENTS",
    "DOCK_UNIT",
    "apply_copyq_theme",
    "apply_dock",
    "apply_gtk",
    "apply_gtklock",
    "apply_neovim_theme",
    "copyq_running",
    "floorp_running",
    "nearest_gnome_accent",
    "neovim_running",
    "neovim_servers",
    "reload_dock",
    "reload_mango",
    "reload_swaync",
    "restart_strata",
    "system_sync_installed",
    "system_sync_status",
    "validate_generated",
]

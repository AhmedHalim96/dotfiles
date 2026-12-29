#!/usr/bin/env python3
"""Generate Peel Settings fragments for eww, Mango, kitty, fuzzel, Strata,
CopyQ, Yazi, SwayNC, Neovim/LazyVim, Zed, Starship, Floorp and the peel CLI modules.

One shared palette drives every target. Generated files are written atomically;
hand-written configuration only ever receives a single, marker-tagged
include/source/theme line the first time.

    ~/.config/eww/modules/bar/_generated_tokens.scss
    ~/.config/eww/modules/bar/_settings.generated.yuck
    ~/.config/eww/modules/bar/_windows.generated.yuck
    ~/.config/mango/conf.d/peel.conf
    ~/.config/mango/conf.d/peel-displays.conf
    ~/.config/kitty/peel-theme.conf
    ~/.config/fuzzel/peel-theme.ini
    ~/.config/strata/themes/peel.toml
    ~/.config/yazi/theme.toml
    ~/.config/nvim/colors/peel.lua
    ~/.config/nvim/plugin/peel-theme.lua
    ~/.config/zed/themes/peel.json
    ~/.config/starship.toml
    ~/.config/copyq/themes/peel.ini
    ~/.config/peel/config.toml
    ~/.config/Kvantum/Peel/
    ~/.config/Kvantum/kvantum.kvconfig
    ~/.config/swaync/style.css
    ~/.config/swaync/config.json
    ~/.config/gtklock/config.ini
    ~/.config/gtklock/style.css
    ~/.config/systemd/user/peel-lock.service
    ~/.local/share/peel-settings/system/{sddm,limine}/
    ~/.floorp/<profile>/chrome/peel-theme.css
    ~/.floorp/<profile>/chrome/peel-pages.css
    ~/.local/share/themes/Peel-Dark/
    ~/.config/gtk-4.0/peel-gtk.css

The implementation lives in the ``peelgen`` package. This module stays as a
stable facade so existing scripts, systemd units and imports keep working.
"""

from __future__ import annotations

import sys

from peelgen.cli import main  # noqa: F401
from peelgen.assets import (  # noqa: F401
    convert_wallpaper,
    render_target_wallpapers,
    wallpaper_source,
)
from peelgen.common import (  # noqa: F401
    BACKUP_DIR,
    BASE_DIR,
    CACHE_DIR,
    DEFAULT_SETTINGS,
    HEX_RE,
    alpha_hex,
    atomic_write,
    clamp_float,
    clamp_int,
    color,
    contrast_ratio,
    deep_merge,
    fmt_number,
    hex_to_hsl,
    hsl_to_hex,
    mango_hex,
    mix_hex,
    normalize_domain,
    normalize_domains,
    px,
    readable_on,
    relative_luminance,
    rgba_css,
    rgb_components,
    text,
)
from peelgen.generators.displays import displays_conf  # noqa: F401
from peelgen.generators.copyq import (  # noqa: F401
    _copyq_current_theme,
    copyq_ini_value,
    copyq_theme,
    copyq_theme_values,
)
from peelgen.generators.eww import (  # noqa: F401
    SETTINGS_FILE,
    TOKENS_FILE,
    WINDOWS_FILE,
    settings_yuck,
    tokens_scss,
    windows_yuck,
)
from peelgen.generators.floorp import floorp_css, floorp_pages_css  # noqa: F401
from peelgen.generators.floorp_ext import extension_status as floorp_extension_status  # noqa: F401
from peelgen.generators.fuzzel import fuzzel_conf  # noqa: F401
from peelgen.generators.gtklock import (  # noqa: F401
    gtklock_config,
    gtklock_service,
    gtklock_style,
)
from peelgen.generators.gtk import (  # noqa: F401
    GTK_THEME_NAME,
    build_gtk_theme,
    gtk_libadwaita_colors,
    gtk_libadwaita_css,
    gtk_overrides_css,
    gtk_palette,
    gtk_selected_contrast_errors,
)
from peelgen.generators.kitty import kitty_conf  # noqa: F401
from peelgen.generators.kvantum import (  # noqa: F401
    KVANTUM_BASE_THEME,
    KVANTUM_FALLBACK_THEME,
    KVANTUM_THEME_NAME,
    build_kvantum_theme,
    kvantum_palette,
    kvantum_theme_is_current,
    read_kvantum_theme,
)
from peelgen.generators.limine import limine_keys  # noqa: F401
from peelgen.generators.mango import mango_conf  # noqa: F401
from peelgen.generators.notify import notify_service, notify_ui_service  # noqa: F401
from peelgen.generators.neovim import (  # noqa: F401
    NEOVIM_LOADER,
    neovim_colorscheme,
    neovim_palette,
)
from peelgen.generators.sddm import (  # noqa: F401
    sddm_metadata,
    sddm_theme_conf,
)
from peelgen.generators.starship import (  # noqa: F401
    is_peel_starship_config,
    starship_config,
    starship_errors,
    starship_palette,
)
from peelgen.generators.strata import strata_theme  # noqa: F401
from peelgen.generators.swaync import (  # noqa: F401
    SWAYNC_BEGIN,
    SWAYNC_END,
    swaync_config,
    swaync_style_block,
)
from peelgen.generators.yazi import yazi_theme  # noqa: F401
from peelgen.generators.zed import (  # noqa: F401
    THEME_FILE as ZED_THEME_FILE,
    is_peel_zed_theme,
    zed_theme,
    zed_theme_data,
    zed_theme_errors,
    zed_theme_name,
)
from peelgen.outputs import (  # noqa: F401
    _append_once,
    _backup_once,
    _replace_marked_block,
    backup_targets,
    build_outputs,
    commit_system_stage,
    generate,
    generated_paths,
    gtk_overrides_path,
    gtk_paths,
    gtk_theme_dir,
    gtklock_paths,
    install_hooks,
    kvantum_paths,
    kvantum_selector_path,
    kvantum_theme_dir,
    neovim_paths,
    restore_backup,
    starship_paths,
    swaync_paths,
    system_stage_paths,
    tilde_path,
    write_gtk_theme,
    write_gtklock,
    write_kvantum,
    write_neovim,
    write_starship,
    write_swaync,
    write_system_stage,
    write_zed,
    zed_paths,
)
from peelgen.schema import (  # noqa: F401
    COLOR_VARS,
    DEFAULTS,
    FONT_SIZES,
    MANGO_COLOR_KEYS,
    MODULE_VARS,
    RADII,
    SCHEME_MODES,
    SCHEME_PREFERS,
    SCHEME_TYPES,
    TargetDirs,
    floorp_profile_dirs,
    load_settings,
    resolve_floorp,
    sanitize,
)

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

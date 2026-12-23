"""Read-only health checks and allowlisted safe fixes for Peel Settings.

This module deliberately imports no GTK, GI or Pillow modules so ``peel
doctor`` works from the pipx CLI environment as well as from the system
Python used by the GTK app. Validation that needs the GTK stack is delegated
to the system Python in a subprocess.

The implementation is split into ``constants``, ``models``, ``context``,
``common``, ``checks/*`` and ``fixes/*``; this package keeps the historical
``peelgen.health`` import surface and patchable attributes.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS_PATH = REPO_DIR / "settings.json"

HELPER_PATH = Path("/usr/local/lib/peel-settings/peel-system-sync")
SYSTEM_UNIT_DIR = Path("/etc/systemd/system")
SYSTEM_SYNC_PATH_UNIT = SYSTEM_UNIT_DIR / "peel-system-sync.path"
SYSTEM_SYNC_SERVICE_UNIT = SYSTEM_UNIT_DIR / "peel-system-sync.service"
SYSTEM_STATUS_FILE = Path("/var/lib/peel-settings/system-sync.json")

from .common import _run_tool  # noqa: E402
from .constants import (  # noqa: E402
    CATEGORY_ORDER,
    CATEGORY_TITLES,
    DOTFILES_SYNC_FIXES,
    FIXES,
    STATUSES,
    _OUTPUT_LABELS,
    _REVISION_RE,
)
from .models import (  # noqa: E402
    CheckResult,
    FixResult,
    _Context,
    _ExpectedUnit,
    _check,
    fix_description,
    fix_meta,
)
from .context import (  # noqa: E402
    _clone_dirs,
    _default_settings,
    _dirs_for_home,
    _last_line,
    _load_settings_file,
    _make_context,
    _normalize_revision_text,
    _package_install_hint,
    system_python,
)
from .checks.aggregate import overall_status, run_checks, summarize  # noqa: E402
from .checks.config import (  # noqa: E402
    _check_directories,
    _check_peel_config,
    _check_settings_file,
    _config_checks,
    _file_differs,
    _peel_directories,
    _safe_symlink_target,
)
from .checks.dotfiles import _dotfiles_checks  # noqa: E402
from .checks.environment import (  # noqa: E402
    _environment_checks,
    _wayland_socket,
)
from .checks.fonts import _configured_font_families, _fonts_check  # noqa: E402
from .checks.outputs import (  # noqa: E402
    _VALIDATION_CODE,
    _check_generated_outputs,
    _check_validation,
    _dirs_to_dict,
    _validate_generated_errors,
)
from .checks.runtime import _runtime_checks  # noqa: E402
from .checks.services import (  # noqa: E402
    _expected_units,
    _failed_user_units,
    _service_checks,
    _service_unit_check,
    _unit_slug,
    _unit_state,
)
from .checks.sync import _check_stage, _check_sync_status  # noqa: E402
from .checks.system import _current_user, _system_checks  # noqa: E402
from .fixes import FIX_HANDLERS, _FIX_HANDLERS, apply_fix  # noqa: E402
from .fixes.chezmoi import (  # noqa: E402
    _chezmoi_source,
    _fix_chezmoi_from_repo,
    _fix_chezmoi_to_repo,
    _output_changes,
)
from .fixes.regenerate import _fix_regenerate  # noqa: E402
from .fixes.safe import _fix_age_key_perms, _fix_create_dirs  # noqa: E402
from .fixes.services import (  # noqa: E402
    _fix_services,
    _install_wallpaper_units,
    _wallpaper_unit_contents,
)

__all__ = [
    "CATEGORY_ORDER",
    "CATEGORY_TITLES",
    "DEFAULT_SETTINGS_PATH",
    "DOTFILES_SYNC_FIXES",
    "FIXES",
    "FIX_HANDLERS",
    "STATUSES",
    "CheckResult",
    "FixResult",
    "apply_fix",
    "fix_description",
    "fix_meta",
    "overall_status",
    "run_checks",
    "summarize",
]

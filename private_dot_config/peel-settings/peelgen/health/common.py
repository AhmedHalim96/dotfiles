"""Patch-friendly lookups and subprocess helpers shared by health modules.

The public module attributes on :mod:`peelgen.health` (paths, ``_run_tool``,
``system_python`` and ``_validate_generated_errors``) are intentionally looked
up at call time so tests and callers can monkeypatch the package surface.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def repo_dir() -> Path:
    from . import REPO_DIR
    return REPO_DIR


def default_settings_path() -> Path:
    from . import DEFAULT_SETTINGS_PATH
    return DEFAULT_SETTINGS_PATH


def helper_path() -> Path:
    from . import HELPER_PATH
    return HELPER_PATH


def system_sync_path_unit() -> Path:
    from . import SYSTEM_SYNC_PATH_UNIT
    return SYSTEM_SYNC_PATH_UNIT


def system_sync_service_unit() -> Path:
    from . import SYSTEM_SYNC_SERVICE_UNIT
    return SYSTEM_SYNC_SERVICE_UNIT


def system_status_file() -> Path:
    from . import SYSTEM_STATUS_FILE
    return SYSTEM_STATUS_FILE


def system_python() -> str:
    from . import system_python as real
    return real()


def validate_generated_errors(settings: dict, dirs) -> tuple[list[str] | None, str | None]:
    from . import _validate_generated_errors
    return _validate_generated_errors(settings, dirs)


def run_tool(*args, **kwargs):
    from . import _run_tool
    return _run_tool(*args, **kwargs)


def _run_tool(command: list[str], timeout: float = 8.0) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

"""Lifecycle helpers for the experimental GTK bar backend.

Pure standard-library code so the switch logic can be tested without GTK.
Only one bar service is ever enabled: the caller stops the previous backend
before writing generated files and activates the target backend after
validation.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .generators.bar_gtk import (
    CONFIG_FILE as BAR_GTK_CONFIG_FILE,
    STYLE_FILE as BAR_GTK_STYLE_FILE,
    bar_config as bar_gtk_config,
    bar_style as bar_gtk_style,
)
from .generators.eww import (
    SETTINGS_FILE as EWW_SETTINGS_FILE,
    TOKENS_FILE as EWW_TOKENS_FILE,
    WINDOWS_FILE as EWW_WINDOWS_FILE,
    tokens_scss,
    windows_yuck,
)
from .schema import TargetDirs

EWW_UNIT = "eww-bar.service"
GTK_UNIT = "peel-bar.service"
READY_FILE = Path(
    os.environ.get("PEEL_BAR_READY")
    or (
        Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        / "peel-bar"
        / "ready"
    )
)


def runtime_of(settings: dict) -> str:
    value = ((settings or {}).get("bar") or {}).get("runtime")
    return value if value in ("eww", "gtk") else "eww"


def bar_render_outputs(
    settings: dict, runtime: str | None = None
) -> dict[str, str]:
    """Return the setting-dependent generated files for a bar runtime."""
    selected = runtime or runtime_of(settings)
    if selected == "gtk":
        return {
            "bar_gtk_config": bar_gtk_config(settings),
            "bar_gtk_style": bar_gtk_style(settings),
        }
    return {
        "eww_tokens": tokens_scss(settings),
        "eww_windows": windows_yuck(settings),
    }


def bar_render_changed(previous: dict, target: dict) -> bool:
    """Whether an Apply changes what the active bar runtime renders."""
    if runtime_of(previous) != runtime_of(target):
        return True
    return bar_render_outputs(previous) != bar_render_outputs(target)


def bar_render_files_current(
    dirs: TargetDirs, settings: dict, runtime: str | None = None
) -> bool:
    """Whether the bar's generated files already match the saved settings."""
    selected = runtime or runtime_of(settings)
    expected = bar_render_outputs(settings, selected)
    if selected == "gtk":
        paths = {
            "bar_gtk_config": dirs.bar / BAR_GTK_CONFIG_FILE,
            "bar_gtk_style": dirs.bar / BAR_GTK_STYLE_FILE,
        }
    else:
        paths = {
            "eww_tokens": dirs.eww / EWW_TOKENS_FILE,
            "eww_windows": dirs.eww / EWW_WINDOWS_FILE,
        }
    for key, path in paths.items():
        try:
            if path.read_text(encoding="utf-8") != expected[key]:
                return False
        except (OSError, UnicodeDecodeError):
            return False
    if selected == "eww":
        try:
            (dirs.eww / EWW_SETTINGS_FILE).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
    return True


def _systemctl() -> str | None:
    return shutil.which("systemctl")


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _unit_file(dirs: TargetDirs, unit: str) -> Path:
    return dirs.systemd_user / unit


def _clear_ready() -> None:
    try:
        READY_FILE.unlink()
    except OSError:
        pass


def ready_marker_ok() -> bool:
    try:
        data = json.loads(READY_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and isinstance(data.get("pid"), int)


def _service_failure(result: subprocess.CompletedProcess | None, action: str) -> str:
    if result is None:
        return f"systemctl {action} timed out"
    detail = _last_line(result.stderr or result.stdout)
    return f"systemctl {action} failed: {detail or f'exit {result.returncode}'}"


def stop_gtk_bar(dirs: TargetDirs) -> tuple[bool, str]:
    """Stop the GTK bar without changing its enabled state."""
    _clear_ready()
    if not _unit_file(dirs, GTK_UNIT).is_file():
        return True, ""
    systemctl = _systemctl()
    if not systemctl:
        return False, "systemctl was not found on PATH"
    result = _run([systemctl, "--user", "stop", GTK_UNIT], timeout=25)
    if result is None or result.returncode != 0:
        return False, _service_failure(result, "stop")
    return True, ""


def start_gtk_bar(
    dirs: TargetDirs, timeout: float = 10.0
) -> tuple[bool, str]:
    """Enable and restart the GTK bar, then wait for its ready marker."""
    if not _unit_file(dirs, GTK_UNIT).is_file():
        return False, f"{GTK_UNIT} is missing from {dirs.systemd_user}"
    systemctl = _systemctl()
    if not systemctl:
        return False, "systemctl was not found on PATH"
    _clear_ready()
    _run([systemctl, "--user", "daemon-reload"], timeout=15)
    _run([systemctl, "--user", "reset-failed", GTK_UNIT], timeout=10)
    enabled = _run([systemctl, "--user", "enable", GTK_UNIT], timeout=15)
    if enabled is None or enabled.returncode != 0:
        return False, _service_failure(enabled, "enable")
    result = _run([systemctl, "--user", "restart", GTK_UNIT], timeout=35)
    if result is None or result.returncode != 0:
        _run([systemctl, "--user", "reset-failed", GTK_UNIT], timeout=10)
        result = _run([systemctl, "--user", "start", GTK_UNIT], timeout=35)
        if result is None or result.returncode != 0:
            return False, _service_failure(result, "start")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready_marker_ok():
            return True, ""
        time.sleep(0.05)
    return False, "GTK bar did not report ready"


def leave_gtk(dirs: TargetDirs) -> tuple[bool, str]:
    """Stop and disable the GTK bar before switching back to eww."""
    stopped, detail = stop_gtk_bar(dirs)
    if not stopped:
        return False, detail
    if not _unit_file(dirs, GTK_UNIT).is_file():
        return True, ""
    systemctl = _systemctl()
    if not systemctl:
        return False, "systemctl was not found on PATH"
    result = _run([systemctl, "--user", "disable", GTK_UNIT], timeout=15)
    if result is None or result.returncode != 0:
        return False, _service_failure(result, "disable")
    return True, ""


def disable_unit(dirs: TargetDirs, unit: str) -> tuple[bool, str]:
    """Disable a generated/hand-written user unit if its file exists."""
    if not _unit_file(dirs, unit).is_file():
        return True, ""
    systemctl = _systemctl()
    if not systemctl:
        return False, "systemctl was not found on PATH"
    result = _run([systemctl, "--user", "disable", unit], timeout=15)
    if result is None or result.returncode != 0:
        return False, _service_failure(result, "disable")
    # eww exits with a non-zero status when systemd stops it cleanly; clear
    # that stale failed state so the disabled unit looks inactive, not broken.
    _run([systemctl, "--user", "reset-failed", unit], timeout=10)
    return True, ""


def enable_unit(dirs: TargetDirs, unit: str) -> tuple[bool, str]:
    """Enable a user unit and make sure systemd has re-read its unit file."""
    if not _unit_file(dirs, unit).is_file():
        return False, f"{unit} is missing from {dirs.systemd_user}"
    systemctl = _systemctl()
    if not systemctl:
        return False, "systemctl was not found on PATH"
    _run([systemctl, "--user", "daemon-reload"], timeout=15)
    result = _run([systemctl, "--user", "enable", unit], timeout=15)
    if result is None or result.returncode != 0:
        return False, _service_failure(result, "enable")
    return True, ""

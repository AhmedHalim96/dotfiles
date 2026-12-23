"""Shared configuration for the peel command modules.

Peel Settings owns ``~/.config/peel-settings/settings.json`` and writes
``~/.config/peel/config.toml`` from its Commands tab. Every module loads its
section through :func:`load_config`, falling back to sensible defaults when the
file has not been generated yet. ``PEEL_CONFIG`` overrides the config file path
for previews and tests.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path

try:
    import tomllib  # type: ignore
except ImportError:  # pragma: no cover - Python < 3.11
    try:
        import tomli as tomllib  # type: ignore
    except ImportError:
        tomllib = None  # type: ignore

CONFIG_FILE = Path("peel") / "config.toml"
LEGACY_SCREENSHOT_FILE = Path("peel") / "screenshot.toml"

DEFAULTS: dict = {
    "screenshot": {
        "save_dir": "~/Pictures/Screenshots",
        "edit": True,
        "notify": True,
        "clipboard": True,
        "delay": 0,
        "format": "png",
        "grim_cmd": "grim",
        "region_cmd": "slurp -d",
        "freeze_cmd": "wayfreeze",
        "window_info_cmd": "mmsg get focusing-client",
        "editor_cmd": (
            "satty --filename {input} --output-filename {output} "
            "--actions-on-enter save-to-file --early-exit"
        ),
        "editor_writes_output": True,
        "clipboard_copy_cmd": "wl-copy --type {mime}",
        "clipboard_paste_once_flag": "--paste-once",
        "notify_cmd": (
            "notify-send --app-name {app} --urgency normal --icon {icon}"
        ),
        "imagemagick_cmd": "convert {input} {output}",
    },
    "notify": {
        "dedupe_window": 1.0,
        "default_urgency": "normal",
        "default_app_name": "",
        "default_icon": "",
    },
    "record": {
        "save_dir": "",
        "container": "mkv",
        "codec": "libx264",
        "preset": "fast",
        "crf": 22,
        "fps": 0,
        "pixel_format": "auto",
        "audio": True,
        "audio_source": "",
    },
    "bin": {
        "scripts_dir": "~/.local/bin",
        "editor": "",
        "shebang": "#!/usr/bin/env bash",
    },
    "desktop": {
        "applications_dir": "~/.local/share/applications",
        "editor": "",
        "categories": "Utility;",
        "terminal": False,
    },
}


def _override_path() -> Path | None:
    override = os.environ.get("PEEL_CONFIG", "").strip()
    return Path(override).expanduser() if override else None


def config_path() -> Path:
    override = _override_path()
    if override is not None:
        return override
    return Path.home() / ".config" / CONFIG_FILE


def legacy_screenshot_path() -> Path:
    return Path.home() / ".config" / LEGACY_SCREENSHOT_FILE


def _read_toml(path: Path) -> dict:
    if tomllib is None or not path.is_file():
        return {}
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _coerce(value, default):
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, int):
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        return default
    if isinstance(default, float):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return default
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    return default


def load_config() -> dict:
    """Return every module section merged over :data:`DEFAULTS`."""
    result = copy.deepcopy(DEFAULTS)
    path = config_path()
    if path.is_file():
        raw = _read_toml(path)
    elif _override_path() is not None:
        raw = {}
    else:
        # Before Peel Settings generates config.toml, keep honouring the old
        # hand-written screenshot configuration.
        legacy = _read_toml(legacy_screenshot_path())
        raw = {"screenshot": legacy["screenshot"]} if isinstance(
            legacy.get("screenshot"), dict
        ) else {}
    for section, defaults in DEFAULTS.items():
        values = raw.get(section)
        if not isinstance(values, dict):
            continue
        for key, default in defaults.items():
            if key in values:
                result[section][key] = _coerce(values[key], default)
    return result

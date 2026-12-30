"""Context creation, settings loading and small path helpers for health checks."""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sys
from pathlib import Path

from ..schema import DEFAULTS, TargetDirs, load_settings, resolve_floorp, sanitize
from .common import default_settings_path
from .constants import _REVISION_RE
from .models import _Context


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""

def _package_install_hint(packages: list[str]) -> tuple[str, str]:
    """Return a distro-appropriate package install hint for Arch-named packages."""
    try:
        from peel.bootstrap.distro import detect_distro
        from peel.bootstrap.package_plan import package_install_hint

        family = detect_distro().family
        return package_install_hint(family, packages)
    except Exception:
        return (
            "sudo pacman -S --needed " + " ".join(packages),
            "Install with pacman",
        )

def system_python() -> str:
    override = os.environ.get("PEEL_UI_PYTHON", "").strip()
    if override:
        return override
    candidate = Path("/usr/bin/python3")
    if candidate.is_file():
        return str(candidate)
    return shutil.which("python3") or sys.executable

def _dirs_for_home(home: Path) -> TargetDirs:
    config = home / ".config"
    return TargetDirs(
        eww=config / "eww",
        mango=config / "mango",
        kitty=config / "kitty",
        fuzzel=config / "fuzzel",
        strata=config / "strata",
        yazi=config / "yazi",
        nvim=config / "nvim",
        zed=config / "zed",
        starship=config / "starship.toml",
        copyq=config / "copyq",
        swaync=config / "swaync",
        bar=config / "peel-bar",
        dock=config / "peel-dock",
        launcher=config / "peel-launcher",
        peel=config / "peel",
        kvantum=config / "Kvantum",
        gtklock=config / "gtklock",
        themes=home / ".local/share/themes",
        applications=home / ".local/share/applications",
        gtk3=config / "gtk-3.0",
        gtk4=config / "gtk-4.0",
        systemd_user=config / "systemd/user",
        runtime=home / ".local/share/peel-settings",
        floorp_base=home / ".floorp",
        floorp=None,
    )

def _clone_dirs(dirs: TargetDirs) -> TargetDirs:
    values = {
        field.name: getattr(dirs, field.name)
        for field in dataclasses.fields(dirs)
    }
    return TargetDirs(**values)

def _default_settings() -> dict:
    return sanitize(json.loads(json.dumps(DEFAULTS)))

def _load_settings_file(path: Path) -> tuple[dict | None, str | None]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, "settings.json is missing"
    except OSError as exc:
        return None, f"cannot read settings.json: {exc}"
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"settings.json is not valid JSON: {exc}"
    if not isinstance(raw, dict):
        return None, "settings.json must contain a JSON object"
    try:
        loaded = load_settings(path)
    except Exception as exc:  # noqa: BLE001 - report any sanitizer failure
        return None, f"settings.json could not be loaded: {exc}"
    return loaded, None

def _make_context(
    settings_path: Path | str | None = None,
    settings: dict | None = None,
    dirs: TargetDirs | None = None,
    home: Path | str | None = None,
) -> _Context:
    home_path = Path(home).expanduser() if home is not None else Path.home()
    path = (
        Path(settings_path).expanduser()
        if settings_path is not None
        else default_settings_path()
    )
    if dirs is None:
        target_dirs = (
            _dirs_for_home(home_path)
            if home_path != Path.home()
            else TargetDirs()
        )
    else:
        target_dirs = _clone_dirs(dirs)

    if settings is not None:
        try:
            loaded = sanitize(json.loads(json.dumps(settings)))
        except Exception:  # noqa: BLE001 - fall back to defaults
            loaded = _default_settings()
        valid = True
        error = None
    else:
        loaded, error = _load_settings_file(path)
        valid = error is None and loaded is not None
        if loaded is None:
            loaded = _default_settings()

    try:
        resolve_floorp(target_dirs, loaded)
    except Exception:  # noqa: BLE001 - directory resolution is best effort
        pass
    return _Context(
        settings_path=path,
        settings=loaded,
        settings_valid=valid,
        settings_error=error,
        dirs=target_dirs,
        home=home_path,
    )

def _normalize_revision_text(text: str) -> str:
    return _REVISION_RE.sub(r"\1<revision>\2", text)

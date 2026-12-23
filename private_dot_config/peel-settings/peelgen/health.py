"""Read-only health checks and allowlisted safe fixes for Peel Settings.

This module deliberately imports no GTK, GI or Pillow modules so ``peel
doctor`` works from the pipx CLI environment as well as from the system
Python used by the GTK app. Validation that needs the GTK stack is delegated
to the system Python in a subprocess.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import assets
from . import outputs as outputs_mod
from .generators.commands import COMMANDS_CONFIG_FILE, peel_commands_config
from .generators.gtklock import gtklock_config, gtklock_service, gtklock_style
from .generators.gtk import gtk_theme_is_current
from .generators.kvantum import (
    KVANTUM_THEME_NAME,
    kvantum_theme_is_current,
    read_kvantum_theme,
)
from .generators.neovim import NEOVIM_LOADER, neovim_colorscheme
from .generators.swaync import swaync_config, swaync_style_block
from .schema import (
    DEFAULTS,
    TargetDirs,
    load_settings,
    resolve_floorp,
    sanitize,
)

REPO_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS_PATH = REPO_DIR / "settings.json"

HELPER_PATH = Path("/usr/local/lib/peel-settings/peel-system-sync")
SYSTEM_UNIT_DIR = Path("/etc/systemd/system")
SYSTEM_SYNC_PATH_UNIT = SYSTEM_UNIT_DIR / "peel-system-sync.path"
SYSTEM_SYNC_SERVICE_UNIT = SYSTEM_UNIT_DIR / "peel-system-sync.service"
SYSTEM_STATUS_FILE = Path("/var/lib/peel-settings/system-sync.json")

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
    "bar_gtk_config": "GTK bar config",
    "bar_gtk_style": "GTK bar style",
    "bar_service": "GTK bar service",
    "mango": "Mango config",
    "kitty": "kitty theme",
    "fuzzel": "fuzzel theme",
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
}

_REVISION_RE = re.compile(r"(\(defvar eww_config_revision )\d+(\))")


@dataclass
class CheckResult:
    id: str
    category: str
    title: str
    summary: str
    detail: str = ""
    status: str = "ok"
    fix_id: str | None = None
    fix_label: str = ""
    fix_risk: str = ""
    command: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "category": self.category,
            "title": self.title,
            "summary": self.summary,
            "detail": self.detail,
            "status": self.status,
            "fix_id": self.fix_id,
            "fix_label": self.fix_label,
            "fix_risk": self.fix_risk,
            "command": self.command,
        }


@dataclass
class FixResult:
    fix_id: str
    ok: bool
    message: str
    changed: list[str] = field(default_factory=list)
    risk: str = ""

    def to_dict(self) -> dict:
        return {
            "fix_id": self.fix_id,
            "ok": self.ok,
            "message": self.message,
            "changed": list(self.changed),
            "risk": self.risk,
        }


@dataclass
class _Context:
    settings_path: Path
    settings: dict
    settings_valid: bool
    settings_error: str | None
    dirs: TargetDirs
    home: Path


@dataclass(frozen=True)
class _ExpectedUnit:
    name: str
    unit_path: Path
    title: str
    description: str
    companion: Path | None = None


def fix_meta(fix_id: str | None) -> dict[str, str]:
    if not fix_id:
        return {}
    return dict(FIXES.get(fix_id, {}))


def fix_description(fix_id: str | None) -> str:
    if not fix_id:
        return ""
    return FIXES.get(fix_id, {}).get("description", "")


def _check(
    check_id: str,
    category: str,
    title: str,
    summary: str,
    status: str = "ok",
    *,
    detail: str = "",
    fix_id: str | None = None,
    command: str = "",
    fix_label: str = "",
    fix_risk: str = "",
) -> CheckResult:
    meta = fix_meta(fix_id)
    if meta:
        fix_label = fix_label or meta.get("label", "")
        fix_risk = fix_risk or meta.get("risk", "")
    if fix_risk and not fix_label:
        fix_label = "Fix"
    return CheckResult(
        id=check_id,
        category=category,
        title=title,
        summary=summary,
        detail=detail,
        status=status if status in STATUSES else "unknown",
        fix_id=fix_id,
        fix_label=fix_label,
        fix_risk=fix_risk,
        command=command,
    )


# ---------------------------------------------------------------------------
# Context / helpers
# ---------------------------------------------------------------------------


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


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
        copyq=config / "copyq",
        swaync=config / "swaync",
        dock=config / "peel-dock",
        peel=config / "peel",
        kvantum=config / "Kvantum",
        gtklock=config / "gtklock",
        themes=home / ".local/share/themes",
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
        else DEFAULT_SETTINGS_PATH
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


# ---------------------------------------------------------------------------
# Runtime checks
# ---------------------------------------------------------------------------


def _runtime_checks(ctx: _Context) -> list[CheckResult]:
    settings = ctx.settings
    results: list[CheckResult] = []

    python = system_python()
    code = (
        "import gi;"
        "gi.require_version('Gtk','4.0');"
        "gi.require_version('Adw','1');"
        "from gi.repository import Gtk, Adw;"
        "import PIL;"
        "print('ok')"
    )
    result = _run_tool([python, "-c", code], timeout=12)
    if result is None:
        results.append(
            _check(
                "runtime.system_python",
                "runtime",
                "System Python runtime",
                "System Python check did not respond",
                "unknown",
                detail=f"Command timed out: {python}",
            )
        )
    elif result.returncode == 0 and "ok" in result.stdout:
        results.append(
            _check(
                "runtime.system_python",
                "runtime",
                "System Python runtime",
                "GTK4, libadwaita and Pillow are available",
                detail=python,
            )
        )
    else:
        results.append(
            _check(
                "runtime.system_python",
                "runtime",
                "System Python runtime",
                "System Python lacks GTK4, libadwaita or Pillow",
                "error",
                detail=(
                    _last_line(result.stderr or result.stdout)
                    or f"Run {python} to inspect the missing modules"
                ),
            )
        )

    runtime = ((settings.get("bar") or {}).get("runtime") or "eww")
    core_tools = ("mmsg", "systemctl")
    if runtime == "eww":
        core_tools = ("eww", *core_tools)
    missing = [name for name in core_tools if shutil.which(name) is None]
    if missing:
        detail = (
            "eww controls the bar, mmsg queries Mango and systemctl "
            "manages the user services."
            if runtime == "eww"
            else "peel-bar (GTK) controls the bar, mmsg queries Mango and "
            "systemctl manages the user services."
        )
        results.append(
            _check(
                "runtime.core_tools",
                "runtime",
                "Core desktop tools",
                "Missing: " + ", ".join(missing),
                "error",
                detail=detail,
            )
        )
    else:
        results.append(
            _check(
                "runtime.core_tools",
                "runtime",
                "Core desktop tools",
                (
                    "eww, mmsg and systemctl are on PATH"
                    if runtime == "eww"
                    else "peel-bar (GTK), mmsg and systemctl are available"
                ),
            )
        )

    matugen = shutil.which("matugen")
    if matugen:
        results.append(
            _check(
                "runtime.matugen",
                "runtime",
                "Wallpaper palette tool",
                "matugen is available",
                detail=matugen,
            )
        )
    else:
        results.append(
            _check(
                "runtime.matugen",
                "runtime",
                "Wallpaper palette tool",
                "matugen was not found on PATH",
                "warn",
                detail="Wallpaper color extraction needs matugen.",
            )
        )

    if settings["dock"]["enabled"]:
        code = (
            "import gi;"
            "gi.require_version('Gtk','3.0');"
            "gi.require_version('GtkLayerShell','0.1');"
            "from gi.repository import Gtk, GtkLayerShell;"
            "print('ok')"
        )
        result = _run_tool([python, "-c", code], timeout=12)
        if result is not None and result.returncode == 0 and "ok" in result.stdout:
            results.append(
                _check(
                    "runtime.dock_tools",
                    "runtime",
                    "Dock runtime",
                    "GTK3 and gtk-layer-shell GI bindings are available",
                )
            )
        else:
            if result is None:
                detail = "GTK3 and gtk-layer-shell are required while the dock is enabled."
            else:
                detail = (
                    _last_line(result.stderr or result.stdout)
                    or "GTK3 and gtk-layer-shell are required while the dock is enabled."
                )
            results.append(
                _check(
                    "runtime.dock_tools",
                    "runtime",
                    "Dock runtime",
                    "GTK3 or gtk-layer-shell bindings are missing",
                    "error",
                    detail=detail,
                )
            )

    recording_packages = {
        "wf-recorder": "wf-recorder",
        "slurp": "slurp",
        "wl-copy": "wl-clipboard",
    }
    missing_tools = [
        name for name in recording_packages if shutil.which(name) is None
    ]
    if missing_tools:
        packages = " ".join(
            dict.fromkeys(recording_packages[name] for name in missing_tools)
        )
        results.append(
            _check(
                "runtime.recording_tools",
                "runtime",
                "Recording and screenshot tools",
                "Missing: " + ", ".join(missing_tools),
                "warn",
                detail=(
                    "Screen recording, region selection or clipboard copy "
                    "will not work until these are installed."
                ),
                command="sudo pacman -S --needed " + packages,
                fix_label="Install with pacman",
                fix_risk="needs_root",
            )
        )
    else:
        results.append(
            _check(
                "runtime.recording_tools",
                "runtime",
                "Recording and screenshot tools",
                "wf-recorder, slurp and wl-copy are available",
            )
        )

    zsh_dir = Path(
        os.environ.get("ZDOTDIR") or (ctx.home / ".config/zsh")
    ).expanduser()
    completion_target = zsh_dir / "completions/_peel"
    completion_source = REPO_DIR / "completions/_peel"
    if not completion_source.is_file():
        results.append(
            _check(
                "runtime.completion",
                "runtime",
                "Zsh completion",
                "Completion source is missing from the checkout",
                "warn",
                detail=str(completion_source),
            )
        )
    else:
        command = (
            f"ln -sf {shlex.quote(str(completion_source))} "
            f"{shlex.quote(str(completion_target))}"
        )
        if completion_target.is_symlink():
            try:
                points_at_source = (
                    completion_target.resolve()
                    == completion_source.resolve()
                )
            except OSError:
                points_at_source = False
            if points_at_source:
                results.append(
                    _check(
                        "runtime.completion",
                        "runtime",
                        "Zsh completion",
                        "Completion symlink points at this checkout",
                        detail=str(completion_target),
                    )
                )
            else:
                results.append(
                    _check(
                        "runtime.completion",
                        "runtime",
                        "Zsh completion",
                        "Completion symlink points somewhere else",
                        "warn",
                        detail=(
                            f"{completion_target} → "
                            f"{_safe_symlink_target(completion_target)}"
                        ),
                        command=command,
                        fix_label="Link completion",
                        fix_risk="manual",
                    )
                )
        elif completion_target.exists():
            results.append(
                _check(
                    "runtime.completion",
                    "runtime",
                    "Zsh completion",
                    "Completion path exists but is not a symlink",
                    "warn",
                    detail=str(completion_target),
                    command=command,
                    fix_label="Link completion",
                    fix_risk="manual",
                )
            )
        else:
            results.append(
                _check(
                    "runtime.completion",
                    "runtime",
                    "Zsh completion",
                    "Completion symlink is missing",
                    "warn",
                    detail=str(completion_target),
                    command=command,
                    fix_label="Link completion",
                    fix_risk="manual",
                )
            )

    if settings["wallpaper"]["auto_sync"]:
        source = assets.wallpaper_source(settings)
        if source is None:
            results.append(
                _check(
                    "runtime.wallpaper_input",
                    "runtime",
                    "Wallpaper source",
                    "No Variety wallpaper was found",
                    "warn",
                    detail=(
                        "Automatic sync waits for "
                        "~/.config/variety/wallpaper/wallpaper.jpg.txt "
                        "or wallpaper.jpg."
                    ),
                )
            )
        else:
            results.append(
                _check(
                    "runtime.wallpaper_input",
                    "runtime",
                    "Wallpaper source",
                    f"Wallpaper source: {source.name}",
                    detail=str(source),
                )
            )
    return results


def _safe_symlink_target(path: Path) -> str:
    try:
        return os.readlink(path)
    except OSError:
        return "unreadable link target"


# ---------------------------------------------------------------------------
# Config checks
# ---------------------------------------------------------------------------


def _peel_directories(dirs: TargetDirs) -> list[Path]:
    return [
        dirs.eww,
        dirs.mango,
        dirs.kitty,
        dirs.fuzzel,
        dirs.strata,
        dirs.yazi,
        dirs.nvim,
        dirs.copyq,
        dirs.swaync,
        dirs.dock,
        dirs.peel,
        dirs.kvantum,
        dirs.gtklock,
        dirs.themes,
        dirs.gtk4,
        dirs.systemd_user,
        dirs.runtime,
        dirs.runtime / "system",
        dirs.runtime / "wallpaper",
    ]


def _check_settings_file(ctx: _Context) -> CheckResult:
    path = ctx.settings_path
    if not path.exists():
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            "settings.json is missing",
            "error",
            detail=str(path),
        )
    if not path.is_file():
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            "settings path is not a regular file",
            "error",
            detail=str(path),
        )
    loaded, error = _load_settings_file(path)
    if error:
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            error,
            "error",
            detail=str(path),
        )
    if not os.access(path, os.W_OK):
        return _check(
            "config.settings_file",
            "config",
            "Peel settings file",
            "settings.json is not writable",
            "error",
            detail=str(path),
        )
    version = (loaded or {}).get("version", "?")
    return _check(
        "config.settings_file",
        "config",
        "Peel settings file",
        f"Valid settings (version {version})",
        detail=str(path),
    )


def _check_directories(dirs: TargetDirs) -> CheckResult:
    missing = [path for path in _peel_directories(dirs) if not path.is_dir()]
    if missing:
        return _check(
            "config.directories",
            "config",
            "Peel directories",
            f"{len(missing)} Peel config/runtime director"
            f"{'y is' if len(missing) == 1 else 'ies are'} missing",
            "warn",
            detail="\n".join(str(path) for path in missing),
            fix_id="fix_create_dirs",
        )
    return _check(
        "config.directories",
        "config",
        "Peel directories",
        "All Peel config and runtime directories exist",
    )


def _check_peel_config(ctx: _Context) -> CheckResult:
    path = ctx.dirs.peel / COMMANDS_CONFIG_FILE
    try:
        expected = peel_commands_config(ctx.settings)
    except Exception as exc:  # noqa: BLE001 - render failure is a real finding
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "Could not render expected config.toml",
            "error",
            detail=str(exc),
        )
    if not path.is_file():
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "config.toml is missing",
            "warn",
            detail=str(path),
            fix_id="fix_regenerate",
        )
    try:
        current = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "config.toml cannot be read",
            "error",
            detail=str(exc),
        )
    if current != expected:
        return _check(
            "config.peel_config",
            "config",
            "Peel command config",
            "config.toml does not match settings",
            "warn",
            detail=str(path),
            fix_id="fix_regenerate",
        )
    return _check(
        "config.peel_config",
        "config",
        "Peel command config",
        "config.toml matches settings",
        detail=str(path),
    )


def _file_differs(path: Path) -> tuple[str | None, str | None]:
    """Return (kind, message) where kind is 'missing' or 'mismatch'."""
    if not path.is_file():
        return "missing", None
    try:
        return "ok", path.read_text(encoding="utf-8")
    except OSError as exc:
        return "mismatch", str(exc)


def _check_generated_outputs(ctx: _Context) -> CheckResult:
    settings = ctx.settings
    dirs = ctx.dirs
    try:
        expected = outputs_mod.build_outputs(
            settings, dirs, revision=1700000000000
        )
    except Exception as exc:  # noqa: BLE001 - report render failure cleanly
        return _check(
            "config.generated_outputs",
            "config",
            "Generated outputs",
            "Could not render expected generated outputs",
            "error",
            detail=str(exc),
            fix_id="fix_regenerate",
        )

    paths = outputs_mod.generated_paths(dirs)
    skip = {"peel_commands"}
    if not settings["dock"]["enabled"]:
        skip.update({"dock_config", "dock_theme", "dock_service"})
    floorp = settings["apps"]["floorp"]
    if not floorp["enabled"] or dirs.floorp is None:
        skip.update({"floorp_css", "floorp_pages_css"})

    missing: list[str] = []
    mismatched: list[str] = []
    notes: list[str] = []
    checked = 0

    for key, path in paths.items():
        if key in skip or key not in expected:
            continue
        checked += 1
        label = _OUTPUT_LABELS.get(key, key)
        kind, actual = _file_differs(path)
        if kind == "missing":
            missing.append(label)
            continue
        if kind == "mismatch":
            mismatched.append(f"{label} ({actual})")
            continue
        want = expected[key]
        if key == "eww_settings":
            same = _normalize_revision_text(actual or "") == _normalize_revision_text(
                want
            )
        else:
            same = actual == want
        if not same:
            mismatched.append(label)

    if settings["apps"]["swaync"]["enabled"]:
        style_path = dirs.swaync / "style.css"
        try:
            style_block = swaync_style_block(settings)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"SwayNC style could not be rendered: {exc}")
        else:
            checked += 1
            if not style_path.is_file():
                missing.append("SwayNC style")
            else:
                try:
                    style_text = style_path.read_text(encoding="utf-8")
                except OSError as exc:
                    mismatched.append(f"SwayNC style ({exc})")
                else:
                    if style_block not in style_text:
                        mismatched.append("SwayNC style block")
        config_path = dirs.swaync / "config.json"
        checked += 1
        if not config_path.is_file():
            missing.append("SwayNC config")
        else:
            try:
                parsed = json.loads(config_path.read_text(encoding="utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError("not a JSON object")
                if parsed != swaync_config(settings, dict(parsed)):
                    mismatched.append("SwayNC config")
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                mismatched.append(f"SwayNC config ({exc})")

    if settings["apps"]["nvim"]["enabled"] and dirs.nvim.is_dir():
        nvim_paths = outputs_mod.neovim_paths(dirs)
        checked += 1
        colors_path = nvim_paths["nvim_colors"]
        if not colors_path.is_file():
            missing.append(_OUTPUT_LABELS["nvim_colors"])
        else:
            try:
                if colors_path.read_text(encoding="utf-8") != neovim_colorscheme(
                    settings
                ):
                    mismatched.append(_OUTPUT_LABELS["nvim_colors"])
            except OSError as exc:
                mismatched.append(f"{_OUTPUT_LABELS['nvim_colors']} ({exc})")
        checked += 1
        loader_path = nvim_paths["nvim_loader"]
        if not loader_path.is_file():
            missing.append(_OUTPUT_LABELS["nvim_loader"])

    if settings["apps"]["gtklock"]["enabled"]:
        try:
            gtklock_expected = {
                "gtklock_config": gtklock_config(settings, dirs),
                "gtklock_style": gtklock_style(settings, dirs),
                "gtklock_service": gtklock_service(),
            }
        except Exception as exc:  # noqa: BLE001
            notes.append(f"gtklock outputs could not be rendered: {exc}")
        else:
            for key, path in outputs_mod.gtklock_paths(dirs).items():
                checked += 1
                label = _OUTPUT_LABELS.get(key, key)
                kind, actual = _file_differs(path)
                if kind == "missing":
                    missing.append(label)
                elif kind == "mismatch":
                    mismatched.append(f"{label} ({actual})")
                elif actual != gtklock_expected[key]:
                    mismatched.append(label)

    gtk = settings["apps"]["gtk"]
    if gtk["enabled"] and gtk.get("generate", True):
        checked += 1
        target = outputs_mod.gtk_theme_dir(dirs)
        try:
            if not gtk_theme_is_current(settings, target):
                mismatched.append("GTK theme tree")
        except Exception as exc:  # noqa: BLE001 - missing libs/base
            mismatched.append("GTK theme tree")
            notes.append(f"GTK theme check failed: {exc}")

    if settings["apps"]["kvantum"]["enabled"]:
        checked += 1
        try:
            if not kvantum_theme_is_current(
                settings, outputs_mod.kvantum_theme_dir(dirs)
            ):
                mismatched.append("Kvantum theme")
        except Exception as exc:  # noqa: BLE001 - missing base theme
            mismatched.append("Kvantum theme")
            notes.append(f"Kvantum theme check failed: {exc}")
        checked += 1
        selector = outputs_mod.kvantum_selector_path(dirs)
        try:
            selector_text = selector.read_text(encoding="utf-8")
        except OSError:
            mismatched.append("Kvantum selector")
        else:
            if read_kvantum_theme(selector_text) != KVANTUM_THEME_NAME:
                mismatched.append("Kvantum selector")

    source = assets.wallpaper_source(settings)
    if source is not None:
        wallpaper_targets: list[tuple[str, Path]] = []
        if settings["apps"]["gtklock"]["enabled"]:
            wallpaper_targets.append(
                ("Lock wallpaper", dirs.runtime / "wallpaper/lock.jpg")
            )
        if settings["apps"]["sddm"]["enabled"]:
            wallpaper_targets.append(
                ("SDDM wallpaper", dirs.runtime / "system/sddm/background.jpg")
            )
        if settings["apps"]["limine"]["enabled"]:
            wallpaper_targets.append(
                ("Limine wallpaper", dirs.runtime / "system/limine/bg.jpg")
            )
        for label, path in wallpaper_targets:
            checked += 1
            try:
                if not path.is_file() or path.stat().st_size == 0:
                    missing.append(label)
            except OSError:
                missing.append(label)

    if missing or mismatched:
        lines: list[str] = []
        if missing:
            lines.append("Missing: " + ", ".join(missing))
        if mismatched:
            lines.append("Mismatched: " + ", ".join(mismatched))
        lines.extend(notes)
        return _check(
            "config.generated_outputs",
            "config",
            "Generated outputs",
            f"{len(missing)} missing, {len(mismatched)} mismatched",
            "warn",
            detail="\n".join(lines),
            fix_id="fix_regenerate",
        )
    detail = (
        f"Checked {checked} generated output(s)." + ("\n" + "\n".join(notes) if notes else "")
    )
    return _check(
        "config.generated_outputs",
        "config",
        "Generated outputs",
        "Generated outputs match settings",
        detail=detail,
    )


def _dirs_to_dict(dirs: TargetDirs) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for field in dataclasses.fields(dirs):
        value = getattr(dirs, field.name)
        values[field.name] = None if value is None else str(value)
    return values


_VALIDATION_CODE = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "from peelgen.schema import TargetDirs\n"
    "from peelui.integrations import validate_generated\n"
    "payload = json.loads(sys.stdin.read())\n"
    "kwargs = {\n"
    "    key: (None if value is None else Path(value))\n"
    "    for key, value in payload['dirs'].items()\n"
    "}\n"
    "print(json.dumps(validate_generated(TargetDirs(**kwargs), "
    "payload['settings'])))\n"
)


def _validate_generated_errors(
    settings: dict, dirs: TargetDirs
) -> tuple[list[str] | None, str | None]:
    try:
        from peelui.integrations import validate_generated  # type: ignore
    except Exception as exc:  # noqa: BLE001 - likely no GI in pipx Python
        direct_error = str(exc)
    else:
        try:
            return list(validate_generated(dirs, settings)), None
        except Exception as exc:  # noqa: BLE001
            return None, f"validation failed: {exc}"

    env = dict(os.environ)
    current = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(REPO_DIR) + (os.pathsep + current if current else "")
    )
    payload = json.dumps(
        {"settings": settings, "dirs": _dirs_to_dict(dirs)}
    )
    try:
        result = subprocess.run(
            [system_python(), "-c", _VALIDATION_CODE],
            input=payload,
            capture_output=True,
            text=True,
            timeout=90,
            env=env,
            cwd=str(REPO_DIR),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"validation could not run: {exc}"
    if result.returncode != 0:
        detail = _last_line(result.stderr or result.stdout) or f"exit {result.returncode}"
        return None, f"validation could not run: {detail} ({direct_error})"
    try:
        errors = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return None, f"validation returned invalid JSON: {exc}"
    if not isinstance(errors, list):
        return None, "validation returned an unexpected result"
    return [str(error) for error in errors], None


def _check_validation(ctx: _Context) -> CheckResult:
    errors, failure = _validate_generated_errors(ctx.settings, ctx.dirs)
    if failure is not None:
        return _check(
            "config.validation",
            "config",
            "Generated file validation",
            "Could not run generator validation",
            "unknown",
            detail=failure,
        )
    assert errors is not None
    if errors:
        return _check(
            "config.validation",
            "config",
            "Generated file validation",
            f"{len(errors)} validation error(s)",
            "error",
            detail="\n".join(errors),
        )
    return _check(
        "config.validation",
        "config",
        "Generated file validation",
        "Generated files pass validation",
    )


def _config_checks(ctx: _Context) -> list[CheckResult]:
    results = [
        _check_settings_file(ctx),
        _check_directories(ctx.dirs),
        _check_peel_config(ctx),
        _check_generated_outputs(ctx),
    ]
    if ctx.settings["apps"]["floorp"]["enabled"]:
        if ctx.dirs.floorp is None:
            results.append(
                _check(
                    "config.floorp_profile",
                    "config",
                    "Floorp profile",
                    "Floorp profile was not found",
                    "warn",
                    detail=(
                        "Launch Floorp once or set an explicit profile path "
                        "on the Apps page."
                    ),
                )
            )
        else:
            results.append(
                _check(
                    "config.floorp_profile",
                    "config",
                    "Floorp profile",
                    "Floorp profile resolved",
                    detail=str(ctx.dirs.floorp),
                )
            )
    results.append(_check_validation(ctx))
    return results


# ---------------------------------------------------------------------------
# Service checks
# ---------------------------------------------------------------------------


def _expected_units(settings: dict, dirs: TargetDirs) -> list[_ExpectedUnit]:
    runtime = ((settings.get("bar") or {}).get("runtime") or "eww")
    if runtime == "gtk":
        units = [
            _ExpectedUnit(
                name="peel-bar.service",
                unit_path=dirs.systemd_user / "peel-bar.service",
                title="GTK bar service",
                description="Generated unit that runs the experimental GTK bar",
            )
        ]
    else:
        units = [
            _ExpectedUnit(
                name="eww-bar.service",
                unit_path=dirs.systemd_user / "eww-bar.service",
                title="EWW bar service",
                description="Hand-written unit that supervises eww and the bar",
            )
        ]
    if settings["dock"]["enabled"]:
        units.append(
            _ExpectedUnit(
                name="peel-dock.service",
                unit_path=dirs.systemd_user / "peel-dock.service",
                title="Peel dock service",
                description="Runs the multi-monitor Peel dock",
            )
        )
    if settings["apps"]["gtklock"]["enabled"]:
        units.append(
            _ExpectedUnit(
                name="peel-lock.service",
                unit_path=dirs.systemd_user / "peel-lock.service",
                title="Lock bridge service",
                description="Bridges logind Lock to gtklock",
            )
        )
    if settings["wallpaper"]["auto_sync"]:
        units.append(
            _ExpectedUnit(
                name="peel-wallpaper.path",
                unit_path=dirs.systemd_user / "peel-wallpaper.path",
                title="Wallpaper sync watcher",
                description="Watches Variety wallpaper changes",
                companion=dirs.systemd_user / "peel-wallpaper.service",
            )
        )
    return units


def _unit_state(
    systemctl: str, unit: str
) -> tuple[dict[str, str] | None, str]:
    result = _run_tool(
        [
            systemctl,
            "--user",
            "show",
            "-p",
            "LoadState",
            "-p",
            "ActiveState",
            "-p",
            "SubState",
            "-p",
            "UnitFileState",
            unit,
        ],
        timeout=8,
    )
    if result is None:
        return None, "systemctl did not respond"
    if result.returncode != 0:
        return None, _last_line(result.stderr or result.stdout) or "systemctl show failed"
    state: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            state[key.strip()] = value.strip()
    if not state:
        return None, "systemctl returned no state"
    return state, ""


def _unit_slug(name: str) -> str:
    if name.endswith(".service"):
        return name[: -len(".service")]
    if name.endswith(".path"):
        return name[: -len(".path")]
    return name


def _service_checks(ctx: _Context) -> list[CheckResult]:
    systemctl = shutil.which("systemctl")
    results: list[CheckResult] = []
    if not systemctl:
        results.append(
            _check(
                "services.systemd",
                "services",
                "systemd user manager",
                "systemctl was not found on PATH",
                "unknown",
                detail="User services cannot be inspected without systemctl.",
            )
        )
    else:
        result = _run_tool([systemctl, "--user", "is-system-running"], timeout=6)
        if result is None:
            results.append(
                _check(
                    "services.systemd",
                    "services",
                    "systemd user manager",
                    "systemd user manager did not respond",
                    "unknown",
                    detail="systemctl --user is-system-running timed out",
                )
            )
        else:
            state = (result.stdout or "").strip()
            if result.returncode == 0 and state == "running":
                results.append(
                    _check(
                        "services.systemd",
                        "services",
                        "systemd user manager",
                        "systemd user manager is running",
                    )
                )
            elif state == "degraded":
                failed = _failed_user_units(systemctl)
                detail = "systemctl --user is-system-running reported degraded"
                if failed:
                    detail += "\nFailed: " + ", ".join(failed)
                results.append(
                    _check(
                        "services.systemd",
                        "services",
                        "systemd user manager",
                        "systemd user manager is degraded",
                        "warn",
                        detail=detail,
                    )
                )
            else:
                detail = _last_line(result.stderr or result.stdout) or state
                results.append(
                    _check(
                        "services.systemd",
                        "services",
                        "systemd user manager",
                        "systemd user manager is unavailable",
                        "unknown",
                        detail=detail or "User bus is not reachable",
                    )
                )

    for unit in _expected_units(ctx.settings, ctx.dirs):
        results.append(_service_unit_check(systemctl, unit))

    return results


def _failed_user_units(systemctl: str) -> list[str]:
    result = _run_tool(
        [systemctl, "--user", "--failed", "--no-legend", "--plain"], timeout=6
    )
    if result is None or result.returncode != 0:
        return []
    names: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if parts:
            names.append(parts[0])
    return names[:8]


def _service_unit_check(
    systemctl: str | None, unit: _ExpectedUnit
) -> CheckResult:
    check_id = "services." + _unit_slug(unit.name)
    if not unit.unit_path.is_file():
        generated = unit.name in (
            "peel-dock.service",
            "peel-lock.service",
            "peel-bar.service",
        )
        fix_id = "fix_regenerate" if generated else None
        if unit.name == "peel-wallpaper.path":
            detail = (
                "Enable automatic wallpaper sync on the Wallpaper page and "
                "press Apply."
            )
            fix_id = None
        elif unit.name == "eww-bar.service":
            detail = f"Expected unit file at {unit.unit_path}"
            fix_id = None
        else:
            detail = f"Expected unit file at {unit.unit_path}"
        return _check(
            check_id,
            "services",
            unit.title,
            "Unit file is missing",
            "warn",
            detail=detail,
            fix_id=fix_id,
        )

    if not systemctl:
        return _check(
            check_id,
            "services",
            unit.title,
            "Cannot inspect service without systemctl",
            "unknown",
            detail=str(unit.unit_path),
        )

    state, error = _unit_state(systemctl, unit.name)
    if state is None:
        return _check(
            check_id,
            "services",
            unit.title,
            "Could not query user service",
            "unknown",
            detail=error,
        )

    active = state.get("ActiveState", "unknown")
    sub = state.get("SubState", "")
    unit_file_state = state.get("UnitFileState", "unknown")
    load_state = state.get("LoadState", "unknown")
    enabled = unit_file_state == "enabled"
    running = active == "active"

    detail_lines = [
        f"Unit file: {unit.unit_path}",
        (
            f"LoadState={load_state}, ActiveState={active}"
            + (f" ({sub})" if sub else "")
            + f", UnitFileState={unit_file_state}"
        ),
    ]
    companion_missing = False
    if unit.companion is not None and not unit.companion.is_file():
        companion_missing = True
        detail_lines.append(f"Companion unit is missing: {unit.companion}")

    if companion_missing:
        return _check(
            check_id,
            "services",
            unit.title,
            "Path unit exists but its companion unit is missing",
            "warn",
            detail="\n".join(detail_lines),
            fix_id="fix_regenerate",
        )

    if load_state != "loaded":
        return _check(
            check_id,
            "services",
            unit.title,
            f"Unit is not loaded ({load_state})",
            "error",
            detail="\n".join(detail_lines),
            fix_id="fix_services",
        )

    if enabled and running:
        return _check(
            check_id,
            "services",
            unit.title,
            "enabled, active",
            detail="\n".join(detail_lines),
        )

    fix_id = "fix_services"
    if active == "failed":
        status = "error"
        summary = "failed"
    elif running and not enabled:
        status = "warn"
        summary = "active but not enabled"
    elif enabled and not running:
        status = "warn"
        summary = f"enabled but {active}"
    else:
        status = "warn"
        summary = f"{active}, not enabled"
    return _check(
        check_id,
        "services",
        unit.title,
        summary,
        status,
        detail="\n".join(detail_lines),
        fix_id=fix_id,
    )


# ---------------------------------------------------------------------------
# System integration checks
# ---------------------------------------------------------------------------


def _system_checks(ctx: _Context) -> list[CheckResult]:
    settings = ctx.settings
    dirs = ctx.dirs
    results: list[CheckResult] = []

    helper_issues: list[str] = []
    if not HELPER_PATH.is_file():
        helper_issues.append(f"Helper missing: {HELPER_PATH}")
    elif not os.access(HELPER_PATH, os.X_OK):
        helper_issues.append(f"Helper is not executable: {HELPER_PATH}")
    for unit in (SYSTEM_SYNC_PATH_UNIT, SYSTEM_SYNC_SERVICE_UNIT):
        if not unit.is_file():
            helper_issues.append(f"Unit missing: {unit}")
    install_command = (
        f"sudo {shlex.quote(str(REPO_DIR / 'system/install-root-helper.sh'))}"
    )
    if helper_issues:
        results.append(
            _check(
                "system.root_helper",
                "system",
                "Root sync helper",
                "Root helper is not fully installed",
                "warn",
                detail="\n".join(helper_issues),
                command=install_command,
                fix_label="Install root helper",
                fix_risk="needs_root",
            )
        )
    else:
        results.append(
            _check(
                "system.root_helper",
                "system",
                "Root sync helper",
                "Root helper and units are installed",
                detail=str(HELPER_PATH),
            )
        )

    results.append(_check_sync_status(ctx))

    results.append(_check_stage(ctx, settings, dirs))

    helper_source = (
        HELPER_PATH
        if HELPER_PATH.is_file()
        else REPO_DIR / "system/peel-system-sync.py"
    )
    try:
        source_text = helper_source.read_text(encoding="utf-8")
    except OSError as exc:
        results.append(
            _check(
                "system.home_assumptions",
                "system",
                "Root helper account mapping",
                "Could not read root helper source",
                "unknown",
                detail=str(exc),
            )
        )
    else:
        user_match = re.search(
            r'^TARGET_USER\s*=\s*["\']([^"\']+)["\']', source_text, re.M
        )
        home_match = re.search(
            r'^TARGET_HOME\s*=\s*Path\(\s*["\']([^"\']+)["\']\s*\)',
            source_text,
            re.M,
        )
        target_user = user_match.group(1) if user_match else None
        target_home = home_match.group(1) if home_match else None
        current_user = _current_user()
        current_home = str(ctx.home)
        if target_user is None or target_home is None:
            results.append(
                _check(
                    "system.home_assumptions",
                    "system",
                    "Root helper account mapping",
                    "Could not parse root helper account paths",
                    "unknown",
                    detail=str(helper_source),
                )
            )
        elif target_user != current_user or target_home != current_home:
            results.append(
                _check(
                    "system.home_assumptions",
                    "system",
                    "Root helper account mapping",
                    "Root helper paths do not match this account",
                    "warn",
                    detail=(
                        f"Helper targets user {target_user!r} at {target_home}; "
                        f"this account is {current_user!r} at {current_home}.\n"
                        f"Update system/peel-system-sync.py before reinstalling."
                    ),
                )
            )
        else:
            results.append(
                _check(
                    "system.home_assumptions",
                    "system",
                    "Root helper account mapping",
                    f"Targets {target_user} at {target_home}",
                    detail=str(helper_source),
                )
            )

    key_path = ctx.home / ".config/chezmoi/key.txt"
    if not key_path.exists():
        results.append(
            _check(
                "system.age_key",
                "system",
                "Chezmoi age key",
                "No key file found",
                "warn",
                detail=(
                    f"{key_path}\nEncrypted dotfiles cannot be decrypted "
                    "until the key is restored."
                ),
            )
        )
    elif not key_path.is_file():
        results.append(
            _check(
                "system.age_key",
                "system",
                "Chezmoi age key",
                "Key path is not a regular file",
                "error",
                detail=str(key_path),
            )
        )
    else:
        try:
            mode = stat.S_IMODE(key_path.stat().st_mode)
        except OSError as exc:
            results.append(
                _check(
                    "system.age_key",
                    "system",
                    "Chezmoi age key",
                    "Could not inspect key permissions",
                    "unknown",
                    detail=str(exc),
                )
            )
        else:
            if mode & 0o077:
                results.append(
                    _check(
                        "system.age_key",
                        "system",
                        "Chezmoi age key",
                        f"Permissions are too open ({mode:o})",
                        "error",
                        detail=str(key_path),
                        fix_id="fix_age_key_perms",
                    )
                )
            else:
                results.append(
                    _check(
                        "system.age_key",
                        "system",
                        "Chezmoi age key",
                        f"Permissions are restricted ({mode:o})",
                        detail=str(key_path),
                    )
                )
    return results


def _current_user() -> str:
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_name
    except Exception:  # noqa: BLE001
        return os.environ.get("USER", "")


def _check_sync_status(ctx: _Context) -> CheckResult:
    manifest_path = ctx.dirs.runtime / "system/manifest.json"
    manifest_revision: int | None = None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(manifest, dict) and isinstance(manifest.get("revision"), int):
            manifest_revision = manifest["revision"]
    except (OSError, json.JSONDecodeError):
        pass

    if not SYSTEM_STATUS_FILE.is_file():
        if HELPER_PATH.is_file():
            return _check(
                "system.sync_status",
                "system",
                "Root sync result",
                "No root sync report yet",
                "warn",
                detail=str(SYSTEM_STATUS_FILE),
                command="sudo systemctl start peel-system-sync.service",
                fix_label="Run root sync now",
                fix_risk="needs_root",
            )
        return _check(
            "system.sync_status",
            "system",
            "Root sync result",
            "No root sync report yet",
            "warn",
            detail="Install the root helper, then apply once.",
        )
    try:
        data = json.loads(SYSTEM_STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _check(
            "system.sync_status",
            "system",
            "Root sync result",
            "Root sync report is unreadable",
            "warn",
            detail=str(exc),
        )
    if not isinstance(data, dict):
        return _check(
            "system.sync_status",
            "system",
            "Root sync result",
            "Root sync report has unexpected content",
            "warn",
            detail=str(SYSTEM_STATUS_FILE),
        )

    errors = data.get("errors")
    error_lines = (
        [str(item) for item in errors] if isinstance(errors, list) else []
    )
    revision = data.get("revision")
    detail_lines = [f"Report: {SYSTEM_STATUS_FILE}"]
    if revision is not None:
        detail_lines.append(f"Applied revision: {revision}")
    if manifest_revision is not None:
        detail_lines.append(f"Staged revision: {manifest_revision}")
    if error_lines:
        detail_lines.extend(error_lines[:10])
        return _check(
            "system.sync_status",
            "system",
            "Root sync result",
            f"Last root sync reported {len(error_lines)} error(s)",
            "error",
            detail="\n".join(detail_lines),
            command="sudo systemctl start peel-system-sync.service",
            fix_label="Retry root sync",
            fix_risk="needs_root",
        )
    if (
        isinstance(revision, int)
        and manifest_revision is not None
        and revision != manifest_revision
    ):
        return _check(
            "system.sync_status",
            "system",
            "Root sync result",
            "Staged revision is newer than the last root sync",
            "warn",
            detail="\n".join(detail_lines),
            command="sudo systemctl start peel-system-sync.service",
            fix_label="Run root sync now",
            fix_risk="needs_root",
        )
    return _check(
        "system.sync_status",
        "system",
        "Root sync result",
        "Last root sync completed without errors",
        detail="\n".join(detail_lines),
    )


def _check_stage(
    ctx: _Context, settings: dict, dirs: TargetDirs
) -> CheckResult:
    stage = dirs.runtime / "system"
    stage_paths = outputs_mod.system_stage_paths(dirs)
    sddm_enabled = bool(settings["apps"]["sddm"]["enabled"])
    limine_enabled = bool(settings["apps"]["limine"]["enabled"])
    if not stage.exists() and not (sddm_enabled or limine_enabled):
        return _check(
            "system.staged_files",
            "system",
            "System stage",
            "System staging is not used (SDDM and Limine are disabled)",
        )
    if not stage.is_dir():
        return _check(
            "system.staged_files",
            "system",
            "System stage",
            "System stage directory is missing",
            "warn",
            detail=str(stage),
            fix_id="fix_regenerate",
        )

    expected: list[Path] = []
    if sddm_enabled:
        expected.extend(
            [stage_paths["sddm_conf"], stage_paths["sddm_metadata"]]
        )
    if limine_enabled:
        expected.append(stage_paths["limine_keys"])
    expected.append(stage_paths["manifest"])
    missing = [str(path) for path in expected if not path.is_file()]

    security: list[str] = []
    uid = os.getuid()
    try:
        paths_to_check = [stage]
        for root, dirnames, filenames in os.walk(stage):
            root_path = Path(root)
            for name in list(dirnames) + list(filenames):
                paths_to_check.append(root_path / name)
        for path in paths_to_check:
            try:
                info = os.lstat(path)
            except OSError as exc:
                security.append(f"cannot inspect {path}: {exc}")
                continue
            if stat.S_ISLNK(info.st_mode):
                security.append(f"symlink in stage: {path}")
            if info.st_uid != uid:
                security.append(f"not owned by current user: {path}")
            if info.st_mode & 0o022:
                security.append(
                    f"group/world writable ({stat.S_IMODE(info.st_mode):o}): {path}"
                )
    except OSError as exc:
        security.append(f"cannot inspect stage: {exc}")

    if missing or security:
        lines: list[str] = []
        if missing:
            lines.append("Missing: " + ", ".join(missing))
        lines.extend(security[:20])
        if len(security) > 20:
            lines.append(f"... and {len(security) - 20} more permission issue(s)")
        status = "error" if security else "warn"
        fix_id = "fix_regenerate" if missing else None
        command = ""
        fix_label = ""
        fix_risk = ""
        if security:
            command = f"chmod -R go-w {shlex.quote(str(stage))}"
            fix_label = "Tighten stage permissions"
            fix_risk = "manual"
        return _check(
            "system.staged_files",
            "system",
            "System stage",
            (
                f"{len(missing)} missing, {len(security)} permission issue(s)"
                if security
                else f"{len(missing)} staged file(s) missing"
            ),
            status,
            detail="\n".join(lines),
            fix_id=fix_id,
            command=command,
            fix_label=fix_label,
            fix_risk=fix_risk,
        )
    return _check(
        "system.staged_files",
        "system",
        "System stage",
        "Staged system files are complete and private",
        detail=str(stage),
    )


# ---------------------------------------------------------------------------
# Environment, fonts and dotfiles checks
# ---------------------------------------------------------------------------


def _wayland_socket(home: Path) -> Path:
    del home
    runtime = Path(
        os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    )
    display = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
    candidate = Path(display)
    return candidate if candidate.is_absolute() else runtime / display


def _environment_checks(ctx: _Context) -> list[CheckResult]:
    results: list[CheckResult] = []
    socket_path = _wayland_socket(ctx.home)
    is_socket = False
    try:
        is_socket = stat.S_ISSOCK(socket_path.stat().st_mode)
    except OSError:
        is_socket = False
    if is_socket:
        results.append(
            _check(
                "environment.wayland",
                "environment",
                "Wayland session",
                f"Wayland socket {socket_path.name} is available",
                detail=str(socket_path),
            )
        )
    else:
        results.append(
            _check(
                "environment.wayland",
                "environment",
                "Wayland session",
                "Wayland socket was not found",
                "warn",
                detail=(
                    f"{socket_path}\nOnly needed while a graphical session "
                    "is running."
                ),
            )
        )

    mmsg = shutil.which("mmsg")
    if mmsg:
        if not is_socket:
            results.append(
                _check(
                    "environment.compositor",
                    "environment",
                    "Mango compositor",
                    "No Wayland socket to query",
                    "unknown",
                    detail=f"mmsg is installed at {mmsg}",
                )
            )
        else:
            result = _run_tool([mmsg, "get", "focusing-client"], timeout=5)
            if result is None:
                results.append(
                    _check(
                        "environment.compositor",
                        "environment",
                        "Mango compositor",
                        "mmsg did not respond",
                        "unknown",
                        detail=mmsg,
                    )
                )
            elif result.returncode == 0:
                results.append(
                    _check(
                        "environment.compositor",
                        "environment",
                        "Mango compositor",
                        "mmsg can query the compositor",
                        detail=mmsg,
                    )
                )
            else:
                results.append(
                    _check(
                        "environment.compositor",
                        "environment",
                        "Mango compositor",
                        "mmsg could not query the compositor",
                        "warn",
                        detail=_last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}",
                    )
                )

    wf = shutil.which("wf-recorder")
    if wf:
        if not is_socket:
            results.append(
                _check(
                    "environment.recording_outputs",
                    "environment",
                    "Recording outputs",
                    "No Wayland socket to list outputs",
                    "unknown",
                    detail=wf,
                )
            )
        else:
            result = _run_tool([wf, "-L"], timeout=6)
            if result is not None and result.returncode == 0:
                lines = [
                    line.strip()
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                if lines:
                    results.append(
                        _check(
                            "environment.recording_outputs",
                            "environment",
                            "Recording outputs",
                            f"wf-recorder sees {len(lines)} output(s)",
                            detail="\n".join(lines[:12]),
                        )
                    )
                else:
                    results.append(
                        _check(
                            "environment.recording_outputs",
                            "environment",
                            "Recording outputs",
                            "wf-recorder sees no outputs",
                            "warn",
                        )
                    )
            else:
                detail = (
                    "wf-recorder -L timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                results.append(
                    _check(
                        "environment.recording_outputs",
                        "environment",
                        "Recording outputs",
                        "wf-recorder -L failed",
                        "warn",
                        detail=detail,
                    )
                )
    return results


def _configured_font_families(settings: dict) -> list[str]:
    apps = settings.get("apps") or {}
    families: list[str] = []

    def add(value: object) -> None:
        if not isinstance(value, str):
            return
        family = value.strip()
        if family and family not in families:
            families.append(family)

    kitty = apps.get("kitty") or {}
    add(kitty.get("font_family"))

    fuzzel_font = (apps.get("fuzzel") or {}).get("font")
    if isinstance(fuzzel_font, str):
        for piece in fuzzel_font.split(","):
            add(piece.split(":", 1)[0].strip())

    gtk_font = (apps.get("gtk") or {}).get("font")
    if isinstance(gtk_font, str):
        family = re.sub(r"\s+\d+(?:\.\d+)?\s*$", "", gtk_font.strip())
        add(family)
    return families


def _fonts_check(settings: dict) -> CheckResult:
    families = _configured_font_families(settings)
    if not families:
        return _check(
            "fonts.configured",
            "fonts",
            "Configured fonts",
            "No font families are configured",
        )
    fc_match = shutil.which("fc-match")
    if not fc_match:
        return _check(
            "fonts.configured",
            "fonts",
            "Configured fonts",
            "fc-match was not found on PATH",
            "unknown",
            detail="Install fontconfig to verify configured font families.",
        )
    fallbacks: list[str] = []
    for family in families:
        result = _run_tool(
            [fc_match, "-f", "%{family}\n", family], timeout=5
        )
        if result is None or result.returncode != 0 or not result.stdout.strip():
            fallbacks.append(f"{family}: fc-match failed")
            continue
        matched = result.stdout.strip().splitlines()[0].strip()
        if family.casefold() not in matched.casefold():
            fallbacks.append(f"{family} → {matched}")
    if fallbacks:
        return _check(
            "fonts.configured",
            "fonts",
            "Configured fonts",
            f"{len(fallbacks)} configured font(s) fall back",
            "warn",
            detail="\n".join(fallbacks),
        )
    return _check(
        "fonts.configured",
        "fonts",
        "Configured fonts",
        "All configured font families resolve",
        detail=", ".join(families),
    )


def _dotfiles_checks(ctx: _Context) -> list[CheckResult]:
    results: list[CheckResult] = []
    source = ctx.home / ".local/share/chezmoi"
    if not source.is_dir():
        results.append(
            _check(
                "dotfiles.source",
                "dotfiles",
                "Chezmoi source",
                "Chezmoi source tree was not found",
                "warn",
                detail=str(source),
                command=(
                    "git clone https://github.com/AhmedHalim96/dotfiles.git "
                    + shlex.quote(str(source))
                ),
                fix_label="Clone dotfiles repository",
                fix_risk="manual",
            )
        )
    else:
        detail = str(source)
        git = shutil.which("git")
        if git and (source / ".git").exists():
            result = _run_tool(
                [git, "-C", str(source), "rev-parse", "--short", "HEAD"],
                timeout=5,
            )
            if result is not None and result.returncode == 0:
                detail += f"\nHEAD {result.stdout.strip()}"
        results.append(
            _check(
                "dotfiles.source",
                "dotfiles",
                "Chezmoi source",
                "Chezmoi source tree is present",
                detail=detail,
            )
        )

    chezmoi = shutil.which("chezmoi")
    if not chezmoi:
        results.append(
            _check(
                "dotfiles.status",
                "dotfiles",
                "Chezmoi status",
                "chezmoi was not found on PATH",
                "warn",
                detail="Install chezmoi to compare the home directory with the source tree.",
                command="sudo pacman -S --needed chezmoi",
                fix_label="Install chezmoi",
                fix_risk="needs_root",
            )
        )
    elif not source.is_dir():
        results.append(
            _check(
                "dotfiles.status",
                "dotfiles",
                "Chezmoi status",
                "Skipped because the source tree is missing",
                "unknown",
                detail=str(source),
            )
        )
    else:
        result = _run_tool([chezmoi, "status"], timeout=12)
        if result is None:
            results.append(
                _check(
                    "dotfiles.status",
                    "dotfiles",
                    "Chezmoi status",
                    "chezmoi status timed out",
                    "unknown",
                )
            )
        elif result.returncode != 0:
            results.append(
                _check(
                    "dotfiles.status",
                    "dotfiles",
                    "Chezmoi status",
                    "chezmoi status failed",
                    "unknown",
                    detail=_last_line(result.stderr or result.stdout)
                    or f"exit {result.returncode}",
                )
            )
        else:
            lines = [
                line for line in result.stdout.splitlines() if line.strip()
            ]
            if lines:
                shown = lines[:20]
                detail = "\n".join(shown)
                if len(lines) > len(shown):
                    detail += f"\n... and {len(lines) - len(shown)} more"
                results.append(
                    _check(
                        "dotfiles.status",
                        "dotfiles",
                        "Chezmoi status",
                        f"{len(lines)} file(s) differ from chezmoi source",
                        "warn",
                        detail=detail,
                        fix_id="fix_chezmoi_to_repo",
                    )
                )
            else:
                results.append(
                    _check(
                        "dotfiles.status",
                        "dotfiles",
                        "Chezmoi status",
                        "No pending chezmoi changes",
                        fix_id="fix_chezmoi_from_repo",
                    )
                )
    return results


# ---------------------------------------------------------------------------
# Public API: checks
# ---------------------------------------------------------------------------


def run_checks(
    settings_path: Path | str | None = None,
    settings: dict | None = None,
    dirs: TargetDirs | None = None,
    *,
    home: Path | str | None = None,
) -> list[CheckResult]:
    """Run every read-only check and return a deterministically ordered list."""
    ctx = _make_context(settings_path, settings, dirs, home)
    results: list[CheckResult] = []
    results.extend(_runtime_checks(ctx))
    results.extend(_config_checks(ctx))
    results.extend(_service_checks(ctx))
    results.extend(_system_checks(ctx))
    results.extend(_environment_checks(ctx))
    results.append(_fonts_check(ctx.settings))
    results.extend(_dotfiles_checks(ctx))
    return results


def summarize(checks: list[CheckResult]) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for item in checks:
        counts[item.status] = counts.get(item.status, 0) + 1
    counts["total"] = len(checks)
    return counts


def overall_status(checks: list[CheckResult]) -> str:
    counts = summarize(checks)
    if counts.get("error"):
        return "error"
    if counts.get("warn") or counts.get("unknown"):
        return "warn"
    return "ok"


# ---------------------------------------------------------------------------
# Public API: fixes
# ---------------------------------------------------------------------------


def _fix_create_dirs(ctx: _Context) -> FixResult:
    fix_id = "fix_create_dirs"
    changed: list[str] = []
    errors: list[str] = []
    for directory in _peel_directories(ctx.dirs):
        if directory.is_dir():
            continue
        try:
            directory.mkdir(parents=True, exist_ok=True)
            changed.append(str(directory))
        except OSError as exc:
            errors.append(f"{directory}: {exc}")
    if errors:
        return FixResult(
            fix_id,
            False,
            f"Could not create {len(errors)} director"
            f"{'y' if len(errors) == 1 else 'ies'}: " + "; ".join(errors),
            changed,
            FIXES[fix_id]["risk"],
        )
    message = (
        f"Created {len(changed)} director"
        f"{'y' if len(changed) == 1 else 'ies'}"
        if changed
        else "All Peel directories already exist"
    )
    return FixResult(fix_id, True, message, changed, FIXES[fix_id]["risk"])


def _fix_age_key_perms(ctx: _Context) -> FixResult:
    fix_id = "fix_age_key_perms"
    path = ctx.home / ".config/chezmoi/key.txt"
    if not path.exists():
        return FixResult(
            fix_id,
            False,
            f"Key file does not exist: {path}",
            [],
            FIXES[fix_id]["risk"],
        )
    if not path.is_file():
        return FixResult(
            fix_id,
            False,
            f"Key path is not a regular file: {path}",
            [],
            FIXES[fix_id]["risk"],
        )
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode == 0o600:
            return FixResult(
                fix_id,
                True,
                f"{path} already has permissions 600",
                [],
                FIXES[fix_id]["risk"],
            )
        os.chmod(path, 0o600)
        new_mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        return FixResult(
            fix_id,
            False,
            f"Could not change permissions on {path}: {exc}",
            [],
            FIXES[fix_id]["risk"],
        )
    if new_mode != 0o600:
        return FixResult(
            fix_id,
            False,
            f"Permissions on {path} are still {new_mode:o}",
            [],
            FIXES[fix_id]["risk"],
        )
    return FixResult(
        fix_id,
        True,
        f"Set {path} permissions from {mode:o} to 600",
        [f"{path} ({mode:o} -> 600)"],
        FIXES[fix_id]["risk"],
    )


def _fix_services(ctx: _Context) -> FixResult:
    fix_id = "fix_services"
    if not ctx.settings_valid:
        return FixResult(
            fix_id,
            False,
            "Refusing to change services while settings.json is invalid: "
            + (ctx.settings_error or "unknown error"),
            [],
            FIXES[fix_id]["risk"],
        )
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return FixResult(
            fix_id,
            False,
            "systemctl was not found on PATH",
            [],
            FIXES[fix_id]["risk"],
        )
    units = _expected_units(ctx.settings, ctx.dirs)
    changed: list[str] = []
    errors: list[str] = []
    pending: list[tuple[_ExpectedUnit, dict[str, str]]] = []
    for unit in units:
        if not unit.unit_path.is_file():
            errors.append(f"{unit.name}: unit file is missing")
            continue
        state, error = _unit_state(systemctl, unit.name)
        if state is None:
            errors.append(f"{unit.name}: {error}")
            continue
        needs_enable = state.get("UnitFileState") != "enabled"
        needs_start = state.get("ActiveState") != "active"
        if needs_enable or needs_start:
            pending.append((unit, state))
    runtime = ((ctx.settings.get("bar") or {}).get("runtime") or "eww")
    other_unit = "peel-bar.service" if runtime == "eww" else "eww-bar.service"
    conflict_state: dict[str, str] | None = None
    if (ctx.dirs.systemd_user / other_unit).is_file():
        state, error = _unit_state(systemctl, other_unit)
        if state is None:
            errors.append(f"{other_unit}: {error}")
        elif (
            state.get("UnitFileState") == "enabled"
            or state.get("ActiveState") == "active"
        ):
            conflict_state = state
    if not pending and conflict_state is None:
        if errors:
            return FixResult(
                fix_id,
                False,
                "; ".join(errors),
                changed,
                FIXES[fix_id]["risk"],
            )
        return FixResult(
            fix_id,
            True,
            "Expected user services are already enabled and active",
            changed,
            FIXES[fix_id]["risk"],
        )

    reload_result = _run_tool(
        [systemctl, "--user", "daemon-reload"], timeout=15
    )
    if reload_result is None or reload_result.returncode != 0:
        detail = (
            "daemon-reload timed out"
            if reload_result is None
            else (
                _last_line(reload_result.stderr or reload_result.stdout)
                or f"exit {reload_result.returncode}"
            )
        )
        errors.append(f"daemon-reload failed: {detail}")
        return FixResult(
            fix_id,
            False,
            "; ".join(errors),
            changed,
            FIXES[fix_id]["risk"],
        )
    changed.append("systemd user units reloaded")

    if conflict_state is not None:
        if conflict_state.get("ActiveState") == "active":
            result = _run_tool(
                [systemctl, "--user", "stop", other_unit], timeout=20
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"stop {other_unit}: {detail}")
            else:
                changed.append(f"stopped {other_unit}")
        if conflict_state.get("UnitFileState") == "enabled":
            result = _run_tool(
                [systemctl, "--user", "disable", other_unit], timeout=15
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"disable {other_unit}: {detail}")
            else:
                changed.append(f"disabled {other_unit}")

    for unit, state in pending:
        if state.get("UnitFileState") != "enabled":
            result = _run_tool(
                [systemctl, "--user", "enable", unit.name], timeout=15
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"enable {unit.name}: {detail}")
            else:
                changed.append(f"enabled {unit.name}")
        if state.get("ActiveState") != "active":
            if state.get("ActiveState") == "failed":
                _run_tool(
                    [systemctl, "--user", "reset-failed", unit.name],
                    timeout=10,
                )
                action = "restart"
            else:
                action = "start"
            result = _run_tool(
                [systemctl, "--user", action, unit.name], timeout=20
            )
            if result is None or result.returncode != 0:
                detail = (
                    "timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                errors.append(f"{action} {unit.name}: {detail}")
            else:
                changed.append(f"{action}ed {unit.name}")

    if errors:
        return FixResult(
            fix_id,
            False,
            "; ".join(errors),
            changed,
            FIXES[fix_id]["risk"],
        )
    updated = len(pending) + (1 if conflict_state is not None else 0)
    return FixResult(
        fix_id,
        True,
        f"Updated {updated} user service(s)",
        changed,
        FIXES[fix_id]["risk"],
    )


def _wallpaper_unit_contents() -> dict[str, str]:
    service = "\n".join(
        [
            "[Unit]",
            "Description=Apply Variety wallpaper colours to Peel Settings",
            "",
            "[Service]",
            "Type=oneshot",
            "KillMode=process",
            "TimeoutStartSec=180",
            "ExecStart=%h/.local/bin/peel-settings --sync-wallpaper",
            "",
        ]
    )
    path = "\n".join(
        [
            "[Unit]",
            "Description=Watch Variety wallpaper changes for Peel Settings",
            "",
            "[Path]",
            "PathChanged=%h/.config/variety/wallpaper/wallpaper.jpg.txt",
            "Unit=peel-wallpaper.service",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )
    return {"peel-wallpaper.service": service, "peel-wallpaper.path": path}


def _install_wallpaper_units(dirs: TargetDirs) -> list[Path]:
    written: list[Path] = []
    for name, content in _wallpaper_unit_contents().items():
        path = dirs.systemd_user / name
        try:
            if path.read_text(encoding="utf-8") == content:
                continue
        except OSError:
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written


def _fix_regenerate(ctx: _Context) -> FixResult:
    fix_id = "fix_regenerate"
    if not ctx.settings_valid:
        return FixResult(
            fix_id,
            False,
            "Refusing to regenerate with an invalid settings.json: "
            + (ctx.settings_error or "unknown error"),
            [],
            FIXES[fix_id]["risk"],
        )
    revision = int(time.time() * 1000)
    service_changes: list[str] = []
    service_errors: list[str] = []
    try:
        written, hooks = outputs_mod.generate(
            ctx.settings, ctx.dirs, revision, install_hooks_too=True
        )
        written = list(written)
        wallpaper_units = (
            _install_wallpaper_units(ctx.dirs)
            if ctx.settings["wallpaper"]["auto_sync"]
            else []
        )
        written.extend(wallpaper_units)
    except Exception as exc:  # noqa: BLE001 - report generator failure cleanly
        return FixResult(
            fix_id,
            False,
            f"Generator failed: {exc}",
            [],
            FIXES[fix_id]["risk"],
        )
    if wallpaper_units:
        systemctl = shutil.which("systemctl")
        if systemctl:
            for args, label in (
                (["daemon-reload"], "systemd user units reloaded"),
                (["enable", "peel-wallpaper.path"], "enabled peel-wallpaper.path"),
                (["start", "peel-wallpaper.path"], "started peel-wallpaper.path"),
            ):
                result = _run_tool([systemctl, "--user", *args], timeout=15)
                if result is not None and result.returncode == 0:
                    service_changes.append(label)
                else:
                    detail = (
                        "timed out"
                        if result is None
                        else (
                            _last_line(result.stderr or result.stdout)
                            or f"exit {result.returncode}"
                        )
                    )
                    service_errors.append(f"{' '.join(args)}: {detail}")
    changed = [str(path) for path in written]
    changed.extend(f"hook: {hook}" for hook in hooks)
    changed.extend(service_changes)
    message = (
        f"Regenerated {len(written)} file(s)"
        + (f" and updated {len(hooks)} hook(s)" if hooks else "")
    )
    if service_errors:
        return FixResult(
            fix_id,
            False,
            message + "; wallpaper unit activation failed: " + "; ".join(service_errors),
            changed,
            FIXES[fix_id]["risk"],
        )
    try:
        ready = outputs_mod.commit_system_stage(ctx.dirs, revision)
    except Exception as exc:  # noqa: BLE001 - report stage failure separately
        return FixResult(
            fix_id,
            False,
            f"{message}, but staging failed: {exc}",
            changed,
            FIXES[fix_id]["risk"],
        )
    changed.append(str(ready))
    return FixResult(
        fix_id,
        True,
        message,
        changed,
        FIXES[fix_id]["risk"],
    )


def _chezmoi_source(ctx: _Context) -> tuple[Path, str | None]:
    source = ctx.home / ".local/share/chezmoi"
    if not source.is_dir():
        return source, f"Chezmoi source tree was not found: {source}"
    return source, None


def _output_changes(result: subprocess.CompletedProcess) -> list[str]:
    output_lines = [
        line.strip()
        for line in (result.stdout + "\n" + result.stderr).splitlines()
        if line.strip()
    ]
    changed = output_lines[:20]
    if len(output_lines) > len(changed):
        changed.append(f"... and {len(output_lines) - len(changed)} more line(s)")
    return changed


def _fix_chezmoi_from_repo(ctx: _Context) -> FixResult:
    fix_id = "fix_chezmoi_from_repo"
    risk = FIXES[fix_id]["risk"]
    chezmoi = shutil.which("chezmoi")
    if not chezmoi:
        return FixResult(fix_id, False, "chezmoi was not found on PATH", [], risk)
    source, error = _chezmoi_source(ctx)
    if error:
        return FixResult(fix_id, False, error, [], risk)
    result = _run_tool([chezmoi, "update", "--force"], timeout=180)
    if result is None:
        return FixResult(fix_id, False, "chezmoi update timed out", [], risk)
    changed = _output_changes(result)
    if result.returncode != 0:
        detail = (
            _last_line(result.stderr or result.stdout)
            or f"exit {result.returncode}"
        )
        return FixResult(
            fix_id,
            False,
            f"chezmoi update failed: {detail}",
            changed,
            risk,
        )
    message = (
        "Synced dotfiles from the chezmoi repository"
        if changed
        else "Dotfiles are already up to date"
    )
    return FixResult(fix_id, True, message, changed, risk)


def _fix_chezmoi_to_repo(ctx: _Context) -> FixResult:
    fix_id = "fix_chezmoi_to_repo"
    risk = FIXES[fix_id]["risk"]
    source, error = _chezmoi_source(ctx)
    if error:
        return FixResult(fix_id, False, error, [], risk)
    if not shutil.which("chezmoi"):
        return FixResult(fix_id, False, "chezmoi was not found on PATH", [], risk)
    script = ctx.home / ".local/bin/chezmoi-sync"
    if not script.is_file():
        found = shutil.which("chezmoi-sync")
        if not found:
            return FixResult(
                fix_id,
                False,
                f"chezmoi-sync script was not found at {script}",
                [],
                risk,
            )
        script = Path(found)
    if not os.access(script, os.X_OK):
        return FixResult(
            fix_id,
            False,
            f"chezmoi-sync script is not executable: {script}",
            [],
            risk,
        )
    result = _run_tool([str(script)], timeout=300)
    if result is None:
        return FixResult(fix_id, False, "chezmoi-sync timed out", [], risk)
    changed = _output_changes(result)
    if result.returncode != 0:
        detail = (
            _last_line(result.stderr or result.stdout)
            or f"exit {result.returncode}"
        )
        return FixResult(
            fix_id,
            False,
            f"chezmoi-sync failed: {detail}",
            changed,
            risk,
        )
    message = (
        "Synced local dotfiles to the chezmoi repository"
        if changed
        else "Dotfiles repository is already up to date"
    )
    return FixResult(fix_id, True, message, changed, risk)


_FIX_HANDLERS = {
    "fix_create_dirs": _fix_create_dirs,
    "fix_services": _fix_services,
    "fix_age_key_perms": _fix_age_key_perms,
    "fix_regenerate": _fix_regenerate,
    "fix_chezmoi_from_repo": _fix_chezmoi_from_repo,
    "fix_chezmoi_to_repo": _fix_chezmoi_to_repo,
}


def apply_fix(
    fix_id: str,
    settings_path: Path | str | None = None,
    *,
    dirs: TargetDirs | None = None,
    home: Path | str | None = None,
) -> FixResult:
    """Run one allowlisted fix. Unknown fix ids fail without changing anything."""
    if fix_id not in FIXES:
        return FixResult(fix_id, False, f"Unknown fix: {fix_id}", [], "")
    ctx = _make_context(settings_path, None, dirs, home)
    try:
        return _FIX_HANDLERS[fix_id](ctx)
    except Exception as exc:  # noqa: BLE001 - never leave UI/CLI with a crash
        return FixResult(
            fix_id,
            False,
            f"Unexpected fix error: {exc}",
            [],
            FIXES[fix_id]["risk"],
        )


FIX_HANDLERS = _FIX_HANDLERS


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

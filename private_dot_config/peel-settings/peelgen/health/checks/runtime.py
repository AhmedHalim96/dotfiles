"""Runtime, tool and generated-runtime checks."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path

from ... import assets
from ..common import repo_dir, run_tool, system_python
from ..context import _last_line, _package_install_hint
from ..models import CheckResult, _Context, _check
from .config import _safe_symlink_target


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
    result = run_tool([python, "-c", code], timeout=12)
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

    backend = ((settings.get("notifications") or {}).get("backend") or "gtk")
    if backend == "swaync":
        missing_swaync = [
            name
            for name in ("swaync", "swaync-client")
            if shutil.which(name) is None
        ]
        if missing_swaync:
            results.append(
                _check(
                    "runtime.notification_tools",
                    "runtime",
                    "SwayNC notification tools",
                    "Missing: " + ", ".join(missing_swaync),
                    "error",
                    detail=(
                        "SwayNC is the selected notification backend, so both "
                        "swaync and swaync-client must be installed."
                    ),
                )
            )
        else:
            results.append(
                _check(
                    "runtime.notification_tools",
                    "runtime",
                    "SwayNC notification tools",
                    "swaync and swaync-client are available",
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
        result = run_tool([python, "-c", code], timeout=12)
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
        package_names = list(
            dict.fromkeys(recording_packages[name] for name in missing_tools)
        )
        install_command, install_label = _package_install_hint(package_names)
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
                command=install_command,
                fix_label=install_label,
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
    completion_source = repo_dir() / "completions/_peel"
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

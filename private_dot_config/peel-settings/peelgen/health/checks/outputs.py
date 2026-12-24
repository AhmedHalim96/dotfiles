"""Generated-output comparison and external validation bridge checks."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
from pathlib import Path

from ... import assets
from ... import outputs as outputs_mod
from ...generators.gtklock import gtklock_config, gtklock_service, gtklock_style
from ...generators.gtk import gtk_theme_is_current
from ...generators.kvantum import (
    KVANTUM_THEME_NAME,
    kvantum_theme_is_current,
    read_kvantum_theme,
)
from ...generators.neovim import neovim_colorscheme
from ...generators.starship import starship_config
from ...generators.swaync import swaync_config, swaync_style_block
from ...generators.zed import zed_theme
from ...schema import TargetDirs
from ..common import (
    repo_dir,
    system_python,
    validate_generated_errors,
)
from ..context import _last_line, _normalize_revision_text
from ..constants import _OUTPUT_LABELS
from ..models import CheckResult, _Context, _check


def _check_generated_outputs(ctx: _Context) -> CheckResult:
    from .config import _file_differs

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

    if settings["apps"]["zed"]["enabled"]:
        zed_path = outputs_mod.zed_paths(dirs)["zed_theme"]
        checked += 1
        label = _OUTPUT_LABELS["zed_theme"]
        try:
            if not zed_path.is_file():
                missing.append(label)
            elif zed_path.read_text(encoding="utf-8") != zed_theme(settings):
                mismatched.append(label)
        except OSError as exc:
            mismatched.append(f"{label} ({exc})")

    if settings["apps"]["starship"]["enabled"]:
        starship_path = outputs_mod.starship_paths(dirs)["starship"]
        checked += 1
        label = _OUTPUT_LABELS["starship"]
        try:
            if not starship_path.is_file():
                missing.append(label)
            elif starship_path.read_text(encoding="utf-8") != starship_config(
                settings
            ):
                mismatched.append(label)
        except OSError as exc:
            mismatched.append(f"{label} ({exc})")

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
        str(repo_dir()) + (os.pathsep + current if current else "")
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
            cwd=str(repo_dir()),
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
    errors, failure = validate_generated_errors(ctx.settings, ctx.dirs)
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

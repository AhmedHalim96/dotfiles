"""Regenerate-generated-outputs fix."""

from __future__ import annotations

import shutil
import time

from ... import outputs as outputs_mod
from ..common import run_tool
from ..context import _last_line
from ..models import FIXES, FixResult, _Context
from .services import _install_wallpaper_units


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
                result = run_tool([systemctl, "--user", *args], timeout=15)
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

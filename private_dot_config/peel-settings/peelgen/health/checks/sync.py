"""Root sync status and staged system file checks."""

from __future__ import annotations

import json
import os
import shlex
import stat
from pathlib import Path

from ... import outputs as outputs_mod
from ..common import helper_path, system_status_file
from ..context import _last_line
from ..models import CheckResult, _Context, _check
from ...schema import TargetDirs


def _check_sync_status(ctx: _Context) -> CheckResult:
    manifest_path = ctx.dirs.runtime / "system/manifest.json"
    manifest_revision: int | None = None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(manifest, dict) and isinstance(manifest.get("revision"), int):
            manifest_revision = manifest["revision"]
    except (OSError, json.JSONDecodeError):
        pass

    if not system_status_file().is_file():
        if helper_path().is_file():
            return _check(
                "system.sync_status",
                "system",
                "Root sync result",
                "No root sync report yet",
                "warn",
                detail=str(system_status_file()),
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
        data = json.loads(system_status_file().read_text(encoding="utf-8"))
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
            detail=str(system_status_file()),
        )

    errors = data.get("errors")
    error_lines = (
        [str(item) for item in errors] if isinstance(errors, list) else []
    )
    revision = data.get("revision")
    detail_lines = [f"Report: {system_status_file()}"]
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

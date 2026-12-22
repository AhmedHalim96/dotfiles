"""CopyQ theme application and copyq.conf compatibility patching."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import gen_config as gen

from ..common import run
from .services import copyq_running


def _backup_copyq_conf(config: Path) -> None:
    backup = config.with_name(config.name + ".peel-backup")
    if config.exists() and not backup.exists():
        try:
            shutil.copy2(config, backup)
        except OSError:
            pass


def _patch_copyq_conf(dirs: gen.TargetDirs) -> bool:
    """Replace only the [Theme] section of copyq.conf, leaving everything else."""
    config = dirs.copyq / "copyq.conf"
    theme = dirs.copyq / "themes/peel.ini"
    values = gen.copyq_theme_values(theme)
    if not values:
        return False
    try:
        text = config.read_text(encoding="utf-8")
    except OSError:
        text = ""

    blocks: list[tuple[str | None, list[str]]] = []
    name: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if name is not None or body:
                blocks.append((name, body))
            name, body = stripped[1:-1], []
        else:
            body.append(line)
    if name is not None or body:
        blocks.append((name, body))

    theme_lines = [
        f"{key}={gen.copyq_ini_value(value)}" for key, value in sorted(values.items())
    ]
    out: list[str] = []
    written = False
    for block_name, block_body in blocks:
        if block_name == "Theme":
            if out and out[-1].strip():
                out.append("")
            out.append("[Theme]")
            out.extend(theme_lines)
            written = True
        elif block_name is None:
            out.extend(block_body)
        else:
            if out and out[-1].strip():
                out.append("")
            out.append(f"[{block_name}]")
            out.extend(block_body)
    if not written:
        if out and out[-1].strip():
            out.append("")
        out.append("[Theme]")
        out.extend(theme_lines)

    _backup_copyq_conf(config)
    gen.atomic_write(config, "\n".join(out).rstrip() + "\n")
    return True


def apply_copyq_theme(dirs: gen.TargetDirs) -> str:
    """Apply the generated theme; return 'live', 'saved', or '' on failure."""
    theme = dirs.copyq / "themes/peel.ini"
    if not theme.is_file():
        return ""
    copyq = shutil.which("copyq")
    if copyq_running():
        if not copyq:
            return ""
        _backup_copyq_conf(dirs.copyq / "copyq.conf")
        try:
            result = run(
                [copyq, "eval", f"loadTheme({json.dumps(str(theme))})"], timeout=12
            )
        except subprocess.TimeoutExpired:
            return ""
        if result.returncode != 0:
            return ""
        return "live"
    if _patch_copyq_conf(dirs):
        return "saved"
    return ""

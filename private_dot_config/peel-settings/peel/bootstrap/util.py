"""Small path, subprocess-result and file helpers for ``peel bootstrap``."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .runner import CommandResult

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def expand_path(value: str | Path, home: Path) -> Path:
    path = Path(str(value))
    if path.parts and path.parts[0] == "~":
        return home.joinpath(*path.parts[1:])
    if not path.is_absolute():
        return home / path
    return path


def result_detail(result: CommandResult) -> str:
    text = (result.stderr or result.stdout or "").strip()
    if not text:
        return f"exit {result.returncode}"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else f"exit {result.returncode}"


def system_python() -> str:
    override = os.environ.get("PEEL_UI_PYTHON", "").strip()
    if override:
        return override
    candidate = Path("/usr/bin/python3")
    if candidate.is_file():
        return str(candidate)
    return sys.executable


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    os.replace(temp, path)

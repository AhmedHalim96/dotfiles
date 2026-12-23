"""Shared subprocess helper and empty MPRIS snapshot for status probes."""

from __future__ import annotations

import subprocess

from .constants import EMPTY_MPRIS


def empty_mpris() -> dict:
    return dict(EMPTY_MPRIS, players=[])


def run_command(args: list[str], timeout: float = 1.5) -> str:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout or ""

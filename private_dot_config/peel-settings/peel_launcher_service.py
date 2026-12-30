#!/usr/bin/env python3
"""Standalone entry point for the warm Peel launcher service."""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))


def ensure_layer_shell_preload() -> None:
    """Re-exec once with gtk4-layer-shell preloaded when needed."""
    if "libgtk4-layer-shell" in os.environ.get("LD_PRELOAD", ""):
        return
    if os.environ.get("PEEL_LAUNCHER_NO_PRELOAD"):
        return
    for candidate in (
        Path("/usr/lib/libgtk4-layer-shell.so"),
        Path("/usr/lib64/libgtk4-layer-shell.so"),
    ):
        if candidate.is_file():
            env = os.environ.copy()
            existing = env.get("LD_PRELOAD", "").strip()
            env["LD_PRELOAD"] = (
                f"{existing}:{candidate}" if existing else str(candidate)
            )
            os.execve(
                sys.executable,
                [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]],
                env,
            )
            return


if __name__ == "__main__":
    ensure_layer_shell_preload()
    from peellauncher.service import service_main

    raise SystemExit(service_main(sys.argv[1:]))

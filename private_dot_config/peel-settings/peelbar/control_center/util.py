"""Fire-and-forget subprocess helper for control-center actions."""

from __future__ import annotations

import subprocess


def spawn(args: list[str], input_text: str | None = None) -> None:
    """Fire and forget a command, optionally feeding its stdin."""
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except OSError as exc:
        print(f"peel-bar: command failed ({' '.join(args)}): {exc}")
        return
    if input_text is not None and proc.stdin is not None:
        try:
            proc.stdin.write(input_text)
            proc.stdin.close()
        except OSError:
            pass

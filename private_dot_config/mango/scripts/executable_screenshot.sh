#!/usr/bin/env python3
"""
screenshot.py — Wayland screenshot tool
Usage: screenshot.py [region|window|freeze|freeze-region|annotate]
Defaults to fullscreen if no argument given.
"""

import os
import sys
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path


# ── Config ──────────────────────────────────────────────────────────────────

SCREENSHOTS_DIR = Path.home() / "Pictures" / "Screenshots"
APP_NAME = "Screenshot"
ICON_NAME = "camera-photo"          # freedesktop icon name (fallback)


# ── Helpers ──────────────────────────────────────────────────────────────────

def make_filepath() -> Path:
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    return SCREENSHOTS_DIR / f"{datetime.now():%Y%m%d%H%M%S}.png"


def run(*cmd: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        check=check,
        capture_output=capture,
        text=True,
    )


def notify(summary: str, body: str = "", icon: str | None = None) -> None:
    """Fire-and-forget desktop notification with thumbnail icon."""
    cmd = ["notify-send", "--app-name", APP_NAME, "--urgency", "normal"]
    if icon:
        cmd += ["--icon", icon]
    cmd += [summary]
    if body:
        cmd += [body]
    try:
        # Popen so we never block waiting for the notification to be dismissed
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass  # notify-send not installed — silently skip


# Track the background wl-copy process so we can replace it on the next capture
_wl_copy_proc: subprocess.Popen | None = None


def copy_to_clipboard(filepath: Path) -> None:
    """
    Copy the PNG image to the Wayland clipboard.

    On Wayland the clipboard owner must stay alive as long as another app
    might request a paste — wl-copy runs as a background daemon until
    something else takes ownership.  We also copy the file path as a
    secondary MIME type (text/uri-list + text/plain) using xdotool/wl-copy
    so both Ctrl+V (image) and path-paste work.
    """
    global _wl_copy_proc

    # Kill any previous wl-copy we spawned (new capture replaces old clipboard)
    if _wl_copy_proc and _wl_copy_proc.poll() is None:
        _wl_copy_proc.terminate()

    # ── Path to clipboard first (exits immediately, lands in history) ─────
    try:
        subprocess.Popen(
            ["wl-copy", "--paste-once", "--type", "text/plain"],
            stdin=subprocess.PIPE,
        ).communicate(str(filepath).encode())
    except FileNotFoundError:
        print("[warn] wl-copy not found — path not copied", file=sys.stderr)

    # Small pause so the clipboard manager sees two distinct events
    import time
    time.sleep(0.1)

    # ── Image to clipboard second (background, stays alive as active entry)
    try:
        f = open(filepath, "rb")
        _wl_copy_proc = subprocess.Popen(
            ["wl-copy", "--type", "image/png"],
            stdin=f,
        )
        f.close()  # the child has the fd now; we can close our handle
    except FileNotFoundError:
        print("[warn] wl-copy not found — image not copied", file=sys.stderr)
    except OSError as e:
        print(f"[warn] Could not copy image: {e}", file=sys.stderr)


def after_capture(filepath: Path, summary: str = "Screenshot captured") -> None:
    """Notify + copy image to clipboard after a successful capture."""
    icon = str(filepath) if filepath.exists() else ICON_NAME
    copy_to_clipboard(filepath)
    notify(summary, str(filepath), icon=icon)
    print(f"Saved: {filepath}")


# ── Freeze helpers ────────────────────────────────────────────────────────────

class Wayfreeze:
    """Context manager that freezes the screen via wayfreeze and thaws on exit."""

    def __init__(self):
        self._fifo = None
        self._proc = None

    def __enter__(self):
        self._fifo = Path(tempfile.mktemp(suffix=".fifo"))
        os.mkfifo(self._fifo)
        cmd = [
            "wayfreeze",
            "--after-freeze-timeout", "100",
            "--after-freeze-cmd", f"echo > {self._fifo}",
        ]
        self._proc = subprocess.Popen(cmd)
        # Block until wayfreeze signals it is ready
        with open(self._fifo, "r") as fp:
            fp.read(1)
        return self

    def __exit__(self, *_):
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
        if self._fifo and self._fifo.exists():
            self._fifo.unlink()


# ── Capture modes ─────────────────────────────────────────────────────────────

def capture_fullscreen(filepath: Path) -> None:
    run("grim", str(filepath))
    after_capture(filepath, "Fullscreen screenshot")


def capture_region(filepath: Path) -> None:
    result = subprocess.run(["slurp", "-d"], capture_output=True, text=True)
    geometry = result.stdout.strip()
    if not geometry:
        sys.exit(1)
    run("grim", "-g", geometry, str(filepath))
    after_capture(filepath, "Region screenshot")


def capture_window(filepath: Path) -> None:
    result = subprocess.run(
        ["mmsg", "get", "focusing-client"],
        capture_output=True, text=True, check=True,
    )
    import json
    client = json.loads(result.stdout)
    geometry = f"{client['x']},{client['y']} {client['width']}x{client['height']}"
    if not geometry.strip():
        sys.exit(1)
    run("grim", "-g", geometry, str(filepath))
    after_capture(filepath, "Window screenshot")


def capture_freeze(filepath: Path) -> None:
    with Wayfreeze():
        run("grim", str(filepath))
    after_capture(filepath, "Frozen fullscreen screenshot")


def capture_freeze_region(filepath: Path) -> None:
    with Wayfreeze():
        result = subprocess.run(["slurp", "-d"], capture_output=True, text=True)
        geometry = result.stdout.strip()
        if not geometry:
            sys.exit(1)
        run("grim", "-g", geometry, str(filepath))
    after_capture(filepath, "Frozen region screenshot")


def capture_annotate(filepath: Path) -> None:
    run("grim", str(filepath))
    run(
        "satty",
        "--filename", str(filepath),
        "--output-filename", str(filepath),
        "--actions-on-enter", "save-to-file",
        "--early-exit",
    )
    after_capture(filepath, "Annotated screenshot")


# ── Entry point ───────────────────────────────────────────────────────────────

MODES = {
    "region":        capture_region,
    "window":        capture_window,
    "freeze":        capture_freeze,
    "freeze-region": capture_freeze_region,
    "annotate":      capture_annotate,
    "fullscreen":    capture_fullscreen,
}

def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "fullscreen"
    if mode not in MODES:
        print(f"Unknown mode '{mode}'. Choose from: {', '.join(MODES)}", file=sys.stderr)
        sys.exit(1)

    filepath = make_filepath()
    MODES[mode](filepath)


if __name__ == "__main__":
    main()

"""Shared configuration, styling and monitor helpers for the launcher UI."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell, Pango  # noqa: E402

from .layout import placement_margins, resolve_placement  # noqa: E402
from . import options as launcher_options  # noqa: E402
from .options import LauncherOptions, UsageError  # noqa: E402


APP_ID = "dev.ahmed.PeelLauncher"
DEFAULT_CONFIG = Path.home() / ".config" / "peel-launcher" / "config.json"
DEFAULT_STYLE = Path.home() / ".config" / "peel-launcher" / "style.css"
DEFAULT_LAUNCHER = {
    "backend": "fuzzel",
    "width": 560,
    "lines": 12,
    "font": "FiraCode Nerd Font:size=11",
    "icon_theme": "Papirus",
    "icon_size": 30,
    "icon_position": "left",
    "border_width": 2,
    "border_radius": 16,
    "opacity": 0.96,
    "anchor": "top",
    "x_margin": 16,
    "y_margin": 180,
    "monitor_positions": {},
}
FALLBACK_CSS = """
window.peel-launcher-window { background-color: transparent; }
.peel-launcher-panel {
  background-color: rgba(22, 25, 37, 0.96);
  color: #B8B6B4;
  border: 2px solid rgba(197, 14, 210, 0.85);
  border-radius: 16px;
  padding: 12px;
}
entry.peel-launcher-entry {
  background: transparent; border: none; box-shadow: none; color: #B8B6B4;
}
.peel-launcher-prompt { color: #c50ed2; font-weight: 700; }
.peel-launcher-separator { background-color: rgba(184,182,180,0.1); min-height: 1px; margin: 8px 0; }
list.peel-launcher-list { background: transparent; }
row.peel-launcher-row { padding: 6px 8px; border-radius: 8px; }
row.peel-launcher-row:selected { background-color: rgba(197,14,210,0.24); }
.peel-launcher-name { font-weight: 600; }
.peel-launcher-comment { color: #6d707b; font-size: 0.85em; }
.peel-launcher-empty { color: #6d707b; padding: 16px 8px; }
.peel-launcher-footer { color: #6d707b; font-size: 0.8em; padding: 8px 4px 0 4px; }
"""
ROW_HEIGHT = 50
DMENU_ROW_HEIGHT = 33
RESULT_BATCH_SIZE = 20
# Space kept for the search entry, separator, footer, panel padding and
# border. The result list is capped against the monitor's logical height so
# fractional scaling or high `lines` values cannot push the panel off-screen.
PANEL_CHROME_ALLOWANCE = 96
PANEL_BOTTOM_MARGIN = 16


def _css_escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def configure_password_entry(entry, password: bool) -> None:
    """Toggle hidden password entry state without leaking typed text."""
    entry.set_visibility(not password)
    entry.set_input_purpose(
        Gtk.InputPurpose.PASSWORD if password else Gtk.InputPurpose.FREE_FORM
    )


def font_override_css(font: str) -> str:
    """Build high-priority CSS for fuzzel-style fontconfig font strings."""
    raw = str(font or "").strip()
    if not raw:
        return ""
    families: list[str] = []
    size_declaration = ""
    for spec in raw.split(","):
        part = spec.strip()
        if not part:
            continue
        family, separator, attrs = part.partition(":")
        name = family.strip().strip("\"'")
        if name:
            families.append(name)
        if separator and not size_declaration:
            pixel = re.search(r"(?<![\w-])pixel-size=([0-9.]+)", attrs)
            points = re.search(r"(?<![\w-])size=([0-9.]+)", attrs)
            if pixel:
                size_declaration = f"font-size: {pixel.group(1)}px;"
            elif points:
                size_declaration = f"font-size: {points.group(1)}pt;"
    if not families:
        return ""
    family_css = ", ".join(f'"{_css_escape(name)}"' for name in families)
    declarations = [f"font-family: {family_css}, monospace;"]
    if size_declaration:
        declarations.append(size_declaration)
    selectors = (
        "entry.peel-launcher-entry, .peel-launcher-prompt, "
        ".peel-launcher-name, .peel-launcher-panel"
    )
    return f"{selectors} {{ {' '.join(declarations)} }}\n"


_ANCHOR_ALIGN = {
    "top-left": (Gtk.Align.START, Gtk.Align.START),
    "top": (Gtk.Align.CENTER, Gtk.Align.START),
    "top-right": (Gtk.Align.END, Gtk.Align.START),
    "left": (Gtk.Align.START, Gtk.Align.CENTER),
    "center": (Gtk.Align.CENTER, Gtk.Align.CENTER),
    "right": (Gtk.Align.END, Gtk.Align.CENTER),
    "bottom-left": (Gtk.Align.START, Gtk.Align.END),
    "bottom": (Gtk.Align.CENTER, Gtk.Align.END),
    "bottom-right": (Gtk.Align.END, Gtk.Align.END),
}


def load_launcher_config(path: Path | None = None) -> tuple[dict, Path, bool]:
    path = path or Path(
        os.environ.get("PEEL_LAUNCHER_CONFIG", str(DEFAULT_CONFIG))
    )
    loaded = dict(DEFAULT_LAUNCHER)
    ok = False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            loaded.update(raw)
            ok = True
    except (OSError, json.JSONDecodeError):
        pass
    style = path.with_name("style.css")
    style_env = os.environ.get("PEEL_LAUNCHER_STYLE", "")
    if style_env:
        style = Path(style_env)
    return loaded, style, ok


def _connector(monitor) -> str:
    getter = getattr(monitor, "get_connector", None)
    if getter is None:
        return ""
    try:
        return getter() or ""
    except Exception:  # noqa: BLE001 - optional across GDK versions
        return ""


def _mmsg_socket_cursor_monitor() -> str | None:
    """Query Mango's IPC socket directly for the cursor monitor.

    Spawning ``mmsg`` takes several milliseconds (and tens of milliseconds if
    the launcher's gtk4-layer-shell LD_PRELOAD leaks into it), while the
    socket query itself takes microseconds.
    """
    path = os.environ.get("MANGO_INSTANCE_SIGNATURE", "").strip()
    if not path:
        return None
    try:
        import socket

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            sock.connect(path)
            sock.sendall(b"get cursorpos\n")
            chunks: list[bytes] = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\n" in chunk:
                    break
        line = b"".join(chunks).split(b"\n", 1)[0]
        payload = json.loads(line.decode("utf-8", errors="replace"))
        if isinstance(payload, dict):
            return str(payload.get("monitor") or "") or None
    except Exception:  # noqa: BLE001 - compositor IPC is optional
        return None
    return None


def cursor_monitor_name() -> str | None:
    monitor = _mmsg_socket_cursor_monitor()
    if monitor is not None:
        return monitor
    try:
        import subprocess

        from . import apps

        result = subprocess.run(
            ["mmsg", "get", "cursorpos"],
            capture_output=True,
            text=True,
            timeout=0.3,
            env=apps.launch_environment(),
        )
        payload = json.loads(result.stdout or "{}")
        return str(payload.get("monitor") or "") or None
    except Exception:  # noqa: BLE001 - mmsg is optional
        return None

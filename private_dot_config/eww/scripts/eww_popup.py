"""Shared cursor/monitor geometry for eww popup windows.

Both ``scripts/popup-at-cursor`` (bar popups) and the client context menu
(``modules/bar/mango/clients/context_menu/spawn-context-menu``) use these
helpers, so every popup is placed with the same rules:

* find the monitor under the cursor and map it to eww's numeric screen index
* convert the global cursor position to monitor-local coordinates
* flip horizontally/vertically toward the half of the screen with room
* clamp the result so the popup stays on-screen

This module is imported by path (the scripts add their config's ``scripts``
directory to ``sys.path``); it is not meant to be executed directly.
"""

import importlib
import json
import os
import subprocess
import time

MONITOR_CACHE = os.path.expanduser("~/.cache/eww-popup-monitors.json")

# Used only when GDK cannot be queried.  eww's GDK monitor names are often
# "Unknown" under mango, so numeric indices are the reliable handle.
MONITOR_FALLBACK = {
    "eDP-1": 0,
    "HDMI-A-1": 1,
}


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def mmsg(*args):
    proc = run(["mmsg", *args])
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout)
    except (json.JSONDecodeError, TypeError):
        return None


def eww(*args):
    return run(["eww", *args])


def eww_retry(*args, attempts=3, delay=0.08):
    """Retry the occasional transient eww IPC failure."""
    result = None
    for attempt in range(attempts):
        result = eww(*args)
        if result.returncode == 0:
            return result
        if attempt + 1 < attempts:
            time.sleep(delay)
    return result


def eww_lines(*args):
    proc = eww_retry(*args)
    if proc.returncode != 0:
        return []
    return [line for line in proc.stdout.splitlines() if line.strip()]


def active_ids():
    return {line.split(":", 1)[0].strip() for line in eww_lines("active-windows")}


def gdk_monitor_indices():
    """Map monitor geometry to eww/GDK's numeric monitor index."""
    try:
        gi = importlib.import_module("gi")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk
    except Exception:
        return {}
    try:
        display = Gdk.Display.get_default()
        if display is None:
            return {}
        result = {}
        for i in range(display.get_n_monitors()):
            geo = display.get_monitor(i).get_geometry()
            key = f"{int(geo.x)},{int(geo.y)},{int(geo.width)},{int(geo.height)}"
            result[key] = i
        return result
    except Exception:
        return {}


def monitor_index(monitor, monitor_list):
    key = "{},{},{},{}".format(
        int(monitor.get("x", 0)),
        int(monitor.get("y", 0)),
        int(monitor.get("width", 0)),
        int(monitor.get("height", 0)),
    )
    signature = sorted(
        "{}:{},{},{},{}".format(
            m.get("name", ""),
            int(m.get("x", 0)),
            int(m.get("y", 0)),
            int(m.get("width", 0)),
            int(m.get("height", 0)),
        )
        for m in monitor_list
    )
    try:
        with open(MONITOR_CACHE, encoding="utf-8") as cache_file:
            cache = json.load(cache_file)
    except (OSError, json.JSONDecodeError):
        cache = {}
    if cache.get("signature") == signature:
        cached = cache.get("indices", {}).get(key)
        if cached is not None:
            return cached

    indices = gdk_monitor_indices()
    if indices:
        try:
            os.makedirs(os.path.dirname(MONITOR_CACHE), exist_ok=True)
            with open(MONITOR_CACHE, "w", encoding="utf-8") as cache_file:
                json.dump({"signature": signature, "indices": indices}, cache_file)
        except OSError:
            pass
        if key in indices:
            return indices[key]

    return MONITOR_FALLBACK.get(monitor.get("name", ""))


def find_monitor_at(cursor, monitor_list):
    cx = float(cursor.get("x", 0))
    cy = float(cursor.get("y", 0))
    for mon in monitor_list:
        x = float(mon.get("x", 0))
        y = float(mon.get("y", 0))
        w = float(mon.get("width", 0))
        h = float(mon.get("height", 0))
        if x <= cx < x + w and y <= cy < y + h:
            return mon
    return None


def compute_position(cursor, monitor, size=None, gap=6, margin=8, bar_height=28):
    """Return ``(anchor, pos, size)`` for ``eww open``.

    ``cursor`` and ``monitor`` are the ``mmsg`` JSON objects.  ``size`` is an
    optional ``(width, height)`` tuple; when given, the popup is anchored from
    the bottom so the bar's exclusive zone never shifts it, and the exact size
    is returned so eww can reserve the space.  Without ``size`` the popup grows
    naturally from a top/bottom anchor, compensating for the top bar.
    """
    lx = float(cursor.get("x", 0)) - float(monitor.get("x", 0))
    ly = float(cursor.get("y", 0)) - float(monitor.get("y", 0))
    mw = float(monitor.get("width", 0)) or 1.0
    mh = float(monitor.get("height", 0)) or 1.0
    lx = min(max(lx, 0.0), mw)
    ly = min(max(ly, 0.0), mh)

    if size:
        w, h = size
        if lx + gap + w <= mw - margin:
            h_anchor, px = "left", lx + gap
        else:
            h_anchor, px = "right", mw - lx + gap

        # Anchor from the bottom: top margins sit below the bar's exclusive
        # zone, so a top anchor would push the popup down by the bar height.
        if ly + gap + h <= mh - margin:
            bottom = ly + gap + h
        else:
            bottom = ly - gap
        bottom = max(margin + h, min(bottom, mh - margin))
        py = mh - bottom
        px = max(margin, min(px, max(margin, mw - w - margin)))

        return f"bottom {h_anchor}", f"{round(px)}x{round(py)}", f"{round(w)}x{round(h)}"

    # No fixed size: grow toward the half of the screen with more room.
    if lx <= mw / 2:
        h_anchor, px = "left", lx + gap
    else:
        h_anchor, px = "right", mw - lx + gap

    if ly <= mh / 2:
        # Top-anchored layer surfaces are positioned below the bar's exclusive
        # zone, so subtract the bar height to land next to the cursor.
        v_anchor, py = "top", max(0.0, ly + gap - bar_height)
    else:
        v_anchor, py = "bottom", mh - ly + gap

    px = max(margin, px)
    py = max(0.0, py)
    return f"{v_anchor} {h_anchor}", f"{round(px)}x{round(py)}", None

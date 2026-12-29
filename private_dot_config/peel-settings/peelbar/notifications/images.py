"""Notification image loading and thumbnail sizing helpers."""

from __future__ import annotations

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402

NOTIFICATION_IMAGE_TOAST_MAX = (220, 96)
NOTIFICATION_IMAGE_DRAWER_MAX = (260, 120)


def fit_notification_image(path: str, max_width: int, max_height: int):
    """Load a notification image scaled down to fit a compact thumbnail box."""
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
    except Exception:  # noqa: BLE001 - malformed or unreadable image
        return None
    width = pixbuf.get_width()
    height = pixbuf.get_height()
    if width <= 0 or height <= 0:
        return None
    scale = min(1.0, max_width / float(width), max_height / float(height))
    if scale < 0.999:
        pixbuf = pixbuf.scale_simple(
            max(1, int(round(width * scale))),
            max(1, int(round(height * scale))),
            GdkPixbuf.InterpType.BILINEAR,
        )
    return pixbuf

"""Peel dock implementation package.

Version requirements are set here so every split module can import GTK and
gtk-layer-shell directly without repeating them.
"""

from __future__ import annotations

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")

from .app import PeelDock, main  # noqa: E402

__all__ = ["PeelDock", "main"]

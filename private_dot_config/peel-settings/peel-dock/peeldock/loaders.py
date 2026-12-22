"""Configuration, palette theme and desktop-entry loading mixin."""

from __future__ import annotations

import json

from gi.repository import Gdk, GLib, Gtk

from peelgen.dock_entries import desktop_entries

from .config import (
    CONFIG_PATH,
    DEFINE_RE,
    FALLBACK_COLORS,
    THEME_PATH,
    log,
    normalize_config,
    parse_color,
)


class LoadersMixin:
    def load_config(self) -> None:
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"using default config ({exc})")
            raw = {}
        self.config = normalize_config(raw)
        self.dock = self.config

    def load_theme(self) -> None:
        colors = {
            key: parse_color(value, (1.0, 1.0, 1.0, 1.0))
            for key, value in FALLBACK_COLORS.items()
        }
        try:
            text = THEME_PATH.read_text(encoding="utf-8")
        except OSError as exc:
            log(f"using fallback palette ({exc})")
            text = ""
        for name, value in DEFINE_RE.findall(text):
            if name in colors:
                colors[name] = parse_color(value, colors[name])
        self.colors = colors
        self.install_css(text)

    def install_css(self, text: str) -> None:
        screen = Gdk.Screen.get_default()
        if screen is None:
            return
        if self.css_provider is not None:
            try:
                Gtk.StyleContext.remove_provider_for_screen(screen, self.css_provider)
            except Exception:
                pass
            self.css_provider = None
        if not text.strip():
            return
        provider = Gtk.CssProvider()
        try:
            provider.load_from_data(text.encode("utf-8"))
        except GLib.Error as exc:
            log(f"theme.css could not be loaded: {exc}")
            return
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.css_provider = provider

    def load_entries(self) -> None:
        try:
            self.entries = desktop_entries()
        except Exception as exc:  # noqa: BLE001 - keep the dock alive on bad files
            log(f"desktop entry scan failed: {exc}")
            self.entries = {}
        self.icon_cache.clear()
        self.pixbuf_cache.clear()

"""Control-center home page with tiles and the now-playing card."""

from __future__ import annotations

import time

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402
from ..util import spawn  # noqa: E402
from ..constants import (  # noqa: E402
    PAGE_BATTERY,
    PAGE_BLUETOOTH,
    PAGE_BRIGHTNESS,
    PAGE_HOME,
    PAGE_NOTIFICATIONS,
    PAGE_POWER,
    PAGE_SOUND,
    PAGE_WIFI,
)


class ControlCenterHomePageMixin:
    def _home_page(self) -> Gtk.Widget:
        wifi = self.state.get("wifi") or {}
        bt = self.state.get("bluetooth") or {}
        audio = self.state.get("audio") or {}
        brightness = self.state.get("brightness") or {}
        battery = self.state.get("battery") or {}
        profile = self.state.get("profile") or {}
        swaync = self.state.get("swaync") or {}

        box = self._page("peel-cc-home")

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hero.add_css_class("peel-cc-hero")
        now = time.localtime()
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        titles.set_hexpand(True)
        titles.append(
            self._label(time.strftime("%H:%M", now), "peel-cc-hero-time", xalign=0.0, ellipsize=False)
        )
        titles.append(
            self._label(
                time.strftime("%A, %b %d", now),
                "peel-cc-hero-date",
                xalign=0.0,
                ellipsize=False,
            )
        )
        hero.append(titles)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        buttons.add_css_class("peel-cc-header-buttons")
        notif_button = self._button(
            "peel-cc-header-button",
            tooltip=str(swaync.get("tooltip") or "Notifications"),
        )
        notif_button.set_child(
            self._label(str(swaync.get("icon") or ""), "peel-cc-header-icon")
        )
        notif_button.connect(
            "clicked", lambda *_args: self.set_page(PAGE_NOTIFICATIONS)
        )
        buttons.append(notif_button)
        settings_button = self._button(
            "peel-cc-header-button", tooltip="Open Peel Settings"
        )
        settings_button.set_child(
            self._label("", "peel-cc-header-icon")
        )
        settings_button.connect(
            "clicked",
            lambda *_args: spawn(["peel-settings"]),
        )
        buttons.append(settings_button)
        power_button = self._button(
            "peel-cc-header-button", tooltip="Power"
        )
        power_button.set_child(
            self._label("󰐥", "peel-cc-header-icon")
        )
        power_button.connect(
            "clicked", lambda *_args: self.set_page(PAGE_POWER)
        )
        buttons.append(power_button)
        hero.append(buttons)
        box.append(hero)

        grid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        grid.add_css_class("peel-cc-grid")

        def tile_row(*tiles: Gtk.Widget) -> Gtk.Box:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.set_homogeneous(True)
            row.add_css_class("peel-cc-grid-row")
            for tile in tiles:
                row.append(tile)
            return row

        wifi_state = (
            "active"
            if wifi.get("enabled") and wifi.get("connected")
            else ("on" if wifi.get("enabled") else "off")
        )
        wifi_sub = (
            str(wifi.get("ssid") or "Connected")
            if wifi.get("connected")
            else ("Not connected" if wifi.get("enabled") else "Off")
        )
        grid.append(
            tile_row(
                self._tile(
                    str(wifi.get("icon") or "󰤭"),
                    "Wi-Fi",
                    wifi_sub,
                    "wifi",
                    wifi_state,
                    lambda: self.set_page(PAGE_WIFI),
                    on_right=self._toggle_wifi,
                ),
                self._tile(
                    str(bt.get("icon") or "󰂲"),
                    "Bluetooth",
                    (
                        str(bt.get("connected_name") or "Connected")
                        if bt.get("connected")
                        else (
                            "Scanning..." if bt.get("discovering") else "On"
                        ) if bt.get("enabled") else "Off"
                    ),
                    "bt",
                    (
                        "active"
                        if bt.get("enabled") and bt.get("connected")
                        else ("on" if bt.get("enabled") else "off")
                    ),
                    lambda: self.set_page(PAGE_BLUETOOTH),
                    on_right=self._toggle_bluetooth,
                ),
            )
        )
        grid.append(
            tile_row(
                self._tile(
                    str(audio.get("icon") or "󰕿"),
                    "Sound",
                    f"{'Muted' if audio.get('is_muted') else str(audio.get('volume', 0)) + '%'}"
                    f" • {audio.get('active_sink', 'Unknown')}",
                    "sound",
                    "off" if audio.get("is_muted") else "on",
                    lambda: self.set_page(PAGE_SOUND),
                    on_right=self._toggle_mute,
                    on_scroll=self._volume_scroll,
                ),
                self._tile(
                    str(brightness.get("icon") or "󰃠"),
                    "Brightness",
                    f"{brightness.get('pct', 100)}%",
                    "brightness",
                    "on",
                    lambda: self.set_page(PAGE_BRIGHTNESS),
                    on_scroll=self._brightness_scroll,
                ),
            )
        )
        grid.append(
            tile_row(
                self._tile(
                    str(battery.get("icon") or "󰂑"),
                    "Battery",
                    f"{battery.get('capacity', 0)}% • {profile.get('active', 'balanced')}",
                    "battery",
                    str(battery.get("state") or "unknown"),
                    lambda: self.set_page(PAGE_BATTERY),
                ),
                self._tile(
                    str(swaync.get("icon") or ""),
                    "Notifications",
                    (
                        "Do Not Disturb"
                        if swaync.get("dnd")
                        else f"{int(swaync.get('count') or 0)} unread"
                    ),
                    "notifications",
                    (
                        "active"
                        if swaync.get("dnd")
                        else ("on" if int(swaync.get("count") or 0) > 0 else "off")
                    ),
                    lambda: self.set_page(PAGE_NOTIFICATIONS),
                    on_right=self._toggle_dnd,
                ),
            )
        )
        box.append(grid)
        mpris = self._mpris_card()
        if mpris is not None:
            box.append(mpris)
        return box

    def _mpris_art(self, mpris: dict) -> Gtk.Widget:
        art_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        art_box.add_css_class("peel-cc-mpris-art")
        art_box.set_valign(Gtk.Align.CENTER)
        path = str(mpris.get("art") or "")
        overlay = Gtk.Overlay()
        overlay.set_size_request(44, 44)
        overlay.set_halign(Gtk.Align.START)
        overlay.set_valign(Gtk.Align.CENTER)
        overlay.set_overflow(Gtk.Overflow.HIDDEN)
        if path:
            try:
                # Gtk.Picture reports the full image dimensions as its natural
                # width (a 640px album cover), which would blow up the popup
                # layout.  Gtk.Image with pixel_size measures exactly 44x44.
                image = Gtk.Image.new_from_file(path)
                image.set_pixel_size(44)
                image.add_css_class("peel-cc-mpris-art-img")
                overlay.set_child(image)
            except Exception:  # noqa: BLE001
                overlay.set_child(
                    self._label("󰎈", "peel-cc-mpris-art-fallback")
                )
        else:
            overlay.set_child(
                self._label("󰎈", "peel-cc-mpris-art-fallback")
            )
        badge = self._label(
            str(mpris.get("player_icon") or ""),
            "peel-cc-mpris-player-icon",
            ellipsize=False,
        )
        badge.add_css_class("peel-cc-mpris-player-badge")
        badge.set_halign(Gtk.Align.END)
        badge.set_valign(Gtk.Align.END)
        overlay.add_overlay(badge)
        art_box.append(overlay)
        return art_box

    def _mpris_card(self) -> Gtk.Widget | None:
        mpris = self.state.get("mpris") or {}
        if not mpris.get("visible"):
            return None
        player = str(mpris.get("player") or "")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.add_css_class("peel-cc-mpris")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_valign(Gtk.Align.CENTER)
        row.append(self._mpris_art(mpris))
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.set_valign(Gtk.Align.CENTER)
        meta.append(
            self._label(
                str(mpris.get("title") or ""),
                "peel-cc-mpris-title",
                xalign=0.0,
                max_chars=26,
            )
        )
        if mpris.get("artist"):
            meta.append(
                self._label(
                    str(mpris.get("artist") or ""),
                    "peel-cc-mpris-artist",
                    xalign=0.0,
                    max_chars=26,
                )
            )
        row.append(meta)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        controls.set_valign(Gtk.Align.CENTER)
        controls.append(
            self._mpris_button(
                "󰒮",
                "Previous",
                lambda: self._player_action(player, "previous"),
            )
        )
        playing = mpris.get("status") == "playing"
        controls.append(
            self._mpris_button(
                "󰏤" if playing else "󰐊",
                "Pause" if playing else "Play",
                lambda: self._player_action(player, "play-pause"),
                "play",
            )
        )
        controls.append(
            self._mpris_button(
                "󰒭",
                "Next",
                lambda: self._player_action(player, "next"),
            )
        )
        row.append(controls)
        box.append(row)

        position = float(mpris.get("position") or 0.0)
        length = float(mpris.get("length") or 0.0)
        seek = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL,
            0.0,
            max(1.0, length),
            1.0,
        )
        seek.add_css_class("peel-cc-scale")
        seek.add_css_class("peel-cc-mpris-seek")
        seek.set_draw_value(False)
        seek.set_hexpand(True)
        seek.set_value(min(max(0.0, position), max(1.0, length)))
        seek.set_sensitive(bool(mpris.get("can_seek")))
        seek.connect(
            "change-value",
            lambda _scale, _scroll, value, p=player: self._queue_seek(p, value),
        )
        box.append(seek)

        times = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        times.add_css_class("peel-cc-mpris-times")
        times.append(
            self._label(
                str(mpris.get("position_text") or "0:00"),
                "peel-cc-mpris-time",
                ellipsize=False,
            )
        )
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        times.append(spacer)
        times.append(
            self._label(
                str(mpris.get("length_text") or "0:00"),
                "peel-cc-mpris-time",
                ellipsize=False,
            )
        )
        box.append(times)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        footer.set_valign(Gtk.Align.CENTER)
        shuffle = self._mpris_button(
            "󰒝",
            "Shuffle",
            lambda: self._player_action(player, "shuffle", "Toggle"),
            "mode",
            *("active" if mpris.get("shuffle") else "",),
        )
        footer.append(shuffle)
        center = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        center.set_hexpand(True)
        center.set_halign(Gtk.Align.CENTER)
        players = mpris.get("players") or []
        if len(players) > 1:
            for item in players:
                dot = self._button("peel-cc-mpris-dot")
                if item.get("active"):
                    dot.add_css_class("active")
                dot.set_tooltip_text(
                    str(item.get("label") or item.get("player") or "")
                )
                dot.connect(
                    "clicked",
                    lambda _button, name=str(item.get("player") or ""): self._select_player(name),
                )
                center.append(dot)
        footer.append(center)
        loop = str(mpris.get("loop") or "None")
        loop_button = self._mpris_button(
            "󰑘" if loop == "Track" else "󰑖",
            (
                "Repeat track"
                if loop == "Track"
                else ("Repeat playlist" if loop == "Playlist" else "Repeat off")
            ),
            lambda: self._cycle_loop(player, loop),
            "mode",
            *("active" if loop != "None" else "",),
        )
        footer.append(loop_button)
        box.append(footer)
        return box

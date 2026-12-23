"""Sound output detail page for the control center."""

from __future__ import annotations

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402


class ControlCenterSoundPageMixin:
    def _sound_page(self) -> Gtk.Widget:
        audio = self.state.get("audio") or {}
        muted = bool(audio.get("is_muted"))
        volume = int(audio.get("volume") or 0)
        box = self._page()
        box.append(
            self._page_header(
                str(audio.get("icon") or "󰕿"),
                "Sound",
                str(audio.get("active_sink") or "Unknown"),
            )
        )
        mpris = self._mpris_card()
        if mpris is not None:
            box.append(mpris)

        slider = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        slider.add_css_class("peel-cc-slider-block")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.append(
            self._label("Volume", "peel-cc-control-label", xalign=0.0, hexpand=True)
        )
        header.append(
            self._label(
                "Muted" if muted else f"{volume}%",
                "peel-cc-slider-value",
                ellipsize=False,
            )
        )
        slider.append(header)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 5)
        scale.add_css_class("peel-cc-scale")
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_value(max(0, min(150, volume)))
        scale.connect(
            "change-value",
            lambda _scale, _scroll, value: self._queue_volume(value),
        )
        slider.append(scale)
        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        foot.add_css_class("peel-cc-slider-foot")
        foot.append(self._label("0%", ellipsize=False))
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        foot.append(spacer)
        foot.append(self._label("150%", ellipsize=False))
        slider.append(foot)
        box.append(slider)

        box.append(
            self._action_row(
                "󰝟" if muted else "󰕾",
                "Unmute" if muted else "Mute",
                "Toggle output mute",
                self._toggle_mute,
            )
        )
        box.append(self._section("Output device"))
        sinks = audio.get("sinks") or []
        if sinks:
            listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            for sink in sinks:
                sink_id = str(sink.get("id") or "")
                default = bool(sink.get("is_default"))
                listing.append(
                    self._list_button(
                        "󰋋" if default else "󰓃",
                        str(sink.get("description") or sink_id),
                        "",
                        lambda target=sink_id: self._set_sink(target),
                        active=default,
                        trailing="󰄬" if default else "",
                        tooltip=f"Use {sink.get('description', sink_id)}",
                    )
                )
            box.append(self._scroll(listing, 200))
        else:
            box.append(self._empty("No output devices"))
        return box

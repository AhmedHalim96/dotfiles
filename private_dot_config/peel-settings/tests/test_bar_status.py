"""Tests for the stdlib status probes and generated popup CSS."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from peelbar import data, status
from peelgen.generators.bar_gtk import bar_style
from tests.support import minimal_settings


class StatusParserTests(unittest.TestCase):
    def test_split_nmcli_terse_handles_escaped_colons(self) -> None:
        self.assertEqual(
            status.split_nmcli_terse(r"yes:Home\:5G:80:WPA2"),
            ["yes", "Home:5G", "80", "WPA2"],
        )

    def test_parse_wifi_list_keeps_active_and_dedupes_by_ssid(self) -> None:
        text = "\n".join(
            [
                "no:Home:40:WPA2",
                "yes:Home:72:WPA2",
                "no:Guest:55:",
            ]
        )
        networks = status.parse_wifi_list(text)
        self.assertEqual([net["ssid"] for net in networks], ["Home", "Guest"])
        self.assertTrue(networks[0]["active"])
        self.assertEqual(networks[0]["signal"], 72)
        self.assertEqual(networks[1]["security"], "Open")
        self.assertEqual(status.parse_wifi_list("bad-row"), [])

    def test_parse_wifi_device_and_addresses(self) -> None:
        self.assertEqual(
            status.parse_wifi_device(
                "wlan0:wifi:connected:Home\nyes:Home:1:2"
            ),
            "wlan0",
        )
        self.assertEqual(status.parse_wifi_device("eth0:ethernet:connected"), "")
        self.assertEqual(
            status.parse_ip_address("IP4.ADDRESS[1]:192.168.1.51/24"),
            "192.168.1.51",
        )
        self.assertEqual(
            status.parse_general_connection("GENERAL.CONNECTION:Home\n"),
            "Home",
        )

    def test_wifi_icon_thresholds(self) -> None:
        self.assertEqual(status.wifi_icon(0, False), "󰤭")
        self.assertEqual(status.wifi_icon(0, True), "󰤯")
        self.assertEqual(status.wifi_icon(25), "󰤟")
        self.assertEqual(status.wifi_icon(99), "󰤨")

    def test_bluetooth_parsers(self) -> None:
        show = status.parse_bluetooth_show(
            "Controller 00:11:22:33:44:55\n\tPowered: yes\n"
        )
        self.assertEqual(show.get("Powered"), "yes")
        devices = status.parse_bluetooth_devices(
            "Device AA:BB:CC:DD:EE:FF Headphones"
        )
        self.assertEqual(devices, [{"mac": "AA:BB:CC:DD:EE:FF", "name": "Headphones"}])
        info = status.parse_bluetooth_info(
            "\n".join(
                [
                    "Alias: Headphones",
                    "Icon: audio-headset",
                    "Trusted: yes",
                    "Connected: no",
                    "Battery Percentage: 0x64 (100)",
                ]
            )
        )
        self.assertEqual(info["name"], "Headphones")
        self.assertTrue(info["trusted"])
        self.assertFalse(info["connected"])
        self.assertEqual(info["battery"], "100%")
        self.assertEqual(
            status.bluetooth_device_icon("audio-headset", "Headphones"), "󰋋"
        )

    def test_audio_parsers(self) -> None:
        payload = """
        [
          {"name": "snd_aloop", "description": "Ignored", "mute": false, "volume": {}},
          {"name": "sink_a", "description": "Speakers", "mute": false,
           "volume": {"front-left": {"value_percent": "60%"}}},
          {"name": "sink_b", "description": "Headset", "mute": true,
           "volume": {"front-left": {"value_percent": "30%"}}}
        ]
        """
        parsed = status.parse_pactl_sinks(payload, "sink_b")
        self.assertEqual(parsed["volume"], 30)
        self.assertTrue(parsed["is_muted"])
        self.assertEqual(parsed["active_sink"], "Headset")
        self.assertEqual([sink["id"] for sink in parsed["sinks"]], ["sink_a", "sink_b"])
        self.assertEqual(parsed["icon"], "󰝟")
        self.assertEqual(status.parse_wpctl_volume("Volume: 0.60\n"), (60, False))
        self.assertEqual(
            status.parse_wpctl_volume("Volume: 1.20 [MUTED]\n"), (120, True)
        )

    def test_battery_reader_from_fake_sysfs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bat = root / "BAT0"
            bat.mkdir()
            (bat / "type").write_text("Battery\n", encoding="utf-8")
            (bat / "capacity").write_text("48\n", encoding="utf-8")
            (bat / "status").write_text("Discharging\n", encoding="utf-8")
            state = status.read_battery(root)
            self.assertEqual(state["capacity"], 48)
            self.assertEqual(state["state"], "discharging")
            self.assertFalse(state["connected"])
            self.assertEqual(state["label"], "Discharging")
            mains = root / "AC"
            mains.mkdir()
            (mains / "type").write_text("Mains\n", encoding="utf-8")
            (mains / "online").write_text("1\n", encoding="utf-8")
            self.assertTrue(status.read_battery(root)["connected"])
        self.assertEqual(status.read_battery("/nonexistent-power-supply")["label"], "No battery")

    def test_mpris_payload_and_empty_state(self) -> None:
        payload = "\x1f".join(
            [
                "Playing",
                "  Song   Title ",
                "Artist",
                "Album",
                "file:///tmp/art.png",
                "180000000",
                "60000000",
                "false",
                "Playlist",
            ]
        )
        parsed = status.parse_mpris_payload(payload)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["status"], "playing")
        self.assertEqual(parsed["title"], "Song Title")
        self.assertAlmostEqual(parsed["length"], 180.0)
        self.assertAlmostEqual(parsed["position"], 60.0)
        self.assertEqual(parsed["loop"], "Playlist")
        self.assertTrue(parsed["can_seek"])
        self.assertIsNone(status.parse_mpris_payload("too\x1fshort"))
        self.assertFalse(status.empty_mpris()["visible"])
        self.assertEqual(status.format_track_time(3661), "1:01:01")
        self.assertEqual(status.player_icon("Spotify"), "󰓇")
        self.assertEqual(status.player_label("firefox.instance"), "Firefox")

    def test_layouts_parser(self) -> None:
        self.assertEqual(
            status.parse_layouts(
                '{"layouts": [{"name": "center_tile", "symbol": "CT"}]}'
            ),
            [
                {
                    "name": "center_tile",
                    "label": "Center Tile",
                    "symbol": "CT",
                    "icon": data.layout_icon("CT"),
                }
            ],
        )
        self.assertEqual(status.parse_layouts("not json"), [])
        self.assertEqual(status.layout_display_name(""), "")

    def test_empty_status_is_complete(self) -> None:
        state = status.empty_status()
        self.assertEqual(
            set(state),
            {"wifi", "bluetooth", "audio", "brightness", "battery", "profile", "swaync", "mpris"},
        )
        self.assertEqual(state["profile"]["active"], "balanced")
        self.assertEqual(len(state["profile"]["profiles"]), 3)


class BarPopupStyleTests(unittest.TestCase):
    def test_popup_and_control_center_styles_are_emitted(self) -> None:
        settings = minimal_settings()
        style = bar_style(settings)
        for token in (
            ".peel-popup-panel",
            ".peel-calendar",
            ".peel-layout-item",
            "button.peel-cc-bar",
            ".peel-cc-tile",
            ".peel-cc-slider-block",
            ".peel-cc-scale",
            ".peel-cc-mpris",
            "button.peel-cc-power-action",
        ):
            self.assertIn(token, style)
        self.assertIn("border-radius: 999px", style)

    def test_popup_style_follows_font_and_radius_scale(self) -> None:
        base = minimal_settings()
        scaled = minimal_settings()
        scaled["appearance"]["font_scale"] = 1.25
        scaled["appearance"]["radius_scale"] = 1.25
        base_style = bar_style(base)
        scaled_style = bar_style(scaled)
        self.assertNotEqual(base_style, scaled_style)
        self.assertIn("/* geometry:", scaled_style)


if __name__ == "__main__":
    unittest.main()

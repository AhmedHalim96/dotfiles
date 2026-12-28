"""Tests for the stdlib status probes and generated popup CSS."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from peelbar import data, status
from peelbar.status.monitor import StatusMonitor
from peelbar.status.mpris_dbus import MprisWatcher
from peelgen.generators.bar_gtk import bar_style
from tests.support import minimal_settings

try:
    from peelbar.control_center import ControlCenter
    from peelbar.control_center.constants import PAGE_HOME

    HAVE_GTK_BINDINGS = True
except Exception:  # noqa: BLE001 - optional GI dependency in the pipx venv
    ControlCenter = None
    PAGE_HOME = 0
    HAVE_GTK_BINDINGS = False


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
            {"wifi", "bluetooth", "audio", "brightness", "battery", "profile", "notifications", "mpris"},
        )
        self.assertEqual(state["profile"]["active"], "balanced")
        self.assertEqual(len(state["profile"]["profiles"]), 3)

    def test_status_monitor_caches_detailed_mpris_for_light_polls(self) -> None:
        monitor = StatusMonitor(lambda _state: None)
        detailed = status.empty_status()
        detailed["mpris"] = {"visible": True, "title": "Song"}
        light = status.empty_status()
        with mock.patch(
            "peelbar.status.monitor.collect_status",
            side_effect=[detailed, light],
        ):
            first = monitor._collect(True, None)
            second = monitor._collect(False, None)
        self.assertTrue(first["mpris"]["visible"])
        self.assertEqual(second["mpris"]["title"], "Song")
        # Callback consumers must not be able to mutate the cached snapshot.
        second["mpris"]["title"] = "Changed"
        with mock.patch(
            "peelbar.status.monitor.collect_status",
            return_value=status.empty_status(),
        ):
            third = monitor._collect(False, None)
        self.assertEqual(third["mpris"]["title"], "Song")

    def test_mpris_watcher_builds_state_and_selects_playing_player(self) -> None:
        watcher = MprisWatcher(lambda _state: None)
        watcher.players = {
            "org.mpris.MediaPlayer2.spotify": {
                "PlaybackStatus": "Paused",
                "Metadata": {
                    "xesam:title": "Paused Song",
                    "xesam:artist": ["Artist"],
                    "mpris:length": 120_000_000,
                },
                "Position": 5_000_000,
                "CanSeek": True,
            },
            "org.mpris.MediaPlayer2.firefox.instance_1": {
                "PlaybackStatus": "Playing",
                "Metadata": {
                    "xesam:title": "Playing Song",
                    "xesam:artist": ["Artist Two"],
                    "xesam:album": "Album",
                    "mpris:length": 180_000_000,
                },
                "Position": 60_000_000,
                "Shuffle": True,
                "LoopStatus": "Track",
                "CanSeek": True,
            },
        }
        state = watcher._build_state()
        self.assertTrue(state["visible"])
        self.assertEqual(state["title"], "Playing Song")
        self.assertEqual(state["status"], "playing")
        self.assertEqual(state["player"], "firefox.instance_1")
        self.assertEqual(state["player_icon"], "󰈹")
        self.assertAlmostEqual(state["position"], 60.0)
        self.assertAlmostEqual(state["length"], 180.0)
        self.assertEqual(state["position_text"], "1:00")
        self.assertEqual(state["length_text"], "3:00")
        self.assertTrue(state["shuffle"])
        self.assertEqual(state["loop"], "Track")
        self.assertEqual(state["index"], 1)
        self.assertEqual(state["count"], 2)
        self.assertEqual(
            [item["active"] for item in state["players"]],
            [True, False],
        )

    def test_mpris_watcher_bridges_brief_stopped_transition(self) -> None:
        watcher = MprisWatcher(lambda _state: None)
        name = "org.mpris.MediaPlayer2.spotify"
        watcher.players = {
            name: {
                "PlaybackStatus": "Playing",
                "Metadata": {"xesam:title": "Song", "mpris:length": 100_000_000},
                "Position": 10_000_000,
            }
        }
        first = watcher._build_state()
        self.assertEqual(first["title"], "Song")
        watcher.players[name] = {"PlaybackStatus": "Stopped", "Metadata": {}}
        bridged = watcher._build_state()
        self.assertTrue(bridged["visible"])
        self.assertEqual(bridged["title"], "Song")
        watcher.stop_since[name] = time.monotonic() - 5.0
        self.assertFalse(watcher._build_state()["visible"])

    def test_status_monitor_emits_watcher_mpris_and_skips_poll_probe(self) -> None:
        received = []
        monitor = StatusMonitor(received.append)
        # Before the first full poll, watcher snapshots are cached only.
        monitor._on_mpris({"visible": True, "title": "Early", "position": 1.0})
        self.assertEqual(received, [])
        self.assertEqual(monitor._mpris_cache["title"], "Early")

        monitor._last_state = status.empty_status()

        class FakeWatcher:
            active = True

            def __init__(self) -> None:
                self.selected = None
                self.refreshed = False

            def set_selected_player(self, player) -> None:
                self.selected = player

            def refresh(self) -> None:
                self.refreshed = True

        watcher = FakeWatcher()
        monitor._watcher = watcher
        monitor._on_mpris(
            {
                "visible": True,
                "title": "Song",
                "status": "playing",
                "position": 12.0,
                "length": 180.0,
                "position_text": "0:12",
            }
        )
        self.assertEqual(received[-1]["mpris"]["title"], "Song")
        self.assertEqual(received[-1]["mpris"]["position_text"], "0:12")

        with mock.patch(
            "peelbar.status.monitor.collect_status",
            return_value=status.empty_status(),
        ) as collect:
            state = monitor._collect(True, None)
        self.assertEqual(state["mpris"]["title"], "Song")
        self.assertFalse(collect.call_args.kwargs["include_mpris"])

        monitor.set_selected_player("spotify")
        self.assertEqual(watcher.selected, "spotify")
        monitor.refresh()
        self.assertTrue(watcher.refreshed)
        # Mutating a consumer snapshot must not corrupt the shared cache.
        received[-1]["mpris"]["title"] = "Changed"
        self.assertEqual(monitor._mpris_cache["title"], "Song")


@unittest.skipUnless(HAVE_GTK_BINDINGS, "GTK bindings unavailable")
class ControlCenterUpdateTests(unittest.TestCase):
    def _center(self):
        center = object.__new__(ControlCenter)
        center.state = status.empty_status()
        center.page = PAGE_HOME
        return center

    def test_home_signature_ignores_mpris_progress_and_clock(self) -> None:
        center = self._center()
        initial = center._signature()
        mpris = status.empty_mpris()
        mpris.update(
            {
                "visible": True,
                "title": "Song",
                "artist": "Artist",
                "status": "playing",
                "position": 10.0,
                "length": 180.0,
                "position_text": "0:10",
            }
        )
        center.state["mpris"] = mpris
        # MPRIS progress and status are updated in place in the slot, so they
        # must not trigger a full panel rebuild/flash.
        self.assertEqual(center._signature(), initial)
        mpris["position"] = 42.0
        mpris["status"] = "paused"
        self.assertEqual(center._signature(), initial)
        # Real tile data changes still invalidate the page signature.
        center.state["wifi"]["ssid"] = "Home"
        center.state["wifi"]["connected"] = True
        self.assertNotEqual(center._signature(), initial)

    def test_mpris_slot_signature_ignores_progress_but_tracks_track(self) -> None:
        mpris = status.empty_mpris()
        mpris.update(
            {
                "visible": True,
                "title": "Song",
                "artist": "Artist",
                "art": "/tmp/art.png",
                "position": 10.0,
                "status": "playing",
            }
        )
        signature = ControlCenter._mpris_signature_for(mpris)
        changed = dict(mpris, position=55.0, status="paused")
        self.assertEqual(ControlCenter._mpris_signature_for(changed), signature)
        self.assertNotEqual(
            ControlCenter._mpris_signature_for(dict(mpris, title="Next")),
            signature,
        )
        self.assertNotEqual(
            ControlCenter._mpris_signature_for(dict(mpris, art="/tmp/next.png")),
            signature,
        )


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

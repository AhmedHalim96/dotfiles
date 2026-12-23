"""Tests for GTK bar module data sources, styling and dock client config."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from peelbar import data
from peelgen import dock_clients, modules
from peelgen.generators.bar_gtk import bar_style
from peelgen.generators.dock import dock_config, dock_theme
from tests.support import minimal_settings


class BarModuleDataTests(unittest.TestCase):
    def test_tags_state_groups_monitors_and_tracks_active_layout(self) -> None:
        state = data.build_tags_state(
            {
                "all_tags": [
                    {
                        "monitor": "HDMI-A-1",
                        "tags": [
                            {"index": 1, "is_active": False, "layout": "T"},
                            {"index": 2, "is_active": True, "layout": "DW"},
                        ],
                    },
                    {
                        "monitor": "eDP-1",
                        "tags": [{"index": 1, "is_active": True, "layout": "M"}],
                    },
                ]
            }
        )
        self.assertEqual(
            [tag["index"] for tag in state["tags"]["HDMI-A-1"]], [1, 2]
        )
        self.assertEqual(state["active_layout"]["HDMI-A-1"], "DW")
        self.assertEqual(state["active_layout"]["eDP-1"], "M")
        self.assertEqual(data.build_tags_state(None)["tags"], {})

    def test_keymode_hides_default_and_maps_known_modes(self) -> None:
        self.assertFalse(data.build_keymode_state({"keymode": "default"})["visible"])
        media = data.build_keymode_state({"keymode": "media"})
        self.assertTrue(media["visible"])
        self.assertEqual(media["label"], "MEDIA")
        apps = data.build_keymode_state({"keymode": "apps"})
        self.assertEqual(apps["label"], "APPS")

    def test_keyboard_layout_short_names(self) -> None:
        self.assertEqual(
            data.build_keyboard_state({"layout": "English (US)"})["short"], "US"
        )
        self.assertEqual(
            data.build_keyboard_state({"layout": "German"})["short"], "DE"
        )
        self.assertEqual(
            data.build_keyboard_state({"layout": "Spanish"})["short"], "ES"
        )

    def test_timer_state_reads_last_valid_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "timer_status.log"
            path.write_text(
                '{"text": "old"}\n{"text": "25:00", "class": "work idle"}\n',
                encoding="utf-8",
            )
            state = data.read_timer_state(path)
            self.assertEqual(state["text"], "25:00")
            self.assertEqual(state["class"], "work idle")
            self.assertEqual(state["stage"], "")
        self.assertIsNone(data.read_timer_state("/nonexistent/timer.log"))


class BarModuleLayoutTests(unittest.TestCase):
    def test_clients_module_retired_from_layout_catalog(self) -> None:
        self.assertNotIn("clients", modules.MODULE_KEYS)
        for monitor in ("HDMI-A-1", "eDP-1", "other"):
            layout = modules.default_layout(monitor)
            self.assertNotIn("clients", layout["left"])
            self.assertEqual(layout["left"][0], "workspaces")

    def test_gtk_style_uses_label_free_circle_tags(self) -> None:
        style = bar_style(minimal_settings())
        self.assertIn("button.peel-tag", style)
        self.assertIn("border-radius: 999px", style)
        self.assertIn("button.peel-tag.empty", style)
        self.assertIn("button.peel-tag.occupied", style)
        self.assertIn("button.peel-tag.active", style)
        self.assertIn("button.peel-tag.urgent", style)
        # The circle tags should not reserve a fixed numeric label width.
        self.assertNotIn("button.peel-tag {\n  min-width: 14px", style)

    def test_dock_config_carries_active_clients_switch(self) -> None:
        settings = minimal_settings()
        self.assertTrue(settings["dock"]["show_clients"])
        config = json.loads(dock_config(settings))
        self.assertTrue(config["show_clients"])
        self.assertIn("items", config)


if __name__ == "__main__":
    unittest.main()

class DockClientLogicTests(unittest.TestCase):
    def _client(self, client_id, monitor, tags, **extra):
        client = {
            "id": client_id,
            "title": f"Window {client_id}",
            "appid": "kitty",
            "monitor": monitor,
            "tags": list(tags),
            "is_visible": True,
            "is_focused": False,
            "is_minimized": False,
            "is_scratchpad": False,
            "is_namedscratchpad": False,
        }
        client.update(extra)
        return client

    def test_parse_all_tags_tracks_active_and_indices(self) -> None:
        active, indices = dock_clients.parse_all_tags(
            {
                "all_tags": [
                    {
                        "monitor": "HDMI-A-1",
                        "tags": [
                            {"index": 1, "is_active": False},
                            {"index": 2, "is_active": True},
                            {"index": 3, "is_active": False},
                        ],
                    },
                    {
                        "monitor": "eDP-1",
                        "tags": [{"index": 1, "is_active": True}],
                    },
                ]
            }
        )
        self.assertEqual(active["HDMI-A-1"], frozenset({2}))
        self.assertEqual(indices["HDMI-A-1"], (1, 2, 3))
        self.assertEqual(active["eDP-1"], frozenset({1}))

    def test_current_tag_clients_filters_tag_and_remembers_minimized(self) -> None:
        clients = {
            1: self._client(1, "HDMI-A-1", [1], is_visible=False),
            2: self._client(2, "HDMI-A-1", [2], is_visible=False),
            3: self._client(
                3,
                "HDMI-A-1",
                [],
                is_visible=False,
                is_minimized=True,
                is_scratchpad=True,
            ),
            4: self._client(4, "eDP-1", [1]),
            5: self._client(5, "HDMI-A-1", [1], is_scratchpad=True),
        }
        remembered: dict[int, tuple[int, ...]] = {3: (1,)}
        visible = dock_clients.current_tag_clients(
            clients, "HDMI-A-1", {1}, remembered
        )
        self.assertEqual([client["id"] for client in visible], [1, 3])

        # On tag 2, client 3 stays on its remembered tag 1 and disappears.
        visible = dock_clients.current_tag_clients(
            clients, "HDMI-A-1", {2}, remembered
        )
        self.assertEqual([client["id"] for client in visible], [2])

    def test_tag_memory_updates_and_minimized_guess(self) -> None:
        remembered = {9: (1,), 2: (1,)}
        clients = {
            1: self._client(1, "HDMI-A-1", [2]),
            2: self._client(
                2, "HDMI-A-1", [], is_minimized=True, is_scratchpad=True
            ),
            3: self._client(3, "HDMI-A-1", [], is_minimized=True),
        }
        dock_clients.refresh_remembered_tags(clients, remembered)
        self.assertEqual(remembered, {1: (2,), 2: (1,)})
        dock_clients.remember_minimized_guesses(
            clients, {"HDMI-A-1": frozenset({2})}, remembered
        )
        self.assertEqual(remembered[3], (2,))
        self.assertEqual(remembered[2], (1,))

    def test_client_context_data_matches_eww_snapshot(self) -> None:
        client = self._client(
            12,
            "eDP-1",
            [3],
            title="Terminal",
            appid="kitty",
            is_maximized=True,
            is_floating=False,
        )
        data = dock_clients.client_context_data(
            client,
            icon="kitty",
            tag_indices=(1, 2, 3),
            monitor_names=["HDMI-A-1", "eDP-1"],
        )
        self.assertEqual(data["title"], "Terminal")
        self.assertTrue(data["is_maximized"])
        self.assertEqual(
            [(tag["n"], tag["active"]) for tag in data["tags"]],
            [(1, False), (2, False), (3, True)],
        )
        self.assertEqual(
            [(item["name"], item["active"]) for item in data["monitors"]],
            [("HDMI-A-1", False), ("eDP-1", True)],
        )

    def test_client_action_mapping(self) -> None:
        self.assertEqual(
            dock_clients.client_action_function("maximize"), "togglemaximizescreen"
        )
        self.assertEqual(dock_clients.client_action_function("kill"), "killclient,force")
        self.assertIsNone(dock_clients.client_action_function("copy"))
        self.assertIsNone(dock_clients.client_action_function("bogus"))

    def test_dock_sections_hide_empty_move_active_pins_and_separate(self) -> None:
        pinned = [
            {"type": "app", "id": "floorp.desktop"},
            {"type": "separator"},
            {"type": "app", "id": "kitty.desktop"},
            {"type": "command", "name": "Player", "icon": "spotify", "command": "spotify"},
        ]
        clients = [
            self._client(1, "HDMI-A-1", [1], appid="floorp", title="Floorp"),
            self._client(
                2,
                "HDMI-A-1",
                [1],
                appid="Spotify",
                title="Spotify",
            ),
        ]

        def matches_pin(pin: dict, client: dict) -> bool:
            if pin.get("type") == "app":
                return client.get("appid") == str(pin.get("id", "")).removesuffix(".desktop")
            return client.get("appid") == "Spotify"

        def make_client(client: dict, pin_source_index):
            item = {
                "type": "client",
                "client_id": client["id"],
                "appid": client["appid"],
            }
            if pin_source_index is not None:
                item["pin_source_index"] = pin_source_index
            return item

        items = dock_clients.compose_dock_items(
            pinned,
            clients,
            matches_pin=matches_pin,
            make_client_item=make_client,
        )
        self.assertEqual([item["type"] for item in items], ["client", "client", "separator", "app"])
        self.assertEqual(items[0]["client_id"], 1)
        self.assertEqual(items[0]["pin_source_index"], 0)
        self.assertEqual(items[1]["client_id"], 2)
        self.assertEqual(items[1]["pin_source_index"], 3)
        self.assertEqual(items[3]["id"], "kitty.desktop")
        self.assertEqual(items[3]["source_index"], 2)

        # A pin and its active client share an identity so the dock can animate
        # the pinned icon sliding into the active zone and back.
        self.assertEqual(
            dock_clients.dock_item_identity({"type": "app", "source_index": 3}),
            dock_clients.dock_item_identity(
                {"type": "client", "client_id": 2, "pin_source_index": 3}
            ),
        )

        only_clients = dock_clients.compose_dock_items(
            [], clients, matches_pin=matches_pin, make_client_item=make_client
        )
        self.assertEqual([item["type"] for item in only_clients], ["client", "client"])

        only_pins = dock_clients.compose_dock_items(
            pinned, [], matches_pin=matches_pin, make_client_item=make_client
        )
        self.assertEqual([item["type"] for item in only_pins], ["app", "separator", "app", "command"])
        self.assertFalse(dock_clients.has_dock_content([{"type": "separator"}]))
        self.assertTrue(dock_clients.has_dock_content(only_pins))

    def test_dock_theme_includes_gnome_style_context_menu(self) -> None:
        style = dock_theme(minimal_settings())
        for token in ("@define-color dock_surface", "@define-color dock_error"):
            self.assertIn(token, style)
        for selector in (
            ".peel-menu {",
            "button.peel-menu-button",
            "button.peel-menu-button.on",
            "button.peel-menu-tag",
            "border-radius: 14px",
        ):
            self.assertIn(selector, style)

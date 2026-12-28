"""Tests for GTK bar module data sources, styling and dock client config."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peelbar import data
from peelgen import dock_clients, dock_entries, modules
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

    def test_gtk_style_restores_eww_numeric_tags(self) -> None:
        style = bar_style(minimal_settings())
        self.assertIn(".peel-tags", style)
        self.assertIn("button.peel-tag", style)
        self.assertIn("border: 4px double transparent", style)
        self.assertIn("padding: 0 7px", style)
        self.assertIn(".peel-tag-index", style)
        self.assertIn("button.peel-tag.occupied", style)
        self.assertIn("button.peel-tag.active", style)
        self.assertIn("button.peel-tag.urgent", style)
        self.assertIn("button.peel-tag:hover", style)
        tag_block = style.split("button.peel-tag {", 1)[1].split(
            ".peel-tag-index", 1
        )[0]
        # Workspace tags use the eww double-border chip, not circular dots.
        self.assertNotIn("border-radius: 999px", tag_block)
        self.assertIn("border-radius: 8px", tag_block)

    def test_dock_config_carries_active_clients_switch(self) -> None:
        settings = minimal_settings()
        self.assertTrue(settings["dock"]["show_clients"])
        self.assertTrue(settings["dock"]["show_previews"])
        config = json.loads(dock_config(settings))
        self.assertTrue(config["show_clients"])
        self.assertTrue(config["show_previews"])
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

    def test_client_context_menu_offers_group_actions_and_badge_count(self) -> None:
        client = self._client(12, "eDP-1", [1], title="Tab A", appid="floorp")
        windows = [
            {"type": "client", "client_id": 12, "title": "Tab A", "focused": True},
            {
                "type": "client",
                "client_id": 15,
                "title": "Tab B",
                "focused": False,
                "minimized": True,
            },
            {"type": "client", "client_id": 12, "title": "Duplicate"},
        ]
        data = dock_clients.client_context_data(
            client,
            icon="floorp",
            tag_indices=(1,),
            monitor_names=["eDP-1"],
            windows=windows,
        )
        self.assertEqual(data["window_count"], 2)
        self.assertEqual(
            [window["client_id"] for window in data["windows"]], [12, 15]
        )
        self.assertFalse(data["pinned"])
        sections = dock_clients.client_context_menu_sections(data)
        labels = [section.get("label") for section in sections if section.get("label")]
        self.assertIn("New Window", labels)
        self.assertIn("Pin to Dock", labels)
        self.assertNotIn("Window State", labels)
        self.assertNotIn("Move to Tag", labels)
        self.assertNotIn("Move to Monitor", labels)
        self.assertNotIn("Close Window", labels)
        self.assertNotIn("Force Kill Window", labels)
        self.assertNotIn("Windows (2)", labels)
        self.assertFalse(
            any(section.get("submenu") for section in sections)
        )
        by_action = {
            section.get("action"): section
            for section in sections
            if section.get("action")
        }
        self.assertEqual(by_action["pin"]["label"], "Pin to Dock")
        self.assertEqual(by_action["minimize-all"]["label"], "Minimize All Windows")
        self.assertEqual(by_action["minimize-all"]["argument"], "12,15")
        self.assertFalse(by_action["minimize-all"].get("danger"))
        self.assertEqual(by_action["close-all"]["label"], "Close All Windows")
        self.assertEqual(by_action["close-all"]["argument"], "12,15")
        self.assertTrue(by_action["close-all"]["danger"])

        pinned_sections = dock_clients.client_context_menu_sections(
            data | {"pinned": True}
        )
        pinned = next(
            section for section in pinned_sections if section.get("action") == "pin"
        )
        self.assertEqual(pinned["label"], "Unpin from Dock")

        all_minimized = {
            **data,
            "windows": [
                {**window, "minimized": True} for window in data["windows"]
            ],
        }
        restore_sections = dock_clients.client_context_menu_sections(all_minimized)
        restore = next(
            section
            for section in restore_sections
            if section.get("action") == "restore-all"
        )
        self.assertEqual(restore["label"], "Restore All Windows")

        single = dock_clients.client_context_menu_sections(data | {"windows": []})
        single_labels = [
            section.get("label") for section in single if section.get("label")
        ]
        self.assertIn("Pin to Dock", single_labels)
        self.assertNotIn("Window State", single_labels)
        self.assertNotIn("Move to Tag", single_labels)
        self.assertNotIn("Close Window", single_labels)
        self.assertNotIn("Close All Windows", single_labels)
        self.assertFalse(
            any(
                section.get("action") in ("minimize-all", "restore-all", "close-all")
                for section in single
            )
        )

        preview_sections = dock_clients.client_context_menu_sections(
            data | {"from_preview": True}
        )
        preview_labels = [
            section.get("label")
            for section in preview_sections
            if section.get("label")
        ]
        self.assertIn("Window State", preview_labels)
        self.assertIn("Move to Tag", preview_labels)
        self.assertIn("Copy Window Title", preview_labels)
        self.assertIn("Close Window", preview_labels)
        self.assertNotIn("Minimize All Windows", preview_labels)
        self.assertNotIn("Close All Windows", preview_labels)
        self.assertEqual(dock_clients.window_count_badge_text(None), "")
        self.assertEqual(dock_clients.window_count_badge_text(1), "")
        self.assertEqual(dock_clients.window_count_badge_text(2), "2")
        self.assertEqual(dock_clients.window_count_badge_text(9), "9")
        self.assertEqual(dock_clients.window_count_badge_text(10), "9+")

    def test_client_context_menu_builds_vertical_sections_and_submenus(self) -> None:
        client = self._client(
            12,
            "eDP-1",
            [2],
            title="Terminal",
            appid="kitty",
            is_maximized=True,
            is_floating=True,
        )
        data = dock_clients.client_context_data(
            client,
            icon="kitty",
            tag_indices=(1, 2, 3),
            monitor_names=["HDMI-A-1", "eDP-1"],
            from_preview=True,
        )
        sections = dock_clients.client_context_menu_sections(data)
        labels = [
            section.get("label")
            for section in sections
            if not section.get("separator") and not section.get("submenu")
        ]
        self.assertEqual(
            labels,
            [
                "New Window",
                "Pin to Dock",
                "Copy Window Title",
                "Close Window",
                "Force Kill Window",
            ],
        )
        self.assertTrue(sections[0].get("separator") is None)
        self.assertEqual(sections[0]["action"], "app-task")
        self.assertEqual(sections[0]["argument"], "builtin:new-window")
        self.assertTrue(sections[1].get("separator"))
        by_label = {
            section.get("label"): section
            for section in sections
            if section.get("label")
        }
        self.assertEqual(by_label["Pin to Dock"]["action"], "pin")
        state = by_label["Window State"]
        self.assertEqual(state["submenu"], "window-state")
        state_by_label = {
            item["label"]: item for item in state["items"] if not item.get("separator")
        }
        self.assertTrue(state_by_label["Maximize"]["active"])
        self.assertTrue(state_by_label["Floating"]["active"])
        self.assertFalse(state_by_label["Global"]["active"])
        tags = by_label["Move to Tag"]
        self.assertEqual(tags["submenu"], "move-tag")
        self.assertEqual(
            [(item["label"], item["active"]) for item in tags["items"]],
            [("Tag 1", False), ("Tag 2", True), ("Tag 3", False)],
        )
        monitors = by_label["Move to Monitor"]
        self.assertEqual(monitors["submenu"], "move-monitor")
        self.assertEqual(
            [(item["label"], item["active"]) for item in monitors["items"]],
            [("HDMI-A-1", False), ("eDP-1", True)],
        )
        self.assertTrue(sections[-1]["danger"])

        single_monitor = dock_clients.client_context_menu_sections(
            {
                **data,
                "monitors": [{"name": "eDP-1", "active": True}],
            }
        )
        self.assertNotIn(
            "Move to Monitor",
            [section.get("label") for section in single_monitor],
        )

    def test_client_context_menu_adds_app_specific_window_and_tab_tasks(self) -> None:
        floorp_entry = dock_entries.DesktopEntry(
            id="floorp.desktop",
            path=Path("/usr/share/applications/floorp.desktop"),
            name="Floorp",
            icon="floorp",
            exec="floorp %u",
            terminal=False,
            startup_wm_class="floorp",
            no_display=False,
            actions=(
                dock_entries.DesktopAction(
                    id="new-window",
                    name="Open a New Window",
                    exec="floorp --new-window %u",
                ),
                dock_entries.DesktopAction(
                    id="new-private-window",
                    name="Open a New Private Window",
                    exec="floorp --private-window %u",
                ),
            ),
        )
        floorp = self._client(20, "eDP-1", [1], appid="floorp", title="Floorp")
        data = dock_clients.client_context_data(
            floorp,
            icon="floorp",
            tag_indices=(1,),
            monitor_names=["eDP-1"],
            entry=floorp_entry,
        )
        tasks = data["app_tasks"]
        self.assertEqual(
            [task["label"] for task in tasks],
            ["New Window", "New Tab", "New Private Window"],
        )
        self.assertEqual(
            [task["argument"] for task in tasks],
            [
                "desktop:new-window",
                "builtin:new-tab",
                "desktop:new-private-window",
            ],
        )
        self.assertEqual(
            dock_clients.app_task_argv(
                floorp, floorp_entry, "desktop:new-window"
            ),
            ["floorp", "--new-window"],
        )
        self.assertEqual(
            dock_clients.app_task_argv(floorp, floorp_entry, "builtin:new-tab"),
            ["floorp", "--new-tab"],
        )
        self.assertEqual(
            dock_clients.app_task_argv(
                floorp, floorp_entry, "desktop:new-private-window"
            ),
            ["floorp", "--private-window"],
        )
        sections = dock_clients.client_context_menu_sections(data)
        self.assertEqual(
            [section.get("label") for section in sections[:3]],
            ["New Window", "New Tab", "New Private Window"],
        )

        chromium = self._client(21, "eDP-1", [1], appid="chromium", title="Chrome")
        chromium_entry = dock_entries.DesktopEntry(
            id="chromium.desktop",
            path=Path("/usr/share/applications/chromium.desktop"),
            name="Chromium",
            icon="chromium",
            exec="/usr/bin/chromium %U",
            terminal=False,
            startup_wm_class="chromium",
            no_display=False,
        )
        chromium_data = dock_clients.client_context_data(
            chromium,
            icon="chromium",
            tag_indices=(1,),
            monitor_names=["eDP-1"],
            entry=chromium_entry,
        )
        self.assertEqual(
            [task["label"] for task in chromium_data["app_tasks"]],
            ["New Window", "New Tab", "New Incognito Window"],
        )
        self.assertEqual(
            dock_clients.app_task_argv(
                chromium, chromium_entry, "builtin:new-private-window"
            ),
            ["/usr/bin/chromium", "--incognito"],
        )

        nautilus_entry = dock_entries.DesktopEntry(
            id="org.gnome.Nautilus.desktop",
            path=Path("/usr/share/applications/org.gnome.Nautilus.desktop"),
            name="Files",
            icon="system-file-manager",
            exec="nautilus --new-window %U",
            terminal=False,
            startup_wm_class="org.gnome.Nautilus",
            no_display=False,
            actions=(
                dock_entries.DesktopAction(
                    id="new-window",
                    name="New Window",
                    exec="nautilus --new-window",
                ),
            ),
        )
        nautilus = self._client(
            22, "eDP-1", [1], appid="org.gnome.Nautilus", title="Home"
        )
        nautilus_data = dock_clients.client_context_data(
            nautilus,
            icon="system-file-manager",
            tag_indices=(1,),
            monitor_names=["eDP-1"],
            entry=nautilus_entry,
        )
        self.assertEqual(
            [task["label"] for task in nautilus_data["app_tasks"]],
            ["New Window"],
        )
        self.assertEqual(
            dock_clients.app_task_argv(
                nautilus, nautilus_entry, "desktop:new-window"
            ),
            ["nautilus", "--new-window"],
        )

    def test_desktop_entry_parses_actions_and_exec_field_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apps = Path(tmp) / "applications"
            apps.mkdir()
            (apps / "demo.desktop").write_text(
                "\n".join(
                    [
                        "[Desktop Entry]",
                        "Type=Application",
                        "Name=Demo",
                        "Exec=demo %U %%done",
                        "Actions=new-window;new-tab;",
                        "",
                        "[Desktop Action new-window]",
                        "Name=New Window",
                        "Exec=demo --new-window %u",
                        "",
                        "[Desktop Action new-tab]",
                        "Name=New Tab",
                        "Exec=demo --new-tab %u",
                    ]
                ),
                encoding="utf-8",
            )
            with mock.patch.object(
                dock_entries, "application_dirs", return_value=[apps]
            ):
                entries = dock_entries.desktop_entries()
            entry = entries["demo.desktop"]
            self.assertEqual(
                [(action.id, action.name) for action in entry.actions],
                [("new-window", "New Window"), ("new-tab", "New Tab")],
            )
            self.assertEqual(
                dock_entries.desktop_exec_argv(entry.exec),
                ["demo", "%done"],
            )
            self.assertEqual(
                dock_entries.desktop_exec_argv(entry.actions[0].exec),
                ["demo", "--new-window"],
            )

    def test_pair_monitor_names_tolerates_scaled_geometry(self) -> None:
        monitors = {
            "HDMI-A-1": {"x": 0, "y": 0, "width": 1920, "height": 1080},
            "eDP-1": {"x": 1920, "y": 0, "width": 1599, "height": 899},
        }
        paired = dock_clients.pair_monitor_names(
            [(0, 0, 1920, 1080), (1920, 0, 1600, 900)], monitors
        )
        self.assertEqual(paired, ["HDMI-A-1", "eDP-1"])
        swapped = dock_clients.pair_monitor_names(
            [(1920, 0, 1600, 900), (0, 0, 1920, 1080)], monitors
        )
        self.assertEqual(swapped, ["eDP-1", "HDMI-A-1"])
        self.assertEqual(
            dock_clients.pair_monitor_names([(10, 10, 800, 600)], {}),
            [None],
        )

    def test_unpinned_client_identity_and_preview_merge_stay_stable(self) -> None:
        first = {"type": "client", "client_id": 1, "appid": "floorp"}
        replacement = {"type": "client", "client_id": 3, "appid": "floorp"}
        self.assertEqual(
            dock_clients.dock_item_identity(first),
            dock_clients.dock_item_identity(replacement),
        )
        existing = [
            {"client_id": 1, "appid": "floorp", "title": "A"},
            {"client_id": 2, "appid": "floorp", "title": "B"},
            {"client_id": 3, "appid": "floorp", "title": "C"},
        ]
        refreshed = [
            {"client_id": 3, "appid": "floorp", "title": "C2"},
            {"client_id": 2, "appid": "floorp", "title": "B2"},
            {"client_id": 4, "appid": "floorp", "title": "D"},
        ]
        merged = dock_clients.merge_preview_clients(existing, refreshed)
        # Closed window 1 drops out, remaining cards keep their order and
        # metadata updates, and new window 4 is appended.
        self.assertEqual(
            [(window["client_id"], window["title"]) for window in merged],
            [(2, "B2"), (3, "C2"), (4, "D")],
        )
        self.assertEqual(
            dock_clients.merge_preview_clients(existing, []),
            [],
        )

    def test_client_action_mapping(self) -> None:
        self.assertEqual(
            dock_clients.client_action_function("maximize"), "togglemaximizescreen"
        )
        self.assertEqual(dock_clients.client_action_function("kill"), "killclient,force")
        self.assertIsNone(dock_clients.client_action_function("copy"))
        self.assertIsNone(dock_clients.client_action_function("bogus"))

    def test_dock_pins_stay_fixed_and_attach_windows(self) -> None:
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
                "title": client.get("title", ""),
                "focused": bool(client.get("is_focused")),
                "minimized": bool(client.get("is_minimized")),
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
        # Pins keep their configured order even while their app is running.
        self.assertEqual(
            [item["type"] for item in items],
            ["app", "separator", "app", "command"],
        )
        self.assertEqual(
            [item["source_index"] for item in items], [0, 1, 2, 3]
        )
        self.assertEqual(
            [window["client_id"] for window in items[0]["windows"]], [1]
        )
        self.assertEqual(items[0]["window_count"], 1)
        self.assertEqual(
            [window["client_id"] for window in items[3]["windows"]], [2]
        )
        self.assertEqual(items[3]["window_count"], 1)
        self.assertNotIn("windows", items[2])

        self.assertEqual(
            dock_clients.dock_item_identity({"type": "app", "source_index": 3}),
            dock_clients.dock_item_identity(
                {"type": "client", "client_id": 2, "pin_source_index": 3}
            ),
        )

        only_clients = dock_clients.compose_dock_items(
            [], clients, matches_pin=matches_pin, make_client_item=make_client
        )
        self.assertEqual(
            [item["type"] for item in only_clients], ["client", "client"]
        )

        only_pins = dock_clients.compose_dock_items(
            pinned, [], matches_pin=matches_pin, make_client_item=make_client
        )
        self.assertEqual(
            [item["type"] for item in only_pins],
            ["app", "separator", "app", "command"],
        )
        self.assertFalse(dock_clients.has_dock_content([{"type": "separator"}]))
        self.assertTrue(dock_clients.has_dock_content(only_pins))

    def test_unpinned_windows_group_by_app_like_macos(self) -> None:
        pinned = [{"type": "app", "id": "kitty.desktop"}]
        clients = [
            self._client(1, "HDMI-A-1", [1], appid="floorp", title="Tab A"),
            self._client(2, "HDMI-A-1", [1], appid="kitty", title="Terminal"),
            self._client(
                3,
                "HDMI-A-1",
                [1],
                appid="floorp",
                title="Tab B",
                is_focused=True,
            ),
        ]

        def matches_pin(pin: dict, client: dict) -> bool:
            return client.get("appid") == str(pin.get("id", "")).removesuffix(".desktop")

        def make_client(client: dict, pin_source_index):
            return {
                "type": "client",
                "client_id": client["id"],
                "appid": client["appid"],
                "title": client.get("title", ""),
                "focused": bool(client.get("is_focused")),
                "minimized": bool(client.get("is_minimized")),
            }

        items = dock_clients.compose_dock_items(
            pinned,
            clients,
            matches_pin=matches_pin,
            make_client_item=make_client,
        )
        self.assertEqual(
            [item["type"] for item in items], ["client", "separator", "app"]
        )
        floorp = items[0]
        self.assertEqual(floorp["appid"], "floorp")
        self.assertEqual(floorp["window_count"], 2)
        self.assertEqual(
            [window["client_id"] for window in floorp["windows"]], [1, 3]
        )
        self.assertTrue(floorp["focused"])
        kitty = items[2]
        self.assertEqual(kitty["id"], "kitty.desktop")
        self.assertEqual(kitty["source_index"], 0)
        self.assertEqual(kitty["window_count"], 1)
        self.assertEqual(kitty["windows"][0]["client_id"], 2)

        hidden_clients = dock_clients.compose_dock_items(
            pinned,
            clients,
            matches_pin=matches_pin,
            make_client_item=make_client,
            include_unpinned=False,
        )
        self.assertEqual([item["type"] for item in hidden_clients], ["app"])
        self.assertEqual(hidden_clients[0]["window_count"], 1)

    def test_preview_grid_layout_wraps_and_fits_monitor(self) -> None:
        one = dock_clients.preview_grid_layout(1, 1920)
        self.assertEqual((one["cols"], one["rows"]), (1, 1))
        self.assertEqual((one["width"], one["height"]), (240, 196))

        five = dock_clients.preview_grid_layout(5, 1920)
        self.assertEqual((five["cols"], five["rows"]), (4, 2))
        self.assertEqual((five["width"], five["height"]), (924, 380))

        narrow = dock_clients.preview_grid_layout(5, 600)
        self.assertEqual((narrow["cols"], narrow["rows"]), (2, 3))
        self.assertEqual((narrow["width"], narrow["height"]), (468, 564))

        empty = dock_clients.preview_grid_layout(0, 1920)
        self.assertEqual((empty["cols"], empty["rows"]), (0, 0))

    def test_preview_cards_match_monitor_aspect_ratio(self) -> None:
        wide = dock_clients.preview_card_size(1920, 1080)
        self.assertEqual((wide["thumb_w"], wide["thumb_h"]), (200, 113))
        self.assertEqual((wide["card_w"], wide["card_h"]), (216, 165))

        class16x10 = dock_clients.preview_card_size(1920, 1200)
        self.assertEqual(
            (class16x10["thumb_w"], class16x10["thumb_h"]), (200, 125)
        )
        self.assertEqual(
            (class16x10["card_w"], class16x10["card_h"]), (216, 177)
        )

        portrait = dock_clients.preview_card_size(1080, 1920)
        self.assertEqual(
            (portrait["thumb_w"], portrait["thumb_h"]), (104, 184)
        )
        self.assertEqual(
            (portrait["card_w"], portrait["card_h"]), (120, 236)
        )

        layout = dock_clients.preview_grid_layout(
            5,
            1920,
            card_w=wide["card_w"],
            card_h=wide["card_h"],
        )
        self.assertEqual((layout["cols"], layout["rows"]), (4, 2))
        self.assertEqual((layout["width"], layout["height"]), (924, 366))

    def test_preview_controls_place_global_left_actions_right_and_floating_bottom_right(self) -> None:
        controls = dock_clients.preview_control_layout(216, 172)
        centers = {
            name: controls[name]["center"]
            for name in dock_clients.PREVIEW_CONTROLS
        }
        self.assertEqual(
            list(centers),
            ["global", "maximize", "minimize", "close", "floating"],
        )
        self.assertLess(centers["global"][0], centers["maximize"][0])
        self.assertLess(centers["maximize"][0], centers["minimize"][0])
        self.assertLess(centers["minimize"][0], centers["close"][0])
        self.assertEqual(centers["global"][1], centers["close"][1])
        self.assertEqual(centers["floating"][0], centers["close"][0])
        self.assertGreater(centers["floating"][1], centers["close"][1])
        rects = [controls[name]["rect"] for name in dock_clients.PREVIEW_CONTROLS]
        self.assertLessEqual(rects[0][0] + rects[0][2], rects[1][0])
        self.assertLessEqual(rects[1][0] + rects[1][2], rects[2][0])
        self.assertLessEqual(rects[2][0] + rects[2][2], rects[3][0])
        self.assertGreaterEqual(rects[0][0], 0)
        self.assertLessEqual(rects[3][0] + rects[3][2], 216)
        floating_rect = controls["floating"]["rect"]
        self.assertGreater(floating_rect[1], controls["close"]["rect"][1])
        self.assertGreaterEqual(floating_rect[0], 0)
        self.assertLessEqual(floating_rect[0] + floating_rect[2], 216)
        self.assertLessEqual(floating_rect[1] + floating_rect[3], 172)

    def test_dock_pin_toggle_adds_and_removes_app_items(self) -> None:
        client = {"appid": "kitty"}

        def matches_pin(item: dict, other: dict) -> bool:
            return (
                item.get("type") == "app"
                and item.get("id") == f"{other.get('appid')}.desktop"
            )

        items = [
            {"type": "app", "id": "floorp.desktop"},
            {"type": "app", "id": "kitty.desktop"},
        ]
        same, changed = dock_clients.update_dock_pins(
            items,
            client,
            "kitty.desktop",
            matches_pin=matches_pin,
            pin=True,
        )
        self.assertFalse(changed)
        self.assertEqual(same, items)

        removed, changed = dock_clients.update_dock_pins(
            items,
            client,
            "kitty.desktop",
            matches_pin=matches_pin,
            pin=False,
        )
        self.assertTrue(changed)
        self.assertEqual(removed, [{"type": "app", "id": "floorp.desktop"}])
        self.assertEqual(len(items), 2)

        added, changed = dock_clients.update_dock_pins(
            removed,
            client,
            "kitty.desktop",
            matches_pin=matches_pin,
            pin=True,
        )
        self.assertTrue(changed)
        self.assertEqual(
            added,
            [
                {"type": "app", "id": "floorp.desktop"},
                {"type": "app", "id": "kitty.desktop"},
            ],
        )
        no_id, changed = dock_clients.update_dock_pins(
            removed,
            {"appid": "unknown"},
            None,
            matches_pin=matches_pin,
            pin=True,
        )
        self.assertFalse(changed)
        self.assertEqual(no_id, removed)

    def test_dock_row_positions_stay_stable_for_pinned_items(self) -> None:
        row_w, entries = dock_clients.dock_row_positions(
            100.0, [20.0, 20.0, 20.0], 10.0
        )
        self.assertEqual(row_w, 80.0)
        self.assertEqual(
            [entry["center"] for entry in entries], [20.0, 50.0, 80.0]
        )

        shifted_w, shifted = dock_clients.dock_row_positions(
            100.0, [20.0, 20.0, 20.0], 10.0, {1: 5.0}
        )
        self.assertEqual(shifted_w, row_w)
        self.assertEqual(shifted[0]["center"], 20.0)
        self.assertEqual(shifted[1]["center"], 55.0)
        self.assertEqual(shifted[2]["center"], 80.0)
        # Widths remain base widths; hover scale never enters the row layout.
        self.assertEqual([entry["width"] for entry in shifted], [20.0] * 3)

    def test_dock_theme_includes_traditional_vertical_context_menu(self) -> None:
        style = dock_theme(minimal_settings())
        for token in ("@define-color dock_surface", "@define-color dock_error"):
            self.assertIn(token, style)
        for selector in (
            ".peel-menu {",
            ".peel-menu-header",
            "button.peel-menu-item",
            "button.peel-menu-item.active",
            "button.peel-menu-item.danger",
            ".peel-menu-arrow",
            "border-radius: 8px",
        ):
            self.assertIn(selector, style)
        for obsolete in (
            "peel-menu-button",
            "peel-menu-tag",
            "peel-menu-monitor",
            "peel-menu-section-label",
        ):
            self.assertNotIn(obsolete, style)

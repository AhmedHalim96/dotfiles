"""Tests for Mango custom keybinding settings and generated config."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from peelgen.generators.mango import mango_conf
from peelgen.mango_keybinds import (
    action_choices,
    current_mango_keybindings,
    format_keybinding,
    merge_keybindings,
    mode_choices,
)
from peelgen.schema import DEFAULTS, normalize_mango_binding, sanitize
from peelgen.settings_pages import find_page


def _settings() -> dict:
    return sanitize(copy.deepcopy(DEFAULTS))


class MangoKeybindingTests(unittest.TestCase):
    def test_default_keybindings_are_empty(self) -> None:
        self.assertEqual(_settings()["mango"]["keybindings"], [])

    def test_normalizes_modifiers_modes_args_and_labels(self) -> None:
        self.assertEqual(
            normalize_mango_binding(
                {
                    "mode": "default",
                    "mods": "ctrl+super",
                    "key": "t",
                    "action": "spawn",
                    "args": "kitty --single-instance",
                    "label": "  Open\n terminal  ",
                }
            ),
            {
                "mode": "default",
                "mods": "CTRL+SUPER",
                "key": "t",
                "action": "spawn",
                "args": "kitty --single-instance",
                "label": "Open terminal",
            },
        )
        self.assertEqual(
            normalize_mango_binding(
                {"mods": "none", "key": "Print", "action": "spawn_shell"}
            )["mods"],
            "NONE",
        )
        self.assertEqual(
            normalize_mango_binding(
                {"mods": "", "key": "1", "action": "view", "args": "1,0"}
            )["mode"],
            "default",
        )

    def test_rejects_invalid_bindings(self) -> None:
        bad = (
            {},
            {"key": "t", "action": "spawn", "mods": "HYPER"},
            {"key": "a,b", "action": "spawn", "mods": "SUPER"},
            {"key": "t", "action": "spawn a", "mods": "SUPER"},
            {"key": "t", "action": "spawn", "mode": "bad mode"},
            {"key": "t", "action": "spawn", "args": "line\nbreak"},
            {"key": "t", "action": "spawn", "mods": "NONE+SUPER"},
        )
        for raw in bad:
            self.assertIsNone(normalize_mango_binding(raw), raw)

    def test_sanitize_drops_invalid_and_duplicate_shortcuts(self) -> None:
        settings = _settings()
        settings["mango"]["keybindings"] = [
            {
                "mode": "default",
                "mods": "super",
                "key": "t",
                "action": "spawn",
                "args": "kitty",
                "label": "Terminal",
            },
            {
                "mode": "default",
                "mods": "SUPER",
                "key": "t",
                "action": "spawn",
                "args": "foot",
            },
            {
                "mode": "media",
                "mods": "NONE",
                "key": "space",
                "action": "spawn",
                "args": "playerctl play-pause",
            },
            {"mode": "default", "mods": "SUPER", "key": "bad key", "action": "spawn"},
            "not a dict",
        ]
        cleaned = sanitize(settings)["mango"]["keybindings"]
        self.assertEqual(
            [binding["args"] for binding in cleaned],
            ["kitty", "playerctl play-pause"],
        )
        self.assertEqual(cleaned[1]["mode"], "media")

    def test_generated_config_groups_bindings_by_key_mode(self) -> None:
        settings = _settings()
        settings["apps"]["gtklock"]["enabled"] = True
        settings["mango"]["keybindings"] = [
            {
                "mode": "default",
                "mods": "SUPER+SHIFT",
                "key": "t",
                "action": "spawn",
                "args": "kitty",
                "label": "Terminal",
            },
            {
                "mode": "media",
                "mods": "NONE",
                "key": "space",
                "action": "spawn",
                "args": "playerctl play-pause",
                "label": "",
            },
            {
                "mode": "default",
                "mods": "SUPER",
                "key": "1",
                "action": "view",
                "args": "1,0",
                "label": "",
            },
        ]
        settings = sanitize(settings)
        lines = mango_conf(settings).splitlines()
        start = lines.index("# Custom keybindings (managed by Peel Settings).")
        self.assertEqual(
            lines[start + 1 :],
            [
                "# Lock screen (the logind bridge also handles loginctl lock-session).",
                "key_mode=default",
                "bind=SUPER+ALT,l,spawn,gtklock",
                "bind=SUPER+SHIFT,t,spawn,kitty",
                "key_mode=media",
                "bind=NONE,space,spawn,playerctl play-pause",
                "key_mode=default",
                "bind=SUPER,1,view,1,0",
            ],
        )

    def test_empty_keybindings_leave_existing_generated_shape(self) -> None:
        settings = _settings()
        settings["apps"]["gtklock"]["enabled"] = False
        rendered = mango_conf(sanitize(settings))
        self.assertNotIn("key_mode=", rendered)
        self.assertNotIn("kitt", rendered)

    def test_mango_page_exposes_keybindings_subtab_and_search_terms(self) -> None:
        page = find_page("mango")
        self.assertIsNotNone(page)
        self.assertIn(("keybindings", "Keybindings"), page.subtabs)
        self.assertIn("keybindings", page.keywords)
        self.assertIn("shortcut", page.keywords)


class MangoKeybindReaderTests(unittest.TestCase):
    def test_reads_sources_modes_arguments_and_ignores_noise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mango = Path(tmp)
            (mango / "conf.d").mkdir()
            (mango / "conf.d/keybinds.conf").write_text(
                "\n".join(
                    [
                        "# comment",
                        "malformed",
                        "key_mode=default",
                        "bind=SUPER,t,spawn,kitty",
                        "bind=SUPER+SHIFT,q,killclient",
                        "key_mode=media",
                        "bind=NONE,XF86AudioPlay,spawn,playerctl play-pause",
                        "key_mode=apps",
                        "bind=SUPER,a,spawn,foot,--,arg",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (mango / "conf.d/extra.conf").write_text(
                "\n".join(
                    [
                        "key_mode=resize",
                        "bind=SUPER,h,resizewin,+0,-50",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (mango / "config.conf").write_text(
                "\n".join(
                    [
                        "source=~/.config/mango/conf.d/keybinds.conf",
                        "source=conf.d/extra.conf",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            # Redirect the home-relative source line to this temp directory.
            config = (mango / "config.conf").read_text(encoding="utf-8")
            config = config.replace(
                "~/.config/mango", str(mango)
            )
            (mango / "config.conf").write_text(config, encoding="utf-8")

            entries = current_mango_keybindings(mango)
            self.assertEqual(
                [
                    (e["mode"], e["mods"], e["key"], e["action"], e["args"], e["source"])
                    for e in entries
                ],
                [
                    (
                        "default",
                        "SUPER",
                        "t",
                        "spawn",
                        "kitty",
                        "keybinds.conf",
                    ),
                    (
                        "default",
                        "SUPER+SHIFT",
                        "q",
                        "killclient",
                        "",
                        "keybinds.conf",
                    ),
                    (
                        "media",
                        "NONE",
                        "XF86AudioPlay",
                        "spawn",
                        "playerctl play-pause",
                        "keybinds.conf",
                    ),
                    (
                        "apps",
                        "SUPER",
                        "a",
                        "spawn",
                        "foot,--,arg",
                        "keybinds.conf",
                    ),
                    ("resize", "SUPER", "h", "resizewin", "+0,-50", "extra.conf"),
                ],
            )

    def test_falls_back_to_keybinds_when_config_conf_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mango = Path(tmp)
            (mango / "conf.d").mkdir()
            (mango / "conf.d/keybinds.conf").write_text(
                "bind=ALT,Return,spawn,kitty\n", encoding="utf-8"
            )
            entries = current_mango_keybindings(mango)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["mode"], "default")
            self.assertEqual(entries[0]["mods"], "ALT")

    def test_action_and_mode_choices_include_config_and_custom_actions(self) -> None:
        choices = action_choices(
            [{"action": "spawn", "mode": "hyper"}, {"action": "custom_action"}]
        )
        actions = [item["action"] for item in choices]
        self.assertEqual(actions.count("spawn"), 1)
        self.assertEqual(actions[-1], "custom_action")
        self.assertEqual(choices[-1]["title"], "Custom Mango action")
        self.assertEqual(
            mode_choices([{"mode": "hyper"}], [{"mode": "default"}]),
            ["default", "common", "media", "apps", "resize", "comboview", "hyper"],
        )
        self.assertEqual(
            format_keybinding("SUPER+SHIFT", "t"), "SUPER + SHIFT + t"
        )
        self.assertEqual(format_keybinding("NONE", "space"), "space")


class MangoKeybindMergeTests(unittest.TestCase):
    @staticmethod
    def _binding(mode, mods, key, action, args="", source="keybinds.conf"):
        return {
            "mode": mode,
            "mods": mods,
            "key": key,
            "action": action,
            "args": args,
            "label": "",
            "source": source,
        }

    def test_merges_current_and_managed_rows_in_place(self) -> None:
        current = [
            self._binding("default", "SUPER", "t", "spawn", "kitty"),
            self._binding("default", "SUPER", "q", "killclient"),
            self._binding("default", "SUPER+ALT", "l", "spawn", "gtklock", "peel.conf"),
        ]
        managed = [
            {
                "mode": "default",
                "mods": "SUPER",
                "key": "t",
                "action": "spawn",
                "args": "foot",
                "label": "",
            },
            {
                "mode": "media",
                "mods": "NONE",
                "key": "space",
                "action": "spawn",
                "args": "playerctl play-pause",
                "label": "",
            },
        ]
        rows = merge_keybindings(current, managed)
        self.assertEqual(
            [
                (
                    row["binding"]["mode"],
                    row["binding"]["mods"],
                    row["binding"]["key"],
                    row["binding"]["action"],
                    row["binding"]["args"],
                    row["managed"],
                    row["source"],
                    row["original_current"] is not None,
                )
                for row in rows
            ],
            [
                (
                    "default",
                    "SUPER",
                    "t",
                    "spawn",
                    "foot",
                    True,
                    "keybinds.conf",
                    True,
                ),
                (
                    "default",
                    "SUPER",
                    "q",
                    "killclient",
                    "",
                    False,
                    "keybinds.conf",
                    True,
                ),
                (
                    "default",
                    "SUPER+ALT",
                    "l",
                    "spawn",
                    "gtklock",
                    False,
                    "peel.conf",
                    True,
                ),
                (
                    "media",
                    "NONE",
                    "space",
                    "spawn",
                    "playerctl play-pause",
                    True,
                    "peel.conf",
                    False,
                ),
            ],
        )
        # Reverting a managed override restores the original hand-written entry.
        self.assertEqual(
            rows[0]["original_current"]["args"], "kitty"
        )

    def test_managed_peel_conf_entry_has_no_original_to_revert_to(self) -> None:
        current = [
            self._binding("default", "SUPER", "t", "spawn", "kitty", "peel.conf")
        ]
        managed = [
            {
                "mode": "default",
                "mods": "SUPER",
                "key": "t",
                "action": "spawn",
                "args": "kitty",
                "label": "",
            }
        ]
        rows = merge_keybindings(current, managed)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["managed"])
        self.assertIsNone(rows[0]["original_current"])

    def test_matches_shortcuts_regardless_of_modifier_order(self) -> None:
        current = [
            self._binding("default", "alt+super", "Left", "viewtoleft", "0")
        ]
        managed = [
            {
                "mode": "default",
                "mods": "SUPER+ALT",
                "key": "Left",
                "action": "viewtoleft",
                "args": "0",
                "label": "",
            }
        ]
        rows = merge_keybindings(current, managed)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["managed"])
        self.assertIsNotNone(rows[0]["original_current"])


if __name__ == "__main__":
    unittest.main()

"""Tests for the generated Zed theme family and its outputs."""

from __future__ import annotations

import copy
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gen_config as gen
from peelgen import outputs as outputs_mod
from peelgen.common import contrast_ratio
from peelgen.generators import zed
from peelgen.generators.kitty import ansi_palette
from peelgen.schema import DEFAULTS, TargetDirs, sanitize

HEX_COLOR = re.compile(r"^#[0-9a-f]{6}([0-9a-f]{2})?$", re.IGNORECASE)


def _base_settings() -> dict:
    return sanitize(copy.deepcopy(DEFAULTS))


def _light_settings() -> dict:
    settings = _base_settings()
    settings["colors"].update(
        {
            "primary": "#2266cc",
            "secondary": "#557722",
            "background": "#f7f4ef",
            "fg": "#1b1d20",
            "info": "#007f99",
            "warning": "#8a5a00",
            "error": "#b3261e",
            "text_dim": "#5a6068",
            "green": "#2f7d32",
            "yellow": "#8a6d00",
            "red": "#b3261e",
            "orange": "#a34a00",
            "blue": "#2948a0",
            "bt_blue": "#1e5f9c",
        }
    )
    return sanitize(settings)


def _temp_dirs(root: Path) -> TargetDirs:
    return TargetDirs(
        eww=root / "config/eww",
        mango=root / "config/mango",
        kitty=root / "config/kitty",
        fuzzel=root / "config/fuzzel",
        strata=root / "config/strata",
        yazi=root / "config/yazi",
        nvim=root / "config/nvim",
        zed=root / "config/zed",
        starship=root / "config/starship.toml",
        copyq=root / "config/copyq",
        swaync=root / "config/swaync",
        bar=root / "config/peel-bar",
        dock=root / "config/peel-dock",
        launcher=root / "config/peel-launcher",
        peel=root / "config/peel",
        kvantum=root / "config/Kvantum",
        gtklock=root / "config/gtklock",
        themes=root / "local/share/themes",
        gtk3=root / "config/gtk-3.0",
        gtk4=root / "config/gtk-4.0",
        systemd_user=root / "config/systemd/user",
        runtime=root / "local/share/peel-settings",
        floorp_base=root / "floorp",
        floorp=None,
    )


def _assert_hex(case: unittest.TestCase, value: str, label: str) -> None:
    case.assertIsInstance(value, str, label)
    case.assertRegex(value, HEX_COLOR, label)


class ZedThemeTests(unittest.TestCase):
    def test_theme_family_is_deterministic_and_follows_schema_shape(self) -> None:
        settings = _base_settings()
        first = zed.zed_theme(settings)
        self.assertEqual(first, zed.zed_theme(settings))
        self.assertTrue(first.endswith("\n"))

        data = json.loads(first)
        self.assertEqual(set(data), {"$schema", "name", "author", "themes"})
        self.assertEqual(data["$schema"], zed.ZED_SCHEMA)
        self.assertEqual(data["name"], "Peel")
        self.assertEqual(data["author"], "Peel Settings")
        self.assertEqual(len(data["themes"]), 1)

        theme = data["themes"][0]
        self.assertEqual(theme["name"], "Peel Dark")
        self.assertEqual(theme["appearance"], "dark")
        self.assertEqual(zed.zed_theme_name(settings), "Peel Dark")
        style = theme["style"]
        self.assertGreaterEqual(len(style), 135)
        for key in (
            "accents",
            "background",
            "background.appearance",
            "border",
            "border.focused",
            "border.selected",
            "border.transparent",
            "elevated_surface.background",
            "element.background",
            "element.hover",
            "element.active",
            "element.selected",
            "ghost_element.background",
            "text",
            "text.muted",
            "text.placeholder",
            "text.disabled",
            "text.accent",
            "icon",
            "icon.accent",
            "status_bar.background",
            "title_bar.background",
            "toolbar.background",
            "tab_bar.background",
            "tab.inactive_background",
            "tab.active_background",
            "search.match_background",
            "panel.background",
            "editor.foreground",
            "editor.background",
            "editor.gutter.background",
            "editor.line_number",
            "editor.active_line_number",
            "terminal.background",
            "terminal.foreground",
            "terminal.ansi.background",
            "terminal.ansi.black",
            "terminal.ansi.red",
            "terminal.ansi.bright_white",
            "terminal.ansi.dim_black",
            "link_text.hover",
            "players",
            "syntax",
        ):
            self.assertIn(key, style)
        self.assertEqual(style["background.appearance"], "opaque")
        self.assertEqual(style["background"], settings["colors"]["background"])
        self.assertEqual(style["border.transparent"], "#00000000")

        for key, value in style.items():
            if key in ("background.appearance", "accents", "players", "syntax"):
                continue
            _assert_hex(self, value, f"style.{key}")

        self.assertIsInstance(style["accents"], list)
        self.assertGreaterEqual(len(style["accents"]), 3)
        for index, value in enumerate(style["accents"]):
            _assert_hex(self, value, f"style.accents[{index}]")
        self.assertIn(style["text.accent"], style["accents"])

        self.assertIsInstance(style["players"], list)
        self.assertEqual(len(style["players"]), len(style["accents"]))
        for index, player in enumerate(style["players"]):
            self.assertEqual(
                set(player), {"cursor", "background", "selection"}, index
            )
            for key, value in player.items():
                _assert_hex(self, value, f"style.players[{index}].{key}")

        syntax = style["syntax"]
        for key in (
            "attribute",
            "boolean",
            "comment",
            "comment.doc",
            "constant",
            "constructor",
            "embedded",
            "emphasis",
            "emphasis.strong",
            "enum",
            "function",
            "hint",
            "keyword",
            "label",
            "link_text",
            "link_uri",
            "namespace",
            "number",
            "operator",
            "predictive",
            "preproc",
            "primary",
            "property",
            "punctuation",
            "punctuation.bracket",
            "selector",
            "string",
            "string.escape",
            "string.regex",
            "tag",
            "text.literal",
            "title",
            "type",
            "variable",
            "variant",
        ):
            self.assertIn(key, syntax)
        for key, entry in syntax.items():
            self.assertEqual(
                set(entry), {"color", "font_style", "font_weight"}, key
            )
            _assert_hex(self, entry["color"], f"syntax.{key}.color")
            self.assertIn(entry["font_style"], (None, "italic", "oblique"), key)
            self.assertIn(
                entry["font_weight"],
                (None, 100, 200, 300, 400, 500, 600, 700, 800, 900),
                key,
            )
        self.assertEqual(syntax["comment"]["font_style"], "italic")
        self.assertEqual(syntax["emphasis.strong"]["font_weight"], 700)

        self.assertGreaterEqual(
            contrast_ratio(style["text"], style["surface.background"]), 4.5
        )
        self.assertGreaterEqual(
            contrast_ratio(style["editor.foreground"], style["editor.background"]),
            7.0,
        )

    def test_ansi_terminal_colors_match_kitty_palette(self) -> None:
        settings = _base_settings()
        style = zed.zed_theme_data(settings)["themes"][0]["style"]
        for name, value in ansi_palette(settings).items():
            self.assertEqual(style[f"terminal.ansi.{name}"], value, name)
        self.assertEqual(
            style["terminal.foreground"], style["editor.foreground"]
        )
        self.assertEqual(
            style["terminal.background"], style["editor.background"]
        )

    def test_light_palette_produces_light_theme(self) -> None:
        settings = _light_settings()
        data = zed.zed_theme_data(settings)
        theme = data["themes"][0]
        self.assertEqual(theme["name"], "Peel Light")
        self.assertEqual(theme["appearance"], "light")
        self.assertEqual(zed.zed_theme_name(settings), "Peel Light")
        style = theme["style"]
        self.assertEqual(style["background"], settings["colors"]["background"])
        self.assertGreaterEqual(
            contrast_ratio(style["text"], style["surface.background"]), 4.5
        )
        self.assertGreaterEqual(
            contrast_ratio(
                style["editor.foreground"], style["editor.background"]
            ),
            7.0,
        )
        # The editor base is darkened away from the near-white background.
        self.assertNotEqual(style["background"], style["editor.background"])

    def test_sanitizer_defaults_and_preserves_zed_enabled(self) -> None:
        raw = copy.deepcopy(DEFAULTS)
        del raw["apps"]["zed"]
        self.assertEqual(sanitize(raw)["apps"]["zed"], {"enabled": True})

        raw = copy.deepcopy(DEFAULTS)
        raw["apps"]["zed"] = {"enabled": False, "extra": "ignored"}
        self.assertEqual(sanitize(raw)["apps"]["zed"], {"enabled": False})

        self.assertIn("zed", DEFAULTS["apps"])

    def test_validation_helper_accepts_generated_and_flags_broken_files(self) -> None:
        settings = _base_settings()
        data = zed.zed_theme_data(settings)
        self.assertEqual(zed.zed_theme_errors(zed.zed_theme(settings)), [])

        errors = zed.zed_theme_errors("not json")
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Zed:"))

        errors = zed.zed_theme_errors("[]")
        self.assertEqual(errors, ["Zed: theme file must contain a JSON object"])

        errors = zed.zed_theme_errors("{}")
        joined = "\n".join(errors)
        self.assertIn("missing a name", joined)
        self.assertIn("missing an author", joined)
        self.assertIn("no themes", joined)

        broken = copy.deepcopy(data)
        broken["themes"][0].pop("name")
        broken["themes"][0]["appearance"] = "sepia"
        broken["themes"][0].pop("style")
        joined = "\n".join(zed.zed_theme_errors(json.dumps(broken)))
        self.assertIn("missing a name", joined)
        self.assertIn("appearance must be 'light' or 'dark'", joined)
        self.assertIn("missing style", joined)

        broken = copy.deepcopy(data)
        del broken["themes"][0]["style"]["syntax"]
        errors = zed.zed_theme_errors(json.dumps(broken))
        self.assertTrue(any("missing style.syntax" in item for item in errors))
        self.assertTrue(any("no syntax highlight styles" in item for item in errors))

    def test_is_peel_zed_theme_distinguishes_generated_and_foreign_files(self) -> None:
        settings = _base_settings()
        self.assertTrue(zed.is_peel_zed_theme(zed.zed_theme(settings)))
        self.assertFalse(zed.is_peel_zed_theme("{}"))
        self.assertFalse(zed.is_peel_zed_theme("not json"))
        self.assertFalse(
            zed.is_peel_zed_theme(
                json.dumps(
                    {"name": "Peel", "author": "Someone Else", "themes": []}
                )
            )
        )

    def test_write_disable_and_backup_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dirs = _temp_dirs(root)
            backups = root / "backup"
            settings = _base_settings()
            zed_path = outputs_mod.zed_paths(dirs)["zed_theme"]

            written = outputs_mod.write_zed(settings, dirs)
            self.assertEqual(written, [zed_path])
            self.assertEqual(
                zed_path.read_text(encoding="utf-8"), zed.zed_theme(settings)
            )
            self.assertEqual(zed_path.parent.name, "themes")
            self.assertEqual(zed_path.name, "peel.json")

            with mock.patch.object(outputs_mod, "BACKUP_DIR", backups):
                outputs_mod.backup_targets(dirs)
                self.assertTrue((backups / "zed_theme").is_file())

                light = _light_settings()
                written = outputs_mod.write_zed(light, dirs)
                self.assertEqual(written, [zed_path])
                self.assertEqual(
                    zed_path.read_text(encoding="utf-8"), zed.zed_theme(light)
                )

                self.assertGreaterEqual(outputs_mod.restore_backup(dirs), 1)
                self.assertEqual(
                    zed_path.read_text(encoding="utf-8"),
                    zed.zed_theme(settings),
                )
                self.assertTrue((backups / "zed_theme").is_file())

            disabled = copy.deepcopy(settings)
            disabled["apps"]["zed"]["enabled"] = False
            self.assertEqual(outputs_mod.write_zed(disabled, dirs), [zed_path])
            self.assertFalse(zed_path.exists())
            self.assertEqual(outputs_mod.write_zed(disabled, dirs), [])

            foreign = '{"name": "Custom", "author": "Me", "themes": []}\n'
            zed_path.parent.mkdir(parents=True, exist_ok=True)
            zed_path.write_text(foreign, encoding="utf-8")
            self.assertEqual(outputs_mod.write_zed(disabled, dirs), [])
            self.assertEqual(zed_path.read_text(encoding="utf-8"), foreign)

    def test_facade_exports_zed_helpers(self) -> None:
        self.assertIs(gen.zed_theme, zed.zed_theme)
        self.assertIs(gen.zed_theme_errors, zed.zed_theme_errors)
        self.assertIs(gen.write_zed, outputs_mod.write_zed)
        self.assertIs(gen.zed_paths, outputs_mod.zed_paths)

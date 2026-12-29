"""Tests for the generated Starship prompt configuration."""

from __future__ import annotations

import copy
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import gen_config as gen
from peelgen import outputs as outputs_mod
from peelgen.common import contrast_ratio
from peelgen.generators import starship
from peelgen.schema import DEFAULTS, TargetDirs, sanitize

HEX_COLOR = re.compile(r"^#[0-9a-f]{6}$")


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


class StarshipTests(unittest.TestCase):
    def test_config_is_deterministic_and_structurally_valid(self) -> None:
        settings = _base_settings()
        first = starship.starship_config(settings)
        self.assertEqual(first, starship.starship_config(settings))
        self.assertTrue(first.endswith("\n"))
        self.assertTrue(starship.is_peel_starship_config(first))
        self.assertNotIn("noctalia", first.lower())

        data = tomllib.loads(first)
        self.assertEqual(data["palette"], "peel")
        self.assertTrue(data["add_newline"])
        for token in (
            "$container",
            "$directory",
            "$git_branch",
            "$git_status",
            "$status",
            "$character",
        ):
            self.assertIn(token, data["format"])

        palette = data["palettes"]["peel"]
        self.assertEqual(set(palette), set(starship.PALETTE_KEYS))
        for key, value in palette.items():
            self.assertRegex(value, HEX_COLOR, key)

        for module in starship.REQUIRED_MODULES:
            self.assertIsInstance(data[module], dict, module)
        self.assertTrue(data["character"]["success_symbol"])
        self.assertEqual(data["cmd_duration"]["min_time"], 2000)
        self.assertEqual(starship.starship_errors(first), [])

    def test_palette_follows_settings_and_keeps_readable_contrast(self) -> None:
        settings = _base_settings()
        palette = starship.starship_palette(settings)
        self.assertEqual(palette["peel_bg"], settings["colors"]["background"])
        self.assertGreaterEqual(
            contrast_ratio(palette["peel_fg"], palette["peel_surface"]), 7.0
        )
        self.assertGreaterEqual(
            contrast_ratio(palette["peel_on_primary"], palette["peel_primary"]),
            4.5,
        )
        self.assertGreaterEqual(
            contrast_ratio(palette["peel_on_secondary"], palette["peel_secondary"]),
            4.5,
        )
        for key in (
            "peel_text_dim",
            "peel_blue",
            "peel_green",
            "peel_yellow",
            "peel_red",
            "peel_orange",
            "peel_info",
            "peel_error",
        ):
            self.assertGreaterEqual(
                contrast_ratio(palette[key], palette["peel_surface_alt"]),
                4.5,
                key,
            )

        changed = copy.deepcopy(settings)
        changed["colors"]["primary"] = "#00ff00"
        self.assertNotEqual(
            starship.starship_config(settings), starship.starship_config(changed)
        )
        self.assertNotEqual(
            palette["peel_primary"],
            starship.starship_palette(changed)["peel_primary"],
        )

    def test_light_palette_remains_readable(self) -> None:
        settings = _light_settings()
        text = starship.starship_config(settings)
        self.assertEqual(starship.starship_errors(text), [])
        palette = tomllib.loads(text)["palettes"]["peel"]
        self.assertEqual(palette["peel_bg"], "#f7f4ef")
        self.assertGreaterEqual(
            contrast_ratio(palette["peel_fg"], palette["peel_surface"]), 7.0
        )
        self.assertGreaterEqual(
            contrast_ratio(palette["peel_on_primary"], palette["peel_primary"]),
            4.5,
        )
        self.assertGreaterEqual(
            contrast_ratio(palette["peel_error"], palette["peel_surface_alt"]),
            4.5,
        )

    def test_errors_and_marker_detection(self) -> None:
        self.assertFalse(starship.is_peel_starship_config(""))
        self.assertFalse(
            starship.is_peel_starship_config('palette = "noctalia"\n')
        )
        errors = starship.starship_errors("not = [")
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Starship:"))

        settings = _base_settings()
        data = tomllib.loads(starship.starship_config(settings))
        data["palette"] = "other"
        del data["palettes"]["peel"]["peel_primary"]
        del data["directory"]
        errors = starship.starship_errors(_dump_toml_like(data))
        joined = "\n".join(errors)
        self.assertIn("palette must be 'peel'", joined)
        self.assertIn("palette is missing peel_primary", joined)
        self.assertIn("missing [directory] section", joined)

        text = starship.starship_config(settings).replace(
            "fg:peel_blue", "fg:peel_missing"
        )
        errors = starship.starship_errors(text)
        self.assertTrue(
            any("peel_missing is not defined" in error for error in errors)
        )

    def test_sanitizer_defaults_and_preserves_starship_enabled(self) -> None:
        raw = copy.deepcopy(DEFAULTS)
        del raw["apps"]["starship"]
        self.assertEqual(sanitize(raw)["apps"]["starship"], {"enabled": True})

        raw = copy.deepcopy(DEFAULTS)
        raw["apps"]["starship"] = {"enabled": False, "extra": "ignored"}
        self.assertEqual(sanitize(raw)["apps"]["starship"], {"enabled": False})

        self.assertIn("starship", DEFAULTS["apps"])

    def test_write_disable_foreign_file_and_backup_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dirs = _temp_dirs(root)
            backups = root / "backup"
            settings = _base_settings()
            path = outputs_mod.starship_paths(dirs)["starship"]

            path.parent.mkdir(parents=True, exist_ok=True)
            original = 'palette = "hand-written"\n'
            path.write_text(original, encoding="utf-8")

            with mock.patch.object(outputs_mod, "BACKUP_DIR", backups):
                outputs_mod.backup_targets(dirs)
                self.assertTrue((backups / "starship").is_file())

                written = outputs_mod.write_starship(settings, dirs)
                self.assertEqual(written, [path])
                self.assertEqual(
                    path.read_text(encoding="utf-8"),
                    starship.starship_config(settings),
                )
                self.assertEqual(
                    starship.starship_errors(path.read_text(encoding="utf-8")), []
                )

                changed = copy.deepcopy(settings)
                changed["colors"]["primary"] = "#0088ff"
                self.assertEqual(outputs_mod.write_starship(changed, dirs), [path])
                self.assertEqual(
                    path.read_text(encoding="utf-8"),
                    starship.starship_config(changed),
                )

                self.assertGreaterEqual(outputs_mod.restore_backup(dirs), 1)
                self.assertEqual(path.read_text(encoding="utf-8"), original)

            self.assertEqual(outputs_mod.write_starship(settings, dirs), [path])
            disabled = copy.deepcopy(settings)
            disabled["apps"]["starship"]["enabled"] = False
            self.assertEqual(outputs_mod.write_starship(disabled, dirs), [path])
            self.assertFalse(path.exists())
            self.assertEqual(outputs_mod.write_starship(disabled, dirs), [])

            foreign = 'palette = "custom"\n'
            path.write_text(foreign, encoding="utf-8")
            self.assertEqual(outputs_mod.write_starship(disabled, dirs), [])
            self.assertEqual(path.read_text(encoding="utf-8"), foreign)

    def test_facade_exports_starship_helpers(self) -> None:
        self.assertIs(gen.starship_config, starship.starship_config)
        self.assertIs(gen.starship_errors, starship.starship_errors)
        self.assertIs(gen.starship_palette, starship.starship_palette)
        self.assertIs(
            gen.is_peel_starship_config, starship.is_peel_starship_config
        )
        self.assertIs(gen.write_starship, outputs_mod.write_starship)
        self.assertIs(gen.starship_paths, outputs_mod.starship_paths)


def _dump_toml_like(data: dict) -> str:
    """Serialize the small parsed Starship config back into TOML for tests."""
    lines: list[str] = []

    def value(item) -> str:
        if isinstance(item, bool):
            return "true" if item else "false"
        if isinstance(item, int):
            return str(item)
        if isinstance(item, str):
            return '"' + item.replace("\\", "\\\\").replace('"', '\\"') + '"'
        if isinstance(item, list):
            return "[" + ", ".join(value(entry) for entry in item) + "]"
        raise TypeError(type(item))

    def emit(prefix: str, section: dict) -> None:
        tables = []
        for key, item in section.items():
            if isinstance(item, dict):
                tables.append((key, item))
            else:
                lines.append(f"{key} = {value(item)}")
        for key, item in tables:
            lines.append("")
            lines.append(f"[{prefix + '.' if prefix else ''}{key}]")
            emit(prefix + "." + key if prefix else key, item)

    emit("", data)
    return "\n".join(lines) + "\n"

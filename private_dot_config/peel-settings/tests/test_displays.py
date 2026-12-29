"""Tests for Mango display rules and their generated config."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peelgen import outputs as outputs_mod
from peelgen.generators.displays import displays_conf
from peelgen.schema import DEFAULTS, TargetDirs, sanitize


def _base_settings() -> dict:
    return sanitize(copy.deepcopy(DEFAULTS))


def _dirs(root: Path) -> TargetDirs:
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


class DisplaySettingsTests(unittest.TestCase):
    def test_default_is_empty_so_existing_monitor_rules_keep_working(self) -> None:
        settings = _base_settings()
        self.assertEqual(settings["displays"], [])
        rendered = displays_conf(settings)
        self.assertIn("No display overrides yet", rendered)
        self.assertNotIn("monitor_rule=", rendered)

    def test_display_rules_are_complete_and_deterministic(self) -> None:
        settings = _base_settings()
        settings["displays"] = [
            {
                "name": "eDP-1",
                "enabled": True,
                "width": 1920,
                "height": 1080,
                "refresh": 144,
                "x": 1920,
                "y": 0,
                "scale": 1.25,
                "rr": 0,
                "vrr": False,
                "primary": False,
            },
            {
                "name": "DP-1.2",
                "enabled": False,
                "width": 2560,
                "height": 1440,
                "refresh": 59.94,
                "x": 0,
                "y": 0,
                "scale": 1.0,
                "rr": 5,
                "vrr": True,
                "primary": True,
            },
        ]
        settings = sanitize(settings)
        rendered = displays_conf(settings)
        self.assertEqual(rendered, displays_conf(settings))
        rules = [line for line in rendered.splitlines() if line.startswith("monitor_rule=")]
        self.assertEqual(
            rules,
            [
                "monitor_rule=name:^eDP-1$,width:1920,height:1080,refresh:144,"
                "x:1920,y:0,scale:1.25,rr:0,vrr:0,disable:0",
                "monitor_rule=name:^DP-1\\.2$,width:2560,height:1440,refresh:59.94,"
                "x:0,y:0,scale:1,rr:5,vrr:1,disable:1,primary:1",
            ],
        )

    def test_sanitize_clamps_and_drops_invalid_display_entries(self) -> None:
        settings = sanitize(
            {
                "displays": [
                    {
                        "name": "HDMI-A-1",
                        "enabled": False,
                        "width": 99999,
                        "height": -5,
                        "refresh": 0,
                        "x": -10,
                        "y": 123456,
                        "scale": 99,
                        "rr": 9,
                        "vrr": 1,
                        "primary": "yes",
                    },
                    {"name": "HDMI-A-1", "width": 1280, "height": 720},
                    {"name": "DP-1", "width": 1280, "height": 720, "refresh": 5000},
                    {"name": "bad,comma"},
                    {"name": "bad\nnewline"},
                    "not a dict",
                ]
            }
        )
        self.assertEqual(
            settings["displays"],
            [
                {
                    "name": "HDMI-A-1",
                    "enabled": False,
                    "width": 9999,
                    "height": 1,
                    "refresh": 0.001,
                    "x": 0,
                    "y": 99999,
                    "scale": 4.0,
                    "rr": 7,
                    "vrr": True,
                    "primary": True,
                },
                {
                    "name": "DP-1",
                    "enabled": True,
                    "width": 1280,
                    "height": 720,
                    "refresh": 1000.0,
                    "x": 0,
                    "y": 0,
                    "scale": 1.0,
                    "rr": 0,
                    "vrr": False,
                    "primary": False,
                },
            ],
        )

    def test_regex_escaping_and_number_formatting(self) -> None:
        settings = _base_settings()
        settings["displays"] = [
            {
                "name": "DP-1.2+foo",
                "enabled": True,
                "width": 2560,
                "height": 1440,
                "refresh": 59.940,
                "x": 0,
                "y": 0,
                "scale": 1.5,
                "rr": 2,
                "vrr": True,
                "primary": False,
            }
        ]
        rules = [
            line
            for line in displays_conf(sanitize(settings)).splitlines()
            if line.startswith("monitor_rule=")
        ]
        self.assertEqual(
            rules,
            [
                "monitor_rule=name:^DP-1\\.2\\+foo$,width:2560,height:1440,"
                "refresh:59.94,x:0,y:0,scale:1.5,rr:2,vrr:1,disable:0"
            ],
        )

    def test_output_registry_includes_display_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dirs = _dirs(Path(tmp))
            paths = outputs_mod.generated_paths(dirs)
            self.assertEqual(
                paths["mango_displays"],
                dirs.mango / "conf.d/peel-displays.conf",
            )
            outputs = outputs_mod.build_outputs(_base_settings(), dirs, 123)
            self.assertIn("mango_displays", outputs)
            self.assertIn("No display overrides yet", outputs["mango_displays"])

    def test_hook_is_sourced_before_monitors_conf_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            dirs = _dirs(home)
            dirs.mango = home / ".config/mango"
            (dirs.mango / "conf.d").mkdir(parents=True)
            config = dirs.mango / "config.conf"
            config.write_text(
                "# header\n\n"
                "source=~/.config/mango/conf.d/environment.conf\n"
                "source=~/.config/mango/conf.d/monitors.conf\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"HOME": str(home)}):
                hooks = outputs_mod.install_hooks(dirs, _base_settings())
                self.assertIn("Mango displays source hook", hooks)
                lines = config.read_text(encoding="utf-8").splitlines()
                hook_line = "source=~/.config/mango/conf.d/peel-displays.conf"
                self.assertIn(hook_line, lines)
                self.assertLess(
                    lines.index(hook_line),
                    lines.index("source=~/.config/mango/conf.d/monitors.conf"),
                )
                self.assertTrue(
                    (dirs.mango / "config.conf.peel-backup").is_file()
                )

                again = outputs_mod.install_hooks(dirs, _base_settings())
                self.assertNotIn("Mango displays source hook", again)
                self.assertEqual(
                    config.read_text(encoding="utf-8").splitlines().count(hook_line),
                    1,
                )


if __name__ == "__main__":
    unittest.main()

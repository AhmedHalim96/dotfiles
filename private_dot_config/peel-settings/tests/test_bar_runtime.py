"""Tests for eww bar render helpers, notification overlay outputs and runtime checks."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from peelgen import bar_runtime, health
from peelgen import outputs as outputs_mod
from peelgen.generators.bar_gtk import bar_config, bar_style
from peelgen.schema import sanitize
from tests.support import PeelTestEnv, minimal_settings


def _by_id(checks):
    return {check.id: check for check in checks}


class BarRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _env(self, settings: dict | None = None) -> PeelTestEnv:
        env = PeelTestEnv(self.root)
        env.start(self, settings)
        return env

    def test_notification_overlay_outputs_and_eww_outputs_are_generated(self) -> None:
        env = self._env()
        env.make_healthy()
        dirs = env.target_dirs()
        paths = outputs_mod.generated_paths(dirs)
        self.assertIn("notify_overlay_config", paths)
        self.assertIn("notify_overlay_style", paths)
        self.assertNotIn("bar_service", paths)
        for key in ("eww_tokens", "eww_settings", "eww_windows"):
            self.assertTrue(paths[key].is_file(), key)
        config = json.loads(
            paths["notify_overlay_config"].read_text(encoding="utf-8")
        )
        self.assertEqual(config["version"], 1)
        self.assertIn("appearance", config)
        self.assertIn("monitors", config)
        style = paths["notify_overlay_style"].read_text(encoding="utf-8")
        self.assertIn("window.peel-toast-window", style)
        self.assertIn(".peel-drawer", style)

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["config.generated_outputs"].status, "ok")

    def test_overlay_generators_follow_settings(self) -> None:
        settings = minimal_settings()
        style = bar_style(settings)
        self.assertIn("window.peel-toast-window", style)
        self.assertIn(".peel-hud", style)
        self.assertIn("rgba(", style)
        config = json.loads(bar_config(settings))
        self.assertEqual(config["appearance"], settings["appearance"])
        self.assertEqual(
            config["monitors"][0]["name"],
            settings["monitors"][0]["name"],
        )

    def test_legacy_bar_runtime_setting_is_dropped(self) -> None:
        settings = minimal_settings()
        settings["bar"] = {"runtime": "gtk"}
        cleaned = sanitize(settings)
        self.assertNotIn("bar", cleaned)

    def test_bar_render_change_detection_ignores_non_bar_settings(self) -> None:
        base = minimal_settings()
        self.assertFalse(bar_runtime.bar_render_changed(base, base))

        launcher = copy.deepcopy(base)
        launcher["launcher"]["width"] += 20
        self.assertFalse(bar_runtime.bar_render_changed(base, launcher))

        colors = copy.deepcopy(base)
        colors["colors"]["primary"] = "#112233"
        self.assertTrue(bar_runtime.bar_render_changed(base, colors))

        notifications = copy.deepcopy(base)
        notifications["notifications"]["backend"] = "swaync"
        self.assertFalse(bar_runtime.bar_render_changed(base, notifications))

    def test_generate_skips_unchanged_bar_outputs_and_preserves_revision(self) -> None:
        env = self._env()
        env.make_healthy()
        dirs = env.target_dirs()
        settings = env.load_settings()
        paths = outputs_mod.generated_paths(dirs)
        bar_keys = ("eww_tokens", "eww_settings", "eww_windows")
        before = {
            key: (paths[key].stat().st_mtime_ns, paths[key].read_text(encoding="utf-8"))
            for key in bar_keys
        }
        launcher = copy.deepcopy(settings)
        launcher["launcher"]["width"] += 20
        written, _ = outputs_mod.generate(
            launcher,
            dirs,
            revision=123456789,
            install_hooks_too=False,
            preserve_bar_revision=True,
        )
        self.assertIn(paths["launcher_config"], written)
        for key in bar_keys:
            self.assertNotIn(paths[key], written)
            after = (
                paths[key].stat().st_mtime_ns,
                paths[key].read_text(encoding="utf-8"),
            )
            self.assertEqual(before[key], after, key)

        colors = copy.deepcopy(settings)
        colors["colors"]["primary"] = "#112233"
        written, _ = outputs_mod.generate(
            colors,
            dirs,
            revision=987654321,
            install_hooks_too=False,
            preserve_bar_revision=True,
        )
        self.assertIn(paths["eww_tokens"], written)
        self.assertIn(paths["eww_settings"], written)
        self.assertIn(
            "(defvar eww_config_revision 987654321)",
            paths["eww_settings"].read_text(encoding="utf-8"),
        )

    def test_eww_tool_is_always_required(self) -> None:
        env = self._env()
        env.make_healthy()
        (env.bin / "eww").unlink()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["runtime.core_tools"].status, "error")
        self.assertIn("eww", checks["runtime.core_tools"].summary)


if __name__ == "__main__":
    unittest.main()

"""Tests for the experimental GTK bar backend and runtime switch."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from peelgen import bar_runtime, health
from peelgen import outputs as outputs_mod
from peelgen.generators.bar_gtk import bar_config, bar_style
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

    def _gtk_settings(self) -> dict:
        settings = minimal_settings()
        settings["bar"] = {"runtime": "gtk"}
        return settings

    def test_bar_outputs_are_deterministic_and_always_generated(self) -> None:
        env = self._env(self._gtk_settings())
        env.make_healthy()
        dirs = env.target_dirs()
        paths = outputs_mod.generated_paths(dirs)
        self.assertIn("bar_gtk_config", paths)
        self.assertIn("bar_gtk_style", paths)
        self.assertIn("bar_service", paths)
        for key in ("eww_tokens", "eww_settings", "eww_windows"):
            self.assertTrue(paths[key].is_file(), key)
        config = json.loads(paths["bar_gtk_config"].read_text(encoding="utf-8"))
        self.assertEqual(config["version"], 1)
        self.assertIn("appearance", config)
        self.assertIn("Peel bar (GTK4", paths["bar_service"].read_text(encoding="utf-8"))
        self.assertIn(
            "Conflicts=eww-bar.service",
            paths["bar_service"].read_text(encoding="utf-8"),
        )

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["config.generated_outputs"].status, "ok")

    def test_bar_generators_track_generated_settings(self) -> None:
        settings = minimal_settings()
        style = bar_style(settings)
        self.assertIn("window.peel-bar-window", style)
        self.assertIn(".peel-bar-card", style)
        self.assertIn("rgba(", style)
        config = json.loads(bar_config(settings))
        self.assertEqual(config["appearance"], settings["appearance"])
        self.assertEqual(config["monitors"][0]["name"], settings["monitors"][0]["name"])

    def test_start_and_leave_gtk_bar_require_ready_marker(self) -> None:
        env = self._env(self._gtk_settings())
        regenerate = health.apply_fix(
            "fix_regenerate", env.settings_path, home=env.home
        )
        self.assertTrue(regenerate.ok, regenerate.message)
        dirs = env.target_dirs()
        started, detail = bar_runtime.start_gtk_bar(dirs, timeout=2.0)
        self.assertTrue(started, detail)
        self.assertTrue(bar_runtime.ready_marker_ok())
        state = env.systemctl_state()["units"]["peel-bar.service"]
        self.assertEqual(state["UnitFileState"], "enabled")
        self.assertEqual(state["ActiveState"], "active")

        left, detail = bar_runtime.leave_gtk(dirs)
        self.assertTrue(left, detail)
        self.assertFalse(env.gtk_ready_path.exists())
        state = env.systemctl_state()["units"]["peel-bar.service"]
        self.assertEqual(state["UnitFileState"], "disabled")
        self.assertEqual(state["ActiveState"], "inactive")

    def test_start_gtk_bar_reports_failure(self) -> None:
        env = self._env(self._gtk_settings())
        regenerate = health.apply_fix(
            "fix_regenerate", env.settings_path, home=env.home
        )
        self.assertTrue(regenerate.ok, regenerate.message)
        dirs = env.target_dirs()
        with mock_env({"FAKE_GTK_BAR_START_FAIL": "1"}):
            started, detail = bar_runtime.start_gtk_bar(dirs, timeout=0.3)
        self.assertFalse(started)
        self.assertIn("systemctl start failed", detail)

    def test_expected_units_and_fix_services_follow_runtime(self) -> None:
        env = self._env(self._gtk_settings())
        env.write_unit_files()
        dirs = env.target_dirs()
        self.assertEqual(
            [unit.name for unit in health._expected_units(env.load_settings(), dirs)],
            ["peel-bar.service", "peel-notify.service"],
        )
        state = env.systemctl_state()
        state["units"]["peel-bar.service"].update(
            ActiveState="inactive", SubState="dead", UnitFileState="disabled"
        )
        env.write_systemctl_state(state)

        result = health.apply_fix("fix_services", env.settings_path, home=env.home)
        self.assertTrue(result.ok, result.message)
        self.assertIn("enabled peel-bar.service", result.changed)
        self.assertIn("started peel-bar.service", result.changed)
        self.assertIn("disabled eww-bar.service", result.changed)
        self.assertIn("stopped peel-notify-ui.service", result.changed)
        self.assertIn("disabled peel-notify-ui.service", result.changed)
        updated = env.systemctl_state()["units"]
        self.assertEqual(updated["peel-bar.service"]["UnitFileState"], "enabled")
        self.assertEqual(updated["peel-bar.service"]["ActiveState"], "active")
        self.assertEqual(updated["eww-bar.service"]["UnitFileState"], "disabled")
        self.assertEqual(updated["eww-bar.service"]["ActiveState"], "inactive")
        self.assertEqual(updated["peel-notify-ui.service"]["UnitFileState"], "disabled")
        self.assertEqual(updated["peel-notify-ui.service"]["ActiveState"], "inactive")

        again = health.apply_fix("fix_services", env.settings_path, home=env.home)
        self.assertTrue(again.ok, again.message)
        self.assertEqual(again.changed, [])

    def test_bar_render_change_detection_ignores_non_bar_settings(self) -> None:
        base = minimal_settings()
        self.assertFalse(bar_runtime.bar_render_changed(base, base))

        launcher = copy.deepcopy(base)
        launcher["launcher"]["width"] += 20
        self.assertFalse(bar_runtime.bar_render_changed(base, launcher))

        colors = copy.deepcopy(base)
        colors["colors"]["primary"] = "#112233"
        self.assertTrue(bar_runtime.bar_render_changed(base, colors))

        eww_notifications = copy.deepcopy(base)
        eww_notifications["notifications"]["backend"] = "swaync"
        self.assertFalse(
            bar_runtime.bar_render_changed(base, eww_notifications)
        )

        gtk_base = copy.deepcopy(base)
        gtk_base["bar"] = {"runtime": "gtk"}
        gtk_notifications = copy.deepcopy(gtk_base)
        gtk_notifications["notifications"]["backend"] = "swaync"
        self.assertTrue(
            bar_runtime.bar_render_changed(gtk_base, gtk_notifications)
        )
        self.assertTrue(bar_runtime.bar_render_changed(base, gtk_base))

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

    def test_eww_tool_is_only_required_in_eww_runtime(self) -> None:
        env = self._env()
        env.make_healthy()
        (env.bin / "eww").unlink()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["runtime.core_tools"].status, "error")
        self.assertIn("eww", checks["runtime.core_tools"].summary)

        settings = env.load_settings()
        settings["bar"] = {"runtime": "gtk"}
        env.write_settings(settings)
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["runtime.core_tools"].status, "ok")
        self.assertIn("peel-bar", checks["runtime.core_tools"].summary)


class mock_env:
    """Tiny context manager for temporary environment variables."""

    def __init__(self, values: dict[str, str]):
        self.values = values
        self._saved: dict[str, str | None] = {}

    def __enter__(self):
        import os

        for key, value in self.values.items():
            self._saved[key] = os.environ.get(key)
            os.environ[key] = value
        return self

    def __exit__(self, *_exc):
        import os

        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        return False

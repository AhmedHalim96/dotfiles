"""Tests for the shared Peel health checks and allowlisted fixes."""

from __future__ import annotations

import builtins
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peelgen import health
from peelgen import outputs as outputs_mod
from peelgen.schema import DEFAULTS, sanitize
from tests.support import (
    PeelTestEnv,
    current_user,
    minimal_settings,
    snapshot_tree,
)


def _by_id(checks: list[health.CheckResult]) -> dict[str, health.CheckResult]:
    return {check.id: check for check in checks}


def _describe_failures(checks: list[health.CheckResult]) -> str:
    return "\n".join(
        f"{check.id}: [{check.status}] {check.summary}\n{check.detail}"
        for check in checks
        if check.status != "ok"
    )


class HealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _env(self, settings: dict | None = None) -> PeelTestEnv:
        env = PeelTestEnv(self.root)
        env.start(self, settings)
        return env

    def test_module_imports_without_gtk_or_pillow(self) -> None:
        repo = Path(__file__).resolve().parent.parent
        environment = os.environ.copy()
        current = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = str(repo) + (
            os.pathsep + current if current else ""
        )
        code = (
            "import sys\n"
            "sys.modules['gi'] = None\n"
            "sys.modules['PIL'] = None\n"
            "import peelgen.health\n"
            "print('ok')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
            env=environment,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_healthy_fixture_is_ok_deterministic_and_read_only(self) -> None:
        env = self._env()
        env.make_healthy()
        before = snapshot_tree(env.home)
        checks = health.run_checks(env.settings_path, home=env.home)
        after = snapshot_tree(env.home)
        self.assertEqual(before, after, "run_checks must not change home files")
        self.assertEqual(
            health.overall_status(checks), "ok", _describe_failures(checks)
        )
        summary = health.summarize(checks)
        self.assertEqual(summary["error"], 0)
        self.assertEqual(summary["warn"], 0)
        self.assertEqual(summary["unknown"], 0)
        self.assertEqual(summary["ok"], summary["total"])

        ids = [check.id for check in checks]
        self.assertIn("config.generated_outputs", ids)
        self.assertIn("system.staged_files", ids)
        self.assertIn("environment.recording_outputs", ids)
        self.assertEqual(
            [check.category for check in checks],
            sorted(
                (check.category for check in checks),
                key=health.CATEGORY_ORDER.index,
            ),
        )

        again = health.run_checks(env.settings_path, home=env.home)
        self.assertEqual(ids, [check.id for check in again])
        self.assertEqual(snapshot_tree(env.home), before)

    def test_generated_outputs_ignore_only_eww_revision(self) -> None:
        env = self._env()
        env.make_healthy()
        dirs = env.target_dirs()
        eww_settings = outputs_mod.generated_paths(dirs)["eww_settings"]
        original = eww_settings.read_text(encoding="utf-8")
        changed = health._normalize_revision_text(original).replace(
            "(defvar eww_config_revision <revision>)",
            "(defvar eww_config_revision 123456789)",
        )
        self.assertNotEqual(original, changed)
        eww_settings.write_text(changed, encoding="utf-8")

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["config.generated_outputs"].status, "ok")

        eww_settings.write_text(
            changed + "\n;; manual drift\n", encoding="utf-8"
        )
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        check = checks["config.generated_outputs"]
        self.assertEqual(check.status, "warn")
        self.assertEqual(check.fix_id, "fix_regenerate")
        self.assertIn("EWW settings", check.detail)

    def test_generated_zed_theme_reports_missing_and_mismatch(self) -> None:
        settings = minimal_settings()
        settings["apps"]["zed"]["enabled"] = True
        env = self._env(settings)
        env.make_healthy()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(
            checks["config.generated_outputs"].status,
            "ok",
            checks["config.generated_outputs"].detail,
        )

        dirs = env.target_dirs()
        zed_path = outputs_mod.zed_paths(dirs)["zed_theme"]
        original = zed_path.read_text(encoding="utf-8")
        zed_path.write_text(original + "\n", encoding="utf-8")
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        check = checks["config.generated_outputs"]
        self.assertEqual(check.status, "warn")
        self.assertIn("Zed theme", check.detail)

        zed_path.unlink()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        check = checks["config.generated_outputs"]
        self.assertEqual(check.status, "warn")
        self.assertIn("Missing: Zed theme", check.detail)

    def test_generated_starship_prompt_reports_missing_and_mismatch(self) -> None:
        settings = minimal_settings()
        settings["apps"]["starship"]["enabled"] = True
        env = self._env(settings)
        env.make_healthy()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(
            checks["config.generated_outputs"].status,
            "ok",
            checks["config.generated_outputs"].detail,
        )

        dirs = env.target_dirs()
        starship_path = outputs_mod.starship_paths(dirs)["starship"]
        original = starship_path.read_text(encoding="utf-8")
        starship_path.write_text(original + "\n", encoding="utf-8")
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        check = checks["config.generated_outputs"]
        self.assertEqual(check.status, "warn")
        self.assertIn("Starship prompt", check.detail)

        starship_path.unlink()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        check = checks["config.generated_outputs"]
        self.assertEqual(check.status, "warn")
        self.assertIn("Missing: Starship prompt", check.detail)

    def test_fix_create_dirs_is_idempotent(self) -> None:
        env = self._env()
        dirs = env.target_dirs()
        expected = health._peel_directories(dirs)
        self.assertTrue(any(not path.is_dir() for path in expected))

        first = health.apply_fix(
            "fix_create_dirs", env.settings_path, home=env.home
        )
        self.assertTrue(first.ok, first.message)
        self.assertTrue(first.changed)
        self.assertTrue(all(path.is_dir() for path in expected))

        second = health.apply_fix(
            "fix_create_dirs", env.settings_path, home=env.home
        )
        self.assertTrue(second.ok, second.message)
        self.assertEqual(second.changed, [])
        self.assertIn("already exist", second.message)

    def test_fix_age_key_permissions_is_idempotent(self) -> None:
        env = self._env()
        key = env.home / ".config/chezmoi/key.txt"
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text("AGE-SECRET-KEY-TEST\n", encoding="utf-8")
        key.chmod(0o644)

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["system.age_key"].status, "error")
        self.assertEqual(checks["system.age_key"].fix_id, "fix_age_key_perms")

        first = health.apply_fix(
            "fix_age_key_perms", env.settings_path, home=env.home
        )
        self.assertTrue(first.ok, first.message)
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
        self.assertEqual(len(first.changed), 1)
        self.assertIn("644", first.message)

        second = health.apply_fix(
            "fix_age_key_perms", env.settings_path, home=env.home
        )
        self.assertTrue(second.ok, second.message)
        self.assertEqual(second.changed, [])

        key.unlink()
        missing = health.apply_fix(
            "fix_age_key_perms", env.settings_path, home=env.home
        )
        self.assertFalse(missing.ok)
        self.assertIn("does not exist", missing.message)

    def test_fix_services_enables_and_starts_then_is_idempotent(self) -> None:
        settings = minimal_settings()
        settings["dock"]["enabled"] = True
        env = self._env(settings)
        env.write_unit_files()
        state = env.systemctl_state()
        state["units"]["eww-bar.service"].update(
            ActiveState="active", UnitFileState="disabled"
        )
        state["units"]["peel-dock.service"].update(
            ActiveState="inactive",
            SubState="dead",
            UnitFileState="disabled",
        )
        env.write_systemctl_state(state)

        initial = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(initial["services.eww-bar"].status, "warn")
        self.assertEqual(initial["services.eww-bar"].fix_id, "fix_services")
        self.assertEqual(initial["services.peel-dock"].fix_id, "fix_services")

        first = health.apply_fix(
            "fix_services", env.settings_path, home=env.home
        )
        self.assertTrue(first.ok, first.message)
        self.assertIn("systemd user units reloaded", first.changed)
        self.assertIn("enabled eww-bar.service", first.changed)
        self.assertIn("enabled peel-dock.service", first.changed)
        self.assertIn("started peel-dock.service", first.changed)
        updated = env.systemctl_state()["units"]
        self.assertEqual(updated["eww-bar.service"]["UnitFileState"], "enabled")
        self.assertEqual(updated["eww-bar.service"]["ActiveState"], "active")
        self.assertEqual(updated["peel-dock.service"]["UnitFileState"], "enabled")
        self.assertEqual(updated["peel-dock.service"]["ActiveState"], "active")

        log_before = len(env.systemctl_log())
        second = health.apply_fix(
            "fix_services", env.settings_path, home=env.home
        )
        self.assertTrue(second.ok, second.message)
        self.assertEqual(second.changed, [])
        new_lines = env.systemctl_log()[log_before:]
        self.assertTrue(all(line.startswith("--user show") for line in new_lines))

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["services.eww-bar"].status, "ok")
        self.assertEqual(checks["services.peel-dock"].status, "ok")

    def test_fix_services_refuses_invalid_settings(self) -> None:
        env = self._env()
        env.settings_path.write_text("{broken json", encoding="utf-8")
        result = health.apply_fix(
            "fix_services", env.settings_path, home=env.home
        )
        self.assertFalse(result.ok)
        self.assertIn("invalid", result.message)

    def test_expected_units_follow_settings(self) -> None:
        dirs = health._dirs_for_home(self.root / "home")
        minimal_names = [
            unit.name for unit in health._expected_units(minimal_settings(), dirs)
        ]
        self.assertEqual(
            minimal_names,
            [
                "eww-bar.service",
                "peel-notify.service",
                "peel-notify-ui.service",
            ],
        )

        swaync_settings = minimal_settings()
        swaync_settings["notifications"] = {"backend": "swaync"}
        units = health._expected_units(swaync_settings, dirs)
        self.assertEqual(
            [unit.name for unit in units],
            ["eww-bar.service", "swaync.service"],
        )
        self.assertTrue(units[1].package_unit)

        gtk_settings = minimal_settings()
        gtk_settings["bar"] = {"runtime": "gtk"}
        units = health._expected_units(gtk_settings, dirs)
        self.assertEqual(
            [unit.name for unit in units],
            ["peel-bar.service", "peel-notify.service"],
        )

        settings = sanitize(json.loads(json.dumps(DEFAULTS)))
        settings["wallpaper"]["auto_sync"] = True
        names = [unit.name for unit in health._expected_units(settings, dirs)]
        self.assertEqual(
            names,
            [
                "eww-bar.service",
                "peel-notify.service",
                "peel-notify-ui.service",
                "peel-dock.service",
                "peel-lock.service",
                "peel-wallpaper.path",
            ],
        )

    def test_swaync_backend_requires_notification_tools(self) -> None:
        env = self._env()
        env.make_healthy()
        settings = env.load_settings()
        settings["notifications"] = {"backend": "swaync"}
        env.write_settings(settings)
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["runtime.notification_tools"].status, "ok")
        (env.bin / "swaync-client").unlink()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["runtime.notification_tools"].status, "error")
        self.assertIn("swaync-client", checks["runtime.notification_tools"].summary)

    def test_fix_services_switches_notification_daemon_for_backend(self) -> None:
        env = self._env()
        env.make_healthy()
        settings = env.load_settings()
        settings["notifications"] = {"backend": "swaync"}
        env.write_settings(settings)
        env.write_unit_files()

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertIn("services.swaync", checks)
        self.assertNotIn("services.peel-notify", checks)
        self.assertEqual(checks["services.swaync"].fix_id, "fix_services")
        self.assertEqual(
            checks["services.notifications_overlay_conflict"].fix_id,
            "fix_services",
        )

        fixed = health.apply_fix(
            "fix_services", env.settings_path, home=env.home
        )
        self.assertTrue(fixed.ok, fixed.message)
        self.assertIn("stopped peel-notify.service", fixed.changed)
        self.assertIn("disabled peel-notify.service", fixed.changed)
        self.assertIn("stopped peel-notify-ui.service", fixed.changed)
        self.assertIn("disabled peel-notify-ui.service", fixed.changed)
        self.assertIn("unmasked swaync.service", fixed.changed)
        self.assertIn("enabled swaync.service", fixed.changed)
        self.assertIn("started swaync.service", fixed.changed)
        units = env.systemctl_state()["units"]
        self.assertEqual(units["peel-notify.service"]["ActiveState"], "inactive")
        self.assertEqual(
            units["peel-notify.service"]["UnitFileState"], "disabled"
        )
        self.assertEqual(
            units["peel-notify-ui.service"]["ActiveState"], "inactive"
        )
        self.assertEqual(
            units["peel-notify-ui.service"]["UnitFileState"], "disabled"
        )
        self.assertEqual(units["swaync.service"]["ActiveState"], "active")
        self.assertEqual(units["swaync.service"]["UnitFileState"], "enabled")

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["services.swaync"].status, "ok")
        self.assertNotIn("services.notifications_conflict", checks)
        self.assertNotIn("services.notifications_overlay_conflict", checks)

        settings = env.load_settings()
        settings["notifications"] = {"backend": "gtk"}
        env.write_settings(settings)
        (env.home / ".config/systemd/user/swaync.service").write_text(
            "[Unit]\n", encoding="utf-8"
        )
        state = env.systemctl_state()
        state["units"]["swaync.service"].update(
            LoadState="loaded",
            ActiveState="active",
            SubState="running",
            UnitFileState="enabled",
        )
        env.write_systemctl_state(state)
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(
            checks["services.notifications_conflict"].fix_id, "fix_services"
        )

        fixed = health.apply_fix(
            "fix_services", env.settings_path, home=env.home
        )
        self.assertTrue(fixed.ok, fixed.message)
        self.assertIn("stopped swaync.service", fixed.changed)
        self.assertIn("disabled swaync.service", fixed.changed)
        self.assertIn("enabled peel-notify.service", fixed.changed)
        self.assertIn("started peel-notify.service", fixed.changed)
        self.assertIn("enabled peel-notify-ui.service", fixed.changed)
        self.assertIn("started peel-notify-ui.service", fixed.changed)
        units = env.systemctl_state()["units"]
        self.assertEqual(units["swaync.service"]["ActiveState"], "inactive")
        self.assertEqual(units["swaync.service"]["UnitFileState"], "disabled")
        self.assertEqual(units["peel-notify.service"]["ActiveState"], "active")
        self.assertEqual(
            units["peel-notify.service"]["UnitFileState"], "enabled"
        )
        self.assertEqual(
            units["peel-notify-ui.service"]["ActiveState"], "active"
        )
        self.assertEqual(
            units["peel-notify-ui.service"]["UnitFileState"], "enabled"
        )
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["services.peel-notify"].status, "ok")
        self.assertEqual(checks["services.peel-notify-ui"].status, "ok")
        self.assertNotIn("services.notifications_conflict", checks)
        self.assertNotIn("services.notifications_overlay_conflict", checks)

    def test_missing_generated_unit_and_companion(self) -> None:
        settings = minimal_settings()
        settings["dock"]["enabled"] = True
        settings["wallpaper"]["auto_sync"] = True
        env = self._env(settings)
        env.write_unit_files()
        (env.home / ".config/systemd/user/peel-dock.service").unlink()
        (env.home / ".config/systemd/user/peel-wallpaper.service").unlink()
        (env.home / ".config/systemd/user/peel-notify-ui.service").unlink()

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        overlay = checks["services.peel-notify-ui"]
        self.assertEqual(overlay.status, "warn")
        self.assertEqual(overlay.fix_id, "fix_regenerate")
        dock = checks["services.peel-dock"]
        self.assertEqual(dock.status, "warn")
        self.assertEqual(dock.fix_id, "fix_regenerate")
        wallpaper = checks["services.peel-wallpaper"]
        self.assertEqual(wallpaper.status, "warn")
        self.assertEqual(wallpaper.fix_id, "fix_regenerate")
        self.assertIn("companion", wallpaper.summary.lower())

        fixed = health.apply_fix(
            "fix_regenerate", env.settings_path, home=env.home
        )
        self.assertTrue(fixed.ok, fixed.message)
        unit_dir = env.home / ".config/systemd/user"
        self.assertTrue((unit_dir / "peel-dock.service").is_file())
        self.assertTrue((unit_dir / "peel-wallpaper.service").is_file())
        self.assertTrue((unit_dir / "peel-wallpaper.path").is_file())
        self.assertTrue((unit_dir / "peel-notify-ui.service").is_file())
        after = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(after["services.peel-dock"].status, "ok")
        self.assertEqual(after["services.peel-wallpaper"].status, "ok")
        self.assertEqual(after["services.peel-notify-ui"].status, "ok")

    def test_fix_regenerate_creates_outputs_stage_and_wallpaper_units(self) -> None:
        settings = minimal_settings()
        settings["wallpaper"]["auto_sync"] = True
        env = self._env(settings)
        created = health.apply_fix(
            "fix_create_dirs", env.settings_path, home=env.home
        )
        self.assertTrue(created.ok, created.message)
        result = health.apply_fix(
            "fix_regenerate", env.settings_path, home=env.home
        )
        self.assertTrue(result.ok, result.message)
        dirs = env.target_dirs()
        for path in outputs_mod.generated_paths(dirs).values():
            self.assertTrue(path.is_file(), str(path))
        manifest = dirs.runtime / "system/manifest.json"
        ready = dirs.runtime / "system/ready"
        self.assertTrue(manifest.is_file())
        self.assertEqual(
            ready.read_text(encoding="utf-8").strip(),
            str(env.manifest_revision()),
        )
        unit_dir = env.home / ".config/systemd/user"
        self.assertTrue((unit_dir / "peel-wallpaper.path").is_file())
        self.assertTrue((unit_dir / "peel-wallpaper.service").is_file())
        self.assertEqual(health._install_wallpaper_units(dirs), [])

        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["config.generated_outputs"].status, "ok")
        self.assertEqual(checks["system.staged_files"].status, "ok")

        again = health.apply_fix(
            "fix_regenerate", env.settings_path, home=env.home
        )
        self.assertTrue(again.ok, again.message)
        self.assertTrue((dirs.runtime / "system/ready").is_file())

        env.settings_path.write_text("[]\n", encoding="utf-8")
        refused = health.apply_fix(
            "fix_regenerate", env.settings_path, home=env.home
        )
        self.assertFalse(refused.ok)
        self.assertIn("invalid", refused.message)

    def test_fix_regenerate_repairs_missing_config_toml(self) -> None:
        env = self._env()
        env.make_healthy()
        config = env.home / ".config/peel/config.toml"
        config.unlink()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["config.peel_config"].status, "warn")
        self.assertEqual(checks["config.peel_config"].fix_id, "fix_regenerate")

        result = health.apply_fix(
            "fix_regenerate", env.settings_path, home=env.home
        )
        self.assertTrue(result.ok, result.message)
        self.assertTrue(config.is_file())
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["config.peel_config"].status, "ok")

    def test_missing_tools_are_reported_without_crashing(self) -> None:
        env = self._env()
        empty = self.root / "empty-bin"
        empty.mkdir()
        with mock.patch.dict(
            os.environ,
            {"PATH": str(empty), "PEEL_UI_PYTHON": str(empty / "python3")},
        ):
            checks = health.run_checks(env.settings_path, home=env.home)
        found = _by_id(checks)
        self.assertEqual(found["runtime.system_python"].status, "unknown")
        self.assertEqual(found["runtime.core_tools"].status, "error")
        self.assertIn("eww", found["runtime.core_tools"].summary)
        self.assertEqual(found["runtime.matugen"].status, "warn")
        self.assertEqual(found["runtime.recording_tools"].status, "warn")
        self.assertIn("sudo pacman", found["runtime.recording_tools"].command)
        self.assertEqual(found["services.systemd"].status, "unknown")
        self.assertEqual(found["fonts.configured"].status, "unknown")
        self.assertEqual(found["dotfiles.source"].status, "warn")
        self.assertEqual(found["dotfiles.status"].status, "warn")
        self.assertIn("git clone", found["dotfiles.source"].command)
        self.assertEqual(health.overall_status(checks), "error")

    def test_stage_permissions_and_missing_manifest(self) -> None:
        env = self._env()
        env.make_healthy()
        dirs = env.target_dirs()
        manifest = dirs.runtime / "system/manifest.json"
        manifest.chmod(0o664)
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        stage = checks["system.staged_files"]
        self.assertEqual(stage.status, "error")
        self.assertIsNone(stage.fix_id)
        self.assertEqual(stage.fix_risk, "manual")
        self.assertIn("chmod -R go-w", stage.command)
        self.assertIn("group/world writable", stage.detail)

        manifest.unlink()
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        stage = checks["system.staged_files"]
        self.assertEqual(stage.status, "warn")
        self.assertEqual(stage.fix_id, "fix_regenerate")

    def test_sync_status_errors_and_stale_revision(self) -> None:
        env = self._env()
        env.make_healthy()
        revision = env.manifest_revision()

        env.write_sync_status(revision, errors=["first failure", "second"])
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        check = checks["system.sync_status"]
        self.assertEqual(check.status, "error")
        self.assertEqual(check.fix_risk, "needs_root")
        self.assertIn("sudo systemctl start", check.command)
        self.assertIn("first failure", check.detail)
        self.assertEqual(health.overall_status(list(checks.values())), "error")

        env.write_sync_status(revision - 1)
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        check = checks["system.sync_status"]
        self.assertEqual(check.status, "warn")
        self.assertIn("newer", check.summary)
        self.assertIn("Run root sync now", check.fix_label)

        env.write_sync_status(revision)
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["system.sync_status"].status, "ok")

    def test_helper_mapping_mismatch_and_missing_helper(self) -> None:
        env = self._env()
        env.write_repo_helper_source(user="someoneelse", home="/home/other")
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        helper = checks["system.root_helper"]
        self.assertEqual(helper.status, "warn")
        self.assertEqual(helper.fix_risk, "needs_root")
        self.assertIn("install-root-helper.sh", helper.command)
        mapping = checks["system.home_assumptions"]
        self.assertEqual(mapping.status, "warn")
        self.assertIn("someoneelse", mapping.detail)

        env.write_repo_helper_source(
            user=current_user(), home=str(env.home)
        )
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        self.assertEqual(checks["system.home_assumptions"].status, "ok")

    def test_configured_fonts_report_fallbacks(self) -> None:
        env = self._env()
        settings = env.load_settings()
        with mock.patch.dict(os.environ, {"FAKE_FC_FALLBACK": "DejaVu Sans"}):
            result = health._fonts_check(settings)
        self.assertEqual(result.status, "warn")
        self.assertIn("FiraCode Nerd Font", result.detail)
        self.assertIn("DejaVu Sans", result.detail)
        self.assertIn("→", result.detail)

        result = health._fonts_check(settings)
        self.assertEqual(result.status, "ok")

    def test_validation_bridge_subprocess_contract(self) -> None:
        env = self._env()
        settings = env.load_settings()
        dirs = env.target_dirs()
        completed = mock.Mock(returncode=0, stdout="[]\n", stderr="")
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "peelui.integrations":
                raise ImportError("GI unavailable in test")
            return real_import(name, *args, **kwargs)

        with mock.patch.object(
            health, "system_python", return_value="/fake/python"
        ), mock.patch.object(
            health.subprocess, "run", return_value=completed
        ) as run_mock, mock.patch(
            "builtins.__import__", side_effect=fake_import
        ):
            errors, failure = env.real_validate_generated_errors(settings, dirs)

        self.assertEqual(errors, [])
        self.assertIsNone(failure)
        run_mock.assert_called_once()
        args, kwargs = run_mock.call_args
        self.assertEqual(args[0][0], "/fake/python")
        self.assertEqual(kwargs["timeout"], 90)
        payload = json.loads(kwargs["input"])
        self.assertEqual(payload["settings"]["version"], settings["version"])
        self.assertEqual(payload["dirs"]["eww"], str(dirs.eww))
        self.assertEqual(payload["dirs"]["floorp"], None)

        failed = mock.Mock(returncode=1, stdout="", stderr="line one\nboom\n")
        with mock.patch.object(
            health, "system_python", return_value="/fake/python"
        ), mock.patch.object(
            health.subprocess, "run", return_value=failed
        ), mock.patch("builtins.__import__", side_effect=fake_import):
            errors, failure = env.real_validate_generated_errors(settings, dirs)
        self.assertIsNone(errors)
        self.assertIsNotNone(failure)
        self.assertIn("boom", failure or "")

        bad_json = mock.Mock(returncode=0, stdout="not json\n", stderr="")
        with mock.patch.object(
            health, "system_python", return_value="/fake/python"
        ), mock.patch.object(
            health.subprocess, "run", return_value=bad_json
        ), mock.patch("builtins.__import__", side_effect=fake_import):
            errors, failure = env.real_validate_generated_errors(settings, dirs)
        self.assertIsNone(errors)
        self.assertIn("invalid JSON", failure or "")

    def test_unknown_fix_id_is_rejected(self) -> None:
        env = self._env()
        result = health.apply_fix("not_a_fix", env.settings_path, home=env.home)
        self.assertFalse(result.ok)
        self.assertIn("Unknown fix", result.message)
        self.assertEqual(result.changed, [])

    def test_dotfiles_status_offers_both_chezmoi_sync_fixes(self) -> None:
        env = self._env()
        env.make_healthy()
        self.assertEqual(
            health.DOTFILES_SYNC_FIXES,
            ("fix_chezmoi_to_repo", "fix_chezmoi_from_repo"),
        )
        checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        status = checks["dotfiles.status"]
        self.assertEqual(status.status, "ok")
        self.assertEqual(status.fix_id, "fix_chezmoi_from_repo")
        self.assertEqual(status.fix_risk, "needs_apply")
        self.assertEqual(status.fix_label, "Sync from repo")

        with mock.patch.dict(
            os.environ, {"FAKE_CHEZMOI_STATUS": " M .zshrc\n M .gitconfig\n"}
        ):
            checks = _by_id(health.run_checks(env.settings_path, home=env.home))
        status = checks["dotfiles.status"]
        self.assertEqual(status.status, "warn")
        self.assertEqual(status.fix_id, "fix_chezmoi_to_repo")
        self.assertEqual(status.fix_label, "Sync to repo")
        self.assertEqual(status.fix_risk, "needs_apply")
        self.assertIn("2 file(s) differ", status.summary)

    def test_fix_chezmoi_from_repo_runs_update_and_reports_output(self) -> None:
        env = self._env()
        env.make_healthy()
        environment = {
            "FAKE_CHEZMOI_UPDATE_OUTPUT": "Fast-forward\nchanged .zshrc\n",
        }
        with mock.patch.dict(os.environ, environment):
            result = health.apply_fix(
                "fix_chezmoi_from_repo", env.settings_path, home=env.home
            )
        self.assertTrue(result.ok, result.message)
        self.assertIn("Synced dotfiles from", result.message)
        self.assertEqual(result.changed, ["Fast-forward", "changed .zshrc"])
        self.assertEqual(result.risk, "needs_apply")
        lines = env.chezmoi_log()
        self.assertEqual(lines[-1], "update --force")

        again = health.apply_fix(
            "fix_chezmoi_from_repo", env.settings_path, home=env.home
        )
        self.assertTrue(again.ok, again.message)
        self.assertIn("already up to date", again.message)
        self.assertEqual(again.changed, [])

    def test_fix_chezmoi_from_repo_failure_modes(self) -> None:
        env = self._env()
        env.make_healthy()

        with mock.patch.dict(
            os.environ,
            {
                "FAKE_CHEZMOI_UPDATE_RC": "1",
                "FAKE_CHEZMOI_UPDATE_ERROR": "fatal: merge conflict\n",
            },
        ):
            failed = health.apply_fix(
                "fix_chezmoi_from_repo", env.settings_path, home=env.home
            )
        self.assertFalse(failed.ok)
        self.assertIn("merge conflict", failed.message)

        with mock.patch.object(health, "_run_tool", return_value=None):
            timed_out = health.apply_fix(
                "fix_chezmoi_from_repo", env.settings_path, home=env.home
            )
        self.assertFalse(timed_out.ok)
        self.assertIn("timed out", timed_out.message)

        source = env.home / ".local/share/chezmoi"
        source.rmdir()
        missing_source = health.apply_fix(
            "fix_chezmoi_from_repo", env.settings_path, home=env.home
        )
        self.assertFalse(missing_source.ok)
        self.assertIn("source tree was not found", missing_source.message)
        source.mkdir()

        empty = self.root / "empty-bin"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            missing_tool = health.apply_fix(
                "fix_chezmoi_from_repo", env.settings_path, home=env.home
            )
        self.assertFalse(missing_tool.ok)
        self.assertIn("chezmoi was not found", missing_tool.message)

    def test_fix_chezmoi_to_repo_runs_sync_script_and_reports_output(self) -> None:
        env = self._env()
        env.make_healthy()
        environment = {
            "FAKE_CHEZMOI_SYNC_OUTPUT": (
                "chezmoi-sync: adding 1 new file(s):\n"
                "To https://github.com/AhmedHalim96/dotfiles.git\n"
            ),
        }
        with mock.patch.dict(os.environ, environment):
            result = health.apply_fix(
                "fix_chezmoi_to_repo", env.settings_path, home=env.home
            )
        self.assertTrue(result.ok, result.message)
        self.assertIn("Synced local dotfiles to", result.message)
        self.assertEqual(
            result.changed,
            [
                "chezmoi-sync: adding 1 new file(s):",
                "To https://github.com/AhmedHalim96/dotfiles.git",
            ],
        )
        self.assertEqual(result.risk, "needs_apply")
        self.assertEqual(env.chezmoi_sync_log(), ["run"])

        again = health.apply_fix(
            "fix_chezmoi_to_repo", env.settings_path, home=env.home
        )
        self.assertTrue(again.ok, again.message)
        self.assertIn("already up to date", again.message)
        self.assertEqual(again.changed, [])
        self.assertEqual(env.chezmoi_sync_log(), ["run", "run"])
        self.assertEqual(env.chezmoi_log(), [])

    def test_fix_chezmoi_to_repo_failure_modes(self) -> None:
        env = self._env()
        env.make_healthy()

        with mock.patch.dict(
            os.environ,
            {
                "FAKE_CHEZMOI_SYNC_RC": "1",
                "FAKE_CHEZMOI_SYNC_ERROR": "fatal: push rejected\n",
            },
        ):
            failed = health.apply_fix(
                "fix_chezmoi_to_repo", env.settings_path, home=env.home
            )
        self.assertFalse(failed.ok)
        self.assertIn("push rejected", failed.message)

        with mock.patch.object(health, "_run_tool", return_value=None):
            timed_out = health.apply_fix(
                "fix_chezmoi_to_repo", env.settings_path, home=env.home
            )
        self.assertFalse(timed_out.ok)
        self.assertIn("timed out", timed_out.message)

        script = env.home / ".local/bin/chezmoi-sync"
        script.chmod(0o644)
        not_executable = health.apply_fix(
            "fix_chezmoi_to_repo", env.settings_path, home=env.home
        )
        self.assertFalse(not_executable.ok)
        self.assertIn("not executable", not_executable.message)

        script.unlink()
        missing_script = health.apply_fix(
            "fix_chezmoi_to_repo", env.settings_path, home=env.home
        )
        self.assertFalse(missing_script.ok)
        self.assertIn("script was not found", missing_script.message)

        source = env.home / ".local/share/chezmoi"
        source.rmdir()
        missing_source = health.apply_fix(
            "fix_chezmoi_to_repo", env.settings_path, home=env.home
        )
        self.assertFalse(missing_source.ok)
        self.assertIn("source tree was not found", missing_source.message)
        source.mkdir()

        env.install_tools()
        empty = self.root / "empty-bin"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            missing_tool = health.apply_fix(
                "fix_chezmoi_to_repo", env.settings_path, home=env.home
            )
        self.assertFalse(missing_tool.ok)
        self.assertIn("chezmoi was not found", missing_tool.message)


if __name__ == "__main__":
    unittest.main()

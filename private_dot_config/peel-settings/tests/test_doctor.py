"""Tests for ``peel doctor`` formatting, exit codes and CLI wiring."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import peel.cli as peel_cli
from peel.modules import doctor_mod
from peelgen import health


def _check(
    check_id: str,
    category: str,
    status: str = "ok",
    *,
    fix_id: str | None = None,
    command: str = "",
    fix_label: str = "",
    fix_risk: str = "",
) -> health.CheckResult:
    return health._check(
        check_id,
        category,
        f"Title {check_id}",
        f"{status} summary",
        status,
        detail=f"detail {check_id}",
        fix_id=fix_id,
        command=command,
        fix_label=fix_label,
        fix_risk=fix_risk,
    )


class DoctorTests(unittest.TestCase):
    def test_json_output_filters_category_and_exits_zero_on_warnings(self) -> None:
        path = "/tmp/peel-settings.json"
        checks = [
            _check("services.eww-bar", "services", "ok"),
            _check(
                "services.peel-dock",
                "services",
                "warn",
                fix_id="fix_services",
            ),
            _check("config.directories", "config", "warn", fix_id="fix_create_dirs"),
        ]
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(
            health, "run_checks", return_value=checks
        ) as run_checks:
            code = doctor_mod.run_doctor(
                path, as_json=True, category="services", out=out, err=err
            )
        self.assertEqual(code, 0)
        run_checks.assert_called_once_with(path)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["settings_path"], path)
        self.assertEqual(payload["overall"], "warn")
        self.assertEqual(payload["summary"]["total"], 2)
        self.assertEqual(payload["summary"]["warn"], 1)
        self.assertEqual(payload["summary"]["ok"], 1)
        self.assertEqual(payload["fixes"], [])
        self.assertEqual(
            [item["id"] for item in payload["checks"]],
            ["services.eww-bar", "services.peel-dock"],
        )
        self.assertEqual(payload["checks"][1]["fix_id"], "fix_services")
        self.assertEqual(payload["checks"][1]["fix_risk"], "safe")
        self.assertEqual(payload["checks"][1]["fix_label"], "Enable and start user services")

    def test_text_output_shows_fix_and_manual_actions(self) -> None:
        checks = [
            _check(
                "services.peel-dock",
                "services",
                "warn",
                fix_id="fix_services",
            ),
            _check(
                "system.root_helper",
                "system",
                "warn",
                command="sudo ./install-root-helper.sh",
                fix_label="Install root helper",
                fix_risk="needs_root",
            ),
            _check(
                "config.outputs",
                "config",
                "warn",
                fix_id="fix_regenerate",
            ),
        ]
        out = io.StringIO()
        with mock.patch.object(health, "run_checks", return_value=checks):
            code = doctor_mod.run_doctor("/tmp/s.json", out=out, err=io.StringIO())
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("Peel doctor — Warnings", text)
        self.assertIn("User services", text)
        self.assertIn(
            "Fix: Enable and start user services (safe) — "
            "peel doctor --fix-id fix_services",
            text,
        )
        self.assertIn(
            "Fix: Regenerate Peel outputs (needs_apply) — "
            "peel doctor --fix-id fix_regenerate",
            text,
        )
        self.assertIn(
            "Action: Install root helper (needs_root)", text
        )
        self.assertIn("Command: sudo ./install-root-helper.sh", text)

    def test_error_check_exits_nonzero(self) -> None:
        checks = [
            _check("config.settings_file", "config", "error"),
            _check("services.peel-dock", "services", "ok"),
        ]
        out = io.StringIO()
        with mock.patch.object(health, "run_checks", return_value=checks):
            code = doctor_mod.run_doctor("/tmp/s.json", as_json=True, out=out)
        self.assertEqual(code, 1)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["overall"], "error")
        self.assertEqual(payload["summary"]["error"], 1)

    def test_fix_safe_scopes_to_category_and_reruns_checks(self) -> None:
        initial = [
            _check(
                "services.peel-dock",
                "services",
                "warn",
                fix_id="fix_services",
            ),
            _check(
                "config.directories",
                "config",
                "warn",
                fix_id="fix_create_dirs",
            ),
            _check(
                "config.outputs",
                "config",
                "warn",
                fix_id="fix_regenerate",
            ),
        ]
        final = [
            _check("services.peel-dock", "services", "ok"),
            _check("config.directories", "config", "warn", fix_id="fix_create_dirs"),
        ]
        path = "/tmp/s.json"
        applied: list[tuple[str, str]] = []

        def fake_apply(fix_id: str, settings_path: str) -> health.FixResult:
            applied.append((fix_id, settings_path))
            return health.FixResult(
                fix_id,
                True,
                f"fixed {fix_id}",
                [f"{fix_id} path"],
                health.FIXES[fix_id]["risk"],
            )

        out = io.StringIO()
        with mock.patch.object(
            health, "run_checks", side_effect=[initial, final]
        ) as run_checks, mock.patch.object(
            health, "apply_fix", side_effect=fake_apply
        ):
            code = doctor_mod.run_doctor(
                path,
                as_json=True,
                category="services",
                fix_safe=True,
                out=out,
            )
        self.assertEqual(code, 0)
        self.assertEqual(applied, [("fix_services", path)])
        self.assertEqual(run_checks.call_count, 2)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["overall"], "ok")
        self.assertEqual(payload["fixes"][0]["fix_id"], "fix_services")
        self.assertEqual(payload["fixes"][0]["changed"], ["fix_services path"])
        self.assertEqual(
            [item["id"] for item in payload["checks"]],
            ["services.peel-dock"],
        )

    def test_fix_safe_applies_all_safe_fixes_once_and_skips_other_risks(self) -> None:
        initial = [
            _check(
                "services.peel-dock",
                "services",
                "warn",
                fix_id="fix_services",
            ),
            _check(
                "services.peel-lock",
                "services",
                "warn",
                fix_id="fix_services",
            ),
            _check(
                "config.directories",
                "config",
                "warn",
                fix_id="fix_create_dirs",
            ),
            _check(
                "config.outputs",
                "config",
                "warn",
                fix_id="fix_regenerate",
            ),
            _check(
                "system.root_helper",
                "system",
                "warn",
                command="sudo install-helper",
                fix_label="Install root helper",
                fix_risk="needs_root",
            ),
            _check(
                "runtime.system_python",
                "runtime",
                "warn",
                command="install python",
                fix_label="Install Python",
                fix_risk="needs_root",
            ),
        ]
        applied: list[str] = []

        def fake_apply(fix_id: str, _path: str) -> health.FixResult:
            applied.append(fix_id)
            return health.FixResult(fix_id, True, "ok", [], "safe")

        with mock.patch.object(
            health, "run_checks", side_effect=[initial, initial]
        ), mock.patch.object(health, "apply_fix", side_effect=fake_apply):
            code = doctor_mod.run_doctor(
                "/tmp/s.json", as_json=True, fix_safe=True, out=io.StringIO()
            )
        self.assertEqual(code, 0)
        self.assertEqual(applied, ["fix_services", "fix_create_dirs"])

    def test_fix_id_and_fix_failure_exit_nonzero(self) -> None:
        initial = [_check("system.age_key", "system", "error", fix_id="fix_age_key_perms")]
        fixed = [_check("system.age_key", "system", "ok")]

        with mock.patch.object(
            health, "run_checks", side_effect=[initial, fixed]
        ) as run_checks, mock.patch.object(
            health,
            "apply_fix",
            return_value=health.FixResult(
                "fix_age_key_perms", True, "changed", ["key"], "safe"
            ),
        ) as apply_fix:
            out = io.StringIO()
            code = doctor_mod.run_doctor(
                "/tmp/s.json",
                as_json=True,
                fix_id="fix_age_key_perms",
                out=out,
            )
        self.assertEqual(code, 0)
        apply_fix.assert_called_once_with("fix_age_key_perms", "/tmp/s.json")
        self.assertEqual(run_checks.call_count, 2)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["fixes"][0]["ok"])

        with mock.patch.object(
            health, "run_checks", side_effect=[initial, initial]
        ), mock.patch.object(
            health,
            "apply_fix",
            return_value=health.FixResult(
                "fix_age_key_perms", False, "no key", [], "safe"
            ),
        ):
            out = io.StringIO()
            code = doctor_mod.run_doctor(
                "/tmp/s.json",
                as_json=True,
                fix_id="fix_age_key_perms",
                out=out,
            )
        self.assertEqual(code, 1)
        payload = json.loads(out.getvalue())
        self.assertFalse(payload["fixes"][0]["ok"])
        self.assertEqual(payload["fixes"][0]["message"], "no key")

    def test_unknown_category_and_fix_id_exit_two(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(health, "run_checks") as run_checks:
            code = doctor_mod.run_doctor(
                "/tmp/s.json", category="bogus", out=out, err=err
            )
            self.assertEqual(code, 2)
            run_checks.assert_not_called()
        self.assertIn("Unknown category", err.getvalue())

        err = io.StringIO()
        with mock.patch.object(health, "run_checks") as run_checks:
            code = doctor_mod.run_doctor(
                "/tmp/s.json", fix_id="bogus", out=out, err=err
            )
            self.assertEqual(code, 2)
            run_checks.assert_not_called()
        self.assertIn("Unknown fix", err.getvalue())

    def test_cli_parser_and_dispatch(self) -> None:
        parser = peel_cli.build_parser()
        args = parser.parse_args(
            [
                "doctor",
                "--settings",
                "/tmp/s.json",
                "--json",
                "--category",
                "services",
                "--fix-safe",
                "--fix-id",
                "fix_regenerate",
            ]
        )
        self.assertEqual(args.command, "doctor")
        self.assertEqual(args.settings, "/tmp/s.json")
        self.assertTrue(args.as_json)
        self.assertEqual(args.category, "services")
        self.assertTrue(args.fix_safe)
        self.assertEqual(args.fix_id, "fix_regenerate")

        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as context:
                parser.parse_args(["doctor", "--category", "bogus"])
        self.assertEqual(context.exception.code, 2)

        with mock.patch.object(peel_cli, "run_doctor", return_value=7) as run:
            code = peel_cli.main(
                [
                    "doctor",
                    "--settings",
                    "/tmp/s.json",
                    "--json",
                    "--category",
                    "services",
                    "--fix-safe",
                    "--fix-id",
                    "fix_regenerate",
                ]
            )
        self.assertEqual(code, 7)
        run.assert_called_once_with(
            "/tmp/s.json",
            as_json=True,
            category="services",
            fix_safe=True,
            fix_id="fix_regenerate",
            sync_chezmoi_from=False,
            sync_chezmoi_to=False,
        )

    def test_sync_chezmoi_flags_map_to_fix_ids(self) -> None:
        cases = (
            ("sync_chezmoi_from", "fix_chezmoi_from_repo"),
            ("sync_chezmoi_to", "fix_chezmoi_to_repo"),
        )
        for flag, fix_id in cases:
            with self.subTest(flag=flag):
                checks = [
                    _check(
                        "dotfiles.status",
                        "dotfiles",
                        "warn",
                        fix_id=fix_id,
                    ),
                ]
                fixed = health.FixResult(
                    fix_id, True, "synced", ["changed .zshrc"], "needs_apply"
                )
                out = io.StringIO()
                with mock.patch.object(
                    health, "run_checks", side_effect=[checks, checks]
                ) as run_checks, mock.patch.object(
                    health, "apply_fix", return_value=fixed
                ) as apply_fix:
                    code = doctor_mod.run_doctor(
                        "/tmp/s.json",
                        as_json=True,
                        out=out,
                        **{flag: True},
                    )
                self.assertEqual(code, 0)
                apply_fix.assert_called_once_with(fix_id, "/tmp/s.json")
                self.assertEqual(run_checks.call_count, 2)
                payload = json.loads(out.getvalue())
                self.assertEqual(payload["fixes"][0]["fix_id"], fix_id)
                self.assertEqual(payload["fixes"][0]["changed"], ["changed .zshrc"])

    def test_sync_chezmoi_rejects_conflicting_options(self) -> None:
        err = io.StringIO()
        with mock.patch.object(health, "run_checks") as run_checks:
            code = doctor_mod.run_doctor(
                "/tmp/s.json",
                fix_id="fix_services",
                sync_chezmoi_from=True,
                err=err,
            )
        self.assertEqual(code, 2)
        run_checks.assert_not_called()
        self.assertIn("--sync-chezmoi-from", err.getvalue())

        err = io.StringIO()
        with mock.patch.object(health, "run_checks") as run_checks:
            code = doctor_mod.run_doctor(
                "/tmp/s.json",
                sync_chezmoi_from=True,
                sync_chezmoi_to=True,
                err=err,
            )
        self.assertEqual(code, 2)
        run_checks.assert_not_called()
        self.assertIn("--sync-chezmoi-to", err.getvalue())

        checks = [_check("dotfiles.status", "dotfiles", "ok")]
        fixed = health.FixResult(
            "fix_chezmoi_to_repo", True, "synced", [], "needs_apply"
        )
        with mock.patch.object(
            health, "run_checks", side_effect=[checks, checks]
        ), mock.patch.object(
            health, "apply_fix", return_value=fixed
        ) as apply_fix:
            code = doctor_mod.run_doctor(
                "/tmp/s.json",
                fix_id="fix_chezmoi_to_repo",
                sync_chezmoi_to=True,
                out=io.StringIO(),
            )
        self.assertEqual(code, 0)
        apply_fix.assert_called_once_with("fix_chezmoi_to_repo", "/tmp/s.json")

    def test_cli_sync_chezmoi_flag_dispatch(self) -> None:
        parser = peel_cli.build_parser()
        args = parser.parse_args(["doctor", "--sync-chezmoi-from"])
        self.assertTrue(args.sync_chezmoi_from)
        self.assertFalse(args.sync_chezmoi_to)
        args = parser.parse_args(["doctor", "--sync-chezmoi-to"])
        self.assertFalse(args.sync_chezmoi_from)
        self.assertTrue(args.sync_chezmoi_to)

        with mock.patch.object(peel_cli, "run_doctor", return_value=0) as run:
            code = peel_cli.main(["doctor", "--sync-chezmoi-to"])
        self.assertEqual(code, 0)
        run.assert_called_once_with(
            None,
            as_json=False,
            category=None,
            fix_safe=False,
            fix_id=None,
            sync_chezmoi_from=False,
            sync_chezmoi_to=True,
        )

    def test_cli_main_doctor_json_end_to_end(self) -> None:
        checks = [
            _check("runtime.system_python", "runtime", "ok"),
            _check("config.settings_file", "config", "error"),
        ]
        out = io.StringIO()
        with mock.patch.object(
            health, "run_checks", return_value=checks
        ), mock.patch.object(health, "apply_fix") as apply_fix, redirect_stdout(
            out
        ):
            code = peel_cli.main(["doctor", "--json"])
        self.assertEqual(code, 1)
        apply_fix.assert_not_called()
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["overall"], "error")
        self.assertEqual(payload["settings_path"], str(health.DEFAULT_SETTINGS_PATH))
        self.assertEqual(
            [item["id"] for item in payload["checks"]],
            ["runtime.system_python", "config.settings_file"],
        )


if __name__ == "__main__":
    unittest.main()

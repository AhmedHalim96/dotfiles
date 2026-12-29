"""Tests for bootstrap orchestration and stage behaviour."""

from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peel.bootstrap import BootstrapOptions, CommandResult, run_bootstrap
from peel.bootstrap.stages import system as system_stage
from tests.bootstrap_support import (
    FakeRunner,
    _write_live_repo,
    _write_os_release,
    _write_package_manifests,
    _write_post_scripts,
    _write_user_units,
)


class BootstrapEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.os_release = _write_os_release(
            self.root / "os-release", "arch", "Arch Linux"
        )
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "ZDOTDIR": str(self.home / ".config/zsh"),
                "XDG_DATA_HOME": str(self.home / ".local/share"),
                "PEEL_UI_PYTHON": "/usr/bin/python3",
            },
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def _run(
        self,
        options: BootstrapOptions,
        runner: FakeRunner,
        *,
        confirm=None,
        euid: int = 1000,
        os_release: Path | None = None,
    ):
        out = io.StringIO()
        err = io.StringIO()
        runner.out = out
        runner.err = err
        code = run_bootstrap(
            options,
            runner=runner,
            out=out,
            err=err,
            confirm=confirm,
            home=self.home,
            os_release_path=os_release or self.os_release,
            euid=euid,
        )
        return code, out.getvalue(), err.getvalue()

    def _tools(self, *extra: str) -> set[str]:
        return {
            "git",
            "age-keygen",
            "chezmoi",
            "pipx",
            "sh",
            "sudo",
            "systemctl",
            "fc-cache",
            "pacman",
            "yay",
            "dnf",
            "apt-get",
            "apt-cache",
            "zsh",
            "chsh",
            "swaync",
            *extra,
        }

    def _state(self, *, encrypted: bool = False, key: bool = True) -> None:
        dotfiles = self.home / ".local/share/chezmoi"
        dotfiles.mkdir(parents=True, exist_ok=True)
        (dotfiles / ".repo").mkdir(exist_ok=True)
        _write_package_manifests(dotfiles)
        _write_post_scripts(dotfiles)
        if encrypted:
            secret = dotfiles / "private_dot_config/secret.age"
            secret.parent.mkdir(parents=True, exist_ok=True)
            secret.write_text("encrypted", encoding="utf-8")
        if key:
            age = self.home / ".config/chezmoi/key.txt"
            age.parent.mkdir(parents=True, exist_ok=True)
            age.write_text("AGE-SECRET-KEY-TEST\n", encoding="utf-8")
            age.chmod(0o600)
        _write_live_repo(self.home)
        _write_user_units(self.home)

    def _responder(self, command: list[str]):
        if "age-keygen" in command[0]:
            return CommandResult(command, 0, "age1testrecipient\n", "")
        if command[0].endswith("/apt-cache"):
            return CommandResult(command, 0, "Package: ok\n", "")
        if command[-1:] == ["show-environment"]:
            return CommandResult(command, 0, "", "")
        return None

    def test_dry_run_on_fresh_home_makes_no_changes(self) -> None:
        runner = FakeRunner(
            dry_run=True, tools=self._tools(), responder=self._responder
        )
        options = BootstrapOptions(dry_run=True)
        code, out, err = self._run(options, runner)
        self.assertEqual(code, 0, err)
        self.assertIn("Peel bootstrap", out)
        self.assertIn("family=arch", out)
        self.assertIn("Dry run complete; no changes were made.", out)
        commands = runner.global_commands()
        self.assertTrue(any(command[:2] == ["/usr/bin/git", "clone"] for command in commands))
        self.assertTrue(
            any("/usr/bin/pacman" in command for command in commands)
        )
        self.assertTrue(
            any(command[0] == "/usr/bin/pipx" for command in commands)
        )
        self.assertTrue(
            any(command[0] == "/usr/bin/systemctl" for command in commands)
        )
        self.assertIn("No age identity", err)
        # Nothing was created in the temporary home directory.
        entries = list(self.home.iterdir())
        self.assertEqual(entries, [])

    def test_confirmation_decline_aborts_without_commands(self) -> None:
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        code, out, err = self._run(
            BootstrapOptions(), runner, confirm=lambda _prompt: False
        )
        self.assertEqual(code, 1)
        self.assertIn("Bootstrap cancelled.", err)
        self.assertEqual(runner.commands, [])
        self.assertFalse((self.home / ".local/state").exists())

    def test_root_refused(self) -> None:
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        code, out, err = self._run(BootstrapOptions(assume_yes=True), runner, euid=0)
        self.assertEqual(code, 1)
        self.assertIn("Do not run peel bootstrap as root", err)
        self.assertEqual(runner.commands, [])

    def test_unsupported_distro_refused(self) -> None:
        gentoo = _write_os_release(
            self.root / "gentoo-release", "gentoo", "Gentoo"
        )
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        code, out, err = self._run(
            BootstrapOptions(assume_yes=True), runner, os_release=gentoo
        )
        self.assertEqual(code, 1)
        self.assertIn("Unsupported distribution", err)

    def test_missing_age_key_with_encrypted_dotfiles_aborts(self) -> None:
        self._state(encrypted=True, key=False)
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        options = BootstrapOptions(
            assume_yes=True,
            skip_packages=True,
            skip_peel=True,
            skip_generate=True,
            skip_root_helper=True,
            skip_services=True,
            skip_shell=True,
        )
        code, out, err = self._run(options, runner)
        self.assertEqual(code, 1)
        self.assertIn("chezmoi age identity not found", err)
        self.assertIn("chezmoi age key", err)
        self.assertFalse(any(c[0] == "/usr/bin/chezmoi" for c in runner.global_commands()))

    def test_full_arch_run_and_idempotent_markers(self) -> None:
        self._state()
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        options = BootstrapOptions(assume_yes=True, skip_shell=True)
        code, out, err = self._run(options, runner)
        self.assertEqual(code, 0, out + err)
        commands = runner.global_commands()
        self.assertTrue(any("/usr/bin/pacman" in c for c in commands))
        self.assertTrue(any("/usr/bin/yay" in c for c in commands))

        config_path = self.home / ".config/chezmoi/chezmoi.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(
            config["sourceDir"], str(self.home / ".local/share/chezmoi")
        )
        self.assertEqual(config["age"]["recipient"], "age1testrecipient")
        self.assertEqual(config["encryption"], "age")
        self.assertEqual(stat.S_IMODE(config_path.stat().st_mode), 0o600)

        marker = self.home / ".local/state/peel-bootstrap/packages.done"
        self.assertTrue(marker.is_file())
        completion = self.home / ".config/zsh/completions/_peel"
        self.assertTrue(completion.is_symlink())
        self.assertEqual(
            completion.resolve(),
            (self.home / ".config/peel-settings/completions/_peel").resolve(),
        )
        icon = (
            self.home
            / ".local/share/icons/hicolor/512x512/apps/dev.ahmed.PeelSettings.png"
        )
        self.assertTrue(icon.is_file())
        self.assertEqual(icon.read_bytes(), b"\x89PNG\r\n\x1a\n")

        script_commands = [
            entry for entry in self.commands_with_env(runner)
            if entry["env"] and entry["env"].get("CHEZMOI_SOURCE_DIR")
        ]
        self.assertTrue(script_commands)
        self.assertTrue(
            any("--skip-hooks" in c for c in commands)
        )
        self.assertTrue(any(c[0] == "sudo" and "install-root-helper.sh" in c[-1] for c in commands))
        enabled = [c for c in commands if c[:3] == ["/usr/bin/systemctl", "--user", "enable"]]
        enabled_units = [c[-1] for c in enabled]
        self.assertIn("eww-bar.service", enabled_units)
        self.assertIn("peel-notify.service", enabled_units)
        self.assertIn("peel-notify-ui.service", enabled_units)
        self.assertIn("peel-dock.service", enabled_units)
        self.assertIn("peel-lock.service", enabled_units)
        self.assertIn("peel-wallpaper.path", enabled_units)
        self.assertNotIn("peel-bar.service", enabled_units)
        self.assertNotIn("swaync.service", enabled_units)

    @staticmethod
    def commands_with_env(runner: FakeRunner) -> list[dict]:
        return runner.commands

    def test_gtk_runtime_enables_peel_bar_and_fedora_reports_unmapped(self) -> None:
        self._state()
        _write_live_repo(self.home, runtime="gtk")
        _write_os_release(self.root / "fedora-release", "fedora", "Fedora")
        os_release = self.root / "fedora-release"
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        options = BootstrapOptions(
            assume_yes=True,
            skip_shell=True,
            skip_foreign=True,
        )
        code, out, err = self._run(options, runner, os_release=os_release)
        self.assertEqual(code, 0, out + err)
        commands = runner.global_commands()
        dnf = [c for c in commands if c[0] == "sudo" and c[1].endswith("/dnf")]
        self.assertTrue(dnf)
        self.assertIn("--skip-unavailable", dnf[0])
        self.assertFalse(any(c[0].endswith("/pacman") for c in commands))
        report = self.home / ".local/state/peel-bootstrap/unmapped-fedora.txt"
        self.assertTrue(report.is_file())
        self.assertIn("mangowm", report.read_text(encoding="utf-8"))
        enabled = [c[-1] for c in commands if c[:3] == ["/usr/bin/systemctl", "--user", "enable"]]
        self.assertIn("peel-bar.service", enabled)
        self.assertIn("peel-notify.service", enabled)
        self.assertIn(
            ["/usr/bin/systemctl", "--user", "disable", "peel-notify-ui.service"],
            commands,
        )
        self.assertNotIn("peel-notify-ui.service", enabled)
        self.assertNotIn("eww-bar.service", enabled)
        self.assertNotIn("swaync.service", enabled)

    def test_swaync_backend_unmasks_and_enables_swaync_service(self) -> None:
        self._state()
        settings_path = self.home / ".config/peel-settings/settings.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        settings["notifications"] = {"backend": "swaync"}
        settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        swaync_unit = self.home / ".config/systemd/user/swaync.service"
        swaync_unit.symlink_to("/dev/null")
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        options = BootstrapOptions(assume_yes=True, skip_shell=True)
        code, out, err = self._run(options, runner)
        self.assertEqual(code, 0, out + err)
        commands = runner.global_commands()
        self.assertIn(
            ["/usr/bin/systemctl", "--user", "unmask", "swaync.service"],
            commands,
        )
        self.assertIn(
            ["/usr/bin/systemctl", "--user", "disable", "peel-notify.service"],
            commands,
        )
        self.assertIn(
            ["/usr/bin/systemctl", "--user", "disable", "peel-notify-ui.service"],
            commands,
        )
        enabled = [
            c[-1]
            for c in commands
            if c[:3] == ["/usr/bin/systemctl", "--user", "enable"]
        ]
        self.assertIn("swaync.service", enabled)
        self.assertNotIn("peel-notify.service", enabled)
        self.assertNotIn("peel-notify-ui.service", enabled)

    def test_skip_flags_avoid_all_commands(self) -> None:
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        options = BootstrapOptions(
            assume_yes=True,
            skip_packages=True,
            skip_dotfiles=True,
            skip_post_scripts=True,
            skip_peel=True,
            skip_generate=True,
            skip_root_helper=True,
            skip_services=True,
            skip_shell=True,
        )
        code, out, err = self._run(options, runner)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(runner.commands, [])

    def test_age_key_permissions_are_fixed(self) -> None:
        self._state()
        key = self.home / ".config/chezmoi/key.txt"
        key.chmod(0o644)
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        options = BootstrapOptions(
            assume_yes=True,
            skip_packages=True,
            skip_post_scripts=True,
            skip_peel=True,
            skip_generate=True,
            skip_root_helper=True,
            skip_services=True,
            skip_shell=True,
        )
        code, out, err = self._run(options, runner)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)

    def test_distro_override_avoids_os_release(self) -> None:
        self._state()
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        options = BootstrapOptions(
            distro="debian",
            assume_yes=True,
            skip_dotfiles=True,
            skip_post_scripts=True,
            skip_peel=True,
            skip_generate=True,
            skip_root_helper=True,
            skip_services=True,
            skip_shell=True,
            core_only=True,
        )
        code, out, err = self._run(
            options, runner, os_release=Path("/nonexistent/os-release")
        )
        self.assertEqual(code, 0, out + err)
        commands = runner.global_commands()
        self.assertTrue(commands)
        self.assertTrue(commands[0][1].endswith("/apt-get"))

    def test_shell_switch_invokes_chsh(self) -> None:
        self._state()
        runner = FakeRunner(tools=self._tools(), responder=self._responder)
        passwd = mock.Mock(pw_name="tester", pw_shell="/bin/bash")
        options = BootstrapOptions(
            assume_yes=True,
            skip_packages=True,
            skip_dotfiles=True,
            skip_post_scripts=True,
            skip_peel=True,
            skip_generate=True,
            skip_root_helper=True,
            skip_services=True,
        )
        with mock.patch.object(
            system_stage.pwd, "getpwuid", return_value=passwd
        ), mock.patch.object(system_stage.os, "getuid", return_value=1000):
            code, out, err = self._run(options, runner)
        self.assertEqual(code, 0, out + err)
        chsh = [c for c in runner.global_commands() if any("chsh" in part for part in c)]
        self.assertEqual(len(chsh), 1)
        self.assertTrue(any(part.endswith("zsh") for part in chsh[0]))
        self.assertIn("tester", chsh[0])


if __name__ == "__main__":
    unittest.main()

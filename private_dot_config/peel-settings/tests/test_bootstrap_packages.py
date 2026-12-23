"""Tests for distro-native bootstrap package installers."""

from __future__ import annotations

import unittest

from peel.bootstrap import CommandResult, resolve_package_plan
from peel.bootstrap.package_install import PackageInstaller, install_plan
from tests.bootstrap_support import FakeRunner


class PackageInstallerTests(unittest.TestCase):
    def test_arch_install_uses_pacman_and_yay(self) -> None:
        runner = FakeRunner(tools={"pacman", "yay"})
        installer = PackageInstaller(runner, "arch")
        plan = resolve_package_plan("arch", None, core_only=True)
        results = install_plan(installer, plan)
        self.assertTrue(all(result.ok for result in results))
        commands = runner.global_commands()
        self.assertEqual(commands[0][1:4], ["/usr/bin/pacman", "-S", "--needed"])
        self.assertIn("/usr/bin/yay", commands[1])
        self.assertIn("eww", commands[1])

    def test_arch_builds_yay_when_missing(self) -> None:
        runner = FakeRunner(tools={"pacman"})
        installer = PackageInstaller(runner, "arch")
        result = installer.install_foreign(["eww"])
        self.assertTrue(result.ok)
        commands = runner.global_commands()
        self.assertEqual(commands[0][:2], ["git", "clone"])
        self.assertEqual(commands[1][:2], ["makepkg", "-si"])
        self.assertEqual(commands[2][:2], ["yay", "-S"])

    def test_fedora_install_uses_dnf_skip_unavailable(self) -> None:
        runner = FakeRunner(tools={"dnf"})
        installer = PackageInstaller(runner, "fedora")
        result = installer.install_native(["git", "neovim"])
        self.assertTrue(result.ok)
        self.assertEqual(
            runner.global_commands()[0],
            [
                "sudo",
                "/usr/bin/dnf",
                "install",
                "-y",
                "--skip-unavailable",
                "git",
                "neovim",
            ],
        )

    def test_debian_updates_and_filters_unavailable_packages(self) -> None:
        def responder(command):
            if command[0] == "/usr/bin/apt-cache":
                package = command[-1]
                if package == "ghost-package":
                    return CommandResult(command, 100, "", "not found")
                return CommandResult(command, 0, f"Package: {package}\n", "")
            return None

        runner = FakeRunner(
            tools={"apt-get", "apt-cache", "sudo"}, responder=responder
        )
        installer = PackageInstaller(runner, "debian")
        result = installer.install_native(["git", "ghost-package"])
        self.assertTrue(result.ok)
        self.assertEqual(result.skipped, ["ghost-package"])
        commands = runner.global_commands()
        self.assertEqual(commands[0][1:], ["/usr/bin/apt-get", "update"])
        install = commands[-1]
        self.assertEqual(
            install[:5], ["sudo", "/usr/bin/apt-get", "install", "-y", "git"]
        )
        self.assertNotIn("ghost-package", install)
        self.assertEqual(commands[1][0], "/usr/bin/apt-cache")


if __name__ == "__main__":
    unittest.main()

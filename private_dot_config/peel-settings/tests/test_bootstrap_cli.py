"""Tests for the ``peel bootstrap`` CLI flag mapping."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

import peel.cli as peel_cli
from peel.bootstrap import BootstrapOptions


class BootstrapCliTests(unittest.TestCase):
    def test_peel_cli_flags_map_to_options(self) -> None:
        captured = {}

        def fake_run(options: BootstrapOptions) -> int:
            captured["options"] = options
            return 7

        argv = [
            "bootstrap",
            "--distro",
            "fedora",
            "--dry-run",
            "--yes",
            "--dotfiles-url",
            "https://example.test/dotfiles.git",
            "--dotfiles-dir",
            "/tmp/dotfiles",
            "--age-key",
            "/tmp/key.txt",
            "--settings",
            "/tmp/settings.json",
            "--repo-dir",
            "/tmp/repo",
            "--skip-packages",
            "--skip-foreign",
            "--core-only",
            "--skip-dotfiles",
            "--skip-post-scripts",
            "--skip-peel",
            "--skip-generate",
            "--skip-root-helper",
            "--skip-services",
            "--skip-shell",
        ]
        with mock.patch.object(peel_cli, "run_bootstrap", fake_run):
            code = peel_cli.main(argv)
        self.assertEqual(code, 7)
        options = captured["options"]
        self.assertEqual(options.distro, "fedora")
        self.assertTrue(options.dry_run)
        self.assertTrue(options.assume_yes)
        self.assertEqual(options.dotfiles_url, "https://example.test/dotfiles.git")
        self.assertEqual(options.dotfiles_dir, Path("/tmp/dotfiles"))
        self.assertEqual(options.age_key, Path("/tmp/key.txt"))
        self.assertEqual(options.settings_path, Path("/tmp/settings.json"))
        self.assertEqual(options.repo_dir, Path("/tmp/repo"))
        self.assertTrue(options.skip_packages)
        self.assertTrue(options.skip_foreign)
        self.assertTrue(options.core_only)
        self.assertTrue(options.skip_dotfiles)
        self.assertTrue(options.skip_post_scripts)
        self.assertTrue(options.skip_peel)
        self.assertTrue(options.skip_generate)
        self.assertTrue(options.skip_root_helper)
        self.assertTrue(options.skip_services)
        self.assertTrue(options.skip_shell)


if __name__ == "__main__":
    unittest.main()

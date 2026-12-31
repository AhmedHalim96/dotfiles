"""Tests for package maintenance helpers and command construction."""

from __future__ import annotations

import os
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path
from unittest import mock

from peel import update_reminder
from peelui import packages


class PackageConfigTests(unittest.TestCase):
    def test_parse_pacman_cache_dirs_defaults_and_overrides(self) -> None:
        self.assertEqual(
            packages.parse_pacman_cache_dirs(""),
            [Path("/var/cache/pacman/pkg")],
        )
        self.assertEqual(
            packages.parse_pacman_cache_dirs("# CacheDir = /var/cache/pacman/pkg\n"),
            [Path("/var/cache/pacman/pkg")],
        )
        parsed = packages.parse_pacman_cache_dirs(
            "[options]\n"
            "CacheDir = /var/cache/pacman/pkg # default\n"
            "CacheDir = '/srv/cache/pkgs'\n"
            "CacheDir = /var/cache/pacman/pkg\n"
            "HoldPkg = pacman\n"
        )
        self.assertEqual(
            parsed,
            [Path("/var/cache/pacman/pkg"), Path("/srv/cache/pkgs")],
        )

    def test_read_pacman_cache_dirs_handles_missing_file(self) -> None:
        self.assertEqual(
            packages.read_pacman_cache_dirs("/nonexistent/pacman.conf"),
            [Path("/var/cache/pacman/pkg")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / "pacman.conf"
            conf.write_text("CacheDir = /tmp/custom-cache\n", encoding="utf-8")
            self.assertEqual(
                packages.read_pacman_cache_dirs(conf),
                [Path("/tmp/custom-cache")],
            )

    def test_directory_size_and_format_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cache"
            nested = root / "nested"
            nested.mkdir(parents=True)
            (root / "a.pkg.tar.zst").write_bytes(b"a" * 10)
            (nested / "b.pkg.tar.zst").write_bytes(b"b" * 25)
            total, files = packages.directory_size(root)
            self.assertEqual(total, 35)
            self.assertEqual(files, 2)
            self.assertEqual(packages.directory_size(tmp + "/missing"), (0, 0))

        self.assertEqual(packages.format_bytes(0), "0 B")
        self.assertEqual(packages.format_bytes(1023), "1023 B")
        self.assertEqual(packages.format_bytes(1024), "1.00 KiB")
        self.assertEqual(packages.format_bytes(27 * 1024**3), "27.0 GiB")
        self.assertEqual(packages.format_bytes(9 * 1024**3 + 600 * 1024**2), "9.59 GiB")

    def test_aur_cache_paths_only_existing_regular_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cache = home / ".cache"
            cache.mkdir()
            self.assertEqual(packages.aur_cache_paths(home), [])
            (cache / "yay").mkdir()
            (cache / "paru").mkdir()
            self.assertEqual(
                packages.aur_cache_paths(home),
                [("yay", cache / "yay"), ("paru", cache / "paru")],
            )

            external = home / "external"
            external.mkdir()
            target = cache / "yay"
            target.rmdir()
            target.symlink_to(external)
            self.assertEqual(
                packages.aur_cache_paths(home),
                [("paru", cache / "paru")],
            )


class PackageCommandTests(unittest.TestCase):
    def test_list_orphans_parses_and_sorts(self) -> None:
        completed = subprocess.CompletedProcess(
            ["pacman", "-Qtdq"],
            0,
            "zlib\nfoo\nfoo\n\nbar\n",
            "",
        )
        with mock.patch.object(
            packages.subprocess, "run", return_value=completed
        ) as run:
            self.assertEqual(
                packages.list_orphans("/usr/bin/pacman"), ["bar", "foo", "zlib"]
            )
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["/usr/bin/pacman", "-Qtdq"])

        empty = subprocess.CompletedProcess(
            ["pacman", "-Qtdq"], 1, "", "no targets found"
        )
        with mock.patch.object(packages.subprocess, "run", return_value=empty):
            self.assertEqual(packages.list_orphans("/usr/bin/pacman"), [])

        failed = subprocess.CompletedProcess(
            ["pacman", "-Qtdq"], 2, "", "database error"
        )
        with mock.patch.object(packages.subprocess, "run", return_value=failed):
            with self.assertRaises(RuntimeError):
                packages.list_orphans("/usr/bin/pacman")

    def test_build_paccache_command(self) -> None:
        self.assertEqual(
            packages.build_paccache_command(
                1,
                paccache_path="/usr/bin/paccache",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/paccache",
                "-r",
                "-k",
                "1",
            ],
        )
        self.assertEqual(
            packages.build_paccache_command(
                0,
                uninstalled=True,
                paccache_path="/usr/bin/paccache",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/paccache",
                "-r",
                "-u",
                "-k",
                "0",
            ],
        )
        self.assertEqual(
            packages.build_paccache_command(3),
            ["paccache", "-r", "-k", "3"],
        )
        with self.assertRaises(ValueError):
            packages.build_paccache_command(0)
        with self.assertRaises(ValueError):
            packages.build_paccache_command(-1)

    def test_build_orphan_remove_command(self) -> None:
        self.assertEqual(
            packages.build_orphan_remove_command(
                ["foo", "bar"],
                pacman_path="/usr/bin/pacman",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/pacman",
                "-Rns",
                "--noconfirm",
                "foo",
                "bar",
            ],
        )
        with self.assertRaises(ValueError):
            packages.build_orphan_remove_command([])
        with self.assertRaises(ValueError):
            packages.build_orphan_remove_command(["foo", "-R"])
        with self.assertRaises(ValueError):
            packages.build_orphan_remove_command(["bad name"])
        with self.assertRaises(ValueError):
            packages.build_orphan_remove_command(["foo;rm"])

    def test_summarize_and_run_command(self) -> None:
        self.assertEqual(
            packages.summarize_command_result(
                0,
                "==> finished: 12 packages removed (disk space saved: 1 GiB)\n",
                "",
            ),
            "==> finished: 12 packages removed (disk space saved: 1 GiB)",
        )
        self.assertEqual(
            packages.summarize_command_result(
                0, "", "no candidate packages found for pruning"
            ),
            "no candidate packages found for pruning",
        )
        self.assertEqual(
            packages.summarize_command_result(
                126,
                "",
                "Error executing command as another user: Request dismissed",
            ),
            "Authentication cancelled",
        )
        self.assertEqual(
            packages.summarize_command_result(
                126, "", "Error executing command as another user: Not authorized"
            ),
            "Administrator authentication was not authorized",
        )
        self.assertEqual(
            packages.summarize_command_result(1, "", "error: target not found"),
            "error: target not found",
        )

        with mock.patch.object(
            packages.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(
                ["/bin/true"], 0, "ok", ""
            ),
        ):
            result = packages.run_command(["/bin/true"], timeout=5)
        self.assertTrue(result.ok)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.message, "ok")

        with mock.patch.object(
            packages.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired("cmd", 5),
        ):
            result = packages.run_command(["cmd"], timeout=5)
        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 124)
        self.assertIn("timed out", result.message)

        with mock.patch.object(
            packages.subprocess, "run", side_effect=OSError("missing")
        ):
            result = packages.run_command(["missing"])
        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 127)

    def test_run_command_streaming_reports_output_and_timeout(self) -> None:
        lines: list[str] = []
        script = (
            "import sys; "
            "print('first', flush=True); "
            "print('second', file=sys.stderr, flush=True); "
            "sys.stdout.write('progress 50%\\r'); sys.stdout.flush()"
        )
        result = packages.run_command(
            [sys.executable, "-c", script],
            timeout=5,
            on_output=lines.append,
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.returncode, 0)
        self.assertIn("first", lines)
        self.assertIn("second", lines)
        self.assertIn("progress 50%", lines)
        self.assertIn("progress 50%", result.message)

        timeout_lines: list[str] = []
        timed_out = packages.run_command_streaming(
            [sys.executable, "-c", "import time; time.sleep(2)"],
            timeout=0.2,
            on_output=timeout_lines.append,
        )
        self.assertFalse(timed_out.ok)
        self.assertEqual(timed_out.returncode, 124)
        self.assertIn("timed out", timed_out.message)
        self.assertIn("Command timed out", timeout_lines)

        missing = packages.run_command_streaming(
            ["peel-definitely-missing-command"], timeout=5
        )
        self.assertFalse(missing.ok)
        self.assertEqual(missing.returncode, 127)

    def test_askpass_helper_is_generated_and_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            helper = packages.ensure_askpass_helper(
                tmp, tool_name="zenity", tool_path="/usr/bin/zenity"
            )
            self.assertIsNotNone(helper)
            assert helper is not None
            self.assertEqual(helper, packages.askpass_helper_path(tmp))
            self.assertTrue(helper.is_file())
            self.assertTrue(os.access(helper, os.X_OK))
            script = helper.read_text(encoding="utf-8")
            self.assertIn("/usr/bin/zenity --password", script)
            self.assertIn("--modal", script)
            self.assertIn(packages.ASKPASS_TITLE, script)

            yad_helper = packages.ensure_askpass_helper(
                tmp, tool_name="yad", tool_path="/usr/bin/yad"
            )
            assert yad_helper is not None
            yad_script = yad_helper.read_text(encoding="utf-8")
            self.assertIn("/usr/bin/yad --password", yad_script)
            self.assertIn("--on-top", yad_script)

            peel_helper = packages.ensure_askpass_helper(
                tmp,
                tool_name="peel",
                tool_path="/home/ahmed/.local/bin/peel",
            )
            assert peel_helper is not None
            peel_script = peel_helper.read_text(encoding="utf-8")
            self.assertIn(
                "exec /home/ahmed/.local/bin/peel launch --dmenu "
                '--prompt-only="$1" --placeholder="" --password',
                peel_script,
            )
            with self.assertRaises(ValueError):
                packages.askpass_helper_script("xmessage", "/usr/bin/xmessage")

            env = packages.askpass_environment("/usr/bin/zenity", tmp)
            self.assertIsNotNone(env)
            assert env is not None
            self.assertEqual(
                env["SUDO_ASKPASS"],
                str(packages.askpass_helper_path(tmp)),
            )
            default_env = packages.askpass_environment("", tmp)
            self.assertEqual(
                default_env["SUDO_ASKPASS"],
                str(packages.askpass_helper_path(tmp)),
            )
            self.assertIsNone(
                packages.askpass_environment("/nonexistent/zenity", tmp)
            )

    def test_askpass_provider_prefers_peel_launcher(self) -> None:
        available = {
            "peel": "/home/ahmed/.local/bin/peel",
            "zenity": "/usr/bin/zenity",
            "yad": "/usr/bin/yad",
        }
        with mock.patch.object(
            packages.shutil, "which", side_effect=available.get
        ):
            self.assertEqual(
                packages.find_askpass_tool(),
                ("peel", "/home/ahmed/.local/bin/peel"),
            )
        available.pop("peel")
        with mock.patch.object(
            packages.shutil, "which", side_effect=available.get
        ):
            self.assertEqual(
                packages.find_askpass_tool(), ("zenity", "/usr/bin/zenity")
            )

    def test_peel_askpass_helper_forwards_prompt_and_password(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_peel = root / "bin" / "peel"
            fake_peel.parent.mkdir()
            fake_peel.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$@\"\n"
                "printf 'secret-password\\n'\n",
                encoding="utf-8",
            )
            fake_peel.chmod(0o755)
            home = root / "home"
            env = packages.askpass_environment(str(fake_peel), home)
            self.assertIsNotNone(env)
            assert env is not None
            helper = Path(env["SUDO_ASKPASS"])
            self.assertEqual(helper, packages.askpass_helper_path(home))
            prompt = "[sudo] password for ahmed: "
            result = subprocess.run(
                [str(helper), prompt],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0)
            self.assertEqual(
                result.stdout.splitlines(),
                [
                    "launch",
                    "--dmenu",
                    f"--prompt-only={prompt}",
                    "--placeholder=",
                    "--password",
                    "secret-password",
                ],
            )

    def test_privilege_session_reuses_sudo_cache_and_wraps_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cached = subprocess.CompletedProcess(
                ["/usr/bin/sudo", "-n", "-v"],
                1,
                "",
                "sudo: a password is required\n",
            )
            prompted = subprocess.CompletedProcess(
                ["/usr/bin/sudo", "-A", "-v"], 0, "", ""
            )
            session = packages.PrivilegeSession(
                sudo_path="/usr/bin/sudo",
                pkexec_path="/usr/bin/pkexec",
                askpass_tool="/usr/bin/zenity",
                home=tmp,
            )
            lines: list[str] = []
            with mock.patch.object(
                packages.subprocess, "run", side_effect=[cached, prompted]
            ) as run:
                result = session.ensure_authenticated(on_output=lines.append)
            self.assertTrue(result.ok)
            self.assertEqual(
                [call.args[0] for call in run.call_args_list],
                [
                    ["/usr/bin/sudo", "-n", "-v"],
                    ["/usr/bin/sudo", "-A", "-v"],
                ],
            )
            env = run.call_args_list[1].kwargs["env"]
            self.assertEqual(
                env["SUDO_ASKPASS"],
                str(packages.askpass_helper_path(tmp)),
            )
            self.assertTrue(
                any("Waiting for administrator password" in line for line in lines)
            )
            command = session.command(
                [
                    "/usr/bin/pkexec",
                    "/usr/bin/pacman",
                    "-S",
                    "--needed",
                    "--noconfirm",
                    "kitty",
                ]
            )
            self.assertEqual(
                command,
                [
                    "/usr/bin/sudo",
                    "-n",
                    "--",
                    "/usr/bin/pacman",
                    "-S",
                    "--needed",
                    "--noconfirm",
                    "kitty",
                ],
            )

            cached_session = packages.PrivilegeSession(
                sudo_path="/usr/bin/sudo",
                pkexec_path="/usr/bin/pkexec",
                askpass_tool="/usr/bin/zenity",
                home=tmp,
            )
            with mock.patch.object(
                packages.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    ["/usr/bin/sudo", "-n", "-v"], 0, "", ""
                ),
            ) as run:
                result = cached_session.ensure_authenticated()
            self.assertTrue(result.ok)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["/usr/bin/sudo", "-n", "-v"])

    def test_privilege_session_auth_errors_and_pkexec_fallback(self) -> None:
        self.assertEqual(
            packages.summarize_sudo_auth_error(
                1, "", "sudo: no password was provided\nsudo: a password is required\n"
            ),
            "Authentication cancelled",
        )
        self.assertEqual(
            packages.summarize_sudo_auth_error(
                1, "", "Sorry, try again.\nsudo: 3 incorrect password attempts\n"
            ),
            "Incorrect administrator password",
        )
        self.assertEqual(
            packages.summarize_sudo_auth_error(
                1,
                "",
                "ahmed is not in the sudoers file. This incident will be reported.\n",
            ),
            "Administrator authentication is not permitted for this user",
        )

        fallback_session = packages.PrivilegeSession(
            sudo_path="/usr/bin/sudo",
            pkexec_path="/usr/bin/pkexec",
            askpass_tool="/usr/bin/zenity",
        )
        with (
            mock.patch.object(
                packages, "sudo_credentials_cached", return_value=False
            ),
            mock.patch.object(
                packages,
                "authenticate_sudo",
                return_value=packages.ActionResult(
                    False,
                    1,
                    "Administrator authentication is not permitted for this user",
                ),
            ),
        ):
            result = fallback_session.ensure_authenticated()
        self.assertTrue(result.ok)
        self.assertFalse(fallback_session.sudo_available)
        self.assertEqual(
            fallback_session.command(
                ["/usr/bin/pkexec", "/usr/bin/pacman", "-Su"]
            ),
            ["/usr/bin/pkexec", "/usr/bin/pacman", "-Su"],
        )

        unsupported = packages.PrivilegeSession()
        self.assertFalse(unsupported.available)
        self.assertFalse(unsupported.ensure_authenticated().ok)

    def test_package_status_privilege_availability(self) -> None:
        base = {
            "pacman": "/usr/bin/pacman",
            "paccache": "/usr/bin/paccache",
            "cache_dirs": (),
            "orphans": (),
            "orphans_error": "",
            "aur_caches": (),
        }
        self.assertTrue(
            packages.PackageStatus(
                pkexec="/usr/bin/pkexec", **base
            ).privileged
        )
        self.assertTrue(
            packages.PackageStatus(
                pkexec=None,
                sudo="/usr/bin/sudo",
                askpass_tool="/usr/bin/zenity",
                **base,
            ).privileged
        )
        self.assertFalse(
            packages.PackageStatus(
                pkexec=None,
                sudo="/usr/bin/sudo",
                askpass_tool=None,
                **base,
            ).privileged
        )
        self.assertFalse(packages.PackageStatus(pkexec=None, **base).privileged)

    def test_format_command_for_progress_hides_inline_helper(self) -> None:
        command = packages.build_pin_packages_command(
            ["linux", "firefox"],
            True,
            pkexec_path="/usr/bin/pkexec",
            python_path="/usr/bin/python3",
        )
        preview = packages.format_command_for_progress(command)
        self.assertIn("<IgnorePkg helper>", preview)
        self.assertIn("linux", preview)
        self.assertIn("firefox", preview)
        self.assertNotIn("import os", preview)
        self.assertNotIn("IgnorePkg =", preview)
        install = packages.build_install_packages_command(["kitty"])
        self.assertIn("--needed", packages.format_command_for_progress(install))


class PackageCleanupTests(unittest.TestCase):
    def test_clear_cache_directory_removes_contents_and_preserves_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "yay"
            nested = root / "pkg" / "src"
            nested.mkdir(parents=True)
            (root / "a.pkg.tar.zst").write_bytes(b"a" * 12)
            (nested / "source.tar").write_bytes(b"b" * 8)
            root_handle = root.stat().st_ino

            freed, errors = packages.clear_cache_directory(root)
            self.assertEqual(errors, [])
            self.assertEqual(freed, 20)
            self.assertTrue(root.is_dir())
            self.assertEqual(root.stat().st_ino, root_handle)
            self.assertEqual(list(root.iterdir()), [])

            freed, errors = packages.clear_cache_directory(root)
            self.assertEqual((freed, errors), (0, []))
            self.assertEqual(
                packages.clear_cache_directory(tmp + "/missing"), (0, [])
            )

    def test_clear_cache_directory_unlinks_symlinks_without_following(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cache"
            root.mkdir()
            outside = Path(tmp) / "precious"
            outside.mkdir()
            (outside / "keep.txt").write_text("important", encoding="utf-8")
            (root / "link").symlink_to(outside)

            freed, errors = packages.clear_cache_directory(root)
            self.assertEqual(errors, [])
            self.assertEqual(freed, 0)
            self.assertFalse((root / "link").exists())
            self.assertTrue((outside / "keep.txt").is_file())

            linked_root = Path(tmp) / "linked-cache"
            linked_root.symlink_to(outside)
            freed, errors = packages.clear_cache_directory(linked_root)
            self.assertEqual((freed, errors), (0, []))
            self.assertTrue((outside / "keep.txt").is_file())

    def test_clear_aur_caches_aggregates_paths_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "yay"
            second = Path(tmp) / "paru"
            first.mkdir()
            second.mkdir()
            (first / "a").write_bytes(b"a" * 5)
            (second / "b").write_bytes(b"b" * 7)
            freed, errors = packages.clear_aur_caches([first, second])
            self.assertEqual(errors, [])
            self.assertEqual(freed, 12)
            self.assertEqual(list(first.iterdir()), [])
            self.assertEqual(list(second.iterdir()), [])

    def test_collect_status_reports_caches_and_orphans(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            cache = home / ".cache" / "yay"
            cache.mkdir(parents=True)
            (cache / "pkg.tar.zst").write_bytes(b"x" * 100)
            pacman_cache = root / "var/cache/pacman/pkg"
            pacman_cache.mkdir(parents=True)
            (pacman_cache / "pkg-1-1-x86_64.pkg.tar.zst").write_bytes(
                b"y" * 64
            )
            other_cache = root / "missing-cache"
            conf = root / "pacman.conf"
            conf.write_text(
                "[options]\n"
                f"CacheDir = {pacman_cache}\nCacheDir = {other_cache}\n"
                "IgnorePkg = foo, bar\n",
                encoding="utf-8",
            )
            auto = packages.AutoUpdateStatus(
                True,
                packages.AUTO_UPDATE_TIMER,
                packages.AUTO_UPDATE_SERVICE,
                True,
                True,
                False,
                "download",
                "2026-12-30 05:31",
                "in 3d 10min",
                "",
                "",
            )
            reminder = packages.ReminderStatus(
                False, 24, False, False, "", "", ""
            )
            updates = (
                packages.UpdateInfo("foo", "1.0-1", "1.0-2"),
            )
            aur_updates = (
                packages.UpdateInfo("yay-bin", "1.0-1", "1.1-1"),
            )
            with (
                mock.patch.object(
                    packages, "list_orphans", return_value=["orphan-a", "orphan-b"]
                ),
                mock.patch.object(packages, "list_updates", return_value=updates),
                mock.patch.object(
                    packages, "list_aur_updates", return_value=aur_updates
                ),
                mock.patch.object(
                    packages, "collect_auto_update_status", return_value=auto
                ),
                mock.patch.object(
                    packages, "collect_reminder_status", return_value=reminder
                ),
            ):
                status = packages.collect_status(
                    conf_path=conf,
                    home=home,
                    pacman_path="/usr/bin/pacman",
                    paccache_path="/usr/bin/paccache",
                    pkexec_path="/usr/bin/pkexec",
                    sudo_path="/usr/bin/sudo",
                    askpass_tool="/usr/bin/zenity",
                    aur_helper_path="/usr/bin/yay",
                )
            self.assertEqual(status.pacman, "/usr/bin/pacman")
            self.assertEqual(status.paccache, "/usr/bin/paccache")
            self.assertEqual(status.pkexec, "/usr/bin/pkexec")
            self.assertEqual(status.sudo, "/usr/bin/sudo")
            self.assertEqual(status.askpass_tool, "/usr/bin/zenity")
            self.assertTrue(status.privileged)
            self.assertEqual(status.orphans, ("orphan-a", "orphan-b"))
            self.assertEqual(status.orphans_error, "")
            self.assertEqual(
                status.cache_dirs,
                (
                    packages.CacheInfo(pacman_cache, True, 64, 1),
                    packages.CacheInfo(other_cache, False, 0, 0),
                ),
            )
            self.assertEqual(
                status.aur_caches,
                (packages.AurCache("yay", cache, 100, 1),),
            )
            self.assertEqual(status.pinned, ("foo", "bar"))
            self.assertEqual(status.pinned_error, "")
            self.assertEqual(status.updates, updates)
            self.assertEqual(status.updates_error, "")
            self.assertEqual(status.aur_helper, "/usr/bin/yay")
            self.assertEqual(status.aur_updates, aur_updates)
            self.assertEqual(status.aur_updates_error, "")
            self.assertEqual(status.auto_update, auto)
            self.assertEqual(status.reminder, reminder)
            self.assertEqual(status.python3, packages._system_python())

    def test_collect_status_handles_missing_tools_and_orphan_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            conf = root / "pacman.conf"
            conf.write_text("CacheDir = /missing/cache\n", encoding="utf-8")
            auto = packages.AutoUpdateStatus(
                False,
                packages.AUTO_UPDATE_TIMER,
                packages.AUTO_UPDATE_SERVICE,
                False,
                False,
                False,
                "unknown",
                "",
                "",
                "",
                "systemctl was not found on PATH",
            )
            reminder = packages.ReminderStatus(
                False, 24, False, False, "", "", "systemctl was not found on PATH"
            )
            with (
                mock.patch.object(
                    packages, "list_orphans", side_effect=RuntimeError("db locked")
                ),
                mock.patch.object(
                    packages, "list_updates", side_effect=RuntimeError("db locked")
                ),
                mock.patch.object(
                    packages, "collect_auto_update_status", return_value=auto
                ),
                mock.patch.object(
                    packages, "collect_reminder_status", return_value=reminder
                ),
            ):
                status = packages.collect_status(
                    conf_path=conf,
                    home=home,
                    pacman_path="/usr/bin/pacman",
                    paccache_path="",
                    pkexec_path="",
                    sudo_path="",
                    askpass_tool="",
                    aur_helper_path="",
                )
            self.assertIsNone(status.paccache)
            self.assertIsNone(status.pkexec)
            self.assertFalse(status.privileged)
            self.assertEqual(status.orphans, ())
            self.assertEqual(status.orphans_error, "db locked")
            self.assertEqual(status.updates, ())
            self.assertEqual(status.updates_error, "db locked")
            self.assertIsNone(status.aur_helper)
            self.assertEqual(status.aur_updates, ())
            self.assertEqual(
                status.aur_updates_error, "yay or paru was not found on PATH"
            )
            self.assertEqual(status.aur_caches, ())

            with (
                mock.patch.object(
                    packages, "collect_auto_update_status", return_value=auto
                ),
                mock.patch.object(
                    packages, "collect_reminder_status", return_value=reminder
                ),
            ):
                status = packages.collect_status(
                    conf_path=conf,
                    home=home,
                    pacman_path="",
                    paccache_path="",
                    pkexec_path="",
                    aur_helper_path="",
                )
            self.assertIsNone(status.pacman)
            self.assertEqual(status.orphans_error, "pacman was not found on PATH")
            self.assertEqual(status.updates_error, "pacman was not found on PATH")


class PackagePinTests(unittest.TestCase):
    def test_parse_ignorepkg_only_reads_options_section(self) -> None:
        text = (
            "[options]\n"
            "HoldPkg = pacman\n"
            "IgnorePkg = foo, bar # keep foo pinned\n"
            "\n"
            "[core]\n"
            "IgnorePkg = ignored-repo-entry\n"
        )
        self.assertEqual(packages.parse_ignorepkg(text), ["foo", "bar"])
        self.assertEqual(packages.parse_ignorepkg("IgnorePkg = foo\n"), [])

    def test_set_ignorepkg_add_remove_and_preserve_file(self) -> None:
        original = (
            "[options]\n"
            "HoldPkg = pacman\n"
            "\n"
            "[core]\n"
            "Include = /etc/pacman.d/mirrorlist\n"
        )
        added = packages.set_ignorepkg(original, "linux", True)
        self.assertTrue(
            added.startswith("[options]\nIgnorePkg = linux\nHoldPkg = pacman\n")
        )
        self.assertIn("[core]\nInclude = /etc/pacman.d/mirrorlist\n", added)
        self.assertEqual(packages.parse_ignorepkg(added), ["linux"])

        added_two = packages.set_ignorepkg(added, "firefox", True)
        self.assertEqual(packages.parse_ignorepkg(added_two), ["linux", "firefox"])
        self.assertEqual(added_two.count("IgnorePkg"), 1)

        removed = packages.set_ignorepkg(added_two, "linux", False)
        self.assertEqual(packages.parse_ignorepkg(removed), ["firefox"])
        removed_all = packages.set_ignorepkg(removed, "firefox", False)
        self.assertEqual(packages.parse_ignorepkg(removed_all), [])
        self.assertIn("IgnorePkg =\n", removed_all)
        self.assertIn("[core]\nInclude = /etc/pacman.d/mirrorlist\n", removed_all)

        with self.assertRaises(ValueError):
            packages.set_ignorepkg(original, "-R", True)
        with self.assertRaises(ValueError):
            packages.set_ignorepkg(original, "foo;rm", True)
        with self.assertRaises(ValueError):
            packages.set_ignorepkg(original, "", True)

    def test_set_ignorepkg_creates_or_adds_options_and_handles_crlf(self) -> None:
        created = packages.set_ignorepkg("HoldPkg = pacman\n", "foo", True)
        self.assertEqual(
            created, "[options]\nIgnorePkg = foo\nHoldPkg = pacman\n"
        )
        self.assertEqual(packages.parse_ignorepkg(created), ["foo"])
        no_newline = packages.set_ignorepkg("[options]", "bar", True)
        self.assertEqual(no_newline, "[options]\nIgnorePkg = bar\n")
        crlf = packages.set_ignorepkg(
            "[options]\r\nHoldPkg = pacman\r\n", "foo", True
        )
        self.assertIn("IgnorePkg = foo\r\n", crlf)

    def test_ignorepkg_priv_script_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / "pacman.conf"
            conf.write_text(
                "[options]\nHoldPkg = pacman\n\n[core]\nColor\n",
                encoding="utf-8",
            )
            add = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.IGNOREPKG_SCRIPT,
                    str(conf),
                    "add",
                    "linux",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(add.returncode, 0, add.stderr)
            self.assertIn("Pinned linux", add.stdout)
            text = conf.read_text(encoding="utf-8")
            self.assertEqual(packages.parse_ignorepkg(text), ["linux"])
            self.assertIn("[core]\nColor\n", text)
            remove = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.IGNOREPKG_SCRIPT,
                    str(conf),
                    "remove",
                    "linux",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(remove.returncode, 0, remove.stderr)
            self.assertEqual(
                packages.parse_ignorepkg(conf.read_text(encoding="utf-8")), []
            )
            invalid = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.IGNOREPKG_SCRIPT,
                    str(conf),
                    "add",
                    "-R",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertNotEqual(invalid.returncode, 0)

    def test_build_pin_command(self) -> None:
        command = packages.build_pin_command(
            "linux",
            True,
            conf_path="/etc/pacman.conf",
            pkexec_path="/usr/bin/pkexec",
            python_path="/usr/bin/python3",
        )
        self.assertEqual(
            command[:7],
            [
                "/usr/bin/pkexec",
                "/usr/bin/python3",
                "-I",
                "-c",
                packages.IGNOREPKG_SCRIPT,
                "/etc/pacman.conf",
                "add",
            ],
        )
        self.assertEqual(command[-1], "linux")
        with self.assertRaises(ValueError):
            packages.build_pin_command("bad name", True)
        unpin = packages.build_pin_command(
            "linux", False, pkexec_path="/usr/bin/pkexec"
        )
        self.assertEqual(unpin[6], "remove")

    def test_set_ignorepkg_many_and_batch_pin_command(self) -> None:
        original = "[options]\nHoldPkg = pacman\n\n[core]\nColor\n"
        added = packages.set_ignorepkg_many(
            original, ["linux", "firefox", "linux"], True
        )
        self.assertEqual(
            packages.parse_ignorepkg(added), ["linux", "firefox"]
        )
        self.assertIn("[core]\nColor\n", added)
        removed = packages.set_ignorepkg_many(added, ["linux"], False)
        self.assertEqual(packages.parse_ignorepkg(removed), ["firefox"])
        with self.assertRaises(ValueError):
            packages.set_ignorepkg_many(original, [], True)
        with self.assertRaises(ValueError):
            packages.set_ignorepkg_many(original, ["ok", "bad name"], True)

        command = packages.build_pin_packages_command(
            ["linux", "firefox"],
            True,
            conf_path="/etc/pacman.conf",
            pkexec_path="/usr/bin/pkexec",
            python_path="/usr/bin/python3",
        )
        self.assertEqual(
            command[:5],
            [
                "/usr/bin/pkexec",
                "/usr/bin/python3",
                "-I",
                "-c",
                packages.IGNOREPKG_SCRIPT,
            ],
        )
        self.assertEqual(
            command[5:],
            ["/etc/pacman.conf", "add", "linux", "firefox"],
        )
        with self.assertRaises(ValueError):
            packages.build_pin_packages_command([], True)

    def test_ignorepkg_priv_script_batches_multiple_packages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / "pacman.conf"
            conf.write_text("[options]\nHoldPkg = pacman\n", encoding="utf-8")
            add = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.IGNOREPKG_SCRIPT,
                    str(conf),
                    "add",
                    "linux",
                    "firefox",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(add.returncode, 0, add.stderr)
            self.assertIn("Pinned linux, firefox", add.stdout)
            text = conf.read_text(encoding="utf-8")
            self.assertEqual(
                packages.parse_ignorepkg(text), ["linux", "firefox"]
            )
            bad = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.IGNOREPKG_SCRIPT,
                    str(conf),
                    "remove",
                    "linux",
                    "bad name",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(
                packages.parse_ignorepkg(conf.read_text(encoding="utf-8")),
                ["linux", "firefox"],
            )
            remove = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.IGNOREPKG_SCRIPT,
                    str(conf),
                    "remove",
                    "linux",
                    "firefox",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(remove.returncode, 0, remove.stderr)
            self.assertIn("Unpinned linux, firefox", remove.stdout)
            self.assertEqual(
                packages.parse_ignorepkg(conf.read_text(encoding="utf-8")), []
            )


class PackageManagementCommandTests(unittest.TestCase):
    def test_package_install_and_uninstall_commands(self) -> None:
        self.assertEqual(
            packages.build_install_package_command(
                "kitty",
                pacman_path="/usr/bin/pacman",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/pacman",
                "-S",
                "--needed",
                "--noconfirm",
                "kitty",
            ],
        )
        self.assertEqual(
            packages.build_uninstall_package_command(
                "kitty",
                pacman_path="/usr/bin/pacman",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/pacman",
                "-Rns",
                "--noconfirm",
                "kitty",
            ],
        )
        self.assertEqual(
            packages.build_update_install_command(
                pacman_path="/usr/bin/pacman",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/pacman",
                "-Su",
                "--noconfirm",
            ],
        )
        self.assertEqual(
            packages.build_aur_update_install_command(
                helper_path="/usr/bin/yay"
            ),
            [
                "/usr/bin/yay",
                "-Sua",
                "--noconfirm",
                "--sudoloop",
                "--sudoflags=-A",
            ],
        )
        with mock.patch.object(
            packages, "find_aur_helper_path", return_value=None
        ):
            with self.assertRaises(RuntimeError):
                packages.build_aur_update_install_command()
        with self.assertRaises(ValueError):
            packages.build_install_package_command("foo;bar")
        with self.assertRaises(ValueError):
            packages.build_uninstall_package_command("-R")

    def test_batch_install_and_uninstall_commands(self) -> None:
        self.assertEqual(
            packages.build_install_packages_command(
                ["kitty", "firefox", "kitty"],
                pacman_path="/usr/bin/pacman",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/pacman",
                "-S",
                "--needed",
                "--noconfirm",
                "kitty",
                "firefox",
            ],
        )
        self.assertEqual(
            packages.build_uninstall_packages_command(
                ["kitty", "firefox"],
                pacman_path="/usr/bin/pacman",
                pkexec_path="/usr/bin/pkexec",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/pacman",
                "-Rns",
                "--noconfirm",
                "kitty",
                "firefox",
            ],
        )
        with self.assertRaises(ValueError):
            packages.build_install_packages_command([])
        with self.assertRaises(ValueError):
            packages.build_uninstall_packages_command(["ok", "bad name"])

    def test_aur_install_and_sudo_wrapper_commands(self) -> None:
        self.assertEqual(
            packages.build_aur_install_command(
                ["yay-bin", "spotify"],
                helper_path="/usr/bin/yay",
            ),
            [
                "/usr/bin/yay",
                "-S",
                "--aur",
                "--needed",
                "--noconfirm",
                "--sudoloop",
                "--sudoflags=-A",
                "yay-bin",
                "spotify",
            ],
        )
        with mock.patch.object(
            packages, "find_aur_helper_path", return_value=None
        ):
            with self.assertRaises(RuntimeError):
                packages.build_aur_install_command(["yay-bin"])
        with self.assertRaises(ValueError):
            packages.build_aur_install_command(["bad name"])

        helper_command = [
            "/usr/bin/yay",
            "-Sua",
            "--noconfirm",
            "--sudoloop",
            "--sudoflags=-A",
        ]
        with mock.patch.object(packages.shutil, "which", return_value="/bin/sh"):
            wrapped = packages.build_aur_command_with_sudo(
                helper_command, sudo_path="/usr/bin/sudo"
            )
        self.assertEqual(
            wrapped,
            [
                "/bin/sh",
                "-c",
                '/usr/bin/sudo -A -v || exit $?; exec "$@"',
                "peel-aur-helper",
                *helper_command,
            ],
        )
        self.assertEqual(
            packages.format_command_for_progress(wrapped),
            "sudo -v && "
            + packages.format_command_for_progress(helper_command),
        )
        with mock.patch.object(packages.shutil, "which", return_value=None):
            self.assertEqual(
                packages.build_aur_command_with_sudo(
                    helper_command, sudo_path="/usr/bin/sudo"
                )[0],
                "/bin/sh",
            )
            with self.assertRaises(RuntimeError):
                packages.build_aur_command_with_sudo(helper_command)
        with self.assertRaises(ValueError):
            packages.build_aur_command_with_sudo(
                [], sudo_path="/usr/bin/sudo"
            )
        self.assertEqual(
            packages.summarize_command_result(
                1, "", "sudo: no password was provided\n"
            ),
            "Authentication cancelled",
        )
        self.assertEqual(
            packages.summarize_command_result(
                1, "", "Sorry, try again.\n"
            ),
            "Incorrect administrator password",
        )

    def test_auto_update_commands_and_mode_script(self) -> None:
        self.assertEqual(
            packages.build_auto_update_schedule_command(
                True,
                pkexec_path="/usr/bin/pkexec",
                systemctl_path="/usr/bin/systemctl",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/systemctl",
                "enable",
                "--now",
                packages.AUTO_UPDATE_TIMER,
            ],
        )
        self.assertEqual(
            packages.build_auto_update_schedule_command(
                False,
                pkexec_path="/usr/bin/pkexec",
                systemctl_path="/usr/bin/systemctl",
            )[2:4],
            ["disable", "--now"],
        )
        self.assertEqual(
            packages.build_auto_update_run_command(
                pkexec_path="/usr/bin/pkexec",
                systemctl_path="/usr/bin/systemctl",
            ),
            [
                "/usr/bin/pkexec",
                "/usr/bin/systemctl",
                "start",
                packages.AUTO_UPDATE_SERVICE,
            ],
        )
        mode_command = packages.build_auto_update_mode_command(
            "install",
            dropin_path="/etc/systemd/system/test.service.d/test.conf",
            pkexec_path="/usr/bin/pkexec",
            python_path="/usr/bin/python3",
            systemctl_path="/usr/bin/systemctl",
        )
        self.assertEqual(
            mode_command[:5],
            [
                "/usr/bin/pkexec",
                "/usr/bin/python3",
                "-I",
                "-c",
                packages.AUTO_UPDATE_MODE_SCRIPT,
            ],
        )
        self.assertEqual(
            mode_command[5:],
            [
                "/etc/systemd/system/test.service.d/test.conf",
                "install",
                "/usr/bin/systemctl",
            ],
        )
        with self.assertRaises(ValueError):
            packages.build_auto_update_mode_command("off")

        with tempfile.TemporaryDirectory() as tmp:
            dropin = Path(tmp) / "service.d" / "peel.conf"
            install = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.AUTO_UPDATE_MODE_SCRIPT,
                    str(dropin),
                    "install",
                    "/bin/true",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(install.returncode, 0, install.stderr)
            self.assertTrue(dropin.is_file())
            content = dropin.read_text(encoding="utf-8")
            self.assertIn("ExecStart=\n", content)
            self.assertIn("pacman -Syu --noconfirm", content)
            download = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    packages.AUTO_UPDATE_MODE_SCRIPT,
                    str(dropin),
                    "download",
                    "/bin/true",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(download.returncode, 0, download.stderr)
            self.assertFalse(dropin.exists())
            self.assertFalse(dropin.parent.exists())


class PackageSearchAndUpdateTests(unittest.TestCase):
    def test_parse_package_search_output(self) -> None:
        parsed = packages.parse_package_search_output(
            "extra/kitty 0.51.1-1 [installed]\n"
            "    A modern terminal emulator\n"
            "extra/hyperkitty 1.3.12-7\n"
            "    A web interface\n"
            "extra/oldpkg 2.0-1 [installed: 1.0-1]\n"
            "    Old package\n"
            "local/foreign 1.0-1\n"
            "    Foreign package\n"
            "\n"
        )
        self.assertEqual(
            parsed,
            [
                packages.PackageInfo(
                    "kitty", "extra", "0.51.1-1", "0.51.1-1", "A modern terminal emulator"
                ),
                packages.PackageInfo(
                    "hyperkitty", "extra", "1.3.12-7", "", "A web interface"
                ),
                packages.PackageInfo(
                    "oldpkg", "extra", "2.0-1", "1.0-1", "Old package"
                ),
                packages.PackageInfo(
                    "foreign", "local", "1.0-1", "1.0-1", "Foreign package"
                ),
            ],
        )

    def test_parse_package_search_output_handles_groups(self) -> None:
        parsed = packages.parse_package_search_output(
            "extra/ark 26.12.0-1 (kde-applications kde-utilities) [installed]\n"
            "    Archiving Tool\n"
            "extra/a2jmidid 9-6 (pro-audio)\n"
            "    MIDI bridge\n"
            "extra/kitty 0.51.1-1 (terminal) [installed: 0.50.0-1]\n"
            "    Terminal\n"
        )
        self.assertEqual(
            parsed,
            [
                packages.PackageInfo(
                    "ark",
                    "extra",
                    "26.12.0-1",
                    "26.12.0-1",
                    "Archiving Tool",
                ),
                packages.PackageInfo(
                    "a2jmidid", "extra", "9-6", "", "MIDI bridge"
                ),
                packages.PackageInfo(
                    "kitty", "extra", "0.51.1-1", "0.50.0-1", "Terminal"
                ),
            ],
        )

    def test_parse_package_search_output_aur_markers(self) -> None:
        parsed = packages.parse_package_search_output(
            "aur/yay-bin 13.1.1-1 (+372 2.22) [9d12h] (Installed)\n"
            "    Yet another yogurt.\n"
            "aur/spotify 1.2.0-1 (+100 1.00)\n"
            "    Music player\n"
            "aur/oldaur 2.0-1 (Installed: 1.0-1)\n"
            "    Old AUR package\n"
        )
        self.assertEqual(
            parsed,
            [
                packages.PackageInfo(
                    "yay-bin",
                    "aur",
                    "13.1.1-1",
                    "13.1.1-1",
                    "Yet another yogurt.",
                ),
                packages.PackageInfo(
                    "spotify",
                    "aur",
                    "1.2.0-1",
                    "",
                    "Music player",
                ),
                packages.PackageInfo(
                    "oldaur", "aur", "2.0-1", "1.0-1", "Old AUR package"
                ),
            ],
        )

    def test_search_aur_packages_filters_aur_and_handles_fallback(self) -> None:
        output = (
            "aur/yay-bin 13.1.1-1 (+372 2.22) [9d12h] (Installed)\n"
            "    Yet another yogurt.\n"
            "aur/yay 12.0.0-1 (+100 1.00)\n"
            "    AUR helper\n"
            "extra/yay-bin 1.0-1\n"
            "    Repo result\n"
        )
        completed = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Ss", "--aur", "yay"],
            0,
            output,
            "",
        )
        with mock.patch.object(
            packages.subprocess, "run", return_value=completed
        ) as run:
            items = packages.search_aur_packages(
                "yay", helper_path="/usr/bin/yay"
            )
        run.assert_called_once_with(
            ["/usr/bin/yay", "-Ss", "--aur", "yay"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual([item.name for item in items], ["yay-bin", "yay"])
        self.assertTrue(all(item.repo == "aur" for item in items))
        self.assertEqual(items[0].installed, "13.1.1-1")

        fallback_failed = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Ss", "--aur", "yay"],
            2,
            "",
            "error: unknown option --aur\n",
        )
        fallback_ok = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Ss", "yay"],
            0,
            "aur/only-aur 1.0-1\n    AUR only\n",
            "",
        )
        with mock.patch.object(
            packages.subprocess,
            "run",
            side_effect=[fallback_failed, fallback_ok],
        ) as run:
            items = packages.search_aur_packages(
                "yay", helper_path="/usr/bin/yay"
            )
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [
                ["/usr/bin/yay", "-Ss", "--aur", "yay"],
                ["/usr/bin/yay", "-Ss", "yay"],
            ],
        )
        self.assertEqual([item.name for item in items], ["only-aur"])
        self.assertEqual(
            packages.search_aur_packages("", helper_path="/usr/bin/yay"), []
        )
        with self.assertRaises(ValueError):
            packages.search_aur_packages(
                "-bad", helper_path="/usr/bin/yay"
            )
        with mock.patch.object(
            packages, "find_aur_helper_path", return_value=None
        ):
            with self.assertRaises(RuntimeError):
                packages.search_aur_packages("yay")

        empty = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Ss", "--aur", "missing"], 1, "", ""
        )
        with mock.patch.object(packages.subprocess, "run", return_value=empty):
            self.assertEqual(
                packages.search_aur_packages(
                    "missing", helper_path="/usr/bin/yay"
                ),
                [],
            )
        failed = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Ss", "--aur", "missing"],
            2,
            "",
            "network error\n",
        )
        with mock.patch.object(packages.subprocess, "run", return_value=failed):
            with self.assertRaises(RuntimeError):
                packages.search_aur_packages(
                    "missing", helper_path="/usr/bin/yay"
                )

    def test_list_all_packages_merges_repo_and_foreign(self) -> None:
        repo = subprocess.CompletedProcess(
            ["pacman", "-Ss", ""],
            0,
            "extra/ark 26.12.0-1 (kde) [installed]\n"
            "    Archiving Tool\n"
            "extra/a2jmidid 9-6 (pro-audio)\n"
            "    MIDI bridge\n"
            "extra/kitty 0.51.1-1 [installed: 0.50.0-1]\n"
            "    Terminal\n",
            "",
        )
        foreign = subprocess.CompletedProcess(
            ["pacman", "-Qm"],
            0,
            "yay 12.0.0-1\nparu-git 1.0-1\nmalformed\n",
            "",
        )
        with mock.patch.object(
            packages.subprocess, "run", side_effect=[repo, foreign]
        ) as run:
            items = packages.list_all_packages("/usr/bin/pacman")
        self.assertEqual(
            run.call_args_list[0].args[0], ["/usr/bin/pacman", "-Ss", ""]
        )
        self.assertEqual(
            run.call_args_list[1].args[0], ["/usr/bin/pacman", "-Qm"]
        )
        self.assertEqual(
            [item.name for item in items],
            ["a2jmidid", "ark", "kitty", "paru-git", "yay"],
        )
        by_name = {item.name: item for item in items}
        self.assertEqual(by_name["ark"].installed, "26.12.0-1")
        self.assertEqual(by_name["a2jmidid"].installed, "")
        self.assertEqual(by_name["kitty"].installed, "0.50.0-1")
        self.assertEqual(by_name["yay"].repo, "local")
        self.assertEqual(by_name["yay"].installed, "12.0.0-1")

    def test_list_all_packages_handles_errors(self) -> None:
        with mock.patch.object(packages.shutil, "which", return_value=None):
            with self.assertRaises(RuntimeError):
                packages.list_all_packages()
        failed = subprocess.CompletedProcess(
            ["pacman", "-Ss", ""], 2, "", "database error"
        )
        with mock.patch.object(packages.subprocess, "run", return_value=failed):
            with self.assertRaises(RuntimeError):
                packages.list_all_packages("/usr/bin/pacman")
        empty_repo = subprocess.CompletedProcess(
            ["pacman", "-Ss", ""], 1, "", ""
        )
        failed_local = subprocess.CompletedProcess(
            ["pacman", "-Qm"], 2, "", "ignored"
        )
        with mock.patch.object(
            packages.subprocess, "run", side_effect=[empty_repo, failed_local]
        ):
            self.assertEqual(
                packages.list_all_packages("/usr/bin/pacman"), []
            )

    def test_search_packages_merges_repo_and_local_results(self) -> None:
        repo = subprocess.CompletedProcess(
            ["pacman", "-Ss", "kitty"],
            0,
            "extra/kitty 0.51.1-1\n    Terminal\n",
            "",
        )
        local = subprocess.CompletedProcess(
            ["pacman", "-Qs", "kitty"],
            0,
            "local/kitty 0.50.0-1\n    Installed terminal\n"
            "local/kitty-aur 1.0-1\n    Foreign kitty\n",
            "",
        )
        with mock.patch.object(
            packages.subprocess, "run", side_effect=[repo, local]
        ) as run:
            results = packages.search_packages(
                "kitty", pacman_path="/usr/bin/pacman", limit=10
            )
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0], ["/usr/bin/pacman", "-Ss", "kitty"])
        self.assertEqual(run.call_args_list[1].args[0], ["/usr/bin/pacman", "-Qs", "kitty"])
        self.assertEqual(
            results,
            [
                packages.PackageInfo("kitty", "extra", "0.51.1-1", "0.50.0-1", "Terminal"),
                packages.PackageInfo("kitty-aur", "local", "1.0-1", "1.0-1", "Foreign kitty"),
            ],
        )

    def test_search_packages_handles_errors_and_empty_queries(self) -> None:
        self.assertEqual(
            packages.search_packages("   ", pacman_path="/usr/bin/pacman"), []
        )
        with self.assertRaises(ValueError):
            packages.search_packages("-S", pacman_path="/usr/bin/pacman")
        failed = subprocess.CompletedProcess(
            ["pacman", "-Ss", "bad"], 2, "", "error: invalid regular expression"
        )
        with mock.patch.object(packages.subprocess, "run", return_value=failed):
            with self.assertRaises(RuntimeError):
                packages.search_packages("bad", pacman_path="/usr/bin/pacman")
        no_repo = subprocess.CompletedProcess(["pacman", "-Ss", "x"], 1, "", "")
        no_local = subprocess.CompletedProcess(["pacman", "-Qs", "x"], 1, "", "")
        with mock.patch.object(
            packages.subprocess, "run", side_effect=[no_repo, no_local]
        ):
            self.assertEqual(
                packages.search_packages("x", pacman_path="/usr/bin/pacman"), []
            )

    def test_list_updates_and_parsing(self) -> None:
        sample = (
            "amd-ucode 20261224-1 -> 20261224-2\n"
            "github-cli 2.0.0-1 -> 2.1.0-1\n"
            "vscodium-bin 1.0-1 -> 1.0-2 [23h37m]\n"
        )
        self.assertEqual(
            packages.parse_update_lines(sample),
            (
                packages.UpdateInfo("amd-ucode", "20261224-1", "20261224-2"),
                packages.UpdateInfo("github-cli", "2.0.0-1", "2.1.0-1"),
                packages.UpdateInfo("vscodium-bin", "1.0-1", "1.0-2"),
            ),
        )
        completed = subprocess.CompletedProcess(["pacman", "-Qu"], 0, sample, "")
        with mock.patch.object(packages.subprocess, "run", return_value=completed) as run:
            updates = packages.list_updates("/usr/bin/pacman")
        self.assertEqual(len(updates), 3)
        self.assertEqual(run.call_args.args[0], ["/usr/bin/pacman", "-Qu"])
        empty = subprocess.CompletedProcess(["pacman", "-Qu"], 1, "", "")
        with mock.patch.object(packages.subprocess, "run", return_value=empty):
            self.assertEqual(packages.list_updates("/usr/bin/pacman"), ())
        failed = subprocess.CompletedProcess(["pacman", "-Qu"], 2, "", "database error")
        with mock.patch.object(packages.subprocess, "run", return_value=failed):
            with self.assertRaises(RuntimeError):
                packages.list_updates("/usr/bin/pacman")

    def test_list_aur_updates_and_error_handling(self) -> None:
        sample = (
            "vscodium-bin 1.0-1 -> 1.0-2 [23h37m]\n"
            "flipflip-bin 2.0-1 -> 3.0-1 [1d2h]\n"
        )
        completed = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Qua"], 0, sample, ""
        )
        with mock.patch.object(
            packages.subprocess, "run", return_value=completed
        ) as run:
            updates = packages.list_aur_updates("/usr/bin/yay")
        self.assertEqual(
            updates,
            (
                packages.UpdateInfo("flipflip-bin", "2.0-1", "3.0-1"),
                packages.UpdateInfo("vscodium-bin", "1.0-1", "1.0-2"),
            ),
        )
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["/usr/bin/yay", "-Qua"])
        empty = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Qua"], 1, "", ""
        )
        with mock.patch.object(packages.subprocess, "run", return_value=empty):
            self.assertEqual(packages.list_aur_updates("/usr/bin/yay"), ())
        failed = subprocess.CompletedProcess(
            ["/usr/bin/yay", "-Qua"], 2, "", "AUR unreachable"
        )
        with mock.patch.object(packages.subprocess, "run", return_value=failed):
            with self.assertRaises(RuntimeError):
                packages.list_aur_updates("/usr/bin/yay")

    def test_format_systemd_time(self) -> None:
        self.assertEqual(
            packages.format_systemd_time("Wed 2026-12-30 05:31:31 EET"),
            "2026-12-30 05:31 EET",
        )
        self.assertEqual(
            packages.format_systemd_time("3d 10min 18.547831s"),
            "in 3d 10min",
        )
        self.assertEqual(packages.format_systemd_time("18.5s"), "in 18s")
        self.assertEqual(packages.format_systemd_time(""), "")
        self.assertEqual(packages.format_systemd_time("n/a"), "")
        self.assertEqual(packages.format_systemd_time("custom"), "custom")

    def test_collect_auto_update_status_download_and_install_modes(self) -> None:
        timer = {
            "LoadState": "loaded",
            "ActiveState": "active",
            "UnitFileState": "enabled",
            "NextElapseUSecMonotonic": "3d 10min 18.5s",
            "LastTriggerUSec": "Wed 2026-12-30 05:31:31 EET",
        }
        service = {
            "LoadState": "loaded",
            "ActiveState": "inactive",
            "UnitFileState": "static",
            "ExecStart": "{ path=/usr/bin/pacman ; argv[]=/usr/bin/pacman -Syuw --noconfirm }",
            "Result": "success",
            "ExecMainStatus": "0",
        }
        with tempfile.TemporaryDirectory() as tmp:
            dropin = Path(tmp) / "peel.conf"
            with mock.patch.object(
                packages, "_systemctl_show", side_effect=[timer, service]
            ):
                status = packages.collect_auto_update_status(
                    "/usr/bin/systemctl", dropin_path=dropin
                )
            self.assertTrue(status.available)
            self.assertTrue(status.timer_active)
            self.assertTrue(status.timer_enabled)
            self.assertEqual(status.mode, "download")
            self.assertEqual(status.last_run, "2026-12-30 05:31 EET")
            self.assertEqual(status.next_run, "in 3d 10min")
            self.assertEqual(status.detail, "")

            dropin.write_text(
                "[Service]\nExecStart=\nExecStart=/usr/bin/pacman -Syu --noconfirm\n",
                encoding="utf-8",
            )
            with mock.patch.object(
                packages, "_systemctl_show", side_effect=[timer, service]
            ):
                status = packages.collect_auto_update_status(
                    "/usr/bin/systemctl", dropin_path=dropin
                )
            self.assertEqual(status.mode, "install")

    def test_collect_auto_update_status_missing_and_failed_run(self) -> None:
        missing = {"LoadState": "not-found"}
        with mock.patch.object(
            packages, "_systemctl_show", return_value=missing
        ):
            status = packages.collect_auto_update_status("/usr/bin/systemctl")
        self.assertFalse(status.available)
        self.assertIn("was not found", status.error)

        status = packages.collect_auto_update_status("")
        self.assertFalse(status.available)
        self.assertIn("systemctl", status.error)

        timer = {
            "LoadState": "loaded",
            "ActiveState": "inactive",
            "UnitFileState": "disabled",
        }
        service = {
            "LoadState": "loaded",
            "ActiveState": "failed",
            "UnitFileState": "static",
            "ExecStart": "custom-command",
            "Result": "exit-code",
            "ExecMainStatus": "1",
        }
        with mock.patch.object(
            packages, "_systemctl_show", side_effect=[timer, service]
        ):
            status = packages.collect_auto_update_status("/usr/bin/systemctl")
        self.assertEqual(status.mode, "custom")
        self.assertEqual(status.detail, "last run: exit-code")


class UpdateReminderTests(unittest.TestCase):
    def test_prefs_defaults_write_and_unit_generation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = packages.reminder_config_path(home)
            self.assertEqual(
                packages.read_package_prefs(config),
                {
                    "update_reminder": False,
                    "reminder_interval_hours": 24,
                },
            )
            config.parent.mkdir(parents=True)
            config.write_text(
                '{"update_reminder": true, "reminder_interval_hours": 99, "extra": 1}',
                encoding="utf-8",
            )
            self.assertEqual(
                packages.read_package_prefs(config)["reminder_interval_hours"],
                24,
            )
            packages.write_package_prefs(config, enabled=True, interval_hours=12)
            loaded = packages.read_package_prefs(config)
            self.assertTrue(loaded["update_reminder"])
            self.assertEqual(loaded["reminder_interval_hours"], 12)
            import json

            raw = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(raw["extra"], 1)

            service, timer = packages.write_reminder_units(home, 12)
            self.assertTrue(service.is_file())
            self.assertTrue(timer.is_file())
            self.assertIn("peel.update_reminder", service.read_text(encoding="utf-8"))
            self.assertIn("OnUnitActiveSec=12h", timer.read_text(encoding="utf-8"))
            self.assertIn("WantedBy=timers.target", timer.read_text(encoding="utf-8"))
            packages.remove_reminder_units(home)
            self.assertFalse(service.exists())
            self.assertFalse(timer.exists())
            with self.assertRaises(ValueError):
                packages.write_package_prefs(config, enabled=True, interval_hours=5)
            with self.assertRaises(ValueError):
                packages.write_reminder_units(home, 5)

    def test_collect_reminder_status_reads_prefs_and_user_timer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            packages.write_package_prefs(
                packages.reminder_config_path(home),
                enabled=True,
                interval_hours=6,
            )
            props = {
                "LoadState": "loaded",
                "ActiveState": "active",
                "UnitFileState": "enabled",
                "NextElapseUSecMonotonic": "2h 30min",
                "LastTriggerUSec": "Wed 2026-12-30 05:31:31 EET",
            }
            with mock.patch.object(
                packages, "_systemctl_show", return_value=props
            ) as show:
                status = packages.collect_reminder_status(
                    home, "/usr/bin/systemctl"
                )
            show.assert_called_once_with(
                "/usr/bin/systemctl", packages.REMINDER_TIMER, user=True
            )
            self.assertTrue(status.enabled)
            self.assertEqual(status.interval_hours, 6)
            self.assertTrue(status.timer_active)
            self.assertTrue(status.timer_enabled)
            self.assertEqual(status.next_run, "in 2h 30min")
            self.assertEqual(status.last_run, "2026-12-30 05:31 EET")

    def test_configure_reminder_enable_disable_and_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            ok = packages.ActionResult(True, 0, "ok")
            with mock.patch.object(
                packages, "run_command", return_value=ok
            ) as run:
                result = packages.configure_reminder(
                    home,
                    enabled=True,
                    interval_hours=12,
                    systemctl_path="/usr/bin/systemctl",
                )
            self.assertTrue(result.ok)
            self.assertEqual(run.call_count, 3)
            self.assertEqual(
                run.call_args_list[0].args[0],
                ["/usr/bin/systemctl", "--user", "daemon-reload"],
            )
            self.assertEqual(
                run.call_args_list[1].args[0],
                [
                    "/usr/bin/systemctl",
                    "--user",
                    "enable",
                    "--now",
                    packages.REMINDER_TIMER,
                ],
            )
            self.assertEqual(
                run.call_args_list[2].args[0],
                [
                    "/usr/bin/systemctl",
                    "--user",
                    "restart",
                    packages.REMINDER_TIMER,
                ],
            )
            prefs = packages.read_package_prefs(
                packages.reminder_config_path(home)
            )
            self.assertTrue(prefs["update_reminder"])
            self.assertEqual(prefs["reminder_interval_hours"], 12)
            service_path, timer_path = packages.reminder_unit_paths(home)
            self.assertTrue(service_path.is_file())
            self.assertTrue(timer_path.is_file())

            with mock.patch.object(
                packages, "run_command", return_value=ok
            ) as run:
                result = packages.configure_reminder(
                    home,
                    enabled=False,
                    interval_hours=12,
                    systemctl_path="/usr/bin/systemctl",
                )
            self.assertTrue(result.ok)
            self.assertEqual(
                run.call_args_list[0].args[0],
                [
                    "/usr/bin/systemctl",
                    "--user",
                    "disable",
                    "--now",
                    packages.REMINDER_TIMER,
                ],
            )
            self.assertFalse(service_path.exists())
            self.assertFalse(timer_path.exists())
            prefs = packages.read_package_prefs(
                packages.reminder_config_path(home)
            )
            self.assertFalse(prefs["update_reminder"])
            self.assertEqual(prefs["reminder_interval_hours"], 12)

            failed = packages.ActionResult(False, 1, "systemd failed")
            with mock.patch.object(
                packages, "run_command",
                side_effect=[ok, failed, ok],
            ):
                result = packages.configure_reminder(
                    home,
                    enabled=True,
                    interval_hours=24,
                    systemctl_path="/usr/bin/systemctl",
                )
            self.assertFalse(result.ok)
            self.assertEqual(result.message, "systemd failed")
            self.assertFalse(service_path.exists())
            self.assertFalse(timer_path.exists())
            self.assertFalse(
                packages.read_package_prefs(
                    packages.reminder_config_path(home)
                )["update_reminder"]
            )
            self.assertFalse(
                packages.configure_reminder(
                    home,
                    enabled=True,
                    interval_hours=7,
                    systemctl_path="/usr/bin/systemctl",
                ).ok
            )
            self.assertFalse(
                packages.configure_reminder(
                    home,
                    enabled=True,
                    interval_hours=24,
                    systemctl_path="",
                ).ok
            )

    def test_format_update_reminder(self) -> None:
        self.assertEqual(packages.format_update_reminder(()), ("", ""))
        self.assertEqual(
            packages.format_update_reminder((), test=True),
            ("No package updates pending", "Your system is up to date."),
        )
        updates = [
            packages.UpdateInfo("foo", "1.0-1", "1.0-2"),
        ]
        title, body = packages.format_update_reminder(updates)
        self.assertEqual(title, "1 package update available")
        self.assertIn("foo 1.0-1 → 1.0-2", body)
        self.assertIn("Open Peel Settings", body)
        many = [
            packages.UpdateInfo(f"pkg{i}", "1", "2") for i in range(7)
        ]
        title, body = packages.format_update_reminder(many)
        self.assertEqual(title, "7 package updates available")
        self.assertIn("and 2 more", body)

    def test_update_reminder_script_modes(self) -> None:
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO

        prefs = {"update_reminder": False, "reminder_interval_hours": 24}
        with (
            mock.patch.object(
                packages, "read_package_prefs", return_value=prefs
            ),
            mock.patch.object(update_reminder.shutil, "which") as which,
        ):
            self.assertEqual(update_reminder.main([]), 0)
            which.assert_not_called()

        updates = (
            packages.UpdateInfo("foo", "1.0-1", "1.0-2"),
        )
        with (
            mock.patch.object(
                packages, "read_package_prefs", return_value=prefs
            ),
            mock.patch.object(
                update_reminder.shutil, "which",
                side_effect=lambda name: "/usr/bin/pacman" if name == "pacman" else None,
            ),
            mock.patch.object(packages, "list_updates", return_value=updates),
            redirect_stdout(StringIO()) as out,
        ):
            self.assertEqual(
                update_reminder.main(["--force", "--dry-run"]), 0
            )
        self.assertIn("1 package update available", out.getvalue())
        self.assertIn("foo 1.0-1 → 1.0-2", out.getvalue())

        enabled = {"update_reminder": True, "reminder_interval_hours": 24}
        sent = subprocess.CompletedProcess(["notify-send"], 0, "", "")
        with (
            mock.patch.object(
                packages, "read_package_prefs", return_value=enabled
            ),
            mock.patch.object(
                update_reminder.shutil, "which",
                side_effect=lambda name: {
                    "pacman": "/usr/bin/pacman",
                    "notify-send": "/usr/bin/notify-send",
                }.get(name),
            ),
            mock.patch.object(packages, "list_updates", return_value=updates),
            mock.patch.object(
                update_reminder.subprocess, "run", return_value=sent
            ) as run,
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(update_reminder.main([]), 0)
        command = run.call_args.args[0]
        self.assertEqual(command[0], "/usr/bin/notify-send")
        self.assertIn("1 package update available", command)

        with (
            mock.patch.object(
                packages, "read_package_prefs", return_value=enabled
            ),
            mock.patch.object(
                update_reminder.shutil, "which",
                return_value="/usr/bin/pacman",
            ),
            mock.patch.object(
                packages, "list_updates", side_effect=RuntimeError("db locked")
            ),
            redirect_stderr(StringIO()) as err,
        ):
            self.assertEqual(update_reminder.main([]), 1)
        self.assertIn("db locked", err.getvalue())


if __name__ == "__main__":
    unittest.main()

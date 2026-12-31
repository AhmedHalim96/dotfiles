"""Tests for the native launcher backend switch, index and ranking."""

from __future__ import annotations

import io
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from peel import cli
from peel.modules import launch_mod
from peelgen.generators.launcher import launcher_config, launcher_style
from peelgen.schema import DEFAULTS, TargetDirs, sanitize
from peellauncher import apps, dmenu, frecency, icons, layout
from peellauncher import options as launcher_options
from tests.support import minimal_settings


def _write_desktop(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class LauncherSettingsTests(unittest.TestCase):
    def test_sanitize_launcher_defaults_and_values(self) -> None:
        defaults = sanitize(json.loads(json.dumps(DEFAULTS)))
        self.assertEqual(defaults["launcher"]["backend"], "fuzzel")
        self.assertEqual(defaults["launcher"]["width"], 560)
        self.assertEqual(defaults["launcher"]["lines"], 12)
        self.assertEqual(defaults["launcher"]["dmenu_lines"], 12)
        self.assertEqual(defaults["launcher"]["icon_size"], 30)
        self.assertEqual(defaults["launcher"]["icon_position"], "left")
        self.assertEqual(defaults["launcher"]["anchor"], "top")
        self.assertEqual(defaults["launcher"]["x_margin"], 16)
        self.assertEqual(defaults["launcher"]["y_margin"], 180)
        self.assertEqual(defaults["launcher"]["opacity"], 0.96)
        self.assertEqual(defaults["launcher"]["monitor_positions"], {})
        raw = json.loads(json.dumps(DEFAULTS))
        raw["launcher"] = {
            "backend": "peel",
            "width": 900,
            "lines": 20,
            "dmenu_lines": 14,
            "font": "JetBrainsMono Nerd Font:size=12",
            "icon_theme": "Papirus-Dark",
            "icon_size": 44,
            "icon_position": "right",
            "border_width": 4,
            "border_radius": 22,
            "opacity": 0.72,
            "anchor": "bottom-right",
            "x_margin": 40,
            "y_margin": 96,
            "monitor_positions": {
                "eDP-1": {
                    "anchor": "top-left",
                    "x_margin": 12,
                    "y_margin": 64,
                },
                "HDMI-A-1": {"anchor": "invalid", "y_margin": "bad"},
                "": {"anchor": "top"},
                "bad": "value",
            },
        }
        clean = sanitize(raw)
        self.assertEqual(clean["launcher"]["backend"], "peel")
        self.assertEqual(clean["launcher"]["width"], 900)
        self.assertEqual(clean["launcher"]["lines"], 20)
        self.assertEqual(clean["launcher"]["dmenu_lines"], 14)
        self.assertEqual(clean["launcher"]["icon_size"], 44)
        self.assertEqual(clean["launcher"]["icon_position"], "right")
        self.assertEqual(clean["launcher"]["opacity"], 0.72)
        self.assertEqual(clean["launcher"]["anchor"], "bottom-right")
        self.assertEqual(clean["launcher"]["x_margin"], 40)
        self.assertEqual(clean["launcher"]["y_margin"], 96)
        self.assertEqual(
            clean["launcher"]["monitor_positions"]["eDP-1"],
            {"anchor": "top-left", "x_margin": 12, "y_margin": 64},
        )
        self.assertEqual(
            clean["launcher"]["monitor_positions"]["HDMI-A-1"],
            {"anchor": "bottom-right", "x_margin": 40, "y_margin": 96},
        )
        self.assertEqual(
            set(clean["launcher"]["monitor_positions"]),
            {"eDP-1", "HDMI-A-1"},
        )
        raw["launcher"] = {
            "backend": "unknown",
            "width": 5,
            "lines": 999,
            "dmenu_lines": 999,
            "icon_size": 999,
            "icon_position": "sideways",
            "opacity": 0.01,
            "anchor": "bogus",
            "x_margin": -4,
            "y_margin": 99999,
        }
        clean = sanitize(raw)
        self.assertEqual(clean["launcher"]["backend"], "fuzzel")
        self.assertEqual(clean["launcher"]["width"], 300)
        self.assertEqual(clean["launcher"]["lines"], 50)
        self.assertEqual(clean["launcher"]["dmenu_lines"], 50)
        self.assertEqual(clean["launcher"]["icon_size"], 64)
        self.assertEqual(clean["launcher"]["icon_position"], "left")
        self.assertEqual(clean["launcher"]["opacity"], 0.1)
        self.assertEqual(clean["launcher"]["anchor"], "top")
        self.assertEqual(clean["launcher"]["x_margin"], 0)
        self.assertEqual(clean["launcher"]["y_margin"], 4000)

    def test_generated_launcher_config_and_style(self) -> None:
        settings = sanitize(json.loads(json.dumps(DEFAULTS)))
        settings["launcher"].update(
            {
                "backend": "peel",
                "width": 640,
                "lines": 8,
                "dmenu_lines": 11,
                "font": "JetBrainsMono Nerd Font:size=12",
                "icon_size": 42,
                "icon_position": "hidden",
                "border_width": 3,
                "border_radius": 20,
                "opacity": 0.65,
                "anchor": "top-right",
                "x_margin": 32,
                "y_margin": 120,
                "monitor_positions": {
                    "DP-1": {"anchor": "bottom", "x_margin": 8, "y_margin": 48}
                },
            }
        )
        config = json.loads(launcher_config(settings))
        self.assertEqual(config["backend"], "peel")
        self.assertEqual(config["width"], 640)
        self.assertEqual(config["lines"], 8)
        self.assertEqual(config["dmenu_lines"], 11)
        self.assertEqual(config["icon_size"], 42)
        self.assertEqual(config["icon_position"], "hidden")
        self.assertEqual(config["opacity"], 0.65)
        self.assertEqual(config["anchor"], "top-right")
        self.assertEqual(config["x_margin"], 32)
        self.assertEqual(config["y_margin"], 120)
        self.assertEqual(
            config["monitor_positions"]["DP-1"]["anchor"], "bottom"
        )
        style = launcher_style(settings)
        self.assertIn("window.peel-launcher-window", style)
        self.assertIn(".peel-launcher-panel", style)
        self.assertIn("border: 3px solid", style)
        self.assertIn("border-radius: 20px", style)
        self.assertIn('font-family: "JetBrainsMono Nerd Font", monospace;', style)
        self.assertIn("font-size: 12pt;", style)
        self.assertIn("-gtk-icon-size: 42px;", style)
        from peelgen.common import rgb_components

        rgb = rgb_components(settings["colors"]["background"])
        self.assertIn(
            f"background-color: rgba({rgb}, 0.65);",
            style,
        )
        default_style = launcher_style(
            sanitize(json.loads(json.dumps(DEFAULTS)))
        )
        self.assertIn(
            f"background-color: rgba({rgb}, 0.96);",
            default_style,
        )
        self.assertIn("row.peel-launcher-row:selected", style)

    def test_generated_paths_include_launcher_files(self) -> None:
        from peelgen import outputs

        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        dirs = TargetDirs(launcher=root / "peel-launcher")
        paths = outputs.generated_paths(dirs)
        self.assertEqual(
            paths["launcher_config"], root / "peel-launcher/config.json"
        )
        self.assertEqual(
            paths["launcher_style"], root / "peel-launcher/style.css"
        )
        expected = outputs.build_outputs(minimal_settings(), dirs, revision=1)
        self.assertIn("launcher_config", expected)
        self.assertIn("launcher_style", expected)


class LauncherServiceUnitTests(unittest.TestCase):
    def test_launcher_service_unit_and_paths(self) -> None:
        from peelgen import health, outputs
        from peelgen.generators.launcher import (
            SERVICE_NAME,
            launcher_service,
        )

        self.assertEqual(SERVICE_NAME, "peel-launcher.service")
        unit = launcher_service()
        self.assertIn(
            "ExecStart=/usr/bin/python3 -u "
            "%h/.config/peel-settings/peel_launcher_service.py",
            unit,
        )
        self.assertIn("WantedBy=graphical-session.target", unit)
        root = Path(tempfile.mkdtemp())
        self.addCleanup(
            lambda: __import__("shutil").rmtree(root, ignore_errors=True)
        )
        dirs = TargetDirs(systemd_user=root / "systemd")
        paths = outputs.generated_paths(dirs)
        self.assertEqual(
            paths["launcher_service"], dirs.systemd_user / SERVICE_NAME
        )
        expected = outputs.build_outputs(
            minimal_settings(), dirs, revision=1
        )
        self.assertEqual(expected["launcher_service"], unit)
        settings = minimal_settings()
        settings["launcher"]["backend"] = "peel"
        names = [
            item.name for item in health._expected_units(settings, dirs)
        ]
        self.assertIn("peel-launcher.service", names)
        settings["launcher"]["backend"] = "fuzzel"
        names = [
            item.name for item in health._expected_units(settings, dirs)
        ]
        self.assertNotIn("peel-launcher.service", names)

        from peel.bootstrap.stages import system as system_stage

        units_dir = root / "home/.config/systemd/user"
        units_dir.mkdir(parents=True)
        (units_dir / SERVICE_NAME).write_text("[Unit]\n", encoding="utf-8")
        settings["launcher"]["backend"] = "peel"
        ctx = SimpleNamespace(
            home=root / "home",
            options=SimpleNamespace(dry_run=False),
            load_settings=lambda: settings,
        )
        self.assertIn(SERVICE_NAME, system_stage.desired_units(ctx))
        settings["launcher"]["backend"] = "fuzzel"
        self.assertNotIn(SERVICE_NAME, system_stage.desired_units(ctx))


class LauncherBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_backend_reads_live_settings_and_defaults_safely(self) -> None:
        settings = self.root / "settings.json"
        self.assertEqual(launch_mod.current_backend(settings), "fuzzel")
        settings.write_text(
            json.dumps({"launcher": {"backend": "peel"}}), encoding="utf-8"
        )
        self.assertEqual(launch_mod.current_backend(settings), "peel")
        settings.write_text(
            json.dumps({"launcher": {"backend": "bogus"}}), encoding="utf-8"
        )
        self.assertEqual(launch_mod.current_backend(settings), "fuzzel")

    def test_build_command_switches_between_fuzzel_and_native(self) -> None:
        settings = self.root / "settings.json"
        settings.write_text(
            json.dumps({"launcher": {"backend": "peel"}}), encoding="utf-8"
        )
        script = self.root / "peel_launcher.py"
        with mock.patch.dict(
            os.environ,
            {
                "PEEL_UI_PYTHON": "/usr/bin/python3",
                "PEEL_LAUNCHER_SCRIPT": str(script),
            },
        ):
            self.assertEqual(
                launch_mod.build_command(["--dmenu"], settings_file=settings),
                ["/usr/bin/python3", str(script), "--dmenu"],
            )
        settings.write_text(
            json.dumps({"launcher": {"backend": "fuzzel"}}), encoding="utf-8"
        )
        self.assertEqual(
            launch_mod.build_command(["--dmenu", "--prompt", "Pick"], settings_file=settings),
            ["fuzzel", "--dmenu", "--prompt", "Pick"],
        )

    def test_run_launch_execs_and_reports_missing_binary(self) -> None:
        settings = self.root / "settings.json"
        settings.write_text(
            json.dumps({"launcher": {"backend": "fuzzel"}}), encoding="utf-8"
        )
        calls = []
        def fail_exec(*args):
            calls.append(args)
            raise FileNotFoundError

        with mock.patch.object(
            launch_mod.os, "execvpe", side_effect=fail_exec
        ):
            code = launch_mod.run_launch(["--prompt", "x"], settings_file=settings)
        self.assertEqual(code, 127)
        self.assertEqual(calls[0][0], "fuzzel")
        self.assertEqual(calls[0][1], ["fuzzel", "--prompt", "x"])

    def test_run_launch_preloads_layer_shell_for_native_backend(self) -> None:
        settings = self.root / "settings.json"
        settings.write_text(
            json.dumps({"launcher": {"backend": "peel"}}), encoding="utf-8"
        )
        script = self.root / "peel_launcher.py"
        library = self.root / "libgtk4-layer-shell.so"
        library.write_bytes(b"lib")
        calls = []

        def fail_exec(*args):
            calls.append(args)
            raise FileNotFoundError

        with mock.patch.dict(
            os.environ,
            {
                "PEEL_UI_PYTHON": "/usr/bin/python3",
                "PEEL_LAUNCHER_SCRIPT": str(script),
                "PEEL_LAUNCHER_DISABLE_SERVICE": "1",
                "LD_PRELOAD": "/opt/lib/libsomething.so",
            },
        ), mock.patch.object(
            launch_mod, "LAYER_SHELL_LIBRARIES", (library,)
        ), mock.patch.object(
            launch_mod.os, "execvpe", side_effect=fail_exec
        ):
            code = launch_mod.run_launch(["--dmenu"], settings_file=settings)
        self.assertEqual(code, 127)
        self.assertEqual(calls[0][0], "/usr/bin/python3")
        self.assertEqual(
            calls[0][1], ["/usr/bin/python3", str(script), "--dmenu"]
        )
        self.assertEqual(
            calls[0][2]["LD_PRELOAD"],
            f"/opt/lib/libsomething.so:{library}",
        )

    def test_run_launch_uses_service_result_without_exec(self) -> None:
        from peellauncher.client import ServiceResult

        settings = self.root / "settings.json"
        settings.write_text(
            json.dumps({"launcher": {"backend": "peel"}}), encoding="utf-8"
        )
        outcome = ServiceResult(
            handled=True, code=7, stdout="picked\n", stderr="warn\n"
        )
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(
            launch_mod, "service_enabled", return_value=True
        ), mock.patch.object(
            launch_mod, "_try_service", return_value=outcome
        ) as try_service, mock.patch.object(
            launch_mod.os, "execvpe", side_effect=AssertionError("exec")
        ), mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            code = launch_mod.run_launch(
                ["--dmenu", "--index"], settings_file=settings
            )
        self.assertEqual(code, 7)
        self.assertEqual(out.getvalue(), "picked\n")
        self.assertEqual(err.getvalue(), "warn\n")
        try_service.assert_called_once_with(["--dmenu", "--index"])

    def test_run_launch_replays_stdin_after_service_fallback(self) -> None:
        from peellauncher.client import ServiceResult

        settings = self.root / "settings.json"
        settings.write_text(
            json.dumps({"launcher": {"backend": "peel"}}), encoding="utf-8"
        )
        outcome = ServiceResult(
            handled=False,
            stdin_consumed=True,
            stdin_data=b"alpha\nbravo\n",
        )
        completed = SimpleNamespace(returncode=7)
        with mock.patch.dict(
            os.environ, {"PEEL_LAUNCHER_NO_PRELOAD": "1"}
        ), mock.patch.object(
            launch_mod, "service_enabled", return_value=True
        ), mock.patch.object(
            launch_mod, "_try_service", return_value=outcome
        ), mock.patch.object(
            launch_mod.os, "execvpe", side_effect=AssertionError("exec")
        ), mock.patch(
            "subprocess.run", return_value=completed
        ) as run:
            code = launch_mod.run_launch(["--dmenu"], settings_file=settings)
        self.assertEqual(code, 7)
        self.assertEqual(run.call_args.kwargs["input"], b"alpha\nbravo\n")
        self.assertIn("--dmenu", run.call_args.args[0])

    def test_run_launch_falls_back_when_service_unavailable(self) -> None:
        from peellauncher.client import ServiceResult

        settings = self.root / "settings.json"
        settings.write_text(
            json.dumps({"launcher": {"backend": "peel"}}), encoding="utf-8"
        )
        script = self.root / "peel_launcher.py"
        calls = []

        def fail_exec(*args):
            calls.append(args)
            raise FileNotFoundError

        with mock.patch.dict(
            os.environ,
            {
                "PEEL_LAUNCHER_NO_PRELOAD": "1",
                "PEEL_UI_PYTHON": "/usr/bin/python3",
                "PEEL_LAUNCHER_SCRIPT": str(script),
            },
        ), mock.patch.object(
            launch_mod, "service_enabled", return_value=True
        ), mock.patch.object(
            launch_mod, "_try_service", return_value=ServiceResult()
        ), mock.patch.object(
            launch_mod.os, "execvpe", side_effect=fail_exec
        ):
            code = launch_mod.run_launch(["--prompt", "x"], settings_file=settings)
        self.assertEqual(code, 127)
        self.assertEqual(calls[0][0], "/usr/bin/python3")

    def test_run_launch_skips_service_for_backend_and_env_overrides(self) -> None:
        settings = self.root / "settings.json"
        script = self.root / "peel_launcher.py"
        settings.write_text(
            json.dumps({"launcher": {"backend": "fuzzel"}}), encoding="utf-8"
        )
        with mock.patch.object(
            launch_mod, "_try_service", side_effect=AssertionError("service")
        ), mock.patch.object(
            launch_mod.os, "execvpe", side_effect=FileNotFoundError
        ):
            self.assertEqual(
                launch_mod.run_launch([], settings_file=settings), 127
            )
        settings.write_text(
            json.dumps({"launcher": {"backend": "peel"}}), encoding="utf-8"
        )
        for key in (
            "PEEL_LAUNCHER_CONFIG",
            "PEEL_LAUNCHER_STYLE",
            "PEEL_LAUNCHER_HISTORY",
            "PEEL_LAUNCHER_DISABLE_SERVICE",
        ):
            with self.subTest(key=key), mock.patch.dict(
                os.environ, {key: "value", "PEEL_LAUNCHER_NO_PRELOAD": "1"}
            ), mock.patch.object(
                launch_mod, "_try_service",
                side_effect=AssertionError("service"),
            ), mock.patch.object(
                launch_mod.os, "execvpe", side_effect=FileNotFoundError
            ):
                self.assertEqual(
                    launch_mod.run_launch([], settings_file=settings), 127
                )

    def test_service_enabled_defaults_true_without_overrides(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(launch_mod.service_enabled())
            for key in (
                "PEEL_LAUNCHER_CONFIG",
                "PEEL_LAUNCHER_STYLE",
                "PEEL_LAUNCHER_HISTORY",
                "PEEL_LAUNCHER_DISABLE_SERVICE",
            ):
                with self.subTest(key=key), mock.patch.dict(
                    os.environ, {key: "1"}
                ):
                    self.assertFalse(launch_mod.service_enabled())

    def test_cli_forwards_all_launcher_flags(self) -> None:
        with mock.patch.object(
            cli, "run_launch", return_value=0
        ) as run_launch:
            code = cli.main(
                ["launch", "--dmenu", "--prompt", "Pick", "--help"]
            )
        self.assertEqual(code, 0)
        run_launch.assert_called_once_with(
            ["--dmenu", "--prompt", "Pick", "--help"]
        )


class LauncherAppsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.user_apps = self.root / "home/applications"
        self.system_apps = self.root / "system/applications"
        self.env = {
            "HOME": str(self.root / "home"),
            "LANG": "de_DE.UTF-8",
            "XDG_CURRENT_DESKTOP": "Mango",
        }

    def test_load_entries_filters_and_prefers_user_copy(self) -> None:
        _write_desktop(
            self.user_apps / "terminal.desktop",
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Terminal\n"
            "GenericName=Terminal Emulator\n"
            "Comment=Run shell commands\n"
            "Exec=kitty\n"
            "Icon=kitty\n"
            "Keywords=shell;console;\n"
            "Actions=newwindow;\n"
            "\n"
            "[Desktop Action newwindow]\n"
            "Name=New Window\n"
            "Exec=kitty\n",
        )
        _write_desktop(
            self.user_apps / "duplicate.desktop",
            "[Desktop Entry]\nType=Application\nName=User App\nExec=true\n",
        )
        _write_desktop(
            self.system_apps / "duplicate.desktop",
            "[Desktop Entry]\nType=Application\nName=System App\nExec=true\n",
        )
        _write_desktop(
            self.user_apps / "hidden.desktop",
            "[Desktop Entry]\nType=Application\nName=Hidden\nNoDisplay=true\n",
        )
        _write_desktop(
            self.system_apps / "hidden.desktop",
            "[Desktop Entry]\nType=Application\nName=System Hidden\n"
            "NoDisplay=false\n",
        )
        _write_desktop(
            self.user_apps / "broken.desktop",
            "[Desktop Entry]\nType=Application\nName=Broken\n"
            "Exec=true\nTryExec=peel-launcher-missing-binary\n",
        )
        _write_desktop(
            self.user_apps / "gnome-only.desktop",
            "[Desktop Entry]\nType=Application\nName=GNOME Only\n"
            "Exec=true\nOnlyShowIn=GNOME;\n",
        )
        _write_desktop(
            self.user_apps / "notes.desktop",
            "[Desktop Entry]\nType=Application\nName=Notes\n"
            "Name[de]=Notizen\nExec=notes\n",
        )

        entries = apps.load_entries(
            self.env, app_dirs=[self.user_apps, self.system_apps]
        )
        by_id = {entry.desktop_id: entry for entry in entries}
        self.assertEqual(
            set(by_id), {"terminal.desktop", "duplicate.desktop", "notes.desktop"}
        )
        self.assertEqual(by_id["duplicate.desktop"].name, "User App")
        self.assertEqual(by_id["notes.desktop"].name, "Notizen")
        self.assertEqual(by_id["terminal.desktop"].actions[0].name, "New Window")
        self.assertIn("shell", by_id["terminal.desktop"].keywords)
        # NoDisplay=true in the user directory masks the system copy.
        self.assertNotIn("hidden.desktop", by_id)

    def test_ranking_uses_fuzzy_match_and_frecency(self) -> None:
        terminal = apps.AppEntry(
            desktop_id="terminal.desktop",
            path="/tmp/terminal.desktop",
            name="Terminal",
            generic="Terminal Emulator",
            comment="Run shell commands",
            keywords=("shell", "console"),
        )
        notes = apps.AppEntry(
            desktop_id="notes.desktop",
            path="/tmp/notes.desktop",
            name="Notes",
            comment="Take notes",
        )
        self.assertEqual(
            apps.rank_entries([notes, terminal], "term")[0].desktop_id,
            "terminal.desktop",
        )
        now = time.time()
        history = {
            "notes.desktop": {"count": 6, "last": now},
        }
        self.assertEqual(
            apps.rank_entries([terminal, notes], "", history, now=now)[0].desktop_id,
            "notes.desktop",
        )
        # A query still requires an actual match, even with high frecency.
        self.assertEqual(
            apps.rank_entries([terminal, notes], "zzzz", history, now=now),
            [],
        )

    def test_frecency_history_roundtrip_and_decay(self) -> None:
        path = self.root / "state/history.json"
        now = 1_700_000_000.0
        history = frecency.load_history(path)
        self.assertEqual(history, {})
        history = frecency.record_launch(path, "kitty.desktop", now=now)
        self.assertEqual(history["kitty.desktop"]["count"], 1)
        history = frecency.record_launch(path, "kitty.desktop", now=now + 60)
        self.assertEqual(frecency.load_history(path)["kitty.desktop"]["count"], 2)
        recent = apps.frecency_weight(history, "kitty.desktop", now + 60)
        old = apps.frecency_weight(history, "kitty.desktop", now + 60 + 28 * 86400)
        self.assertGreater(recent, old)
        path.write_text("not json", encoding="utf-8")
        self.assertEqual(frecency.load_history(path), {})
        frecency.record_launch(path, "kitty.desktop", now=now)
        frecency.clear_history(path)
        self.assertFalse(path.exists())
        self.assertEqual(frecency.load_history(path), {})
        frecency.clear_history(path)

    def test_configured_history_path_honors_override(self) -> None:
        override = self.root / "custom-history.json"
        with mock.patch.dict(
            os.environ, {"PEEL_LAUNCHER_HISTORY": str(override)}, clear=False
        ):
            self.assertEqual(frecency.configured_history_path(), override)
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                frecency.configured_history_path({"HOME": str(self.root)}),
                self.root / ".local/state/peel-launcher/history.json",
            )

    def test_clear_history_settings_action(self) -> None:
        from peelui.pages.launcher import LauncherPageMixin

        path = self.root / "history.json"
        frecency.record_launch(path, "kitty.desktop")
        messages = []

        class Fake(LauncherPageMixin):
            def toast(self, message):
                messages.append(message)

        with mock.patch.dict(
            os.environ, {"PEEL_LAUNCHER_HISTORY": str(path)}, clear=False
        ):
            Fake().on_launcher_clear_history()
        self.assertFalse(path.exists())
        self.assertEqual(messages, ["Launch history cleared"])

    def test_launch_entry_rejects_missing_desktop_file(self) -> None:
        entry = apps.AppEntry(
            desktop_id="missing.desktop",
            path=str(self.root / "missing.desktop"),
            name="Missing",
        )
        self.assertFalse(apps.launch_entry(entry))

    def test_expand_desktop_actions_and_launch_selected_action(self) -> None:
        entry = apps.AppEntry(
            desktop_id="terminal.desktop",
            path=str(self.root / "terminal.desktop"),
            name="Terminal",
            exec="kitty",
            icon="kitty",
            actions=(
                apps.DesktopAction(
                    "newwindow", "New Window", "kitty --single-instance"
                ),
            ),
        )
        expanded = apps.expand_desktop_actions([entry])
        self.assertEqual([item.name for item in expanded], [
            "Terminal", "Terminal — New Window"
        ])
        action_entry = expanded[1]
        self.assertEqual(action_entry.action_id, "newwindow")
        self.assertEqual(action_entry.icon, "kitty")
        with mock.patch.object(
            apps, "launch_command", return_value=True
        ) as launch:
            self.assertTrue(
                apps.launch_entry(action_entry, prefix=("app2unit", "--"))
            )
        launch.assert_called_once_with(
            ("kitty", "--single-instance"),
            prefix=("app2unit", "--"),
            extra_env={
                "DESKTOP_ENTRY_ID": "terminal.desktop",
                "FUZZEL_DESKTOP_FILE_ID": "terminal.desktop",
            },
        )

    def test_match_fields_restrict_search_fields(self) -> None:
        entry = apps.AppEntry(
            desktop_id="terminal.desktop",
            path="/tmp/terminal.desktop",
            name="Terminal",
            generic="Terminal Emulator",
            comment="Run shell commands",
            keywords=("shell", "console"),
            categories=("System", "TerminalEmulator"),
            exec="kitty",
        )
        self.assertEqual(
            [item.name for item in apps.rank_entries([entry], "shell")],
            ["Terminal"],
        )
        self.assertEqual(
            apps.rank_entries([entry], "shell", fields=("name",)),
            [],
        )
        self.assertEqual(
            [item.name for item in apps.rank_entries(
                [entry], "shell", fields=("keywords",)
            )],
            ["Terminal"],
        )
        self.assertEqual(
            [item.name for item in apps.rank_entries(
                [entry], "TerminalEmulator", fields=("categories",)
            )],
            ["Terminal"],
        )
        self.assertEqual(
            apps.rank_entries([entry], "kitty", fields=("name", "generic")),
            [],
        )
        self.assertEqual(
            [item.name for item in apps.rank_entries(
                [entry], "kitty", fields=("exec",)
            )],
            ["Terminal"],
        )


class LauncherOptionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = {
            "backend": "fuzzel",
            "width": 560,
            "lines": 12,
            "font": "FiraCode Nerd Font:size=11",
            "icon_theme": "Papirus",
            "border_width": 2,
            "border_radius": 16,
        }

    def test_parse_fuzzel_compatible_flags(self) -> None:
        opts = launcher_options.parse_args(
            [
                "-dR",
                "-I",
                "--prompt",
                "Pick",
                "--placeholder=Type here",
                "-l",
                "8",
                "-w40",
                "--index",
                "--only-match",
                "--with-nth",
                "2",
                "--accept-nth={2}",
                "--nth-delimiter=,",
                "--output=HDMI-A-1",
                "-a",
                "bottom-right",
                "--x-margin=24",
                "--y-margin",
                "12",
            ]
        )
        self.assertEqual(opts.mode, "dmenu")
        self.assertTrue(opts.no_run_if_empty)
        self.assertTrue(opts.no_icons)
        self.assertEqual(opts.prompt, "Pick")
        self.assertEqual(opts.placeholder, "Type here")
        self.assertEqual(opts.lines, 8)
        self.assertEqual(opts.width_chars, 40)
        self.assertTrue(opts.index)
        self.assertTrue(opts.only_match)
        self.assertEqual(opts.with_nth, "2")
        self.assertEqual(opts.accept_nth, "{2}")
        self.assertEqual(opts.nth_delimiter, ",")
        self.assertEqual(opts.output, "HDMI-A-1")
        self.assertEqual(opts.anchor, "bottom-right")
        self.assertEqual(opts.x_margin, 24)
        self.assertEqual(opts.y_margin, 12)
        self.assertTrue(opts.layout_explicit)

    def test_fields_and_show_actions_cli_ini_and_json_config(self) -> None:
        opts = launcher_options.parse_args(
            ["--fields=name,keywords", "--show-actions"]
        )
        self.assertEqual(opts.match_fields, ("name", "keywords"))
        self.assertTrue(opts.show_actions)
        opts = launcher_options.parse_args(["-F", "generic comment"])
        self.assertEqual(opts.match_fields, ("generic", "comment"))
        with self.assertRaises(launcher_options.UsageError):
            launcher_options.parse_args(["--fields=name,unknown"])
        ini = self.root / "action-fields.ini"
        ini.write_text(
            "[main]\nfields=name,keywords\nshow-actions=yes\n",
            encoding="utf-8",
        )
        _config, resolved = launcher_options.resolve_launcher_options(
            self.base, launcher_options.parse_args(["--config", str(ini)])
        )
        self.assertEqual(resolved.match_fields, ("name", "keywords"))
        self.assertTrue(resolved.show_actions)
        bad = self.root / "bad-fields.ini"
        bad.write_text("[main]\nfields=name,nope\n", encoding="utf-8")
        self.assertIsNotNone(launcher_options.check_config_file(bad))
        native = self.root / "placement.json"
        native.write_text(
            json.dumps(
                {
                    "width": 700,
                    "anchor": "bottom-left",
                    "x_margin": 24,
                    "y_margin": 72,
                    "monitor_positions": {
                        "HDMI-A-1": {
                            "anchor": "top",
                            "x_margin": 0,
                            "y_margin": 40,
                        }
                    },
                    "show_actions": True,
                    "match_fields": ["name", "comment"],
                }
            ),
            encoding="utf-8",
        )
        config, resolved = launcher_options.resolve_launcher_options(
            self.base,
            launcher_options.parse_args(["--config", str(native)]),
        )
        self.assertEqual(config["anchor"], "bottom-left")
        self.assertEqual(config["x_margin"], 24)
        self.assertEqual(config["y_margin"], 72)
        self.assertIn("HDMI-A-1", config["monitor_positions"])
        self.assertTrue(resolved.show_actions)
        self.assertEqual(resolved.match_fields, ("name", "comment"))

    def test_parse_rejects_unknown_and_conflicting_options(self) -> None:
        with self.assertRaises(launcher_options.UsageError):
            launcher_options.parse_args(["--definitely-invalid"])
        with self.assertRaises(launcher_options.UsageError):
            launcher_options.parse_args(
                ["--select", "firefox", "--select-index", "2"]
            )
        with self.assertRaises(launcher_options.UsageError):
            launcher_options.parse_args(["--lines", "not-a-number"])

    def test_width_zero_delimiter_validation_and_terminal_default(self) -> None:
        opts = launcher_options.parse_args(["-w0", "--nth-delimiter=,"])
        self.assertEqual(opts.width_chars, 0)
        self.assertEqual(opts.nth_delimiter, ",")
        for bad in ("::", "", "é"):
            with self.subTest(bad=bad):
                with self.assertRaises(launcher_options.UsageError):
                    launcher_options.parse_args([f"--nth-delimiter={bad}"])
        with mock.patch.dict(os.environ, {"TERMINAL": "kitty --single-instance"}):
            config, resolved = launcher_options.resolve_launcher_options(
                self.base, launcher_options.parse_args(["-w0"])
            )
        self.assertEqual(config["width"], launcher_options.width_pixels(0))
        self.assertEqual(
            resolved.terminal, ("kitty", "--single-instance", "-e")
        )
        with mock.patch.dict(os.environ, {"TERMINAL": "kitty"}):
            _config, explicit = launcher_options.resolve_launcher_options(
                self.base,
                launcher_options.parse_args(["-T", "foot -e"]),
            )
        self.assertEqual(explicit.terminal, ("foot", "-e"))

    def test_dpi_and_ignored_optional_arguments_are_validated(self) -> None:
        for value in ("auto", "no", "yes"):
            with self.subTest(value=value):
                self.assertEqual(
                    launcher_options.parse_args(
                        ["--dpi-aware", value]
                    ).mode,
                    "apps",
                )
                self.assertEqual(
                    launcher_options.parse_args(["-D", value]).mode,
                    "apps",
                )
        for bad in (
            ["-D", "--check-config"],
            ["--dpi-aware=bogus"],
            ["--filter-desktop=yes"],
            ["--log-colorize=sometimes"],
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(launcher_options.UsageError):
                    launcher_options.parse_args(bad)
        bad_ini = self.root / "bad-dpi.ini"
        bad_ini.write_text("[main]\ndpi-aware=sometimes\n", encoding="utf-8")
        self.assertIsNotNone(launcher_options.check_config_file(bad_ini))

    def test_ini_comments_and_quoted_escapes(self) -> None:
        ini = self.root / "quoted.ini"
        ini.write_text(
            "[main]\n"
            'prompt="ask \\"me\\" \\\\ ok" # trailing comment\n'
            "width=40 # another comment\n",
            encoding="utf-8",
        )
        config, opts = launcher_options.resolve_launcher_options(
            self.base, launcher_options.parse_args(["--config", str(ini)])
        )
        self.assertEqual(opts.prompt, 'ask "me" \\ ok')
        self.assertEqual(config["width"], launcher_options.width_pixels(40))
        self.assertIsNone(launcher_options.check_config_file(ini))

    def test_config_ini_override_and_cli_precedence(self) -> None:
        ini = self.root / "launcher.ini"
        ini.write_text(
            "[main]\n"
            "lines=7\n"
            "width=50\n"
            "font=Ini Font:size=10\n"
            "prompt=ini> \n"
            "icons=no\n"
            "anchor=top-left\n",
            encoding="utf-8",
        )
        cli = launcher_options.parse_args(
            [
                "--config",
                str(ini),
                "--lines",
                "4",
                "--prompt",
                "cli> ",
                "--override=lines=9",
                "--override=icon-theme=OverrideIcons",
            ]
        )
        config, opts = launcher_options.resolve_launcher_options(
            self.base, cli
        )
        self.assertEqual(config["lines"], 4)
        self.assertEqual(config["width"], launcher_options.width_pixels(50))
        self.assertEqual(config["font"], "Ini Font:size=10")
        self.assertEqual(config["icon_theme"], "OverrideIcons")
        self.assertEqual(opts.prompt, "cli> ")
        self.assertTrue(opts.no_icons)
        self.assertEqual(opts.anchor, "top-left")
        self.assertTrue(opts.layout_explicit)

    def test_prompt_only_dmenu_hides_result_lines(self) -> None:
        cli = launcher_options.parse_args(
            ["--dmenu", "--prompt-only=Search", "--lines", "8"]
        )
        config, opts = launcher_options.resolve_launcher_options(
            self.base, cli
        )
        self.assertEqual(opts.prompt, "Search")
        self.assertTrue(opts.prompt_only)
        self.assertEqual(opts.lines, 0)
        self.assertEqual(config["lines"], 0)
        self.assertEqual(
            launcher_options.initial_prompt(opts), "Search"
        )

    def test_dmenu_uses_separate_default_lines(self) -> None:
        base = dict(self.base, lines=7, dmenu_lines=13)
        config, opts = launcher_options.resolve_launcher_options(
            base, launcher_options.parse_args(["--dmenu"])
        )
        self.assertEqual(config["lines"], 13)
        self.assertEqual(opts.mode, "dmenu")
        # App mode keeps the normal launcher lines.
        config, _opts = launcher_options.resolve_launcher_options(
            base, launcher_options.parse_args([])
        )
        self.assertEqual(config["lines"], 7)
        # Explicit CLI lines still win.
        config, opts = launcher_options.resolve_launcher_options(
            base, launcher_options.parse_args(["--dmenu", "--lines", "5"])
        )
        self.assertEqual(config["lines"], 5)
        self.assertEqual(opts.lines, 5)
        # An explicit custom JSON config lines value also wins.
        custom = self.root / "dmenu-custom.json"
        custom.write_text(json.dumps({"lines": 6}), encoding="utf-8")
        config, _opts = launcher_options.resolve_launcher_options(
            base,
            launcher_options.parse_args(
                ["--dmenu", "--config", str(custom)]
            ),
        )
        self.assertEqual(config["lines"], 6)
        # dmenu_lines from a custom JSON config is honored too.
        custom_dmenu = self.root / "dmenu-lines.json"
        custom_dmenu.write_text(
            json.dumps({"dmenu_lines": 9}), encoding="utf-8"
        )
        config, _opts = launcher_options.resolve_launcher_options(
            base,
            launcher_options.parse_args(
                ["--dmenu", "--config", str(custom_dmenu)]
            ),
        )
        self.assertEqual(config["lines"], 9)

    def test_config_json_overlay_and_check_config(self) -> None:
        native = self.root / "native.json"
        native.write_text(
            json.dumps(
                {
                    "backend": "peel",
                    "width": 700,
                    "lines": 6,
                    "font": "JSON Font:size=13",
                    "opacity": 0.8,
                }
            ),
            encoding="utf-8",
        )
        cli = launcher_options.parse_args(
            ["--config", str(native), "-l", "5"]
        )
        config, _opts = launcher_options.resolve_launcher_options(
            self.base, cli
        )
        self.assertEqual(config["width"], 700)
        self.assertEqual(config["lines"], 5)
        self.assertEqual(config["font"], "JSON Font:size=13")
        self.assertEqual(config["opacity"], 0.8)
        self.assertIsNone(
            launcher_options.check_config_file(native)
        )
        invalid = self.root / "bad.ini"
        invalid.write_text("[main]\nlines\n", encoding="utf-8")
        self.assertIsNotNone(
            launcher_options.check_config_file(invalid)
        )
        self.assertIsNotNone(
            launcher_options.check_config_file(self.root / "missing.ini")
        )
        self.assertIsNone(
            launcher_options.check_config_file(
                self.root / "missing.ini", missing_ok=True
            )
        )

    def test_config_include_quotes_dmenu_section_and_validation(self) -> None:
        inc = self.root / "included.ini"
        inc.write_text(
            "[main]\n"
            "lines=4\n"
            'prompt="inc> "\n'
            "icons-enabled=no\n"
            "terminal=kitty -e\n"
            "[colors]\n"
            "background=000000ff\n",
            encoding="utf-8",
        )
        ini = self.root / "main.ini"
        ini.write_text(
            "[main]\n"
            "lines=9\n"
            "width=40\n"
            f"include={inc}\n"
            "placeholder=later\n"
            "minimal-lines=yes\n"
            "layer=top\n"
            "[dmenu]\n"
            "mode=index\n"
            "exit-immediately-if-empty=yes\n",
            encoding="utf-8",
        )
        cli = launcher_options.parse_args(["--config", str(ini)])
        config, opts = launcher_options.resolve_launcher_options(
            self.base, cli
        )
        self.assertEqual(config["lines"], 4)
        self.assertEqual(config["width"], launcher_options.width_pixels(40))
        self.assertEqual(opts.prompt, "inc> ")
        self.assertEqual(opts.placeholder, "later")
        self.assertTrue(opts.no_icons)
        self.assertEqual(opts.terminal, ("kitty", "-e"))
        self.assertTrue(opts.minimal_lines)
        self.assertEqual(opts.layer, "top")
        self.assertTrue(opts.index)
        self.assertTrue(opts.no_run_if_empty)
        self.assertIsNone(launcher_options.check_config_file(ini))

        bad_include = self.root / "bad-include.ini"
        bad_include.write_text(
            "[main]\ninclude=relative.ini\n", encoding="utf-8"
        )
        self.assertIsNotNone(
            launcher_options.check_config_file(bad_include)
        )
        bad_dmenu = self.root / "bad-dmenu.ini"
        bad_dmenu.write_text(
            "[dmenu]\nmode=bogus\n", encoding="utf-8"
        )
        self.assertIsNotNone(
            launcher_options.check_config_file(bad_dmenu)
        )
        cycle = self.root / "cycle.ini"
        cycle.write_text(
            f"[main]\ninclude={cycle}\n", encoding="utf-8"
        )
        self.assertIsNotNone(launcher_options.check_config_file(cycle))

    def test_compat_flags_overrides_and_terminal(self) -> None:
        opts = launcher_options.parse_args(
            [
                "-i",
                "-D",
                "auto",
                "--gamma-correct",
                "--filter-desktop=no",
                "--filter-desktop",
                "--no-sort",
                "--hide-before-typing",
                "--use-bold",
                "--show-actions",
                "--background=000000ff",
                "--keyboard-focus=on-demand",
                "--log-colorize=never",
                "--password",
                "-T",
                "kitty -e",
                "--prompt-only=Ask",
            ]
        )
        self.assertEqual(opts.terminal, ("kitty", "-e"))
        self.assertEqual(opts.prompt, "Ask")
        self.assertTrue(opts.prompt_only)
        self.assertTrue(opts.show_actions)
        self.assertTrue(opts.password)
        self.assertTrue(
            launcher_options.parse_args(["--password=*"]).password
        )
        with self.assertRaises(launcher_options.UsageError):
            launcher_options.parse_args(["--password=ab"])

        cli = launcher_options.parse_args(
            [
                "--override=dmenu.mode=index",
                "--override=main.lines=3",
                '--override=main.prompt="over> "',
            ]
        )
        config, effective = launcher_options.resolve_launcher_options(
            self.base, cli
        )
        self.assertTrue(effective.index)
        self.assertEqual(config["lines"], 3)
        self.assertEqual(effective.prompt, "over> ")

        for bad in (
            ["--override=dmenu.mode=bogus"],
            ["--override=lines=bad"],
            ["--override=missing-equals"],
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(launcher_options.UsageError):
                    launcher_options.resolve_launcher_options(
                        self.base, launcher_options.parse_args(bad)
                    )


class LauncherDmenuTests(unittest.TestCase):
    def test_parse_newline_icons_and_nul_input(self) -> None:
        entries = dmenu.parse_input(
            b"Firefox\0icon\x1ffirefox\nTerminal\n"
        )
        self.assertEqual([entry.raw for entry in entries], ["Firefox", "Terminal"])
        self.assertEqual([entry.display for entry in entries], ["Firefox", "Terminal"])
        self.assertEqual(entries[0].icon, "firefox")
        self.assertEqual(entries[0].index, 0)
        nul_entries = dmenu.parse_input(b"alpha\0beta with space\0", nul=True)
        self.assertEqual(
            [entry.raw for entry in nul_entries],
            ["alpha", "beta with space"],
        )

    def test_parse_input_preserves_ordinals_for_invalid_and_empty_chunks(self) -> None:
        entries = dmenu.parse_input(b"first\nbad \xff\n\nlast\n")
        self.assertEqual(
            [(entry.index, entry.raw) for entry in entries],
            [(0, "first"), (2, ""), (3, "last")],
        )
        nul_entries = dmenu.parse_input(b"alpha\0\0\xff\0omega\0", nul=True)
        self.assertEqual(
            [(entry.index, entry.raw) for entry in nul_entries],
            [(0, "alpha"), (1, ""), (3, "omega")],
        )
        cr_entries = dmenu.parse_input(b"one\r\ntwo\r\n")
        self.assertEqual([entry.raw for entry in cr_entries], ["one\r", "two\r"])

    def test_nth_columns_affect_display_match_and_accept_output(self) -> None:
        entries = dmenu.parse_input(
            b"1\tFirst\talpha\n2\tSecond\tbeta\n",
            with_nth="2",
            accept_nth="{1}:{2}",
            match_nth="3",
        )
        self.assertEqual(
            [entry.display for entry in entries], ["First", "Second"]
        )
        self.assertEqual(
            [entry.accept_text for entry in entries],
            ["1:First", "2:Second"],
        )
        self.assertEqual(dmenu.rank_entries(entries, "beta")[0].index, 1)
        self.assertEqual(dmenu.rank_entries(entries, "First"), [])
        self.assertEqual(
            dmenu.format_nth("a\tb\tc", "{2..}", "\t"), "b c"
        )

    def test_rank_is_stable_and_reports_input_index(self) -> None:
        entries = dmenu.parse_input(b"Terminal\nTerm\nTerminal 2\n")
        ranked = dmenu.rank_entries(entries, "term")
        self.assertEqual([entry.index for entry in ranked], [1, 0, 2])
        self.assertEqual(entries[0].accept_text, "Terminal")
        self.assertIs(dmenu.find_select(entries, "Term"), entries[0])

    def test_nth_zero_formatting_and_missing_columns(self) -> None:
        entries = dmenu.parse_input(
            b"1\tFirst\talpha\n2\tSecond\tbeta\n",
            with_nth="0",
            accept_nth="0",
        )
        self.assertEqual(
            [entry.display for entry in entries], ["1\tFirst\talpha", "2\tSecond\tbeta"]
        )
        self.assertEqual(entries[0].accept_text, "1\tFirst\talpha")
        self.assertEqual(
            dmenu.format_nth("a\tb\tc", "{1} ({3})", "\t"), "a (c)"
        )
        self.assertEqual(dmenu.format_nth("a\tb", "{4}", "\t"), "{4}")
        self.assertEqual(
            dmenu.format_nth("a|b|c", "2", "|"), "b"
        )
        self.assertEqual(
            dmenu.format_nth("a\tb\tc", "2 trailing text", "\t"), "b"
        )

    def test_accepted_output_for_entries_custom_input_and_index(self) -> None:
        entries = dmenu.parse_input(
            b"1\tFirst\talpha\n2\tSecond\tbeta\n",
            with_nth="1",
            accept_nth="2",
        )
        opts = launcher_options.parse_args(
            ["--dmenu", "--with-nth=1", "--accept-nth=2"]
        )
        self.assertEqual(dmenu.accepted_output(entries[1], "", opts), "Second")
        self.assertEqual(
            dmenu.accepted_output(None, "custom\tvalue", opts), "value"
        )
        index_opts = launcher_options.parse_args(["--dmenu", "--index"])
        self.assertEqual(dmenu.accepted_output(entries[1], "", index_opts), "1")
        self.assertEqual(
            dmenu.accepted_output(None, "custom", index_opts), "-1"
        )


class LauncherCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.first = self.root / "first"
        self.second = self.root / "second"
        self.first.mkdir()
        self.second.mkdir()

    def _script(self, directory: Path, name: str, executable: bool = True) -> Path:
        path = directory / name
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        if executable:
            path.chmod(0o755)
        return path

    def test_path_executables_dedupe_and_filter(self) -> None:
        first = self._script(self.first, "mytool")
        second = self._script(self.second, "mytool")
        self._script(self.first, "not-exec", executable=False)
        self._script(self.second, "other")
        entries = apps.load_path_executables(
            path_dirs=[self.first, self.second]
        )
        by_name = {entry.name: entry for entry in entries}
        self.assertEqual(set(by_name), {"mytool", "other"})
        self.assertEqual(by_name["mytool"].command, (str(first),))
        self.assertNotEqual(by_name["mytool"].path, str(second))
        self.assertEqual(by_name["mytool"].desktop_id, "exec:mytool")

    def test_run_command_entry_supports_arguments(self) -> None:
        tool = self._script(self.first, "mytool")
        env = {"PATH": str(self.first)}
        entry = apps.run_command_entry("mytool --flag 'two words'", env)
        self.assertIsNotNone(entry)
        self.assertEqual(entry.command, (str(tool), "--flag", "two words"))
        self.assertEqual(entry.desktop_id, "run:mytool --flag 'two words'")
        self.assertIsNone(apps.run_command_entry("missing-tool", env))
        self.assertIsNone(apps.run_command_entry("mytool 'unterminated", env))

    def test_launch_command_spawns_detached_with_prefix(self) -> None:
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            self.assertTrue(
                apps.launch_command(
                    ("/usr/bin/echo", "hi"), prefix=("app2unit", "--")
                )
            )
        popen.assert_called_once()
        argv = popen.call_args.args[0]
        self.assertEqual(argv, ["app2unit", "--", "/usr/bin/echo", "hi"])
        kwargs = popen.call_args.kwargs
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["stdin"], apps.subprocess.DEVNULL)
        self.assertIsInstance(kwargs["env"], dict)
        with mock.patch.object(
            apps.subprocess, "Popen", side_effect=OSError("no")
        ):
            self.assertFalse(apps.launch_command(("/missing",)))

    def test_launch_environment_strips_only_layer_shell_preload(self) -> None:
        env = apps.launch_environment(
            {
                "BASE": "1",
                "LD_PRELOAD": (
                    "/usr/lib/libgtk4-layer-shell.so:"
                    "/opt/lib/libsomething.so"
                ),
            }
        )
        self.assertEqual(env["BASE"], "1")
        self.assertEqual(env["LD_PRELOAD"], "/opt/lib/libsomething.so")
        env = apps.launch_environment(
            {"LD_PRELOAD": "/usr/lib/libgtk4-layer-shell.so"}
        )
        self.assertNotIn("LD_PRELOAD", env)
        env = apps.launch_environment(
            {
                "LD_PRELOAD": (
                    "/usr/lib/libgtk4-layer-shell.so "
                    "/opt/lib/libone.so:/usr/lib/libgtk4-layer-shell.so.0"
                )
            }
        )
        self.assertEqual(env["LD_PRELOAD"], "/opt/lib/libone.so")

    def test_launch_command_does_not_leak_layer_shell_preload(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"LD_PRELOAD": "/usr/lib/libgtk4-layer-shell.so:/opt/pre.so"},
        ), mock.patch.object(apps.subprocess, "Popen") as popen:
            self.assertTrue(apps.launch_command(("/usr/bin/echo", "hi")))
        self.assertEqual(
            popen.call_args.kwargs["env"]["LD_PRELOAD"], "/opt/pre.so"
        )

    def test_temporary_launch_environment_restores_preload(self) -> None:
        original = "/usr/lib/libgtk4-layer-shell.so:/opt/pre.so"
        with mock.patch.dict(os.environ, {"LD_PRELOAD": original}):
            with apps.temporary_launch_environment():
                self.assertEqual(os.environ.get("LD_PRELOAD"), "/opt/pre.so")
            self.assertEqual(os.environ.get("LD_PRELOAD"), original)
            with mock.patch.dict(
                os.environ,
                {"LD_PRELOAD": "/usr/lib/libgtk4-layer-shell.so"},
            ):
                with apps.temporary_launch_environment():
                    self.assertNotIn("LD_PRELOAD", os.environ)
                self.assertEqual(
                    os.environ.get("LD_PRELOAD"),
                    "/usr/lib/libgtk4-layer-shell.so",
                )

    def test_desktop_prefix_expansion_and_environment(self) -> None:
        entry = apps.AppEntry(
            desktop_id="app.desktop",
            path=str(self.root / "app.desktop"),
            name="My App",
            icon="myicon",
            exec="env FOO=1 myapp --title=%c %U %i %k %%",
        )
        self.assertEqual(
            apps.expand_desktop_exec(entry.exec, entry),
            (
                "env",
                "FOO=1",
                "myapp",
                "--title=My App",
                "--icon",
                "myicon",
                str(entry.path),
                "%",
            ),
        )
        with mock.patch.object(
            apps, "launch_command", return_value=True
        ) as launch:
            self.assertTrue(
                apps.launch_entry(entry, prefix=("app2unit", "--"))
            )
        launch.assert_called_once_with(
            (
                "env",
                "FOO=1",
                "myapp",
                "--title=My App",
                "--icon",
                "myicon",
                str(entry.path),
                "%",
            ),
            prefix=("app2unit", "--"),
            extra_env={
                "DESKTOP_ENTRY_ID": "app.desktop",
                "FUZZEL_DESKTOP_FILE_ID": "app.desktop",
            },
        )

    def test_terminal_template_and_extra_env(self) -> None:
        entry = apps.AppEntry(
            desktop_id="htop.desktop",
            path=str(self.root / "htop.desktop"),
            name="Htop",
            exec="htop -u me",
            terminal=True,
        )
        with mock.patch.object(
            apps, "launch_command", return_value=True
        ) as launch:
            self.assertTrue(
                apps.launch_entry(
                    entry,
                    terminal=("foot", "-a", "{cmd}", "-T", "{cmd}", "{cmd}"),
                )
            )
        launch.assert_called_once_with(
            (
                "foot",
                "-a",
                "htop",
                "-T",
                "htop",
                "htop",
                "-u",
                "me",
            ),
            prefix=(),
            extra_env=None,
        )
        with mock.patch.dict(os.environ, {"BASE_ENV": "1"}), mock.patch.object(
            apps.subprocess, "Popen"
        ) as popen:
            self.assertTrue(
                apps.launch_command(
                    ("/usr/bin/echo", "hi"),
                    prefix=("prefix",),
                    extra_env={"DESKTOP_ENTRY_ID": "app.desktop"},
                )
            )
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["BASE_ENV"], "1")
        self.assertEqual(env["DESKTOP_ENTRY_ID"], "app.desktop")


class LauncherLayoutTests(unittest.TestCase):
    def test_global_placement_defaults_and_invalid_values(self) -> None:
        self.assertEqual(
            layout.resolve_placement({}),
            {"anchor": "top", "x_margin": 16, "y_margin": 180},
        )
        self.assertEqual(
            layout.resolve_placement(
                {"anchor": "bogus", "x_margin": -5, "y_margin": "bad"}
            ),
            {"anchor": "top", "x_margin": 0, "y_margin": 180},
        )

    def test_per_monitor_override_and_fallback(self) -> None:
        config = {
            "anchor": "top",
            "x_margin": 16,
            "y_margin": 180,
            "monitor_positions": {
                "eDP-1": {
                    "anchor": "top-left",
                    "x_margin": 24,
                    "y_margin": 80,
                },
                "HDMI-A-1": {"y_margin": 40},
            },
        }
        self.assertEqual(
            layout.resolve_placement(config, "eDP-1"),
            {"anchor": "top-left", "x_margin": 24, "y_margin": 80},
        )
        self.assertEqual(
            layout.resolve_placement(config, "HDMI-A-1"),
            {"anchor": "top", "x_margin": 16, "y_margin": 40},
        )
        self.assertEqual(
            layout.resolve_placement(config, "DP-1"),
            {"anchor": "top", "x_margin": 16, "y_margin": 180},
        )


class LauncherPlacementMarginsTests(unittest.TestCase):
    def test_anchored_edges_use_margins_and_other_axis_stays_centered(self) -> None:
        self.assertEqual(
            layout.placement_margins(
                {"anchor": "top", "x_margin": 40, "y_margin": 96}
            ),
            (16, 16, 96, 0),
        )
        self.assertEqual(
            layout.placement_margins(
                {"anchor": "top-left", "x_margin": 0, "y_margin": 64}
            ),
            (0, 0, 64, 0),
        )
        self.assertEqual(
            layout.placement_margins(
                {"anchor": "bottom-right", "x_margin": 24, "y_margin": 32}
            ),
            (0, 24, 0, 32),
        )
        self.assertEqual(
            layout.placement_margins(
                {"anchor": "left", "x_margin": 12, "y_margin": 200}
            ),
            (12, 0, 16, 16),
        )
        self.assertEqual(
            layout.placement_margins(
                {"anchor": "center", "x_margin": 100, "y_margin": 200}
            ),
            (16, 16, 16, 16),
        )

    def test_config_show_actions_ini_and_cli_precedence(self) -> None:
        base = {
            "show_actions": True,
            "match_fields": ["name"],
        }
        tmp = Path(self.id().replace(".", "_"))
        tmp.mkdir(exist_ok=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        ini_path = tmp / "launcher.ini"
        ini_path.write_text(
            "[main]\nshow-actions=no\nfields=keywords\n", encoding="utf-8"
        )
        _config, opts = launcher_options.resolve_launcher_options(
            base, launcher_options.parse_args(["--config", str(ini_path)])
        )
        self.assertFalse(opts.show_actions)
        self.assertEqual(opts.match_fields, ("keywords",))
        _config, opts = launcher_options.resolve_launcher_options(
            base,
            launcher_options.parse_args(
                [
                    "--config",
                    str(ini_path),
                    "--override=show-actions=yes",
                    "--override=fields=comment",
                ]
            ),
        )
        self.assertTrue(opts.show_actions)
        self.assertEqual(opts.match_fields, ("comment",))
        _config, opts = launcher_options.resolve_launcher_options(
            base,
            launcher_options.parse_args(
                ["--fields=generic", "--show-actions"]
            ),
        )
        self.assertEqual(opts.match_fields, ("generic",))
        self.assertTrue(opts.show_actions)
        _config, opts = launcher_options.resolve_launcher_options(
            base,
            launcher_options.parse_args(["--fields=generic"]),
        )
        self.assertEqual(opts.match_fields, ("generic",))
        self.assertTrue(opts.show_actions)


class LauncherIconsTests(unittest.TestCase):
    def _touch(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"icon")
        return path

    def _write_index(
        self, theme_dir: Path, directories: list[str], inherits: str = ""
    ) -> None:
        lines = ["[Icon Theme]", "Name=Test"]
        if inherits:
            lines.append(f"Inherits={inherits}")
        lines.append("Directories=" + ",".join(directories))
        for entry in directories:
            size = int(entry.split("x", 1)[0])
            context = entry.rsplit("/", 1)[-1]
            lines.extend(
                [
                    "",
                    f"[{entry}]",
                    f"Size={size}",
                    "Type=Threshold",
                    f"Context={context}",
                ]
            )
        (theme_dir / "index.theme").parent.mkdir(
            parents=True, exist_ok=True
        )
        (theme_dir / "index.theme").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )

    def test_resolves_theme_chain_overrides_and_pixmaps(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            user_root = tmp / "user-icons"
            sys_root = tmp / "sys-icons"
            pix_root = tmp / "pixmaps"

            theme = user_root / "TestTheme"
            self._write_index(
                theme, ["24x24/apps", "32x32/apps"], inherits="hicolor"
            )
            local_icon = self._touch(theme / "24x24/apps/foo.svg")
            self._touch(theme / "48x48/apps/foo.svg")

            sys_theme = sys_root / "TestTheme"
            self._write_index(
                sys_theme, ["24x24/apps", "48x48/apps"], inherits="hicolor"
            )
            self._touch(sys_theme / "24x24/apps/foo.svg")
            sys_icon = self._touch(sys_theme / "48x48/apps/sysonly.png")

            # User hicolor intentionally has no index.theme; the system
            # template must still expose its icons.
            user_hicolor_icon = self._touch(
                user_root / "hicolor/32x32/apps/useronly.png"
            )
            self._write_index(
                sys_root / "hicolor", ["32x32/apps"]
            )
            self._touch(sys_root / "hicolor/32x32/apps/sysonly-hicolor.png")

            xpm_icon = self._touch(pix_root / "legacy.xpm")

            resolver = icons.IconResolver(
                "TestTheme",
                24,
                icon_roots=[user_root, sys_root],
                pixmap_roots=[pix_root],
            )
            self.assertEqual(resolver.resolve("foo"), str(local_icon))
            self.assertEqual(resolver.resolve("sysonly"), str(sys_icon))
            self.assertEqual(
                resolver.resolve("useronly"), str(user_hicolor_icon)
            )
            self.assertEqual(resolver.resolve("legacy"), str(xpm_icon))
            self.assertIsNone(resolver.resolve("missing-icon"))
            self.assertEqual(
                resolver.resolve(str(local_icon)), str(local_icon)
            )
            self.assertIsNone(resolver.resolve(str(tmp / "missing.svg")))
            # Cached negative results stay negative.
            self.assertIsNone(resolver.resolve("missing-icon"))

    def test_prefers_nearest_size_not_below_requested(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            root = tmp / "icons"
            theme = root / "SizeTheme"
            dirs = ["16x16/apps", "32x32/apps", "48x48/apps"]
            self._write_index(theme, dirs)
            self._touch(theme / "16x16/apps/app.svg")
            chosen = self._touch(theme / "32x32/apps/app.svg")
            self._touch(theme / "48x48/apps/app.svg")
            resolver = icons.IconResolver(
                "SizeTheme",
                24,
                icon_roots=[root],
                pixmap_roots=[],
            )
            self.assertEqual(resolver.resolve("app"), str(chosen))


if __name__ == "__main__":
    unittest.main()


class LauncherProtocolTests(unittest.TestCase):
    def test_socket_path_env_override_and_runtime_dir(self) -> None:
        from peellauncher import protocol

        with mock.patch.dict(os.environ, {"PEEL_LAUNCHER_SOCKET": "/tmp/x.sock"}):
            self.assertEqual(protocol.socket_path(), Path("/tmp/x.sock"))
        with mock.patch.dict(os.environ, {"PEEL_LAUNCHER_SOCKET": ""}), \
                mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/user/42"}):
            self.assertEqual(
                protocol.socket_path(), Path("/run/user/42/peel/launcher.sock")
            )

    def test_frame_roundtrip_and_invalid_frames(self) -> None:
        from peellauncher import protocol

        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        payload = {"type": "launch", "argv": ["--dmenu", "a b"]}
        protocol.send_message(left, payload)
        self.assertEqual(protocol.recv_message(right), payload)
        left.sendall(struct.pack("!I", 0))
        with self.assertRaises(protocol.ProtocolError):
            protocol.recv_message(right)
        left.sendall(struct.pack("!I", protocol.MAX_FRAME_BYTES + 1))
        with self.assertRaises(protocol.ProtocolError):
            protocol.recv_message(right)
        left.close()
        self.assertIsNone(protocol.recv_message(right))


class LauncherServiceTransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "launcher.sock"

    def _service(self, app, name: str = "launcher.sock"):
        from peellauncher.service import LauncherServer

        server = LauncherServer(app, self.path if name == "launcher.sock" else self.root / name)
        server.start()
        self.addCleanup(server.stop)
        return server

    def test_roundtrip_response_and_cleanup(self) -> None:
        from peellauncher import client

        requests = []

        class App:
            def dispatch_service_request(self, argv, stdin_data, respond):
                requests.append((list(argv), bytes(stdin_data)))
                respond(
                    {
                        "type": "final",
                        "code": 0,
                        "stdout": "ok\n",
                        "stderr": "",
                    }
                )
                return True

        server = self._service(App())
        result = client.call_service(
            ["--version"], path=self.path, connect_timeout=1.0, handshake_timeout=2.0
        )
        self.assertTrue(result.handled)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, "ok\n")
        self.assertEqual(requests, [(["--version"], b"")])
        self.assertTrue(self.path.exists())
        server.stop()
        self.assertFalse(self.path.exists())

    def test_dmenu_stdin_roundtrip_with_accepted_frame(self) -> None:
        from peellauncher import client

        dispatched = threading.Event()
        captured = {}

        class App:
            def dispatch_service_request(self, argv, stdin_data, respond):
                captured["argv"] = list(argv)
                captured["stdin"] = bytes(stdin_data)
                captured["respond"] = respond
                dispatched.set()
                return True

        self._service(App())
        outcome = {}

        def run_client():
            outcome["result"] = client.call_service(
                ["--dmenu"],
                stdin=io.BytesIO(b"alpha\nbravo\n"),
                path=self.path,
                connect_timeout=1.0,
                handshake_timeout=2.0,
            )

        with mock.patch(
            "peellauncher.service.request_needs_stdin", return_value=True
        ):
            thread = threading.Thread(target=run_client)
            thread.start()
            self.assertTrue(dispatched.wait(3.0))
            self.assertEqual(captured["argv"], ["--dmenu"])
            self.assertEqual(captured["stdin"], b"alpha\nbravo\n")
            captured["respond"](
                {
                    "type": "final",
                    "code": 0,
                    "stdout": "alpha\n",
                    "stderr": "",
                }
            )
            thread.join(3.0)
            self.assertFalse(thread.is_alive())
        result = outcome["result"]
        self.assertTrue(result.handled)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, "alpha\n")
        self.assertTrue(result.stdin_consumed)
        self.assertEqual(result.stdin_data, b"alpha\nbravo\n")

    def test_service_error_fallback_preserves_consumed_stdin(self) -> None:
        from peellauncher import client

        class App:
            def dispatch_service_request(self, argv, stdin_data, respond):
                respond(
                    {
                        "type": "final",
                        "code": 1,
                        "stdout": "",
                        "stderr": "peel-launcher: boom\n",
                        "service_error": True,
                        "fallback": True,
                    }
                )
                return True

        self._service(App())
        with mock.patch(
            "peellauncher.service.request_needs_stdin", return_value=True
        ):
            result = client.call_service(
                ["--dmenu"],
                stdin=io.BytesIO(b"one\ntwo\n"),
                path=self.path,
                connect_timeout=1.0,
                handshake_timeout=2.0,
            )
        self.assertFalse(result.handled)
        self.assertTrue(result.stdin_consumed)
        self.assertEqual(result.stdin_data, b"one\ntwo\n")

    def test_invalid_request_gets_fallback_error(self) -> None:
        from peellauncher import client, protocol

        self._service(SimpleNamespace())
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(connection.close)
        connection.settimeout(2.0)
        connection.connect(str(self.path))
        protocol.send_message(connection, {"type": "bogus"})
        message = protocol.recv_message(connection)
        self.assertEqual(message["type"], "final")
        self.assertTrue(message["service_error"])
        self.assertTrue(message["fallback"])
        result = client.call_service(
            ["--version"], path=self.root / "missing.sock"
        )
        self.assertFalse(result.handled)

    def test_stale_socket_is_replaced_and_duplicate_ownership_is_safe(self) -> None:
        from peellauncher.service import AlreadyRunning

        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(str(self.path))
        stale.close()
        self.assertTrue(self.path.exists())

        class App:
            def dispatch_service_request(self, argv, stdin_data, respond):
                respond(
                    {"type": "final", "code": 0, "stdout": "", "stderr": ""}
                )
                return True

        first = self._service(App())
        self.assertTrue(self.path.exists())
        duplicate = None
        from peellauncher.service import LauncherServer

        duplicate = LauncherServer(App(), self.path)
        with self.assertRaises(AlreadyRunning):
            duplicate.start()
        duplicate.stop()
        self.assertTrue(self.path.exists())

        # Replacing the socket behind a server's back must not let its stop()
        # unlink the new owner's socket.
        self.path.unlink()
        second = self._service(App())
        first.stop()
        self.assertTrue(self.path.exists())
        second.stop()
        self.assertFalse(self.path.exists())


class LauncherServiceRequestTests(unittest.TestCase):
    def _ui(self):
        from peellauncher import ui

        return ui

    def _request(self, fake, args, stdin_data=b""):
        ui = self._ui()
        responses = []
        ui.LauncherApplication._handle_service_request(
            fake, list(args), stdin_data, responses.append
        )
        return responses

    def test_expected_launcher_errors_are_handled_by_service(self) -> None:
        ui = self._ui()
        fake = SimpleNamespace()
        responses = self._request(fake, ["--definitely-invalid"])
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0]["code"], 1)
        self.assertTrue(responses[0]["stderr"])
        self.assertFalse(responses[0].get("service_error"))
        responses = self._request(fake, ["--version"])
        self.assertEqual(responses[0]["code"], 0)
        self.assertTrue(responses[0]["stdout"].startswith("peel-launcher "))
        responses = self._request(
            fake, ["--dmenu", "--no-run-if-empty"], b""
        )
        self.assertEqual(responses[0]["code"], 1)
        self.assertEqual(responses[0]["stdout"], "")
        with mock.patch.object(
            ui, "load_launcher_config", return_value=({}, Path("/style.css"), True)
        ), mock.patch.object(
            ui.launcher_options,
            "resolve_launcher_options",
            side_effect=ui.UsageError("error: bad option"),
        ):
            responses = self._request(fake, [])
        self.assertEqual(responses[0]["code"], 1)
        self.assertEqual(responses[0]["stderr"], "bad option\n")
        self.assertFalse(responses[0].get("service_error"))

    def test_config_and_style_reload_only_when_changed(self) -> None:
        ui = self._ui()
        old_config = {"width": 500, "lines": 12}
        new_config = {"width": 640, "lines": 8}
        calls = {"style": [], "show": 0}

        class Fake:
            def __init__(self):
                self.config = dict(old_config)
                self.style_path = Path("/old/style.css")
                self.options = ui.LauncherOptions()
                self._active_response = None
                self._config_signature = ("old", 1)
                self._icon_cache = {"old": "/icon"}
                self._icon_resolver = object()

            def _refresh_warm_index(self):
                return None

            def _config_signature_value(self):
                return ("new", 2)

            def _ensure_style(self, *, force=False):
                calls["style"].append(force)

            def show_launcher(self):
                calls["show"] += 1

        fake = Fake()
        opts = ui.LauncherOptions()
        with mock.patch.object(
            ui,
            "load_launcher_config",
            return_value=(new_config, Path("/new/style.css"), True),
        ), mock.patch.object(
            ui.launcher_options,
            "resolve_launcher_options",
            return_value=(new_config, opts),
        ):
            responses = self._request(fake, [])
            self.assertEqual(responses, [])
            self.assertEqual(fake.config, new_config)
            self.assertEqual(fake.style_path, Path("/new/style.css"))
            self.assertEqual(calls["style"], [True])
            self.assertEqual(calls["show"], 1)
            self.assertEqual(fake._icon_cache, {})
            self.assertIsNone(fake._icon_resolver)
            self.assertIsNotNone(fake._active_response)
            fake._active_response = None
            fake.result_text = None
            self.assertEqual(self._request(fake, []), [])
        self.assertEqual(calls["style"], [True])
        self.assertEqual(calls["show"], 2)

    def test_second_app_request_cancels_instead_of_reopening(self) -> None:
        ui = self._ui()
        calls = {"cancel": 0, "show": 0}
        old_config = {"width": 500}

        class Fake:
            def __init__(self):
                self.config = dict(old_config)
                self.style_path = Path("/style.css")
                self.options = ui.LauncherOptions()
                self._active_response = lambda _payload: None
                self._config_signature = ("same", 1)
                self._icon_cache = {}
                self._icon_resolver = None

            def _refresh_warm_index(self):
                return None

            def _config_signature_value(self):
                return ("same", 1)

            def _cancel(self):
                calls["cancel"] += 1
                self._active_response = None

            def show_launcher(self):
                calls["show"] += 1

        fake = Fake()
        opts = ui.LauncherOptions()
        with mock.patch.object(
            ui,
            "load_launcher_config",
            return_value=(old_config, Path("/style.css"), True),
        ), mock.patch.object(
            ui.launcher_options,
            "resolve_launcher_options",
            return_value=(old_config, opts),
        ):
            responses = self._request(fake, [])
        self.assertEqual(responses, [{"type": "final", "code": 0, "stdout": "", "stderr": ""}])
        self.assertEqual(calls["cancel"], 1)
        self.assertEqual(calls["show"], 0)

    def test_initial_pointer_enter_does_not_change_selection(self) -> None:
        from peellauncher.launcher_results import _LauncherResultsMixin

        class Fake(_LauncherResultsMixin):
            def __init__(self):
                self.selected = None

            def _select_index(self, index: int, *, scroll: bool = True) -> None:
                self.selected = (index, scroll)

        fake = Fake()
        fake._arm_pointer_guard()
        # Synthetic motion events at the launch cursor position are ignored.
        fake._on_row_motion(4, 120.0, 24.0)
        fake._on_row_motion(4, 120.5, 24.5)
        self.assertIsNone(fake.selected)
        # A real pointer movement enables normal hover selection.
        fake._on_row_motion(2, 118.0, 45.0)
        self.assertEqual(fake.selected, (2, False))
        # The next launch arms the guard again.
        fake._arm_pointer_guard()
        fake.selected = None
        fake._on_row_motion(1, 80.0, 10.0)
        self.assertIsNone(fake.selected)
        fake._on_row_motion(1, 80.0, 30.0)
        self.assertEqual(fake.selected, (1, False))

    def test_hover_selection_is_ignored_while_searching(self) -> None:
        from peellauncher.launcher_results import _LauncherResultsMixin

        class Entry:
            def __init__(self):
                self.text = ""

            def get_text(self):
                return self.text

        class Fake(_LauncherResultsMixin):
            def __init__(self):
                self.selected = None
                self.entry = Entry()
                self._pointer_guard = False
                self._pointer_guard_pos = None

            def _select_index(self, index: int, *, scroll: bool = True) -> None:
                self.selected = (index, scroll)

        fake = Fake()
        fake.entry.text = "term"
        fake._on_row_motion(3, 100.0, 40.0)
        self.assertIsNone(fake.selected)
        fake.entry.text = "   "
        fake._on_row_motion(3, 100.0, 40.0)
        self.assertEqual(fake.selected, (3, False))

    def test_password_entry_configuration_hides_input(self) -> None:
        ui = self._ui()

        class Entry:
            visibility = None
            purpose = None

            def set_visibility(self, value):
                self.visibility = value

            def set_input_purpose(self, value):
                self.purpose = value

        entry = Entry()
        ui.configure_password_entry(entry, True)
        self.assertFalse(entry.visibility)
        self.assertEqual(entry.purpose, ui.Gtk.InputPurpose.PASSWORD)
        ui.configure_password_entry(entry, False)
        self.assertTrue(entry.visibility)
        self.assertEqual(entry.purpose, ui.Gtk.InputPurpose.FREE_FORM)

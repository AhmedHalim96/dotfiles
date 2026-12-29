"""Tests for the native launcher backend switch, index and ranking."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from peel import cli
from peel.modules import launch_mod
from peelgen.generators.launcher import launcher_config, launcher_style
from peelgen.schema import DEFAULTS, TargetDirs, sanitize
from peellauncher import apps, frecency
from tests.support import minimal_settings


def _write_desktop(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class LauncherSettingsTests(unittest.TestCase):
    def test_sanitize_launcher_defaults_and_values(self) -> None:
        defaults = sanitize(json.loads(json.dumps(DEFAULTS)))
        self.assertEqual(defaults["launcher"]["backend"], "fuzzel")
        self.assertEqual(defaults["launcher"]["width"], 560)
        raw = json.loads(json.dumps(DEFAULTS))
        raw["launcher"] = {
            "backend": "peel",
            "width": 900,
            "lines": 20,
            "font": "JetBrainsMono Nerd Font:size=12",
            "icon_theme": "Papirus-Dark",
            "border_width": 4,
            "border_radius": 22,
        }
        clean = sanitize(raw)
        self.assertEqual(clean["launcher"]["backend"], "peel")
        self.assertEqual(clean["launcher"]["width"], 900)
        self.assertEqual(clean["launcher"]["lines"], 20)
        raw["launcher"] = {"backend": "unknown", "width": 5, "lines": 999}
        clean = sanitize(raw)
        self.assertEqual(clean["launcher"]["backend"], "fuzzel")
        self.assertEqual(clean["launcher"]["width"], 300)
        self.assertEqual(clean["launcher"]["lines"], 50)

    def test_generated_launcher_config_and_style(self) -> None:
        settings = sanitize(json.loads(json.dumps(DEFAULTS)))
        settings["launcher"].update(
            {
                "backend": "peel",
                "width": 640,
                "lines": 8,
                "font": "JetBrainsMono Nerd Font:size=12",
                "border_width": 3,
                "border_radius": 20,
            }
        )
        config = json.loads(launcher_config(settings))
        self.assertEqual(config["backend"], "peel")
        self.assertEqual(config["width"], 640)
        self.assertEqual(config["lines"], 8)
        style = launcher_style(settings)
        self.assertIn("window.peel-launcher-window", style)
        self.assertIn(".peel-launcher-panel", style)
        self.assertIn("border: 3px solid", style)
        self.assertIn("border-radius: 20px", style)
        self.assertIn('font-family: "JetBrainsMono Nerd Font", monospace;', style)
        self.assertIn("font-size: 12pt;", style)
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

    def test_launch_entry_rejects_missing_desktop_file(self) -> None:
        entry = apps.AppEntry(
            desktop_id="missing.desktop",
            path=str(self.root / "missing.desktop"),
            name="Missing",
        )
        self.assertFalse(apps.launch_entry(entry))


if __name__ == "__main__":
    unittest.main()

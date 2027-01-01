"""Tests for launch-game config/desktop helpers and Games settings page."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from peelgen import games
from peelgen.settings_pages import find_page, page_search_terms


def _write_desktop(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(path, 0o755)


class GamesHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config_path = self.root / "config" / "config.json"
        self.apps_dir = self.root / "applications"
        self.apps_dir.mkdir(parents=True)
        self.launcher = self.root / "bin" / "launch-game"
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(self.launcher, 0o755)

    def _config(self, data: dict) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(data, indent=4), encoding="utf-8")

    def test_list_games_combines_desktop_and_config_entries(self) -> None:
        self._config(
            {
                "paths": {"default_prefix": "~/.wine/", "wine_bin": "wine"},
                "features": {
                    "use_prime": True,
                    "use_gamemode": True,
                    "use_mangohud": True,
                    "skip_launcher": False,
                },
                "igdb": {"client_id": "keep-me"},
                "games": {
                    "/games/Alpha Game/alpha.exe": {
                        "paths": {
                            "default_prefix": "/prefix/a/",
                            "wine_bin": "/bin/wine-staging",
                        },
                        "features": {
                            "use_prime": True,
                            "use_gamemode": False,
                            "use_mangohud": False,
                            "skip_launcher": True,
                        },
                        "desktop_created": True,
                    },
                    "/games/Config Only/game.exe": {
                        "paths": {"default_prefix": "/prefix/c/"},
                        "features": {"use_prime": False},
                    },
                },
            }
        )
        _write_desktop(
            self.apps_dir / "Alpha.desktop",
            [
                "[Desktop Entry]",
                "Name=Alpha",
                "Comment=Launched via custom Python launcher",
                (
                    f"Exec={self.launcher} "
                    '"/games/Alpha Game/alpha.exe" "/prefix/a/"'
                ),
                "Icon=/tmp/alpha.png",
                "Type=Application",
                "Terminal=false",
                "Categories=Game;",
                "StartupNotify=true",
                "X-Game-Launcher-SteamGridDBId=123",
                "X-Game-Launcher-SteamGridDBUrl=https://example.test/123",
                "X-Game-Launcher-Developer=Dev Studio",
            ],
        )
        _write_desktop(
            self.apps_dir / "DesktopOnly.desktop",
            [
                "[Desktop Entry]",
                "Name=Desktop Only",
                f"Exec={self.launcher} /games/Other/other.exe \"~/.wine/\"",
                "Icon=applications-games",
                "Type=Application",
                "Categories=Game;",
            ],
        )
        _write_desktop(
            self.apps_dir / "NotGame.desktop",
            [
                "[Desktop Entry]",
                "Name=Not a game",
                "Exec=kitty",
                "Type=Application",
            ],
        )
        _write_desktop(
            self.apps_dir / "dev.ahmed.launch-game.desktop",
            [
                "[Desktop Entry]",
                "Name=Launch Game",
                "Exec=Launch-game %f",
                "Type=Application",
            ],
        )

        listed = games.list_games(self.config_path, self.apps_dir)
        by_name = {game.name: game for game in listed}
        self.assertEqual(set(by_name), {"Alpha", "Config Only", "Desktop Only"})

        alpha = by_name["Alpha"]
        self.assertEqual(alpha.exe, "/games/Alpha Game/alpha.exe")
        self.assertEqual(alpha.prefix, "/prefix/a/")
        self.assertEqual(alpha.wine_bin, "/bin/wine-staging")
        self.assertTrue(alpha.use_prime)
        self.assertFalse(alpha.use_gamemode)
        self.assertFalse(alpha.use_mangohud)
        self.assertTrue(alpha.skip_launcher)
        self.assertEqual(alpha.icon, "/tmp/alpha.png")
        self.assertEqual(alpha.desktop_id, "Alpha.desktop")
        self.assertEqual(alpha.sgdb_id, "123")
        self.assertEqual(alpha.sgdb_url, "https://example.test/123")
        self.assertEqual(
            alpha.extra_desktop, (("X-Game-Launcher-Developer", "Dev Studio"),)
        )
        self.assertEqual(alpha.options_summary(), "prime-run, --skip-launcher")

        config_only = by_name["Config Only"]
        self.assertEqual(config_only.exe, "/games/Config Only/game.exe")
        self.assertEqual(config_only.prefix, "/prefix/c/")
        self.assertFalse(config_only.use_prime)
        self.assertTrue(config_only.use_gamemode)
        self.assertIsNone(config_only.desktop_path)
        self.assertEqual(config_only.config_key, "/games/Config Only/game.exe")

        desktop_only = by_name["Desktop Only"]
        self.assertEqual(desktop_only.prefix, "~/.wine/")
        self.assertFalse(desktop_only.in_config)
        self.assertEqual(desktop_only.desktop_id, "DesktopOnly.desktop")

    def test_save_new_game_creates_desktop_and_preserves_config(self) -> None:
        self._config(
            {
                "steamgriddb": {"api_key": "secret"},
                "igdb": {"client_id": "keep-me"},
                "games": {},
            }
        )
        saved = games.save_game(
            name="My Game: Test",
            exe="/games/new/game.exe",
            prefix="~/.wine/custom/",
            wine_bin="wine64",
            use_prime=True,
            use_mangohud=False,
            use_gamemode=True,
            skip_launcher=True,
            icon="/tmp/icon.png",
            config_path=self.config_path,
            applications_dir=self.apps_dir,
            launcher_path=self.launcher,
        )
        self.assertEqual(saved.name, "My Game: Test")
        self.assertEqual(saved.exe, "/games/new/game.exe")
        self.assertEqual(saved.desktop_id, "My_Game_Test.desktop")
        desktop = self.apps_dir / "My_Game_Test.desktop"
        self.assertTrue(desktop.is_file())
        self.assertEqual(stat.S_IMODE(desktop.stat().st_mode), 0o755)
        text = desktop.read_text(encoding="utf-8")
        self.assertIn("Name=My Game: Test\n", text)
        self.assertIn(
            f'Exec={self.launcher} /games/new/game.exe "~/.wine/custom/"',
            text,
        )
        self.assertIn("Icon=/tmp/icon.png\n", text)
        self.assertIn("Categories=Game;\n", text)

        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(stat.S_IMODE(self.config_path.stat().st_mode), 0o600)
        self.assertEqual(config["steamgriddb"], {"api_key": "secret"})
        self.assertEqual(config["igdb"], {"client_id": "keep-me"})
        entry = config["games"]["/games/new/game.exe"]
        self.assertEqual(entry["paths"]["default_prefix"], "~/.wine/custom/")
        self.assertEqual(entry["paths"]["wine_bin"], "wine64")
        self.assertEqual(
            entry["features"],
            {
                "use_prime": True,
                "use_mangohud": False,
                "use_gamemode": True,
                "skip_launcher": True,
            },
        )
        self.assertTrue(entry["desktop_created"])

        listed = games.list_games(self.config_path, self.apps_dir)
        self.assertEqual([game.name for game in listed], ["My Game: Test"])
        self.assertEqual(
            listed[0].options_summary(),
            "prime-run, GameMode, --skip-launcher",
        )

    def test_edit_game_renames_desktop_and_preserves_metadata(self) -> None:
        self._config({"games": {}, "igdb": {"client_id": "keep"}})
        _write_desktop(
            self.apps_dir / "Old.desktop",
            [
                "[Desktop Entry]",
                "Name=Old Name",
                f"Exec={self.launcher} /games/old.exe \"~/.wine/\"",
                "Icon=/tmp/old.png",
                "Type=Application",
                "Categories=Game;",
                "X-Game-Launcher-SteamGridDBId=77",
                "X-Game-Launcher-SteamGridDBUrl=https://example.test/77",
                "X-Game-Launcher-Developer=Some Dev",
            ],
        )
        self._config(
            {
                "games": {
                    "/games/old.exe": {
                        "paths": {
                            "default_prefix": "~/.wine/",
                            "wine_bin": "wine",
                        },
                        "features": {
                            "use_prime": True,
                            "use_gamemode": True,
                            "use_mangohud": True,
                            "skip_launcher": False,
                        },
                        "desktop_created": True,
                    }
                },
                "igdb": {"client_id": "keep"},
            }
        )
        original = games.list_games(self.config_path, self.apps_dir)[0]
        saved = games.save_game(
            name="New Name",
            exe="/games/new.exe",
            prefix="/prefix/new/",
            wine_bin="wine64",
            use_prime=False,
            use_mangohud=True,
            use_gamemode=False,
            skip_launcher=True,
            icon="/tmp/new.png",
            original=original,
            config_path=self.config_path,
            applications_dir=self.apps_dir,
            launcher_path=self.launcher,
        )
        old_desktop = self.apps_dir / "Old.desktop"
        new_desktop = self.apps_dir / "New_Name.desktop"
        self.assertFalse(old_desktop.exists())
        self.assertTrue(new_desktop.is_file())
        self.assertEqual(saved.desktop_path, new_desktop)
        text = new_desktop.read_text(encoding="utf-8")
        self.assertIn("Name=New Name", text)
        self.assertIn(f"Exec={self.launcher} /games/new.exe /prefix/new/", text)
        self.assertIn("X-Game-Launcher-SteamGridDBId=77", text)
        self.assertIn(
            "X-Game-Launcher-SteamGridDBUrl=https://example.test/77", text
        )
        self.assertIn("X-Game-Launcher-Developer=Some Dev", text)
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertNotIn("/games/old.exe", config["games"])
        self.assertIn("/games/new.exe", config["games"])
        self.assertEqual(config["igdb"], {"client_id": "keep"})
        self.assertEqual(
            config["games"]["/games/new.exe"]["features"],
            {
                "use_prime": False,
                "use_mangohud": True,
                "use_gamemode": False,
                "skip_launcher": True,
            },
        )

    def test_save_avoids_overwriting_foreign_desktop_file(self) -> None:
        _write_desktop(
            self.apps_dir / "Same.desktop",
            [
                "[Desktop Entry]",
                "Name=Foreign",
                "Exec=kitty",
                "Type=Application",
            ],
        )
        saved = games.save_game(
            name="Same",
            exe="/games/same.exe",
            config_path=self.config_path,
            applications_dir=self.apps_dir,
            launcher_path=self.launcher,
        )
        self.assertEqual(saved.desktop_id, "Same_2.desktop")
        self.assertIn("Exec=kitty", (self.apps_dir / "Same.desktop").read_text())

    def test_delete_removes_desktop_and_config_keeping_shared_entry(self) -> None:
        self._config(
            {
                "games": {
                    "/games/shared.exe": {
                        "paths": {
                            "default_prefix": "~/.wine/",
                            "wine_bin": "wine",
                        },
                        "features": {},
                    }
                },
                "igdb": {"client_id": "keep"},
            }
        )
        for filename in ("One.desktop", "Two.desktop"):
            _write_desktop(
                self.apps_dir / filename,
                [
                    "[Desktop Entry]",
                    f"Name={filename[:-8]}",
                    f"Exec={self.launcher} /games/shared.exe \"~/.wine/\"",
                    "Type=Application",
                    "Icon=applications-games",
                    "Categories=Game;",
                ],
            )
        listed = games.list_games(self.config_path, self.apps_dir)
        self.assertEqual(len(listed), 2)
        self.assertTrue(
            games.delete_game(
                listed[0],
                config_path=self.config_path,
                applications_dir=self.apps_dir,
            )
        )
        remaining = games.list_games(self.config_path, self.apps_dir)
        self.assertEqual([game.desktop_id for game in remaining], ["Two.desktop"])
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertIn("/games/shared.exe", config["games"])

        self.assertTrue(
            games.delete_game(
                remaining[0],
                config_path=self.config_path,
                applications_dir=self.apps_dir,
            )
        )
        self.assertEqual(games.list_games(self.config_path, self.apps_dir), [])
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertNotIn("/games/shared.exe", config["games"])
        self.assertEqual(config["igdb"], {"client_id": "keep"})

    def test_invalid_config_is_not_overwritten(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            games.save_game(
                name="Test",
                exe="/games/test.exe",
                config_path=self.config_path,
                applications_dir=self.apps_dir,
                launcher_path=self.launcher,
            )
        self.assertEqual(
            self.config_path.read_text(encoding="utf-8"), "{not json"
        )
        _write_desktop(
            self.apps_dir / "Test.desktop",
            [
                "[Desktop Entry]",
                "Name=Test",
                f"Exec={self.launcher} /games/test.exe \"~/.wine/\"",
                "Type=Application",
            ],
        )
        listed = games.list_games(self.config_path, self.apps_dir)
        self.assertEqual([game.name for game in listed], ["Test"])
        with self.assertRaises(ValueError):
            games.delete_game(
                listed[0],
                config_path=self.config_path,
                applications_dir=self.apps_dir,
            )
        self.assertTrue((self.apps_dir / "Test.desktop").is_file())

    def test_validation_and_launch_command(self) -> None:
        with self.assertRaises(ValueError):
            games.save_game(
                name="",
                exe="/games/a.exe",
                config_path=self.config_path,
                applications_dir=self.apps_dir,
                launcher_path=self.launcher,
            )
        with self.assertRaises(ValueError):
            games.save_game(
                name="Bad\nName",
                exe="/games/a.exe",
                config_path=self.config_path,
                applications_dir=self.apps_dir,
                launcher_path=self.launcher,
            )
        with self.assertRaises(ValueError):
            games.save_game(
                name="Folder",
                exe=str(self.root),
                config_path=self.config_path,
                applications_dir=self.apps_dir,
                launcher_path=self.launcher,
            )
        with self.assertRaises(ValueError):
            games.save_game(
                name="Bad Icon",
                exe="/games/a.exe",
                icon="bad\nicon",
                config_path=self.config_path,
                applications_dir=self.apps_dir,
                launcher_path=self.launcher,
            )
        game = games.Game(
            exe="/games/a.exe",
            name="A",
            prefix="~/.wine/",
            wine_bin="wine",
            use_prime=True,
            use_mangohud=True,
            use_gamemode=True,
            skip_launcher=False,
        )
        self.assertEqual(
            games.launch_command(game, self.launcher),
            [str(self.launcher), "/games/a.exe", "~/.wine/"],
        )
        self.assertIsNone(
            games.launch_command(game, self.root / "missing-launcher")
        )

    def test_games_settings_page_is_searchable(self) -> None:
        page = find_page("games")
        self.assertIsNotNone(page)
        self.assertEqual(page.title, "Games")
        self.assertEqual(page.category, "Apps & Tools")
        terms = page_search_terms(page)
        self.assertIn("games", terms)
        self.assertIn("launch-game", terms)
        self.assertIn("wine", terms)


if __name__ == "__main__":
    unittest.main()

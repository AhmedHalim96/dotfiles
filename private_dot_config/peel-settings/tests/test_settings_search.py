"""Tests for Peel Settings page search entries and deep links."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peel import cli as peel_cli
from peelgen import outputs as outputs_mod
from peelgen.generators.settings_search import (
    desktop_filename,
    settings_page_desktop,
    settings_page_outputs,
    settings_page_paths,
    write_settings_page_entries,
)
from peelgen.schema import DEFAULTS, TargetDirs, sanitize
from peelgen.settings_pages import (
    SETTINGS_PAGES,
    find_page,
    page_search_terms,
    parse_page_args,
    validate_page_target,
)
from peellauncher import apps


class SettingsSearchSchemaTests(unittest.TestCase):
    def test_settings_search_defaults_and_sanitize(self) -> None:
        defaults = sanitize(json.loads(json.dumps(DEFAULTS)))
        self.assertTrue(defaults["launcher"]["settings_search"])

        raw = json.loads(json.dumps(DEFAULTS))
        raw["launcher"]["settings_search"] = False
        self.assertFalse(sanitize(raw)["launcher"]["settings_search"])

        raw = json.loads(json.dumps(DEFAULTS))
        raw["launcher"].pop("settings_search", None)
        self.assertTrue(sanitize(raw)["launcher"]["settings_search"])

        raw["launcher"]["settings_search"] = 0
        self.assertFalse(sanitize(raw)["launcher"]["settings_search"])


class SettingsSearchEntryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.apps_dir = self.root / "applications"
        self.dirs = TargetDirs(applications=self.apps_dir)

    def test_generated_packages_entry_is_searchable_and_deep_linked(self) -> None:
        settings = sanitize(json.loads(json.dumps(DEFAULTS)))
        rendered = settings_page_outputs(settings)
        self.assertEqual(len(rendered), len(SETTINGS_PAGES))
        text = rendered["settings_page_packages"]
        self.assertIn("Exec=peel-settings --page packages", text)
        self.assertIn("Name=Packages — Peel Settings", text)
        self.assertIn("GenericName=Peel Settings", text)
        self.assertIn("X-Peel-Generated=true", text)
        self.assertIn("X-Peel-Search-Only=true", text)
        self.assertIn("X-Peel-Settings-Page=packages", text)
        keywords = text.split("Keywords=", 1)[1].splitlines()[0]
        self.assertIn("packages;", keywords)
        self.assertIn("pacman;", keywords)
        self.assertIn("uninstall;", keywords)
        self.assertIn("manage packages;", keywords)
        self.assertIn("maintenance;", keywords)
        for page in SETTINGS_PAGES:
            self.assertIn(
                f"Exec=peel-settings --page {page.key}",
                rendered[f"settings_page_{page.key}"],
            )

        settings["launcher"]["settings_search"] = False
        self.assertEqual(settings_page_outputs(settings), {})

    def test_generated_paths_and_build_outputs_include_page_entries(self) -> None:
        settings = sanitize(json.loads(json.dumps(DEFAULTS)))
        paths = outputs_mod.generated_paths(self.dirs)
        self.assertEqual(
            paths["settings_page_packages"],
            self.apps_dir / desktop_filename("packages"),
        )
        built = outputs_mod.build_outputs(settings, self.dirs, revision=7)
        self.assertEqual(
            built["settings_page_packages"],
            settings_page_desktop(find_page("packages")),
        )
        self.assertEqual(
            set(settings_page_paths(self.dirs)), {
                key for key in paths if key.startswith("settings_page_")
            }
        )

        settings["launcher"]["settings_search"] = False
        disabled = outputs_mod.build_outputs(settings, self.dirs, revision=7)
        self.assertNotIn("settings_page_packages", disabled)

    def test_write_entries_and_disable_cleanup_preserve_user_files(self) -> None:
        settings = sanitize(json.loads(json.dumps(DEFAULTS)))
        written = write_settings_page_entries(settings, self.dirs)
        self.assertEqual(len(written), len(SETTINGS_PAGES))
        packages_path = self.apps_dir / desktop_filename("packages")
        self.assertTrue(packages_path.is_file())

        # A user-authored file with our prefix must never be deleted.
        custom = self.apps_dir / "peel-settings-page-custom.desktop"
        custom.write_text(
            "[Desktop Entry]\nType=Application\nName=Custom\nExec=true\n",
            encoding="utf-8",
        )
        # A same-name user file must not be overwritten either.
        packages_path.unlink()
        packages_path.write_text(
            "[Desktop Entry]\nType=Application\nName=My Packages\nExec=true\n",
            encoding="utf-8",
        )
        write_settings_page_entries(settings, self.dirs)
        self.assertIn("Name=My Packages", packages_path.read_text(encoding="utf-8"))

        settings["launcher"]["settings_search"] = False
        write_settings_page_entries(settings, self.dirs)
        for page in SETTINGS_PAGES:
            path = self.apps_dir / desktop_filename(page.key)
            if page.key == "packages":
                self.assertTrue(path.is_file())
                self.assertIn(
                    "Name=My Packages", path.read_text(encoding="utf-8")
                )
            else:
                self.assertFalse(path.exists(), str(path))
        self.assertTrue(custom.is_file())

    def test_generated_entry_is_indexed_ranked_and_marked_search_only(self) -> None:
        self.apps_dir.mkdir(parents=True)
        entry_path = self.apps_dir / desktop_filename("packages")
        entry_path.write_text(
            settings_page_desktop(find_page("packages")), encoding="utf-8"
        )
        other = self.apps_dir / "kitty.desktop"
        other.write_text(
            "[Desktop Entry]\nType=Application\nName=kitty\nExec=kitty\n",
            encoding="utf-8",
        )
        env = {
            "HOME": str(self.root),
            "XDG_DATA_HOME": str(self.root / "share"),
            "XDG_DATA_DIRS": "",
            "XDG_CURRENT_DESKTOP": "Hyprland",
        }
        entries = apps.load_entries(env=env, app_dirs=[self.apps_dir])
        by_id = {entry.desktop_id: entry for entry in entries}
        packages = by_id["peel-settings-page-packages.desktop"]
        self.assertTrue(packages.search_only)
        self.assertEqual(packages.exec, "peel-settings --page packages")
        self.assertIn("packages", packages.keywords)
        self.assertIn("uninstall", packages.keywords)
        self.assertIn("settings", packages.keywords)

        ranked = apps.rank_entries(entries, "packages")
        self.assertEqual(
            ranked[0].desktop_id, "peel-settings-page-packages.desktop"
        )
        ranked = apps.rank_entries(entries, "uninstall packages")
        self.assertEqual(
            ranked[0].desktop_id, "peel-settings-page-packages.desktop"
        )
        # Every catalog page has searchable keywords tied to its entry.
        for page in SETTINGS_PAGES:
            terms = page_search_terms(page)
            self.assertIn(page.key, terms)
            self.assertIn("peel", terms)


class SettingsSearchDeepLinkTests(unittest.TestCase):
    def test_parse_page_args_supports_separate_and_equals_forms(self) -> None:
        self.assertEqual(
            parse_page_args(["--page", "packages"]), ("packages", None)
        )
        self.assertEqual(
            parse_page_args(["--page=packages", "--subtab=manage"]),
            ("packages", "manage"),
        )
        self.assertEqual(
            parse_page_args(["--subtab", "updates", "--page", "packages"]),
            ("packages", "updates"),
        )
        self.assertEqual(parse_page_args(["--other"]), (None, None))

    def test_validate_page_target(self) -> None:
        self.assertIsNone(validate_page_target(None, None))
        self.assertIsNone(validate_page_target("packages", None))
        self.assertIsNone(validate_page_target("packages", "manage"))
        self.assertIn("requires --page", validate_page_target(None, "manage"))
        self.assertIn("unknown settings page", validate_page_target("nope"))
        self.assertIn(
            "unknown subtab", validate_page_target("mango", "manage")
        )
        self.assertIn("no subtabs", validate_page_target("wallpaper", "manage"))
        self.assertIn("no subtabs", validate_page_target("launcher", "x"))

    def test_peel_settings_cli_forwards_page_flags(self) -> None:
        argv = peel_cli._settings_argv(
            "/tmp/settings.json",
            page="packages",
            subtab="manage",
        )
        self.assertIn("--page", argv)
        self.assertEqual(argv[argv.index("--page") + 1], "packages")
        self.assertEqual(argv[argv.index("--subtab") + 1], "manage")

        with mock.patch.object(
            peel_cli, "_run_settings", return_value=5
        ) as run:
            code = peel_cli.main(
                [
                    "settings",
                    "--settings",
                    "/tmp/settings.json",
                    "--page",
                    "packages",
                    "--subtab",
                    "manage",
                ]
            )
        self.assertEqual(code, 5)
        run.assert_called_once_with(
            "/tmp/settings.json",
            False,
            page="packages",
            subtab="manage",
        )


if __name__ == "__main__":
    unittest.main()


class SidebarCollapseTests(unittest.TestCase):
    def test_sidebar_sections_and_subtab_menus_toggle(self) -> None:
        from peelui.window_ui import _WindowUIMixin

        class TextEntry:
            def __init__(self):
                self.text = ""

            def get_text(self):
                return self.text

        class Stack:
            def get_visible_child_name(self):
                return "wallpaper"

        class Widget:
            def __init__(self):
                self.visible = True
                self.icon = None
                self.tooltip = None
                self.expanded = False
                self.text = ""

            def set_visible(self, value):
                self.visible = bool(value)

            def set_from_icon_name(self, value):
                self.icon = value

            def set_tooltip_text(self, value):
                self.tooltip = value

            def set_expanded(self, value, animate=True):
                self.expanded = bool(value)

        def make_entry(name, subtitle_names=(), section=None, current=False):
            button = Widget()
            container = Widget()
            arrow = Widget()
            toggle = Widget()
            revealer = Widget() if subtitle_names else None
            entry = {
                "name": name,
                "title": name.title(),
                "button": button,
                "label": Widget(),
                "arrow": arrow,
                "toggle": toggle if subtitle_names else None,
                "container": container,
                "section": section,
                "expanded_override": None,
                "page_visible": True,
                "revealer": revealer,
                "subtabs": [
                    {
                        "name": sub,
                        "title": sub.title(),
                        "button": Widget(),
                        "label": Widget(),
                    }
                    for sub in subtitle_names
                ],
            }
            return entry

        mixin = object.__new__(_WindowUIMixin)
        mixin.search_entry = TextEntry()
        mixin.stack = Stack()
        mixin._sidebar_empty_label = Widget()
        appearance = {
            "title": "Appearance",
            "heading": Widget(),
            "label": Widget(),
            "arrow": Widget(),
            "expanded": True,
            "entries": [],
        }
        desktop = {
            "title": "Desktop",
            "heading": Widget(),
            "label": Widget(),
            "arrow": Widget(),
            "expanded": True,
            "entries": [],
        }
        wallpaper = make_entry(
            "wallpaper", ("wallpaper", "colors"), appearance, current=True
        )
        theme = make_entry("theme", (), appearance)
        bar = make_entry("bar", ("layout", "modules"), desktop)
        appearance["entries"] = [wallpaper, theme]
        desktop["entries"] = [bar]
        mixin._sidebar_sections = [appearance, desktop]
        mixin._sidebar_pages = [wallpaper, theme, bar]
        mixin._search_index = {
            "wallpaper": {
                "title": "Wallpaper",
                "category": "Appearance",
                "subtabs": {
                    "wallpaper": "Wallpaper sync",
                    "colors": "Colors palette",
                },
            },
            "theme": {
                "title": "Theme",
                "category": "Appearance",
                "text": "Palette colors",
                "subtabs": {},
            },
            "bar": {
                "title": "Bar",
                "category": "Desktop",
                "subtabs": {"layout": "Layout", "modules": "Modules"},
            },
        }

        mixin._refresh_sidebar_filter()
        self.assertTrue(wallpaper["revealer"].expanded)
        self.assertFalse(bar["revealer"].expanded)
        self.assertEqual(wallpaper["arrow"].icon, "pan-down-symbolic")
        self.assertEqual(bar["arrow"].icon, "pan-end-symbolic")

        # Current page submenu collapses and expands manually.
        mixin._on_subtab_toggle_clicked(None, "wallpaper")
        self.assertFalse(wallpaper["revealer"].expanded)
        self.assertEqual(wallpaper["arrow"].icon, "pan-end-symbolic")
        mixin._on_subtab_toggle_clicked(None, "wallpaper")
        self.assertTrue(wallpaper["revealer"].expanded)

        # A non-current menu can be expanded independently.
        mixin._on_subtab_toggle_clicked(None, "bar")
        self.assertTrue(bar["revealer"].expanded)
        self.assertEqual(bar["arrow"].icon, "pan-down-symbolic")

        # Category sections collapse and expand their entries.
        mixin._on_sidebar_section_clicked(None, "Appearance")
        self.assertFalse(appearance["expanded"])
        self.assertEqual(appearance["arrow"].icon, "pan-end-symbolic")
        self.assertTrue(appearance["heading"].visible)
        self.assertFalse(wallpaper["container"].visible)
        self.assertFalse(theme["button"].visible)
        self.assertTrue(bar["container"].visible)
        mixin._on_sidebar_section_clicked(None, "Appearance")
        self.assertTrue(appearance["expanded"])
        self.assertTrue(wallpaper["container"].visible)
        self.assertTrue(theme["button"].visible)

        # Search temporarily reveals matches even in a collapsed section.
        mixin._on_sidebar_section_clicked(None, "Appearance")
        mixin.search_entry.text = "wallpaper"
        mixin._refresh_sidebar_filter()
        self.assertTrue(wallpaper["container"].visible)
        self.assertTrue(wallpaper["revealer"].visible)
        self.assertTrue(wallpaper["revealer"].expanded)
        self.assertFalse(theme["button"].visible)
        self.assertFalse(bar["container"].visible)
        mixin.search_entry.text = ""
        mixin._refresh_sidebar_filter()
        self.assertFalse(wallpaper["container"].visible)
        self.assertTrue(appearance["heading"].visible)

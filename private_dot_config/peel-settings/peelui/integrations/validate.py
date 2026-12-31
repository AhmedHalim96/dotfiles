"""Validate generated desktop outputs before applying them."""

from __future__ import annotations

import configparser
import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import gen_config as gen

from peelgen.generators.commands import (
    COMMANDS_CONFIG_FILE,
    COMMANDS_SECTIONS,
)
from peelgen.generators.starship import (
    is_peel_starship_config,
    starship_errors,
)
from peelgen.generators.zed import (
    THEME_FILE as ZED_THEME_FILE,
    zed_theme_errors,
)

from peelgen.modules import layout_errors

from ..common import run
from .bar_validation import _validate_eww_layout_windows
from .gtk_validation import _validate_gtk_theme
from .kvantum_validation import _validate_kvantum


REPO_DIR = Path(__file__).resolve().parents[2]


def validate_generated(
    dirs: gen.TargetDirs, settings: dict | None = None
) -> list[str]:
    errors: list[str] = []

    if settings is not None:
        for detail in layout_errors(settings):
            errors.append(f"Bar layout: {detail}")
        windows_file = dirs.eww / gen.WINDOWS_FILE
        if not windows_file.exists():
            errors.append("Bar layout: generated eww windows file is missing")
        else:
            try:
                windows_text = windows_file.read_text(encoding="utf-8")
            except OSError as exc:
                errors.append(f"Bar layout: cannot read generated eww windows: {exc}")
            else:
                errors.extend(
                    _validate_eww_layout_windows(settings, windows_text)
                )

    if settings is not None:
        overlay_config = dirs.bar / "config.json"
        overlay_style = dirs.bar / "style.css"
        overlay_unit = dirs.systemd_user / "peel-notify-ui.service"
        try:
            parsed_overlay = json.loads(
                overlay_config.read_text(encoding="utf-8")
            )
            if not isinstance(parsed_overlay, dict):
                raise ValueError("not a JSON object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            errors.append(
                f"Notification overlay: config.json is invalid: {exc}"
            )
        try:
            if not overlay_style.read_text(encoding="utf-8").strip():
                errors.append("Notification overlay: style.css is empty")
        except OSError as exc:
            errors.append(f"Notification overlay: style.css is missing: {exc}")
        try:
            unit_text = overlay_unit.read_text(encoding="utf-8")
            if (
                "ExecStart=" not in unit_text
                or "notifications/overlay.py" not in unit_text
            ):
                errors.append(
                    "Notification overlay: peel-notify-ui.service has no "
                    "valid ExecStart"
                )
        except OSError as exc:
            errors.append(
                f"Notification overlay: peel-notify-ui.service is missing: {exc}"
            )

    mango = shutil.which("mango")
    mango_config = dirs.mango / "config.conf"
    if mango and mango_config.exists():
        try:
            result = run([mango, "-p", "-c", str(mango_config)], timeout=12)
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip().splitlines()
                errors.append("Mango: " + (detail[-1] if detail else "config check failed"))
        except subprocess.TimeoutExpired:
            errors.append("Mango: config check timed out")

    fuzzel = shutil.which("fuzzel")
    fuzzel_config = dirs.fuzzel / "fuzzel.ini"
    if fuzzel and fuzzel_config.exists():
        try:
            result = run(
                [fuzzel, "--check-config", "--config", str(fuzzel_config)], timeout=12
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip().splitlines()
                errors.append("fuzzel: " + (detail[-1] if detail else "config check failed"))
        except subprocess.TimeoutExpired:
            errors.append("fuzzel: config check timed out")

    strata_theme = dirs.strata / "themes/peel.toml"
    if strata_theme.exists():
        try:
            tomllib.loads(strata_theme.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"Strata: {exc}")

    yazi_theme = dirs.yazi / "theme.toml"
    if yazi_theme.exists():
        try:
            tomllib.loads(yazi_theme.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"Yazi: {exc}")

    copyq_theme = dirs.copyq / "themes/peel.ini"
    if copyq_theme.exists():
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            with copyq_theme.open(encoding="utf-8") as handle:
                parser.read_file(handle)
            general = parser["General"] if parser.has_section("General") else {}
            for key in ("bg", "fg", "sel_bg", "sel_fg"):
                if not (general.get(key) or "").strip().strip('"'):
                    errors.append(f"CopyQ: missing {key} in themes/peel.ini")
        except (OSError, configparser.Error) as exc:
            errors.append(f"CopyQ: {exc}")

    if dirs.floorp is not None:
        floorp_settings = ((settings or {}).get("apps") or {}).get("floorp") or {}
        floorp_enabled = bool(floorp_settings.get("enabled", True))
        pages_enabled = bool(floorp_enabled and floorp_settings.get("pages", True))
        for name in ("peel-theme.css", "userChrome.css", "peel-pages.css"):
            path = dirs.floorp / "chrome" / name
            if path.exists() and not path.read_text(encoding="utf-8").strip():
                errors.append(f"Floorp: {name} is empty")
        user_chrome = dirs.floorp / "chrome/userChrome.css"
        if (settings is None or floorp_enabled) and user_chrome.exists():
            if "peel-theme.css" not in user_chrome.read_text(encoding="utf-8"):
                errors.append("Floorp: userChrome.css does not import peel-theme.css")
        if settings is not None and pages_enabled:
            pages_css = dirs.floorp / "chrome/peel-pages.css"
            user_content = dirs.floorp / "chrome/userContent.css"
            if not pages_css.exists():
                errors.append("Floorp: peel-pages.css is missing")
            else:
                pages_text = pages_css.read_text(encoding="utf-8")
                if "--peel-page-active" not in pages_text:
                    errors.append(
                        "Floorp: peel-pages.css has no page-theme palette variables"
                    )
                if "@-moz-document" not in pages_text:
                    errors.append("Floorp: peel-pages.css has no document scope")
            if not user_content.exists():
                errors.append("Floorp: userContent.css is missing")
            elif "peel-pages.css" not in user_content.read_text(encoding="utf-8"):
                errors.append("Floorp: userContent.css does not import peel-pages.css")
            extension_status = gen.floorp_extension_status(dirs.floorp)
            if extension_status == "pending":
                errors.append(
                    "Floorp: page-theme extension is not registered; open and "
                    "close Floorp once, then Apply again"
                )

    swaync_config = dirs.swaync / "config.json"
    if swaync_config.exists():
        try:
            json.loads(swaync_config.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"SwayNC: {exc}")

    if dirs.starship.exists():
        try:
            starship_text = dirs.starship.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"Starship: {exc}")
        else:
            starship_enabled = (
                True
                if settings is None
                else bool(
                    ((settings.get("apps") or {}).get("starship") or {}).get(
                        "enabled", True
                    )
                )
            )
            if starship_enabled or is_peel_starship_config(starship_text):
                errors.extend(starship_errors(starship_text))

    zed_theme_file = dirs.zed / "themes" / ZED_THEME_FILE
    if zed_theme_file.exists():
        try:
            zed_text = zed_theme_file.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"Zed: {exc}")
        else:
            errors.extend(zed_theme_errors(zed_text))

    luac = shutil.which("luac")
    if luac:
        for label, path in (
            ("Neovim", dirs.nvim / "colors/peel.lua"),
            ("Neovim loader", dirs.nvim / "plugin/peel-theme.lua"),
        ):
            if not path.exists():
                continue
            try:
                result = run([luac, "-p", str(path)], timeout=8)
            except subprocess.TimeoutExpired:
                errors.append(f"{label}: syntax check timed out")
                continue
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip().splitlines()
                errors.append(f"{label}: " + (detail[-1] if detail else "syntax error"))

    gtklock_config = dirs.gtklock / "config.ini"
    if gtklock_config.exists():
        parser = configparser.ConfigParser(interpolation=None)
        try:
            with gtklock_config.open(encoding="utf-8") as handle:
                parser.read_file(handle)
            main = parser["main"] if parser.has_section("main") else {}
            style = (main.get("style") or "").strip()
            if not style:
                errors.append("gtklock: missing style in config.ini")
            elif not Path(style).is_file():
                errors.append(f"gtklock: style file does not exist: {style}")
            else:
                css = Path(style).read_text(encoding="utf-8")
                if "Generated by Peel Settings" not in css[:256]:
                    errors.append("gtklock: style.css is not a Peel file")
                for match in re.finditer(r'url\("([^"]+)"\)', css):
                    if not Path(match.group(1)).is_file():
                        errors.append(
                            f"gtklock: background image does not exist: {match.group(1)}"
                        )
        except (OSError, configparser.Error) as exc:
            errors.append(f"gtklock: {exc}")

    dock_config = dirs.dock / "config.json"
    dock_theme = dirs.dock / "theme.css"
    dock_service = dirs.systemd_user / "peel-dock.service"
    try:
        if not dock_config.is_file():
            errors.append("Dock: config.json is missing")
        else:
            dock_data = json.loads(dock_config.read_text(encoding="utf-8"))
            if not isinstance(dock_data, dict) or not isinstance(
                dock_data.get("items"), list
            ):
                errors.append("Dock: config.json is invalid")
            elif settings is not None:
                dock_settings = settings.get("dock") or {}
                for key in (
                    "monitor",
                    "icon_size",
                    "autohide",
                    "reveal_delay",
                    "hide_delay",
                    "reveal_zone",
                    "opacity",
                    "magnify",
                    "magnify_scale",
                    "running_dots",
                    "show_clients",
                    "show_previews",
                    "items",
                ):
                    if key in dock_settings and dock_data.get(key) != dock_settings[key]:
                        errors.append(f"Dock: config.json {key} does not match settings")
                        break
        if not dock_theme.is_file():
            errors.append("Dock: theme.css is missing")
        else:
            dock_css = dock_theme.read_text(encoding="utf-8")
            for token in ("dock_background", "dock_border", "dock_indicator"):
                if f"@define-color {token}" not in dock_css:
                    errors.append(f"Dock: theme.css is missing {token}")
                    break
        if not dock_service.is_file():
            errors.append("Dock: peel-dock.service is missing")
        else:
            unit_text = dock_service.read_text(encoding="utf-8")
            if "peel-dock/peel_dock.py" not in unit_text or "ExecStart=" not in unit_text:
                errors.append("Dock: peel-dock.service has no valid ExecStart")
        daemon_path = REPO_DIR / "peel-dock/peel_dock.py"
        if not daemon_path.is_file():
            errors.append("Dock: peel_dock.py is missing")
        app_path = REPO_DIR / "peel-dock/peeldock/app.py"
        if not app_path.is_file():
            errors.append("Dock: peeldock/app.py is missing")
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Dock: {exc}")

    stage = dirs.runtime / "system"
    sddm_conf = stage / "sddm/peel.conf"
    sddm_metadata = stage / "sddm/metadata.desktop"
    if sddm_conf.exists():
        parser = configparser.ConfigParser(interpolation=None)
        try:
            with sddm_conf.open(encoding="utf-8") as handle:
                parser.read_file(handle)
            if not parser.has_section("General"):
                errors.append("SDDM: peel.conf is missing [General]")
            else:
                general = parser["General"]
                for key in (
                    "Background",
                    "BackgroundColor",
                    "TimeTextColor",
                    "LoginFieldBackgroundColor",
                    "LoginButtonBackgroundColor",
                    "HighlightBackgroundColor",
                ):
                    if key not in general:
                        errors.append(f"SDDM: peel.conf is missing {key}")
                background = general.get("Background", "").strip('"')
                if background and not (stage / "sddm/background.jpg").is_file():
                    errors.append("SDDM: staged background.jpg is missing")
        except (OSError, configparser.Error) as exc:
            errors.append(f"SDDM: {exc}")
    if sddm_metadata.exists():
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string("[root]\n" + sddm_metadata.read_text(encoding="utf-8"))
            meta = parser["SddmGreeterTheme"]
            if meta.get("ConfigFile") != "Themes/peel.conf":
                errors.append("SDDM: metadata.desktop ConfigFile mismatch")
            if meta.get("MainScript") != "Main.qml":
                errors.append("SDDM: metadata.desktop MainScript mismatch")
        except (OSError, configparser.Error) as exc:
            errors.append(f"SDDM metadata: {exc}")

    limine_keys = stage / "limine/keys.conf"
    if limine_keys.exists():
        for number, raw_line in enumerate(
            limine_keys.read_text(encoding="utf-8").splitlines(), start=1
        ):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" not in line:
                errors.append(f"Limine: keys.conf line {number} has no ':'")
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            if key in (
                "INTERFACE_BRANDING_COLOUR",
                "INTERFACE_HELP_COLOUR",
                "INTERFACE_HELP_COLOUR_BRIGHT",
                "TERM_FOREGROUND",
            ):
                if not re.fullmatch(r"[0-9a-fA-F]{6}", value):
                    errors.append(f"Limine: {key} is not RRGGBB")
            elif key == "TERM_BACKGROUND":
                if not re.fullmatch(r"[0-9a-fA-F]{8}", value):
                    errors.append("Limine: TERM_BACKGROUND is not TTRRGGBB")

    try:
        _validate_gtk_theme(dirs, settings, errors)
    except Exception as exc:  # noqa: BLE001 - report validator failures cleanly
        errors.append(f"GTK: validation failed: {exc}")

    try:
        _validate_kvantum(dirs, settings, errors)
    except Exception as exc:  # noqa: BLE001 - report validator failures cleanly
        errors.append(f"Kvantum: validation failed: {exc}")

    commands_config = dirs.peel / COMMANDS_CONFIG_FILE
    if not commands_config.is_file():
        errors.append("Tools: config.toml is missing")
    else:
        try:
            parsed_commands = tomllib.loads(
                commands_config.read_text(encoding="utf-8")
            )
        except (OSError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"Tools: {exc}")
        else:
            expected_sections = (settings or {}).get("commands") or {}
            for section in COMMANDS_SECTIONS:
                actual = parsed_commands.get(section)
                if not isinstance(actual, dict):
                    errors.append(
                        f"Tools: config.toml is missing [{section}]"
                    )
                    continue
                expected = expected_sections.get(section)
                if isinstance(expected, dict) and actual != expected:
                    errors.append(
                        f"Tools: config.toml [{section}] does not match settings"
                    )

    return errors

"""Reload/apply helpers for Mango, Strata, SwayNC, CopyQ and GTK."""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
import time
import tomllib
from pathlib import Path

import gen_config as gen

from .common import process_running, run

# ---------------------------------------------------------------------------
# Mango / Strata / GTK
# ---------------------------------------------------------------------------

def qbittorrent_running() -> bool:
    return process_running("qbittorrent")


def apply_qbittorrent_theme(dirs: gen.TargetDirs) -> str:
    """Check generated qBittorrent bundle; return 'live' if not running or 'saved' if running."""
    theme = gen.qbittorrent_path(dirs)
    if not theme.is_file():
        return ""
    return "saved" if qbittorrent_running() else "live"

def reload_mango() -> bool:
    mmsg = shutil.which("mmsg")
    if not mmsg:
        return False
    try:
        result = run([mmsg, "dispatch", "reload_config"], timeout=10)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0




def restart_strata() -> bool:
    if not process_running("strata"):
        return False
    strata = shutil.which("strata")
    if not strata:
        return False
    try:
        run(["pkill", "-x", "strata"], timeout=6)
        for _ in range(30):
            if not process_running("strata"):
                break
            time.sleep(0.1)
        subprocess.Popen(
            [strata, "--gapplication-service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def reload_swaync() -> bool:
    client = shutil.which("swaync-client")
    if not client or not process_running("swaync"):
        return False
    ok = True
    for flag in ("--reload-css", "--reload-config"):
        try:
            result = run([client, flag], timeout=8)
        except subprocess.TimeoutExpired:
            ok = False
            continue
        ok = ok and result.returncode == 0
    return ok


def floorp_running() -> bool:
    return process_running("floorp")


def copyq_running() -> bool:
    return process_running("copyq")


def neovim_running() -> bool:
    return process_running("nvim")


def system_sync_installed() -> bool:
    """Whether the one-time root helper and its path unit are installed."""
    helper = Path("/usr/local/lib/peel-settings/peel-system-sync")
    unit = Path("/etc/systemd/system/peel-system-sync.path")
    return helper.is_file() and unit.is_file()


def system_sync_status() -> dict:
    """Read the helper's last-run report, if it has run yet."""
    status = Path("/var/lib/peel-settings/system-sync.json")
    try:
        data = json.loads(status.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def apply_gtklock(dirs: gen.TargetDirs, enabled: bool) -> str:
    """Enable/disable the logind lock bridge; return a short status."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return ""
    unit = dirs.systemd_user / "peel-lock.service"
    if enabled:
        if not unit.is_file():
            return ""
        run([systemctl, "--user", "daemon-reload"], timeout=15)
        result = run(
            [systemctl, "--user", "enable", "--now", "peel-lock.service"], timeout=20
        )
        if result.returncode != 0:
            return ""
        run([systemctl, "--user", "restart", "peel-lock.service"], timeout=20)
        return "live"

    run([systemctl, "--user", "disable", "--now", "peel-lock.service"], timeout=20)
    run([systemctl, "--user", "stop", "peel-lock.service"], timeout=20)
    run([systemctl, "--user", "daemon-reload"], timeout=15)
    return "removed"


def neovim_servers() -> list[Path]:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    base = Path(runtime)
    if not base.is_dir():
        return []
    return sorted(path for path in base.glob("nvim.*") if path.is_socket())


def apply_neovim_theme(dirs: gen.TargetDirs) -> str:
    """Apply the colorscheme to listening Neovim instances; return live or saved."""
    colors = dirs.nvim / "colors/peel.lua"
    if not colors.is_file():
        return ""
    nvim = shutil.which("nvim")
    if not nvim:
        return ""

    applied = 0
    for server in neovim_servers():
        try:
            result = run(
                [
                    nvim,
                    "--server",
                    str(server),
                    "--remote-expr",
                    "execute('colorscheme peel')",
                ],
                timeout=6,
            )
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 0:
            applied += 1
    return "live" if applied else "saved"


def _backup_copyq_conf(config: Path) -> None:
    backup = config.with_name(config.name + ".peel-backup")
    if config.exists() and not backup.exists():
        try:
            shutil.copy2(config, backup)
        except OSError:
            pass


def _patch_copyq_conf(dirs: gen.TargetDirs) -> bool:
    """Replace only the [Theme] section of copyq.conf, leaving everything else."""
    config = dirs.copyq / "copyq.conf"
    theme = dirs.copyq / "themes/peel.ini"
    values = gen.copyq_theme_values(theme)
    if not values:
        return False
    try:
        text = config.read_text(encoding="utf-8")
    except OSError:
        text = ""

    blocks: list[tuple[str | None, list[str]]] = []
    name: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if name is not None or body:
                blocks.append((name, body))
            name, body = stripped[1:-1], []
        else:
            body.append(line)
    if name is not None or body:
        blocks.append((name, body))

    theme_lines = [
        f"{key}={gen.copyq_ini_value(value)}" for key, value in sorted(values.items())
    ]
    out: list[str] = []
    written = False
    for block_name, block_body in blocks:
        if block_name == "Theme":
            if out and out[-1].strip():
                out.append("")
            out.append("[Theme]")
            out.extend(theme_lines)
            written = True
        elif block_name is None:
            out.extend(block_body)
        else:
            if out and out[-1].strip():
                out.append("")
            out.append(f"[{block_name}]")
            out.extend(block_body)
    if not written:
        if out and out[-1].strip():
            out.append("")
        out.append("[Theme]")
        out.extend(theme_lines)

    _backup_copyq_conf(config)
    gen.atomic_write(config, "\n".join(out).rstrip() + "\n")
    return True


def apply_copyq_theme(dirs: gen.TargetDirs) -> str:
    """Apply the generated theme; return 'live', 'saved', or '' on failure."""
    theme = dirs.copyq / "themes/peel.ini"
    if not theme.is_file():
        return ""
    copyq = shutil.which("copyq")
    if copyq_running():
        if not copyq:
            return ""
        _backup_copyq_conf(dirs.copyq / "copyq.conf")
        try:
            result = run(
                [copyq, "eval", f"loadTheme({json.dumps(str(theme))})"], timeout=12
            )
        except subprocess.TimeoutExpired:
            return ""
        if result.returncode != 0:
            return ""
        return "live"
    if _patch_copyq_conf(dirs):
        return "saved"
    return ""


def _update_ini(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = "[Settings]\n"
    if not path.with_name(path.name + ".peel-backup").exists():
        try:
            path.with_name(path.name + ".peel-backup").write_text(text, encoding="utf-8")
        except OSError:
            pass

    lines = text.splitlines()
    seen = set()
    for index, line in enumerate(lines):
        stripped = line.strip()
        for key, value in values.items():
            if stripped.startswith(key + "="):
                lines[index] = f"{key}={value}"
                seen.add(key)
    missing = [f"{key}={value}" for key, value in values.items() if key not in seen]
    if missing:
        if not any(line.strip() == "[Settings]" for line in lines):
            lines.insert(0, "[Settings]")
        lines.extend(missing)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def apply_gtk(settings: dict) -> None:
    gtk = settings["apps"]["gtk"]
    values = {
        "gtk-theme-name": gtk["theme"],
        "gtk-icon-theme-name": gtk["icon_theme"],
        "gtk-font-name": gtk["font"],
        "gtk-application-prefer-dark-theme": "1" if gtk["dark"] else "0",
    }
    for version in ("gtk-3.0", "gtk-4.0"):
        _update_ini(Path.home() / ".config" / version / "settings.ini", values)

    gsettings = shutil.which("gsettings")
    if not gsettings:
        return
    commands = [
        ("gtk-theme", gtk["theme"]),
        ("icon-theme", gtk["icon_theme"]),
        ("font-name", gtk["font"]),
        ("color-scheme", "prefer-dark" if gtk["dark"] else "default"),
    ]
    for key, value in commands:
        try:
            run([gsettings, "set", "org.gnome.desktop.interface", key, value], timeout=6)
        except subprocess.TimeoutExpired:
            pass


def validate_generated(dirs: gen.TargetDirs) -> list[str]:
    errors: list[str] = []

    qb_theme = gen.qbittorrent_path(dirs)
    if qb_theme.exists():
            try:
                if qb_theme.stat().st_size == 0:
                    errors.append("qBittorrent: peel.qbtheme is empty")
            except OSError as exc:
                errors.append(f"qBittorrent: {exc}")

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
        for name in ("peel-theme.css", "userChrome.css"):
            path = dirs.floorp / "chrome" / name
            if path.exists() and not path.read_text(encoding="utf-8").strip():
                errors.append(f"Floorp: {name} is empty")
        user_chrome = dirs.floorp / "chrome/userChrome.css"
        if user_chrome.exists() and "peel-theme.css" not in user_chrome.read_text(
            encoding="utf-8"
        ):
            errors.append("Floorp: userChrome.css does not import peel-theme.css")

    swaync_config = dirs.swaync / "config.json"
    if swaync_config.exists():
        try:
            json.loads(swaync_config.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"SwayNC: {exc}")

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

    return errors

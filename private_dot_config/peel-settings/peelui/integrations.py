"""Reload/apply helpers for Mango, Strata, SwayNC, CopyQ and GTK."""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gen_config as gen

from peelgen.modules import MODULE_SPECS, SLOTS, layout_errors

from .common import process_running, run

# ---------------------------------------------------------------------------
# Mango / Strata / GTK
# ---------------------------------------------------------------------------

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


DOCK_UNIT = "peel-dock.service"


def _dock_active(systemctl: str | None = None) -> bool:
    systemctl = systemctl or shutil.which("systemctl")
    if not systemctl:
        return False
    try:
        return (
            run([systemctl, "--user", "is-active", "--quiet", DOCK_UNIT], timeout=8)
            .returncode
            == 0
        )
    except subprocess.TimeoutExpired:
        return False


def _signal_dock_hup(systemctl: str | None = None) -> bool:
    systemctl = systemctl or shutil.which("systemctl")
    if not systemctl:
        return False
    try:
        result = run(
            [systemctl, "--user", "show", "-p", "MainPID", "--value", DOCK_UNIT],
            timeout=8,
        )
        pid_text = result.stdout.strip()
        if result.returncode == 0 and pid_text.isdigit() and int(pid_text) > 1:
            os.kill(int(pid_text), signal.SIGHUP)
            return True
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        result = run(
            [
                systemctl,
                "--user",
                "kill",
                "--signal=SIGHUP",
                "--kill-whom=main",
                DOCK_UNIT,
            ],
            timeout=8,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        return False


def reload_dock() -> bool:
    """Reload the running dock's config and palette with SIGHUP."""
    systemctl = shutil.which("systemctl")
    if not systemctl or not _dock_active(systemctl):
        return False
    if _signal_dock_hup(systemctl):
        time.sleep(0.15)
        if _dock_active(systemctl):
            return True
    try:
        result = run([systemctl, "--user", "restart", DOCK_UNIT], timeout=20)
    except subprocess.TimeoutExpired:
        return False
    if result.returncode != 0:
        return False
    time.sleep(0.15)
    return _dock_active(systemctl)


def apply_dock(dirs: gen.TargetDirs, enabled: bool) -> str:
    """Enable/start or disable/stop the Peel dock service."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return "saved"
    if enabled:
        if not (dirs.systemd_user / DOCK_UNIT).is_file():
            return "saved"
        try:
            run([systemctl, "--user", "daemon-reload"], timeout=15)
        except subprocess.TimeoutExpired:
            pass
        try:
            run([systemctl, "--user", "enable", DOCK_UNIT], timeout=15)
        except subprocess.TimeoutExpired:
            pass
        if _dock_active(systemctl):
            if _signal_dock_hup(systemctl):
                time.sleep(0.15)
                if _dock_active(systemctl):
                    return "live"
            try:
                run([systemctl, "--user", "restart", DOCK_UNIT], timeout=20)
            except subprocess.TimeoutExpired:
                pass
        else:
            try:
                run([systemctl, "--user", "start", DOCK_UNIT], timeout=20)
            except subprocess.TimeoutExpired:
                pass
        time.sleep(0.15)
        return "live" if _dock_active(systemctl) else "saved"
    try:
        run([systemctl, "--user", "disable", "--now", DOCK_UNIT], timeout=20)
    except subprocess.TimeoutExpired:
        pass
    try:
        run([systemctl, "--user", "stop", DOCK_UNIT], timeout=20)
    except subprocess.TimeoutExpired:
        pass
    return "removed" if not _dock_active(systemctl) else "saved"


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


GNOME_ACCENTS = {
    "blue": "#3584e4",
    "teal": "#2190a4",
    "green": "#3a944a",
    "yellow": "#c88800",
    "orange": "#ed5b00",
    "red": "#e62d42",
    "pink": "#d56199",
    "purple": "#9141ac",
    "slate": "#6f8396",
}


def nearest_gnome_accent(primary: str) -> str:
    """Pick the gsettings accent-color enum closest to the palette primary."""
    hue, saturation, lightness = gen.hex_to_hsl(primary)
    best_name = "blue"
    best_score = float("inf")
    for name, reference in GNOME_ACCENTS.items():
        ref_hue, ref_sat, ref_light = gen.hex_to_hsl(reference)
        hue_diff = abs(((hue - ref_hue + 180.0) % 360.0) - 180.0)
        score = (
            (hue_diff / 180.0) * saturation
            + abs(saturation - ref_sat) * 0.35
            + abs(lightness - ref_light) * 0.10
        )
        if score < best_score:
            best_score = score
            best_name = name
    return best_name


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
        ("accent-color", nearest_gnome_accent(settings["colors"]["primary"])),
    ]
    for key, value in commands:
        try:
            run([gsettings, "set", "org.gnome.desktop.interface", key, value], timeout=6)
        except subprocess.TimeoutExpired:
            pass


GTK_CSS_PARSER = r"""
import sys
version = sys.argv[1]
paths = sys.argv[2:]
import gi
gi.require_version("Gtk", version)
from gi.repository import Gtk
failed = False
for path in paths:
    provider = Gtk.CssProvider()
    try:
        provider.load_from_path(path)
    except Exception as exc:
        sys.stderr.write(
            "CSS_ERROR " + path + "\t" + type(exc).__name__ + ": " + str(exc) + "\n"
        )
        failed = True
if failed:
    sys.exit(1)
"""

GTK_URL_RE = re.compile(r'url\("([^"]+)"\)')
GTK_DEFINE_RE = re.compile(r"@define-color\s+([A-Za-z0-9_-]+)\s+([^;]+);")
GTK_RGB_RE = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})"
    r"(?:\s*,\s*([0-9.]+))?\s*\)"
)

CORE_CONTRAST_PAIRS = [
    ("text", "surface", 4.5),
    ("muted", "surface", 4.5),
    ("accent", "surface_alt", 4.5),
    ("on_accent", "accent", 4.5),
    ("link", "surface", 4.5),
    ("success", "surface", 4.5),
    ("warning", "surface", 4.5),
    ("error", "surface", 4.5),
    ("info", "surface", 4.5),
]

OVERRIDE_CONTRAST_PAIRS = [
    ("window_fg_color", "window_bg_color"),
    ("view_fg_color", "view_bg_color"),
    ("headerbar_fg_color", "headerbar_bg_color"),
    ("sidebar_fg_color", "sidebar_bg_color"),
    ("secondary_sidebar_fg_color", "secondary_sidebar_bg_color"),
    ("card_fg_color", "card_bg_color"),
    ("dialog_fg_color", "dialog_bg_color"),
    ("popover_fg_color", "popover_bg_color"),
    ("thumbnail_fg_color", "thumbnail_bg_color"),
    ("accent_fg_color", "accent_bg_color"),
    ("destructive_fg_color", "destructive_bg_color"),
    ("success_fg_color", "success_bg_color"),
    ("warning_fg_color", "warning_bg_color"),
    ("error_fg_color", "error_bg_color"),
    ("accent_color", "window_bg_color"),
    ("success_color", "window_bg_color"),
    ("warning_color", "window_bg_color"),
    ("error_color", "window_bg_color"),
    ("theme_fg_color", "theme_bg_color"),
    ("theme_selected_fg_color", "theme_selected_bg_color"),
]


def _gtk_parse_css_files(paths: list[Path], version: str) -> list[str]:
    files = [path for path in paths if path.is_file()]
    if not files:
        return []
    try:
        result = run(
            [sys.executable, "-c", GTK_CSS_PARSER, version, *map(str, files)],
            timeout=40,
        )
    except subprocess.TimeoutExpired:
        names = ", ".join(path.name for path in files)
        return [f"GTK {version}: CSS parser timed out on {names}"]

    errors: list[str] = []
    seen: set[str] = set()

    def add(message: str) -> None:
        if message not in seen:
            errors.append(message)
            seen.add(message)

    for raw_line in (result.stderr or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("CSS_ERROR "):
            path_text, _, detail = line[len("CSS_ERROR ") :].partition("\t")
            add(
                f"GTK {version}: invalid CSS in {Path(path_text).name}: "
                f"{detail[:180]}"
            )
        elif (
            "Theme parser error" in line
            or "Theme parser warning" in line
            or "Failed to import" in line
        ):
            detail = line.split("Theme parser", 1)[-1].strip()
            add(f"GTK {version}: CSS parse error: {detail[:220]}")

    if result.returncode != 0 and not errors:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        names = ", ".join(path.name for path in files)
        add(
            f"GTK {version}: invalid CSS in {names}: "
            + (detail[-1][:180] if detail else "CSS parser failed")
        )
    return errors


def _solid_css_color(value: str) -> str | None:
    text = value.strip().lower()
    if re.fullmatch(r"#[0-9a-f]{6}", text):
        return text
    match = GTK_RGB_RE.fullmatch(text)
    if match:
        red, green, blue = (int(match.group(i)) for i in (1, 2, 3))
        alpha = float(match.group(4)) if match.group(4) is not None else 1.0
        if alpha >= 0.999:
            return f"#{red:02x}{green:02x}{blue:02x}"
    return None


def _validate_gtk_theme(
    dirs: gen.TargetDirs, settings: dict | None, errors: list[str]
) -> None:
    theme_dir = gen.gtk_theme_dir(dirs)
    overrides = gen.gtk_overrides_path(dirs)
    theme_present = theme_dir.exists() or theme_dir.is_symlink()
    if settings is None:
        generate = True
    else:
        generate = bool(
            ((settings.get("apps") or {}).get("gtk") or {}).get(
                "generate", True
            )
        )
    check_theme = theme_present and generate
    if generate and not theme_present:
        errors.append("GTK: Peel-Dark theme directory is missing")
    parse_paths: dict[int, list[Path]] = {3: [], 4: []}

    if check_theme:
        if not theme_dir.is_dir() or theme_dir.is_symlink() or not (
            theme_dir / ".peel-generated"
        ).is_file():
            errors.append("GTK: Peel-Dark theme directory is not generated by Peel")
        else:
            active_settings = settings
            if active_settings is None:
                active_settings = gen.load_settings(gen.DEFAULT_SETTINGS)
            palette = gen.gtk_palette(active_settings)
            for version, folder in ((3, "gtk-3.0"), (4, "gtk-4.0")):
                for filename in ("gtk.css", "gtk-dark.css"):
                    css_path = theme_dir / folder / filename
                    if not css_path.is_file():
                        errors.append(f"GTK {version}: missing {folder}/{filename}")
                        continue
                    try:
                        css = css_path.read_text(encoding="utf-8")
                    except OSError as exc:
                        errors.append(f"GTK {version}: cannot read {css_path.name}: {exc}")
                        continue
                    if "Generated by Peel Settings" not in css[:256]:
                        errors.append(
                            f"GTK {version}: {folder}/{filename} is not a Peel file"
                        )
                    for detail in gen.gtk_selected_contrast_errors(css, palette):
                        errors.append(f"GTK {version}: {detail}")
                    missing = 0
                    for match in GTK_URL_RE.finditer(css):
                        reference = match.group(1)
                        if "://" in reference or reference.startswith("data:"):
                            continue
                        target = (css_path.parent / reference).resolve()
                        if not target.is_file():
                            missing += 1
                            if missing <= 4:
                                errors.append(
                                    f"GTK {version}: missing asset {reference}"
                                )
                    if missing > 4:
                        errors.append(f"GTK {version}: {missing} missing assets")
                    parse_paths[version].append(css_path)

            for foreground, background, minimum in CORE_CONTRAST_PAIRS:
                ratio = gen.contrast_ratio(palette[foreground], palette[background])
                if ratio < minimum:
                    errors.append(
                        f"GTK palette: {foreground} on {background} contrast "
                        f"{ratio:.2f} < {minimum}"
                    )

    if overrides.is_file():
        parse_paths[4].append(overrides)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = {
            version: pool.submit(
                _gtk_parse_css_files, parse_paths[version], f"{version}.0"
            )
            for version in (3, 4)
        }
        for version in (3, 4):
            errors.extend(pending[version].result())

    if not overrides.is_file():
        errors.append("GTK: ~/.config/gtk-4.0/peel-gtk.css is missing")
        return
    try:
        override_text = overrides.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"GTK: cannot read peel-gtk.css: {exc}")
        return
    if "Generated by Peel Settings" not in override_text[:256]:
        errors.append("GTK: peel-gtk.css is not a Peel file")
    if not generate:
        return
    colors: dict[str, str] = {}
    for match in GTK_DEFINE_RE.finditer(override_text):
        solid = _solid_css_color(match.group(2))
        if solid is not None:
            colors[match.group(1)] = solid
    if "accent_bg_color" not in colors:
        errors.append("GTK: peel-gtk.css is missing the libadwaita palette")
        return
    for foreground, background in OVERRIDE_CONTRAST_PAIRS:
        if foreground not in colors or background not in colors:
            errors.append(f"GTK: peel-gtk.css is missing {foreground}/{background}")
            continue
        ratio = gen.contrast_ratio(colors[foreground], colors[background])
        if ratio < 4.5:
            errors.append(
                f"GTK libadwaita: {foreground} on {background} contrast "
                f"{ratio:.2f} < 4.5"
            )


KVANTUM_REQUIRED_GENERAL_COLORS = (
    "window.color",
    "base.color",
    "alt.base.color",
    "button.color",
    "light.color",
    "mid.light.color",
    "dark.color",
    "mid.color",
    "highlight.color",
    "inactive.highlight.color",
    "text.color",
    "window.text.color",
    "button.text.color",
    "disabled.text.color",
    "tooltip.text.color",
    "highlight.text.color",
    "link.color",
    "link.visited.color",
    "progress.indicator.text.color",
)
KVANTUM_KVCONFIG_CONTRAST_PAIRS = (
    ("window.text.color", "window.color", 4.5),
    ("text.color", "base.color", 4.5),
    ("text.color", "alt.base.color", 4.5),
    ("button.text.color", "button.color", 4.5),
    ("highlight.text.color", "highlight.color", 4.5),
    ("disabled.text.color", "window.color", 3.0),
    ("link.color", "base.color", 4.5),
    ("link.visited.color", "base.color", 4.5),
)
KVANTUM_PALETTE_CONTRAST_PAIRS = (
    ("text", "window", 4.5),
    ("text", "base", 4.5),
    ("button_text", "button", 4.5),
    ("on_accent", "accent", 4.5),
    ("disabled", "window", 3.0),
    ("link", "base", 4.5),
    ("link_visited", "base", 4.5),
)
KVANTUM_BASE_SIGNATURE_COLORS = (
    "#cf54d0",
    "#6a58f0",
    "#5565ff",
    "#b74aff",
    "#242932",
    "#0f1115",
)


def _validate_kvantum(
    dirs: gen.TargetDirs, settings: dict | None, errors: list[str]
) -> None:
    theme_dir = gen.kvantum_theme_dir(dirs)
    selector = gen.kvantum_selector_path(dirs)
    active_settings = settings
    if active_settings is None:
        active_settings = gen.load_settings(gen.DEFAULT_SETTINGS)
    kvantum = ((active_settings.get("apps") or {}).get("kvantum")) or {}
    enabled = bool(kvantum.get("enabled", True))

    selector_theme: str | None = None
    if selector.exists():
        try:
            selector_theme = gen.read_kvantum_theme(
                selector.read_text(encoding="utf-8")
            )
        except OSError as exc:
            errors.append(f"Kvantum: cannot read kvantum.kvconfig: {exc}")

    marked = theme_dir.is_dir() and not theme_dir.is_symlink() and (
        theme_dir / ".peel-generated"
    ).is_file()
    if not enabled:
        if marked:
            errors.append(
                "Kvantum: generated Peel theme directory was not removed while disabled"
            )
        if selector_theme == gen.KVANTUM_THEME_NAME:
            errors.append("Kvantum: kvantum.kvconfig still selects Peel")
        return

    if not theme_dir.is_dir() or theme_dir.is_symlink():
        errors.append("Kvantum: Peel theme directory is missing")
    elif not marked:
        errors.append("Kvantum: Peel theme directory is not generated by Peel")
    else:
        try:
            marker = (theme_dir / ".peel-generated").read_text(encoding="utf-8")
            if "Generated by Peel Settings" not in marker[:256]:
                errors.append("Kvantum: .peel-generated is not a Peel marker")
        except OSError as exc:
            errors.append(f"Kvantum: cannot read .peel-generated: {exc}")

    if not selector.exists():
        errors.append("Kvantum: kvantum.kvconfig is missing")
    elif selector_theme != gen.KVANTUM_THEME_NAME:
        errors.append(
            f"Kvantum: kvantum.kvconfig does not select Peel "
            f"(found {selector_theme!r})"
        )

    kvconfig = theme_dir / "Peel.kvconfig"
    colors: dict[str, str] = {}
    if kvconfig.is_file():
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            with kvconfig.open(encoding="utf-8") as handle:
                parser.read_file(handle)
            if not parser.has_section("GeneralColors"):
                errors.append("Kvantum: Peel.kvconfig is missing [GeneralColors]")
            else:
                general = parser["GeneralColors"]
                for key in KVANTUM_REQUIRED_GENERAL_COLORS:
                    if key not in general:
                        errors.append(
                            f"Kvantum: Peel.kvconfig is missing {key} in [GeneralColors]"
                        )
                        continue
                    value = general[key].strip()
                    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                        errors.append(f"Kvantum: {key} is not #rrggbb: {value!r}")
                    else:
                        colors[key] = value.lower()
        except (OSError, configparser.Error) as exc:
            errors.append(f"Kvantum: Peel.kvconfig: {exc}")
        if colors:
            for foreground, background, minimum in KVANTUM_KVCONFIG_CONTRAST_PAIRS:
                if foreground not in colors or background not in colors:
                    continue
                ratio = gen.contrast_ratio(colors[foreground], colors[background])
                if ratio < minimum:
                    errors.append(
                        f"Kvantum: {foreground} on {background} contrast "
                        f"{ratio:.2f} < {minimum}"
                    )
    elif theme_dir.is_dir() and not theme_dir.is_symlink():
        errors.append("Kvantum: Peel.kvconfig is missing")

    palette = gen.kvantum_palette(active_settings)
    for foreground, background, minimum in KVANTUM_PALETTE_CONTRAST_PAIRS:
        ratio = gen.contrast_ratio(palette[foreground], palette[background])
        if ratio < minimum:
            errors.append(
                f"Kvantum palette: {foreground} on {background} contrast "
                f"{ratio:.2f} < {minimum}"
            )

    svg = theme_dir / "Peel.svg"
    if svg.is_file():
        try:
            data = svg.read_bytes()
            if not data.strip():
                errors.append("Kvantum: Peel.svg is empty")
            else:
                ET.fromstring(data)
        except (OSError, ET.ParseError) as exc:
            errors.append(f"Kvantum: Peel.svg: {exc}")
        else:
            svg_text = data.decode("utf-8", "replace").lower()
            palette_lower = {value.lower() for value in palette.values()}
            for role in ("window", "accent", "text", "on_accent"):
                value = palette[role].lower()
                if value not in svg_text:
                    errors.append(
                        f"Kvantum: Peel.svg is missing the {role} colour {value}"
                    )
            for old in KVANTUM_BASE_SIGNATURE_COLORS:
                if old not in palette_lower and old in svg_text:
                    errors.append(
                        f"Kvantum: Peel.svg still contains the LavandaDark colour {old}"
                    )
    elif theme_dir.is_dir() and not theme_dir.is_symlink():
        errors.append("Kvantum: Peel.svg is missing")


def _expected_module_call(spec) -> str:
    args: list[str] = []
    if "mon_name" in spec.args:
        args.append(":mon_name mon_name")
    if "mon_id" in spec.args:
        args.append(":mon_id mon_id")
    suffix = (" " + " ".join(args)) if args else ""
    return f"({spec.widget}{suffix})"


def _yuck_section(text: str, marker: str) -> str | None:
    start = text.find(marker)
    if start < 0:
        return None
    end = len(text)
    for next_marker in ("\n(defwidget ", "\n(defwindow "):
        position = text.find(next_marker, start + len(marker))
        if position >= 0:
            end = min(end, position)
    return text[start:end]


def _validate_eww_layout_windows(settings: dict, text: str) -> list[str]:
    errors: list[str] = []
    monitors = settings.get("monitors") or []
    window_count = text.count("(defwindow ")
    if window_count != len(monitors):
        errors.append(
            f"Bar layout: expected {len(monitors)} eww windows, found {window_count}"
        )
    for index, monitor in enumerate(monitors):
        name = str(monitor.get("name") or "")
        window = str(monitor.get("window") or "")
        layout = monitor.get("layout") if isinstance(monitor.get("layout"), dict) else {}
        widget_marker = f"(defwidget bar_layout_{index} "
        widget_block = _yuck_section(text, widget_marker)
        if widget_block is None:
            errors.append(
                f"Bar layout: bar_layout_{index} is missing from eww output"
            )
        else:
            tray = "(system_tray)"
            tray_count = widget_block.count(tray)
            tray_pos = widget_block.find(tray)
            if tray_count != 1:
                errors.append(
                    f"Bar layout: monitor {name or index} must include the system tray exactly once"
                )
            for slot in SLOTS:
                values = layout.get(slot) if isinstance(layout, dict) else []
                for key in values if isinstance(values, list) else []:
                    spec = MODULE_SPECS.get(key) if isinstance(key, str) else None
                    if spec is None:
                        continue
                    expected = _expected_module_call(spec)
                    if widget_block.count(expected) != 1:
                        errors.append(
                            f"Bar layout: monitor {name or index} module {key} "
                            f"is missing or has wrong generator arguments"
                        )
                    elif slot == "right" and tray_count == 1:
                        if widget_block.find(expected) > tray_pos:
                            errors.append(
                                f"Bar layout: monitor {name or index} module {key} "
                                "is placed after the fixed system tray"
                            )
        window_marker = f"(defwindow {window}"
        window_block = _yuck_section(text, window_marker)
        if window_block is None:
            errors.append(
                f"Bar layout: window {window or index} is missing from eww output"
            )
        elif (
            f"(bar_layout_{index} :mon_name " not in window_block
            or f":mon_id {monitor.get('id', '?')})" not in window_block
        ):
            errors.append(
                f"Bar layout: window {window or index} does not use bar_layout_{index} "
                "with its monitor id"
            )
        for other in range(len(monitors)):
            if other == index:
                continue
            if f"(bar_layout_{other} " in (window_block or ""):
                errors.append(
                    f"Bar layout: window {window or index} uses bar_layout_{other}"
                )
    return errors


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
                    "hide_delay",
                    "reveal_zone",
                    "magnify",
                    "magnify_scale",
                    "running_dots",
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
        daemon_path = Path(__file__).resolve().parents[1] / "peel-dock/peel_dock.py"
        if not daemon_path.is_file():
            errors.append("Dock: peel_dock.py is missing")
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

    return errors

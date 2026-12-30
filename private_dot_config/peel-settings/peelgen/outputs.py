"""Generated paths, backups, hand-written hooks and the write pipeline."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from .assets import render_target_wallpapers
from .common import BACKUP_DIR, CACHE_DIR, atomic_write, atomic_write_if_changed
from .generators.bar_gtk import (
    CONFIG_FILE as BAR_GTK_CONFIG_FILE,
    SERVICE_NAME as BAR_SERVICE_NAME,
    STYLE_FILE as BAR_GTK_STYLE_FILE,
    bar_config as bar_gtk_config,
    bar_service as bar_gtk_service,
    bar_style as bar_gtk_style,
)
from .generators.commands import COMMANDS_CONFIG_FILE, peel_commands_config
from .generators.displays import displays_conf
from .generators.copyq import copyq_theme
from .generators.dock import (
    CONFIG_FILE as DOCK_CONFIG_FILE,
    SERVICE_NAME as DOCK_SERVICE_NAME,
    THEME_FILE as DOCK_THEME_FILE,
    dock_config,
    dock_service,
    dock_theme,
)
from .generators.eww import (
    SETTINGS_FILE,
    TOKENS_FILE,
    WINDOWS_FILE,
    settings_yuck,
    tokens_scss,
    windows_yuck,
)
from .generators.floorp import floorp_css, floorp_pages_css
from .generators.launcher import (
    SERVICE_NAME as LAUNCHER_SERVICE_NAME,
    launcher_config,
    launcher_service,
    launcher_style,
)
from .generators.floorp_ext import extension_status as floorp_extension_status
from .generators.floorp_ext import write_extension as write_floorp_extension
from .generators.fuzzel import fuzzel_conf
from .generators.gtklock import gtklock_config, gtklock_service, gtklock_style
from .generators.gtk import (
    GTK_THEME_NAME,
    build_gtk_theme,
    gtk_overrides_css,
    gtk_theme_is_current,
)
from .generators.kitty import kitty_conf
from .generators.kvantum import (
    KVANTUM_FALLBACK_THEME,
    KVANTUM_THEME_NAME,
    build_kvantum_theme,
    kvantum_theme_is_current,
    read_kvantum_theme,
    set_kvantum_theme,
)
from .generators.limine import limine_keys
from .generators.mango import mango_conf
from .generators.notify import SERVICE_NAME as NOTIFY_SERVICE_NAME
from .generators.notify import UI_SERVICE_NAME as NOTIFY_UI_SERVICE_NAME
from .generators.notify import notify_service, notify_ui_service
from .generators.neovim import NEOVIM_LOADER, neovim_colorscheme
from .generators.sddm import sddm_metadata, sddm_theme_conf
from .generators.settings_search import (
    PAGE_KEY_PREFIX as SETTINGS_PAGE_KEY_PREFIX,
    settings_page_outputs,
    settings_page_paths,
    write_settings_page_entries,
)
from .generators.starship import (
    is_peel_starship_config,
    starship_config,
)
from .generators.strata import strata_theme
from .generators.swaync import (
    SWAYNC_BEGIN,
    SWAYNC_END,
    swaync_config,
    swaync_style_block,
)
from .generators.yazi import yazi_theme
from .generators.zed import (
    THEME_FILE as ZED_THEME_FILE,
    is_peel_zed_theme,
    zed_theme as zed_theme_content,
)
from .schema import TargetDirs, resolve_floorp, sanitize


def gtk_theme_dir(dirs: TargetDirs) -> Path:
    return dirs.themes / GTK_THEME_NAME


def gtk_overrides_path(dirs: TargetDirs) -> Path:
    return dirs.gtk4 / "peel-gtk.css"


def gtk_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {
        "gtk_theme": gtk_theme_dir(dirs),
        "gtk_overrides": gtk_overrides_path(dirs),
    }


def kvantum_theme_dir(dirs: TargetDirs) -> Path:
    return dirs.kvantum / KVANTUM_THEME_NAME


def kvantum_selector_path(dirs: TargetDirs) -> Path:
    return dirs.kvantum / "kvantum.kvconfig"


def kvantum_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {"kvantum_selector": kvantum_selector_path(dirs)}


def generated_paths(dirs: TargetDirs) -> dict[str, Path]:
    paths = {
        "eww_tokens": dirs.eww / TOKENS_FILE,
        "eww_settings": dirs.eww / SETTINGS_FILE,
        "eww_windows": dirs.eww / WINDOWS_FILE,
        # GTK bar outputs are always generated alongside eww so switching the
        # runtime never depends on regenerating the other backend.
        "bar_gtk_config": dirs.bar / BAR_GTK_CONFIG_FILE,
        "bar_gtk_style": dirs.bar / BAR_GTK_STYLE_FILE,
        "bar_service": dirs.systemd_user / BAR_SERVICE_NAME,
        "notify_service": dirs.systemd_user / NOTIFY_SERVICE_NAME,
        "notify_ui_service": dirs.systemd_user / NOTIFY_UI_SERVICE_NAME,
        "mango": dirs.mango / "conf.d/peel.conf",
        "mango_displays": dirs.mango / "conf.d/peel-displays.conf",
        "kitty": dirs.kitty / "peel-theme.conf",
        "fuzzel": dirs.fuzzel / "peel-theme.ini",
        "launcher_config": dirs.launcher / "config.json",
        "launcher_style": dirs.launcher / "style.css",
        "launcher_service": dirs.systemd_user / LAUNCHER_SERVICE_NAME,
        "strata": dirs.strata / "themes/peel.toml",
        "yazi": dirs.yazi / "theme.toml",
        "copyq": dirs.copyq / "themes/peel.ini",
        "gtk_overrides": gtk_overrides_path(dirs),
        "peel_commands": dirs.peel / COMMANDS_CONFIG_FILE,
        **settings_page_paths(dirs),
        **dock_paths(dirs),
    }
    if dirs.floorp is not None:
        paths["floorp_css"] = dirs.floorp / "chrome/peel-theme.css"
        paths["floorp_pages_css"] = dirs.floorp / "chrome/peel-pages.css"
    return paths


def dock_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {
        "dock_config": dirs.dock / DOCK_CONFIG_FILE,
        "dock_theme": dirs.dock / DOCK_THEME_FILE,
        "dock_service": dirs.systemd_user / DOCK_SERVICE_NAME,
    }


def swaync_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {
        "swaync_style": dirs.swaync / "style.css",
        "swaync_config": dirs.swaync / "config.json",
    }


def neovim_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {
        "nvim_colors": dirs.nvim / "colors/peel.lua",
        "nvim_loader": dirs.nvim / "plugin/peel-theme.lua",
    }


def zed_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {"zed_theme": dirs.zed / "themes" / ZED_THEME_FILE}


def starship_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {"starship": dirs.starship}


def gtklock_paths(dirs: TargetDirs) -> dict[str, Path]:
    return {
        "gtklock_config": dirs.gtklock / "config.ini",
        "gtklock_style": dirs.gtklock / "style.css",
        "gtklock_service": dirs.systemd_user / "peel-lock.service",
    }


def system_stage_paths(dirs: TargetDirs) -> dict[str, Path]:
    stage = dirs.runtime / "system"
    return {
        "sddm_conf": stage / "sddm/peel.conf",
        "sddm_metadata": stage / "sddm/metadata.desktop",
        "limine_keys": stage / "limine/keys.conf",
        "manifest": stage / "manifest.json",
        "ready": stage / "ready",
    }


def build_outputs(settings: dict, dirs: TargetDirs, revision: int) -> dict[str, str]:
    outputs = {
        "eww_tokens": tokens_scss(settings),
        "eww_settings": settings_yuck(settings, revision),
        "eww_windows": windows_yuck(settings),
        "bar_gtk_config": bar_gtk_config(settings),
        "bar_gtk_style": bar_gtk_style(settings),
        "bar_service": bar_gtk_service(),
        "notify_service": notify_service(),
        "notify_ui_service": notify_ui_service(),
        "mango": mango_conf(settings),
        "mango_displays": displays_conf(settings),
        "kitty": kitty_conf(settings),
        "fuzzel": fuzzel_conf(settings),
        "launcher_config": launcher_config(settings),
        "launcher_style": launcher_style(settings),
        "launcher_service": launcher_service(),
        "strata": strata_theme(settings),
        "yazi": yazi_theme(settings, dirs),
        "copyq": copyq_theme(settings, dirs),
        "gtk_overrides": gtk_overrides_css(settings),
        "peel_commands": peel_commands_config(settings),
        "dock_config": dock_config(settings),
        "dock_theme": dock_theme(settings),
        "dock_service": dock_service(),
        "gtklock_config": gtklock_config(settings, dirs),
        "gtklock_style": gtklock_style(settings, dirs),
        "gtklock_service": gtklock_service(),
        "sddm_conf": sddm_theme_conf(settings, dirs),
        "sddm_metadata": sddm_metadata(),
        "limine_keys": limine_keys(settings),
        **settings_page_outputs(settings),
    }
    if dirs.floorp is not None:
        outputs["floorp_css"] = floorp_css(settings)
        outputs["floorp_pages_css"] = floorp_pages_css(settings)
    return outputs


def _marked_theme_dir(path: Path) -> bool:
    return (
        path.is_dir()
        and not path.is_symlink()
        and (path / ".peel-generated").is_file()
    )


def _replace_tree(source: Path, target: Path) -> None:
    """Atomically swap a generated directory into place, preserving the old one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    stage: Path | None = Path(
        tempfile.mkdtemp(prefix=f".{target.name}-restore-", dir=str(target.parent))
    )
    try:
        shutil.rmtree(stage)
        shutil.copytree(source, stage)
        old: Path | None = None
        if target.exists() or target.is_symlink():
            old = target.with_name(f".{target.name}-old-{os.getpid()}")
            if old.exists():
                shutil.rmtree(old, ignore_errors=True)
            target.rename(old)
        try:
            stage.rename(target)
        except BaseException:
            if old is not None and old.exists() and not target.exists():
                old.rename(target)
            raise
        stage = None  # renamed away; nothing to clean up
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
    finally:
        if stage is not None and stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def backup_targets(dirs: TargetDirs) -> None:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    for key, path in {
        **generated_paths(dirs),
        **swaync_paths(dirs),
        **neovim_paths(dirs),
        **zed_paths(dirs),
        **starship_paths(dirs),
        **gtklock_paths(dirs),
        **kvantum_paths(dirs),
    }.items():
        if path.exists():
            shutil.copy2(path, BACKUP_DIR / key)
    for theme, backup_name in (
        (gtk_theme_dir(dirs), "gtk_theme"),
        (kvantum_theme_dir(dirs), "kvantum_theme"),
    ):
        theme_backup = BACKUP_DIR / backup_name
        if _marked_theme_dir(theme):
            if theme_backup.is_dir() and not theme_backup.is_symlink():
                shutil.rmtree(theme_backup)
            elif theme_backup.exists() or theme_backup.is_symlink():
                theme_backup.unlink()
            shutil.copytree(theme, theme_backup)
        elif theme_backup.is_dir() and not theme_backup.is_symlink():
            shutil.rmtree(theme_backup)


def restore_backup(dirs: TargetDirs) -> int:
    restored = 0
    for key, path in {
        **generated_paths(dirs),
        **swaync_paths(dirs),
        **neovim_paths(dirs),
        **zed_paths(dirs),
        **starship_paths(dirs),
        **gtklock_paths(dirs),
        **kvantum_paths(dirs),
    }.items():
        saved = BACKUP_DIR / key
        if saved.exists():
            try:
                if path.exists() and path.read_bytes() == saved.read_bytes():
                    continue
            except OSError:
                pass
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, path)
            restored += 1
    for theme, backup_name, label in (
        (gtk_theme_dir(dirs), "gtk_theme", "GTK"),
        (kvantum_theme_dir(dirs), "kvantum_theme", "Kvantum"),
    ):
        theme_backup = BACKUP_DIR / backup_name
        if _marked_theme_dir(theme_backup):
            if theme.exists() or theme.is_symlink():
                if not _marked_theme_dir(theme):
                    raise RuntimeError(
                        f"Refusing to overwrite unmanaged {label} theme directory: "
                        f"{theme}"
                    )
            _replace_tree(theme_backup, theme)
            restored += 1
        elif _marked_theme_dir(theme):
            # No previous generated theme was backed up: rollback removes the new one.
            shutil.rmtree(theme)
            restored += 1
    try:
        (dirs.runtime / "system/ready").unlink()
    except OSError:
        pass
    return restored


def _replace_marked_block(path: Path, begin: str, end: str, block: str) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    start = text.find(begin)
    stop = text.find(end, start + len(begin)) if start != -1 else -1
    if start != -1 and stop != -1:
        new_text = text[:start] + block + text[stop + len(end) :]
    else:
        suffix = "" if not text or text.endswith("\n") else "\n"
        new_text = text + suffix + block + "\n"
    if new_text == text:
        return False
    _backup_once(path)
    atomic_write(path, new_text)
    return True


def write_swaync(settings: dict, dirs: TargetDirs) -> list[Path]:
    swaync = settings["apps"]["swaync"]
    style_path = dirs.swaync / "style.css"
    written: list[Path] = []
    if swaync["enabled"]:
        _replace_marked_block(
            style_path, SWAYNC_BEGIN, SWAYNC_END, swaync_style_block(settings)
        )
        written.append(style_path)

        config_path = dirs.swaync / "config.json"
        existing = None
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = None
        updated = swaync_config(settings, existing)
        if updated != existing:
            _backup_once(config_path)
            atomic_write(config_path, json.dumps(updated, indent=2) + "\n")
            written.append(config_path)
    else:
        try:
            text = style_path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        if SWAYNC_BEGIN in text:
            start = text.find(SWAYNC_BEGIN)
            stop = text.find(SWAYNC_END, start + len(SWAYNC_BEGIN))
            if stop != -1:
                _backup_once(style_path)
                cleaned = (text[:start] + text[stop + len(SWAYNC_END) :]).rstrip() + "\n"
                atomic_write(style_path, cleaned)
                written.append(style_path)
    return written


def _peel_generated(path: Path) -> bool:
    try:
        return "Generated by Peel Settings" in path.read_text(encoding="utf-8")[:256]
    except OSError:
        return False


def write_neovim(settings: dict, dirs: TargetDirs) -> list[Path]:
    """Write the Neovim colorscheme and auto-load hook; remove the hook if disabled."""
    if not dirs.nvim.is_dir():
        return []

    nvim = settings["apps"]["nvim"]
    palette = dirs.nvim / "colors/peel.lua"
    loader = dirs.nvim / "plugin/peel-theme.lua"
    written: list[Path] = []

    if nvim["enabled"]:
        atomic_write(palette, neovim_colorscheme(settings))
        written.append(palette)
        if not loader.exists() or _peel_generated(loader):
            atomic_write(loader, NEOVIM_LOADER)
            written.append(loader)
    elif loader.exists() and _peel_generated(loader):
        loader.unlink()
        written.append(loader)
    return written


def write_zed(settings: dict, dirs: TargetDirs) -> list[Path]:
    """Write Zed's local Peel theme, or remove our stale generated copy."""
    target = zed_paths(dirs)["zed_theme"]
    if settings["apps"]["zed"]["enabled"]:
        atomic_write(target, zed_theme_content(settings))
        return [target]
    try:
        existing = target.read_text(encoding="utf-8")
    except OSError:
        return []
    if is_peel_zed_theme(existing):
        target.unlink()
        return [target]
    return []


def write_starship(settings: dict, dirs: TargetDirs) -> list[Path]:
    """Write the generated Starship prompt, or remove our stale copy."""
    target = starship_paths(dirs)["starship"]
    if settings["apps"]["starship"]["enabled"]:
        atomic_write(target, starship_config(settings))
        return [target]
    try:
        existing = target.read_text(encoding="utf-8")
    except OSError:
        return []
    if is_peel_starship_config(existing):
        target.unlink()
        return [target]
    return []


def write_gtklock(settings: dict, dirs: TargetDirs) -> list[Path]:
    """Write the lock-screen theme and its logind bridge, or remove them."""
    paths = gtklock_paths(dirs)
    written: list[Path] = []
    if settings["apps"]["gtklock"]["enabled"]:
        atomic_write(paths["gtklock_config"], gtklock_config(settings, dirs))
        atomic_write(paths["gtklock_style"], gtklock_style(settings, dirs))
        atomic_write(paths["gtklock_service"], gtklock_service())
        written.extend(paths.values())
        return written

    for path in paths.values():
        if path.exists() and _peel_generated(path):
            path.unlink()
            written.append(path)
    return written


def write_gtk_theme(settings: dict, dirs: TargetDirs) -> list[Path]:
    """Write the Peel-Dark theme tree, or remove the stale generated copy."""
    gtk = settings["apps"]["gtk"]
    target = gtk_theme_dir(dirs)
    if not gtk.get("generate", True):
        if _marked_theme_dir(target):
            shutil.rmtree(target)
            return [target]
        return []

    if target.exists() or target.is_symlink():
        if not _marked_theme_dir(target):
            raise RuntimeError(
                f"Refusing to overwrite unmanaged theme directory: {target}"
            )
        if gtk_theme_is_current(settings, target):
            return [target]

    files = build_gtk_theme(settings)
    dirs.themes.mkdir(parents=True, exist_ok=True)
    stage: Path | None = Path(
        tempfile.mkdtemp(prefix=f".{GTK_THEME_NAME}-", dir=str(dirs.themes))
    )
    try:
        os.chmod(stage, 0o755)
        for relative, data in files.items():
            path = stage / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            os.chmod(path, 0o644)
        for directory in stage.rglob("*"):
            if directory.is_dir():
                os.chmod(directory, 0o755)
        old: Path | None = None
        if target.exists():
            old = stage.with_name(stage.name + ".old")
            if old.exists():
                shutil.rmtree(old, ignore_errors=True)
            target.rename(old)
        try:
            stage.rename(target)
        except BaseException:
            if old is not None and old.exists() and not target.exists():
                old.rename(target)
            raise
        stage = None
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
    finally:
        if stage is not None and stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    return [target]


def write_kvantum(settings: dict, dirs: TargetDirs) -> list[Path]:
    """Write the generated Peel Kvantum theme and select it in kvantum.kvconfig."""
    kvantum = (settings.get("apps") or {}).get("kvantum") or {"enabled": True}
    target = kvantum_theme_dir(dirs)
    selector = kvantum_selector_path(dirs)
    written: list[Path] = []

    if not kvantum.get("enabled", True):
        if _marked_theme_dir(target):
            shutil.rmtree(target)
            written.append(target)
        try:
            text = selector.read_text(encoding="utf-8")
        except OSError:
            text = None
        if text is not None and read_kvantum_theme(text) == KVANTUM_THEME_NAME:
            atomic_write(selector, set_kvantum_theme(text, KVANTUM_FALLBACK_THEME))
            written.append(selector)
        return written

    if (target.exists() or target.is_symlink()) and not _marked_theme_dir(target):
        raise RuntimeError(
            f"Refusing to overwrite unmanaged Kvantum theme directory: {target}"
        )

    current = _marked_theme_dir(target) and kvantum_theme_is_current(settings, target)
    if not current:
        files = build_kvantum_theme(settings)
        dirs.kvantum.mkdir(parents=True, exist_ok=True)
        stage: Path | None = Path(
            tempfile.mkdtemp(
                prefix=f".{KVANTUM_THEME_NAME}-", dir=str(dirs.kvantum)
            )
        )
        try:
            os.chmod(stage, 0o755)
            for relative, data in files.items():
                path = stage / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                os.chmod(path, 0o644)
            for directory in stage.rglob("*"):
                if directory.is_dir():
                    os.chmod(directory, 0o755)
            old: Path | None = None
            if target.exists() or target.is_symlink():
                old = target.with_name(
                    f".{KVANTUM_THEME_NAME}-old-{os.getpid()}"
                )
                if old.is_dir() and not old.is_symlink():
                    shutil.rmtree(old, ignore_errors=True)
                elif old.exists() or old.is_symlink():
                    old.unlink()
                target.rename(old)
            try:
                stage.rename(target)
            except BaseException:
                if old is not None and old.exists() and not target.exists():
                    old.rename(target)
                raise
            stage = None
            if old is not None:
                if old.is_dir() and not old.is_symlink():
                    shutil.rmtree(old, ignore_errors=True)
                elif old.exists() or old.is_symlink():
                    old.unlink()
        finally:
            if stage is not None and stage.exists():
                shutil.rmtree(stage, ignore_errors=True)
    written.append(target)

    try:
        text = selector.read_text(encoding="utf-8")
    except OSError:
        text = ""
    updated = set_kvantum_theme(text, KVANTUM_THEME_NAME)
    if updated != text:
        atomic_write(selector, updated)
        written.append(selector)
    return written


def write_system_stage(
    settings: dict, dirs: TargetDirs, revision: int
) -> list[Path]:
    paths = system_stage_paths(dirs)
    manifest = {
        "revision": revision,
        "gtklock": bool(settings["apps"]["gtklock"]["enabled"]),
        "sddm": bool(settings["apps"]["sddm"]["enabled"]),
        "limine": bool(settings["apps"]["limine"]["enabled"]),
    }
    atomic_write(paths["sddm_conf"], sddm_theme_conf(settings, dirs))
    atomic_write(paths["sddm_metadata"], sddm_metadata())
    atomic_write(paths["limine_keys"], limine_keys(settings))
    atomic_write(paths["manifest"], json.dumps(manifest, indent=2) + "\n")
    return [
        paths["sddm_conf"],
        paths["sddm_metadata"],
        paths["limine_keys"],
        paths["manifest"],
    ]


def commit_system_stage(dirs: TargetDirs, revision: int) -> Path:
    """Ask the root helper to mirror the latest staged system files."""
    paths = system_stage_paths(dirs)
    try:
        manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"system stage is not ready: {exc}") from exc
    if manifest.get("revision") != revision:
        raise RuntimeError("system stage revision does not match the apply")
    atomic_write(paths["ready"], f"{revision}\n")
    return paths["ready"]


def tilde_path(path: Path) -> str:
    """Prefer ~/.config/... in hand-written configs, like the originals do."""
    try:
        relative = path.expanduser().resolve().relative_to(Path.home())
    except (ValueError, OSError):
        return str(path)
    return f"~/{relative}"


def _backup_once(path: Path) -> None:
    backup = path.with_name(path.name + ".peel-backup")
    if not backup.exists():
        try:
            shutil.copy2(path, backup)
        except OSError:
            pass


def _append_once(path: Path, marker: str, block: str) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    if marker in text:
        return False
    _backup_once(path)
    suffix = "" if text.endswith("\n") or not text else "\n"
    path.write_text(text + suffix + block, encoding="utf-8")
    return True


def _prepend_source_once(path: Path, hook_line: str) -> bool:
    """Insert a Mango source line before the first existing source line."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    lines = text.splitlines(keepends=True)
    if any(line.strip() == hook_line for line in lines):
        return False
    insert_at = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if re.match(r"^source(?:_optional)?\s*=", stripped):
            insert_at = index
            break
    if insert_at is None:
        suffix = "" if not text or text.endswith("\n") else "\n"
        new_text = text + suffix + "# peel-settings: generated displays\n" + hook_line + "\n"
    else:
        lines.insert(insert_at, hook_line + "\n")
        new_text = "".join(lines)
    if new_text == text:
        return False
    _backup_once(path)
    atomic_write(path, new_text)
    return True


FLOORP_PAGES_BEGIN = "/* >>> peel-settings page theme */"
FLOORP_PAGES_END = "/* <<< peel-settings page theme */"
FLOORP_PAGES_BLOCK = (
    f"{FLOORP_PAGES_BEGIN}\n"
    '@import url("peel-pages.css");\n'
    f"{FLOORP_PAGES_END}\n"
)


def _insert_usercontent_hook(text: str, block: str) -> str:
    """Insert the import after leading comments and any @charset rule."""
    index = 0
    length = len(text)
    while index < length:
        while index < length and text[index].isspace():
            index += 1
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end == -1:
                break
            index = end + 2
            continue
        match = re.match(
            r"@charset\s+[\"'][^\"']*[\"']\s*;", text[index:], re.IGNORECASE
        )
        if match:
            index += match.end()
            continue
        break

    before = text[:index]
    after = text[index:]
    if before and not before.endswith("\n"):
        before += "\n"
    if before and not before.endswith("\n\n"):
        before += "\n"
    inserted = block.strip("\n") + "\n"
    if after and not after.startswith("\n"):
        after = "\n" + after
    return before + inserted + after


def _install_usercontent_hook(profile: Path) -> bool:
    chrome_dir = profile / "chrome"
    user_content = chrome_dir / "userContent.css"
    if not user_content.exists():
        chrome_dir.mkdir(parents=True, exist_ok=True)
        header = (
            "/* Peel Settings: generated palette for web pages.\n"
            "   Hand-written rules can go below the imported theme. */\n\n"
        )
        user_content.write_text(header + FLOORP_PAGES_BLOCK, encoding="utf-8")
        return True
    text = user_content.read_text(encoding="utf-8")
    if FLOORP_PAGES_BEGIN in text or "peel-pages.css" in text:
        return False
    _backup_once(user_content)
    atomic_write(user_content, _insert_usercontent_hook(text, FLOORP_PAGES_BLOCK))
    return True


def _remove_usercontent_hook(profile: Path) -> bool:
    user_content = profile / "chrome/userContent.css"
    try:
        text = user_content.read_text(encoding="utf-8")
    except OSError:
        return False
    start = text.find(FLOORP_PAGES_BEGIN)
    stop = (
        text.find(FLOORP_PAGES_END, start + len(FLOORP_PAGES_BEGIN))
        if start != -1
        else -1
    )
    if start == -1 or stop == -1:
        return False
    end = stop + len(FLOORP_PAGES_END)
    parts = [part for part in (text[:start].rstrip(), text[end:].lstrip()) if part]
    cleaned = "\n\n".join(parts).rstrip() + "\n"
    _backup_once(user_content)
    atomic_write(user_content, cleaned)
    return True


def install_hooks(dirs: TargetDirs, settings: dict) -> list[str]:
    hooks: list[str] = []

    mango_config = dirs.mango / "config.conf"
    mango_include = dirs.mango / "conf.d/peel.conf"
    mango_hook = f"source={tilde_path(mango_include)}"
    if mango_config.exists() and mango_hook not in mango_config.read_text(encoding="utf-8"):
        if _append_once(
            mango_config,
            "# peel-settings: generated overrides",
            "# peel-settings: generated overrides\n" + mango_hook + "\n",
        ):
            hooks.append("Mango source hook")

    mango_displays_include = dirs.mango / "conf.d/peel-displays.conf"
    mango_displays_hook = f"source={tilde_path(mango_displays_include)}"
    if mango_config.exists():
        if _prepend_source_once(mango_config, mango_displays_hook):
            hooks.append("Mango displays source hook")

    kitty_config = dirs.kitty / "kitty.conf"
    if kitty_config.exists():
        if _append_once(
            kitty_config,
            "# peel-settings: generated theme",
            "# peel-settings: generated theme\ninclude peel-theme.conf\n",
        ):
            hooks.append("kitty include hook")

    fuzzel_config = dirs.fuzzel / "fuzzel.ini"
    fuzzel_include = dirs.fuzzel / "peel-theme.ini"
    if fuzzel_config.exists():
        if _append_once(
            fuzzel_config,
            "# peel-settings: generated theme",
            "# peel-settings: generated theme\n[main]\n"
            f"include={tilde_path(fuzzel_include)}\n",
        ):
            hooks.append("fuzzel include hook")

    if settings["apps"]["yazi"]["enabled"]:
        _backup_once(dirs.yazi / "theme.toml")

    floorp = settings["apps"]["floorp"]
    if floorp["enabled"] and dirs.floorp is not None:
        chrome_dir = dirs.floorp / "chrome"
        user_chrome = chrome_dir / "userChrome.css"
        block = (
            "/* >>> peel-settings theme */\n"
            '@import url("peel-theme.css");\n'
            "/* <<< peel-settings theme */\n"
        )
        if not user_chrome.exists():
            chrome_dir.mkdir(parents=True, exist_ok=True)
            header = (
                "/* Peel Settings: generated palette for the Floorp interface.\n"
                "   Hand-written rules can go below the imported theme. */\n\n"
            )
            user_chrome.write_text(header + block, encoding="utf-8")
            hooks.append("Floorp userChrome hook")
        elif 'peel-theme.css' not in user_chrome.read_text(encoding="utf-8"):
            if _append_once(user_chrome, "peel-theme.css", block):
                hooks.append("Floorp userChrome hook")

        if floorp.get("pages", True):
            if _install_usercontent_hook(dirs.floorp):
                hooks.append("Floorp userContent hook")
        elif _remove_usercontent_hook(dirs.floorp):
            hooks.append("Floorp userContent hook removed")
    elif dirs.floorp is not None:
        user_chrome = dirs.floorp / "chrome/userChrome.css"
        if user_chrome.exists():
            text = user_chrome.read_text(encoding="utf-8")
            start = text.find("/* >>> peel-settings theme */")
            stop = text.find("/* <<< peel-settings theme */")
            if start != -1 and stop != -1:
                cleaned = (
                    text[:start] + text[stop + len("/* <<< peel-settings theme */") :]
                ).rstrip() + "\n"
                atomic_write(user_chrome, cleaned)
                hooks.append("Floorp userChrome hook removed")
        if _remove_usercontent_hook(dirs.floorp):
            hooks.append("Floorp userContent hook removed")

    if settings["apps"]["strata"]["enabled"]:
        strata_settings = dirs.strata / "settings.toml"
        if strata_settings.exists():
            text = strata_settings.read_text(encoding="utf-8")
            theme = settings["apps"]["strata"]["theme"] or "peel"
            new_text, count = re.subn(
                r'(?m)^theme\s*=\s*"[^"]*"',
                f'theme = "{theme}"',
                text,
            )
            if count == 0:
                suffix = "" if text.endswith("\n") or not text else "\n"
                new_text = text + suffix + f'theme = "{theme}"\n'
            if new_text != text:
                _backup_once(strata_settings)
                strata_settings.write_text(new_text, encoding="utf-8")
                hooks.append("Strata theme selection")

    return hooks


def _eww_revision_in_file(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    match = re.search(r"\(defvar eww_config_revision (\d+)\)", text)
    return int(match.group(1)) if match else None


def generate(
    settings: dict,
    dirs: TargetDirs,
    revision: int,
    install_hooks_too: bool = True,
    preserve_bar_revision: bool = False,
) -> tuple[list[Path], list[str]]:
    settings = sanitize(settings)
    resolve_floorp(dirs, settings)
    backup_targets(dirs)
    hooks = install_hooks(dirs, settings) if install_hooks_too else []
    render_target_wallpapers(settings, dirs)
    outputs = build_outputs(settings, dirs, revision)
    if preserve_bar_revision:
        # Keep the loaded revision when the eww bar itself did not change so
        # the settings fragment is not rewritten and eww does not hot-reload.
        paths = generated_paths(dirs)
        tokens_path = paths.get("eww_tokens")
        windows_path = paths.get("eww_windows")
        settings_path = paths.get("eww_settings")
        if tokens_path and windows_path and settings_path:
            existing_revision = _eww_revision_in_file(settings_path)
            if existing_revision is not None:
                try:
                    unchanged = (
                        tokens_path.read_text(encoding="utf-8")
                        == outputs["eww_tokens"]
                        and windows_path.read_text(encoding="utf-8")
                        == outputs["eww_windows"]
                    )
                except (OSError, KeyError, UnicodeDecodeError):
                    unchanged = False
                if unchanged:
                    outputs["eww_settings"] = settings_yuck(
                        settings, existing_revision
                    )
    written = []
    for key, path in generated_paths(dirs).items():
        if key.startswith(SETTINGS_PAGE_KEY_PREFIX):
            # Page desktop entries need managed-file collision checks and
            # stale-entry cleanup handled by the dedicated helper below.
            continue
        if key not in outputs:
            continue
        if not atomic_write_if_changed(path, outputs[key]):
            continue
        written.append(path)
    written.extend(write_settings_page_entries(settings, dirs))
    written.extend(write_swaync(settings, dirs))
    written.extend(write_neovim(settings, dirs))
    written.extend(write_zed(settings, dirs))
    written.extend(write_starship(settings, dirs))
    written.extend(write_gtklock(settings, dirs))
    written.extend(write_gtk_theme(settings, dirs))
    written.extend(write_kvantum(settings, dirs))
    written.extend(write_system_stage(settings, dirs, revision))
    floorp = settings["apps"]["floorp"]
    if (
        dirs.floorp is not None
        and floorp.get("enabled", True)
        and floorp.get("pages", True)
    ):
        extension_written, _ = write_floorp_extension(dirs.floorp)
        written.extend(extension_written)
    atomic_write(CACHE_DIR / "last-revision", str(revision) + "\n")
    return written, hooks

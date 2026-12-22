"""Validation for generated GTK themes and libadwaita overrides."""

from __future__ import annotations

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gen_config as gen

from ..common import run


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

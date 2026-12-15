"""Yazi theme file."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from ..common import mix_hex
from ..schema import RADII, TargetDirs

YAZI_FLAVOR = "sweet"

_IMAGE_EXTS = {
    "avif",
    "bmp",
    "gif",
    "heic",
    "ico",
    "jpeg",
    "jpg",
    "jxl",
    "png",
    "svg",
    "svgz",
    "tif",
    "tiff",
    "webp",
}
_VIDEO_EXTS = {
    "3gp",
    "avi",
    "flv",
    "m4v",
    "mkv",
    "mov",
    "mp4",
    "mpeg",
    "mpg",
    "ogv",
    "webm",
    "wmv",
}
_AUDIO_EXTS = {
    "aac",
    "aif",
    "aiff",
    "ape",
    "flac",
    "m4a",
    "mp3",
    "oga",
    "ogg",
    "opus",
    "wav",
    "wma",
}
_ARCHIVE_EXTS = {
    "7z",
    "bz",
    "bz2",
    "bz3",
    "gz",
    "rar",
    "tar",
    "tgz",
    "txz",
    "xz",
    "zip",
    "zst",
}
_FONT_EXTS = {"eot", "flf", "lff", "otf", "ttf", "woff", "woff2"}
_DOC_EXTS = {"doc", "docx", "epub", "md", "mobi", "odt", "pdf", "rmd", "rtf", "txt"}
_CONFIG_EXTS = {
    "cfg",
    "conf",
    "desktop",
    "env",
    "ini",
    "json",
    "json5",
    "jsonc",
    "lock",
    "toml",
    "yaml",
    "yml",
}
_CODE_EXTS = {
    "bash",
    "c",
    "cc",
    "clj",
    "cljs",
    "cmake",
    "cpp",
    "cs",
    "css",
    "dart",
    "el",
    "elm",
    "erl",
    "ex",
    "exs",
    "fish",
    "fs",
    "fsx",
    "go",
    "h",
    "hpp",
    "hs",
    "html",
    "java",
    "js",
    "jsx",
    "kt",
    "kts",
    "lua",
    "luau",
    "m",
    "ml",
    "nim",
    "nix",
    "php",
    "pl",
    "py",
    "pyi",
    "rb",
    "rs",
    "sh",
    "sql",
    "svelte",
    "swift",
    "tex",
    "ts",
    "tsx",
    "vim",
    "vue",
    "zig",
    "zsh",
}


def _color_for_icon(kind: str, rule: dict, colors: dict[str, str]) -> str:
    if kind == "dirs":
        return colors["blue"]
    if kind == "globs":
        return colors["foreground"]
    if kind == "files":
        return colors["secondary"]
    if kind == "conds":
        condition = str(rule.get("if", "")).lower()
        if "orphan" in condition or "dummy" in condition:
            return colors["error"]
        if "link" in condition:
            return colors["info"]
        if condition in ("block", "char", "fifo", "sock", "sticky"):
            return colors["yellow"]
        if condition.startswith("dir"):
            return colors["blue"]
        if condition == "exec":
            return colors["green"]
        return colors["fg"]

    extension = str(rule.get("name", "")).lower()
    if extension in _IMAGE_EXTS:
        return colors["yellow"]
    if extension in _VIDEO_EXTS or extension in _AUDIO_EXTS:
        return colors["primary"]
    if extension in _ARCHIVE_EXTS:
        return colors["error"]
    if extension in _FONT_EXTS:
        return colors["secondary"]
    if extension in _DOC_EXTS:
        return colors["foreground"]
    if extension in _CONFIG_EXTS:
        return colors["secondary"]
    if extension in _CODE_EXTS:
        return colors["info"]
    return colors["fg"]


def _toml_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _icon_rule(rule: dict, color: str) -> str:
    fields = []
    for key in ("name", "url", "mime", "if"):
        if key in rule:
            fields.append(f"{key} = {_toml_string(rule[key])}")
    fields.append(f"text = {_toml_string(rule.get('text', ''))}")
    fields.append(f"fg = {_toml_string(color)}")
    return "    { " + ", ".join(fields) + " },"


def _flavor_icons(settings: dict, dirs: TargetDirs) -> list[str]:
    """Recolour the selected flavor's icon rules so glyphs stay, colors match Peel."""
    flavor = dirs.yazi / "flavors" / f"{YAZI_FLAVOR}.yazi" / "flavor.toml"
    try:
        data = tomllib.loads(flavor.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []

    icons = data.get("icon") or {}
    colors = {key: value for key, value in settings["colors"].items()}
    colors.setdefault("foreground", settings["colors"]["fg"])

    lines = ["[icon]"]
    for kind in ("globs", "dirs", "files", "exts", "conds"):
        rules = icons.get(kind) or []
        if not rules:
            continue
        lines.append(f"{kind} = [")
        for rule in rules:
            if not isinstance(rule, dict) or not rule.get("text"):
                continue
            lines.append(_icon_rule(rule, _color_for_icon(kind, rule, colors)))
        lines.append("]")
    if len(lines) == 1:
        return []
    return lines


def yazi_theme(settings: dict, dirs: TargetDirs | None = None) -> str:
    dirs = dirs or TargetDirs()
    colors = settings["colors"]
    background = colors["background"]
    foreground = colors["fg"]
    surface = mix_hex(background, foreground, 0.07)
    surface_alt = mix_hex(background, foreground, 0.12)
    border = mix_hex(background, foreground, 0.18)
    radius = max(0, round(RADII["radius"] * settings["appearance"]["radius_scale"]))

    lines = [
        "# Generated by ~/.config/peel-settings/gen_config.py",
        "# Do not edit by hand: your changes will be overwritten.",
        "#:schema https://yazi-rs.github.io/schemas/theme.json",
        "",
        "[flavor]",
        f'dark = "{YAZI_FLAVOR}"',
        f'light = "{YAZI_FLAVOR}"',
        "",
        "[app]",
        f'overall = {{ bg = "{background}", fg = "{foreground}" }}',
        "",
        "[mgr]",
        f'cwd = {{ fg = "{colors["secondary"]}" }}',
        f'hovered = {{ fg = "#fefefe", bg = "{colors["primary"]}", bold = true }}',
        f'marker_selected = {{ fg = "{colors["primary"]}", bg = "{colors["primary"]}" }}',
        'border_symbol = "│"',
        f'border_style = {{ fg = "{border}" }}',
        f'find_keyword = {{ fg = "{colors["yellow"]}", bold = true, italic = true }}',
        f'find_position = {{ fg = "{colors["primary"]}", bg = "reset", bold = true }}',
        "",
        "[tabs]",
        f'active = {{ fg = "#fefefe", bg = "{colors["primary"]}", bold = true }}',
        f'inactive = {{ fg = "{foreground}", bg = "{surface_alt}" }}',
        "",
        "[mode]",
        f'normal_main = {{ fg = "{background}", bg = "{colors["blue"]}", bold = true }}',
        f'normal_alt = {{ fg = "{colors["blue"]}", bg = "{surface_alt}" }}',
        f'select_main = {{ fg = "{background}", bg = "{colors["primary"]}", bold = true }}',
        f'select_alt = {{ fg = "{colors["primary"]}", bg = "{surface_alt}" }}',
        f'unset_main = {{ fg = "{background}", bg = "{colors["error"]}", bold = true }}',
        f'unset_alt = {{ fg = "{colors["error"]}", bg = "{surface_alt}" }}',
        "",
        "[status]",
        f'overall = {{ bg = "{surface}", fg = "{foreground}" }}',
        f'perm_sep = {{ fg = "{border}" }}',
        f'perm_type = {{ fg = "{colors["blue"]}" }}',
        f'perm_read = {{ fg = "{colors["yellow"]}" }}',
        f'perm_write = {{ fg = "{colors["error"]}" }}',
        f'perm_exec = {{ fg = "{colors["secondary"]}" }}',
        "",
        "[input]",
        f'border = {{ fg = "{colors["primary"]}" }}',
        "selected = { reversed = true }",
        "",
        "[pick]",
        f'border = {{ fg = "{colors["primary"]}" }}',
        f'active = {{ fg = "{colors["primary"]}", bold = true }}',
        "",
        "[which]",
        f'cand = {{ fg = "{colors["secondary"]}" }}',
        f'desc = {{ fg = "{colors["text_dim"]}" }}',
        "",
        "[tasks]",
        f'border = {{ fg = "{colors["primary"]}" }}',
        f'title = {{ fg = "{foreground}" }}',
        f'hovered = {{ fg = "{colors["primary"]}" }}',
        "",
        "[filetype]",
        "rules = [",
        f'    {{ mime = "image/*", fg = "{colors["yellow"]}" }},',
        f'    {{ mime = "{{audio,video}}/*", fg = "{colors["primary"]}" }},',
        f'    {{ mime = "application/zip", fg = "{colors["error"]}" }},',
        f'    {{ url = "*/", fg = "{colors["blue"]}" }},',
        f'    {{ url = "*", fg = "{foreground}" }},',
        "]",
        "",
    ]
    icons = _flavor_icons(settings, dirs)
    if icons:
        lines.extend(icons)
        lines.append("")
    return "\n".join(lines)

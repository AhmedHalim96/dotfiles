"""Yazi theme file."""

from __future__ import annotations

import json
import tomllib

from ..common import ensure_contrast, mix_hex, readable_on
from ..schema import TargetDirs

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


def _text_on(background: str, dark: str, light: str, minimum: float = 4.5) -> str:
    """Pick and if needed adjust text over an accent background."""
    return ensure_contrast(readable_on(background, dark, light), background, minimum)


def _flavor_icons(settings: dict, dirs: TargetDirs) -> list[str]:
    """Recolour the selected flavor's icon rules so glyphs stay, colors match Peel."""
    flavor = dirs.yazi / "flavors" / f"{YAZI_FLAVOR}.yazi" / "flavor.toml"
    try:
        data = tomllib.loads(flavor.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []

    icons = data.get("icon") or {}
    background = settings["colors"]["background"]
    colors = {}
    for key, value in settings["colors"].items():
        minimum = 7.0 if key == "fg" else 5.0
        colors[key] = ensure_contrast(value, background, minimum)
    colors.setdefault("foreground", colors["fg"])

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
    raw = settings["colors"]
    background = raw["background"]
    surface = mix_hex(background, raw["fg"], 0.07)
    surface_alt = mix_hex(background, raw["fg"], 0.12)
    border = ensure_contrast(mix_hex(background, raw["fg"], 0.18), surface, 3.0)

    # Foregrounds are checked against the lightest panel surface so they stay
    # readable on the app background, status bar and alt mode blocks alike.
    text = ensure_contrast(raw["fg"], surface, 7.0)
    secondary = ensure_contrast(raw["secondary"], surface_alt, 5.0)
    muted = ensure_contrast(raw["text_dim"], surface, 5.0)
    primary = ensure_contrast(raw["primary"], surface_alt, 5.0)
    blue = ensure_contrast(raw["blue"], surface_alt, 5.0)
    red = ensure_contrast(raw["error"], surface_alt, 5.0)
    green = ensure_contrast(raw["green"], surface_alt, 5.0)
    yellow = ensure_contrast(raw["yellow"], surface_alt, 5.0)
    info = ensure_contrast(raw["info"], surface_alt, 5.0)
    warning = ensure_contrast(raw["warning"], surface_alt, 5.0)

    # Text painted on solid accent backgrounds (tabs, hovered row, counts).
    on_primary = _text_on(primary, background, text)
    on_blue = _text_on(blue, background, text)
    on_red = _text_on(red, background, text)
    on_green = _text_on(green, background, text)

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
        f'overall = {{ bg = "{background}", fg = "{text}" }}',
        "",
        "[mgr]",
        f'cwd = {{ fg = "{secondary}" }}',
        f'find_keyword = {{ fg = "{yellow}", bold = true, italic = true }}',
        f'find_position = {{ fg = "{primary}", bg = "reset", bold = true }}',
        f'symlink_target = {{ fg = "{info}", italic = true }}',
        f'marker_copied = {{ fg = "{green}", bg = "{green}" }}',
        f'marker_cut = {{ fg = "{red}", bg = "{red}" }}',
        f'marker_marked = {{ fg = "{info}", bg = "{info}" }}',
        f'marker_selected = {{ fg = "{primary}", bg = "{primary}" }}',
        'marker_symbol = "│"',
        f'count_copied = {{ fg = "{on_green}", bg = "{green}", bold = true }}',
        f'count_cut = {{ fg = "{on_red}", bg = "{red}", bold = true }}',
        f'count_selected = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        'border_symbol = "│"',
        f'border_style = {{ fg = "{border}" }}',
        "",
        "[tabs]",
        f'active = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        f'inactive = {{ fg = "{text}", bg = "{surface_alt}" }}',
        'sep_inner = { open = "", close = "" }',
        'sep_outer = { open = "", close = "" }',
        "",
        "[mode]",
        f'normal_main = {{ fg = "{on_blue}", bg = "{blue}", bold = true }}',
        f'normal_alt = {{ fg = "{blue}", bg = "{surface_alt}" }}',
        f'select_main = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        f'select_alt = {{ fg = "{primary}", bg = "{surface_alt}" }}',
        f'unset_main = {{ fg = "{on_red}", bg = "{red}", bold = true }}',
        f'unset_alt = {{ fg = "{red}", bg = "{surface_alt}" }}',
        "",
        "[indicator]",
        f'parent = {{ fg = "{primary}", bg = "{surface_alt}", bold = true }}',
        f'current = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        f'preview = {{ fg = "{primary}", underline = true }}',
        'padding = { open = "", close = "" }',
        "",
        "[status]",
        f'overall = {{ bg = "{surface}", fg = "{text}" }}',
        'sep_left = { open = "", close = "" }',
        'sep_right = { open = "", close = "" }',
        f'perm_sep = {{ fg = "{border}" }}',
        f'perm_type = {{ fg = "{blue}" }}',
        f'perm_read = {{ fg = "{yellow}" }}',
        f'perm_write = {{ fg = "{red}" }}',
        f'perm_exec = {{ fg = "{secondary}" }}',
        f'progress_label = {{ fg = "{text}", bold = true }}',
        f'progress_normal = {{ fg = "{blue}", bg = "{background}" }}',
        f'progress_error = {{ fg = "{red}", bg = "{background}" }}',
        "",
        "[which]",
        f'border = {{ fg = "{primary}" }}',
        "cols = 3",
        f'mask = {{ bg = "{background}" }}',
        f'cand = {{ fg = "{primary}", bold = true }}',
        f'rest = {{ fg = "{text}" }}',
        f'desc = {{ fg = "{muted}" }}',
        'separator = "  "',
        f'separator_style = {{ fg = "{border}" }}',
        "",
        "[confirm]",
        f'border = {{ fg = "{primary}" }}',
        f'title = {{ fg = "{primary}", bold = true }}',
        f'body = {{ fg = "{text}" }}',
        f'list = {{ fg = "{text}" }}',
        f'btn_yes = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        f'btn_no = {{ fg = "{text}", bg = "{surface_alt}" }}',
        'btn_labels = [ "  [Y]es  ", "  (N)o  " ]',
        "",
        "[spot]",
        f'border = {{ fg = "{primary}" }}',
        f'title = {{ fg = "{primary}", bold = true }}',
        f'tbl_col = {{ fg = "{blue}" }}',
        f'tbl_cell = {{ fg = "{on_primary}", bg = "{primary}" }}',
        "",
        "[notify]",
        f'title_info = {{ fg = "{green}", bold = true }}',
        f'title_warn = {{ fg = "{warning}", bold = true }}',
        f'title_error = {{ fg = "{red}", bold = true }}',
        'icon_info = ""',
        'icon_warn = ""',
        'icon_error = ""',
        "",
        "[pick]",
        f'border = {{ fg = "{primary}" }}',
        f'active = {{ fg = "{primary}", bold = true }}',
        f'inactive = {{ fg = "{text}" }}',
        "",
        "[input]",
        f'border = {{ fg = "{primary}" }}',
        f'title = {{ fg = "{primary}", bold = true }}',
        f'value = {{ fg = "{text}" }}',
        f'selected = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        "",
        "[cmp]",
        f'border = {{ fg = "{primary}" }}',
        f'active = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        f'inactive = {{ fg = "{text}" }}',
        'icon_file = ""',
        'icon_folder = ""',
        'icon_command = ""',
        "",
        "[tasks]",
        f'border = {{ fg = "{primary}" }}',
        f'title = {{ fg = "{text}", bold = true }}',
        f'hovered = {{ fg = "{primary}", bold = true }}',
        "",
        "[help]",
        f'border = {{ fg = "{primary}" }}',
        f'chord = {{ fg = "{info}", bold = true }}',
        f'action = {{ fg = "{text}" }}',
        f'hovered = {{ fg = "{on_primary}", bg = "{primary}", bold = true }}',
        "",
        "[filetype]",
        "rules = [",
        f'    {{ mime = "image/*", fg = "{yellow}" }},',
        f'    {{ mime = "{{audio,video}}/*", fg = "{primary}" }},',
        f'    {{ mime = "application/zip", fg = "{red}" }},',
        f'    {{ url = "*/", fg = "{blue}" }},',
        f'    {{ url = "*", fg = "{text}" }},',
        "]",
        "",
    ]
    icons = _flavor_icons(settings, dirs)
    if icons:
        lines.extend(icons)
        lines.append("")
    return "\n".join(lines)

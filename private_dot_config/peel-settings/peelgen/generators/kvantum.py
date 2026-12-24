"""Kvantum Qt theme generated from the shared Peel palette.

The generated theme is based on the installed KvArcDark Kvantum theme:
``Peel.kvconfig`` keeps KvArcDark's layout options but rewrites every colour
role from the Peel palette, and ``Peel.svg`` is recoloured with the same
mapping.  Peel Settings owns the generated ``~/.config/Kvantum/Peel/`` tree
and the ``theme=Peel`` selection in ``~/.config/Kvantum/kvantum.kvconfig``.
KvArcDark uses solid windows and tooltips rather than LavandaDark's blurred,
translucent panels; generation also pins those translucency options off.
Turning generation off removes the marked theme tree and restores the
KvArcDark selection; unmarked Kvantum directories are never touched.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..common import (
    contrast_ratio,
    ensure_contrast,
    hex_to_hsl,
    mix_hex,
    readable_on,
)

KVANTUM_THEME_NAME = "Peel"
KVANTUM_BASE_THEME = "KvArcDark"
KVANTUM_FALLBACK_THEME = "KvArcDark"

_BASE_DIRS = (
    Path.home() / ".config/Kvantum",
    Path.home() / ".local/share/Kvantum",
    Path("/usr/share/Kvantum"),
    Path("/usr/local/share/Kvantum"),
)

HEX_TOKEN_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
SVG_TOKEN_RE = re.compile(r"<[^>]*>|[^<]+")
SVG_ID_RE = re.compile(r'\bid="([^"]*)"')
ON_ACCENT_GROUP_RE = re.compile(
    r"(?:^|-)(?:checkbox|radio)-(?:checked|tristate)(?:-|$)"
    r"|(?:^|-)menu-(?:checkbox|radio)-(?:checked|tristate)(?:-|$)"
)
# Plain opacity below 1 marks a translucent overlay rather than a solid glyph.
OVERLAY_OPACITY_RE = re.compile(
    r'(?<![\w-])opacity\s*[:=]\s*"?\s*(?:0(?:\.\d+)?|1e-)'
)

GENERAL_COLOR_ROLES = {
    "window.color": "window",
    "base.color": "base",
    "alt.base.color": "alt_base",
    "button.color": "button",
    "light.color": "light",
    "mid.light.color": "mid_light",
    "dark.color": "dark",
    "mid.color": "mid",
    "highlight.color": "accent",
    "inactive.highlight.color": "accent_inactive",
    "text.color": "text",
    "window.text.color": "text",
    "button.text.color": "button_text",
    "disabled.text.color": "disabled",
    "tooltip.text.color": "text",
    "highlight.text.color": "on_accent",
    "link.color": "link",
    "link.visited.color": "link_visited",
    "progress.indicator.text.color": "text",
}

REQUIRED_GENERAL_COLORS = tuple(GENERAL_COLOR_ROLES)

# KvArcDark palette -> Peel semantic role.  Colours not listed here fall
# back to a hue/lightness based mapping in ``_map_hex``.
_BASE_SVG_ROLES = {
    # Deep/shadow neutrals.
    "#111217": "deep",
    "#141414": "deep",
    "#1e1e1e": "deep",
    "#222224": "deep",
    "#22242e": "deep",
    "#22252e": "dark",
    "#262933": "dark",
    "#2b2e39": "dark",
    "#2d303b": "dark",
    "#2d323d": "dark",
    # Window/base/menu surfaces.
    "#2f343f": "base",
    "#323542": "alt_base",
    "#343844": "alt_base",
    "#363c48": "alt_base",
    "#383c4a": "window",
    "#3c404e": "alt_base",
    "#404552": "base",
    "#444a58": "mid_light",
    "#474d5b": "button",
    "#474d5d": "button",
    "#4d5367": "mid_light",
    "#505666": "light",
    # Borders, text and disabled shades.
    "#31353f": "disabled",
    "#444448": "border",
    "#505050": "disabled",
    "#5a5a5a": "border",
    "#5a616e": "muted",
    "#646464": "border",
    "#666": "border",
    "#666666": "border",
    "#767b87": "muted",
    "#787878": "border",
    "#7b7b7b": "border",
    "#92959d": "muted",
    "#969696": "muted",
    "#a0a0a0": "muted",
    "#acb1bc": "soft",
    "#b4b4b4": "soft",
    "#c3c3c3": "soft",
    "#d2d2d2": "soft",
    "#d7d7d7": "soft",
    # Blue accents, links and error.
    "#0582ff": "blue",
    "#39f": "blue",
    "#3176bf": "accent_inactive",
    "#4693e6": "accent_hover",
    "#5294e2": "accent",
    "#58acff": "blue",
    "#b74aff": "accent_alt",
    "#f04a50": "error",
}

# KvArcDark colours that must disappear when recoloured, unless the Peel
# palette happens to use the same value.
_BASE_SIGNATURE_COLORS = (
    "#5294e2",
    "#404552",
    "#383c4a",
    "#474d5d",
    "#22252e",
    "#505666",
)
# Base options that make Kvantum composite windows and popups translucent.
# The base already uses solid surfaces; pinning them keeps a future base
# update from bringing back washed-out panels or blurred tooltips.
_OPAQUE_GENERAL_OPTIONS = {
    "translucent_windows": "false",
    "blurring": "false",
    "popup_blurring": "false",
}
_OPAQUE_HACK_OPTIONS = {
    "blur_translucent": "false",
}

def _base_theme_paths() -> tuple[Path, Path]:
    """Locate the installed KvArcDark Kvantum theme to use as the base."""
    theme = KVANTUM_BASE_THEME
    kvconfig_name = f"{theme}.kvconfig"
    svg_name = f"{theme}.svg"
    for root in _BASE_DIRS:
        folder = root / theme
        kvconfig = folder / kvconfig_name
        svg = folder / svg_name
        if kvconfig.is_file() and svg.is_file():
            return kvconfig, svg
        try:
            matches = sorted(root.glob(f"*/{kvconfig_name}"))
        except OSError:
            matches = []
        for kvconfig in matches:
            svg = kvconfig.with_name(svg_name)
            if svg.is_file():
                return kvconfig, svg
    looked = ", ".join(str(root) for root in _BASE_DIRS)
    raise RuntimeError(
        f"Kvantum base theme {theme} was not found "
        f"(need {kvconfig_name} and {svg_name} under: {looked})"
    )

def kvantum_palette(settings: dict) -> dict[str, str]:
    """Derive the Qt/Kvantum semantic palette from the shared Peel colours."""
    colors = settings["colors"]
    background = colors["background"]
    foreground = colors["fg"]
    primary = colors["primary"]

    deep = mix_hex(background, "#000000", 0.35)
    surface = mix_hex(background, foreground, 0.07)
    base = mix_hex(surface, background, 0.18)
    alt_base = mix_hex(surface, foreground, 0.06)
    button = mix_hex(surface, foreground, 0.14)
    light = mix_hex(surface, foreground, 0.20)
    mid_light = mix_hex(surface, foreground, 0.12)
    dark = mix_hex(surface, background, 0.35)
    mid = mix_hex(surface, foreground, 0.08)

    text = foreground
    for _ in range(4):
        previous = text
        for surface_bg in (surface, base, alt_base):
            text = ensure_contrast(text, surface_bg, 4.5)
        if text == previous:
            break
    if any(contrast_ratio(text, surface_bg) < 4.5 for surface_bg in (surface, base, alt_base)):
        text = max(
            ("#000000", "#ffffff"),
            key=lambda candidate: min(
                contrast_ratio(candidate, surface_bg)
                for surface_bg in (surface, base, alt_base)
            ),
        )
    button_text = ensure_contrast(text, button, 4.5)
    muted = ensure_contrast(colors["text_dim"], surface, 4.5)
    disabled = ensure_contrast(mix_hex(muted, surface, 0.35), surface, 3.0)
    border = ensure_contrast(mix_hex(surface, text, 0.35), surface, 3.0)
    soft = ensure_contrast(mix_hex(text, muted, 0.35), surface, 4.5)

    accent = ensure_contrast(primary, surface, 4.5)
    on_accent = ensure_contrast(readable_on(accent, background, "#ffffff"), accent, 4.5)
    accent_hover = ensure_contrast(mix_hex(accent, text, 0.18), surface, 4.5)
    accent_alt = ensure_contrast(
        mix_hex(primary, colors["blue"], 0.45), surface, 4.5
    )
    accent_inactive = mix_hex(accent, surface, 0.35)

    link = ensure_contrast(colors["blue"], base, 4.5)
    link_visited = ensure_contrast(
        mix_hex(colors["blue"], primary, 0.40), base, 4.5
    )
    error = ensure_contrast(colors["error"], surface, 4.5)
    warning = ensure_contrast(colors["warning"], surface, 4.5)
    green = ensure_contrast(colors["green"], surface, 4.5)
    info = ensure_contrast(colors["info"], surface, 4.5)
    blue = ensure_contrast(colors["blue"], surface, 4.5)
    orange = ensure_contrast(colors["orange"], surface, 4.5)

    return {
        "deep": deep,
        "window": surface,
        "base": base,
        "alt_base": alt_base,
        "surface": surface,
        "mid": mid,
        "mid_light": mid_light,
        "dark": dark,
        "light": light,
        "button": button,
        "border": border,
        "text": text,
        "button_text": button_text,
        "muted": muted,
        "soft": soft,
        "disabled": disabled,
        "accent": accent,
        "accent_hover": accent_hover,
        "accent_alt": accent_alt,
        "accent_inactive": accent_inactive,
        "on_accent": on_accent,
        "link": link,
        "link_visited": link_visited,
        "error": error,
        "warning": warning,
        "green": green,
        "orange": orange,
        "info": info,
        "blue": blue,
    }


def _expand_hex(value: str) -> str:
    low = value.lower()
    if len(low) == 4:
        return "#" + "".join(char * 2 for char in low[1:])
    if len(low) == 5:
        return "#" + "".join(char * 2 for char in low[1:])
    return low[:7] if len(low) >= 7 else low


def _map_hex(value: str, palette: dict[str, str]) -> str:
    low = value.lower()
    alpha = ""
    if len(low) == 9:
        alpha = low[7:9]
    elif len(low) == 5:
        alpha = low[4] * 2
    base = _expand_hex(low)
    if base == "#000000":
        return "#000000" + alpha
    role = _BASE_SVG_ROLES.get(low) or _BASE_SVG_ROLES.get(base)
    if role is None:
        hue, saturation, lightness = hex_to_hsl(base)
        if saturation < 0.2:
            # Nearest neutral stop between deep, window, text and soft.
            stops = ("deep", "window", "border", "text")
            target = lightness
            best = min(
                stops,
                key=lambda key: abs(
                    hex_to_hsl(palette[key])[2] - target
                ),
            )
            role = best
        elif hue < 20 or hue >= 340:
            role = "error"
        elif hue < 50:
            role = "orange"
        elif hue < 75:
            role = "warning"
        elif hue < 165:
            role = "green"
        elif hue < 200:
            role = "info"
        elif hue < 260:
            role = "blue"
        elif hue < 300:
            role = "accent_alt"
        else:
            role = "accent"
    return palette[role] + alpha


def _remap_svg(data: bytes, palette: dict[str, str]) -> bytes:
    text = data.decode("utf-8")

    def replace_tokens(
        chunk: str, on_accent: bool = False, overlay: bool = False
    ) -> str:
        def swap(match: re.Match[str]) -> str:
            token = match.group(0).lower()
            if token in ("#ffffff", "#fff"):
                if on_accent and not overlay:
                    return palette["on_accent"]
                return palette["text"]
            return _map_hex(token, palette)

        return HEX_TOKEN_RE.sub(swap, chunk)

    stack: list[str] = []
    output: list[str] = []
    for token in SVG_TOKEN_RE.findall(text):
        if not token.startswith("<"):
            output.append(replace_tokens(token))
            continue
        if token.startswith("</g"):
            output.append(token)
            if stack:
                stack.pop()
            continue
        match = SVG_ID_RE.search(token)
        own_id = match.group(1) if match else ""
        context = [*stack, own_id]
        on_accent = any(ON_ACCENT_GROUP_RE.search(item) for item in context if item)
        overlay = bool(OVERLAY_OPACITY_RE.search(token))
        output.append(replace_tokens(token, on_accent=on_accent, overlay=overlay))
        if re.match(r"<g(?:\s|>|/)", token):
            if not token.rstrip().endswith("/>"):
                stack.append(own_id)
    return "".join(output).encode("utf-8")


def _map_kvconfig_value(
    value: str, palette: dict[str, str], general: bool = False
) -> str:
    if not value:
        return value

    def swap(match: re.Match[str]) -> str:
        token = match.group(0).lower()
        if token in ("white", "#ffffff", "#fff"):
            return palette["on_accent"] if general else palette["on_accent"]
        if token == "black" or token == "#000000":
            return "#000000"
        return _map_hex(token, palette)

    return re.sub(
        r"#[0-9a-fA-F]{3,8}\b|(?<![\w-])(?:white|black)(?![\w-])",
        swap,
        value,
    )


def _kvconfig(settings: dict, base_text: str, palette: dict[str, str]) -> str:
    lines = base_text.splitlines()
    section = ""
    out: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            out.append(raw)
            continue
        if "=" not in raw or stripped.startswith(("#", ";")):
            out.append(raw)
            continue
        key, value = raw.split("=", 1)
        clean_key = key.strip()
        if section == "%General":
            if clean_key == "author":
                out.append("author=Peel Settings")
            elif clean_key == "comment":
                out.append(
                    "comment=Peel palette theme generated by Peel Settings"
                )
            elif clean_key in _OPAQUE_GENERAL_OPTIONS:
                out.append(f"{key}={_OPAQUE_GENERAL_OPTIONS[clean_key]}")
            else:
                out.append(raw)
            continue
        if section == "Hacks" and clean_key in _OPAQUE_HACK_OPTIONS:
            out.append(f"{key}={_OPAQUE_HACK_OPTIONS[clean_key]}")
            continue
        if section == "GeneralColors" and clean_key.lower() in GENERAL_COLOR_ROLES:
            role = GENERAL_COLOR_ROLES[clean_key.lower()]
            out.append(f"{key}={palette[role]}")
            continue
        # Section text colours (focus/press/toggle) may be named or hex.
        if re.search(r"#[0-9a-fA-F]{3,8}\b", value) or re.search(
            r"(?<![\w-])(?:white|black)(?![\w-])", value
        ):
            value = _map_kvconfig_value(value, palette)
        out.append(f"{key}={value}")
    if out and base_text.endswith("\n"):
        return "\n".join(out) + "\n"
    return "\n".join(out)


def _read_kvantum_theme_text(text: str) -> str | None:
    section = ""
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            continue
        if section != "General" or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip().lower() == "theme":
            return value.strip()
    return None


def read_kvantum_theme(text: str) -> str | None:
    """Return the selected theme from kvantum.kvconfig text, if any."""
    return _read_kvantum_theme_text(text)


def _set_kvantum_theme_text(text: str, theme: str) -> str:
    lines = text.splitlines()
    section = ""
    general_index: int | None = None
    theme_index: int | None = None
    for index, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            if section == "General" and general_index is None:
                general_index = index
            continue
        if section != "General" or "=" not in stripped:
            continue
        key = stripped.split("=", 1)[0].strip()
        if key.lower() == "theme":
            theme_index = index
    if theme_index is not None:
        lines[theme_index] = f"theme={theme}"
    elif general_index is not None:
        lines.insert(general_index + 1, f"theme={theme}")
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("[General]")
        lines.append(f"theme={theme}")
    return "\n".join(lines) + "\n"


def set_kvantum_theme(text: str, theme: str) -> str:
    """Return kvantum.kvconfig text with ``[General] theme`` set."""
    return _set_kvantum_theme_text(text, theme)


def kvantum_theme_stamp(settings: dict) -> str:
    """Hash everything the generated Kvantum theme depends on."""
    digest = hashlib.sha256()
    digest.update(Path(__file__).read_bytes())
    digest.update(json.dumps(kvantum_palette(settings), sort_keys=True).encode("utf-8"))
    base_kvconfig, base_svg = _base_theme_paths()
    digest.update(base_kvconfig.read_bytes())
    digest.update(base_svg.read_bytes())
    return digest.hexdigest()


def kvantum_theme_expected_files() -> set[str]:
    return {
        ".peel-generated",
        f"{KVANTUM_THEME_NAME}.kvconfig",
        f"{KVANTUM_THEME_NAME}.svg",
    }


def kvantum_theme_is_current(settings: dict, target: Path) -> bool:
    """True when the generated Kvantum theme matches the current inputs."""
    try:
        marker = (target / ".peel-generated").read_text(encoding="utf-8")
    except OSError:
        return False
    expected_marker = (
        f"Generated by Peel Settings\n{kvantum_theme_stamp(settings)}"
    )
    if marker.strip() != expected_marker:
        return False
    return all((target / name).is_file() for name in kvantum_theme_expected_files())


def build_kvantum_theme(settings: dict) -> dict[str, bytes]:
    """Build the Peel Kvantum theme files as relative-path -> bytes."""
    palette = kvantum_palette(settings)
    stamp = kvantum_theme_stamp(settings)
    base_kvconfig, base_svg = _base_theme_paths()
    base_text = base_kvconfig.read_text(encoding="utf-8")
    svg = _remap_svg(base_svg.read_bytes(), palette)
    kvconfig = _kvconfig(settings, base_text, palette)
    return {
        ".peel-generated": (
            f"Generated by Peel Settings\n{stamp}\n"
        ).encode("utf-8"),
        f"{KVANTUM_THEME_NAME}.kvconfig": kvconfig.encode("utf-8"),
        f"{KVANTUM_THEME_NAME}.svg": svg,
    }

"""Shared paths and colour/format helpers for Peel generation."""

from __future__ import annotations

import colorsys
import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SETTINGS = BASE_DIR.parent / "settings.json"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "peel-settings"
BACKUP_DIR = CACHE_DIR / "backup"

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_IGNORED_DOMAINS = 512
LABEL_RE = re.compile(r"^[a-z0-9-]+$")


def deep_merge(base, override):
    if not isinstance(base, dict) or not isinstance(override, dict):
        return override
    merged = dict(base)
    for key, value in override.items():
        if key in merged:
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def clamp_int(value, low, high, default):
    try:
        number = round(float(value))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, int(number)))


def clamp_float(value, low, high, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def color(value, fallback):
    if isinstance(value, str) and HEX_RE.match(value):
        return value
    return fallback


def text(value, fallback, max_len=120):
    if isinstance(value, str):
        value = value.strip()
        if value:
            return value[:max_len]
    return fallback


def normalize_domain(value) -> str | None:
    """Normalize a pasted URL or domain to a lowercase hostname.

    Schedule, port, path, ``www.`` and a leading ``*.`` are dropped. IPv6
    literals keep their brackets so they can be matched in URLs directly.
    """
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    candidate = raw if "://" in raw else "//" + raw
    try:
        host = urlsplit(candidate).hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.strip().rstrip(".").lower()
    if not host:
        return None

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        if isinstance(address, ipaddress.IPv6Address):
            return f"[{address.compressed}]"
        return address.compressed

    if host.startswith("*."):
        host = host[2:]
    if host.startswith("www."):
        host = host[4:]
    if not host or len(host) > 253:
        return None
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if any(
        not label
        or len(label) > 63
        or label.startswith("-")
        or label.endswith("-")
        or not LABEL_RE.match(label)
        for label in host.split(".")
    ):
        return None
    return host


def normalize_domains(values) -> list[str]:
    """Keep valid, unique normalized domains in their original order."""
    if not isinstance(values, (list, tuple)):
        return []
    cleaned: list[str] = []
    for value in values:
        domain = normalize_domain(value)
        if domain and domain not in cleaned:
            cleaned.append(domain)
        if len(cleaned) >= MAX_IGNORED_DOMAINS:
            break
    return cleaned


def fmt_number(value) -> str:
    if abs(value - round(value)) < 0.05:
        return str(int(round(value)))
    return f"{value:.1f}".rstrip("0").rstrip(".")


def px(value) -> str:
    return f"{fmt_number(value)}px"


def mix_hex(first: str, second: str, ratio: float) -> str:
    ratio = max(0.0, min(1.0, ratio))
    a = [int(first[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(second[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * ratio):02x}" for x, y in zip(a, b))


def relative_luminance(value: str) -> float:
    channels = [int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(first: str, second: str) -> float:
    high, low = sorted(
        (relative_luminance(first), relative_luminance(second)), reverse=True
    )
    return (high + 0.05) / (low + 0.05)


def readable_on(background: str, dark: str, light: str) -> str:
    """Pick the text colour with the higher WCAG contrast against background."""
    if contrast_ratio(background, dark) >= contrast_ratio(background, light):
        return dark
    return light


def hex_to_hsl(value: str) -> tuple[float, float, float]:
    """Return (hue degrees, saturation 0-1, lightness 0-1) for a #rrggbb colour."""
    red, green, blue = (int(value[i : i + 2], 16) / 255 for i in (1, 3, 5))
    hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    return hue * 360.0, saturation, lightness


def hsl_to_hex(hue: float, saturation: float, lightness: float) -> str:
    """Build a #rrggbb colour from HSL values; hue wraps and S/L are clamped."""
    red, green, blue = colorsys.hls_to_rgb(
        (hue % 360.0) / 360.0,
        max(0.0, min(1.0, lightness)),
        max(0.0, min(1.0, saturation)),
    )
    return "#" + "".join(f"{round(channel * 255):02x}" for channel in (red, green, blue))


def hue_distance(first: float, second: float) -> float:
    """Shortest distance between two hue angles, in degrees (0-180)."""
    delta = abs((first - second) % 360.0)
    return min(delta, 360.0 - delta)


def shortest_hue_delta(origin: float, target: float) -> float:
    """Signed shortest rotation from origin to target, in degrees (-180-180)."""
    return (target - origin + 180.0) % 360.0 - 180.0


def ensure_contrast(value: str, background: str, minimum: float = 4.5) -> str:
    """Keep ``value`` when it is readable, otherwise nudge its lightness.

    Hue and saturation are preserved so wallpaper-derived colours stay
    recognisable; only the smallest lightness change needed to reach
    ``minimum`` WCAG contrast is applied.
    """
    if contrast_ratio(value, background) >= minimum:
        return value

    hue, saturation, lightness = hex_to_hsl(value)

    def reaches(level: float) -> bool:
        return contrast_ratio(hsl_to_hex(hue, saturation, level), background) >= minimum

    # Prefer the direction that needs the smaller change; either endpoint is
    # enough to prove the target is reachable.
    extremes = [level for level in (1.0, 0.0) if reaches(level)]
    if not extremes:
        endpoint = 1.0 if relative_luminance(background) < 0.5 else 0.0
        return hsl_to_hex(hue, saturation, endpoint)

    extreme = min(extremes, key=lambda level: abs(level - lightness))
    if extreme > lightness:
        low, high = lightness, extreme
        for _ in range(24):
            middle = (low + high) / 2.0
            if reaches(middle):
                high = middle
            else:
                low = middle
        return hsl_to_hex(hue, saturation, high)

    low, high = extreme, lightness
    for _ in range(24):
        middle = (low + high) / 2.0
        if reaches(middle):
            low = middle
        else:
            high = middle
    return hsl_to_hex(hue, saturation, low)


def alpha_hex(value: str, alpha: float) -> str:
    return value + f"{round(max(0.0, min(1.0, alpha)) * 255):02x}"


def mango_hex(value: str) -> str:
    return "0x" + value[1:].lower() + "ff"


def rgba_css(value: str, alpha: float) -> str:
    red, green, blue = (int(value[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({red}, {green}, {blue}, {fmt_number(alpha)})"


def rgb_components(value: str) -> str:
    return ", ".join(str(int(value[i : i + 2], 16)) for i in (1, 3, 5))


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_if_changed(path: Path, content: str) -> bool:
    """Write atomically only when the file content differs.

    Avoiding no-op rewrites keeps file watchers (eww, the launcher and the
    system-sync path unit) from reacting to an Apply that did not actually
    change their inputs.
    """
    try:
        if path.read_text(encoding="utf-8") == content:
            return False
    except (OSError, UnicodeDecodeError):
        pass
    atomic_write(path, content)
    return True

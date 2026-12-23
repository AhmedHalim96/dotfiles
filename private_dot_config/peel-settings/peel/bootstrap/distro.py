"""Cross-distro detection for ``peel bootstrap``.

The bootstrap only needs a small, stable surface: the distro family tells it
which package manager and package-name mapping to use.  Everything else
(compositor, Peel generators, chezmoi) is distro-agnostic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

OS_RELEASE_PATH = Path("/etc/os-release")

SUPPORTED_FAMILIES = ("arch", "fedora", "debian")

_FAMILY_IDS = {
    "arch": {
        "arch",
        "archarm",
        "artix",
        "cachyos",
        "endeavouros",
        "garuda",
        "manjaro",
    },
    "fedora": {
        "almalinux",
        "bazzite",
        "centos",
        "fedora",
        "kinoite",
        "nobara",
        "rhel",
        "rocky",
        "silverblue",
        "ultramarine",
    },
    "debian": {
        "debian",
        "elementary",
        "kali",
        "linuxmint",
        "neon",
        "pop",
        "raspbian",
        "ubuntu",
        "zorin",
    },
}

FAMILY_LABELS = {
    "arch": "Arch Linux",
    "fedora": "Fedora",
    "debian": "Debian",
}


class UnsupportedDistro(RuntimeError):
    """Raised when ``/etc/os-release`` does not name a supported family."""


@dataclass(frozen=True)
class Distro:
    id: str
    family: str
    name: str
    pretty_name: str
    version: str = ""
    version_id: str = ""
    os_release: Mapping[str, str] = field(default_factory=dict)


def parse_os_release(text: str) -> dict[str, str]:
    """Parse the subset of ``os-release(5)`` Peel needs."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not key or not key.replace("_", "").isalnum():
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            quote = value[0]
            value = value[1:-1]
            if quote == '"':
                value = (
                    value.replace("\\n", "\n")
                    .replace("\\t", "\t")
                    .replace("\\r", "\r")
                    .replace('\\"', '"')
                    .replace("\\\\", "\\")
                )
        values[key] = value
    return values


def family_for(os_release: Mapping[str, str]) -> str | None:
    """Map an ``os-release`` mapping to one of ``SUPPORTED_FAMILIES``."""
    candidates: list[str] = []
    for key in ("ID", "ID_LIKE"):
        raw = (os_release.get(key) or "").strip().casefold()
        if raw:
            candidates.extend(part for part in raw.replace(",", " ").split() if part)
    for token in candidates:
        for family, ids in _FAMILY_IDS.items():
            if token in ids:
                return family
    return None


def distro_from_os_release(
    os_release: Mapping[str, str], *, source: Path | None = None
) -> Distro:
    family = family_for(os_release)
    if family is None:
        pretty = (
            os_release.get("PRETTY_NAME")
            or os_release.get("NAME")
            or os_release.get("ID")
            or "unknown Linux"
        )
        where = f" ({source})" if source is not None else ""
        raise UnsupportedDistro(
            f"Unsupported distribution{where}: {pretty}. "
            "peel bootstrap supports Arch, Fedora and Debian families."
        )
    name = os_release.get("NAME") or FAMILY_LABELS[family]
    pretty = os_release.get("PRETTY_NAME") or name
    return Distro(
        id=(os_release.get("ID") or family).casefold(),
        family=family,
        name=name,
        pretty_name=pretty,
        version=os_release.get("VERSION") or "",
        version_id=os_release.get("VERSION_ID") or "",
        os_release=dict(os_release),
    )


def detect_distro(path: Path | str = OS_RELEASE_PATH) -> Distro:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UnsupportedDistro(f"Cannot read {path}: {exc}") from exc
    return distro_from_os_release(parse_os_release(text), source=path)


def distro_for_family(family: str) -> Distro:
    """Return a synthetic distro for tests and ``--distro`` dry runs."""
    family = family.casefold()
    if family not in SUPPORTED_FAMILIES:
        raise UnsupportedDistro(
            f"Unsupported distribution family {family!r}; "
            f"choose from: {', '.join(SUPPORTED_FAMILIES)}"
        )
    label = FAMILY_LABELS[family]
    return Distro(
        id=family,
        family=family,
        name=label,
        pretty_name=label,
        os_release={"ID": family, "NAME": label, "PRETTY_NAME": label},
    )


def resolve_distro(
    override: str | None, *, path: Path | str = OS_RELEASE_PATH
) -> Distro:
    if not override or override.casefold() == "auto":
        return detect_distro(path)
    return distro_for_family(override)

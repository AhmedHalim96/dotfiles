"""Target directories and Floorp profile resolution for Peel settings."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TargetDirs:
    eww: Path = field(default_factory=lambda: Path.home() / ".config/eww")
    mango: Path = field(default_factory=lambda: Path.home() / ".config/mango")
    kitty: Path = field(default_factory=lambda: Path.home() / ".config/kitty")
    fuzzel: Path = field(default_factory=lambda: Path.home() / ".config/fuzzel")
    strata: Path = field(default_factory=lambda: Path.home() / ".config/strata")
    yazi: Path = field(default_factory=lambda: Path.home() / ".config/yazi")
    nvim: Path = field(default_factory=lambda: Path.home() / ".config/nvim")
    zed: Path = field(default_factory=lambda: Path.home() / ".config/zed")
    starship: Path = field(
        default_factory=lambda: Path.home() / ".config/starship.toml"
    )
    copyq: Path = field(default_factory=lambda: Path.home() / ".config/copyq")
    swaync: Path = field(default_factory=lambda: Path.home() / ".config/swaync")
    # Notification overlay config/style generated for peel-notify-ui.service.
    bar: Path = field(default_factory=lambda: Path.home() / ".config/peel-bar")
    dock: Path = field(default_factory=lambda: Path.home() / ".config/peel-dock")
    launcher: Path = field(
        default_factory=lambda: Path.home() / ".config/peel-launcher"
    )
    peel: Path = field(default_factory=lambda: Path.home() / ".config/peel")
    kvantum: Path = field(default_factory=lambda: Path.home() / ".config/Kvantum")
    gtklock: Path = field(default_factory=lambda: Path.home() / ".config/gtklock")
    themes: Path = field(default_factory=lambda: Path.home() / ".local/share/themes")
    applications: Path = field(
        default_factory=lambda: Path.home() / ".local/share/applications"
    )
    gtk3: Path = field(default_factory=lambda: Path.home() / ".config/gtk-3.0")
    gtk4: Path = field(default_factory=lambda: Path.home() / ".config/gtk-4.0")
    systemd_user: Path = field(
        default_factory=lambda: Path.home() / ".config/systemd/user"
    )
    runtime: Path = field(
        default_factory=lambda: Path.home() / ".local/share/peel-settings"
    )
    floorp_base: Path = field(default_factory=lambda: Path.home() / ".floorp")
    floorp: Path | None = None

    def __post_init__(self):
        if self.floorp is None:
            self.floorp = floorp_profile_dirs(self.floorp_base)


def floorp_profile_dirs(base: Path, override: str = "") -> Path | None:
    """Resolve the active Floorp profile, or a pinned relative/absolute path."""
    base = base.expanduser()
    if override:
        candidate = Path(override).expanduser()
        if not candidate.is_absolute():
            candidate = base / candidate
        return candidate if candidate.is_dir() else None

    profiles_ini = base / "profiles.ini"
    names: dict[str, str] = {}
    default = ""
    fallback = ""
    try:
        text = profiles_ini.read_text(encoding="utf-8")
    except OSError:
        text = ""
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if section.startswith("Profile") and key == "Path":
            names[section] = value
            if not fallback:
                fallback = value
        elif section.startswith("Install") and key == "Default":
            default = value
        elif section == "General" and key == "Default":
            default = default or value

    for relative in (default, fallback):
        if not relative:
            continue
        candidate = Path(relative).expanduser()
        if not candidate.is_absolute():
            candidate = base / candidate
        if (candidate / "prefs.js").exists():
            return candidate

    try:
        candidates = [
            child
            for child in base.iterdir()
            if child.is_dir() and (child / "prefs.js").exists()
        ]
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda path: (path / "prefs.js").stat().st_mtime)


def resolve_floorp(dirs: TargetDirs, settings: dict) -> Path | None:
    profile = ((settings.get("apps") or {}).get("floorp") or {}).get("profile") or ""
    if profile:
        dirs.floorp = floorp_profile_dirs(dirs.floorp_base, profile)
    elif dirs.floorp is None:
        dirs.floorp = floorp_profile_dirs(dirs.floorp_base)
    return dirs.floorp

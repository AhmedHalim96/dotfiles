"""Fast icon-name resolution for the native launcher.

``Gtk.IconTheme`` builds a full theme index on first use.  On systems with
large icon themes (for example Papirus, which ships tens of thousands of
SVGs) that costs hundreds of milliseconds before the launcher can paint.  The
launcher only needs the icon files for the handful of visible rows, so this
module resolves names directly against the directories declared in
``index.theme`` and returns absolute file paths for :class:`Gtk.Image`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_THEME_EXTENSIONS = (".svg", ".png")
_PIXMAP_EXTENSIONS = (".png", ".svg", ".xpm")
_FALLBACK_SIZES = (24, 32, 48, 16, 64, 128, 22, 256)


def _data_home() -> Path:
    override = os.environ.get("XDG_DATA_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".local" / "share"


def _data_dirs() -> list[Path]:
    raw = os.environ.get("XDG_DATA_DIRS", "").strip()
    if not raw:
        raw = "/usr/local/share:/usr/share"
    return [Path(part).expanduser() for part in raw.split(":") if part]


def _unique_paths(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    ordered: list[Path] = []
    for path in paths:
        key = str(path)
        if key not in seen:
            seen.add(key)
            ordered.append(path)
    return ordered


def search_icon_roots() -> list[Path]:
    """Return icon-theme parent directories in lookup order."""
    roots = [
        _data_home() / "icons",
        Path.home() / ".icons",
    ]
    roots.extend(base / "icons" for base in _data_dirs())
    return _unique_paths(roots)


def search_pixmap_roots() -> list[Path]:
    """Return legacy pixmap directories in lookup order."""
    roots = [_data_home() / "pixmaps"]
    roots.extend(base / "pixmaps" for base in _data_dirs())
    return _unique_paths(roots)


@dataclass(frozen=True)
class _ThemeDir:
    relative: str
    size: int
    scale: int
    scalable: bool
    context: str


def _parse_int(value: str | None, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _parse_index(path: Path) -> tuple[list[_ThemeDir], list[str]]:
    """Parse an ``index.theme`` into relative dirs and inherited themes.

    A small hand-written parser is used instead of ``configparser``: hicolor's
    index has hundreds of sections and parsing it takes a noticeable part of
    launcher startup otherwise.
    """
    icon_dirs: list[str] = []
    scaled_dirs: list[str] = []
    inherits: list[str] = []
    sections: dict[str, dict[str, str]] = {}
    current: str | None = None
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    current = line[1:-1].strip()
                    if current != "Icon Theme":
                        sections.setdefault(current, {})
                    continue
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip()
                if current == "Icon Theme":
                    if key == "Inherits":
                        inherits = [
                            part
                            for part in (
                                item.strip()
                                for item in value.replace(",", " ").split()
                            )
                            if part
                        ]
                    elif key == "Directories":
                        icon_dirs = [
                            item.strip()
                            for item in value.split(",")
                            if item.strip()
                        ]
                    elif key == "ScaledDirectories":
                        scaled_dirs = [
                            item.strip()
                            for item in value.split(",")
                            if item.strip()
                        ]
                elif current is not None and key in (
                    "Size",
                    "Scale",
                    "Type",
                    "Context",
                ):
                    sections[current][key.lower()] = value
    except OSError:
        return [], []

    dirs: list[_ThemeDir] = []
    seen: set[str] = set()
    for subdir in (*icon_dirs, *scaled_dirs):
        if (
            not subdir
            or subdir in seen
            or subdir.startswith("/")
            or ".." in Path(subdir).parts
        ):
            continue
        seen.add(subdir)
        values = sections.get(subdir)
        if values is None:
            continue
        size = _parse_int(values.get("size"), 48)
        scale = _parse_int(values.get("scale"), 1)
        if scale != 1:
            # The launcher renders into a logical-pixel Gtk.Image; 1x theme
            # dirs keep the search list small and resolution fast.
            continue
        dirs.append(
            _ThemeDir(
                relative=subdir,
                size=max(1, size),
                scale=scale,
                scalable=values.get("type", "").strip().lower() == "scalable",
                context=values.get("context", "").strip().lower(),
            )
        )
    return dirs, inherits


class IconResolver:
    """Resolve icon names to files without initializing GtkIconTheme."""

    def __init__(
        self,
        theme: str = "",
        size: int = 30,
        *,
        icon_roots: list[Path] | None = None,
        pixmap_roots: list[Path] | None = None,
    ):
        self.theme = str(theme or "").strip() or "hicolor"
        try:
            self.size = max(16, min(64, int(size)))
        except (TypeError, ValueError):
            self.size = 30
        self._icon_roots = (
            list(icon_roots)
            if icon_roots is not None
            else search_icon_roots()
        )
        self._pixmap_roots = (
            list(pixmap_roots)
            if pixmap_roots is not None
            else search_pixmap_roots()
        )
        self._dirs: list[Path] | None = None
        self._cache: dict[str, str | None] = {}

    def _theme_template(
        self, name: str
    ) -> tuple[list[_ThemeDir], list[str], list[Path]]:
        """Return a theme's dir template, inherited names and root dirs.

        A theme can exist in several data roots (for example a user copy in
        ``~/.local/share/icons/Papirus`` plus the system-wide copy).  The first
        ``index.theme`` found supplies the directory template, which is then
        applied to every root containing the theme directory.  This also finds
        user icons in themes without their own ``index.theme`` (commonly
        ``~/.local/share/icons/hicolor``).
        """
        by_relative: dict[str, _ThemeDir] = {}
        inherits: list[str] = []
        roots: list[Path] = []
        for root in self._icon_roots:
            theme_dir = root / name
            if not theme_dir.is_dir():
                continue
            roots.append(theme_dir)
            index = theme_dir / "index.theme"
            if not index.is_file():
                continue
            parsed_dirs, parsed_inherits = _parse_index(index)
            if parsed_dirs and not inherits:
                inherits = parsed_inherits
            for entry in parsed_dirs:
                by_relative.setdefault(entry.relative, entry)
        return list(by_relative.values()), inherits, roots

    def _load_dirs(self) -> list[Path]:
        if self._dirs is not None:
            return self._dirs
        parsed: dict[str, tuple[list[_ThemeDir], list[str], list[Path]]] = {}

        def theme_data(
            name: str,
        ) -> tuple[list[_ThemeDir], list[str], list[Path]]:
            if name not in parsed:
                parsed[name] = self._theme_template(name)
            return parsed[name]

        chain: list[str] = []
        queue = [self.theme]
        visited: set[str] = set()
        while queue:
            name = queue.pop(0)
            if name in visited:
                continue
            visited.add(name)
            dirs, inherited, roots = theme_data(name)
            if dirs or roots:
                chain.append(name)
                for child in inherited:
                    if child not in visited:
                        queue.append(child)
        if "hicolor" not in visited:
            chain.append("hicolor")

        ordered: list[Path] = []
        seen: set[str] = set()
        desired = self.size
        context_order = {
            "applications": 0,
            "actions": 1,
            "places": 2,
            "mimetypes": 3,
            "categories": 4,
            "status": 5,
            "devices": 6,
        }
        for name in chain:
            dirs, _inherits, roots = theme_data(name)
            if not dirs:
                dirs = [
                    _ThemeDir(f"{size}x{size}/apps", size, 1, False, "applications")
                    for size in _FALLBACK_SIZES
                ]
            template = sorted(
                dirs,
                key=lambda d: (
                    0 if d.scale == 1 else 1,
                    0 if d.size >= desired else 1,
                    abs(d.size - desired),
                    context_order.get(d.context, 8),
                    0 if d.scalable else 1,
                    d.relative,
                ),
            )
            for root_dir in roots:
                for entry in template:
                    candidate = root_dir / entry.relative
                    key = str(candidate)
                    if key in seen:
                        continue
                    try:
                        if not candidate.is_dir():
                            continue
                    except OSError:
                        continue
                    seen.add(key)
                    ordered.append(candidate)
        self._dirs = ordered
        return ordered

    def resolve(self, icon_name: str) -> str | None:
        """Return an absolute icon file path for *icon_name*, or ``None``."""
        name = str(icon_name or "").strip()
        if not name:
            return None
        if name in self._cache:
            return self._cache[name]
        if "/" in name or name.startswith("~"):
            path = Path(name).expanduser()
            result = str(path) if path.is_file() else None
            self._cache[name] = result
            return result

        suffix = Path(name).suffix.lower()
        has_extension = suffix in {".svg", ".png", ".xpm", ".icon"}
        theme_names = (name,) if has_extension else tuple(
            f"{name}{ext}" for ext in _THEME_EXTENSIONS
        )
        for directory in self._load_dirs():
            for filename in theme_names:
                candidate = directory / filename
                try:
                    if candidate.is_file():
                        result = str(candidate)
                        self._cache[name] = result
                        return result
                except OSError:
                    continue
        pixmap_names = (name,) if has_extension else tuple(
            f"{name}{ext}" for ext in _PIXMAP_EXTENSIONS
        )
        for directory in self._pixmap_roots:
            for filename in pixmap_names:
                candidate = directory / filename
                try:
                    if candidate.is_file():
                        result = str(candidate)
                        self._cache[name] = result
                        return result
                except OSError:
                    continue
        self._cache[name] = None
        return None

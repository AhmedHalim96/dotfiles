"""Read and manage launch-game Wine game entries and desktop files.

The launch-game script stores global defaults and per-game options in
``~/.config/game-launcher/config.json`` and writes ``.desktop`` files into
``~/.local/share/applications``.  These helpers are GTK-free so they can be
unit-tested and reused by the Games settings page.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .dock_entries import desktop_exec_argv

DEFAULT_LAUNCHER_CONFIG = {
    "resolution": {"width": "1920", "height": "1080"},
    "display": {"refresh_rate": "180", "fullscreen": True},
    "paths": {
        "default_prefix": "~/.local/share/wineprefixes/default",
        "wine_bin": "wine",
    },
    "features": {
        "use_prime": True,
        "use_gamemode": True,
        "use_mangohud": True,
        "skip_launcher": False,
    },
    "steamgriddb": {"api_key": ""},
    "games": {},
}
DEFAULT_PATHS = DEFAULT_LAUNCHER_CONFIG["paths"]
DEFAULT_FEATURES = DEFAULT_LAUNCHER_CONFIG["features"]
DESKTOP_STANDARD_KEYS = {
    "Name",
    "Comment",
    "Exec",
    "Icon",
    "Type",
    "Terminal",
    "Categories",
    "StartupNotify",
}
GENERIC_DIR_NAMES = {
    "bin",
    "x64",
    "x86",
    "win64",
    "win32",
    "game",
    "games",
    "build",
    "pc",
    "system",
    "system32",
    "data",
    "retail",
    "release",
    "shipping",
    "content",
    "windows",
    "win",
    "64",
    "32",
    "program files",
    "program files (x86)",
    "mnt",
    "media",
    "home",
    "users",
}
SGDB_ID_KEY = "X-Game-Launcher-SteamGridDBId"
SGDB_URL_KEY = "X-Game-Launcher-SteamGridDBUrl"
SGDB_KEYS = {SGDB_ID_KEY, SGDB_URL_KEY}


@dataclass(frozen=True)
class Game:
    exe: str
    name: str
    prefix: str
    wine_bin: str
    use_prime: bool
    use_mangohud: bool
    use_gamemode: bool
    skip_launcher: bool
    icon: str = "applications-games"
    desktop_path: Path | None = None
    desktop_id: str = ""
    config_key: str = ""
    sgdb_id: str = ""
    sgdb_url: str = ""
    extra_desktop: tuple[tuple[str, str], ...] = ()

    @property
    def in_config(self) -> bool:
        return bool(self.config_key)

    @property
    def has_desktop(self) -> bool:
        return self.desktop_path is not None

    def options_summary(self) -> str:
        options: list[str] = []
        if self.use_prime:
            options.append("prime-run")
        if self.use_mangohud:
            options.append("MangoHud")
        if self.use_gamemode:
            options.append("GameMode")
        if self.skip_launcher:
            options.append("--skip-launcher")
        return ", ".join(options) if options else "No wrappers"


def default_config_path() -> Path:
    home = Path(os.environ.get("HOME") or Path.home()).expanduser()
    return home / ".config" / "game-launcher" / "config.json"


def default_applications_dir() -> Path:
    home = Path(os.environ.get("HOME") or Path.home()).expanduser()
    return home / ".local" / "share" / "applications"


def find_launch_game(launcher_path: str | Path | None = None) -> str | None:
    if launcher_path is not None:
        candidate = Path(launcher_path).expanduser()
        return str(candidate) if candidate.is_file() else None
    home = Path(os.environ.get("HOME") or Path.home()).expanduser()
    local = home / ".local" / "bin" / "launch-game"
    if local.is_file():
        return str(local)
    return shutil.which("launch-game")


def _deep_merge(base, override):
    result = copy.deepcopy(base)
    if not isinstance(override, dict):
        return result
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_launcher_config(
    path: str | Path | None = None, *, strict: bool = False
) -> dict:
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        return copy.deepcopy(DEFAULT_LAUNCHER_CONFIG)
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        if strict:
            raise ValueError(
                f"Could not read launcher config {target}: {exc}"
            ) from exc
        loaded = {}
    if not isinstance(loaded, dict):
        if strict:
            raise ValueError(f"Launcher config {target} must be a JSON object")
        loaded = {}
    config = _deep_merge(DEFAULT_LAUNCHER_CONFIG, loaded)
    if not isinstance(config.get("games"), dict):
        config["games"] = {}
    return config


def _atomic_write(path: Path, text: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def save_launcher_config(config: dict, path: str | Path | None = None) -> Path:
    target = Path(path).expanduser() if path is not None else default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, json.dumps(config, indent=4), 0o600)
    return target


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(value)


def _normalize_exe(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    return os.path.abspath(os.path.expanduser(raw))


def split_identifier(name: str) -> str:
    name = re.sub(r"\.(exe|bat|cmd|lnk)$", "", name, flags=re.IGNORECASE)
    name = name.replace("_", " ").replace("-", " ")
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    name = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    name = re.sub(r"(?<=[a-zA-Z])(?=[0-9])", " ", name)
    name = re.sub(r"(?<=[0-9])(?=[a-zA-Z])", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def _fallback_name(exe: str) -> str:
    path = Path(exe)
    base = split_identifier(path.name).title()
    if base and base.casefold() not in GENERIC_DIR_NAMES:
        return base
    home = Path.home()
    for parent in path.parents:
        if parent == parent.parent or parent == home:
            break
        candidate = split_identifier(parent.name).title()
        if candidate and candidate.casefold() not in GENERIC_DIR_NAMES:
            return candidate
    return base or "Game"


def _desktop_pairs(path: Path) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    section = ""
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1]
                    continue
                if section != "Desktop Entry" or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if not key or "[" in key:
                    continue
                pairs.append((key, value.strip()))
    except OSError:
        return []
    return pairs


def _desktop_dict(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for key, value in _desktop_pairs(path):
        data.setdefault(key, value)
    return data


def _launch_game_argv(exec_line: str) -> list[str]:
    argv = desktop_exec_argv(exec_line)
    if len(argv) < 2:
        return []
    program = Path(argv[0]).name.casefold()
    if program not in ("launch-game", "launch-game.py"):
        return []
    return argv


def _desktop_game_info(path: Path) -> dict | None:
    data = _desktop_dict(path)
    argv = _launch_game_argv(data.get("Exec", ""))
    if not argv:
        return None
    exe = _normalize_exe(argv[1])
    if not exe:
        return None
    extra: list[tuple[str, str]] = []
    for key, value in _desktop_pairs(path):
        if key in DESKTOP_STANDARD_KEYS or key in SGDB_KEYS:
            continue
        extra.append((key, value))
    return {
        "exe": exe,
        "name": data.get("Name") or _fallback_name(exe),
        "prefix_arg": argv[2] if len(argv) >= 3 else "",
        "icon": data.get("Icon") or "applications-games",
        "sgdb_id": data.get(SGDB_ID_KEY, ""),
        "sgdb_url": data.get(SGDB_URL_KEY, ""),
        "extra": tuple(extra),
        "data": data,
    }


def _normalized_games_config(config: dict) -> dict[str, tuple[str, dict]]:
    result: dict[str, tuple[str, dict]] = {}
    games = config.get("games")
    if not isinstance(games, dict):
        return result
    for key, value in games.items():
        if not isinstance(value, dict):
            continue
        normalized = _normalize_exe(str(key))
        if not normalized:
            continue
        result.setdefault(normalized, (str(key), value))
    return result


def _desktop_references_exe(
    applications_dir: Path,
    exe: str,
    *,
    exclude_paths: tuple[Path | None, ...] = (),
) -> bool:
    excluded = {Path(path) for path in exclude_paths if path is not None}
    if not applications_dir.is_dir():
        return False
    target = _normalize_exe(exe)
    for path in sorted(applications_dir.glob("*.desktop")):
        if path in excluded or not path.is_file():
            continue
        info = _desktop_game_info(path)
        if info is not None and info["exe"] == target:
            return True
    return False


def list_games(
    config_path: str | Path | None = None,
    applications_dir: str | Path | None = None,
) -> list[Game]:
    config = load_launcher_config(config_path)
    app_dir = (
        Path(applications_dir).expanduser()
        if applications_dir is not None
        else default_applications_dir()
    )
    global_paths = {
        **DEFAULT_PATHS,
        **(config.get("paths") if isinstance(config.get("paths"), dict) else {}),
    }
    global_features = {
        **DEFAULT_FEATURES,
        **(
            config.get("features")
            if isinstance(config.get("features"), dict)
            else {}
        ),
    }
    configured = _normalized_games_config(config)
    games: list[Game] = []
    seen_exes: set[str] = set()

    if app_dir.is_dir():
        for path in sorted(app_dir.glob("*.desktop")):
            if not path.is_file():
                continue
            info = _desktop_game_info(path)
            if info is None:
                continue
            exe = info["exe"]
            config_key = ""
            entry: dict = {}
            if exe in configured:
                config_key, entry = configured[exe]
            paths = {
                **global_paths,
                **(entry.get("paths") if isinstance(entry.get("paths"), dict) else {}),
            }
            features = {
                **global_features,
                **(
                    entry.get("features")
                    if isinstance(entry.get("features"), dict)
                    else {}
                ),
            }
            prefix = str(paths.get("default_prefix") or "").strip()
            if not entry and info["prefix_arg"]:
                prefix = info["prefix_arg"]
            if not prefix:
                prefix = str(
                    global_paths.get("default_prefix")
                    or DEFAULT_PATHS["default_prefix"]
                )
            games.append(
                Game(
                    exe=exe,
                    name=info["name"],
                    prefix=prefix,
                    wine_bin=str(paths.get("wine_bin") or "wine"),
                    use_prime=_as_bool(
                        features.get("use_prime"), DEFAULT_FEATURES["use_prime"]
                    ),
                    use_mangohud=_as_bool(
                        features.get("use_mangohud"),
                        DEFAULT_FEATURES["use_mangohud"],
                    ),
                    use_gamemode=_as_bool(
                        features.get("use_gamemode"),
                        DEFAULT_FEATURES["use_gamemode"],
                    ),
                    skip_launcher=_as_bool(
                        features.get("skip_launcher"),
                        DEFAULT_FEATURES["skip_launcher"],
                    ),
                    icon=info["icon"],
                    desktop_path=path,
                    desktop_id=path.name,
                    config_key=config_key,
                    sgdb_id=info["sgdb_id"],
                    sgdb_url=info["sgdb_url"],
                    extra_desktop=info["extra"],
                )
            )
            seen_exes.add(exe)

    for exe, (config_key, entry) in configured.items():
        if exe in seen_exes:
            continue
        paths = {
            **global_paths,
            **(entry.get("paths") if isinstance(entry.get("paths"), dict) else {}),
        }
        features = {
            **global_features,
            **(
                entry.get("features")
                if isinstance(entry.get("features"), dict)
                else {}
            ),
        }
        games.append(
            Game(
                exe=exe,
                name=_fallback_name(exe),
                prefix=str(
                    paths.get("default_prefix")
                    or DEFAULT_PATHS["default_prefix"]
                ),
                wine_bin=str(paths.get("wine_bin") or "wine"),
                use_prime=_as_bool(
                    features.get("use_prime"), DEFAULT_FEATURES["use_prime"]
                ),
                use_mangohud=_as_bool(
                    features.get("use_mangohud"),
                    DEFAULT_FEATURES["use_mangohud"],
                ),
                use_gamemode=_as_bool(
                    features.get("use_gamemode"),
                    DEFAULT_FEATURES["use_gamemode"],
                ),
                skip_launcher=_as_bool(
                    features.get("skip_launcher"),
                    DEFAULT_FEATURES["skip_launcher"],
                ),
                config_key=config_key,
            )
        )

    games.sort(key=lambda game: (game.name.casefold(), game.exe.casefold()))
    return games


def desktop_string(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().replace("\\", "\\\\")


def quote_exec_arg(arg: str) -> str:
    arg = str(arg or "").replace("%", "%%")
    if not arg or re.search(r'[\s"\'\\$`<>~|&;*?#()]', arg):
        arg = (
            arg.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("`", "\\`")
            .replace("$", "\\$")
        )
        return f'"{arg}"'
    return arg


def desktop_filename(name: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._'-]+", "_", name).strip("._")
    return f"{safe or 'game'}.desktop"


def _validate_text(label: str, value: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ValueError(f"{label} is required")
    if any(ord(char) < 32 for char in value):
        raise ValueError(f"{label} must be a single line")
    return cleaned


def _available_desktop_path(
    applications_dir: Path,
    filename: str,
    old_path: Path | None = None,
) -> Path:
    target = applications_dir / filename
    if old_path is not None and target == old_path:
        return target
    if not target.exists():
        return target
    stem = target.stem
    counter = 2
    while True:
        candidate = applications_dir / f"{stem}_{counter}.desktop"
        if not candidate.exists():
            return candidate
        counter += 1


def _desktop_content(
    launcher: str,
    exe: str,
    prefix: str,
    name: str,
    icon: str,
    sgdb_id: str,
    sgdb_url: str,
    extra: tuple[tuple[str, str], ...],
) -> str:
    exec_line = " ".join(
        quote_exec_arg(part) for part in (launcher, exe, prefix)
    )
    lines = [
        "[Desktop Entry]",
        f"Name={desktop_string(name)}",
        "Comment=Launched via custom Python launcher",
        f"Exec={exec_line}",
        f"Icon={icon or 'applications-games'}",
        "Type=Application",
        "Terminal=false",
        "Categories=Game;",
        "StartupNotify=true",
    ]
    if sgdb_id:
        lines.append(f"{SGDB_ID_KEY}={desktop_string(sgdb_id)}")
    if sgdb_url:
        lines.append(f"{SGDB_URL_KEY}={desktop_string(sgdb_url)}")
    for key, value in extra:
        if key in DESKTOP_STANDARD_KEYS or key in SGDB_KEYS:
            continue
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def save_game(
    *,
    name: str,
    exe: str,
    prefix: str = "",
    wine_bin: str = "",
    use_prime: bool = True,
    use_mangohud: bool = True,
    use_gamemode: bool = True,
    skip_launcher: bool = False,
    icon: str = "",
    original: Game | None = None,
    config_path: str | Path | None = None,
    applications_dir: str | Path | None = None,
    launcher_path: str | Path | None = None,
) -> Game:
    config_file = (
        Path(config_path).expanduser()
        if config_path is not None
        else default_config_path()
    )
    app_dir = (
        Path(applications_dir).expanduser()
        if applications_dir is not None
        else default_applications_dir()
    )
    config = load_launcher_config(config_file, strict=True)
    global_paths = {
        **DEFAULT_PATHS,
        **(config.get("paths") if isinstance(config.get("paths"), dict) else {}),
    }

    clean_name = desktop_string(_validate_text("Game name", name))
    if not clean_name:
        raise ValueError("Game name is required")
    raw_exe = _validate_text("Executable path", exe)
    normalized_exe = _normalize_exe(raw_exe)
    if not normalized_exe:
        raise ValueError("Executable path is required")
    if Path(normalized_exe).is_dir():
        raise ValueError("Executable path points to a folder")
    clean_prefix = str(prefix or "").strip()
    if not clean_prefix:
        clean_prefix = str(
            global_paths.get("default_prefix") or DEFAULT_PATHS["default_prefix"]
        )
    if any(ord(char) < 32 for char in clean_prefix):
        raise ValueError("Wine prefix must be a single line")
    clean_wine = str(wine_bin or "").strip()
    if not clean_wine:
        clean_wine = str(global_paths.get("wine_bin") or "wine")
    if any(ord(char) < 32 for char in clean_wine):
        raise ValueError("Wine binary must be a single line")
    clean_icon = str(icon or "").strip()
    if any(ord(char) < 32 for char in clean_icon):
        raise ValueError("Icon must be a single line")
    if not clean_icon:
        clean_icon = "applications-games"
    clean_icon = desktop_string(clean_icon)

    launcher = find_launch_game(launcher_path)
    if not launcher:
        launcher = str(
            Path(os.environ.get("HOME") or Path.home())
            / ".local"
            / "bin"
            / "launch-game"
        )

    old_desktop_path = (
        Path(original.desktop_path)
        if original is not None and original.desktop_path is not None
        else None
    )
    filename = desktop_filename(clean_name)
    target_desktop = _available_desktop_path(
        app_dir, filename, old_desktop_path
    )

    sgdb_id = original.sgdb_id if original is not None else ""
    sgdb_url = original.sgdb_url if original is not None else ""
    extra = original.extra_desktop if original is not None else ()
    content = _desktop_content(
        launcher,
        normalized_exe,
        clean_prefix,
        clean_name,
        clean_icon,
        sgdb_id,
        sgdb_url,
        tuple(extra),
    )
    _atomic_write(target_desktop, content, 0o755)
    if (
        old_desktop_path is not None
        and old_desktop_path != target_desktop
        and old_desktop_path.is_file()
    ):
        try:
            old_desktop_path.unlink()
        except OSError:
            pass

    games = config.setdefault("games", {})
    if not isinstance(games, dict):
        games = {}
        config["games"] = games
    existing_entry = games.get(normalized_exe)
    entry = copy.deepcopy(existing_entry) if isinstance(existing_entry, dict) else {}
    paths = (
        copy.deepcopy(entry.get("paths"))
        if isinstance(entry.get("paths"), dict)
        else {}
    )
    paths.update({"default_prefix": clean_prefix, "wine_bin": clean_wine})
    features = (
        copy.deepcopy(entry.get("features"))
        if isinstance(entry.get("features"), dict)
        else {}
    )
    features.update(
        {
            "use_prime": bool(use_prime),
            "use_mangohud": bool(use_mangohud),
            "use_gamemode": bool(use_gamemode),
            "skip_launcher": bool(skip_launcher),
        }
    )
    entry["paths"] = paths
    entry["features"] = features
    entry["desktop_created"] = True
    games[normalized_exe] = entry

    if (
        original is not None
        and original.config_key
        and original.config_key != normalized_exe
        and _normalize_exe(original.config_key) != normalized_exe
    ):
        still_referenced = _desktop_references_exe(
            app_dir,
            original.exe,
            exclude_paths=(old_desktop_path, target_desktop),
        )
        if not still_referenced:
            games.pop(original.config_key, None)

    save_launcher_config(config, config_file)
    return Game(
        exe=normalized_exe,
        name=clean_name,
        prefix=clean_prefix,
        wine_bin=clean_wine,
        use_prime=bool(use_prime),
        use_mangohud=bool(use_mangohud),
        use_gamemode=bool(use_gamemode),
        skip_launcher=bool(skip_launcher),
        icon=clean_icon,
        desktop_path=target_desktop,
        desktop_id=target_desktop.name,
        config_key=normalized_exe,
        sgdb_id=sgdb_id,
        sgdb_url=sgdb_url,
        extra_desktop=tuple(extra),
    )


def delete_game(
    game: Game,
    *,
    config_path: str | Path | None = None,
    applications_dir: str | Path | None = None,
) -> bool:
    config_file = (
        Path(config_path).expanduser()
        if config_path is not None
        else default_config_path()
    )
    app_dir = (
        Path(applications_dir).expanduser()
        if applications_dir is not None
        else default_applications_dir()
    )
    removed = False
    old_desktop = Path(game.desktop_path) if game.desktop_path else None
    config = None
    if game.config_key or game.in_config or (old_desktop is not None):
        config = load_launcher_config(config_file, strict=True)
    if old_desktop is not None and old_desktop.is_file():
        try:
            old_desktop.unlink()
            removed = True
        except OSError:
            pass
    if config is not None:
        games = config.get("games")
        if isinstance(games, dict):
            key = game.config_key or game.exe
            if key not in games and game.exe in games:
                key = game.exe
            if key in games:
                still_referenced = _desktop_references_exe(
                    app_dir, game.exe, exclude_paths=(old_desktop,)
                )
                if not still_referenced:
                    games.pop(key, None)
                    save_launcher_config(config, config_file)
                    removed = True
    return removed


def launch_command(
    game: Game, launcher_path: str | Path | None = None
) -> list[str] | None:
    launcher = find_launch_game(launcher_path)
    if not launcher:
        return None
    command = [launcher, game.exe]
    if game.prefix:
        command.append(game.prefix)
    return command

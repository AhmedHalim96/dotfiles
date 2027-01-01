"""Static catalog of Peel Settings pages used by search and deep links.

The GTK window builds its pages from this catalog, and the generator renders
searchable desktop entries from it.  Keeping the metadata here means the
launcher index, the Settings sidebar and ``peel-settings --page`` all agree on
page names, subtabs and search keywords without importing GTK in the generator.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SettingsPage:
    key: str
    title: str
    icon: str
    category: str
    comment: str
    keywords: tuple[str, ...] = ()
    subtabs: tuple[tuple[str, str], ...] = ()


SETTINGS_PAGES: tuple[SettingsPage, ...] = (
    SettingsPage(
        key="wallpaper",
        title="Wallpaper",
        icon="preferences-desktop-wallpaper-symbolic",
        category="Appearance",
        comment="Wallpaper and palette colors derived from the current wallpaper",
        keywords=(
            "wallpaper",
            "variety",
            "matugen",
            "palette",
            "colors",
            "background",
            "wallpaper colors",
            "sync",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="theme",
        title="Palette & theme",
        icon="preferences-color-symbolic",
        category="Appearance",
        comment="Color palette, presets and Material theme scheme",
        keywords=(
            "palette",
            "theme",
            "colors",
            "color",
            "accent",
            "scheme",
            "material",
            "preset",
            "dark",
            "light",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="interface",
        title="GTK & Qt",
        icon="applications-graphics-symbolic",
        category="Appearance",
        comment="GTK, Qt and Kvantum application theming, icons and fonts",
        keywords=(
            "gtk",
            "qt",
            "kvantum",
            "interface",
            "font",
            "fonts",
            "icon theme",
            "icons",
            "appearance",
            "look and feel",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="apps",
        title="App integrations",
        icon="preferences-desktop-apps-symbolic",
        category="Appearance",
        comment=(
            "Theme integrations for kitty, Neovim, Zed, Yazi, CopyQ, Floorp "
            "and other apps"
        ),
        keywords=(
            "app integrations",
            "app themes",
            "apps",
            "applications",
            "kitty",
            "terminal",
            "neovim",
            "nvim",
            "zed",
            "yazi",
            "copyq",
            "strata",
            "floorp",
            "browser",
            "editors",
            "settings",
            "peel",
        ),
        subtabs=(
            ("terminal", "Terminal"),
            ("editors", "Editors"),
            ("desktop", "Desktop"),
            ("browser", "Browser"),
        ),
    ),
    SettingsPage(
        key="bar",
        title="Bar",
        icon="view-grid-symbolic",
        category="Desktop",
        comment="Bar modules, layout, opacity and appearance",
        keywords=(
            "bar",
            "status bar",
            "eww",
            "modules",
            "widgets",
            "layout",
            "workspaces",
            "clock",
            "tray",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="dock",
        title="Dock",
        icon="view-bottom-pane-symbolic",
        category="Desktop",
        comment="Peel dock behaviour, appearance and application items",
        keywords=(
            "dock",
            "panel",
            "plank",
            "icons",
            "magnification",
            "autohide",
            "auto hide",
            "items",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="launcher",
        title="Launcher",
        icon="system-search-symbolic",
        category="Desktop",
        comment="Launcher backend, placement, opacity, icons, history and settings search",
        keywords=(
            "launcher",
            "fuzzel",
            "peel launcher",
            "search",
            "spotlight",
            "placement",
            "opacity",
            "icons",
            "history",
            "launch history",
            "recent",
            "clear history",
            "settings search",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="notifications",
        title="Notifications",
        icon="preferences-system-notifications-symbolic",
        category="Desktop",
        comment="Notification backend, popups and Do Not Disturb",
        keywords=(
            "notifications",
            "notification",
            "notify",
            "swaync",
            "popups",
            "do not disturb",
            "dnd",
            "toast",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="mango",
        title="Mango",
        icon="preferences-desktop-appearance-symbolic",
        category="Desktop",
        comment="Mango window manager borders, gaps, effects, colors and keybindings",
        keywords=(
            "mango",
            "window manager",
            "compositor",
            "tiling",
            "layout",
            "gaps",
            "borders",
            "blur",
            "shadows",
            "colors",
            "effects",
            "keybinding",
            "keybindings",
            "key binding",
            "key bindings",
            "shortcut",
            "shortcuts",
            "hotkey",
            "hotkeys",
            "bind",
            "settings",
            "peel",
        ),
        subtabs=(
            ("layout", "Layout"),
            ("colors", "Colors"),
            ("effects", "Effects"),
            ("keybindings", "Keybindings"),
        ),
    ),
    SettingsPage(
        key="displays",
        title="Displays",
        icon="video-display-symbolic",
        category="Desktop",
        comment="Monitor arrangement, resolution, scale, refresh rate and rotation",
        keywords=(
            "displays",
            "display",
            "monitors",
            "monitor",
            "screen",
            "output",
            "resolution",
            "refresh rate",
            "scale",
            "rotation",
            "arrangement",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="droidcam",
        title="DroidCam",
        icon="camera-web-symbolic",
        category="Apps & Tools",
        comment="DroidCam phone camera connection and capture settings",
        keywords=(
            "droidcam",
            "droid cam",
            "camera",
            "webcam",
            "video",
            "phone",
            "v4l2loopback",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="games",
        title="Games",
        icon="applications-games-symbolic",
        category="Apps & Tools",
        comment="Manage launch-game desktop entries, Wine prefixes and launch options",
        keywords=(
            "games",
            "game",
            "launch-game",
            "game launcher",
            "wine",
            "wine prefix",
            "prime-run",
            "gamemode",
            "mangohud",
            "desktop entries",
            "steamgriddb",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="commands",
        title="Tools",
        icon="utilities-terminal-symbolic",
        category="Apps & Tools",
        comment="Screenshot, recording and helper tools",
        keywords=(
            "commands",
            "screenshot",
            "screenshots",
            "recording",
            "screen record",
            "screen recorder",
            "scripts",
            "tools",
            "bin",
            "desktop entries",
            "settings",
            "peel",
        ),
        subtabs=(
            ("screenshot", "Screenshot"),
            ("recording", "Recording"),
            ("tools", "Tools"),
        ),
    ),
    SettingsPage(
        key="system",
        title="System",
        icon="emblem-system-symbolic",
        category="System",
        comment="Lock screen, login screen, boot menu and system health",
        keywords=(
            "system",
            "health",
            "doctor",
            "status",
            "lock screen",
            "lockscreen",
            "gtklock",
            "lock",
            "login screen",
            "sddm",
            "boot menu",
            "boot",
            "limine",
            "keyboard shortcut",
            "settings",
            "peel",
        ),
        subtabs=(
            ("status", "Status"),
            ("lock", "Lock screen"),
            ("login", "Login screen"),
            ("boot", "Boot menu"),
        ),
    ),
    SettingsPage(
        key="hardware",
        title="Hardware",
        icon="utilities-system-monitor-symbolic",
        category="System",
        comment=(
            "Hardware health checks for temperatures, storage, battery, "
            "fans and memory, with periodic reports"
        ),
        keywords=(
            "hardware",
            "health",
            "hardware health",
            "diagnostics",
            "sensors",
            "temperature",
            "temperatures",
            "cpu",
            "gpu",
            "battery",
            "disk",
            "disks",
            "ssd",
            "smart",
            "storage",
            "fan",
            "fans",
            "memory",
            "ram",
            "report",
            "reports",
            "periodic",
            "schedule",
            "timer",
            "settings",
            "peel",
        ),
    ),
    SettingsPage(
        key="packages",
        title="Packages",
        icon="system-software-install-symbolic",
        category="System",
        comment="Manage packages, pins, updates, package cache and orphans",
        keywords=(
            "packages",
            "package",
            "software",
            "pacman",
            "install",
            "uninstall",
            "remove",
            "updates",
            "upgrade",
            "pin",
            "pinned",
            "ignorepkg",
            "cache",
            "pacman cache",
            "aur",
            "yay",
            "orphans",
            "maintenance",
            "manage packages",
            "settings",
            "peel",
        ),
        subtabs=(
            ("maintenance", "Maintenance"),
            ("manage", "Manage packages"),
            ("updates", "Updates"),
        ),
    ),
)

SETTINGS_PAGE_BY_KEY = {page.key: page for page in SETTINGS_PAGES}
SETTINGS_PAGE_NAMES = tuple(page.key for page in SETTINGS_PAGES)


def find_page(key: str) -> SettingsPage | None:
    return SETTINGS_PAGE_BY_KEY.get(key)


def parse_page_args(args: list[str]) -> tuple[str | None, str | None]:
    """Extract ``--page``/``--subtab`` from an argv list (including = forms)."""
    page = None
    subtab = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--page" and index + 1 < len(args):
            page = args[index + 1]
            index += 2
            continue
        if arg.startswith("--page="):
            page = arg.split("=", 1)[1]
        elif arg == "--subtab" and index + 1 < len(args):
            subtab = args[index + 1]
            index += 2
            continue
        elif arg.startswith("--subtab="):
            subtab = arg.split("=", 1)[1]
        index += 1
    return page, subtab


def validate_page_target(page: str | None, subtab: str | None = None) -> str | None:
    """Return an error message for an invalid ``--page``/``--subtab`` pair."""
    if subtab and not page:
        return "--subtab requires --page"
    if not page:
        return None
    spec = find_page(page)
    if spec is None:
        choices = ", ".join(SETTINGS_PAGE_NAMES)
        return f"unknown settings page {page!r} (choose from: {choices})"
    if subtab and subtab not in {key for key, _title in spec.subtabs}:
        choices = ", ".join(key for key, _title in spec.subtabs)
        if choices:
            return (
                f"unknown subtab {subtab!r} for page {page!r} "
                f"(choose from: {choices})"
            )
        return f"page {page!r} has no subtabs"
    return None


def page_search_terms(page: SettingsPage) -> tuple[str, ...]:
    """Keywords including page title, category and subtab names."""
    terms: list[str] = []
    seen: set[str] = set()
    candidates = [
        page.key,
        page.title,
        page.category,
        *(keyword for keyword in page.keywords),
        *(
            value
            for sub_key, sub_title in page.subtabs
            for value in (sub_key, sub_title)
        ),
    ]
    for candidate in candidates:
        cleaned = " ".join(str(candidate).split()).strip(";").casefold()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            terms.append(cleaned)
    return tuple(terms)

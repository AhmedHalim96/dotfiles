"""One mixin per tab, combined by peelui.window.PeelSettingsWindow."""
from .appearance import AppearancePageMixin
from .apps import AppsPageMixin
from .bar import BarPageMixin
from .commands import CommandsPageMixin
from .displays import DisplaysPageMixin
from .dock import DockPageMixin
from .droidcam import DroidCamPageMixin
from .games import GamesPageMixin
from .hardware import HardwarePageMixin
from .launcher import LauncherPageMixin
from .mango import MangoPageMixin
from .notifications import NotificationsPageMixin
from .packages import PackagesPageMixin
from .system import SystemPageMixin
from .wallpaper import WallpaperPageMixin

__all__ = [
    "AppearancePageMixin",
    "AppsPageMixin",
    "BarPageMixin",
    "CommandsPageMixin",
    "DisplaysPageMixin",
    "DockPageMixin",
    "DroidCamPageMixin",
    "GamesPageMixin",
    "HardwarePageMixin",
    "LauncherPageMixin",
    "MangoPageMixin",
    "NotificationsPageMixin",
    "PackagesPageMixin",
    "SystemPageMixin",
    "WallpaperPageMixin",
]

"""One mixin per tab, combined by peelui.window.PeelSettingsWindow."""
from .apps import AppsPageMixin
from .bar import BarPageMixin
from .commands import CommandsPageMixin
from .displays import DisplaysPageMixin
from .dock import DockPageMixin
from .droidcam import DroidCamPageMixin
from .launcher import LauncherPageMixin
from .mango import MangoPageMixin
from .notifications import NotificationsPageMixin
from .system import SystemPageMixin
from .wallpaper import WallpaperPageMixin

__all__ = [
    "AppsPageMixin",
    "BarPageMixin",
    "CommandsPageMixin",
    "DisplaysPageMixin",
    "DockPageMixin",
    "DroidCamPageMixin",
    "LauncherPageMixin",
    "MangoPageMixin",
    "NotificationsPageMixin",
    "SystemPageMixin",
    "WallpaperPageMixin",
]

"""One mixin per tab, combined by peelui.window.PeelSettingsWindow."""
from .apps import AppsPageMixin
from .bar import BarPageMixin
from .commands import CommandsPageMixin
from .dock import DockPageMixin
from .mango import MangoPageMixin
from .wallpaper import WallpaperPageMixin

__all__ = [
    "AppsPageMixin",
    "BarPageMixin",
    "CommandsPageMixin",
    "DockPageMixin",
    "MangoPageMixin",
    "WallpaperPageMixin",
]

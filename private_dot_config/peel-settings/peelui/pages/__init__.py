"""One mixin per tab, combined by peelui.window.PeelSettingsWindow."""
from .apps import AppsPageMixin
from .bar import BarPageMixin
from .mango import MangoPageMixin
from .wallpaper import WallpaperPageMixin

__all__ = [
    "AppsPageMixin",
    "BarPageMixin",
    "MangoPageMixin",
    "WallpaperPageMixin",
]

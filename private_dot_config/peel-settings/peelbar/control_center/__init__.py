"""Native GTK4 quick-settings / control-center for the Peel bar.

Ported from the eww control center, but built from plain GTK widgets without
extra dependencies.  The bar's status monitor feeds it a dictionary from
``peelbar.status.collect_status``; the panel is rebuilt in place while open so
all tiles and detail pages stay live without recreating the layer surface.

The implementation is assembled from mixins in :mod:`peelbar.control_center.bar`,
``widgets``, ``panel``, ``actions`` and ``pages/*``; this module keeps the
historical ``ControlCenter`` and ``spawn`` import surface.
"""

from __future__ import annotations

from .. import status
from .actions import ControlCenterActionsMixin
from .bar import ControlCenterBarMixin
from .constants import (
    PAGE_BATTERY,
    PAGE_BLUETOOTH,
    PAGE_BRIGHTNESS,
    PAGE_HOME,
    PAGE_NOTIFICATIONS,
    PAGE_POWER,
    PAGE_SOUND,
    PAGE_WIFI,
)
from .pages.battery import ControlCenterBatteryPageMixin
from .pages.bluetooth import ControlCenterBluetoothPageMixin
from .pages.brightness import ControlCenterBrightnessPageMixin
from .pages.home import ControlCenterHomePageMixin
from .pages.notifications import ControlCenterNotificationsPageMixin
from .pages.power import ControlCenterPowerPageMixin
from .pages.sound import ControlCenterSoundPageMixin
from .pages.wifi import ControlCenterWifiPageMixin
from .panel import ControlCenterPanelMixin
from .util import spawn
from .widgets import ControlCenterWidgetsMixin


class ControlCenter(
    ControlCenterBarMixin,
    ControlCenterWidgetsMixin,
    ControlCenterPanelMixin,
    ControlCenterActionsMixin,
    ControlCenterHomePageMixin,
    ControlCenterWifiPageMixin,
    ControlCenterBluetoothPageMixin,
    ControlCenterSoundPageMixin,
    ControlCenterBrightnessPageMixin,
    ControlCenterBatteryPageMixin,
    ControlCenterNotificationsPageMixin,
    ControlCenterPowerPageMixin,
):
    def __init__(self, app):
        self.app = app
        self.state = status.empty_status()
        self.bar_widgets: list[dict] = []
        self.active = False
        self.monitor_name: str | None = None
        self.page = PAGE_HOME
        self.panel_box: Gtk.Box | None = None
        self.panel_signature: tuple | None = None
        self.mpris_slot: Gtk.Box | None = None
        self._mpris_signature: tuple | None = None
        self._mpris_refs: dict | None = None
        self._hero_time_label: Gtk.Label | None = None
        self._hero_date_label: Gtk.Label | None = None
        self.last_action = 0.0
        self._pending: dict[str, int] = {}
        self._pending_values: dict[str, object] = {}


__all__ = [
    "ControlCenter",
    "PAGE_BATTERY",
    "PAGE_BLUETOOTH",
    "PAGE_BRIGHTNESS",
    "PAGE_HOME",
    "PAGE_NOTIFICATIONS",
    "PAGE_POWER",
    "PAGE_SOUND",
    "PAGE_WIFI",
    "spawn",
]

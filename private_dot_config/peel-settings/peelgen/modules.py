"""Shared bar module catalog and default per-monitor layouts."""

from __future__ import annotations

from dataclasses import dataclass

SLOTS = ("left", "center", "right")
SLOT_TITLES = {
    "left": "Left",
    "center": "Centre",
    "right": "Right",
}


@dataclass(frozen=True)
class ModuleSpec:
    key: str
    title: str
    subtitle: str
    widget: str
    args: tuple[str, ...] = ()
    default_slot: str = "right"
    expand: bool = False


MODULE_SPECS: dict[str, ModuleSpec] = {
    "workspaces": ModuleSpec(
        key="workspaces",
        title="Workspaces",
        subtitle="Workspace tags",
        widget="workspace_switcher",
        args=("mon_name",),
        default_slot="left",
    ),
    "clients": ModuleSpec(
        key="clients",
        title="Active clients",
        subtitle="Current window titles",
        widget="active_clients",
        args=("mon_name",),
        default_slot="left",
        expand=True,
    ),
    "keymode": ModuleSpec(
        key="keymode",
        title="Key mode",
        subtitle="Mango key mode indicator",
        widget="keymode_widget",
        default_slot="center",
    ),
    "caps": ModuleSpec(
        key="caps",
        title="Caps lock",
        subtitle="Caps lock indicator",
        widget="capslock_widget",
        default_slot="center",
    ),
    "clock": ModuleSpec(
        key="clock",
        title="Clock",
        subtitle="Time and calendar popup",
        widget="clock",
        args=("mon_id",),
        default_slot="center",
    ),
    "timer": ModuleSpec(
        key="timer",
        title="Pomodoro timer",
        subtitle="Inline timer",
        widget="timer",
        default_slot="right",
    ),
    "network": ModuleSpec(
        key="network",
        title="Network",
        subtitle="Network throughput",
        widget="network_widget",
        default_slot="right",
    ),
    "ram": ModuleSpec(
        key="ram",
        title="RAM usage",
        subtitle="Memory percentage",
        widget="ram_usage",
        default_slot="right",
    ),
    "cpu": ModuleSpec(
        key="cpu",
        title="CPU load",
        subtitle="CPU percentage",
        widget="cpu_usage",
        default_slot="right",
    ),
    "weather": ModuleSpec(
        key="weather",
        title="Weather",
        subtitle="Outside temperature",
        widget="weather_widget",
        default_slot="right",
    ),
    "control_center": ModuleSpec(
        key="control_center",
        title="Control center",
        subtitle="Tray and quick settings button",
        widget="control_center_button",
        args=("mon_id",),
        default_slot="right",
    ),
    "layout": ModuleSpec(
        key="layout",
        title="Layout indicator",
        subtitle="Active Mango layout",
        widget="layout_indicator",
        args=("mon_name", "mon_id"),
        default_slot="right",
    ),
    "kbd": ModuleSpec(
        key="kbd",
        title="Keyboard layout",
        subtitle="Current keyboard layout",
        widget="kbd_widget",
        default_slot="right",
    ),
}

MODULE_KEYS = tuple(MODULE_SPECS)


def default_layout(monitor_name: str) -> dict[str, list[str]]:
    """Return the default left/centre/right module order for one monitor."""
    right = [
        "network",
        "timer",
        "ram",
        "cpu",
        "weather",
        "control_center",
        "layout",
        "kbd",
    ]
    # Preserve the original bar for the two configured monitors. New or
    # unknown monitors start with every module available in the editor.
    if monitor_name == "eDP-1":
        right.remove("network")
    elif monitor_name == "HDMI-A-1":
        right.remove("weather")
    return {
        "left": ["workspaces", "clients"],
        "center": ["keymode", "caps", "clock"],
        "right": right,
    }


def default_layouts(monitors: list[dict]) -> list[dict[str, list[str]]]:
    """Return independent default layouts aligned with a monitor list."""
    return [default_layout(str(monitor.get("name") or "")) for monitor in monitors]


def copy_layout(layout: dict[str, list[str]]) -> dict[str, list[str]]:
    return {slot: list(layout.get(slot, [])) for slot in SLOTS}


def empty_layout() -> dict[str, list[str]]:
    return {slot: [] for slot in SLOTS}


def layout_errors(settings: dict) -> list[str]:
    """Report malformed or inconsistent per-monitor layouts."""
    errors: list[str] = []
    monitors = settings.get("monitors")
    if not isinstance(monitors, list) or not monitors:
        return ["no monitors configured"]
    seen_monitors: set[str] = set()
    seen_windows: set[str] = set()
    for index, monitor in enumerate(monitors):
        if not isinstance(monitor, dict):
            errors.append(f"monitor {index} is not an object")
            continue
        name = monitor.get("name")
        window = monitor.get("window")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"monitor {index} has no name")
        elif name in seen_monitors:
            errors.append(f"duplicate monitor name: {name}")
        else:
            seen_monitors.add(name)
        if not isinstance(window, str) or not window.strip():
            errors.append(f"monitor {name or index} has no window name")
        elif window in seen_windows:
            errors.append(f"duplicate monitor window: {window}")
        else:
            seen_windows.add(window)
        layout = monitor.get("layout")
        if not isinstance(layout, dict):
            errors.append(f"monitor {name or index} has no layout")
            continue
        seen: set[str] = set()
        for slot in SLOTS:
            values = layout.get(slot)
            if not isinstance(values, list):
                errors.append(f"monitor {name or index} slot {slot} is not a list")
                continue
            for key in values:
                if not isinstance(key, str) or key not in MODULE_SPECS:
                    errors.append(
                        f"monitor {name or index} has unknown module: {key!r}"
                    )
                    continue
                if key in seen:
                    errors.append(
                        f"monitor {name or index} repeats module: {key}"
                    )
                    continue
                seen.add(key)
        for key in seen:
            spec = MODULE_SPECS[key]
            if any(arg not in ("mon_name", "mon_id") for arg in spec.args):
                errors.append(f"module {key} requires an unsupported argument")
    return errors

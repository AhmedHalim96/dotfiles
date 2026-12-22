"""Validation for generated eww bar layout windows."""

from __future__ import annotations

from peelgen.modules import MODULE_SPECS, SLOTS


def _expected_module_call(spec) -> str:
    args: list[str] = []
    if "mon_name" in spec.args:
        args.append(":mon_name mon_name")
    if "mon_id" in spec.args:
        args.append(":mon_id mon_id")
    suffix = (" " + " ".join(args)) if args else ""
    return f"({spec.widget}{suffix})"


def _yuck_section(text: str, marker: str) -> str | None:
    start = text.find(marker)
    if start < 0:
        return None
    end = len(text)
    for next_marker in ("\n(defwidget ", "\n(defwindow "):
        position = text.find(next_marker, start + len(marker))
        if position >= 0:
            end = min(end, position)
    return text[start:end]


def _validate_eww_layout_windows(settings: dict, text: str) -> list[str]:
    errors: list[str] = []
    monitors = settings.get("monitors") or []
    window_count = text.count("(defwindow ")
    if window_count != len(monitors):
        errors.append(
            f"Bar layout: expected {len(monitors)} eww windows, found {window_count}"
        )
    for index, monitor in enumerate(monitors):
        name = str(monitor.get("name") or "")
        window = str(monitor.get("window") or "")
        layout = monitor.get("layout") if isinstance(monitor.get("layout"), dict) else {}
        widget_marker = f"(defwidget bar_layout_{index} "
        widget_block = _yuck_section(text, widget_marker)
        if widget_block is None:
            errors.append(
                f"Bar layout: bar_layout_{index} is missing from eww output"
            )
        else:
            tray = "(system_tray)"
            tray_count = widget_block.count(tray)
            tray_pos = widget_block.find(tray)
            if tray_count != 1:
                errors.append(
                    f"Bar layout: monitor {name or index} must include the system tray exactly once"
                )
            for slot in SLOTS:
                values = layout.get(slot) if isinstance(layout, dict) else []
                for key in values if isinstance(values, list) else []:
                    spec = MODULE_SPECS.get(key) if isinstance(key, str) else None
                    if spec is None:
                        continue
                    expected = _expected_module_call(spec)
                    if widget_block.count(expected) != 1:
                        errors.append(
                            f"Bar layout: monitor {name or index} module {key} "
                            f"is missing or has wrong generator arguments"
                        )
                    elif slot == "right" and tray_count == 1:
                        if widget_block.find(expected) > tray_pos:
                            errors.append(
                                f"Bar layout: monitor {name or index} module {key} "
                                "is placed after the fixed system tray"
                            )
        window_marker = f"(defwindow {window}"
        window_block = _yuck_section(text, window_marker)
        if window_block is None:
            errors.append(
                f"Bar layout: window {window or index} is missing from eww output"
            )
        elif (
            f"(bar_layout_{index} :mon_name " not in window_block
            or f":mon_id {monitor.get('id', '?')})" not in window_block
        ):
            errors.append(
                f"Bar layout: window {window or index} does not use bar_layout_{index} "
                "with its monitor id"
            )
        for other in range(len(monitors)):
            if other == index:
                continue
            if f"(bar_layout_{other} " in (window_block or ""):
                errors.append(
                    f"Bar layout: window {window or index} uses bar_layout_{other}"
                )
    return errors

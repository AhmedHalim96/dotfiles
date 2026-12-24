"""Pure geometry helpers for the visual display-arrangement canvas."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

ROTATED_TRANSFORMS = (1, 3, 5, 7)


def _number(value, default: float, minimum: float | None = None) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    if minimum is not None:
        number = max(minimum, number)
    return number


def logical_size(display: Mapping) -> tuple[float, float]:
    """Return a display's logical layout size in compositor coordinates.

    Monitor rules store the physical mode size and scale; the compositor lays
    outputs out using ``mode / scale``.  A 90/270-degree transform swaps the
    axes.
    """
    width = _number(display.get("width"), 1920.0, 1.0)
    height = _number(display.get("height"), 1080.0, 1.0)
    scale = _number(display.get("scale"), 1.0, 0.001)
    try:
        rr = int(display.get("rr") or 0)
    except (TypeError, ValueError):
        rr = 0
    logical_w = width / scale
    logical_h = height / scale
    if rr in ROTATED_TRANSFORMS:
        logical_w, logical_h = logical_h, logical_w
    return logical_w, logical_h


def display_rect(display: Mapping) -> tuple[float, float, float, float]:
    """Return ``(x, y, width, height)`` in logical layout coordinates."""
    x = _number(display.get("x"), 0.0)
    y = _number(display.get("y"), 0.0)
    width, height = logical_size(display)
    return x, y, width, height


def layout_bounds(
    displays: Iterable[Mapping],
) -> tuple[float, float, float, float]:
    """Return the bounding box ``(min_x, min_y, max_x, max_y)``."""
    rects = [display_rect(display) for display in displays]
    if not rects:
        return 0.0, 0.0, 1.0, 1.0
    min_x = min(x for x, _y, _w, _h in rects)
    min_y = min(y for _x, y, _w, _h in rects)
    max_x = max(x + w for x, _y, w, _h in rects)
    max_y = max(y + h for _x, y, _w, h in rects)
    return min_x, min_y, max_x, max_y


def snap_axis(
    value: float,
    size: float,
    targets: Iterable[float],
    threshold: float,
) -> tuple[float, float | None]:
    """Snap a 1-D start coordinate using edge and centre alignment.

    Returns ``(snapped_value, guide_coordinate)``; ``guide_coordinate`` is
    ``None`` when no target was close enough.
    """
    if threshold <= 0 or size <= 0:
        return value, None
    anchors = (0.0, size / 2.0, size)
    best_delta: float | None = None
    best_target: float | None = None
    for target in targets:
        for anchor in anchors:
            delta = float(target) - (value + anchor)
            if abs(delta) > threshold + 1e-9:
                continue
            if best_delta is None or abs(delta) < abs(best_delta) - 1e-9:
                best_delta = delta
                best_target = float(target)
    if best_delta is None:
        return value, None
    return value + best_delta, best_target


def snap_position(
    x: float,
    y: float,
    width: float,
    height: float,
    others: Iterable[Mapping],
    threshold: float,
) -> tuple[float, float, float | None, float | None]:
    """Snap a dragged monitor rectangle against the other outputs.

    Edges and centres of other monitors are candidates, as are the origin
    axes at zero.  Returns ``(x, y, guide_x, guide_y)``.
    """
    x_targets: list[float] = [0.0]
    y_targets: list[float] = [0.0]
    for other in others:
        ox, oy, ow, oh = display_rect(other)
        x_targets.extend((ox, ox + ow / 2.0, ox + ow))
        y_targets.extend((oy, oy + oh / 2.0, oy + oh))
    snapped_x, guide_x = snap_axis(x, width, x_targets, threshold)
    snapped_y, guide_y = snap_axis(y, height, y_targets, threshold)
    return snapped_x, snapped_y, guide_x, guide_y


def normalize_positions(
    displays: Iterable[Mapping],
) -> dict[str, tuple[int, int]]:
    """Shift all displays so no monitor has a negative coordinate.

    Mango recommends non-negative output coordinates because negative
    positions break pointer/click coordinates for XWayland clients.  The
    relative arrangement is preserved; if every display is already
    non-negative the existing coordinates are returned unchanged.
    """
    items = [display for display in displays if display.get("name")]
    if not items:
        return {}
    min_x = min(_number(display.get("x"), 0.0) for display in items)
    min_y = min(_number(display.get("y"), 0.0) for display in items)
    shift_x = -min_x if min_x < 0 else 0.0
    shift_y = -min_y if min_y < 0 else 0.0
    positions: dict[str, tuple[int, int]] = {}
    for display in items:
        name = str(display.get("name"))
        x = _number(display.get("x"), 0.0) + shift_x
        y = _number(display.get("y"), 0.0) + shift_y
        positions[name] = (int(round(x)), int(round(y)))
    return positions

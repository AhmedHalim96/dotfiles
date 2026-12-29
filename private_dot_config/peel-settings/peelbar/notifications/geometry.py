"""Pure layout metrics for the notification and HUD layer-shell surfaces."""

from __future__ import annotations

# Layer-shell overlay surfaces anchored to the top are positioned below the
# bar's exclusive zone, so these are gaps relative to the bar card's bottom.
TOAST_TOP_GAP = 10
DRAWER_TOP_GAP = 6
DRAWER_BOTTOM_GAP = 12
HUD_TOP_GAP = 12


def drawer_height(
    monitor_height: int | float,
    bar_reserved: int | float,
    *,
    top_gap: int | float = DRAWER_TOP_GAP,
    bottom_gap: int | float = DRAWER_BOTTOM_GAP,
) -> int:
    """Return the explicit drawer surface height that fits the usable area.

    The bar reserves a top exclusive zone equal to its configured height.  The
    overlay layer starts below that zone, so the drawer's top margin is only a
    small gap; subtracting the reserved zone from the monitor height prevents
    the fixed-size surface from extending past the bottom edge.
    """
    available = (
        float(monitor_height)
        - float(bar_reserved)
        - float(top_gap)
        - float(bottom_gap)
    )
    return max(1, int(round(available)))

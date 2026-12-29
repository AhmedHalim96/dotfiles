"""Stdlib placement resolution for the native launcher."""

from __future__ import annotations

ANCHOR_NAMES = (
    "top-left",
    "top",
    "top-right",
    "left",
    "center",
    "right",
    "bottom-left",
    "bottom",
    "bottom-right",
)


def resolve_placement(config: dict, monitor_name: str = "") -> dict:
    """Resolve global launcher placement with an optional per-monitor override."""
    try:
        x_margin = max(0, int(config.get("x_margin", 16)))
    except (TypeError, ValueError):
        x_margin = 16
    try:
        y_margin = max(0, int(config.get("y_margin", 180)))
    except (TypeError, ValueError):
        y_margin = 180
    anchor = str(config.get("anchor") or "top").strip().lower()
    if anchor not in ANCHOR_NAMES:
        anchor = "top"
    placement = {
        "anchor": anchor,
        "x_margin": x_margin,
        "y_margin": y_margin,
    }
    positions = config.get("monitor_positions")
    if monitor_name and isinstance(positions, dict):
        override = positions.get(monitor_name)
        if isinstance(override, dict):
            if override.get("anchor") in ANCHOR_NAMES:
                placement["anchor"] = override["anchor"]
            try:
                placement["x_margin"] = max(
                    0, int(override.get("x_margin", x_margin))
                )
            except (TypeError, ValueError):
                pass
            try:
                placement["y_margin"] = max(
                    0, int(override.get("y_margin", y_margin))
                )
            except (TypeError, ValueError):
                pass
    return placement


def placement_margins(placement: dict) -> tuple[int, int, int, int]:
    """Return GTK start/end/top/bottom margins for a resolved placement.

    Margins only constrain anchored edges, matching fuzzel/layer-shell. The
    centered axis keeps a small breathing margin regardless of that axis's
    configured value.
    """
    anchor = str(placement.get("anchor") or "top")
    if anchor not in ANCHOR_NAMES:
        anchor = "top"
    x_margin = max(0, int(placement.get("x_margin", 16) or 0))
    y_margin = max(0, int(placement.get("y_margin", 180) or 0))
    left = anchor.startswith(("top-left", "left", "bottom-left"))
    right = anchor.startswith(("top-right", "right", "bottom-right"))
    top = anchor.startswith(("top-left", "top", "top-right"))
    bottom = anchor.startswith(
        ("bottom-left", "bottom", "bottom-right")
    )
    margin_start = x_margin if left else (0 if right else 16)
    margin_end = x_margin if right else (0 if left else 16)
    margin_top = y_margin if top else (0 if bottom else 16)
    margin_bottom = y_margin if bottom else (0 if top else 16)
    return margin_start, margin_end, margin_top, margin_bottom

"""Tests for the pure display-arrangement geometry helpers."""

from __future__ import annotations

import unittest

from peelui import display_geometry as geometry


class DisplayGeometryTests(unittest.TestCase):
    def test_logical_size_uses_scale_and_swaps_for_quarter_turns(self) -> None:
        display = {"width": 1920, "height": 1080, "scale": 1.25, "rr": 0}
        self.assertEqual(geometry.logical_size(display), (1536.0, 864.0))

        display["rr"] = 3
        self.assertEqual(geometry.logical_size(display), (864.0, 1536.0))

        display["rr"] = 5
        self.assertEqual(geometry.logical_size(display), (864.0, 1536.0))

        display["rr"] = 2
        self.assertEqual(geometry.logical_size(display), (1536.0, 864.0))

    def test_layout_bounds_span_all_displays(self) -> None:
        displays = [
            {"name": "HDMI-A-1", "x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 1},
            {"name": "eDP-1", "x": 1920, "y": 0, "width": 1920, "height": 1080, "scale": 1.25},
        ]
        self.assertEqual(
            geometry.layout_bounds(displays),
            (0.0, 0.0, 3456.0, 1080.0),
        )
        self.assertEqual(geometry.layout_bounds([]), (0.0, 0.0, 1.0, 1.0))

    def test_snap_axis_aligns_edges_and_centres(self) -> None:
        # Flush with the right edge of a 1920-wide monitor.
        value, guide = geometry.snap_axis(1908, 1560, [0.0, 1920.0, 3480.0], 16)
        self.assertAlmostEqual(value, 1920.0, places=1)
        self.assertEqual(guide, 1920.0)

        # Right edge of the dragged monitor flush with another's left edge.
        value, guide = geometry.snap_axis(980, 1000, [0.0, 1000.0], 30)
        self.assertAlmostEqual(value, 1000.0, places=1)
        self.assertEqual(guide, 1000.0)

        # Centres line up.
        value, guide = geometry.snap_axis(1105, 1000, [0.0, 1605.0], 10)
        self.assertAlmostEqual(value, 1105.0, places=1)
        self.assertEqual(guide, 1605.0)

        # Too far away leaves the position untouched.
        value, guide = geometry.snap_axis(1500, 1000, [0.0, 3000.0], 20)
        self.assertEqual(value, 1500)
        self.assertIsNone(guide)

    def test_snap_position_uses_other_logical_rectangles(self) -> None:
        other = {
            "name": "HDMI-A-1",
            "x": 0,
            "y": 0,
            "width": 1920,
            "height": 1080,
            "scale": 1,
            "rr": 0,
        }
        x, y, gx, gy = geometry.snap_position(
            1930, 10, 1536, 864, [other], 20
        )
        self.assertAlmostEqual(x, 1920, places=1)
        self.assertAlmostEqual(y, 0, places=1)
        self.assertEqual(gx, 1920.0)
        self.assertEqual(gy, 0.0)

    def test_normalize_positions_preserves_relative_layout(self) -> None:
        displays = [
            {"name": "HDMI-A-1", "x": -1536, "y": -40},
            {"name": "eDP-1", "x": 0, "y": 0},
        ]
        self.assertEqual(
            geometry.normalize_positions(displays),
            {"HDMI-A-1": (0, 0), "eDP-1": (1536, 40)},
        )
        already_positive = [
            {"name": "HDMI-A-1", "x": 0, "y": 0},
            {"name": "eDP-1", "x": 1920, "y": 120},
        ]
        self.assertEqual(
            geometry.normalize_positions(already_positive),
            {"HDMI-A-1": (0, 0), "eDP-1": (1920, 120)},
        )
        self.assertEqual(geometry.normalize_positions([]), {})


if __name__ == "__main__":
    unittest.main()

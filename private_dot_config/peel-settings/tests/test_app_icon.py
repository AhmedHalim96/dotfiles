"""Checks for the bundled Peel Settings application icon assets."""

from __future__ import annotations

import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_ROOT = ROOT / "peelui/assets/hicolor"
SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)


class AppIconTests(unittest.TestCase):
    def test_hicolor_icon_set_is_complete(self) -> None:
        for size in SIZES:
            path = (
                ICON_ROOT
                / f"{size}x{size}"
                / "apps"
                / "dev.ahmed.PeelSettings.png"
            )
            self.assertTrue(path.is_file(), path)
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            width, height = struct.unpack(">II", data[16:24])
            self.assertEqual((width, height), (size, size))
            # RGBA so the rounded corners blend onto any panel background.
            self.assertEqual(data[25], 6)


if __name__ == "__main__":
    unittest.main()

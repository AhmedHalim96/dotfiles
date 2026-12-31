"""Tests for screen recording command construction and compatibility."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from peel.modules import record_mod
from peelgen.schema import DEFAULTS, sanitize


class RecordCommandTests(unittest.TestCase):
    def _cfg(self, **overrides) -> dict:
        cfg = {
            "save_dir": "",
            "container": "webm",
            "codec": "libx264rgb",
            "preset": "medium",
            "crf": 22,
            "fps": 60,
            "pixel_format": "auto",
            "audio": True,
            "audio_source": "test.monitor",
        }
        cfg.update(overrides)
        return cfg

    def test_webm_uses_vp9_and_opus(self) -> None:
        cmd = record_mod.build_wf_command(
            "/tmp/clip.webm",
            output_name="HDMI-A-1",
            cfg=self._cfg(),
        )
        self.assertEqual(cmd[cmd.index("-c") + 1], "libvpx-vp9")
        self.assertNotIn("libx264rgb", cmd)
        self.assertEqual(cmd[cmd.index("-C") + 1], "libopus")
        self.assertIn("--audio=test.monitor", cmd)
        self.assertIn("cpu-used=2", cmd)

    def test_webm_without_audio_omits_audio_codec(self) -> None:
        cmd = record_mod.build_wf_command(
            "/tmp/clip.webm",
            geometry="0,0 1920x1080",
            cfg=self._cfg(audio=False),
        )
        self.assertEqual(cmd[cmd.index("-c") + 1], "libvpx-vp9")
        self.assertNotIn("-C", cmd)

    def test_filename_extension_controls_container_compatibility(self) -> None:
        cmd = record_mod.build_wf_command(
            "/tmp/clip.webm",
            cfg=self._cfg(container="mkv", codec="libx264"),
        )
        self.assertEqual(cmd[cmd.index("-c") + 1], "libvpx-vp9")
        self.assertEqual(cmd[cmd.index("-C") + 1], "libopus")
        cmd = record_mod.build_wf_command(
            "/tmp/clip.mkv",
            cfg=self._cfg(container="webm", codec="libx264rgb"),
        )
        self.assertEqual(cmd[cmd.index("-c") + 1], "libx264rgb")
        self.assertNotIn("-C", cmd)

    def test_non_webm_keeps_requested_codec_and_default_audio(self) -> None:
        with mock.patch.object(
            record_mod, "get_default_monitor_audio", return_value="sink.monitor"
        ):
            cmd = record_mod.build_wf_command(
                "/tmp/clip.mp4",
                output_name="HDMI-A-1",
                cfg=self._cfg(container="mp4", codec="libx264", audio_source=""),
            )
        self.assertEqual(cmd[cmd.index("-c") + 1], "libx264")
        self.assertIn("--audio=sink.monitor", cmd)
        self.assertNotIn("-C", cmd)

    def test_sanitize_keeps_webm_codec_compatible(self) -> None:
        raw = json.loads(json.dumps(DEFAULTS))
        raw["commands"]["record"].update(
            {"container": "webm", "codec": "libx264rgb"}
        )
        clean = sanitize(raw)
        self.assertEqual(clean["commands"]["record"]["container"], "webm")
        self.assertEqual(
            clean["commands"]["record"]["codec"], "libvpx-vp9"
        )
        raw = json.loads(json.dumps(DEFAULTS))
        raw["commands"]["record"].update(
            {"container": "mkv", "codec": "libx264rgb"}
        )
        clean = sanitize(raw)
        self.assertEqual(clean["commands"]["record"]["codec"], "libx264rgb")


if __name__ == "__main__":
    unittest.main()

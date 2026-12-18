"""Unit tests for #3 downsampled fast scene detection."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))

import translate_srt as t


class SceneDetectionDownsamplingTests(unittest.TestCase):
    def test_get_scene_changes_uses_downsampling_and_disables_non_video_streams(self) -> None:
        captured: dict[str, list[str]] = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            return SimpleNamespace(
                returncode=0,
                stderr=b"[Parsed_showinfo_2 @ 0x1] n:0 pts:100 pts_time:1.250000\n"
                b"[Parsed_showinfo_2 @ 0x1] n:1 pts:200 pts_time:1.300000\n"
                b"[Parsed_showinfo_2 @ 0x1] n:2 pts:400 pts_time:4.500000\n",
            )

        with tempfile.TemporaryDirectory() as tmp:
            video = pathlib.Path(tmp) / "clip.mkv"
            video.write_bytes(b"fake")
            with mock.patch.object(t.subprocess, "run", side_effect=fake_run):
                times = t.get_scene_changes(str(video), 0.15, 0.25, executable="ffmpeg-custom")

        self.assertEqual(times, [1.25, 4.5])
        cmd = captured["cmd"]
        self.assertEqual(cmd[0], "ffmpeg-custom")
        for flag in ("-hide_banner", "-nostdin", "-an", "-sn", "-dn"):
            self.assertIn(flag, cmd)
        vf_idx = cmd.index("-filter:v")
        self.assertEqual(
            cmd[vf_idx + 1],
            "scale=320:-2:flags=fast_bilinear,select='gt(scene,0.15)',showinfo",
        )


if __name__ == "__main__":
    unittest.main()

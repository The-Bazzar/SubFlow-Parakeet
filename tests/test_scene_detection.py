"""Unit tests for GPU-accelerated, streaming, noref-decimated scene detection."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))

import translate_srt as t
from subtitle_translation.gui.progress_tracker import StageProgressTracker
from subtitle_translation.process import CommandResult


class SceneDetectionTests(unittest.TestCase):
    def test_get_scene_changes_cpu_uses_downsampling_noref_and_progress(self) -> None:
        captured: dict[str, object] = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            captured["timeout"] = kwargs.get("timeout")
            on_stderr = kwargs.get("on_stderr_line")
            if on_stderr:
                on_stderr("  Duration: 00:10:00.00, start: 0.000000")
                on_stderr("[Parsed_showinfo_2 @ 0x1] n:0 pts:100 pts_time:1.250000")
                on_stderr("[Parsed_showinfo_2 @ 0x1] n:1 pts:200 pts_time:1.300000")
                on_stderr("[Parsed_showinfo_2 @ 0x1] n:2 pts:400 pts_time:4.500000")
            return CommandResult(tuple(cmd), 0)

        with tempfile.TemporaryDirectory() as tmp:
            video = pathlib.Path(tmp) / "clip.mkv"
            video.write_bytes(b"fake")
            with mock.patch.object(t, "run_managed_command", side_effect=fake_run):
                times = t.get_scene_changes(
                    str(video),
                    0.15,
                    0.25,
                    executable="ffmpeg-custom",
                    hwaccel="cpu",
                    duration_sec=5000.0,
                )

        self.assertEqual(times, [1.25, 4.5])
        self.assertGreaterEqual(float(captured["timeout"]), 2800.0)
        cmd = captured["cmd"]
        self.assertEqual(cmd[0], "ffmpeg-custom")
        for flag in ("-hide_banner", "-nostdin", "-an", "-sn", "-dn", "-skip_frame", "noref", "-progress", "pipe:1"):
            self.assertIn(flag, cmd)
        vf_idx = cmd.index("-filter:v")
        self.assertEqual(
            cmd[vf_idx + 1],
            "scale=320:-2:flags=fast_bilinear,select='gt(scene,0.15)',showinfo",
        )

    def test_get_scene_changes_cuda_falls_back_to_cpu_on_decode_error(self) -> None:
        cmds: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            cmd_list = list(cmd)
            cmds.append(cmd_list)
            if "-hwaccel" in cmd_list:
                return CommandResult(tuple(cmd_list), 1)
            on_stderr = kwargs.get("on_stderr_line")
            if on_stderr:
                on_stderr("[Parsed_showinfo_2 @ 0x1] n:0 pts:200 pts_time:2.500000")
            return CommandResult(tuple(cmd_list), 0)

        with tempfile.TemporaryDirectory() as tmp:
            video = pathlib.Path(tmp) / "clip.mkv"
            video.write_bytes(b"fake")
            with mock.patch.object(t, "run_managed_command", side_effect=fake_run):
                times = t.get_scene_changes(str(video), 0.15, 0.1, executable="ffmpeg", hwaccel="cuda")

        self.assertEqual(times, [2.5])
        self.assertEqual(len(cmds), 2)
        self.assertIn("-hwaccel", cmds[0])
        self.assertIn("scale_cuda=320:-2:format=nv12,hwdownload,format=nv12,select='gt(scene,0.15)',showinfo", cmds[0])
        self.assertNotIn("-hwaccel", cmds[1])
        self.assertIn("scale=320:-2:flags=fast_bilinear,select='gt(scene,0.15)',showinfo", cmds[1])

    def test_streaming_progress_updates_tracker_with_speed(self) -> None:
        tracker = StageProgressTracker("pipeline", ["scene_detection"])
        tracker.feed_entry({
            "stage": "scene_detection",
            "message": "Scene detection: threshold=0.15 mode=CUDA",
        })
        tracker.feed_entry({
            "stage": "scene_detection",
            "message": "Scene detection media Duration: 00:10:00.00",
        })
        tracker.feed_entry({
            "stage": "scene_detection",
            "message": "Scene detection progress: time=00:05:00.00 speed=18.5x cuts=12",
        })
        snap = tracker.snapshot()
        self.assertEqual(snap["current_stage"], "scene_detection")
        self.assertEqual(snap["current_percent"], 50)
        self.assertIn("18.5x", snap["current_detail"])


if __name__ == "__main__":
    unittest.main()

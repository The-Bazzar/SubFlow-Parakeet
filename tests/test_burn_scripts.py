import pathlib
import tempfile
import unittest
from unittest import mock

from subtitle_translation.config import ProjectConfig
from subtitle_translation.process import CommandResult
from subtitle_translation.stages import burn_video, escape_ffmpeg_filter_path


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


class BurnStageTests(unittest.TestCase):
    def test_escape_ffmpeg_filter_path_handles_apostrophe_brackets_and_drive(self):
        escaped = escape_ffmpeg_filter_path(r"F:\Movies\It's a [Test]\clip's.ass")
        self.assertEqual(escaped, r"F\:/Movies/It'\\\''s a \[Test\]/clip'\\\''s.ass")

    def test_burn_video_omits_movflags_for_mkv_and_includes_for_mp4(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            video = root / "clip.original.mkv"
            subtitle = root / "it's [sub].ass"
            video.write_bytes(b"video")
            subtitle.write_text("[Script Info]\n", encoding="utf-8")

            seen: list[list[str]] = []

            def fake_run(args, **kwargs):
                seen.append(list(args))
                pathlib.Path(args[-1]).write_bytes(b"burned")
                return CommandResult(tuple(args), 0)

            cfg = ProjectConfig(root, {"BURN_OVC": "libx264", "BURN_OVCOPTS": "crf=20"})
            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch("subtitle_translation.stages.probe_video_stream", return_value=None),
                mock.patch("subtitle_translation.stages.run_command", side_effect=fake_run),
            ):
                r_mkv = burn_video(video, subtitle, cfg, output=str(root / "out.mkv"))
                r_mp4 = burn_video(video, subtitle, cfg, output=str(root / "out.mp4"))

            self.assertTrue(r_mkv.success, r_mkv.diagnostics)
            self.assertTrue(r_mp4.success, r_mp4.diagnostics)
            self.assertNotIn("-movflags", seen[0])
            self.assertIn("-movflags", seen[1])
            vf = seen[0][seen[0].index("-vf") + 1]
            self.assertIn(r"it'\\\''s \[sub\].ass", vf)

    def test_wrappers_forward_only_project_arguments(self):
        for name in ("ffmpeg-burn", "mpv-burn"):
            for suffix in ("ps1", "sh"):
                content = (SCRIPTS / f"{name}.{suffix}").read_text(encoding="utf-8")
                with self.subTest(wrapper=f"{name}.{suffix}"):
                    self.assertIn("burn", content)
                    self.assertNotIn("--backend", content)

    def test_mpv_stage_builds_an_argument_vector(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            video = root / "video.mkv"
            subtitle = root / "video.ass"
            video.write_bytes(b"video")
            subtitle.write_text("ass", encoding="utf-8")
            with mock.patch("subtitle_translation.stages.ProjectConfig.resolve_tool", return_value="mpv"), mock.patch("subtitle_translation.stages._source_bitrate_kbps", return_value=1000), mock.patch(
                "subtitle_translation.stages.run_command",
                return_value=CommandResult(("mpv",), 0),
            ) as run:
                result = burn_video(
                    video,
                    subtitle,
                    ProjectConfig(root, {"MPV_PATH_WIN": "mpv"}),
                    backend="mpv",
                    dry_run=True,
                )
        self.assertTrue(result.success)
        self.assertFalse(run.called)


if __name__ == "__main__":
    unittest.main()

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import batch_runtime
from subtitle_translation import stages
from subtitle_translation.config import ProjectConfig
from subtitle_translation.process import CommandResult


class DownloadStageTests(unittest.TestCase):
    def test_cookies_and_cache_order_for_download_and_metadata_refresh(self):
        for existing in (False, True):
            for local_cookies, project_cookies in ((True, True), (True, False), (False, True), (False, False)):
                with self.subTest(existing=existing, local=local_cookies, project=project_cookies):
                    with tempfile.TemporaryDirectory() as directory:
                        root = Path(directory)
                        project = root / "config root"
                        invocation = root / "invocation root"
                        project.mkdir()
                        invocation.mkdir()
                        for folder, present in ((project, project_cookies), (invocation, local_cookies)):
                            if present:
                                (folder / "cookies.txt").write_text("# mock cookies\n", encoding="utf-8")
                        video = invocation / "Title" / "Title.original.mkv"
                        if existing:
                            video.parent.mkdir()
                            video.write_bytes(b"existing video")
                        config = ProjectConfig.load(project, invocation)
                        calls = []
                        executable = str(root / "tool directory" / "yt-dlp.exe")

                        def command(args, **kwargs):
                            calls.append((args, kwargs))
                            if "--get-title" in args:
                                return CommandResult(tuple(args), 0, "Title\n")
                            if "-o" in args and "--skip-download" not in args:
                                (video.parent / "Title.mkv").write_bytes(b"downloaded video")
                            return CommandResult(tuple(args), 0)

                        with mock.patch.object(ProjectConfig, "resolve_tool", return_value=executable), mock.patch.object(
                            stages, "capture_command", side_effect=command
                        ), mock.patch.object(stages, "run_command", side_effect=command):
                            result = stages.download_video("https://example.invalid/video", config)

                        self.assertTrue(result.success, result.diagnostics)
                        self.assertEqual(Path(result.outputs["render_video"]), video.resolve())
                        self.assertEqual(len(calls), 3)
                        self.assertEqual(calls[0][0], [executable, "--rm-cache-dir"])
                        self.assertIn("--get-title", calls[1][0])
                        self.assertIn("-o", calls[2][0])
                        self.assertEqual("--skip-download" in calls[2][0], existing)
                        for args, kwargs in calls:
                            self.assertEqual(kwargs["cwd"], invocation.resolve())
                            self.assertEqual(args[0], executable)
                        for args, _ in (calls[1], calls[2]):
                            self.assertEqual("--cookies" in args, local_cookies)
                            if local_cookies:
                                self.assertEqual(args[args.index("--cookies") + 1], str(invocation.resolve() / "cookies.txt"))
                            self.assertNotIn(str(project / "cookies.txt"), args)

    def test_cache_cleanup_failure_stops_before_next_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            config = ProjectConfig(Path(directory), {})
            with mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"), mock.patch.object(
                stages, "run_command", return_value=CommandResult(("yt-dlp", "--rm-cache-dir"), 13)
            ) as run, mock.patch.object(
                stages, "capture_command", return_value=CommandResult(("yt-dlp", "--get-title"), 0, "Title\n")
            ) as capture:
                result = stages.download_video("https://example.invalid/video", config)
            self.assertFalse(result.success)
            self.assertEqual(result.exit_code, 13)
            self.assertIn("cache cleanup", result.diagnostics[0])
            self.assertEqual(result.command, ("yt-dlp", "--rm-cache-dir"))
            self.assertEqual(run.call_count, 1)
            self.assertEqual(capture.call_count, 0)

    def test_title_failure_does_not_start_download_or_second_cleanup(self):
        for code, title in ((7, ""), (0, "\n")):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                config = ProjectConfig(Path(directory), {})
                with mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"), mock.patch.object(
                    stages, "run_command", return_value=CommandResult(("yt-dlp", "--rm-cache-dir"), 0)
                ) as run, mock.patch.object(
                    stages, "capture_command", return_value=CommandResult(("yt-dlp", "--get-title"), code, title)
                ):
                    result = stages.download_video("https://example.invalid/video", config)
                self.assertFalse(result.success)
                self.assertEqual(result.exit_code, code or 1)
                run.assert_called_once_with(["yt-dlp", "--rm-cache-dir"], cwd=config.output_dir, label="yt-dlp cache cleanup")

    def test_download_failure_preserves_exit_code(self):
        with tempfile.TemporaryDirectory() as directory:
            config = ProjectConfig(Path(directory), {})
            with mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"), mock.patch.object(
                stages, "run_command", side_effect=lambda args, **kwargs: CommandResult(tuple(args), 9 if "-o" in args else 0)
            ), mock.patch.object(
                stages, "capture_command", return_value=CommandResult(("yt-dlp", "--get-title"), 0, "Title\n")
            ):
                result = stages.download_video("https://example.invalid/video", config)
            self.assertFalse(result.success)
            self.assertEqual(result.exit_code, 9)
            self.assertIn("-o", result.command)

    def test_batch_runner_keeps_invocation_directory_for_cookies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "config root"
            invocation = root / "invocation root"
            project.mkdir()
            invocation.mkdir()
            (project / "cookies.txt").write_text("# wrong cookies\n", encoding="utf-8")
            (invocation / "cookies.txt").write_text("# mock cookies\n", encoding="utf-8")

            def command(args, **kwargs):
                if "-o" in args:
                    (invocation / "Title" / "Title.mkv").write_bytes(b"video")
                return CommandResult(tuple(args), 0)

            with mock.patch.object(batch_runtime.Path, "cwd", return_value=invocation):
                runners = batch_runtime.create_platform_runners(project, {})
            with mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"), mock.patch.object(
                stages, "run_command", side_effect=command
            ) as run, mock.patch.object(
                stages, "capture_command", return_value=CommandResult(("yt-dlp", "--get-title"), 0, "Title\n")
            ) as capture:
                result = asyncio.run(runners.download("https://example.invalid/video"))
            self.assertEqual(Path(result).parent.parent, invocation.resolve())
            for call in (capture.call_args, run.call_args):
                args = call.args[0]
                self.assertEqual(args[args.index("--cookies") + 1], str(invocation.resolve() / "cookies.txt"))
                self.assertEqual(call.kwargs["cwd"], invocation.resolve())

    def test_download_reuses_local_url_cache_without_invoking_ytdlp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proj = root / "Sample Video"
            proj.mkdir()
            orig = proj / "Sample Video.original.mp4"
            orig.write_bytes(b"already-downloaded-mp4")
            (proj / "Sample Video.png").write_bytes(b"png")
            (proj / "Sample Video.info.json").write_text(
                '{"id": "IQ6nBjFrL6Q", "extractor_key": "Youtube", "webpage_url": "https://www.youtube.com/watch?v=IQ6nBjFrL6Q"}',
                encoding="utf-8",
            )
            config = ProjectConfig(root, {}, root)
            with (
                mock.patch.object(stages, "run_command") as run_mock,
                mock.patch.object(stages, "capture_command") as cap_mock,
            ):
                # Matches canonical watch URL, short youtu.be URL, and URL with timestamp query
                for url in (
                    "https://www.youtube.com/watch?v=IQ6nBjFrL6Q",
                    "https://youtu.be/IQ6nBjFrL6Q?t=42",
                    "https://m.youtube.com/watch?v=IQ6nBjFrL6Q&feature=share",
                ):
                    res = stages.download_video(url, config)
                    self.assertTrue(res.success, res.diagnostics)
                    self.assertEqual(Path(res.outputs["render_video"]), orig.resolve())
                run_mock.assert_not_called()
                cap_mock.assert_not_called()

    def test_download_reuses_cache_without_thumbnail_or_description_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proj = root / "Bilibili Clip"
            proj.mkdir()
            orig = proj / "Bilibili Clip.original.mp4"
            orig.write_bytes(b"already-downloaded")
            (proj / "Bilibili Clip.info.json").write_text(
                '{"id": "BV15JUUzeEjz", "extractor_key": "BiliBili", "webpage_url": "https://www.bilibili.com/video/BV15JUUzeEjz"}',
                encoding="utf-8",
            )
            config = ProjectConfig(root, {}, root)
            with (
                mock.patch.object(stages, "run_command") as run_mock,
                mock.patch.object(stages, "capture_command") as cap_mock,
            ):
                res = stages.download_video("https://www.bilibili.com/video/BV15JUUzeEjz/", config)
            self.assertTrue(res.success, res.diagnostics)
            self.assertEqual(Path(res.outputs["render_video"]), orig.resolve())
            run_mock.assert_not_called()
            cap_mock.assert_not_called()

    def test_download_skips_redownload_for_non_mkv_existing_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proj = root / "Clip"
            proj.mkdir()
            orig = proj / "Clip.original.webm"
            orig.write_bytes(b"existing-webm")
            config = ProjectConfig(root, {}, root)
            seen_cmds = []

            def fake_cmd(args, **kwargs):
                seen_cmds.append(list(args))
                if "--get-title" in args:
                    return CommandResult(tuple(args), 0, "Clip\n")
                return CommandResult(tuple(args), 0)

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"),
                mock.patch.object(stages, "capture_command", side_effect=fake_cmd),
                mock.patch.object(stages, "run_command", side_effect=fake_cmd),
            ):
                res = stages.download_video("https://example.invalid/clip", config)

            self.assertTrue(res.success, res.diagnostics)
            self.assertEqual(Path(res.outputs["render_video"]), orig.resolve())
            self.assertIn("--skip-download", seen_cmds[-1])
            self.assertIn("--no-playlist", seen_cmds[1])
            self.assertIn("--no-playlist", seen_cmds[-1])

    def test_download_passes_no_playlist_for_youtube_playlist_watch_urls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = ProjectConfig(root, {}, root)
            seen_cmds: list[list[str]] = []

            def fake_cmd(args, **kwargs):
                seen_cmds.append(list(args))
                if "--get-title" in args:
                    return CommandResult(tuple(args), 0, "Single Liked Video\n")
                if "-o" in args:
                    folder = root / "Single Liked Video"
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / "Single Liked Video.mkv").write_bytes(b"video")
                return CommandResult(tuple(args), 0)

            url = "https://www.youtube.com/watch?v=fvevn6BjkBE&list=LL&index=11&t=4s"
            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"),
                mock.patch.object(stages, "capture_command", side_effect=fake_cmd),
                mock.patch.object(stages, "run_command", side_effect=fake_cmd),
            ):
                res = stages.download_video(url, config)

            self.assertTrue(res.success, res.diagnostics)
            self.assertIn("--no-playlist", seen_cmds[1])
            self.assertIn("--get-title", seen_cmds[1])
            self.assertIn("--no-playlist", seen_cmds[2])

    def test_prepare_video_reuses_valid_existing_edit_video_and_reencodes_when_corrupt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            orig = root / "Clip.original.mp4"
            edit = root / "Clip.mkv"
            orig.write_bytes(b"orig")
            edit.write_bytes(b"valid-encoded-edit")
            config = ProjectConfig(root, {}, root)

            # Intact existing edit video skips FFmpeg completely
            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch.object(stages, "probe_video_stream", return_value={"codec_type": "video", "width": 1920}),
                mock.patch.object(stages, "run_command") as run_mock,
            ):
                res = stages.prepare_video(orig, config)
            self.assertTrue(res.success, res.diagnostics)
            self.assertEqual(Path(res.outputs["edit_video"]), edit.resolve())
            run_mock.assert_not_called()

            # Corrupt existing edit video triggers clean re-encode
            def fake_encode(args, **kwargs):
                Path(args[-1]).write_bytes(b"fresh-reencoded")
                return CommandResult(tuple(args), 0)

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch.object(stages, "probe_video_stream", return_value=None),
                mock.patch.object(stages, "run_command", side_effect=fake_encode) as run_mock,
            ):
                res2 = stages.prepare_video(orig, config)
            self.assertTrue(res2.success, res2.diagnostics)
            self.assertEqual(run_mock.call_count, 1)
            self.assertEqual(edit.read_bytes(), b"fresh-reencoded")

    def test_prepare_video_rejects_partial_nvenc_failure_and_uses_vbr_aac_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            orig = root / "Clip.original.mkv"
            edit = root / "Clip.mkv"
            orig.write_bytes(b"orig")
            config = ProjectConfig(root, {}, root)
            seen_cmds: list[list[str]] = []

            def fake_run(args, **kwargs):
                cmd = list(args)
                seen_cmds.append(cmd)
                if "h264_nvenc" in cmd:
                    # Simulate a partial/corrupted NVENC output with non-zero exit code
                    Path(cmd[-1]).write_bytes(b"truncated-nvenc-bytes")
                    return CommandResult(tuple(cmd), 1)
                Path(cmd[-1]).write_bytes(b"clean-cpu-output")
                return CommandResult(tuple(cmd), 0)

            def fake_capture(args, **kwargs):
                if "-encoders" in args:
                    return CommandResult(tuple(args), 0, " V..... h264_nvenc\n", "")
                return CommandResult(tuple(args), 0, "GPU 0: Test\n", "")

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch.object(stages.shutil, "which", return_value="nvidia-smi"),
                mock.patch.object(stages, "capture_command", side_effect=fake_capture),
                mock.patch.object(stages, "run_command", side_effect=fake_run),
            ):
                res = stages.prepare_video(orig, config, reuse_existing=False)

            self.assertTrue(res.success, res.diagnostics)
            self.assertEqual(len(seen_cmds), 2)
            nvenc_cmd, cpu_cmd = seen_cmds
            # NVENC defaults use VBR CQ 22 + AAC 192k and omit MP4-only -movflags on .mkv
            self.assertIn("-rc", nvenc_cmd)
            self.assertEqual(nvenc_cmd[nvenc_cmd.index("-rc") + 1], "vbr")
            self.assertEqual(nvenc_cmd[nvenc_cmd.index("-cq") + 1], "22")
            self.assertEqual(nvenc_cmd[nvenc_cmd.index("-b:v") + 1], "0")
            self.assertEqual(nvenc_cmd[nvenc_cmd.index("-c:a") + 1], "aac")
            self.assertNotIn("-movflags", nvenc_cmd)
            # Failed NVENC output was NOT accepted; fallback libx264 output replaced it
            self.assertIn("libx264", cpu_cmd)
            self.assertEqual(edit.read_bytes(), b"clean-cpu-output")


if __name__ == "__main__":
    unittest.main()

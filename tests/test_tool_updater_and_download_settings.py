"""Unit tests for media toolchain updater, proxy probe, and yt-dlp/FFmpeg settings wiring."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from subtitle_translation import stages
from subtitle_translation.config import ProjectConfig
from subtitle_translation.gui import config_api, tool_updater
from subtitle_translation.process import CommandResult


class ToolUpdaterTests(unittest.TestCase):
    def test_origin_classification_detects_install_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # pip layout: Python312/python.exe + Python312/Scripts/yt-dlp.exe
            py_dir = root / "Python312"
            scripts = py_dir / "Scripts"
            scripts.mkdir(parents=True)
            (py_dir / "python.exe").write_bytes(b"py")
            pip_ytdlp = scripts / "yt-dlp.exe"
            pip_ytdlp.write_bytes(b"yt")
            self.assertEqual(tool_updater.classify_tool_origin("ytdlp", str(pip_ytdlp)), "pip")

            # Standalone exe layout
            standalone = root / "custom" / "yt-dlp.exe"
            standalone.parent.mkdir()
            standalone.write_bytes(b"yt")
            self.assertEqual(tool_updater.classify_tool_origin("ytdlp", str(standalone)), "standalone")

            # WinGet, Scoop, Deno official, Missing
            self.assertEqual(
                tool_updater.classify_tool_origin("ffmpeg", r"C:\Users\user\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg\bin\ffmpeg.exe"),
                "winget",
            )
            self.assertEqual(tool_updater.classify_tool_origin("mpv", r"C:\Users\user\scoop\shims\mpv.exe"), "scoop")
            self.assertEqual(tool_updater.classify_tool_origin("deno", r"C:\Users\user\.deno\bin\deno.exe"), "deno_official")
            self.assertEqual(tool_updater.classify_tool_origin("deno", None), "missing")

    def test_version_parsing_and_update_comparison(self):
        self.assertEqual(tool_updater._parse_version_output("ytdlp", "2026.03.17\n"), "2026.03.17")
        self.assertEqual(
            tool_updater._parse_version_output("ffmpeg", "ffmpeg version 8.1.1-full_build-www.gyan.dev Copyright\n"),
            "8.1.1",
        )
        self.assertEqual(tool_updater._parse_version_output("deno", "deno 2.2.4 (stable)\n"), "2.2.4")
        self.assertEqual(tool_updater._parse_version_output("mpv", "mpv v0.39.0 Copyright\n"), "0.39.0")

        self.assertTrue(tool_updater.is_update_available("ytdlp", "2026.03.17", "2026.04.01"))
        self.assertFalse(tool_updater.is_update_available("ytdlp", "2026.04.01", "2026.04.01"))
        # Switching stable (3 parts) -> nightly (4 parts) counts as update available
        self.assertTrue(tool_updater.is_update_available("ytdlp", "2026.03.17", "2026.03.17.232815"))
        self.assertTrue(tool_updater.is_update_available("ffmpeg", "8.0.1", "8.1.1"))
        self.assertFalse(tool_updater.is_update_available("ffmpeg", "8.1.1", "8.1.1"))
        self.assertTrue(tool_updater.is_update_available("deno", "2.1.0", "2.2.4"))
        # mpv semver vs YYYYMMDD build tag must not false-positive
        self.assertFalse(tool_updater.is_update_available("mpv", "0.40.0", "20261213"))
        self.assertTrue(tool_updater.is_update_available("mpv", "0.40.0-20260101-git", "20261213"))

    def test_fetch_latest_release_info_uses_correct_endpoints(self):
        fake_gh = {
            "tag_name": "2026.12.14.010203",
            "html_url": "https://github.com/yt-dlp/yt-dlp-nightly-builds/releases/tag/2026.12.14.010203",
            "assets": [
                {"name": "yt-dlp.exe", "browser_download_url": "https://example.invalid/yt-dlp.exe"},
                {"name": "yt-dlp_linux", "browser_download_url": "https://example.invalid/yt-dlp_linux"},
            ],
        }
        with mock.patch.object(tool_updater, "_http_get_json", return_value=fake_gh) as get_json:
            info = tool_updater.fetch_latest_release_info("ytdlp", channel="nightly", proxy_url="http://127.0.0.1:7890")
        self.assertEqual(info["latestVersion"], "2026.12.14.010203")
        self.assertIn("yt-dlp", info["downloadUrl"])
        self.assertIn("yt-dlp-nightly-builds", get_json.call_args.args[0])
        self.assertEqual(get_json.call_args.kwargs["proxy_url"], "http://127.0.0.1:7890")

        with mock.patch.object(tool_updater, "_http_get_text", return_value="8.1.1\n"):
            ff = tool_updater.fetch_latest_release_info("ffmpeg")
        self.assertEqual(ff["latestVersion"], "8.1.1")
        self.assertIn("gyan.dev", ff["downloadUrl"])

    def test_atomic_replace_binary_rejects_broken_binary_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "yt-dlp.exe"
            downloaded = root / "yt-dlp.new.exe"
            target.write_bytes(b"old-working-binary")
            downloaded.write_bytes(b"corrupted-binary")

            with mock.patch.object(tool_updater, "capture_command", return_value=CommandResult(("x",), 1, "", "bad")):
                with self.assertRaises(RuntimeError):
                    tool_updater._atomic_replace_binary(downloaded, target)

            self.assertEqual(target.read_bytes(), b"old-working-binary")
            self.assertFalse(downloaded.exists())

            # Succeeding verification replaces atomically
            downloaded.write_bytes(b"new-good-binary")
            with mock.patch.object(tool_updater, "capture_command", return_value=CommandResult(("x",), 0, "2026.12.14\n", "")):
                out = tool_updater._atomic_replace_binary(downloaded, target)
            self.assertEqual(out, "2026.12.14")
            self.assertEqual(target.read_bytes(), b"new-good-binary")


class DownloadAndPrepareSettingsTests(unittest.TestCase):
    def test_download_video_applies_proxy_browser_cookies_concurrency_format_sponsorblock_and_extra_args(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = ProjectConfig(
                root,
                {
                    "YTDLP_PROXY_ENABLED": "1",
                    "YTDLP_PROXY": "http://127.0.0.1:7890",
                    "YTDLP_COOKIES_MODE": "browser",
                    "YTDLP_COOKIES_BROWSER": "edge",
                    "YTDLP_CONCURRENT_FRAGMENTS": "8",
                    "YTDLP_MAX_RESOLUTION": "1080",
                    "YTDLP_PREFERRED_VCODEC": "h264",
                    "YTDLP_JS_RUNTIME": "none",
                    "YTDLP_SPONSORBLOCK_MODE": "mark",
                    "YTDLP_SPONSORBLOCK_CATEGORIES": "sponsor,intro,outro",
                    "YTDLP_RATE_LIMIT": "10M",
                    "YTDLP_EXTRA_ARGS_JSON": json.dumps(["--retries", "5"]),
                },
                root,
            )
            calls = []

            def fake_cmd(args, **kwargs):
                calls.append(args)
                if "--get-title" in args:
                    return CommandResult(tuple(args), 0, "Demo Video\n")
                if "-o" in args:
                    (root / "Demo Video" / "Demo Video.mp4").write_bytes(b"mp4")
                return CommandResult(tuple(args), 0)

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"),
                mock.patch.object(stages, "_resolve_optional_binary", return_value=None),
                mock.patch.object(stages, "capture_command", side_effect=fake_cmd),
                mock.patch.object(stages, "run_command", side_effect=fake_cmd),
            ):
                res = stages.download_video("https://example.invalid/watch?v=1", config)

            self.assertTrue(res.success, res.diagnostics)
            title_args = calls[1]
            dl_args = calls[2]
            for a in (title_args, dl_args):
                self.assertIn("--proxy", a)
                self.assertEqual(a[a.index("--proxy") + 1], "http://127.0.0.1:7890")
                self.assertIn("--cookies-from-browser", a)
                self.assertEqual(a[a.index("--cookies-from-browser") + 1], "edge")
            self.assertIn("-N", dl_args)
            self.assertEqual(dl_args[dl_args.index("-N") + 1], "8")
            self.assertIn("-S", dl_args)
            self.assertEqual(dl_args[dl_args.index("-S") + 1], "res:1080,vcodec:h264")
            self.assertIn("-r", dl_args)
            self.assertEqual(dl_args[dl_args.index("-r") + 1], "10M")
            self.assertIn("--sponsorblock-mark", dl_args)
            self.assertEqual(dl_args[dl_args.index("--sponsorblock-mark") + 1], "sponsor,intro,outro")
            self.assertNotIn("--sponsorblock-remove", dl_args)
            self.assertIn("--retries", dl_args)

    def test_download_video_sponsorblock_off_omits_sponsorblock_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = ProjectConfig(root, {"YTDLP_SPONSORBLOCK_MODE": "off", "YTDLP_JS_RUNTIME": "none"}, root)
            calls = []

            def fake_cmd(args, **kwargs):
                calls.append(args)
                if "--get-title" in args:
                    return CommandResult(tuple(args), 0, "Clean Clip\n")
                if "-o" in args:
                    (root / "Clean Clip" / "Clean Clip.mkv").write_bytes(b"mkv")
                return CommandResult(tuple(args), 0)

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="yt-dlp"),
                mock.patch.object(stages, "_resolve_optional_binary", return_value=None),
                mock.patch.object(stages, "capture_command", side_effect=fake_cmd),
                mock.patch.object(stages, "run_command", side_effect=fake_cmd),
            ):
                res = stages.download_video("https://example.invalid/watch?v=2", config)

            self.assertTrue(res.success, res.diagnostics)
            dl_args = calls[2]
            self.assertNotIn("--sponsorblock-remove", dl_args)
            self.assertNotIn("--sponsorblock-mark", dl_args)

    def test_prepare_video_honors_custom_encoder_cq_and_audio_codec(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orig = root / "clip.original.mp4"
            orig.write_bytes(b"video")
            config = ProjectConfig(
                root,
                {
                    "PREPARE_VIDEO_ENCODER": "libx265",
                    "PREPARE_VIDEO_CQ": "18",
                    "PREPARE_AUDIO_CODEC": "aac",
                },
                root,
            )
            seen: list[list[str]] = []

            def fake_run(args, **kwargs):
                seen.append(list(args))
                Path(args[-1]).write_bytes(b"encoded")
                return CommandResult(tuple(args), 0)

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch.object(stages, "run_command", side_effect=fake_run),
            ):
                res = stages.prepare_video(orig, config)

            self.assertTrue(res.success, res.diagnostics)
            cmd = seen[0]
            self.assertIn("libx265", cmd)
            self.assertEqual(cmd[cmd.index("-crf") + 1], "18")
            self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")

    def test_config_api_validates_new_keys(self):
        errs = config_api.validate_env_updates({
            "YTDLP_PROXY": "127.0.0.1:7890",
            "YTDLP_UPDATE_CHANNEL": "beta",
            "YTDLP_COOKIES_MODE": "magic",
            "YTDLP_SPONSORBLOCK_MODE": "skip",
            "YTDLP_CONCURRENT_FRAGMENTS": "64",
            "PREPARE_VIDEO_CQ": "99",
            "YTDLP_EXTRA_ARGS_JSON": "not-json",
        })
        bad_keys = {e["key"] for e in errs}
        self.assertEqual(
            bad_keys,
            {
                "YTDLP_PROXY",
                "YTDLP_UPDATE_CHANNEL",
                "YTDLP_COOKIES_MODE",
                "YTDLP_SPONSORBLOCK_MODE",
                "YTDLP_CONCURRENT_FRAGMENTS",
                "PREPARE_VIDEO_CQ",
                "YTDLP_EXTRA_ARGS_JSON",
            },
        )
        ok_errs = config_api.validate_env_updates({
            "YTDLP_PROXY_ENABLED": "1",
            "YTDLP_PROXY": "http://127.0.0.1:7890",
            "YTDLP_UPDATE_CHANNEL": "nightly",
            "YTDLP_COOKIES_MODE": "browser",
            "YTDLP_SPONSORBLOCK_MODE": "mark",
            "YTDLP_CONCURRENT_FRAGMENTS": "8",
            "PREPARE_VIDEO_CQ": "14",
            "YTDLP_EXTRA_ARGS_JSON": '["--retries", "3"]',
        })
        self.assertEqual(ok_errs, [])


if __name__ == "__main__":
    unittest.main()

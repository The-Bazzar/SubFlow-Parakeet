"""Unit tests for yt-dlp browser/file cookie argument building and diagnostic probe."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = REPO_ROOT / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from fastapi.testclient import TestClient
from subtitle_translation.config import ProjectConfig
from subtitle_translation.gui import tool_updater
from subtitle_translation.gui.server import ServerState, create_app
from subtitle_translation.stage_download import _ytdlp_cookie_args


class YtdlpCookiesTests(unittest.TestCase):
    def test_ytdlp_cookie_args_supports_browser_profile_file_auto_and_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws_cookie = root / "cookies.txt"
            ws_cookie.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
            custom_cookie = root / "custom.txt"
            custom_cookie.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

            cfg_browser = ProjectConfig(
                root,
                {"YTDLP_COOKIES_MODE": "browser", "YTDLP_COOKIES_BROWSER": "chrome:Profile 1"},
                root,
            )
            self.assertEqual(_ytdlp_cookie_args(cfg_browser), ["--cookies-from-browser", "chrome:Profile 1"])

            cfg_file = ProjectConfig(
                root,
                {"YTDLP_COOKIES_MODE": "file", "YTDLP_COOKIES_FILE": str(custom_cookie)},
                root,
            )
            self.assertEqual(_ytdlp_cookie_args(cfg_file), ["--cookies", str(custom_cookie.resolve())])

            cfg_auto = ProjectConfig(root, {"YTDLP_COOKIES_MODE": "auto"}, root)
            self.assertEqual(_ytdlp_cookie_args(cfg_auto), ["--cookies", str(ws_cookie)])

            cfg_none = ProjectConfig(root, {"YTDLP_COOKIES_MODE": "none"}, root)
            self.assertEqual(_ytdlp_cookie_args(cfg_none), [])

    def test_test_ytdlp_cookies_validates_file_and_none_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res_none = tool_updater.test_ytdlp_cookies(root, root, mode="none")
            self.assertTrue(res_none["ok"])
            self.assertEqual(res_none["mode"], "none")

            res_missing = tool_updater.test_ytdlp_cookies(root, root, mode="auto")
            self.assertFalse(res_missing["ok"])
            self.assertEqual(res_missing["error_code"], "file_missing")

            cookie_file = root / "cookies.txt"
            cookie_file.write_text(
                "# Netscape HTTP Cookie File\n"
                ".youtube.com\tTRUE\t/\tTRUE\t1893456000\tSID\tplaceholder_val\n"
                "evil-youtube.com.example.org\tTRUE\t/\tTRUE\t1893456000\tFAKE\tval\n"
                "notbilibili.com\tTRUE\t/\tTRUE\t1893456000\tFAKE2\tval\n"
                ".bilibili.com\tTRUE\t/\tTRUE\t1893456000\tSESSDATA\tplaceholder_val3\n"
                "#HttpOnly_.google.com\tTRUE\t/\tTRUE\t1893456000\tNID\tplaceholder_val2\n",
                encoding="utf-8",
            )
            res_auto = tool_updater.test_ytdlp_cookies(root, root, mode="auto")
            self.assertTrue(res_auto["ok"])
            self.assertEqual(res_auto["cookie_count"], 5)
            self.assertEqual(res_auto["youtube_cookie_count"], 2)

    def test_test_ytdlp_cookies_classifies_browser_success_and_windows_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_tools = [{"id": "ytdlp", "installed": True, "path": "yt-dlp"}]

            # Reject CLI flag injection, unknown browsers, and path traversal profiles
            for bad_browser in ("--exec calc", "calc", "chrome:../../etc/passwd", "firefox:foo;rm"):
                bad = tool_updater.test_ytdlp_cookies(root, root, mode="browser", browser=bad_browser)
                self.assertFalse(bad["ok"], bad_browser)
                self.assertEqual(bad["error_code"], "invalid_browser", bad_browser)

            with mock.patch.object(tool_updater, "inspect_local_tools", return_value=fake_tools):
                # Success extraction (including profile spec)
                proc_ok = subprocess.CompletedProcess(
                    args=[],
                    returncode=1,
                    stdout="Extracting cookies from firefox\nExtracted 318 cookies from firefox\n",
                    stderr="ERROR: Unable to download webpage: Connection refused",
                )
                with mock.patch.object(tool_updater.subprocess, "run", return_value=proc_ok) as run_mock:
                    ok_res = tool_updater.test_ytdlp_cookies(root, root, mode="browser", browser="firefox")
                    self.assertTrue(ok_res["ok"])
                    self.assertEqual(ok_res["cookie_count"], 318)
                    self.assertIn("318", ok_res["summary"])

                    prof_res = tool_updater.test_ytdlp_cookies(root, root, mode="browser", browser="chrome:Profile 1")
                    self.assertTrue(prof_res["ok"])
                    self.assertEqual(run_mock.call_args.args[0][2], "chrome:Profile 1")

                # Chrome locked DB
                proc_locked = subprocess.CompletedProcess(
                    args=[],
                    returncode=1,
                    stdout="",
                    stderr="ERROR: Could not copy Chrome cookie database. See https://github.com/yt-dlp/yt-dlp/issues/7271",
                )
                with mock.patch.object(tool_updater.subprocess, "run", return_value=proc_locked):
                    locked_res = tool_updater.test_ytdlp_cookies(root, root, mode="browser", browser="chrome")
                    self.assertFalse(locked_res["ok"])
                    self.assertEqual(locked_res["error_code"], "db_locked")

                # Edge DPAPI App-Bound Encryption
                proc_dpapi = subprocess.CompletedProcess(
                    args=[],
                    returncode=1,
                    stdout="",
                    stderr="ERROR: Failed to decrypt with DPAPI. See https://github.com/yt-dlp/yt-dlp/issues/10927",
                )
                with mock.patch.object(tool_updater.subprocess, "run", return_value=proc_dpapi):
                    dpapi_res = tool_updater.test_ytdlp_cookies(root, root, mode="browser", browser="edge")
                    self.assertFalse(dpapi_res["ok"])
                    self.assertEqual(dpapi_res["error_code"], "dpapi_abe")

    def test_fastapi_cookies_test_route_returns_typed_response(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            state_dir.mkdir()
            state = ServerState(
                project_dir=root,
                workspace_dir=root,
                token="demo-cookie-token",
                state_dir=state_dir,
                persist_settings=False,
            )
            try:
                app = create_app(state)
                headers = {"X-SubFlow-Token": "demo-cookie-token"}
                with TestClient(app) as client:
                    resp = client.post(
                        "/api/tools/cookies-test",
                        headers=headers,
                        json={"mode": "none", "browser": "firefox", "cookies_file": ""},
                    )
                    self.assertEqual(resp.status_code, 200)
                    body = resp.json()
                    self.assertTrue(body["ok"])
                    self.assertEqual(body["mode"], "none")
            finally:
                state.detach_and_shutdown()


if __name__ == "__main__":
    unittest.main()

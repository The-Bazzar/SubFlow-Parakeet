"""Unit tests for the SubFlow Parakeet v4 FastAPI + WebSocket local daemon."""

from __future__ import annotations

import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "core"))

from subtitle_translation.gui import settings as desktop_settings
from subtitle_translation.gui.server import ServerState, create_app, routes_media

SAMPLE_TEMPLATE_ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: bi-zh,Microsoft YaHei,58,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,2.2,1.0,2,20,20,64,1
Style: bi-en,Arial,34,&H00E6E6E6,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,1.6,0.8,2,20,20,24,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


class V4ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.proj = self.root / "proj"
        self.ws = self.root / "ws"
        self.state_dir = self.root / "state"
        self.cfg_dir = self.root / "cfg"
        self.proj.mkdir()
        self.ws.mkdir()
        self.state_dir.mkdir()
        self.cfg_dir.mkdir()

        (self.proj / ".env").write_text("ASR_ENGINE=parakeet\nMFA_ENABLED=0\n", encoding="utf-8")
        (self.proj / "template.ass").write_text(SAMPLE_TEMPLATE_ASS, encoding="utf-8")

        self.vid_dir = self.ws / "Demo_Project"
        self.vid_dir.mkdir()
        (self.vid_dir / "glossary.md").write_text("# 术语表\n\n- Demo -> 示例\n", encoding="utf-8")
        self.sub_path = self.vid_dir / "demo.beautified.json"
        self.sub_path.write_text(
            json.dumps(
                {
                    "language": "en",
                    "subtitle_languages": {"source": "en", "target": "zh"},
                    "pipeline": {"source": "translate_srt.py", "format": "json-first-transcript"},
                    "segments": [
                        {
                            "id": 1,
                            "start": 0.5,
                            "end": 2.4,
                            "text": "Hello world.",
                            "translation": "你好世界。",
                            "event_plan_key": "ep-1",
                            "translation_key": "tr-1",
                            "split_events": [
                                {
                                    "id": "1:0",
                                    "start": 0.5,
                                    "end": 2.4,
                                    "en": "Hello world.",
                                    "zh": "你好世界。",
                                    "source_range": [0, 12],
                                }
                            ],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.media_path = self.vid_dir / "demo.mp4"
        self.media_path.write_bytes(b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 100)

        self._patches = [
            mock.patch.object(desktop_settings, "desktop_config_dir", return_value=self.cfg_dir),
            mock.patch.object(desktop_settings, "desktop_settings_file", return_value=self.cfg_dir / "settings.json"),
        ]
        for p in self._patches:
            p.start()

        self.token = "test-secret-token-v4-12345"
        self.state = ServerState(
            project_dir=self.proj,
            workspace_dir=self.ws,
            token=self.token,
            state_dir=self.state_dir,
            persist_settings=False,
        )
        self.app = create_app(self.state)
        self.headers = {"X-SubFlow-Token": self.token}

    def tearDown(self) -> None:
        self.state.detach_and_shutdown()
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_health_auth_and_origin_guard(self) -> None:
        with TestClient(self.app) as client:
            r = client.get("/api/health")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])

            self.assertEqual(client.get("/api/settings").status_code, 401)
            self.assertEqual(
                client.get("/api/settings", headers={"X-SubFlow-Token": "wrong"}).status_code,
                401,
            )
            self.assertEqual(
                client.get("/api/settings", headers={**self.headers, "Origin": "https://evil.example"}).status_code,
                403,
            )
            for spoofed in (
                "http://tauri.localhost.evil.com",
                "https://tauri.localhost.evil.com",
                "http://tauri.localhost@evil.com",
                "http://localhost.evil.com",
                "http://127.0.0.1.evil.com",
                "tauri://evil.example",
            ):
                self.assertEqual(
                    client.get("/api/settings", headers={**self.headers, "Origin": spoofed}).status_code,
                    403,
                    f"Expected 403 for spoofed origin {spoofed}",
                )
            ok = client.get("/api/settings", headers={**self.headers, "Origin": "http://127.0.0.1:5173"})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(Path(ok.json()["workspace_dir"]), self.ws.resolve())
            tauri_win = client.get("/api/settings", headers={**self.headers, "Origin": "http://tauri.localhost"})
            self.assertEqual(tauri_win.status_code, 200)
            tauri_https = client.get("/api/settings", headers={**self.headers, "Origin": "https://tauri.localhost"})
            self.assertEqual(tauri_https.status_code, 200)
            tauri_mac = client.get("/api/settings", headers={**self.headers, "Origin": "tauri://localhost"})
            self.assertEqual(tauri_mac.status_code, 200)
            # WebSocket must also reject spoofed origins
            from starlette.websockets import WebSocketDisconnect

            with self.assertRaises((WebSocketDisconnect, RuntimeError)), client.websocket_connect(
                f"/ws/events?token={self.token}",
                headers={"Origin": "http://tauri.localhost.evil.com"},
            ):
                pass

    def test_websocket_auth_and_broadcast(self) -> None:
        with TestClient(self.app) as client, client.websocket_connect(f"/ws/events?token={self.token}") as ws:
            hello = ws.receive_json()
            self.assertEqual(hello["type"], "connected")
            self.state.broadcast({"type": "custom_ping", "value": 42})
            msg = ws.receive_json()
            self.assertEqual(msg["type"], "custom_ping")
            self.assertEqual(msg["value"], 42)
            # Server exit must wake and close open WebSocket promptly (preventing shutdown hang)
            from starlette.websockets import WebSocketDisconnect

            self.state.request_server_exit()
            with self.assertRaises((WebSocketDisconnect, RuntimeError)):
                ws.receive_json()

    def test_workspace_projects_subtitles_and_artifacts(self) -> None:
        with TestClient(self.app) as client:
            proj_res = client.get("/api/workspace/projects", headers=self.headers)
            self.assertEqual(proj_res.status_code, 200)
            projects = proj_res.json()["projects"]
            self.assertEqual(len(projects), 1)
            self.assertEqual(projects[0]["name"], "Demo_Project")

            sub_res = client.get("/api/workspace/subtitles", params={"path": str(self.sub_path)}, headers=self.headers)
            self.assertEqual(sub_res.status_code, 200)
            doc = sub_res.json()
            sha = doc["sha256"]
            self.assertEqual(len(doc["segments"]), 1)

            # Valid save + waveform timestamp trim
            save_res = client.put(
                "/api/workspace/subtitles",
                json={
                    "path": str(self.sub_path),
                    "expected_sha256": sha,
                    "segments_patch": [
                        {
                            "id": 1,
                            "translation": "你好，v4 世界！",
                            "split_events": [
                                {"id": "1:0", "start": 0.65, "end": 2.25, "zh": "你好，v4 世界！"}
                            ],
                        }
                    ],
                    "reexport": False,
                },
                headers=self.headers,
            )
            self.assertEqual(save_res.status_code, 200)
            self.assertNotEqual(save_res.json()["sha256"], sha)
            reloaded = client.get("/api/workspace/subtitles", params={"path": str(self.sub_path)}, headers=self.headers).json()
            ev0 = reloaded["segments"][0]["split_events"][0]
            self.assertAlmostEqual(ev0["start"], 0.65, places=2)
            self.assertAlmostEqual(ev0["end"], 2.25, places=2)

            # Stale sha256 triggers 409 Conflict
            conflict_res = client.put(
                "/api/workspace/subtitles",
                json={
                    "path": str(self.sub_path),
                    "expected_sha256": sha,
                    "segments_patch": [],
                    "reexport": False,
                },
                headers=self.headers,
            )
            self.assertEqual(conflict_res.status_code, 409)

            # Artifact read/write
            art_path = self.vid_dir / "glossary.md"
            art = client.get("/api/workspace/artifact", params={"path": str(art_path)}, headers=self.headers)
            self.assertEqual(art.status_code, 200)
            self.assertIn("术语表", art.json()["content"])
            upd = client.put(
                "/api/workspace/artifact",
                json={"path": str(art_path), "content": "# 术语表\n\n更新内容\n", "expected_sha256": art.json()["sha256"]},
                headers=self.headers,
            )
            self.assertEqual(upd.status_code, 200)

    def test_media_range_stream_and_cached_waveform_peaks(self) -> None:
        pcm_samples = [int(16000 * ((i % 40) / 40.0 - 0.5)) for i in range(1600)]
        pcm_bytes = struct.pack(f"<{len(pcm_samples)}h", *pcm_samples)
        fake_proc = mock.Mock(returncode=0, stdout=pcm_bytes, stderr=b"")

        with TestClient(self.app) as client:
            r206 = client.get(
                "/api/media/stream",
                params={"path": str(self.media_path), "token": self.token},
                headers={"Range": "bytes=0-99"},
            )
            self.assertEqual(r206.status_code, 206)
            self.assertEqual(len(r206.content), 100)
            self.assertEqual(r206.headers["accept-ranges"], "bytes")
            self.assertTrue(r206.headers["content-range"].startswith("bytes 0-99/"))

            r416 = client.get(
                "/api/media/stream",
                params={"path": str(self.media_path), "token": self.token},
                headers={"Range": "bytes=999999-1000000"},
            )
            self.assertEqual(r416.status_code, 416)

            with (
                mock.patch.object(routes_media.subprocess, "run", return_value=fake_proc) as run_mock,
                mock.patch.object(routes_media, "probe_duration_seconds", return_value=12.5),
                mock.patch.object(routes_media, "desktop_config_dir", return_value=self.cfg_dir),
            ):
                p1 = client.get(
                    "/api/media/peaks",
                    params={"path": str(self.media_path), "buckets": 128},
                    headers=self.headers,
                )
                self.assertEqual(p1.status_code, 200)
                body1 = p1.json()
                self.assertEqual(body1["duration"], 12.5)
                self.assertEqual(len(body1["peaks"]), 128)
                self.assertFalse(body1["cached"])
                ffmpeg_calls = [c for c in run_mock.call_args_list if c.args and "s16le" in c.args[0]]
                self.assertEqual(len(ffmpeg_calls), 1)

                # Second request hits disk cache without re-running FFmpeg
                p2 = client.get(
                    "/api/media/peaks",
                    params={"path": str(self.media_path), "buckets": 128},
                    headers=self.headers,
                )
                self.assertEqual(p2.status_code, 200)
                self.assertTrue(p2.json()["cached"])
                ffmpeg_calls_after = [c for c in run_mock.call_args_list if c.args and "s16le" in c.args[0]]
                self.assertEqual(len(ffmpeg_calls_after), 1)

            # Auto high-resolution mode (buckets=0) scales bucket count proportionally for long videos
            long_samples = [int(12000 * ((i % 20) / 20.0 - 0.5)) for i in range(60000)]
            long_pcm = struct.pack(f"<{len(long_samples)}h", *long_samples)
            long_proc = mock.Mock(returncode=0, stdout=long_pcm, stderr=b"")
            with (
                mock.patch.object(routes_media.subprocess, "run", return_value=long_proc),
                mock.patch.object(routes_media, "probe_duration_seconds", return_value=3300.0),
                mock.patch.object(routes_media, "desktop_config_dir", return_value=self.cfg_dir),
            ):
                p_auto = client.get(
                    "/api/media/peaks",
                    params={"path": str(self.media_path), "buckets": 0},
                    headers=self.headers,
                )
                self.assertEqual(p_auto.status_code, 200)
                auto_body = p_auto.json()
                self.assertEqual(auto_body["duration"], 3300.0)
                self.assertEqual(len(auto_body["peaks"]), 48000)

            # Transcoded deep-seek stream forwards -ss <start> to FFmpeg
            captured_cmds: list[list[str]] = []

            def _fake_popen(cmd: list[str], **_kwargs: object):
                captured_cmds.append(list(cmd))
                proc = mock.Mock()
                proc.stdout = io.BytesIO(b"ftypmp42")
                proc.poll.return_value = 0
                return proc

            with mock.patch.object(routes_media.subprocess, "Popen", side_effect=_fake_popen):
                r_seek = client.get(
                    "/api/media/stream",
                    params={"path": str(self.media_path), "token": self.token, "transcode": "1", "start": "1695.5"},
                )
                self.assertEqual(r_seek.status_code, 200)
                self.assertEqual(r_seek.content, b"ftypmp42")
                self.assertEqual(len(captured_cmds), 1)
                self.assertIn("-ss", captured_cmds[0])
                ss_idx = captured_cmds[0].index("-ss")
                self.assertEqual(captured_cmds[0][ss_idx + 1], "1695.500")

    def test_config_ass_jobs_preview_and_system_fonts(self) -> None:
        with TestClient(self.app) as client:
            prev = client.post(
                "/api/jobs/preview",
                json={"command": "pipeline", "params": {"input": "https://example.com/v"}},
                headers=self.headers,
            )
            self.assertEqual(prev.status_code, 200)
            self.assertIn("stages", prev.json())

            ass_res = client.get("/api/config/ass", headers=self.headers)
            self.assertEqual(ass_res.status_code, 200)
            self.assertEqual(ass_res.json()["zhSize"], 58)

            ass_save = client.put(
                "/api/config/ass",
                json={"target": "__bilingual__", "changes": {"zhSize": 62, "primaryHex": "#fff0b3"}},
                headers=self.headers,
            )
            self.assertEqual(ass_save.status_code, 200)
            self.assertEqual(ass_save.json()["zhSize"], 62)
            self.assertEqual(ass_save.json()["primaryHex"], "#fff0b3")

            env_res = client.get("/api/config/env", headers=self.headers)
            self.assertEqual(env_res.status_code, 200)
            self.assertEqual(env_res.json()["values"]["ASR_ENGINE"], "parakeet")

            fonts_res = client.get("/api/system/fonts", headers=self.headers)
            self.assertEqual(fonts_res.status_code, 200)
            fdata = fonts_res.json()
            self.assertIn("installed", fdata)
            if os.name == "nt":
                self.assertGreater(fdata["count"], 10)

    def test_path_scoping_blocks_outside_workspace_and_traversal(self) -> None:
        outside_file = self.root / "outside.mp4"
        outside_file.write_bytes(b"outside")
        outside_json = self.root / "outside.beautified.json"
        outside_json.write_text("{}", encoding="utf-8")

        with TestClient(self.app) as client:
            r_media = client.get(
                "/api/media/stream",
                params={"path": str(outside_file), "token": self.token},
            )
            self.assertEqual(r_media.status_code, 403)

            r_sub = client.get(
                "/api/workspace/subtitles",
                params={"path": str(outside_json)},
                headers=self.headers,
            )
            self.assertEqual(r_sub.status_code, 403)

            r_mpv = client.post(
                "/api/media/open-mpv",
                json={"media_path": str(outside_file)},
                headers=self.headers,
            )
            self.assertEqual(r_mpv.status_code, 404)

            # Directory update rejects traversal segments and accepts valid local directories
            bad_ws = client.put(
                "/api/settings",
                json={"patch": {"workspace_dir": str(self.ws / ".." / "ws")}},
                headers=self.headers,
            )
            self.assertEqual(bad_ws.status_code, 400)

            alt_ws = self.root / "long folder name for 8dot3 test"
            alt_ws.mkdir()
            alt_ws_input = str(alt_ws)
            if os.name == "nt":
                import ctypes

                buf = ctypes.create_unicode_buffer(32768)
                if ctypes.windll.kernel32.GetShortPathNameW(str(alt_ws), buf, 32768):
                    alt_ws_input = buf.value
            good_ws = client.put(
                "/api/settings",
                json={"patch": {"workspace_dir": alt_ws_input}},
                headers=self.headers,
            )
            self.assertEqual(good_ws.status_code, 200)
            self.assertEqual(Path(good_ws.json()["workspace_dir"]), alt_ws.resolve())

    def test_darwin_private_prefix_alias_mapping(self) -> None:
        from subtitle_translation.gui.server.path_guard import _darwin_alias_for_real_path

        self.assertEqual(
            _darwin_alias_for_real_path("/private/var/folders/ab/demo/workspace"),
            "/var/folders/ab/demo/workspace",
        )
        self.assertEqual(_darwin_alias_for_real_path("/private/tmp/work"), "/tmp/work")
        self.assertEqual(_darwin_alias_for_real_path("/private/var"), "/var")
        self.assertIsNone(_darwin_alias_for_real_path("/private/var_other/x"))
        self.assertIsNone(_darwin_alias_for_real_path("/Users/demo/workspace"))

    def test_job_logs_tail_and_websocket_unwrapped_events(self) -> None:
        init_dir = self.root / "init_probe"
        init_dir.mkdir()
        with TestClient(self.app) as client:
            with client.websocket_connect(f"/ws/events?token={self.token}") as ws:
                hello = ws.receive_json()
                self.assertEqual(hello["type"], "connected")

                submit_res = client.post(
                    "/api/jobs",
                    json={"command": "init", "params": {"directory": str(init_dir)}},
                    headers=self.headers,
                )
                self.assertEqual(submit_res.status_code, 200)
                job_id = submit_res.json()["job"]["id"]

                seen_log_line = False
                seen_finished_job = False
                for _ in range(80):
                    msg = ws.receive_json()
                    msg_type = msg.get("type")
                    if msg_type == "job_log" and msg.get("job_id") == job_id:
                        self.assertIsInstance(msg.get("line"), dict)
                        self.assertIsInstance(msg.get("entry"), dict)
                        self.assertEqual(msg["line"], msg["entry"])
                        seen_log_line = True
                    elif msg_type == "job_updated" and msg.get("job_id") == job_id:
                        self.assertIsInstance(msg.get("job"), dict)
                        if msg["job"].get("status") in {"succeeded", "failed", "cancelled"}:
                            seen_finished_job = True
                            break

                self.assertTrue(seen_finished_job, "Expected terminal unwrapped job_updated event over WS")
                self.assertTrue(seen_log_line, "Expected unwrapped job_log event with line & entry over WS")

            all_logs = client.get(f"/api/jobs/{job_id}/logs", headers=self.headers)
            self.assertEqual(all_logs.status_code, 200)
            body = all_logs.json()
            self.assertEqual(body["lines"], body["entries"])
            self.assertGreaterEqual(len(body["lines"]), 3)

            tail_logs = client.get(
                f"/api/jobs/{job_id}/logs",
                params={"limit": 2, "tail": "true"},
                headers=self.headers,
            )
            self.assertEqual(tail_logs.status_code, 200)
            tbody = tail_logs.json()
            self.assertEqual(len(tbody["lines"]), 2)
            self.assertEqual(tbody["lines"], body["lines"][-2:])
            self.assertEqual(tbody["offset"], tbody["lines"][0]["index"])

    def test_harness_account_inspection_and_auth_controls(self) -> None:
        import time

        from subtitle_translation.gui import harness_account
        from subtitle_translation.process import CommandResult

        fake_agy = str(self.root / "agy.exe")
        Path(fake_agy).write_text("", encoding="utf-8")
        usage_json = json.dumps(
            {
                "status": "SUCCESS",
                "command": {
                    "name": "usage",
                    "data": {
                        "description": "Quota summary",
                        "groups": [
                            {
                                "name": "Gemini Models",
                                "buckets": [
                                    {
                                        "id": "gemini-5h",
                                        "name": "Five Hour Limit Remaining",
                                        "window": "5h",
                                        "remaining_fraction": 0.912,
                                        "reset_time": "2026-12-23T13:00:00Z",
                                    }
                                ],
                            }
                        ],
                    },
                },
            }
        )
        models_tsv = "Fetching available models...\ngemini-4-neon-high\tGemini Neon (High)\nclaude-opus-5-5-high\tClaude Opus 5.5 (High)\n"

        def _fake_capture(cmd: list[str], **_kwargs: object) -> CommandResult:
            args = list(cmd)[1:]
            if args == ["--version"]:
                return CommandResult(tuple(cmd), 0, "1.6.2\n", "")
            if args == ["login", "--status"]:
                return CommandResult(tuple(cmd), 0, "Signed in as demo-user@example.com (Google OAuth).\n", "")
            if args == ["usage", "--json"]:
                return CommandResult(tuple(cmd), 0, usage_json, "")
            if args == ["models"]:
                return CommandResult(tuple(cmd), 0, models_tsv, "")
            if args == ["logout"]:
                return CommandResult(tuple(cmd), 0, "Signed out.\n", "")
            return CommandResult(tuple(cmd), 1, "", "unexpected command")

        class _FakeAuthProc:
            def __init__(self) -> None:
                self.pid = 999999
                self.stdout = io.BytesIO(
                    b"Open this URL to authorize:\nhttps://accounts.example.com/oauth?state=abc\nPaste code: "
                )
                self.stdin = io.BytesIO()
                self._done = False
                self._rc: int | None = None

            def poll(self) -> int | None:
                return self._rc

            def wait(self, timeout: float | None = None) -> int:
                deadline = time.monotonic() + (timeout or 5.0)
                while not self._done and time.monotonic() < deadline:
                    if self.stdin.getvalue():
                        self._done = True
                        self._rc = 0
                        return 0
                    time.sleep(0.02)
                self._rc = 0 if self._done else 1
                return self._rc

            def kill(self) -> None:
                self._done = True
                self._rc = 1

        with (
            mock.patch.object(harness_account, "resolve_agy_executable", return_value=fake_agy),
            mock.patch.object(harness_account, "capture_command", side_effect=_fake_capture),
            TestClient(self.app) as client,
        ):
            # Strict provider allowlist
            bad = client.get("/api/harness/evil-bin/account", headers=self.headers)
            self.assertEqual(bad.status_code, 400)

            # Inspect account, usage, and live models
            acc = client.get(
                "/api/harness/antigravity/account",
                params={"include_models": "true", "refresh": "true"},
                headers=self.headers,
            )
            self.assertEqual(acc.status_code, 200)
            body = acc.json()
            self.assertTrue(body["installed"])
            self.assertTrue(body["authenticated"])
            self.assertEqual(body["account"], "demo-user@example.com")
            self.assertEqual(body["auth_method"], "Google OAuth")
            self.assertEqual(body["version"], "1.6.2")
            self.assertTrue(body["usage"]["available"])
            self.assertEqual(body["usage"]["groups"][0]["buckets"][0]["remaining_percent"], 91)
            self.assertEqual(len(body["models"]), 2)
            self.assertEqual(body["models"][0]["id"], "gemini-4-neon-high")
            self.assertTrue(len(body["effort_options"]) >= 5)

            # DeepSeek & Codex always expose curated model presets and provider-specific effort guidance
            ds_acc = client.get("/api/harness/deepseek/account", headers=self.headers).json()
            self.assertIn("deepseek-flash", [m["id"] for m in ds_acc["models"]])
            self.assertIn("deepseek-v4-pro", [m["id"] for m in ds_acc["models"]])
            self.assertTrue(ds_acc["model_hint"])
            self.assertIn("max", [o["value"] for o in ds_acc["effort_options"]])

            cx_acc = client.get("/api/harness/codex/account", headers=self.headers).json()
            self.assertIn("gpt-6.2-sol", [m["id"] for m in cx_acc["models"]])
            self.assertIn("minimal", [o["value"] for o in cx_acc["effort_options"]])

            # Active running job blocks logout / switch with 409 Conflict
            with mock.patch.object(
                self.state.job_manager,
                "list_jobs",
                return_value=[{"id": "job-running", "status": "running"}],
            ):
                blocked = client.post(
                    "/api/harness/antigravity/auth",
                    json={"action": "switch", "no_browser": False},
                    headers=self.headers,
                )
                self.assertEqual(blocked.status_code, 409)

            # Manual --no-browser switch captures OAuth URL and accepts pasted auth code
            fake_proc = _FakeAuthProc()
            with mock.patch.object(harness_account.subprocess, "Popen", return_value=fake_proc):
                started = client.post(
                    "/api/harness/antigravity/auth",
                    json={"action": "switch", "no_browser": True},
                    headers=self.headers,
                )
                self.assertEqual(started.status_code, 200)
                self.assertEqual(started.json()["session"]["action"], "switch")

                url_seen = None
                for _ in range(40):
                    polled = client.get("/api/harness/antigravity/account", headers=self.headers).json()
                    sess = polled.get("auth_session") or {}
                    if sess.get("auth_url"):
                        url_seen = sess["auth_url"]
                        break
                    time.sleep(0.05)
                self.assertEqual(url_seen, "https://accounts.example.com/oauth?state=abc")

                code_res = client.post(
                    "/api/harness/antigravity/auth/code",
                    json={"code": "fake-auth-code-123"},
                    headers=self.headers,
                )
                self.assertEqual(code_res.status_code, 200)
                self.assertIn(b"fake-auth-code-123\n", fake_proc.stdin.getvalue())

                final_status = None
                for _ in range(50):
                    polled = client.get("/api/harness/antigravity/account", headers=self.headers).json()
                    sess = polled.get("auth_session") or {}
                    if sess.get("status") in {"succeeded", "failed", "cancelled"}:
                        final_status = sess["status"]
                        break
                    time.sleep(0.05)
                self.assertEqual(final_status, "succeeded")

    def test_harness_install_guide_and_background_installer(self) -> None:
        import time

        from subtitle_translation.gui import harness_installer
        from subtitle_translation.process import CommandResult

        fake_node = str(self.root / "node.exe")
        fake_npm = str(self.root / "npm.cmd")
        Path(fake_node).write_text("", encoding="utf-8")
        Path(fake_npm).write_text("", encoding="utf-8")

        def _fake_capture(cmd: list[str], **_kwargs: object) -> CommandResult:
            exe_name = Path(cmd[0]).name.lower()
            if "node" in exe_name:
                return CommandResult(tuple(cmd), 0, "v24.14.1\n", "")
            if "npm" in exe_name:
                return CommandResult(tuple(cmd), 0, "11.11.0\n", "")
            return CommandResult(tuple(cmd), 1, "", "not found")

        class _FakeInstallProc:
            def __init__(self) -> None:
                self.pid = 888888
                self.stdout = io.BytesIO(b"added 1 package in 2s\n@openai/codex@0.180.0\n")
                self._rc: int | None = None

            def poll(self) -> int | None:
                return self._rc

            def wait(self, timeout: float | None = None) -> int:
                self._rc = 0
                return 0

            def kill(self) -> None:
                self._rc = 1

        def _fake_which(name: str) -> str | None:
            if name in {"npm", "npm.cmd"}:
                return fake_npm
            if name == "node":
                return fake_node
            return None

        with (
            mock.patch.object(harness_installer.shutil, "which", side_effect=_fake_which),
            mock.patch.object(harness_installer, "capture_command", side_effect=_fake_capture),
            mock.patch.object(
                harness_installer,
                "inspect_harness_account",
                return_value={
                    "provider": "codex",
                    "display_name": "OpenAI Codex CLI (codex)",
                    "installed": False,
                    "executable": None,
                    "version": None,
                    "authenticated": False,
                    "account": None,
                    "auth_method": None,
                    "status_text": "not installed",
                    "supports_browser_login": True,
                    "supports_no_browser_login": False,
                    "supports_logout": True,
                    "usage": {"available": False, "description": "", "groups": []},
                    "models": [],
                },
            ),
            TestClient(self.app) as client,
        ):
            bad = client.get("/api/harness/bad-cli/install-guide", headers=self.headers)
            self.assertEqual(bad.status_code, 400)

            guide_res = client.get("/api/harness/codex/install-guide", headers=self.headers)
            self.assertEqual(guide_res.status_code, 200)
            guide = guide_res.json()
            self.assertEqual(guide["provider"], "codex")
            self.assertEqual(guide["package_name"], "@openai/codex")
            self.assertTrue(guide["can_auto_install"])
            self.assertEqual(guide["prereqs"][0]["id"], "node")
            self.assertTrue(guide["prereqs"][0]["ok"])
            self.assertEqual(guide["auth_step"]["env_key"], "OPENAI_API_KEY")

            ds_res = client.get("/api/harness/deepseek/install-guide", headers=self.headers)
            self.assertEqual(ds_res.status_code, 200)
            self.assertEqual(ds_res.json()["package_name"], "@deepseek-ai/dsh")
            self.assertEqual(ds_res.json()["auth_step"]["env_key"], "DEEPSEEK_API_KEY")

            # Quoted Windows paths with spaces round-trip cleanly without doubling backslashes
            spaced_win_path = r"C:\Users\Demo User\Program Files\demo cli.exe"
            put_env = client.put(
                "/api/config/env",
                json={"updates": {"DSH_PATH": spaced_win_path}},
                headers=self.headers,
            )
            self.assertEqual(put_env.status_code, 200)
            self.assertEqual(put_env.json()["values"]["DSH_PATH"], spaced_win_path)
            # Re-saving preserves exact single backslashes
            put_env2 = client.put(
                "/api/config/env",
                json={"updates": {"HARNESS_EFFORT": "high"}},
                headers=self.headers,
            )
            self.assertEqual(put_env2.status_code, 200)
            self.assertEqual(put_env2.json()["values"]["DSH_PATH"], spaced_win_path)
            # Reset DSH_PATH back to empty
            client.put("/api/config/env", json={"updates": {"DSH_PATH": ""}}, headers=self.headers)

            captured_cmds: list[list[str]] = []

            def _fake_popen(cmd: list[str], **_kwargs: object) -> _FakeInstallProc:
                captured_cmds.append(list(cmd))
                return _FakeInstallProc()

            with (
                mock.patch.object(harness_installer.subprocess, "Popen", side_effect=_fake_popen),
                mock.patch.object(self.state, "get_or_refresh_harness_account", return_value={"provider": "codex"}),
                mock.patch.object(self.state, "trigger_health_refresh", return_value=False),
            ):
                start_res = client.post("/api/harness/codex/install", headers=self.headers)
                self.assertEqual(start_res.status_code, 200)
                self.assertTrue(start_res.json()["ok"])

                done_session = None
                for _ in range(50):
                    polled = client.get("/api/harness/codex/install-guide", headers=self.headers).json()
                    sess = polled.get("install_session") or {}
                    if sess.get("status") in {"succeeded", "failed", "cancelled"}:
                        done_session = sess
                        break
                    time.sleep(0.04)

                self.assertIsNotNone(done_session)
                self.assertEqual(done_session["status"], "succeeded")
                self.assertTrue(any("@openai/codex" in line for line in done_session["logs"]))
                self.assertEqual(len(captured_cmds), 1)
                self.assertEqual(captured_cmds[0][-3:], ["install", "-g", "@openai/codex@latest"])

    def test_v42_display_en_aegisub_garbage_external_ass_guard_and_validation(self) -> None:
        with TestClient(self.app) as client:
            # 1. Load subtitle -> returns display_en & ass_modified_externally=False initially
            sub = client.get("/api/workspace/subtitles", params={"path": str(self.sub_path)}, headers=self.headers)
            self.assertEqual(sub.status_code, 200)
            doc = sub.json()
            ev = doc["segments"][0]["split_events"][0]
            self.assertEqual(ev["en"], "Hello world.")
            self.assertEqual(ev["display_en"], "Hello world.")
            self.assertFalse(ev["has_display_en"])
            self.assertFalse(doc["ass_modified_externally"])

            # 2. Invalid patch returns 422 with clear Chinese event detail (not generic 400)
            bad = client.put(
                "/api/workspace/subtitles",
                json={
                    "path": str(self.sub_path),
                    "expected_sha256": doc["sha256"],
                    "segments_patch": [
                        {
                            "id": 1,
                            "translation": "你好",
                            "split_events": [{"id": "1:0", "zh": "   ", "start": 0.5, "end": 2.4}],
                        }
                    ],
                    "reexport": False,
                },
                headers=self.headers,
            )
            self.assertEqual(bad.status_code, 422)
            self.assertIn("1:0", bad.json()["detail"])

            # 3. Edit display_en and re-export -> writes cleaned English & [Aegisub Project Garbage]
            saved = client.put(
                "/api/workspace/subtitles",
                json={
                    "path": str(self.sub_path),
                    "expected_sha256": doc["sha256"],
                    "segments_patch": [
                        {
                            "id": 1,
                            "translation": "你好，新世界！",
                            "split_events": [
                                {
                                    "id": "1:0",
                                    "zh": "你好，新世界！",
                                    "display_en": "Hello, clean world!",
                                    "start": 0.5,
                                    "end": 2.4,
                                }
                            ],
                        }
                    ],
                    "reexport": True,
                },
                headers=self.headers,
            )
            self.assertEqual(saved.status_code, 200, saved.text)
            saved_doc = saved.json()
            ev_after = saved_doc["segments"][0]["split_events"][0]
            self.assertEqual(ev_after["en"], "Hello world.")
            self.assertEqual(ev_after["display_en"], "Hello, clean world!")
            self.assertTrue(ev_after["has_display_en"])

            ass_path = Path(saved_doc["ass_path"])
            self.assertTrue(ass_path.is_file())
            ass_text = ass_path.read_text(encoding="utf-8")
            self.assertIn("[Aegisub Project Garbage]", ass_text)
            self.assertIn("Video File: demo.mp4", ass_text)
            self.assertIn("Audio File: demo.mp4", ass_text)
            self.assertIn("Hello, clean world!", ass_text)

            # 4. Simulate external Aegisub edit newer than JSON -> triggers ass_modified_externally
            future_mtime = os.path.getmtime(self.sub_path) + 30.0
            os.utime(ass_path, (future_mtime, future_mtime))
            reloaded = client.get("/api/workspace/subtitles", params={"path": str(self.sub_path)}, headers=self.headers).json()
            self.assertTrue(reloaded["ass_modified_externally"])

    def test_v42_delete_running_job_returns_409_and_ass_alpha_and_tool_lock(self) -> None:
        from subtitle_translation.gui.server import routes_config

        with TestClient(self.app) as client:
            # 1. DELETE on running job returns 409 Conflict instead of HTTP 500
            with mock.patch.object(self.state.job_manager, "delete", side_effect=ValueError("cannot delete active job")):
                res = client.delete("/api/jobs/job-active-1", headers=self.headers)
            self.assertEqual(res.status_code, 409)
            self.assertIn("停止", res.json()["detail"])

            # 2. External tool paths persist through /api/settings
            upd = client.put(
                "/api/settings",
                json={"patch": {"aegisub_path": r"C:\Tools\Aegisub\aegisub.exe", "external_player_path": r"C:\Tools\mpv.exe"}},
                headers=self.headers,
            )
            self.assertEqual(upd.status_code, 200)
            self.assertEqual(upd.json()["aegisub_path"], r"C:\Tools\Aegisub\aegisub.exe")
            self.assertEqual(upd.json()["external_player_path"], r"C:\Tools\mpv.exe")

            # 3. ASS color save preserves non-opaque alpha on outline/primary colours
            tpl = SAMPLE_TEMPLATE_ASS.replace("&H00000000,&H80000000", "&H40000000,&H80000000")
            (self.proj / "template.ass").write_text(tpl, encoding="utf-8")
            ass_res = client.put(
                "/api/config/ass",
                json={"target": "__bilingual__", "changes": {"outlineHex": "#112233"}},
                headers=self.headers,
            )
            self.assertEqual(ass_res.status_code, 200)
            new_tpl = (self.proj / "template.ass").read_text(encoding="utf-8")
            self.assertIn("&H40332211", new_tpl)

            # 4. Concurrent tool update lock returns 409 while same tool_id is active
            with routes_config._TOOL_UPDATE_LOCK:
                routes_config._ACTIVE_TOOL_UPDATES.add("yt-dlp")
            try:
                dup = client.post("/api/tools/yt-dlp/update", json={"force_standalone": False}, headers=self.headers)
                self.assertEqual(dup.status_code, 409)
            finally:
                with routes_config._TOOL_UPDATE_LOCK:
                    routes_config._ACTIVE_TOOL_UPDATES.discard("yt-dlp")


if __name__ == "__main__":
    unittest.main()

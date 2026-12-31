"""Tests for v5 Phase 5 Subtitle Studio Pro: multi-format export and scene cut loading."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = REPO_ROOT / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from subtitle_translation.gui import settings as desktop_settings
from subtitle_translation.gui.server import ServerState, create_app
from subtitle_translation.gui.subtitle_exporter import (
    export_subtitle_format,
    load_scene_cuts_for_project,
)


class SubtitleStudioProTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.proj = self.root / "proj"
        self.ws = self.root / "ws"
        self.state_dir = self.root / "state"
        self.cfg_dir = self.root / "cfg"
        self.vid_dir = self.ws / "Studio_Demo"
        for d in (self.proj, self.ws, self.state_dir, self.cfg_dir, self.vid_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.sub_path = self.vid_dir / "episode.beautified.json"
        self.sub_path.write_text(
            json.dumps(
                {
                    "language": "en",
                    "subtitle_languages": {"source": "en", "target": "zh"},
                    "pipeline": {"source": "translate_srt.py", "format": "json-first-transcript"},
                    "segments": [
                        {
                            "id": 1,
                            "start": 1.25,
                            "end": 3.5,
                            "text": "Hello world.",
                            "translation": "你好，世界。",
                            "split_events": [
                                {
                                    "id": "1:0",
                                    "start": 1.25,
                                    "end": 3.5,
                                    "en": "Hello world.",
                                    "zh": "你好，世界。",
                                }
                            ],
                        },
                        {
                            "id": 2,
                            "start": 4.0,
                            "end": 6.75,
                            "text": "Welcome to Studio Pro.",
                            "translation": "欢迎来到专业工作台。",
                            "split_events": [
                                {
                                    "id": "2:0",
                                    "start": 4.0,
                                    "end": 6.75,
                                    "en": "Welcome to Studio Pro.",
                                    "zh": "欢迎来到专业工作台。",
                                }
                            ],
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (self.vid_dir / "episode.scenes.json").write_text(
            json.dumps({"scenes": [{"time": 3.8}, {"time": 1.2}, {"time": 3.8}]}),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_multi_format_exporter_outputs_all_five_formats(self) -> None:
        for fmt, marker in (
            ("vtt", "WEBVTT"),
            ("srt_bilingual", "00:00:01,250 --> 00:00:03,500"),
            ("srt_target", "你好，世界。"),
            ("txt_bilingual", "[00:01] 你好，世界。"),
            ("markdown", "| `00:01` | 你好，世界。 | Hello world. |"),
        ):
            res = export_subtitle_format(self.sub_path, fmt, bilingual=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["cue_count"], 2)
            out_file = Path(res["path"])
            self.assertTrue(out_file.is_file())
            text = out_file.read_text(encoding="utf-8")
            self.assertIn(marker, text)

        with self.assertRaises(ValueError):
            export_subtitle_format(self.sub_path, "unsupported")

    def test_scene_cuts_loader_deduplicates_and_sorts(self) -> None:
        res = load_scene_cuts_for_project(self.vid_dir)
        self.assertEqual(res["cuts"], [1.2, 3.8])
        self.assertEqual(res["count"], 2)

    def test_fastapi_export_and_scenes_routes(self) -> None:
        token = "studio-pro-token-999"
        headers = {"X-SubFlow-Token": token}
        with (
            mock.patch.object(desktop_settings, "desktop_config_dir", return_value=self.cfg_dir),
            mock.patch.object(desktop_settings, "desktop_settings_file", return_value=self.cfg_dir / "settings.json"),
        ):
            state = ServerState(
                project_dir=self.proj,
                workspace_dir=self.ws,
                token=token,
                state_dir=self.state_dir,
                persist_settings=False,
            )
            app = create_app(state)
            try:
                with TestClient(app) as client:
                    sc = client.get("/api/workspace/scenes", params={"path": str(self.vid_dir)}, headers=headers)
                    self.assertEqual(sc.status_code, 200)
                    self.assertEqual(sc.json()["cuts"], [1.2, 3.8])

                    ex = client.post(
                        "/api/workspace/subtitles/export",
                        json={"path": str(self.sub_path), "format": "vtt", "bilingual": True},
                        headers=headers,
                    )
                    self.assertEqual(ex.status_code, 200)
                    body = ex.json()
                    self.assertTrue(body["ok"])
                    self.assertEqual(body["cue_count"], 2)
                    self.assertTrue(Path(body["path"]).is_file())

                    fx = client.post(
                        "/api/workspace/subtitles/export",
                        json={
                            "path": str(self.sub_path),
                            "format": "fcpxml",
                            "bilingual": True,
                            "fps": "24000/1001",
                            "width": 3840,
                            "height": 2160,
                            "start_tc": "01:00:00:00",
                        },
                        headers=headers,
                    )
                    self.assertEqual(fx.status_code, 200)
                    fbody = fx.json()
                    self.assertEqual(fbody["timeline"]["source"], "explicit")
                    self.assertEqual(fbody["timeline"]["fps_num"], 24000)
                    self.assertEqual(fbody["timeline"]["fps_den"], 1001)
                    self.assertEqual(fbody["timeline"]["width"], 3840)
                    self.assertEqual(fbody["timeline"]["height"], 2160)
                    self.assertEqual(fbody["timeline"]["start_tc"], "01:00:00:00")

                    bad_fps = client.post(
                        "/api/workspace/subtitles/export",
                        json={"path": str(self.sub_path), "format": "fcpxml", "fps": "0/0"},
                        headers=headers,
                    )
                    self.assertEqual(bad_fps.status_code, 400)
                    for overflow_fps in ("1e309", "1" + "0" * 400):
                        ov_fps = client.post(
                            "/api/workspace/subtitles/export",
                            json={"path": str(self.sub_path), "format": "fcpxml", "fps": overflow_fps},
                            headers=headers,
                        )
                        self.assertEqual(ov_fps.status_code, 400)
                    ov_tc = client.post(
                        "/api/workspace/subtitles/export",
                        json={"path": str(self.sub_path), "format": "fcpxml", "start_tc": "1e309"},
                        headers=headers,
                    )
                    self.assertEqual(ov_tc.status_code, 400)
                    bad_dim = client.post(
                        "/api/workspace/subtitles/export",
                        json={"path": str(self.sub_path), "format": "fcpxml", "width": -1},
                        headers=headers,
                    )
                    self.assertEqual(bad_dim.status_code, 422)
            finally:
                state.detach_and_shutdown()


if __name__ == "__main__":
    unittest.main()

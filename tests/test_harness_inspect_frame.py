"""Unit tests for #4 AI Harness sandboxed read-only inspect-frame tool."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
from unittest import mock

from subtitle_translation.harness import antigravity, arbiter, bundle
from subtitle_translation.process import CommandResult
from subtitle_translation.source_review import SourceUnit


class HarnessInspectFrameTests(unittest.TestCase):
    def _make_bundle(
        self,
        root: pathlib.Path,
        *,
        with_video: bool = True,
        max_inspect_frames: int = 24,
    ) -> pathlib.Path:
        root.mkdir(parents=True, exist_ok=True)
        src_json = root / "clip.json"
        src_json.write_text(
            json.dumps({"language": "en", "segments": [{"start": 0.0, "end": 10.0, "text": "Hello."}]}),
            encoding="utf-8",
        )
        video = root / "clip.mkv"
        if with_video:
            video.write_bytes(b"fake-video")
        units = [SourceUnit(id=1, text="Hello.", start=0.0, end=10.0, source_id="asr:1")]
        return bundle.prepare_job_bundle(
            project_dir=root,
            source_json_path=src_json,
            source_units=units,
            source_lang_code="en",
            target_lang_code="zh",
            source_lang_name="English",
            target_lang_name="Chinese",
            mfa_enabled=False,
            split_enabled=False,
            skip_knowledge=True,
            glossary_prompt="g",
            translate_prompt="t",
            split_prompt="s",
            metadata={"title": "Demo", "url": "", "description": "", "tags": []},
            chapters=[],
            has_metadata=False,
            video_path=video if with_video else None,
            ffmpeg_executable="ffmpeg-test",
            max_inspect_frames=max_inspect_frames,
        )

    def test_valid_frame_extraction_crop_filter_and_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            job_dir = self._make_bundle(root, with_video=True)
            task_md = (job_dir / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("inspect-frame", task_md)

            calls: list[list[str]] = []

            def fake_capture(cmd, **kwargs):
                calls.append(list(cmd))
                pathlib.Path(cmd[-1]).write_bytes(b"\xff\xd8\xff\xe0FAKEJPG")
                return CommandResult(tuple(cmd), 0, "", "")

            with mock.patch.object(arbiter, "capture_command", side_effect=fake_capture):
                # 1. Full frame extraction
                res1 = arbiter.run_inspect_frame(job_dir, at=2.501)
                self.assertTrue(res1["ok"])
                self.assertFalse(res1["cached"])
                self.assertTrue(res1["path"].startswith("out/_frames/"))
                self.assertTrue((job_dir / res1["path"]).is_file())
                self.assertEqual(len(calls), 1)
                self.assertIn("scale=1280:720:force_original_aspect_ratio=decrease", calls[0])
                self.assertIn("-ss", calls[0])
                self.assertIn("-threads", calls[0])

                # 2. Snapped 1/12s cache hit does NOT invoke ffmpeg again
                res2 = arbiter.run_inspect_frame(job_dir, at=2.502)
                self.assertTrue(res2["ok"])
                self.assertTrue(res2["cached"])
                self.assertEqual(res2["path"], res1["path"])
                self.assertEqual(len(calls), 1)

                # 3. Normalized crop generates exact crop + safe clip scale filter
                res3 = arbiter.run_inspect_frame(job_dir, at=5.0, crop="0.1,0.2,0.8,0.9")
                self.assertTrue(res3["ok"])
                self.assertFalse(res3["cached"])
                self.assertEqual(len(calls), 2)
                vf = calls[1][calls[1].index("-vf") + 1]
                self.assertIn("crop=w=ceil(iw*0.8)-floor(iw*0.1):h=ceil(ih*0.9)-floor(ih*0.2):x=floor(iw*0.1):y=floor(ih*0.2):exact=1", vf)
                self.assertIn("scale=w='clip(round(720*iw/ih),1,1280)':h='clip(round(1280*ih/iw),1,720)'", vf)

    def test_rejects_invalid_crop_out_of_range_timestamp_no_video_and_quota(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            # No video -> structured no_video response
            no_vid_job = self._make_bundle(root / "nv", with_video=False)
            res_nv = arbiter.run_inspect_frame(no_vid_job, at=1.0)
            self.assertFalse(res_nv["ok"])
            self.assertEqual(res_nv["reason"], "no_video")

            # With video + quota=1
            job_dir = self._make_bundle(root / "q1", with_video=True, max_inspect_frames=1)
            self.assertEqual(arbiter.run_inspect_frame(job_dir, at=-1.0)["reason"], "timestamp_out_of_range")
            self.assertEqual(arbiter.run_inspect_frame(job_dir, at=999.0)["reason"], "timestamp_out_of_range")
            self.assertEqual(arbiter.run_inspect_frame(job_dir, at=1.0, crop="0.5,0.2,0.4,0.8")["reason"], "invalid_crop")
            self.assertEqual(arbiter.run_inspect_frame(job_dir, at=1.0, crop="0.1,0.2,1.5,0.8")["reason"], "invalid_crop")

            def fake_capture(cmd, **kwargs):
                pathlib.Path(cmd[-1]).write_bytes(b"\xff\xd8\xff\xe0JPG")
                return CommandResult(tuple(cmd), 0, "", "")

            with mock.patch.object(arbiter, "capture_command", side_effect=fake_capture):
                ok1 = arbiter.run_inspect_frame(job_dir, at=1.0)
                self.assertTrue(ok1["ok"])
                over = arbiter.run_inspect_frame(job_dir, at=3.0)
                self.assertFalse(over["ok"])
                self.assertEqual(over["reason"], "quota_exceeded")

    def test_antigravity_settings_allow_inspect_frame_and_verify_bundle_ignores_frames(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            job_dir = self._make_bundle(root, with_video=True)
            settings = antigravity.build_session_settings(job_dir)
            allow = settings["permissions"]["allow"]
            self.assertTrue(
                any("inspect-frame" in rule and "--job-dir" in rule and job_dir.name in rule for rule in allow)
            )

            # Prepare valid skipped-knowledge output plus auxiliary out/_frames/*.jpg
            arbiter.prepare_skipped_knowledge_sentences(job_dir)
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps({"items": [{"id": 1, "zh": "你好"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            frames = job_dir / "out" / "_frames"
            frames.mkdir(parents=True, exist_ok=True)
            (frames / "deadbeef.jpg").write_bytes(b"\xff\xd8\xff\xe0JPG")

            report = arbiter.run_verify_bundle(job_dir)
            self.assertTrue(report["ok"], report)


if __name__ == "__main__":
    unittest.main()

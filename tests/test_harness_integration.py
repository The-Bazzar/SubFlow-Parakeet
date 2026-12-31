import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batch_runtime
import translate_srt as t
from subtitle_translation import pipeline, windowed_mfa
from subtitle_translation.config import ProjectConfig
from subtitle_translation.harness.adapter import HarnessRunResult, HarnessRuntimeInfo
from subtitle_translation.harness.arbiter import run_commit_review
from subtitle_translation.harness.runner import run_harness_semantic_workflow


def _make_project(root: Path) -> tuple[Path, Path, Path]:
    source = root / "video.json"
    source.write_text(
        json.dumps(
            {
                "language": "en",
                "segments": [
                    {
                        "start": 0.0,
                        "end": 2.0,
                        "text": "Hello world.",
                        "words": [
                            {"word": "Hello", "start": 0.0, "end": 0.8},
                            {"word": "world.", "start": 0.9, "end": 2.0},
                        ],
                    },
                    {
                        "start": 2.1,
                        "end": 4.2,
                        "text": "This is a test.",
                        "words": [
                            {"word": "This", "start": 2.1, "end": 2.5},
                            {"word": "is", "start": 2.5, "end": 2.8},
                            {"word": "a", "start": 2.8, "end": 3.0},
                            {"word": "test.", "start": 3.0, "end": 4.2},
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    video = root / "video.mkv"
    video.write_bytes(b"fake-video")
    template = root / "template.ass"
    template.write_text(
        "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: bi-en,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n"
        "Style: bi-zh,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
        encoding="utf-8",
    )
    return source, video, template


class _FakeRepairingAdapter:
    provider = "antigravity"

    def __init__(self):
        self.calls = []

    def preflight(self, config):
        return HarnessRuntimeInfo("antigravity", "agy", "1.5.27", "gemini-4-neon-high", "high")

    def identity(self, config, runtime=None):
        return {"backend": "harness", "provider": "antigravity", "model": "gemini-4-neon-high", "effort": "high"}

    def run_job(self, job_dir, prompt, config, *, resume_conversation_id=None, timeout_seconds=1800.0, admission_guard=None):
        self.calls.append((resume_conversation_id, prompt))
        if len(self.calls) == 1:
            # First turn commits review, but intentionally leaves sentence #2 missing.
            (job_dir / "out" / "glossary.md").write_text("# Glossary\n- test: 测试\n", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
            assert run_commit_review(job_dir)["ok"]
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 1,
                                "zh": "你好世界",
                                "source_parts": ["Hello world."],
                                "target_parts": ["你好世界"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            return HarnessRunResult(exit_code=0, conversation_id="conv-repair-1")

        # Second turn fixes missing sentence #2 on resume.
        (job_dir / "out" / "subtitles_part_001.json").write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "id": 1,
                            "zh": "你好世界",
                            "source_parts": ["Hello world."],
                            "target_parts": ["你好世界"],
                        },
                        {
                            "id": 2,
                            "zh": "这是一个测试",
                            "source_parts": ["This is", "a test."],
                            "target_parts": ["这是", "一个测试"],
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return HarnessRunResult(exit_code=0, conversation_id="conv-repair-1")


class _FakeTimeoutAdapter:
    provider = "antigravity"

    def __init__(self, *, complete_bundle: bool):
        self.complete_bundle = complete_bundle
        self.calls = []

    def preflight(self, config):
        return HarnessRuntimeInfo("antigravity", "agy", "1.6.1", "gemini-4-carbon-high", "high")

    def identity(self, config, runtime=None):
        return {"backend": "harness", "provider": "antigravity", "model": "gemini-4-carbon-high", "effort": "high"}

    def run_job(self, job_dir, prompt, config, *, resume_conversation_id=None, timeout_seconds=1800.0, admission_guard=None):
        self.calls.append((job_dir, resume_conversation_id, prompt))
        (job_dir / "out" / "glossary.md").write_text("# Glossary\n- test: 测试\n", encoding="utf-8")
        (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
        assert run_commit_review(job_dir)["ok"]
        items = [
            {
                "id": 1,
                "zh": "你好世界",
                "source_parts": ["Hello world."],
                "target_parts": ["你好世界"],
            }
        ]
        if self.complete_bundle:
            items.append(
                {
                    "id": 2,
                    "zh": "这是一个测试",
                    "source_parts": ["This is", "a test."],
                    "target_parts": ["这是", "一个测试"],
                }
            )
        (job_dir / "out" / "subtitles_part_001.json").write_text(
            json.dumps({"items": items}, ensure_ascii=False),
            encoding="utf-8",
        )
        return HarnessRunResult(exit_code=124, conversation_id="conv-timeout-1", timed_out=True)


class HarnessIntegrationTests(unittest.TestCase):
    def test_runner_accepts_verified_bundle_when_harness_times_out_after_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, _, _ = _make_project(root)
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _FakeTimeoutAdapter(complete_bundle=True)
            config = ProjectConfig(root, {"SEMANTIC_BACKEND": "harness", "HARNESS_PROVIDER": "antigravity"})

            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                outcome = run_harness_semantic_workflow(
                    source, ctx, config, mfa_enabled=True, split_enabled=True, skip_knowledge=False
                )
            self.assertEqual(len(adapter.calls), 1)
            self.assertEqual(len(outcome.imported.transcript.segments), 2)
            self.assertTrue(Path(ctx.glossary).is_file())

    def test_runner_raises_timeout_when_timed_out_bundle_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, _, _ = _make_project(root)
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _FakeTimeoutAdapter(complete_bundle=False)
            config = ProjectConfig(root, {"SEMANTIC_BACKEND": "harness", "HARNESS_PROVIDER": "antigravity"})

            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                with self.assertRaises(TimeoutError):
                    run_harness_semantic_workflow(
                        source, ctx, config, mfa_enabled=True, split_enabled=True, skip_knowledge=False
                    )
            self.assertEqual(len(adapter.calls), 1)

    def test_runner_reuses_verified_bundle_for_matching_inputs_and_respects_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, _, _ = _make_project(root)
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _FakeTimeoutAdapter(complete_bundle=True)
            config = ProjectConfig(root, {"SEMANTIC_BACKEND": "harness", "HARNESS_PROVIDER": "antigravity"})

            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                first = run_harness_semantic_workflow(
                    source,
                    ctx,
                    config,
                    mfa_enabled=True,
                    split_enabled=True,
                    skip_knowledge=False,
                    reuse_verified_bundle=True,
                )
                self.assertEqual(len(adapter.calls), 1)

                # A newer incomplete failed attempt should be ignored in favor of the earlier verified bundle.
                failed_dir = first.job_dir.parent / "zzzz_failed_later"
                (failed_dir / "out").mkdir(parents=True)
                (failed_dir / "job_manifest.json").write_text(
                    (first.job_dir / "job_manifest.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )

                reused = run_harness_semantic_workflow(
                    source,
                    ctx,
                    config,
                    mfa_enabled=True,
                    split_enabled=True,
                    skip_knowledge=False,
                    reuse_verified_bundle=True,
                )
                self.assertEqual(len(adapter.calls), 1)
                self.assertEqual(reused.job_dir, first.job_dir)
                self.assertEqual(len(reused.imported.transcript.segments), 2)

                # Explicit rebuild disables verified bundle reuse.
                rebuilt = run_harness_semantic_workflow(
                    source,
                    ctx,
                    config,
                    mfa_enabled=True,
                    split_enabled=True,
                    skip_knowledge=False,
                    reuse_verified_bundle=False,
                )
                self.assertEqual(len(adapter.calls), 2)
                self.assertNotEqual(rebuilt.job_dir, first.job_dir)

                # Adding metadata changes required deliverables and must invalidate reuse.
                Path(ctx.desc).write_text("Video description added later", encoding="utf-8")
                with self.assertRaises(TimeoutError):
                    run_harness_semantic_workflow(
                        source,
                        ctx,
                        config,
                        mfa_enabled=True,
                        split_enabled=True,
                        skip_knowledge=False,
                        reuse_verified_bundle=True,
                    )
                self.assertEqual(len(adapter.calls), 3)

    def test_translate_main_harness_reuses_bundle_in_pipeline_mode_but_rebuilds_on_rerun_or_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, video_path, template_path = _make_project(root)
            adapter = _FakeTimeoutAdapter(complete_bundle=True)
            overrides = {
                "SEMANTIC_BACKEND": "harness",
                "HARNESS_PROVIDER": "antigravity",
                "MFA_ENABLED": "0",
                "PIPELINE_SKIP_SCENE_DETECTION": "1",
                "PROOFREAD": "0",
            }
            with patch.object(t, "load_env", return_value={}), \
                 patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                code1 = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides=overrides,
                    rerun_translation=False,
                )
                self.assertEqual(code1, 0)
                self.assertEqual(len(adapter.calls), 1)

                # Pipeline-style retry (rerun_translation=False, FORCE_REBUILD=0) reuses verified bundle.
                code2 = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides=overrides,
                    rerun_translation=False,
                )
                self.assertEqual(code2, 0)
                self.assertEqual(len(adapter.calls), 1)

                # Explicit `translate` (rerun_translation=True) must re-invoke harness.
                code3 = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides=overrides,
                    rerun_translation=True,
                )
                self.assertEqual(code3, 0)
                self.assertEqual(len(adapter.calls), 2)

                # FORCE_REBUILD=1 must also re-invoke harness.
                code4 = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides={**overrides, "FORCE_REBUILD": "1"},
                    rerun_translation=False,
                )
                self.assertEqual(code4, 0)
                self.assertEqual(len(adapter.calls), 3)

    def test_p0a_harness_cached_replay_and_midrun_protect_externally_edited_ass(self):
        from subtitle_translation.ass_baseline import inspect_ass_overwrite_status

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source_path, video_path, template_path = _make_project(root)
            adapter = _FakeTimeoutAdapter(complete_bundle=True)
            overrides = {
                "SEMANTIC_BACKEND": "harness",
                "HARNESS_PROVIDER": "antigravity",
                "MFA_ENABLED": "0",
                "PIPELINE_SKIP_SCENE_DETECTION": "1",
                "PROOFREAD": "0",
                "FORCE_REBUILD": "0",
            }
            with patch.object(t, "load_env", return_value={}), \
                 patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                self.assertEqual(
                    t.main(
                        [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                        stage_overrides=overrides,
                        rerun_translation=False,
                    ),
                    0,
                )
                self.assertEqual(len(adapter.calls), 1)

                ass_files = {
                    "en": root / "video.en.ass",
                    "zh": root / "video.zh.ass",
                    "bi": root / "video.en-zh.ass",
                }
                orig_contents = {k: p.read_bytes() for k, p in ass_files.items()}
                edited_snapshots = {}
                for key, path in ass_files.items():
                    path.write_text(path.read_text(encoding="utf-8") + f"; harness manual {key}\n", encoding="utf-8")
                    edited_snapshots[key] = path.read_bytes()
                    self.assertTrue(inspect_ass_overwrite_status(path, project_dir=root)["modified"])

                beautified_path = root / "video.beautified.json"
                baseline_path = root / ".asr_work" / "export_state" / "ass_baseline.json"
                beautified_before = beautified_path.read_bytes()
                baseline_before = baseline_path.read_bytes()

                # Cached replay (rerun_translation=False) & FORCE_REBUILD=1 must both refuse with 0 extra adapter calls
                for extra in ({}, {"FORCE_REBUILD": "1"}):
                    code = t.main(
                        [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                        stage_overrides={**overrides, **extra},
                        rerun_translation=False,
                    )
                    self.assertEqual(code, 1)
                    self.assertEqual(len(adapter.calls), 1)
                    for key, path in ass_files.items():
                        self.assertEqual(path.read_bytes(), edited_snapshots[key])
                        self.assertTrue(inspect_ass_overwrite_status(path, project_dir=root)["modified"])
                    self.assertEqual(beautified_path.read_bytes(), beautified_before)
                    self.assertEqual(baseline_path.read_bytes(), baseline_before)

                # Restoring only en & bi while keeping zh modified still blocks replay
                ass_files["en"].write_bytes(orig_contents["en"])
                ass_files["bi"].write_bytes(orig_contents["bi"])
                code_single = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides=overrides,
                    rerun_translation=False,
                )
                self.assertEqual(code_single, 1)
                self.assertEqual(len(adapter.calls), 1)
                self.assertEqual(ass_files["zh"].read_bytes(), edited_snapshots["zh"])

                # Restoring all 3 to baseline allows clean unmodified cached replay with 0 extra adapter calls
                ass_files["zh"].write_bytes(orig_contents["zh"])
                code_clean = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides=overrides,
                    rerun_translation=False,
                )
                self.assertEqual(code_clean, 0)
                self.assertEqual(len(adapter.calls), 1)

        # Mid-run edit during harness adapter execution blocks final publish and preserves old JSON/ASS/baseline
        with tempfile.TemporaryDirectory() as tmp2:
            root2 = Path(tmp2).resolve()
            source_path2, video_path2, template_path2 = _make_project(root2)
            base_adapter = _FakeTimeoutAdapter(complete_bundle=True)
            overrides2 = {
                "SEMANTIC_BACKEND": "harness",
                "HARNESS_PROVIDER": "antigravity",
                "MFA_ENABLED": "0",
                "PIPELINE_SKIP_SCENE_DETECTION": "1",
                "PROOFREAD": "0",
            }
            with patch.object(t, "load_env", return_value={}), \
                 patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=base_adapter):
                self.assertEqual(
                    t.main(
                        [str(source_path2), "--video", str(video_path2), "--template", str(template_path2)],
                        stage_overrides=overrides2,
                        rerun_translation=False,
                    ),
                    0,
                )
            beautified_before2 = (root2 / "video.beautified.json").read_bytes()
            baseline_before2 = (root2 / ".asr_work" / "export_state" / "ass_baseline.json").read_bytes()
            zh_ass2 = root2 / "video.zh.ass"
            zh_edited_midrun = b""

            orig_run_job = base_adapter.run_job

            def run_job_and_edit(*args, **kwargs):
                nonlocal zh_edited_midrun
                res = orig_run_job(*args, **kwargs)
                zh_ass2.write_text(zh_ass2.read_text(encoding="utf-8") + "; midrun harness edit\n", encoding="utf-8")
                zh_edited_midrun = zh_ass2.read_bytes()
                return res

            with patch.object(t, "load_env", return_value={}), \
                 patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=base_adapter), \
                 patch.object(base_adapter, "run_job", side_effect=run_job_and_edit):
                code_mid = t.main(
                    [str(source_path2), "--video", str(video_path2), "--template", str(template_path2)],
                    stage_overrides=overrides2,
                    rerun_translation=True,
                )
            self.assertEqual(code_mid, 1)
            self.assertTrue(zh_edited_midrun)
            self.assertEqual(zh_ass2.read_bytes(), zh_edited_midrun)
            self.assertEqual((root2 / "video.beautified.json").read_bytes(), beautified_before2)
            self.assertEqual((root2 / ".asr_work" / "export_state" / "ass_baseline.json").read_bytes(), baseline_before2)

    def test_runner_resumes_and_recovers_from_local_verification_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, _, _ = _make_project(root)
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _FakeRepairingAdapter()
            config = ProjectConfig(root, {"SEMANTIC_BACKEND": "harness", "HARNESS_PROVIDER": "antigravity"})

            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                outcome = run_harness_semantic_workflow(
                    source, ctx, config, mfa_enabled=True, split_enabled=True, skip_knowledge=False
                )
            self.assertEqual(len(adapter.calls), 2)
            self.assertIsNone(adapter.calls[0][0])
            self.assertEqual(adapter.calls[1][0], "conv-repair-1")
            self.assertIn("missing_ids", adapter.calls[1][1])
            self.assertEqual(len(outcome.imported.transcript.segments), 2)
            self.assertTrue(Path(ctx.glossary).is_file())

    def test_translate_main_harness_hands_off_to_windowed_mfa_and_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, video_path, template_path = _make_project(root)
            adapter = _FakeRepairingAdapter()

            def fake_finish_timing(transcript, review, media, runtime, config, ctx, video, scene_options, skip_scenes, force, guard):
                for seg in transcript.segments:
                    seg.segment_timing = {"quality": "aligned", "basis": "mfa_words", "text_planned": True}
                    step = (seg.end - seg.start) / len(seg.split_events)
                    for idx, ev in enumerate(seg.split_events):
                        ev.start = round(seg.start + idx * step, 3)
                        ev.end = round(seg.start + (idx + 1) * step, 3)
                marker = root / ".asr_work" / "text_events" / "timed.json"
                marker.parent.mkdir(parents=True, exist_ok=True)
                return transcript, marker, "timed-key-1"

            with patch.object(t, "load_env", return_value={}), \
                 patch("subtitle_translation.mfa.MfaRuntime.for_project", return_value=object()), \
                 patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter), \
                 patch.object(windowed_mfa, "finish_timing", side_effect=fake_finish_timing) as finish:
                code = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides={
                        "SEMANTIC_BACKEND": "harness",
                        "HARNESS_PROVIDER": "antigravity",
                        "MFA_ENABLED": "1",
                        "PROOFREAD": "0",
                    },
                )
            self.assertEqual(code, 0)
            finish.assert_called_once()
            self.assertTrue((root / "video.beautified.json").is_file())
            self.assertTrue((root / "video.en-zh.ass").is_file())
            self.assertTrue((root / "video.split.zh.srt").is_file())

    def test_translate_main_harness_works_with_mfa_disabled_asr_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, video_path, template_path = _make_project(root)
            adapter = _FakeRepairingAdapter()

            with patch.object(t, "load_env", return_value={}), \
                 patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                code = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides={
                        "SEMANTIC_BACKEND": "harness",
                        "HARNESS_PROVIDER": "antigravity",
                        "MFA_ENABLED": "0",
                        "PIPELINE_SKIP_SCENE_DETECTION": "1",
                        "PROOFREAD": "0",
                    },
                )
            self.assertEqual(code, 0)
            bilingual = (root / "video.en-zh.ass").read_text(encoding="utf-8")
            self.assertIn("你好世界", bilingual)
            self.assertIn("一个测试", bilingual)

    def test_pipeline_and_batch_stage_plans_and_preflight_errors(self):
        args = pipeline.build_parser().parse_args(["https://example.com/v"])
        args.mfa = True
        args.semantic_backend = "harness"
        args.harness_provider = "antigravity"
        plan = pipeline.pipeline_stage_plan(args)
        self.assertIn("harness(antigravity)", plan)
        self.assertIn("mfa", plan)

        bplan = batch_runtime.batch_stage_plan(
            False, {"SEMANTIC_BACKEND": "harness", "HARNESS_PROVIDER": "antigravity", "MFA_ENABLED": "1"}
        )
        self.assertIn("harness(antigravity)", bplan)
        self.assertIn("mfa", bplan)

        with patch.object(t, "load_env", return_value={}), patch("sys.stderr", io.StringIO()), \
             self.assertRaises(SystemExit) as bad_backend:
            t.main(["missing.json"], stage_overrides={"SEMANTIC_BACKEND": "bogus"})
        self.assertEqual(bad_backend.exception.code, 2)

    def test_runner_resumes_partial_bundle_preserving_completed_parts(self):
        class _TwoPartPartialAdapter:
            def __init__(self):
                self.calls = []

            def preflight(self, config):
                return HarnessRuntimeInfo(provider="antigravity", executable="agy", version="1.0.0", model="fake")

            def identity(self, config, runtime):
                return {"backend": "harness", "provider": "antigravity", "model": "fake"}

            def run_job(self, job_dir, prompt, config, *, resume_conversation_id=None, timeout_seconds=1800.0, admission_guard=None):
                self.calls.append((job_dir.name, prompt))
                if len(self.calls) == 1:
                    (job_dir / "out" / "glossary.md").write_text("# Glossary\n- test: 测试\n", encoding="utf-8")
                    (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
                    assert run_commit_review(job_dir)["ok"]
                    (job_dir / "out" / "subtitles_part_001.json").write_text(
                        json.dumps(
                            {
                                "items": [
                                    {
                                        "id": 1,
                                        "zh": "你好世界",
                                        "source_parts": ["Hello world."],
                                        "target_parts": ["你好世界"],
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    # Simulate timeout / quota failure before part 2 is written.
                    return HarnessRunResult(
                        exit_code=124,
                        conversation_id="conv-part-1",
                        stderr_tail="timed out",
                        timed_out=True,
                    )
                # Second run resumes inside the same job_dir and only writes missing part 2.
                (job_dir / "out" / "subtitles_part_002.json").write_text(
                    json.dumps(
                        {
                            "items": [
                                {
                                    "id": 2,
                                    "zh": "这是一个测试",
                                    "source_parts": ["This is", "a test."],
                                    "target_parts": ["这是", "一个测试"],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                return HarnessRunResult(exit_code=0, conversation_id="conv-part-2")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, _, _ = _make_project(root)
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _TwoPartPartialAdapter()
            config = ProjectConfig(
                root,
                {
                    "SEMANTIC_BACKEND": "harness",
                    "HARNESS_PROVIDER": "antigravity",
                    "HARNESS_SENTENCE_PART_SIZE": "1",
                },
            )
            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                with self.assertRaises(TimeoutError):
                    run_harness_semantic_workflow(
                        source,
                        ctx,
                        config,
                        mfa_enabled=True,
                        split_enabled=True,
                        skip_knowledge=False,
                        reuse_verified_bundle=True,
                    )
                outcome = run_harness_semantic_workflow(
                    source,
                    ctx,
                    config,
                    mfa_enabled=True,
                    split_enabled=True,
                    skip_knowledge=False,
                    reuse_verified_bundle=True,
                )

            self.assertEqual(len(adapter.calls), 2)
            # Resumed in the exact same job directory without re-doing Phase 1 or part 1.
            self.assertEqual(adapter.calls[0][0], adapter.calls[1][0])
            self.assertIn("RESUME", adapter.calls[1][1])
            self.assertIn("out/subtitles_part_001.json", adapter.calls[1][1])
            self.assertIn("out/subtitles_part_002.json", adapter.calls[1][1])
            self.assertEqual(outcome.job_dir.name, adapter.calls[0][0])
            self.assertEqual(len(outcome.imported.transcript.segments), 2)

    def test_translate_main_export_only_reexports_from_beautified_json_without_invoking_harness(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, video_path, template_path = _make_project(root)
            adapter = _FakeTimeoutAdapter(complete_bundle=True)
            overrides = {
                "SEMANTIC_BACKEND": "harness",
                "HARNESS_PROVIDER": "antigravity",
                "MFA_ENABLED": "0",
                "PIPELINE_SKIP_SCENE_DETECTION": "1",
                "PROOFREAD": "0",
            }
            with patch.object(t, "load_env", return_value={}), \
                 patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                code1 = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path)],
                    stage_overrides=overrides,
                    rerun_translation=False,
                )
                self.assertEqual(code1, 0)
                self.assertEqual(len(adapter.calls), 1)

                # Manually edit display_en inside .beautified.json, then run --export-only.
                beaut_path = root / "video.beautified.json"
                beaut = json.loads(beaut_path.read_text(encoding="utf-8"))
                beaut["segments"][0]["split_events"][0]["display_en"] = "Hello, world!"
                beaut_path.write_text(json.dumps(beaut, ensure_ascii=False, indent=2), encoding="utf-8")

                code2 = t.main(
                    [str(source_path), "--video", str(video_path), "--template", str(template_path), "--export-only"],
                    stage_overrides=overrides,
                    rerun_translation=True,
                )
                self.assertEqual(code2, 0)
                # Harness must NOT be invoked again.
                self.assertEqual(len(adapter.calls), 1)
                bilingual = (root / "video.en-zh.ass").read_text(encoding="utf-8")
                self.assertIn("Hello, world!", bilingual)

        with patch.object(t, "load_env", return_value={}), patch("sys.stderr", io.StringIO()), \
             self.assertRaises(SystemExit) as bad_timeout:
            t.main(["missing.json"], stage_overrides={"SEMANTIC_BACKEND": "harness", "HARNESS_TIMEOUT": "0"})
        self.assertEqual(bad_timeout.exception.code, 2)

    def test_env_example_contains_all_harness_configuration_keys(self):
        example = (Path(__file__).resolve().parents[1] / "core" / "subtitle_translation" / "examples" / ".env.example").read_text(
            encoding="utf-8"
        )
        for key in (
            "SEMANTIC_BACKEND=api",
            "HARNESS_PROVIDER=antigravity",
            "HARNESS_MODEL=",
            "HARNESS_EFFORT=",
            "HARNESS_TIMEOUT=1800",
            "HARNESS_STALL_TIMEOUT=360",
            "HARNESS_SENTENCE_PART_SIZE=40",
            "HARNESS_MAX_CONCURRENCY=1",
            "AGY_PATH_WIN=",
            "AGY_PATH_LINUX=",
        ):
            self.assertIn(key, example)

    def test_runner_resumes_phase1_session_and_recovers_from_stall(self):
        from subtitle_translation.harness.adapter import save_harness_session_state

        class _Phase1AndStallAdapter:
            def __init__(self):
                self.calls = []

            def preflight(self, config):
                return HarnessRuntimeInfo(provider="antigravity", executable="agy", version="1.0.0", model="fake")

            def identity(self, config, runtime):
                return {"backend": "harness", "provider": "antigravity", "model": "fake"}

            def run_job(self, job_dir, prompt, config, *, resume_conversation_id=None, timeout_seconds=1800.0, admission_guard=None):
                self.calls.append((job_dir.name, resume_conversation_id, prompt))
                if len(self.calls) == 1:
                    # Simulate Phase 1 network drop after saving session_state.json, before commit-review.
                    save_harness_session_state(job_dir, provider="antigravity", conversation_id="conv-p1-saved")
                    return HarnessRunResult(exit_code=124, conversation_id="conv-p1-saved", timed_out=True)
                if len(self.calls) == 2:
                    # Second run resumes saved Phase 1 conversation_id, then stalls mid-way!
                    return HarnessRunResult(exit_code=125, conversation_id="conv-p1-saved", stalled=True)
                # Automatic in-run stall recovery resumes the same conversation and finishes cleanly.
                (job_dir / "out" / "glossary.md").write_text("# Glossary\n- test: 测试\n", encoding="utf-8")
                (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
                assert run_commit_review(job_dir)["ok"]
                (job_dir / "out" / "subtitles_part_001.json").write_text(
                    json.dumps(
                        {
                            "items": [
                                {"id": 1, "zh": "你好世界", "source_parts": ["Hello world."], "target_parts": ["你好世界"]},
                                {"id": 2, "zh": "这是一个测试", "source_parts": ["This is", "a test."], "target_parts": ["这是", "一个测试"]},
                            ]
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                return HarnessRunResult(exit_code=0, conversation_id="conv-p1-saved")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, _, _ = _make_project(root)
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _Phase1AndStallAdapter()
            config = ProjectConfig(
                root,
                {
                    "SEMANTIC_BACKEND": "harness",
                    "HARNESS_PROVIDER": "antigravity",
                },
            )
            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                with self.assertRaises(TimeoutError):
                    run_harness_semantic_workflow(
                        source,
                        ctx,
                        config,
                        mfa_enabled=True,
                        split_enabled=True,
                        skip_knowledge=False,
                        reuse_verified_bundle=True,
                    )
                outcome = run_harness_semantic_workflow(
                    source,
                    ctx,
                    config,
                    mfa_enabled=True,
                    split_enabled=True,
                    skip_knowledge=False,
                    reuse_verified_bundle=True,
                )

            # Call 1: initial run; Call 2: cross-run Phase 1 --resume (stalled); Call 3: automatic watchdog recovery
            self.assertEqual(len(adapter.calls), 3)
            self.assertEqual(adapter.calls[0][0], adapter.calls[1][0])
            self.assertEqual(adapter.calls[1][0], adapter.calls[2][0])
            self.assertIsNone(adapter.calls[0][1])
            self.assertEqual(adapter.calls[1][1], "conv-p1-saved")
            self.assertEqual(adapter.calls[2][1], "conv-p1-saved")
            self.assertIn("RESUME", adapter.calls[1][2])
            self.assertEqual(len(outcome.imported.transcript.segments), 2)

    def test_staged_sessions_splits_phase1_and_rolls_fresh_phase2_batches_with_tail_context(self):
        class _StagedMockAdapter:
            def __init__(self):
                self.calls = []

            def preflight(self, config):
                return HarnessRuntimeInfo(provider="antigravity", executable="agy", version="1.6.4", model="gemini-4-carbon-high")

            def identity(self, config, runtime):
                return {"backend": "harness", "provider": "antigravity", "model": "gemini-4-carbon-high"}

            def run_job(self, job_dir, prompt, config, *, resume_conversation_id=None, timeout_seconds=1800.0, admission_guard=None):
                self.calls.append((resume_conversation_id, prompt))
                idx = len(self.calls)
                if idx == 1:
                    # Stage 1: ONLY Phase 1 (glossary + source_review + commit-review)
                    (job_dir / "out" / "glossary.md").write_text("# Glossary\n- Demo: 示例\n", encoding="utf-8")
                    (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
                    assert run_commit_review(job_dir)["ok"]
                    return HarnessRunResult(exit_code=0, conversation_id="conv-stage1")
                if idx == 2:
                    # Stage 2 Batch 1: parts 1-2 in compact JSON
                    (job_dir / "out" / "subtitles_part_001.json").write_text(
                        json.dumps({"items": [{"id": 1, "zh": "第一句译文"}]}, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    (job_dir / "out" / "subtitles_part_002.json").write_text(
                        json.dumps({"items": [{"id": 2, "zh": "第二句译文"}]}, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    return HarnessRunResult(exit_code=0, conversation_id="conv-stage2-b1")
                # Stage 2 Batch 2 (final): part 3 + metadata
                (job_dir / "out" / "subtitles_part_003.json").write_text(
                    json.dumps({"items": [{"id": 3, "zh": "第三句译文"}]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                return HarnessRunResult(exit_code=0, conversation_id="conv-stage2-b2")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path = root / "video.json"
            source_path.write_text(
                json.dumps(
                    {
                        "language": "en",
                        "segments": [
                            {"start": 0.0, "end": 1.0, "text": "First line.", "words": [{"word": "First", "start": 0.0, "end": 0.5}, {"word": "line.", "start": 0.5, "end": 1.0}]},
                            {"start": 1.1, "end": 2.0, "text": "Second line.", "words": [{"word": "Second", "start": 1.1, "end": 1.5}, {"word": "line.", "start": 1.5, "end": 2.0}]},
                            {"start": 2.1, "end": 3.0, "text": "Third line.", "words": [{"word": "Third", "start": 2.1, "end": 2.5}, {"word": "line.", "start": 2.5, "end": 3.0}]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _StagedMockAdapter()
            config = ProjectConfig(
                root,
                {
                    "SEMANTIC_BACKEND": "harness",
                    "HARNESS_PROVIDER": "antigravity",
                    "HARNESS_SENTENCE_PART_SIZE": "1",
                    "HARNESS_STAGED_SESSIONS": "1",
                    "HARNESS_SESSION_BATCH_PARTS": "2",
                    "PROOFREAD": "0",
                },
            )
            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                outcome = run_harness_semantic_workflow(
                    source,
                    ctx,
                    config,
                    mfa_enabled=True,
                    split_enabled=True,
                    skip_knowledge=False,
                    reuse_verified_bundle=False,
                )

            # Exactly 3 fresh sessions: Stage 1 + Stage 2 Batch 1 (parts 1-2) + Stage 2 Batch 2 (part 3)
            self.assertEqual(len(adapter.calls), 3)
            self.assertIsNone(adapter.calls[0][0])
            self.assertIsNone(adapter.calls[1][0])
            self.assertIsNone(adapter.calls[2][0])
            self.assertIn("ONLY Phase 1", adapter.calls[0][1])
            self.assertIn("do NOT read `TASK.md`", adapter.calls[0][1])
            self.assertIn("corner brackets 「」", adapter.calls[0][1])
            self.assertIn("commit-review", adapter.calls[0][1])
            self.assertIn("--parts 1-2", adapter.calls[1][1])
            self.assertIn("Do NOT read `TASK.md`", adapter.calls[1][1])
            self.assertIn("Chinese subtitle redlines", adapter.calls[1][1])
            self.assertIn("input/raw_asr.json", adapter.calls[1][1])
            self.assertIn("EN: Second line. -> 第二句译文", adapter.calls[2][1])  # Bilingual continuity tail!
            self.assertEqual([s.translation for s in outcome.imported.transcript.segments], ["第一句译文", "第二句译文", "第三句译文"])

    def test_balanced_stage2_batch_planning_and_auto_threshold(self):
        from subtitle_translation.harness.runner import (
            DEFAULT_SESSION_BATCH_PARTS,
            MIN_STAGED_SESSION_UNITS,
            _plan_stage2_batches,
            _should_use_staged_sessions,
        )

        self.assertEqual(DEFAULT_SESSION_BATCH_PARTS, 3)
        self.assertEqual(MIN_STAGED_SESSION_UNITS, 120)

        cfg = ProjectConfig(Path("."), {"HARNESS_STAGED_SESSIONS": "auto"})
        self.assertFalse(_should_use_staged_sessions(cfg, 80))
        self.assertTrue(_should_use_staged_sessions(cfg, 120))

        parts_17 = [(i, f"out/subtitles_part_{i:03d}.json", f"work/sentences_part_{i:03d}.json") for i in range(1, 18)]
        self.assertEqual([len(b) for b in _plan_stage2_batches(parts_17, 10)], [9, 8])
        self.assertEqual([len(b) for b in _plan_stage2_batches(parts_17, 5)], [5, 4, 4, 4])
        self.assertEqual([len(b) for b in _plan_stage2_batches(parts_17[:7], 3)], [3, 2, 2])
        self.assertEqual([len(b) for b in _plan_stage2_batches(parts_17[:10], 10)], [10])
        self.assertEqual([len(b) for b in _plan_stage2_batches(parts_17[:3], 2)], [2, 1])
        self.assertEqual(_plan_stage2_batches([], 10), [[]])

    def test_runner_defaults_to_proofread_enabled_with_continuity_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, _, _ = _make_project(root)
            source = t.load_transcript(str(source_path))
            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            adapter = _FakeTimeoutAdapter(complete_bundle=True)
            # PROOFREAD omitted -> defaults to enabled (Phase 2.5 active + proofread_prompt.md present)
            config = ProjectConfig(
                root,
                {
                    "SEMANTIC_BACKEND": "harness",
                    "HARNESS_PROVIDER": "antigravity",
                    "HARNESS_STAGED_SESSIONS": "1",
                },
            )
            with patch("subtitle_translation.harness.runner.resolve_harness_adapter", return_value=adapter):
                outcome = run_harness_semantic_workflow(
                    source,
                    ctx,
                    config,
                    mfa_enabled=True,
                    split_enabled=True,
                    skip_knowledge=False,
                )
            self.assertTrue((outcome.job_dir / "input" / "prompts" / "proofread_prompt.md").is_file())
            self.assertIn("proofread_prompt.md", (outcome.job_dir / "TASK.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import asyncio
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batch_runtime
import translate_srt as t
from subtitle_translation import pipeline
from subtitle_translation.batch.scheduler import BatchTask
from subtitle_translation.config import (
    ProjectConfig,
    resolve_effective_mfa,
    resolve_mfa_enabled,
    resolve_mfa_mode,
)
from subtitle_translation.gui import env_inspector, env_schema, job_planner


class MfaAutoModeConfigTests(unittest.TestCase):
    def test_resolve_mfa_mode_values_and_cli_precedence(self):
        self.assertEqual(resolve_mfa_mode(None, {}), "off")
        self.assertEqual(resolve_mfa_mode(None, {"MFA_ENABLED": "auto"}), "auto")
        self.assertEqual(resolve_mfa_mode(None, {"MFA_ENABLED": " AUTO "}), "auto")
        self.assertTrue(resolve_mfa_enabled(None, {"MFA_ENABLED": "auto"}))
        self.assertEqual(resolve_mfa_mode(False, {"MFA_ENABLED": "auto"}), "off")
        self.assertEqual(resolve_mfa_mode(True, {"MFA_ENABLED": "auto"}), "on")
        for value in ("1", "true", "YES", "on"):
            self.assertEqual(resolve_mfa_mode(None, {"MFA_ENABLED": value}), "on")
        for value in ("0", "false", "no", "off", ""):
            self.assertEqual(resolve_mfa_mode(None, {"MFA_ENABLED": value}), "off")
        with self.assertRaises(ValueError):
            resolve_mfa_mode(None, {"MFA_ENABLED": "sometimes"})

    def test_resolve_effective_mfa_checks_language_runtime_and_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "video.mkv"
            media.write_bytes(b"video")
            missing = root / "missing.mkv"

            with patch("subtitle_translation.mfa.MfaRuntime.for_project", return_value=object()):
                ok, reason = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="en",
                    media_path=media,
                    fast=True,
                )
                self.assertTrue(ok)
                self.assertEqual(reason, "")

                ok_us, reason_us = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="en-US",
                    media_path=media,
                    fast=True,
                )
                self.assertTrue(ok_us)
                self.assertEqual(reason_us, "")

                ok_name, reason_name = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="English",
                    media_path=media,
                    fast=True,
                )
                self.assertTrue(ok_name)
                self.assertEqual(reason_name, "")

                ok_ja, reason_ja = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="ja",
                    media_path=media,
                    fast=True,
                )
                self.assertFalse(ok_ja)
                self.assertIn("ja", reason_ja)

                ok_missing, reason_missing = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="en",
                    media_path=missing,
                    fast=True,
                )
                self.assertFalse(ok_missing)
                self.assertTrue(reason_missing)

                ok_unknown_lang, reason_unknown = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="",
                    media_path=media,
                    fast=True,
                )
                self.assertTrue(ok_unknown_lang)
                self.assertEqual(reason_unknown, "")

                ok_source_sentinel, reason_sentinel = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="source",
                    media_path=media,
                    fast=True,
                )
                self.assertFalse(ok_source_sentinel)
                self.assertTrue(reason_sentinel)

            with patch(
                "subtitle_translation.mfa.MfaRuntime.for_project",
                side_effect=ValueError("MFA runtime missing"),
            ):
                ok_rt, reason_rt = resolve_effective_mfa(
                    "auto",
                    project_dir=root,
                    env={},
                    source_lang_code="en",
                    media_path=media,
                    fast=True,
                )
                self.assertFalse(ok_rt)
                self.assertIn("MFA runtime missing", reason_rt)


class MfaAutoModePipelineAndTranslateTests(unittest.TestCase):
    def test_pipeline_auto_falls_back_when_runtime_missing_while_on_fails_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "video.mkv"
            video.write_bytes(b"video")
            json_path = root / "video.json"
            json_path.write_text(
                '{"language":"en","segments":[{"id":1,"start":0,"end":1,"text":"Hello."}]}',
                encoding="utf-8",
            )

            auto_args = pipeline.build_parser().parse_args(
                ["--video", str(video), "--json", str(json_path), "--project-dir", str(root)]
            )
            seen_overrides: list[dict[str, str]] = []

            def fake_translate(argv, *, stage_overrides=None, **kwargs):
                seen_overrides.append(dict(stage_overrides or {}))
                return 0

            with (
                patch.object(
                    ProjectConfig,
                    "load",
                    return_value=ProjectConfig(
                        root,
                        {
                            "MFA_ENABLED": "auto",
                            "PIPELINE_SKIP_DOWNLOAD": "1",
                            "PIPELINE_SKIP_WHISPER": "1",
                            "PIPELINE_SKIP_BURN": "1",
                        },
                    ),
                ),
                patch(
                    "subtitle_translation.mfa.MfaRuntime.for_project",
                    side_effect=ValueError("not installed"),
                ),
                patch.object(
                    pipeline,
                    "prepare_video",
                    return_value=pipeline.StageResult.ok(edit_video=str(video)),
                ),
                patch.object(pipeline.translate_srt, "main", side_effect=fake_translate),
            ):
                self.assertEqual(pipeline.run_pipeline(auto_args), 0)
            self.assertEqual(len(seen_overrides), 1)
            self.assertEqual(seen_overrides[0]["MFA_ENABLED"], "0")

            on_args = pipeline.build_parser().parse_args(
                ["--video", str(video), "--json", str(json_path), "--project-dir", str(root)]
            )
            with (
                patch.object(
                    ProjectConfig,
                    "load",
                    return_value=ProjectConfig(
                        root,
                        {
                            "MFA_ENABLED": "1",
                            "PIPELINE_SKIP_DOWNLOAD": "1",
                            "PIPELINE_SKIP_WHISPER": "1",
                            "PIPELINE_SKIP_BURN": "1",
                        },
                    ),
                ),
                patch(
                    "subtitle_translation.mfa.MfaRuntime.for_project",
                    side_effect=ValueError("not installed"),
                ),
                patch.object(pipeline, "download_video") as download,
            ):
                self.assertEqual(pipeline.run_pipeline(on_args), 2)
            download.assert_not_called()

    def test_pipeline_auto_preserves_auto_for_translate_when_preflight_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "video.mkv"
            video.write_bytes(b"video")
            json_path = root / "video.json"
            json_path.write_text(
                '{"language":"ja","segments":[{"id":1,"start":0,"end":1,"text":"こんにちは。"}]}',
                encoding="utf-8",
            )

            args = pipeline.build_parser().parse_args(
                ["--video", str(video), "--json", str(json_path), "--project-dir", str(root)]
            )
            seen_overrides: list[dict[str, str]] = []

            def fake_translate(argv, *, stage_overrides=None, **kwargs):
                seen_overrides.append(dict(stage_overrides or {}))
                return 0

            with (
                patch.object(
                    ProjectConfig,
                    "load",
                    return_value=ProjectConfig(
                        root,
                        {
                            "MFA_ENABLED": "auto",
                            "PIPELINE_SKIP_DOWNLOAD": "1",
                            "PIPELINE_SKIP_WHISPER": "1",
                            "PIPELINE_SKIP_BURN": "1",
                        },
                    ),
                ),
                patch("subtitle_translation.mfa.MfaRuntime.for_project", return_value=object()),
                patch.object(
                    pipeline,
                    "prepare_video",
                    return_value=pipeline.StageResult.ok(edit_video=str(video)),
                ),
                patch.object(pipeline.translate_srt, "main", side_effect=fake_translate),
            ):
                self.assertEqual(pipeline.run_pipeline(args), 0)
            self.assertEqual(len(seen_overrides), 1)
            self.assertEqual(seen_overrides[0]["MFA_ENABLED"], "auto")

    def test_translate_cli_auto_falls_back_on_japanese_while_on_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "video.mkv"
            media.write_bytes(b"video")
            path = root / "video.json"
            t.save_transcript(
                t.Transcript(str(path), "ja", [t.TranscriptSegment(1, 0, 1, "こんにちは。")]),
                str(path),
            )

            seen_auto: list[str] = []

            def fake_beautified(*args, **kwargs):
                seen_auto.append("asr")
                raise ValueError("stop-at-asr-fixture")

            with (
                patch.object(t, "load_env", return_value={"TRANSLATE_PROVIDER": "fake"}),
                patch("subtitle_translation.mfa.MfaRuntime.for_project", return_value=object()),
                patch.object(t, "prepare_mfa_review") as mfa_prep,
                patch.object(t, "load_or_create_beautified", side_effect=fake_beautified),
                patch("sys.stderr", io.StringIO()),
            ):
                with self.assertRaisesRegex(ValueError, "stop-at-asr-fixture"):
                    t.main([str(path), "--video", str(media)], stage_overrides={"MFA_ENABLED": "auto"})
            self.assertEqual(seen_auto, ["asr"])
            mfa_prep.assert_not_called()

            with (
                patch.object(t, "load_env", return_value={"TRANSLATE_PROVIDER": "fake"}),
                patch("subtitle_translation.mfa.MfaRuntime.for_project", return_value=object()),
                patch("sys.stderr", io.StringIO()),
            ):
                result = t.main([str(path), "--video", str(media)], stage_overrides={"MFA_ENABLED": "1"})
            self.assertEqual(result, 1)

    def test_translate_cli_harness_auto_falls_back_on_japanese(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "video.mkv"
            media.write_bytes(b"video")
            template = root / "template.ass"
            template.write_text("[Script Info]\n", encoding="utf-8")
            path = root / "video.json"
            t.save_transcript(
                t.Transcript(str(path), "ja", [t.TranscriptSegment(1, 0, 1, "こんにちは。")]),
                str(path),
            )
            seen_mfa: list[bool] = []

            def fake_harness(*args, **kwargs):
                seen_mfa.append(bool(kwargs.get("mfa_enabled")))
                raise ValueError("stop-at-harness")

            with (
                patch.object(t, "load_env", return_value={"SEMANTIC_BACKEND": "harness", "PROOFREAD": "0"}),
                patch("subtitle_translation.mfa.MfaRuntime.for_project", return_value=object()),
                patch(
                    "subtitle_translation.harness.run_harness_semantic_workflow",
                    side_effect=fake_harness,
                ),
                patch("sys.stderr", io.StringIO()),
            ):
                res = t.main(
                    [str(path), "--video", str(media), "--template", str(template)],
                    stage_overrides={"MFA_ENABLED": "auto", "PIPELINE_SKIP_SCENE_DETECTION": "1"},
                )
            self.assertEqual(res, 1)
            self.assertEqual(seen_mfa, [False])


class MfaAutoModeBatchAndGuiTests(unittest.TestCase):
    def test_batch_auto_runs_mfa_for_en_and_asr_for_ja_in_same_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            en_dir = root / "en"
            ja_dir = root / "ja"
            en_dir.mkdir()
            ja_dir.mkdir()
            for folder in (en_dir, ja_dir):
                (folder / "video.mkv").write_bytes(b"edit")
                (folder / "video.json").write_text('{"segments":[]}', encoding="utf-8")

            en_task = BatchTask(
                index=1,
                url="https://example.com/en",
                edit_video_path=en_dir / "video.mkv",
                json_path=en_dir / "video.json",
                beautified_candidate_path=en_dir / ".video.beautified.candidate.json",
                detected_language="en",
            )
            ja_task = BatchTask(
                index=2,
                url="https://example.com/ja",
                edit_video_path=ja_dir / "video.mkv",
                json_path=ja_dir / "video.json",
                beautified_candidate_path=ja_dir / ".video.beautified.candidate.json",
                detected_language="ja",
            )

            recorded: list[tuple[str, list[str], str]] = []

            def fake_main(arguments, **kwargs):
                overrides = kwargs.get("stage_overrides") or {}
                mfa_val = str(overrides.get("MFA_ENABLED", ""))
                json_arg = Path(arguments[0])
                recorded.append((json_arg.parent.name, list(arguments), mfa_val))
                cand = Path(arguments[arguments.index("--beautified-json") + 1])
                cand.write_text("{}", encoding="utf-8")
                if "--only-scenes" not in arguments and "--only-glossary" not in arguments:
                    lang = json_arg.parent.name
                    (json_arg.parent / f"video.{lang}-zh.ass").write_text("ass", encoding="utf-8")
                return 0

            with (
                patch.dict("os.environ", {}, clear=False),
                patch("subtitle_translation.mfa.MfaRuntime.for_project", return_value=object()),
                patch.object(batch_runtime.translate_srt, "main", side_effect=fake_main),
            ):
                runner = batch_runtime.create_platform_postprocess_runner(
                    root,
                    {"MFA_ENABLED": "auto", "TARGET_LANG": "zh"},
                )
                asyncio.run(runner(en_task))
                asyncio.run(runner(ja_task))

            en_calls = [item for item in recorded if item[0] == "en"]
            ja_calls = [item for item in recorded if item[0] == "ja"]
            self.assertEqual(len(en_calls), 1)
            self.assertEqual(en_calls[0][2], "auto")
            self.assertGreaterEqual(len(ja_calls), 2)
            self.assertTrue(all(item[2] == "0" for item in ja_calls))

    def test_batch_auto_falls_back_when_fast_probe_passes_but_full_probe_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            en_dir = root / "en"
            en_dir.mkdir()
            (en_dir / "video.mkv").write_bytes(b"edit")
            (en_dir / "video.json").write_text('{"segments":[]}', encoding="utf-8")

            en_task = BatchTask(
                index=1,
                url="https://example.com/en",
                edit_video_path=en_dir / "video.mkv",
                json_path=en_dir / "video.json",
                beautified_candidate_path=en_dir / ".video.beautified.candidate.json",
                detected_language="en",
            )

            seen_fast_flags: list[bool] = []
            recorded_mfa_values: list[str] = []

            def fake_for_project(_dir, _env=None, *, fast: bool = False):
                seen_fast_flags.append(fast)
                if fast:
                    return object()
                raise ValueError("full identity check failed")

            def fake_main(arguments, **kwargs):
                overrides = kwargs.get("stage_overrides") or {}
                recorded_mfa_values.append(str(overrides.get("MFA_ENABLED", "")))
                cand = Path(arguments[arguments.index("--beautified-json") + 1])
                cand.write_text("{}", encoding="utf-8")
                if "--only-scenes" not in arguments and "--only-glossary" not in arguments:
                    (en_dir / "video.en-zh.ass").write_text("ass", encoding="utf-8")
                return 0

            with (
                patch.dict("os.environ", {}, clear=False),
                patch("subtitle_translation.mfa.MfaRuntime.for_project", side_effect=fake_for_project),
                patch.object(batch_runtime.translate_srt, "main", side_effect=fake_main),
            ):
                runner = batch_runtime.create_platform_postprocess_runner(
                    root,
                    {"MFA_ENABLED": "auto", "TARGET_LANG": "zh"},
                )
                asyncio.run(runner(en_task))

            self.assertEqual(seen_fast_flags, [False])
            self.assertGreaterEqual(len(recorded_mfa_values), 2)
            self.assertTrue(all(val == "0" for val in recorded_mfa_values))

    def test_batch_main_auto_does_not_fail_preflight_when_runtime_missing(self):
        import os

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "batch-result.txt"
            old_cwd = os.getcwd()
            os.chdir(root)
            try:
                with (
                    patch.dict("os.environ", {"SUBTITLE_TRANSLATION_PROJECT_DIR": str(root)}, clear=False),
                    patch.object(
                        batch_runtime,
                        "load_project_environment",
                        return_value={"MFA_ENABLED": "auto", "PIPELINE_SKIP_BURN": "1"},
                    ),
                    patch(
                        "subtitle_translation.mfa.MfaRuntime.for_project",
                        side_effect=ValueError("missing runtime"),
                    ),
                    patch.object(
                        batch_runtime,
                        "run_acquisition",
                        return_value=batch_runtime.BatchRunResult([], {}),
                    ) as run_acq,
                    patch.object(batch_runtime, "emit_task_bell"),
                ):
                    code = batch_runtime.main(["https://example.com/en", "--report", str(report)])
            finally:
                os.chdir(old_cwd)
            self.assertEqual(code, 0)
            run_acq.assert_called_once()
            self.assertEqual(run_acq.call_args.args[0].mfa_mode, "auto")

    def test_gui_env_schema_job_planner_and_inspector_support_auto(self):
        self.assertNotIn("MFA_ENABLED", env_schema.BOOLEAN_KEYS)
        self.assertEqual(env_schema.SELECT_OPTIONS["MFA_ENABLED"], ["auto", "1", "0"])
        self.assertEqual(env_schema.validate_env_updates({"MFA_ENABLED": "auto"}), [])
        self.assertEqual(env_schema.validate_env_updates({"MFA_ENABLED": "true"}), [])
        self.assertEqual(env_schema.validate_env_updates({"MFA_ENABLED": "0"}), [])
        self.assertTrue(env_schema.validate_env_updates({"MFA_ENABLED": "invalid"}))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("MFA_ENABLED=auto\nPIPELINE_SKIP_BURN=1\n", encoding="utf-8")

            preview = job_planner.preview_stage_plan(root, root, "pipeline", {"url": "https://a"}, {})
            self.assertEqual(preview["errors"], [])
            self.assertEqual(preview["mfa_mode"], "auto")
            self.assertTrue(preview["mfa_enabled"])

            with (
                patch.object(ProjectConfig, "resolve_tool", return_value=None),
                patch.object(env_inspector.shutil, "which", return_value=None),
                patch.object(
                    env_inspector,
                    "capture_command",
                    side_effect=AssertionError("unexpected subprocess call in unit test"),
                ),
                patch(
                    "subtitle_translation.parakeet_asr.probe_parakeet_runtime",
                    return_value={"ok": False, "engine": "parakeet", "detail": "mocked"},
                ),
                patch("subtitle_translation.harness.antigravity.resolve_agy_executable", return_value=None),
                patch("subtitle_translation.harness.codex.resolve_codex_executable", return_value=None),
                patch("subtitle_translation.harness.deepseek.resolve_dsh_executable", return_value=None),
                patch(
                    "subtitle_translation.mfa.MfaRuntime.for_project",
                    side_effect=ValueError("missing runtime"),
                ),
            ):
                health = env_inspector.inspect_environment(root, root)
            self.assertEqual(health["mfa"]["mode"], "auto")
            self.assertEqual(health["flags"]["mfa_mode"], "auto")
            self.assertTrue(health["mfa"]["optional"])
            self.assertFalse(health["mfa"]["ready"])
            self.assertIn("auto", str(health["mfa"]["detail"] or ""))


if __name__ == "__main__":
    unittest.main()

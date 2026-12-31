import asyncio
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import translate_srt as t
from fakes import FakeLLM
from subtitle_translation import cli, pipeline, subtitle_export, windowed_mfa
from subtitle_translation.artifacts import text_sha256
from subtitle_translation.ass_baseline import inspect_ass_overwrite_status, record_exported_ass_files
from subtitle_translation.batch import runtime as batch_runtime
from subtitle_translation.batch.scheduler import AcquisitionRunners, BatchTask, ResourceLimits, TaskState
from subtitle_translation.source_review import compose_adopted_text
from subtitle_translation.stages import StageResult


class TranslateRerunTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.source = self.root / "video.json"
        self.template = self.root / "template.ass"
        self.template.write_text("[Script Info]\nTitle: Test\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n", encoding="utf-8")
        segment = t.TranscriptSegment(1, 0, 4, "Hello, nice day!", words=[
            t.TranscriptWord("Hello,", 0, .8), t.TranscriptWord("nice", 1, 2), t.TranscriptWord("day!", 2.5, 4)])
        t.save_transcript(t.Transcript(str(self.source), "en", [segment]), str(self.source))
        self.counts = {"translate": 0, "split": 0, "proofread": 0}
        self.env = {"TRANSLATE_PROVIDER": "fake", "MFA_ENABLED": "0", "PROOFREAD": "1",
                    "PIPELINE_SKIP_SCENE_DETECTION": "1", "PIPELINE_SKIP_KNOWLEDGE": "1", "FORCE_REBUILD": "0"}

    def ask(self, session, content, validator=None, **kwargs):
        items = json.loads(content)["items"]
        proofread = "TARGET-ONLY PROOFREADING" in session.system_prompt
        split = "SUBTITLE SPLIT" in session.system_prompt
        stage = "proofread" if proofread else "split" if split else "translate"
        self.counts[stage] += 1
        label = f"{stage} {self.counts[stage]}"
        rows = []
        for item in items:
            if proofread:
                rows.append({"id": item["id"], "zh": label, "split_events": [
                    {"id": event["id"], "zh": label + " part"} for event in item["split_events"]]})
            elif split:
                rows.append({"id": item["id"], "source_parts": ["Hello,", "nice day!"],
                             "target_parts": [label + " first", label + " second"]})
            else:
                rows.append({"id": item["id"], "zh": label})
        answer = json.dumps({"items": rows})
        return answer, validator(answer)

    def patches(self):
        return (patch.object(t, "load_env", return_value=self.env),
                patch.object(t, "translate_llm_from_env", return_value=FakeLLM()),
                patch.object(t, "proofread_llm_from_env", return_value=FakeLLM()),
                patch.object(t, "load_prompt", return_value="style"),
                patch.object(t.ChatSession, "ask_validated", autospec=True, side_effect=self.ask))

    def test_explicit_translate_twice_retranslates_and_reproofreads_without_reading_old_output(self):
        original = self.source.read_bytes()
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), \
             patch("sys.stdout", io.StringIO()), patch.object(t, "load_transcript", wraps=t.load_transcript) as load:
            for _ in range(2):
                self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)
        self.assertEqual(self.counts, {"translate": 2, "split": 2, "proofread": 2})
        self.assertTrue(all(Path(call.args[0]).resolve() == self.source for call in load.call_args_list))
        saved = t.load_transcript(str(self.root / "video.beautified.json"))
        self.assertEqual(saved.segments[0].translation, "proofread 2")
        self.assertTrue(all(event.zh == "proofread 2 part" for event in saved.segments[0].split_events))
        self.assertEqual(self.source.read_bytes(), original)
        self.assertTrue((self.root / "video.en.ass").is_file())
        self.assertFalse((self.root / "video.en.proofread.ass").exists())
        self.assertEqual(saved.raw["subtitle_languages"], {"source": "en", "target": "zh"})

    def test_mfa_explicit_rerun_bypasses_text_and_timed_results_without_forcing_source_review(self):
        self.env["MFA_ENABLED"] = "1"
        items = [{"id": 1, "text": "Hello, nice day!", "decision": "keep", "source_refs": ["whisperx:1"], "input_range": [0, 4]}]
        text, ranges = compose_adopted_text(items, "en")
        review = {"language": "en", "text": text, "items": items, "source_map": ranges,
                  "text_sha256": text_sha256(text), "generation": "fixture"}
        def timed(transcript, *args):
            self.assertTrue(args[8])
            result = copy.deepcopy(transcript)
            for segment in result.segments:
                segment.segment_timing["quality"] = "aligned"
                for i, event in enumerate(segment.split_events):
                    event.start, event.end = i * 2, (i + 1) * 2
            return result, None, None
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()), \
             patch.object(t, "prepare_mfa_review", return_value=(review, self.root / "video.wav", None)) as prepare, \
             patch.object(windowed_mfa, "load_text_checkpoint", wraps=windowed_mfa.load_text_checkpoint) as checkpoint, \
             patch.object(windowed_mfa, "finish_timing", side_effect=timed):
            for _ in range(2):
                self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)
        self.assertEqual(self.counts, {"translate": 2, "split": 2, "proofread": 2})
        self.assertTrue(all(call.args[3] for call in checkpoint.call_args_list))
        self.assertTrue(all(not call.args[4].force for call in prepare.call_args_list))

    def test_only_modes_do_not_force_a_full_translation(self):
        for flag in ("--only-scenes", "--only-glossary", "--only-output-path"):
            with self.subTest(flag=flag), patch.object(t, "load_env", return_value=self.env), \
                 patch.object(t, "_run_translate_command", return_value=0) as run, patch("sys.stderr", io.StringIO()):
                self.assertEqual(cli.main(["translate", str(self.source), flag]), 0)
            self.assertFalse(run.call_args.args[0].rerun_translation)

    def test_internal_translate_entry_keeps_existing_cache_policy(self):
        with patch.object(t, "load_env", return_value=self.env), patch.object(t, "_run_translate_command", return_value=0) as run, \
             patch("sys.stderr", io.StringIO()):
            self.assertEqual(t.main([str(self.source)]), 0)
        self.assertFalse(run.call_args.args[0].rerun_translation)

    def test_disabled_proofreading_also_uses_neutral_source_ass_name(self):
        self.env["PROOFREAD"] = "0"
        legacy = self.root / "video.en.proofread.ass"
        legacy.write_text("untouched old output", encoding="utf-8")
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)
        self.assertEqual(self.counts, {"translate": 1, "split": 1, "proofread": 0})
        self.assertTrue((self.root / "video.en.ass").is_file())
        self.assertEqual(legacy.read_text(encoding="utf-8"), "untouched old output")

    def test_export_only_protects_externally_modified_ass_unless_force_rebuild(self):
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)
        bilingual = self.root / "video.en-zh.ass"
        edited = bilingual.read_text(encoding="utf-8") + "; external Aegisub edit\n"
        bilingual.write_text(edited, encoding="utf-8")
        edited_bytes = bilingual.read_bytes()

        with env, patch("sys.stderr", io.StringIO()) as err, patch("sys.stdout", io.StringIO()):
            self.assertEqual(
                cli.main(["translate", str(self.source), "--export-only", "--template", str(self.template)]),
                1,
            )
            self.assertIn("FORCE_REBUILD=1", err.getvalue())
        self.assertEqual(bilingual.read_bytes(), edited_bytes)

        self.env["FORCE_REBUILD"] = "1"
        with env, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            self.assertEqual(
                cli.main(["translate", str(self.source), "--export-only", "--template", str(self.template)]),
                0,
            )
        self.assertNotEqual(bilingual.read_bytes(), edited_bytes)

    def test_p0a_direct_translate_protects_all_modified_ass_zero_extra_llm_calls(self):
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)
        self.assertEqual(self.counts, {"translate": 1, "split": 1, "proofread": 1})

        ass_files = {
            "en": self.root / "video.en.ass",
            "zh": self.root / "video.zh.ass",
            "bi": self.root / "video.en-zh.ass",
        }
        markers = {"en": "; manual en edit\n", "zh": "; manual zh edit\n", "bi": "; manual bi edit\n"}
        snapshots = {}
        for key, path in ass_files.items():
            path.write_text(path.read_text(encoding="utf-8") + markers[key], encoding="utf-8")
            snapshots[key] = path.read_bytes()
            status = inspect_ass_overwrite_status(path, project_dir=self.root)
            self.assertTrue(status["modified"], f"fixture failed to mark {key} as modified")
            self.assertEqual(status["reason"], "content_changed")

        beautified_path = self.root / "video.beautified.json"
        baseline_path = self.root / ".asr_work" / "export_state" / "ass_baseline.json"
        beautified_before = beautified_path.read_bytes()
        baseline_before = baseline_path.read_bytes()

        for force_val in ("0", "1"):
            self.env["FORCE_REBUILD"] = force_val
            with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()) as err, patch("sys.stdout", io.StringIO()):
                code = cli.main(["translate", str(self.source), "--template", str(self.template)])
            self.assertEqual(code, 1, f"FORCE_REBUILD={force_val} must not silently overwrite edited ASS")
            self.assertIn("External ASS modification detected", err.getvalue())
            self.assertEqual(self.counts, {"translate": 1, "split": 1, "proofread": 1})
            for key, path in ass_files.items():
                self.assertEqual(path.read_bytes(), snapshots[key])
                self.assertTrue(inspect_ass_overwrite_status(path, project_dir=self.root)["modified"])
            self.assertEqual(beautified_path.read_bytes(), beautified_before)
            self.assertEqual(baseline_path.read_bytes(), baseline_before)

    def test_p0a_direct_translate_protects_single_target_and_same_second_edit(self):
        for target_name, same_second in (
            ("video.en.ass", False),
            ("video.zh.ass", False),
            ("video.en-zh.ass", False),
            ("video.zh.ass", True),
        ):
            with self.subTest(target=target_name, same_second=same_second), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                source = root / "video.json"
                template = root / "template.ass"
                template.write_text(self.template.read_text(encoding="utf-8"), encoding="utf-8")
                source.write_bytes(self.source.read_bytes())
                self.counts = {"translate": 0, "split": 0, "proofread": 0}
                env, translator, proofreader, prompt, ask = self.patches()
                with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
                    self.assertEqual(cli.main(["translate", str(source), "--template", str(template)]), 0)
                target = root / target_name
                orig_stat = target.stat()
                target.write_text(target.read_text(encoding="utf-8") + "; hand tweak\n", encoding="utf-8")
                if same_second:
                    os.utime(target, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))
                self.assertTrue(inspect_ass_overwrite_status(target, project_dir=root)["modified"])
                edited_bytes = target.read_bytes()
                baseline_path = root / ".asr_work" / "export_state" / "ass_baseline.json"
                baseline_before = baseline_path.read_bytes()
                beautified_before = (root / "video.beautified.json").read_bytes()

                with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
                    self.assertEqual(cli.main(["translate", str(source), "--template", str(template)]), 1)
                self.assertEqual(self.counts, {"translate": 1, "split": 1, "proofread": 1})
                self.assertEqual(target.read_bytes(), edited_bytes)
                self.assertEqual(baseline_path.read_bytes(), baseline_before)
                self.assertEqual((root / "video.beautified.json").read_bytes(), beautified_before)

    def test_p0a_direct_translate_midrun_edit_publish_rollback_and_cancellation(self):
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)

        en_ass = self.root / "video.en.ass"
        zh_ass = self.root / "video.zh.ass"
        bi_ass = self.root / "video.en-zh.ass"
        beautified_path = self.root / "video.beautified.json"
        baseline_path = self.root / ".asr_work" / "export_state" / "ass_baseline.json"

        # 1) Mid-run edit after preflight must NOT publish working JSON or overwrite ASS/baseline
        en_before = en_ass.read_bytes()
        bi_before = bi_ass.read_bytes()
        beautified_before = beautified_path.read_bytes()
        baseline_before = baseline_path.read_bytes()
        midrun_edited = False
        zh_edited_bytes = b""

        def ask_then_edit(session, content, validator=None, **kwargs):
            nonlocal midrun_edited, zh_edited_bytes
            ans = self.ask(session, content, validator=validator, **kwargs)
            if not midrun_edited:
                midrun_edited = True
                zh_ass.write_text(zh_ass.read_text(encoding="utf-8") + "; midrun edit\n", encoding="utf-8")
                zh_edited_bytes = zh_ass.read_bytes()
            return ans

        with env, translator, proofreader, prompt, \
             patch.object(t.ChatSession, "ask_validated", autospec=True, side_effect=ask_then_edit), \
             patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            code = cli.main(["translate", str(self.source), "--template", str(self.template)])
        self.assertEqual(code, 1)
        self.assertTrue(midrun_edited)
        self.assertEqual(en_ass.read_bytes(), en_before)
        self.assertEqual(zh_ass.read_bytes(), zh_edited_bytes)
        self.assertEqual(bi_ass.read_bytes(), bi_before)
        self.assertEqual(beautified_path.read_bytes(), beautified_before)
        self.assertEqual(baseline_path.read_bytes(), baseline_before)
        self.assertFalse(list(self.root.glob(".translate-*")))

        # Restore zh_ass to baseline so publish rollback and cancellation can run cleanly
        record_exported_ass_files(self.root, [zh_ass])
        baseline_before_rb = baseline_path.read_bytes()
        zh_before_rb = zh_ass.read_bytes()

        # 2) Publish failure rolls back ALL replaced outputs and leaves baseline/beautified intact
        orig_replace = os.replace
        failed = False

        def fail_on_bi(src, dst):
            nonlocal failed
            if Path(dst) == bi_ass and not failed:
                failed = True
                raise OSError("synthetic replace failure")
            return orig_replace(src, dst)

        with env, translator, proofreader, prompt, ask, \
             patch.object(subtitle_export.os, "replace", side_effect=fail_on_bi), \
             patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            code_rb = cli.main(["translate", str(self.source), "--template", str(self.template)])
        self.assertEqual(code_rb, 1)
        self.assertTrue(failed)
        self.assertEqual(en_ass.read_bytes(), en_before)
        self.assertEqual(zh_ass.read_bytes(), zh_before_rb)
        self.assertEqual(bi_ass.read_bytes(), bi_before)
        self.assertEqual(beautified_path.read_bytes(), beautified_before)
        self.assertEqual(baseline_path.read_bytes(), baseline_before_rb)
        self.assertFalse(list(self.root.glob(".translate-*")))

        # 3) Cancellation via KeyboardInterrupt leaves existing outputs and working JSON untouched
        with env, translator, proofreader, prompt, \
             patch.object(t.ChatSession, "ask_validated", side_effect=KeyboardInterrupt), \
             patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            cli.main(["translate", str(self.source), "--template", str(self.template)])
        self.assertEqual(en_ass.read_bytes(), en_before)
        self.assertEqual(zh_ass.read_bytes(), zh_before_rb)
        self.assertEqual(bi_ass.read_bytes(), bi_before)
        self.assertEqual(beautified_path.read_bytes(), beautified_before)
        self.assertEqual(baseline_path.read_bytes(), baseline_before_rb)

    def test_p0a_pipeline_and_batch_abort_on_ass_conflict_without_burn_or_breaking_siblings(self):
        # Part 1: mocked pipeline aborts before burn when target ASS was modified externally
        render_video = self.root / "video.original.mkv"
        edit_video = self.root / "video.mkv"
        render_video.write_bytes(b"orig")
        edit_video.write_bytes(b"edit")
        (self.root / ".env").write_text(
            "TRANSLATE_PROVIDER=fake\nMFA_ENABLED=0\nPROOFREAD=0\n"
            "PIPELINE_SKIP_DOWNLOAD=1\nPIPELINE_SKIP_WHISPER=1\n"
            "PIPELINE_SKIP_SCENE_DETECTION=1\nPIPELINE_SKIP_KNOWLEDGE=1\nPIPELINE_SKIP_BURN=0\n",
            encoding="utf-8",
        )
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)
        bi_ass = self.root / "video.en-zh.ass"
        bi_ass.write_text(bi_ass.read_text(encoding="utf-8") + "; pipeline manual edit\n", encoding="utf-8")
        bi_edited = bi_ass.read_bytes()
        calls_before = dict(self.counts)

        args = pipeline.build_parser().parse_args([
            "--project-dir", str(self.root),
            "--video", str(render_video),
            "--json", str(self.source),
        ])
        with env, translator, proofreader, prompt, ask, \
             patch.object(pipeline, "prepare_video", return_value=StageResult.ok(edit_video=str(edit_video))), \
             patch.object(pipeline, "burn_video") as mock_burn, \
             patch.object(pipeline, "emit_bell"), \
             patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            code = pipeline.run_pipeline(args)
        self.assertEqual(code, 1)
        mock_burn.assert_not_called()
        self.assertEqual(self.counts, calls_before)
        self.assertEqual(bi_ass.read_bytes(), bi_edited)

        # Part 2: mocked batch fails conflicted task A without burning A, while clean task B succeeds and burns
        from subtitle_translation.batch.scheduler import AcquisitionScheduler
        from subtitle_translation.whisper_worker import AsrWorkerConfig
        from test_batch_scheduler import FakeAsrController

        with tempfile.TemporaryDirectory() as batch_tmp:
            broot = Path(batch_tmp).resolve()
            (broot / "template.ass").write_text(self.template.read_text(encoding="utf-8"), encoding="utf-8")
            dir_a = broot / "proj_a"
            dir_b = broot / "proj_b"
            dir_a.mkdir()
            dir_b.mkdir()
            for d, stem in ((dir_a, "alpha"), (dir_b, "beta")):
                (d / f"{stem}.original.mkv").write_bytes(b"orig")
                (d / f"{stem}.mkv").write_bytes(b"edit")
            # Task A has an untracked externally edited mono ASS
            conflict_ass = dir_a / "alpha.zh.ass"
            conflict_ass.write_text("; manual zh edit for alpha\n", encoding="utf-8")
            conflict_bytes = conflict_ass.read_bytes()

            batch_env = {
                "TRANSLATE_PROVIDER": "fake",
                "MFA_ENABLED": "0",
                "PROOFREAD": "0",
                "SPLIT_ENABLED": "0",
                "PIPELINE_SKIP_SCENE_DETECTION": "1",
                "PIPELINE_SKIP_KNOWLEDGE": "1",
                "PIPELINE_SKIP_BURN": "0",
                "FORCE_REBUILD": "0",
            }
            burned_urls: list[str] = []
            worker_calls: list[tuple] = []

            async def fake_download(url: str) -> str:
                d, stem = (dir_a, "alpha") if url.endswith("/a") else (dir_b, "beta")
                return str(d / f"{stem}.original.mkv")

            async def fake_prepare(render_video: str) -> str:
                render_p = Path(render_video)
                edit_p = render_p.with_name(render_p.stem.removesuffix(".original") + ".mkv")
                return str(edit_p)

            async def fake_extract(edit_video: str) -> str:
                wav = Path(edit_video).with_suffix(".wav")
                wav.write_bytes(b"RIFFfakewav")
                return str(wav)

            async def fake_burn(task: BatchTask) -> None:
                burned_urls.append(task.url)
                task.burned_video_path = task.render_video_path

            runners = AcquisitionRunners(
                download=fake_download,
                prepare=fake_prepare,
                extract_audio=fake_extract,
            )
            postprocess_runner = batch_runtime.create_platform_postprocess_runner(broot, batch_env)
            scheduler = AcquisitionScheduler(
                ["https://example.invalid/a", "https://example.invalid/b"],
                ResourceLimits(cpu_io=2, nvenc=1),
                runners,
                asr_config=AsrWorkerConfig(source_language="en"),
                worker_factory=lambda cfg: FakeAsrController(cfg, worker_calls),
                postprocess_runner=postprocess_runner,
                burn_runner=fake_burn,
            )
            with patch.object(t, "load_env", return_value=batch_env), \
                 patch.object(t, "translate_llm_from_env", return_value=FakeLLM()), \
                 patch.object(t, "proofread_llm_from_env", return_value=FakeLLM()), \
                 patch.object(t, "load_prompt", return_value="style"), \
                 patch.object(t.ChatSession, "ask_validated", autospec=True, side_effect=self.ask), \
                 patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
                tasks = asyncio.run(scheduler.run())
            by_url = {task.url: task for task in tasks}
            self.assertEqual(by_url["https://example.invalid/a"].state, TaskState.FAILED)
            self.assertIn("External ASS modification detected", by_url["https://example.invalid/a"].error_detail)
            self.assertEqual(by_url["https://example.invalid/b"].state, TaskState.SUCCEEDED)
            self.assertEqual(burned_urls, ["https://example.invalid/b"])
            self.assertEqual(conflict_ass.read_bytes(), conflict_bytes)
            self.assertTrue((dir_b / "beta.en-zh.ass").is_file())

    def test_p0b_export_only_protects_untracked_mono_bilingual_mixed_and_corrupt_baseline(self):
        # First produce a valid beautified.json fixture in self.root
        env, translator, proofreader, prompt, ask = self.patches()
        with env, translator, proofreader, prompt, ask, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["translate", str(self.source), "--template", str(self.template)]), 0)
        beautified_bytes = (self.root / "video.beautified.json").read_bytes()
        source_bytes = self.source.read_bytes()
        template_bytes = self.template.read_bytes()

        cases = [
            ("only_en", ["video.en.ass"], False, False),
            ("only_zh", ["video.zh.ass"], False, False),
            ("only_bi", ["video.en-zh.ass"], False, False),
            ("mixed_missing_entry", ["video.en.ass", "video.zh.ass"], True, False),
            ("corrupt_baseline", ["video.zh.ass"], False, True),
        ]
        for label, files, track_first_only, corrupt_baseline in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                d = Path(tmp).resolve()
                (d / "video.json").write_bytes(source_bytes)
                (d / "video.beautified.json").write_bytes(beautified_bytes)
                (d / "template.ass").write_bytes(template_bytes)
                snapshots = {}
                for fname in files:
                    p = d / fname
                    p.write_text(f"; hand-crafted {fname}\n", encoding="utf-8")
                    snapshots[fname] = p.read_bytes()
                if track_first_only:
                    record_exported_ass_files(d, [d / files[0]])
                if corrupt_baseline:
                    bp = d / ".asr_work" / "export_state" / "ass_baseline.json"
                    bp.parent.mkdir(parents=True, exist_ok=True)
                    bp.write_text("{corrupt json", encoding="utf-8")
                self.env["FORCE_REBUILD"] = "0"
                with env, patch("sys.stderr", io.StringIO()) as err, patch("sys.stdout", io.StringIO()):
                    code = cli.main(["translate", str(d / "video.json"), "--export-only", "--template", str(d / "template.ass")])
                self.assertEqual(code, 1, f"{label} should be blocked without baseline")
                self.assertIn("missing_baseline", err.getvalue())
                for fname, expected in snapshots.items():
                    self.assertEqual((d / fname).read_bytes(), expected)

        # Empty directory first export succeeds cleanly, and subsequent valid-baseline export also succeeds
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp).resolve()
            (d / "video.json").write_bytes(source_bytes)
            (d / "video.beautified.json").write_bytes(beautified_bytes)
            (d / "template.ass").write_bytes(template_bytes)
            self.env["FORCE_REBUILD"] = "0"
            with env, patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
                self.assertEqual(
                    cli.main(["translate", str(d / "video.json"), "--export-only", "--template", str(d / "template.ass")]),
                    0,
                )
                self.assertEqual(
                    cli.main(["translate", str(d / "video.json"), "--export-only", "--template", str(d / "template.ass")]),
                    0,
                )
            self.assertTrue((d / "video.en-zh.ass").is_file())
            self.assertTrue((d / ".asr_work" / "export_state" / "ass_baseline.json").is_file())

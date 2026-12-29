"""Regression and unit tests for the v5 core audit fixes and open-source borrowed upgrades."""

from __future__ import annotations

import json
import math
import pathlib
import struct
import sys
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))

import translate_srt as t
from subtitle_translation import (
    aligned_transcript,
    audio_select,
    bilingual_translation,
    display_timing,
    events,
    hdr_ass,
    llm_session,
    mfa_pipeline,
    model_pricing,
    pipeline,
    stages,
    subtitle_export,
    subtitle_qa,
    windowed_mfa,
    zh_punctuation,
)
from subtitle_translation.asr import audio as asr_audio
from subtitle_translation.config import ProjectConfig
from subtitle_translation.gui import settings as desktop_settings
from subtitle_translation.gui.job_store import JobStore
from subtitle_translation.gui.server import ServerState, create_app
from subtitle_translation.gui.subtitle_exporter import export_subtitle_format
from subtitle_translation.harness.lint import lint_bundle_deliverables
from subtitle_translation.process import CommandResult
from subtitle_translation.rag_store import Document, EmbeddingConfig, EmbeddingRetriever


class HdrAndExportFixesTests(unittest.TestCase):
    def test_hdr_burn_adapts_shipped_default_template_and_preserves_escaped_braces(self) -> None:
        tpl_path = ROOT / "core" / "subtitle_translation" / "examples" / "template.ass.example"
        ass_text = (
            tpl_path.read_text(encoding="utf-8").rstrip()
            + "\nDialogue: 0,0:00:01.00,0:00:03.00,bi-zh,,0,0,0,,你好 \\{code}\\N{\\rbi-en}Hello \\{world}\n"
        )
        pq_video = {
            "color_space": "bt2020nc",
            "color_transfer": "smpte2084",
            "width": 3840,
            "height": 2160,
        }
        adapted = hdr_ass.build_hdr_burn_ass(ass_text, pq_video)
        self.assertIn("YCbCr Matrix: None", adapted)
        # Shipped template bi-zh (&H00CCF2FF) and bi-en (&H00D8D4D4) must BOTH get BT.2408 PQ tags
        bi_zh_tag = hdr_ass.hdr_adapted_color_tag((0xFF, 0xF2, 0xCC), pq_video)
        bi_en_tag = hdr_ass.hdr_adapted_color_tag((0xD4, 0xD4, 0xD8), pq_video)
        self.assertIn(f"{bi_zh_tag}你好 \\{{code}}\\N{{\\rbi-en}}{bi_en_tag}Hello \\{{world}}", adapted)

    def test_ass_dialogue_escape_protects_braces_in_ass_only(self) -> None:
        self.assertEqual(subtitle_export.ass_dialogue_escape("Use {a: 1} now"), r"Use \{a: 1} now")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl = root / "template.ass"
            tpl.write_text(
                "[Script Info]\nTitle:\nScriptType: v4.00+\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname\nStyle: bi-zh,Arial\nStyle: bi-en,Arial\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
                encoding="utf-8",
            )
            ev = [t.SplitEvent(0.0, 2.0, "return {ok: true}", "返回 {成功}")]
            ass_out = root / "demo.en-zh.ass"
            srt_out = root / "demo.split.zh.srt"
            subtitle_export.write_ass(str(ass_out), str(tpl), "Brace", ev, t.AssOutputMode.BILINGUAL)
            subtitle_export.write_srt_events(str(srt_out), ev, "zh")

            ass_body = ass_out.read_text(encoding="utf-8")
            srt_body = srt_out.read_text(encoding="utf-8")
            self.assertIn(r"返回 \{成功}\N{\rbi-en}return \{ok: true}", ass_body)
            self.assertIn("返回 {成功}", srt_body)
            self.assertNotIn(r"\{", srt_body)

    def test_burn_video_copies_attached_pic_stream(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            video = root / "clip.original.mkv"
            sub = root / "clip.en-zh.ass"
            out = root / "burned.mkv"
            video.write_bytes(b"video")
            sub.write_text("[Script Info]\n", encoding="utf-8")
            seen: list[list[str]] = []

            def fake_run(args, **kwargs):
                seen.append(list(args))
                out.write_bytes(b"burned")
                return CommandResult(tuple(args), 0)

            cfg = ProjectConfig(root, {"BURN_OVC": "hevc_nvenc", "BURN_OVCOPTS": "qp=20"})
            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch("subtitle_translation.stages.probe_video_stream", return_value=None),
                mock.patch("subtitle_translation.stages.run_command", side_effect=fake_run),
            ):
                res = stages.burn_video(video, sub, cfg, output=str(out))

            self.assertTrue(res.success)
            cmd = seen[0]
            self.assertIn("-c:v:0", cmd)
            self.assertEqual(cmd[cmd.index("-c:v:0") + 1], "hevc_nvenc")
            self.assertIn("-c:v:1", cmd)
            self.assertEqual(cmd[cmd.index("-c:v:1") + 1], "copy")

    def test_pipeline_output_video_path_does_not_overwrite_ass_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            orig = root / "demo.original.mkv"
            edit = root / "demo.mkv"
            raw_json = root / "demo.json"
            gen_ass = root / "demo.en-zh.ass"
            burned = root / "custom_burned.mp4"
            for p in (orig, edit, raw_json, gen_ass):
                p.write_text("ok", encoding="utf-8")

            args = pipeline.build_parser().parse_args([
                "--video", str(orig),
                "--json", str(raw_json),
                "--output", str(burned),
            ])
            args.skip_download = True
            args.skip_whisper = True
            args.skip_burn = False
            cfg = ProjectConfig(root, {})

            captured_burn: dict[str, object] = {}

            def fake_burn(video, subtitle, config, **kwargs):
                captured_burn["video"] = pathlib.Path(video)
                captured_burn["subtitle"] = pathlib.Path(subtitle)
                captured_burn["output"] = kwargs.get("output")
                return stages.StageResult.ok(burned_video=str(burned))

            with (
                mock.patch.object(pipeline.ProjectConfig, "load", return_value=cfg),
                mock.patch.object(pipeline, "prepare_video", return_value=stages.StageResult.ok(edit_video=str(edit))),
                mock.patch.object(pipeline, "burn_video", side_effect=fake_burn),
                mock.patch.object(pipeline, "emit_bell"),
                mock.patch.object(t, "main", return_value=0),
                mock.patch.object(t, "load_transcript", return_value=SimpleNamespace(language="en")),
            ):
                rc = pipeline.run_pipeline(args)

            self.assertEqual(rc, 0)
            self.assertEqual(captured_burn["subtitle"], gen_ass.resolve())
            self.assertEqual(captured_burn["output"], str(burned))

    def test_mfa_canonical_audio_selects_original_stream_on_multitrack_video(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            media = root / "dubbed.original.mkv"
            media.write_bytes(b"mkv")
            seen_cmds: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                seen_cmds.append(list(cmd))
                out = pathlib.Path(cmd[-1])
                with wave.open(str(out), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(16000)
                    wf.writeframes(b"\x00\x00" * 16000)
                return CommandResult(tuple(cmd), 0)

            multi_sel = audio_select.AudioSelection(
                stream_index=2,
                map_spec="0:2",
                filter_spec="[0:2]",
                reason="original_audio_stream",
                ambiguous=False,
                candidates_summary="0:1 dub, 0:2 original",
            )
            cfg = ProjectConfig(root, {"SOURCE_LANG": "en"})
            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch.object(mfa_pipeline, "resolve_audio_selection", return_value=multi_sel),
                mock.patch.object(mfa_pipeline, "run_command", side_effect=fake_run),
            ):
                wav = mfa_pipeline.canonical_audio(media, cfg, root / "work", {})

            self.assertTrue(wav.is_file())
            self.assertIn("-map", seen_cmds[0])
            self.assertEqual(seen_cmds[0][seen_cmds[0].index("-map") + 1], "0:2")


class LlmResilienceQaAndTypographyTests(unittest.TestCase):
    def test_json_repair_recovers_trailing_commas_prose_prefix_and_missing_brace(self) -> None:
        # Leading [Note] bracket + trailing comma + bare newline in string
        noisy = '[Note] Here is the JSON:\n{"items": [{"id": 1, "zh": "第一行\n第二行",},]}'
        parsed = t.source_first_rows(noisy, [1])
        self.assertEqual(parsed[1]["zh"], "第一行\n第二行")

        # Missing single closing brace
        truncated = '{"items": [{"id": 1, "zh": "你好"}]'
        parsed2 = t.source_first_rows(truncated, [1])
        self.assertEqual(parsed2[1]["zh"], "你好")

    def test_llm_usage_emits_cache_read_and_thinking_tokens_and_fails_fast_on_401(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ev_path = pathlib.Path(tmp) / "run.events.jsonl"
            usage = SimpleNamespace(
                prompt_tokens=1000,
                completion_tokens=200,
                total_tokens=1200,
                prompt_tokens_details=SimpleNamespace(cached_tokens=750),
                completion_tokens_details=SimpleNamespace(reasoning_tokens=120),
            )
            resp = SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'), finish_reason="stop")],
                usage=usage,
            )

            class FakeClient:
                def __init__(self) -> None:
                    self.calls = 0
                    self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

                def _create(self, **kwargs):
                    self.calls += 1
                    return resp

            fake_client = FakeClient()
            llm = llm_session.LLMConfig(provider="deepseek", model="deepseek-chat", api_key="sk-test")
            with (
                mock.patch.dict("os.environ", {events.EVENT_LOG_ENV_VAR: str(ev_path)}),
                mock.patch("subtitle_translation.llm_session.OpenAI", return_value=fake_client) as factory,
                mock.patch.object(llm, "record_model_use"),
            ):
                sess = llm_session.ChatSession(llm, "sys")
                sess.ask("first")
                sess.ask("second")
                # Persistent client reused across requests!
                self.assertEqual(factory.call_count, 1)
                self.assertEqual(fake_client.calls, 2)

            logged = events.read_event_log(ev_path)
            metrics = [row for row in logged if row["kind"] == "metric"]
            self.assertEqual(len(metrics), 2)
            self.assertEqual(metrics[0]["data"]["cache_read_tokens"], 750)
            self.assertEqual(metrics[0]["data"]["thinking_tokens"], 120)

        # HTTP 401 fails fast without retrying 3 times
        class AuthError(RuntimeError):
            status_code = 401

        self.assertTrue(llm_session.is_non_retryable_api_error(AuthError("Unauthorized")))
        self.assertFalse(llm_session.is_non_retryable_api_error(RuntimeError("transient timeout")))

    def test_source_ranges_tolerates_smart_quotes_and_dashes_while_slicing_frozen_source(self) -> None:
        frozen = "It\u2019s great \u2014 truly amazing."
        ranges = bilingual_translation.source_ranges(frozen, ["It's great -", "truly amazing."], "en")
        self.assertEqual(ranges, [(0, 13), (13, len(frozen))])
        self.assertEqual(frozen[ranges[0][0] : ranges[0][1]].strip(), "It\u2019s great \u2014")

    def test_subtitle_qa_glossary_repetition_untranslated_and_number_drift(self) -> None:
        glossary = (
            "# 术语表\n"
            "| Source | Target | Note |\n"
            "| --- | --- | --- |\n"
            "| Parakeet | 鹦鹉引擎 | ASR |\n"
            "- SubFlow: 字幕流\n"
        )
        terms = subtitle_qa.parse_glossary_terms(glossary)
        self.assertIn(("Parakeet", "鹦鹉引擎"), terms)
        self.assertIn(("SubFlow", "字幕流"), terms)

        rows = [
            {"id": 1, "source": "Parakeet runs fast on GPU.", "target": "模型在显卡上跑得很快"},
            {"id": 2, "source": "Really great!", "target": "真的很好真的很好真的很好真的很好"},
            {"id": 3, "source": "This is a completely normal English sentence here.", "target": "This is a completely normal English sentence here."},
        ]
        warnings = subtitle_qa.audit_bilingual_rows(rows, glossary_markdown=glossary)
        codes = {w["code"] for w in warnings}
        self.assertIn("glossary_term_mismatch", codes)
        self.assertIn("repetition_degradation", codes)
        self.assertIn("untranslated_target", codes)
        self.assertEqual(subtitle_qa.detect_number_drift("RTX 5090 costs 1999", "新显卡很贵"), ["5090", "1999"])
        self.assertGreater(subtitle_qa.visual_width("你好"), subtitle_qa.visual_width("hi"))

        # Verify harness lint forwards glossary checks cleanly
        seg = t.TranscriptSegment(1, 0.0, 2.0, "Parakeet runs fast.")
        harness_warnings = lint_bundle_deliverables(
            {1: {"whole": "模型跑得很快", "target_parts": ["模型跑得很快"]}},
            {1: seg},
            source_lang_code="en",
            target_lang_code="zh",
            glossary_markdown=glossary,
        )
        self.assertTrue(any(w["code"] == "glossary_term_mismatch" for w in harness_warnings))

    def test_pangu_spacing_and_model_pricing(self) -> None:
        self.assertEqual(
            zh_punctuation.normalize_zh_subtitle_text("使用Python3运行2024版。"),
            "使用 Python3 运行 2024 版",
        )
        # Protected URLs and versions stay intact while receiving outer Pangu spacing
        self.assertEqual(
            zh_punctuation.normalize_zh_subtitle_text("打开https://a.com/v1.2设置16:9。"),
            "打开 https://a.com/v1.2 设置 16:9",
        )
        cost = model_pricing.estimate_usage_cost_usd(
            "deepseek/deepseek-chat",
            prompt_tokens=1_000_000,
            completion_tokens=100_000,
            cache_read_tokens=800_000,
        )
        self.assertIsNotNone(cost)
        assert cost is not None
        # 200k uncached * 0.27 + 800k cached * 0.07 + 100k out * 1.10 = 0.054 + 0.056 + 0.110 = 0.22
        self.assertAlmostEqual(cost, 0.22, places=5)
        self.assertEqual(model_pricing.estimate_usage_cost_usd("google/gemma:free", prompt_tokens=50000), 0.0)

    def test_rag_retriever_excludes_self_echo_chunk(self) -> None:
        fake_store = SimpleNamespace(
            similarity_search=lambda text, k: [
                Document(page_content="self", metadata={"id": "translation_memory:1:1", "source": "translation_memory"}),
                Document(page_content="glossary term", metadata={"id": "glossary:1", "source": "glossary"}),
            ][:k]
        )
        cfg = EmbeddingConfig(enabled=True, top_k=1)
        with mock.patch("subtitle_translation.rag_store.open_chroma_store", return_value=fake_store):
            retriever = EmbeddingRetriever(cfg, {})
            filtered = retriever.retrieve_texts_excluding(
                ["query"],
                top_k=1,
                exclude_ids=[{"translation_memory:1:1"}],
            )
        self.assertEqual(len(filtered[0]), 1)
        self.assertEqual(filtered[0][0]["id"], "glossary:1")


class MfaTimingAsrAndGuiBackendTests(unittest.TestCase):
    def test_aligned_transcript_expands_acronyms_and_abbreviations(self) -> None:
        self.assertEqual(aligned_transcript.expand_atom_to_lab_tokens("API"), ["a", "p", "i"])
        self.assertEqual(aligned_transcript.expand_atom_to_lab_tokens("GPU"), ["g", "p", "u"])
        self.assertEqual(aligned_transcript.expand_atom_to_lab_tokens("LLM"), ["l", "l", "m"])
        self.assertEqual(aligned_transcript.expand_atom_to_lab_tokens("Mr."), ["mister"])
        self.assertEqual(aligned_transcript.expand_atom_to_lab_tokens("vs."), ["versus"])
        self.assertEqual(aligned_transcript.expand_atom_to_lab_tokens("C++"), ["c", "plus", "plus"])
        self.assertEqual(aligned_transcript.expand_atom_to_lab_tokens("#1"), ["number", "one"])

    def test_windowed_mfa_tier2_fuzzy_dp_survives_source_review_typo_fix(self) -> None:
        # ASR misheard "Python" as "Pie thon"; source_review fixed it -> exact match fails,
        # but monotonic DP fallback must still preserve both split events cleanly!
        seg = t.TranscriptSegment(
            index=1,
            start=0.0,
            end=5.0,
            text="Welcome back to Python, let's start coding now.",
            translation="欢迎回到 Python，现在开始写代码。",
            split_events=[
                t.SplitEvent(None, None, "Welcome back to Python,", "欢迎回到 Python", "ev1", (0, 23)),
                t.SplitEvent(None, None, "let's start coding now.", "现在开始写代码", "ev2", (24, 47)),
            ],
        )
        seg.source_range = (0, len(seg.text))
        asr_words = [
            {"word": "Welcome", "start": 0.1, "end": 0.6},
            {"word": "back", "start": 0.6, "end": 0.9},
            {"word": "to", "start": 0.9, "end": 1.1},
            {"word": "Pie", "start": 1.1, "end": 1.5},
            {"word": "thon,", "start": 1.5, "end": 2.0},
            {"word": "let's", "start": 2.2, "end": 2.6},
            {"word": "start", "start": 2.6, "end": 3.1},
            {"word": "coding", "start": 3.1, "end": 3.8},
            {"word": "now.", "start": 3.8, "end": 4.4},
        ]
        projected = windowed_mfa.project_segment_from_asr_words(seg, asr_words, t.text_tokens)
        self.assertIsNotNone(projected)
        assert projected is not None
        _, ev_times = projected
        self.assertEqual(len(ev_times), 2)
        self.assertAlmostEqual(ev_times[0][0], 0.1)
        self.assertGreaterEqual(ev_times[1][0], ev_times[0][1])
        self.assertAlmostEqual(ev_times[1][1], 4.4)

    def test_display_timing_tpp_lead_in_cps_and_shot_snap(self) -> None:
        events_in = [
            t.SplitEvent(1.00, 1.50, "Fast line", "这是一条非常非常密集的长中文字幕"),
            t.SplitEvent(5.05, 6.20, "After cut", "切镜后开口"),
        ]
        cfg = display_timing.DisplayTimingConfig(
            lead_in_seconds=0.06,
            target_cps=10.0,
            max_duration_seconds=3.0,
            scene_snap_seconds=0.10,
            respect_scene_cuts=True,
        )
        out, stats = display_timing.apply_display_timing(events_in, cfg, scene_cuts=(5.00,))
        # Event 0 gets 60ms lead-in (1.00 -> 0.94) and CPS hold (16 chars / 10 cps = 1.6s -> 2.54)
        self.assertAlmostEqual(out[0].start, 0.94)
        self.assertAlmostEqual(out[0].end, 2.54)
        # Event 1 start (5.05) is within 0.10s of cut at 5.00 -> snaps cleanly onto 5.00
        self.assertAlmostEqual(out[1].start, 5.00)
        self.assertEqual(stats.lead_in_count, 1)
        self.assertGreaterEqual(stats.scene_cut_snapped_count, 1)

    def test_stereo_wav_rms_averages_right_channel_instead_of_dropping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Construct 12s stereo WAV: left channel is always silent (0); right channel is loud (10000)
            # except a quiet pause trough around 6.5s-7.5s. Proper stereo averaging splits inside that trough.
            wav_path = pathlib.Path(tmp) / "right_only.wav"
            sr = 16000
            total_sec = 12
            chunks: list[bytes] = []
            loud = struct.pack("<hh", 0, 10000) * 1600  # 0.1s blocks
            quiet = struct.pack("<hh", 0, 10) * 1600
            for tenth in range(total_sec * 10):
                chunks.append(quiet if 65 <= tenth < 75 else loud)
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(b"".join(chunks))

            windows = asr_audio.plan_audio_windows(wav_path, target_seconds=7.0, max_seconds=10.0, min_seconds=3.0)
            self.assertEqual(len(windows), 2)
            # Split point must land inside the right-channel quiet trough [6.4s, 7.6s], proving right channel was averaged
            self.assertGreaterEqual(windows[0].end, 6.4)
            self.assertLessEqual(windows[0].end, 7.6)
            self.assertTrue(math.isfinite(windows[0].end))

    def test_gui_exporter_applies_env_smoothing_and_renders_fcpxml_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            sub_path = root / "clip.beautified.json"
            sub_path.write_text(
                json.dumps(
                    {
                        "language": "en",
                        "subtitle_languages": {"source": "en", "target": "zh"},
                        "segments": [
                            {
                                "id": 1,
                                "start": 1.0,
                                "end": 2.0,
                                "text": "Open v1.2 now.",
                                "translation": "打开v1.2,马上开始。",
                                "split_events": [
                                    {"id": "1:0", "start": 1.0, "end": 2.0, "en": "Open v1.2 now.", "zh": "打开v1.2,马上开始。"}
                                ],
                            },
                            {
                                "id": 2,
                                "start": 2.4,
                                "end": 3.5,
                                "text": "Done.",
                                "translation": "完成。",
                                "split_events": [
                                    {"id": "2:0", "start": 2.4, "end": 3.5, "en": "Done.", "zh": "完成。"}
                                ],
                            },
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            env = {"SUBTITLE_GAP_BRIDGE_SECONDS": "0.8", "ZH_PUNCTUATION_NORMALIZE": "1"}
            srt_res = export_subtitle_format(sub_path, "srt_target", env=env)
            srt_text = pathlib.Path(srt_res["path"]).read_text(encoding="utf-8")
            # Gap 0.4s bridged from 2.0 -> 2.4, punctuation cleaned + Pangu spaced, trailing period stripped
            self.assertIn("00:00:01,000 --> 00:00:02,400", srt_text)
            self.assertIn("打开 v1.2，马上开始", srt_text)

            fcpxml_res = export_subtitle_format(sub_path, "fcpxml", env=env)
            xml_text = pathlib.Path(fcpxml_res["path"]).read_text(encoding="utf-8")
            parsed_xml = ET.fromstring(xml_text)
            self.assertEqual(parsed_xml.tag, "fcpxml")
            self.assertEqual(len(parsed_xml.findall(".//title")), 2)

            csv_res = export_subtitle_format(sub_path, "csv", env=env)
            csv_text = pathlib.Path(csv_res["path"]).read_text(encoding="utf-8")
            self.assertIn("target_cps", csv_text)
            self.assertIn("打开 v1.2，马上开始", csv_text)

    def test_job_store_backfill_marks_non_llm_jobs_and_app_rejects_null_origin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            store = JobStore(root / "jobs.sqlite3")
            try:
                log_file = root / "burn.log"
                log_file.write_text("ffmpeg burn completed\n", encoding="utf-8")
                job = {
                    "id": "burn-job-1",
                    "command": "burn",
                    "status": "succeeded",
                    "stage": "done",
                    "created_at": "2026-12-29T10:00:00+08:00",
                    "finished_at": "2026-12-29T10:01:00+08:00",
                    "log_file": str(log_file),
                }
                store.upsert_job(job, seq=1)
                self.assertEqual(store.backfill_harness_metrics_from_logs([job]), 0)
                # Second call must skip reading the log file because backfill_checked sentinel was recorded
                with mock.patch.object(pathlib.Path, "read_text", side_effect=AssertionError("should not re-read")):
                    self.assertEqual(store.backfill_harness_metrics_from_logs([job]), 0)
                # Telemetry summary must still show 0 llm_calls
                self.assertEqual(store.get_telemetry_summary()["llm_calls"], 0)
            finally:
                store.close()

            proj, ws, st_dir, cfg_dir = root / "p", root / "w", root / "s", root / "c"
            for d in (proj, ws, st_dir, cfg_dir):
                d.mkdir()
            with (
                mock.patch.object(desktop_settings, "desktop_config_dir", return_value=cfg_dir),
                mock.patch.object(desktop_settings, "desktop_settings_file", return_value=cfg_dir / "settings.json"),
            ):
                state = ServerState(project_dir=proj, workspace_dir=ws, token="tok123", state_dir=st_dir, persist_settings=False)
                app = create_app(state)
                try:
                    with TestClient(app) as client:
                        resp = client.get("/api/settings", headers={"X-SubFlow-Token": "tok123", "Origin": "null"})
                        self.assertEqual(resp.status_code, 403)
                finally:
                    state.detach_and_shutdown()

    def test_job_store_telemetry_estimates_usd_cost_and_cookies_path_guard(self) -> None:
        from subtitle_translation.gui.server.path_guard import validate_local_file

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            store = JobStore(root / "jobs.sqlite3")
            try:
                store.upsert_job(
                    {
                        "id": "job-cost-1",
                        "command": "pipeline",
                        "status": "succeeded",
                        "stage": "done",
                        "created_at": "2026-12-29T10:00:00+08:00",
                    },
                    seq=1,
                )
                store.append_event(
                    "job-cost-1",
                    1,
                    {
                        "ts": "2026-12-29T10:00:05+08:00",
                        "kind": "metric",
                        "stage": "translate",
                        "data": {
                            "metric": "llm_usage",
                            "provider": "deepseek",
                            "model": "deepseek-chat",
                            "prompt_tokens": 1_000_000,
                            "completion_tokens": 500_000,
                            "total_tokens": 1_500_000,
                            "cache_read_tokens": 500_000,
                            "latency_ms": 1200.0,
                        },
                    },
                )
                jm = store.get_job_metrics("job-cost-1")
                # 500k uncached * 0.27 + 500k cached * 0.07 + 500k output * 1.10 = 0.135 + 0.035 + 0.55 = 0.72
                self.assertAlmostEqual(jm["estimated_cost_usd"], 0.72, places=4)
                # Cache savings: 500k * (0.27 - 0.07) / 1M = 0.10
                self.assertAlmostEqual(jm["cache_savings_usd"], 0.10, places=4)

                summary = store.get_telemetry_summary()
                self.assertAlmostEqual(summary["estimated_cost_usd"], 0.72, places=4)
                self.assertAlmostEqual(summary["cache_savings_usd"], 0.10, places=4)
            finally:
                store.close()

            cookie_file = root / "cookies.txt"
            cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
            self.assertEqual(
                validate_local_file(str(cookie_file), allowed_exts={".txt"}),
                cookie_file.resolve(),
            )
            bad_ext = root / "secret.exe"
            bad_ext.write_text("x", encoding="utf-8")
            with self.assertRaises(ValueError):
                validate_local_file(str(bad_ext), allowed_exts={".txt"})
            with self.assertRaises(ValueError):
                validate_local_file(str(root / ".." / "cookies.txt"), allowed_exts={".txt"})


if __name__ == "__main__":
    unittest.main()

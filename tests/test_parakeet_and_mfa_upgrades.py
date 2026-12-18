from __future__ import annotations

import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import translate_srt as t
import whisper_worker as ww
from batch_cache import (
    WavArtifact,
    bind_wav_artifact,
    build_asr_fingerprint_from_snapshot,
    write_asr_cache_for_artifact,
    write_prepare_state,
)
from subtitle_translation import aligned_transcript as at
from subtitle_translation import parakeet_asr as pa
from subtitle_translation import parakeet_wsl_worker as pw
from subtitle_translation import stages
from subtitle_translation import windowed_mfa as wm
from subtitle_translation.artifacts import text_sha256
from subtitle_translation.config import ProjectConfig
from subtitle_translation.source_review import compose_adopted_text


class ParakeetWorkerPureTests(unittest.TestCase):
    def test_repair_real_parakeet_v2_zero_duration_cluster(self):
        rows = [
            {"text": "Yeah", "start": 3.28, "end": 3.44},
            {"text": "it's", "start": 6.40, "end": 6.40},
            {"text": "not", "start": 6.40, "end": 6.40},
            {"text": "good.", "start": 6.40, "end": 6.40},
            {"text": "Next", "start": 6.64, "end": 6.80},
        ]
        repaired = pw.repair_word_rows(rows, duration=8.0)
        self.assertEqual([r["text"] for r in repaired], [r["text"] for r in rows])
        self.assertTrue(all(r["end"] > r["start"] for r in repaired))
        self.assertAlmostEqual(repaired[1]["start"], 3.44)
        self.assertAlmostEqual(repaired[3]["end"], 6.64)

    def test_merge_chunks_passes_whisper_worker_and_translate_srt_word_boundaries(self):
        chunks = [
            {
                "chunk_id": "chunk_000000",
                "offset": 10.0,
                "duration": 7.5,
                "text": "Well, I don't wish to see it. It is very old.",
                "words": [
                    {"word": "Well,", "start": 0.4, "end": 0.64},
                    {"word": "I", "start": 0.72, "end": 0.88},
                    {"word": "don't", "start": 0.88, "end": 1.12},
                    {"word": "wish", "start": 1.12, "end": 1.28},
                    {"word": "to", "start": 1.28, "end": 1.44},
                    {"word": "see", "start": 1.44, "end": 1.60},
                    {"word": "it.", "start": 1.60, "end": 1.90},
                    {"word": "It", "start": 2.20, "end": 2.40},
                    {"word": "is", "start": 2.40, "end": 2.60},
                    {"word": "very", "start": 2.60, "end": 2.90},
                    {"word": "old.", "start": 2.90, "end": 3.40},
                ],
                "segments": [
                    {"segment": "Well, I don't wish to see it.", "start": 0.4, "end": 1.90},
                    {"segment": "It is very old.", "start": 2.20, "end": 3.40},
                ],
            }
        ]
        payload = pw.merge_chunks_to_transcript(
            chunks, language="en", model=pw.PARAKEET_V2_MODEL
        )
        self.assertEqual(payload["language"], "en")
        self.assertTrue(payload["_asr_native_word_timing"])
        self.assertEqual(len(payload["segments"]), 2)
        # Validate against batch whisper_worker aligned JSON validator
        ww._validate_aligned_result(payload)
        # Validate against translate_srt strict source_word_boundaries
        for idx, raw_seg in enumerate(payload["segments"], 1):
            seg = t.TranscriptSegment.from_json(idx, raw_seg)
            bounds = t.source_word_boundaries(seg)
            self.assertGreaterEqual(len(bounds), 2)
            self.assertGreaterEqual(seg.start, 10.0)


class ParakeetRoutingAndFallbackTests(unittest.TestCase):
    def test_language_routing_and_whisperx_auto_fallback(self):
        env_parakeet = {"ASR_ENGINE": "parakeet", "PARAKEET_MODEL": "auto", "ASR_FALLBACK_WHISPERX": "1"}
        en_plan = pa.resolve_asr_plan(env_parakeet, "en")
        self.assertEqual((en_plan.engine, en_plan.model), ("parakeet", pw.PARAKEET_V2_MODEL))

        fr_plan = pa.resolve_asr_plan(env_parakeet, "fr")
        self.assertEqual((fr_plan.engine, fr_plan.model), ("parakeet", pw.PARAKEET_V3_MODEL))

        ja_plan = pa.resolve_asr_plan(env_parakeet, "ja")
        self.assertEqual(ja_plan.engine, "whisperx")
        self.assertIn("ja", ja_plan.fallback_reason)

        zh_strict = {**env_parakeet, "ASR_FALLBACK_WHISPERX": "0"}
        with self.assertRaises(ValueError):
            pa.resolve_asr_plan(zh_strict, "zh")

    def test_auto_engine_falls_back_when_wsl_unavailable(self):
        plan = pa.resolve_asr_plan(
            {"ASR_ENGINE": "auto", "PARAKEET_MODEL": "auto"},
            "en",
            parakeet_available=False,
        )
        self.assertEqual(plan.engine, "whisperx")
        self.assertTrue(plan.fallback_reason)

    def test_stages_transcribe_video_falls_back_to_whisperx_on_parakeet_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.mkv"
            video.write_bytes(b"video")
            wav = root / "clip.wav"
            out_json = root / "clip.json"

            def fake_run(cmd, **kwargs):
                if Path(cmd[0]).name.startswith("ffmpeg"):
                    wav.write_bytes(b"wav")
                else:
                    out_json.write_text(json.dumps({"language": "en", "segments": []}), encoding="utf-8")
                return SimpleNamespace(returncode=0, args=tuple(cmd))

            cfg = ProjectConfig(
                root,
                {
                    "ASR_ENGINE": "parakeet",
                    "ASR_FALLBACK_WHISPERX": "1",
                    "WHISPER_MODEL": "large-v3-turbo",
                    "WHISPER_DEVICE": "cpu",
                },
            )
            with (
                patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                patch.object(stages, "_whisperx_path", return_value="whisperx"),
                patch.object(stages, "run_command", side_effect=fake_run) as run_mock,
                patch.object(pa, "transcribe_wav_with_parakeet", return_value=(False, "wsl offline")),
                patch("sys.stderr", io.StringIO()),
            ):
                res = stages.transcribe_video(video, cfg)
            self.assertTrue(res.success)
            self.assertEqual(run_mock.call_count, 2)  # ffmpeg + whisperx fallback

    def test_batch_fingerprint_separates_parakeet_from_whisperx(self):
        wx_cfg = ww.asr_worker_config_from_environment({"ASR_ENGINE": "whisperx", "WHISPER_DEVICE": "cpu"})
        pk_cfg = ww.asr_worker_config_from_environment({"ASR_ENGINE": "parakeet", "WHISPER_DEVICE": "cpu"})
        self.assertNotEqual(wx_cfg.options_dict(), pk_cfg.options_dict())
        self.assertEqual(pk_cfg.asr_engine, "parakeet")
        self.assertEqual(pk_cfg.options_dict()["asr_engine"], "parakeet")


class ReversibleLabAndMfaFallbackTests(unittest.TestCase):
    def test_prepare_mfa_lab_and_map_expanded_words_roundtrip(self):
        text = "In 2024, the U.S. 3D card costs $1,999 — 50% off on the 21st!"
        lab_text, plan = at.prepare_mfa_lab(text, t.text_tokens)
        self.assertIn("twenty twenty four", lab_text)
        self.assertIn("u s", lab_text)
        self.assertIn("three d", lab_text)
        self.assertIn("one thousand nine hundred ninety nine dollars", lab_text)
        self.assertIn("fifty percent", lab_text)
        self.assertIn("twenty first", lab_text)

        # Build synthetic MFA output matching lab_text tokens
        lab_words = lab_text.split()
        mfa_words = [
            {"word": word, "start": round(i * 0.2, 3), "end": round((i + 1) * 0.2, 3)}
            for i, word in enumerate(lab_words)
        ]
        mapped = at.map_expanded_mfa_words(text, mfa_words, plan, t.text_tokens)
        self.assertEqual([m["word"] for m in mapped], [
            "In", "2024,", "the", "U.S.", "3D", "card", "costs", "$1,999 —", "50%", "off", "on", "the", "21st!"
        ])
        # Verify display text token reconstruction matches exactly
        self.assertEqual(
            t.text_tokens(" ".join(m["word"] for m in mapped)),
            t.text_tokens(text),
        )
        # Verify $1,999 spans all 7 spoken words ("one thousand nine hundred ninety nine dollars")
        price_item = next(m for m in mapped if "$1,999" in m["word"])
        self.assertAlmostEqual(price_item["end"] - price_item["start"], 7 * 0.2, places=3)

    def test_windowed_mfa_padding_and_tier2_asr_word_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "video.wav"
            with wave.open(str(audio), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\0\0" * 16000 * 30)

            ctx = t.TranscriptContext.from_json(str(root / "video.json"), source_lang="en", target_lang="zh")
            items = [
                {
                    "id": 1,
                    "text": "Hello world today.",
                    "decision": "keep",
                    "source_refs": ["parakeet:1"],
                    "input_range": [10.0, 13.0],
                }
            ]
            adopted, ranges = compose_adopted_text(items, "en")
            review = {
                "language": "en",
                "text": adopted,
                "text_sha256": text_sha256(adopted),
                "items": items,
                "source_map": ranges,
                "generation": "rev-1",
            }
            # Source transcript carrying Parakeet native word timestamps
            parakeet_source = t.Transcript(
                str(root / "video.json"),
                "en",
                [
                    t.TranscriptSegment(
                        1,
                        10.0,
                        13.0,
                        "Hello world today.",
                        words=[
                            t.TranscriptWord("Hello", 10.1, 10.6),
                            t.TranscriptWord("world", 10.8, 11.4),
                            t.TranscriptWord("today.", 11.6, 12.5),
                        ],
                    )
                ],
                {"_asr_provider": "parakeet", "_asr_native_word_timing": True},
            )
            planned = wm.text_source(review, parakeet_source)
            planned.segments[0].event_plan_key = "plan-1"
            planned.segments[0].translation = "你好，今天的世界。"
            planned.segments[0].split_status = "ok"
            planned.segments[0].split_events = [
                t.SplitEvent(None, None, "Hello world", "你好世界", "ev-1", (0, 11)),
                t.SplitEvent(None, None, "today.", "今天。", "ev-2", (11, 18)),
            ]

            cfg = ProjectConfig(root, {"MFA_WINDOW_PADDING": "0.25"})
            runtime = SimpleNamespace(version="3.4.2", work_directory=root / "mfa-work", profile="mfa-wsl-hf-g2p-v1")

            seen_frames: list[int] = []

            def failing_corpus(entries, *args, **kwargs):
                with wave.open(str(entries[0]["audio"]), "rb") as wf:
                    seen_frames.append(wf.getnframes())
                return {entries[0]["id"]: {"status": "unavailable", "reason": "simulated_mfa_fail", "words": []}}

            with patch.object(wm, "align_window_corpus", side_effect=failing_corpus), patch("sys.stderr", io.StringIO()):
                timed = wm.align_events(
                    planned, review, audio, runtime, cfg, ctx, source_transcript=parakeet_source
                )

            # 3.0s window + 0.25s padding on each side = 3.5s = 56000 frames
            self.assertEqual(seen_frames, [56000])
            # Tier-2 fallback preserved BOTH split events with Parakeet word timestamps!
            seg = timed.segments[0]
            self.assertEqual(seg.segment_timing["quality"], "asr_fallback")
            self.assertEqual(seg.word_timing["aligner"], "asr-word-fallback")
            self.assertEqual(len(seg.split_events), 2)
            self.assertAlmostEqual(seg.split_events[0].start, 10.1)
            self.assertAlmostEqual(seg.split_events[0].end, 11.4)
            self.assertAlmostEqual(seg.split_events[1].start, 11.6)
            self.assertAlmostEqual(seg.split_events[1].end, 12.5)
            self.assertTrue(t.source_events_are_valid(seg))


class NativeOnnxAndTwoStageWindowingTests(unittest.TestCase):
    def _write_tone_with_pause_wav(self, path: Path, total_seconds: float, pause_ranges: list[tuple[float, float]]) -> None:
        import array
        import math

        sr = 16000
        n = int(round(total_seconds * sr))
        samples = array.array("h", [0] * n)
        for i in range(n):
            sec = i / sr
            in_pause = any(a <= sec < b for a, b in pause_ranges)
            if not in_pause:
                samples[i] = int(12000 * math.sin(2.0 * math.pi * 440.0 * sec))
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(samples.tobytes())

    def test_plan_vad_rms_windows_skips_long_silence_and_splits_at_rms_trough(self):
        from subtitle_translation.asr.audio import plan_vad_rms_windows

        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "long.wav"
            # 0-10s pure silence (skipped by VAD), 10-70s continuous speech with quiet pause at 38.0-38.3s
            self._write_tone_with_pause_wav(wav_path, 70.0, [(0.0, 10.0), (38.0, 38.3)])
            windows = plan_vad_rms_windows(
                wav_path,
                [(10 * 16000, 70 * 16000)],
                target_seconds=25.0,
                max_seconds=42.0,
            )
            self.assertEqual(len(windows), 2)
            self.assertAlmostEqual(windows[0].start, 10.0, places=2)
            # Split should land inside the 38.0-38.3s quiet trough instead of hard-cutting at 38+ or 10+28
            self.assertGreaterEqual(windows[0].end, 37.9)
            self.assertLessEqual(windows[0].end, 38.4)
            self.assertEqual(windows[0].end_sample, windows[1].start_sample)
            self.assertAlmostEqual(windows[1].end, 70.0, places=2)

    def test_wsl_worker_subdivide_speech_regions_rms_avoids_mid_word_hard_cut(self):
        sr = 16000
        # 60s continuous speech with quiet pause at 31.0-31.3s
        n = 60 * sr
        mono = [0.5] * n
        for i in range(int(31.0 * sr), int(31.3 * sr)):
            mono[i] = 0.001
        regions = pw.subdivide_speech_regions_rms(mono, [(0, n)], sample_rate=sr, target_seconds=25.0, max_seconds=42.0)
        self.assertEqual(len(regions), 2)
        cut_s = regions[0][1] / sr
        self.assertGreaterEqual(cut_s, 30.95)
        self.assertLessEqual(cut_s, 31.35)

    def test_onnx_model_mapping_and_backend_fingerprint_isolation(self):
        self.assertEqual(pa.onnx_parakeet_model_name(pw.PARAKEET_V2_MODEL), pa.ONNX_PARAKEET_V2_MODEL)
        self.assertEqual(pa.onnx_parakeet_model_name(pw.PARAKEET_V3_MODEL), pa.ONNX_PARAKEET_V3_MODEL)
        onnx_cfg = ww.asr_worker_config_from_environment(
            {"ASR_ENGINE": "parakeet", "PARAKEET_BACKEND": "onnx", "WHISPER_DEVICE": "cpu"}
        )
        wsl_cfg = ww.asr_worker_config_from_environment(
            {"ASR_ENGINE": "parakeet", "PARAKEET_BACKEND": "wsl", "WHISPER_DEVICE": "cpu"}
        )
        qwen_cfg = ww.asr_worker_config_from_environment(
            {"ASR_ENGINE": "qwen_asr", "WHISPER_DEVICE": "cpu"}
        )
        self.assertNotEqual(onnx_cfg.options_dict(), wsl_cfg.options_dict())
        self.assertEqual(onnx_cfg.parakeet_backend, "onnx")
        self.assertEqual(wsl_cfg.parakeet_backend, "wsl")
        self.assertEqual(qwen_cfg.asr_engine, "qwen_asr")

    def test_transcribe_wav_with_parakeet_auto_retries_wsl_on_onnx_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "clip.wav"
            out = root / "clip.json"
            wav.write_bytes(b"wav")
            settings = pa.ParakeetSettings(engine="parakeet", backend="auto", model_selection="v2")
            with (
                patch.object(pa, "resolve_parakeet_backend", return_value="onnx"),
                patch.object(pa, "_transcribe_wav_with_parakeet_onnx", return_value=(False, "onnx err")) as onnx_mock,
                patch.object(pa, "_transcribe_wav_with_parakeet_wsl", return_value=(True, "")) as wsl_mock,
            ):
                ok, detail = pa.transcribe_wav_with_parakeet(
                    wav, out, model=pw.PARAKEET_V2_MODEL, language="en", settings=settings, project_dir=root
                )
            self.assertTrue(ok)
            self.assertEqual(detail, "")
            self.assertEqual(onnx_mock.call_count, 1)
            self.assertEqual(wsl_mock.call_count, 1)

    def test_harness_bundle_includes_proofread_prompt_and_anti_translationese_phase(self):
        from subtitle_translation.harness.bundle import prepare_job_bundle
        from subtitle_translation.source_review import SourceUnit

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "clip.json"
            src.write_text(json.dumps({"language": "en", "segments": []}), encoding="utf-8")
            job_dir = prepare_job_bundle(
                project_dir=root,
                source_json_path=src,
                source_units=[SourceUnit(1, "Intel 4004.", 0.0, 1.5, "parakeet:1")],
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=True,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="glossary rules",
                translate_prompt="translate rules",
                split_prompt="split rules",
                proofread_prompt="proofread chinese polish rules",
                metadata={"title": "Demo", "url": "", "description": "", "tags": []},
                chapters=[],
            )
            self.assertTrue((job_dir / "input" / "prompts" / "proofread_prompt.md").is_file())
            manifest = json.loads((job_dir / "job_manifest.json").read_text(encoding="utf-8"))
            self.assertIn("proofread", manifest["prompt_digests"])
            task_md = (job_dir / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("Phase 2.5", task_md)
            self.assertIn("proofread_prompt.md", task_md)
            self.assertIn("中文本位与去翻译腔硬红线", task_md)
            self.assertIn("Subagent Prompt Forwarding Rule", task_md)

    def test_gui_config_api_accepts_onnx_backend_qwen_and_codex_deepseek_harness(self):
        from subtitle_translation.gui.config_api import validate_env_updates

        errors = validate_env_updates(
            {
                "ASR_ENGINE": "qwen_asr",
                "PARAKEET_BACKEND": "onnx",
                "ASR_WINDOW_TARGET_SECONDS": "25",
                "PARAKEET_MAX_CHUNK_SECONDS": "42",
                "HARNESS_PROVIDER": "codex",
                "CODEX_SANDBOX_MODE": "workspace-write",
                "DSH_PERMISSION_MODE": "workspace-write",
            }
        )
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()

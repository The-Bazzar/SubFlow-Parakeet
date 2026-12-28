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

    def test_plan_windows_merges_tight_gap_sentences_and_adds_halo_at_forced_cuts(self):
        # 5 contiguous jump-cut sentences (0.000s gap): 3 fit inside a tight run, then a forced split
        # occurs when exceeding max_window_seconds, where both sides get 1-unit read-only halo context.
        items = [
            {"id": 1, "text": "One.", "decision": "keep", "source_refs": ["parakeet:1"], "input_range": [0.0, 22.0]},
            {"id": 2, "text": "Two.", "decision": "keep", "source_refs": ["parakeet:2"], "input_range": [22.0, 44.0]},
            {"id": 3, "text": "Three.", "decision": "keep", "source_refs": ["parakeet:3"], "input_range": [44.0, 66.0]},
            {"id": 4, "text": "Four.", "decision": "keep", "source_refs": ["parakeet:4"], "input_range": [66.0, 88.0]},
            # Real pause > 0.35s before sentence 5 -> separate window with NO halo across the pause
            {"id": 5, "text": "Five.", "decision": "keep", "source_refs": ["parakeet:5"], "input_range": [90.0, 95.0]},
        ]
        adopted, ranges = compose_adopted_text(items, "en")
        review = {
            "language": "en",
            "text": adopted,
            "text_sha256": text_sha256(adopted),
            "items": items,
            "source_map": ranges,
            "generation": "rev-tight",
        }
        src = t.Transcript("video.json", "en", [], {})
        planned = wm.text_source(review, src)

        windows = wm.plan_windows(
            review,
            planned.segments,
            100.0,
            padding_seconds=0.25,
            merge_tight_gap_seconds=0.35,
        )
        # Sentences 1+2 (44s) merged, sentences 3+4 (44s) merged, sentence 5 (5s after 2s pause) separate
        self.assertEqual(len(windows), 3)
        self.assertEqual(windows[0]["segments"], [1, 2])
        self.assertEqual(windows[1]["segments"], [3, 4])
        self.assertEqual(windows[2]["segments"], [5])

        # Tight forced cut between window 0 (end=44s) and window 1 (start=44s) MUST include 1-unit halo context!
        self.assertEqual(review["text"][slice(*windows[0]["source_range"])], "One. Two.")
        self.assertEqual(review["text"][slice(*windows[0]["align_source_range"])], "One. Two. Three.")
        self.assertEqual(review["text"][slice(*windows[1]["source_range"])], "Three. Four.")
        self.assertEqual(review["text"][slice(*windows[1]["align_source_range"])], "Two. Three. Four.")
        # Window 2 sits after a 2.0s real pause -> no halo, gets clean 0.25s audio padding on both sides
        self.assertEqual(windows[2]["align_source_range"], windows[2]["source_range"])
        self.assertEqual(windows[2]["start_sample"], round(89.75 * 16000))
        self.assertEqual(windows[2]["end_sample"], round(95.25 * 16000))

    def test_align_events_uses_merged_halo_windows_and_retries_failed_merged_window_individually(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "clip.wav"
            with wave.open(str(audio), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\0\0" * 16000 * 30)

            ctx = t.TranscriptContext.from_json(str(root / "clip.json"), source_lang="en", target_lang="zh")
            # Two jump-cut sentences (0.000s gap at t=5.0s) where true onset of "Second." is 4.85s (-150ms!)
            items = [
                {"id": 1, "text": "First.", "decision": "keep", "source_refs": ["parakeet:1"], "input_range": [1.0, 5.0]},
                {"id": 2, "text": "Second.", "decision": "keep", "source_refs": ["parakeet:2"], "input_range": [5.0, 8.0]},
                # Separate tight pair later at 15..22 where merged alignment fails once, then individual retry succeeds
                {"id": 3, "text": "Third.", "decision": "keep", "source_refs": ["parakeet:3"], "input_range": [15.0, 18.0]},
                {"id": 4, "text": "Fourth.", "decision": "keep", "source_refs": ["parakeet:4"], "input_range": [18.0, 22.0]},
            ]
            adopted, ranges = compose_adopted_text(items, "en")
            review = {
                "language": "en",
                "text": adopted,
                "text_sha256": text_sha256(adopted),
                "items": items,
                "source_map": ranges,
                "generation": "rev-merge-retry",
            }
            raw_source = t.Transcript(str(root / "clip.json"), "en", [], {})
            planned = wm.text_source(review, raw_source)
            for idx, seg in enumerate(planned.segments, 1):
                seg.event_plan_key = f"plan-{idx}"
                seg.translation = f"译文{idx}"
                seg.split_status = "unsplit"
                seg.split_events = [t.SplitEvent(None, None, seg.text, seg.translation, f"ev-{idx}", (0, len(seg.text)))]

            cfg = ProjectConfig(root, {"MFA_WINDOW_PADDING": "0.25"})
            runtime = SimpleNamespace(version="3.4.2", work_directory=root / "mfa-work", profile="mfa-wsl-hf-g2p-v1")

            corpus_calls: list[list[str]] = []

            def fake_corpus(entries, *args, **kwargs):
                corpus_calls.append([e["text"] for e in entries])
                out = {}
                for e in entries:
                    if e["text"] == "First. Second.":
                        # Window starts at 0.75s (1.0 - 0.25 padding); true "Second." starts at 4.85s (= 4.10s rel)
                        out[e["id"]] = {
                            "status": "available",
                            "words": [
                                {"word": "first", "start": 1.35, "end": 3.95},
                                {"word": "second", "start": 4.10, "end": 5.80},
                            ],
                        }
                    elif e["text"] == "Third. Fourth.":
                        # Simulate merged window failing MFA
                        out[e["id"]] = {"status": "unavailable", "reason": "simulated_merged_fail", "words": []}
                    elif e["text"] == "Third.":
                        out[e["id"]] = {
                            "status": "available",
                            "words": [{"word": "third", "start": 0.30, "end": 2.40}],
                        }
                    elif e["text"] == "Fourth.":
                        out[e["id"]] = {
                            "status": "available",
                            "words": [{"word": "fourth", "start": 0.20, "end": 3.10}],
                        }
                return out

            with patch.object(wm, "align_window_corpus", side_effect=fake_corpus), patch("sys.stderr", io.StringIO()):
                timed = wm.align_events(planned, review, audio, runtime, cfg, ctx)

            # Call 1 aligned the two merged windows; Call 2 retried failed "Third. Fourth." as individual segments
            self.assertEqual(len(corpus_calls), 2)
            self.assertEqual(corpus_calls[0], ["First. Second.", "Third. Fourth."])
            self.assertEqual(corpus_calls[1], ["Third.", "Fourth."])

            # Seg #2 recovered its true acoustic onset at 4.85s (before Parakeet's lagged 5.0s cut!)
            self.assertAlmostEqual(timed.segments[1].start, 4.85, places=2)
            self.assertEqual(timed.segments[1].segment_timing["quality"], "aligned")
            # Seg #3 and #4 both recovered cleanly via sub-window retry instead of falling back to coarse!
            self.assertEqual(timed.segments[2].segment_timing["quality"], "aligned")
            self.assertEqual(timed.segments[3].segment_timing["quality"], "aligned")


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

    def test_normalize_dedupes_cross_window_boundary_echo_without_touching_normal_restarts(self):
        from subtitle_translation.asr.normalize import normalize_source_results_to_transcript
        from subtitle_translation.asr.schema import SourceResult, WordTiming

        def _win(wid: str, start: float, end: float, text: str, words: list[tuple[str, float, float]]) -> SourceResult:
            return SourceResult(
                source_id=f"parakeet:{wid}",
                provider="parakeet",
                backend="onnx_asr",
                model="nemo-parakeet-tdt-0.6b-v2",
                runtime_version="0.10.2",
                input_id=wid,
                input_range={"start": start, "end": end},
                requested_language="en",
                native_language="en",
                text=text,
                native_segments=(),
                native_words=tuple(WordTiming(w, s, e) for w, s, e in words),
                timing_basis="native_words",
                status="ok",
            )

        results = [
            _win(
                "win_0001",
                0.0,
                5.0,
                "All of these kids were six years old.",
                [
                    ("All", 0.2, 0.5), ("of", 0.5, 0.7), ("these", 0.7, 1.0), ("kids", 1.0, 1.5),
                    ("were", 1.5, 2.0), ("six", 2.0, 2.6), ("years", 2.6, 3.3), ("old.", 3.3, 4.92),
                ],
            ),
            # Cross-window lowercase duplicate ("old") should be stripped and "and" capitalized.
            _win(
                "win_0002",
                5.0,
                10.0,
                "old and they were left wondering. He loaned it to an employee.",
                [
                    ("old", 5.02, 5.18), ("and", 5.18, 5.4), ("they", 5.4, 5.7), ("were", 5.7, 6.0),
                    ("left", 6.0, 6.4), ("wondering.", 6.4, 7.2),
                    ("He", 7.4, 7.7), ("loaned", 7.7, 8.2), ("it", 8.2, 8.4), ("to", 8.4, 8.7),
                    ("an", 8.7, 9.0), ("employee.", 9.0, 9.9),
                ],
            ),
            # Cross-window comma-followed duplicate ("Employee, and...") should be stripped.
            _win(
                "win_0003",
                10.0,
                15.0,
                "Employee, and this guy picked favorite topics.",
                [
                    ("Employee,", 10.05, 10.3), ("and", 10.3, 10.5), ("this", 10.5, 10.8), ("guy", 10.8, 11.2),
                    ("picked", 11.2, 12.0), ("favorite", 12.0, 13.2), ("topics.", 13.2, 14.9),
                ],
            ),
            # Legitimate capitalized sentence restart ("Topics include...") must NOT be stripped.
            _win(
                "win_0004",
                15.0,
                19.0,
                "Topics include ocean creatures.",
                [
                    ("Topics", 15.05, 15.8), ("include", 15.8, 16.6),
                    ("ocean", 16.6, 17.5), ("creatures.", 17.5, 18.8),
                ],
            ),
        ]

        tr = normalize_source_results_to_transcript(
            results,
            language="en",
            provider="parakeet",
            backend="onnx_asr",
            model="nemo-parakeet-tdt-0.6b-v2",
        )
        texts = [seg["text"] for seg in tr["segments"]]
        self.assertEqual(
            texts,
            [
                "All of these kids were six years old.",
                "And they were left wondering.",
                "He loaned it to an employee.",
                "And this guy picked favorite topics.",
                "Topics include ocean creatures.",
            ],
        )
        # Word-level alignment must stay consistent after stripping leading echo words.
        self.assertEqual(tr["segments"][1]["words"][0]["word"], "And")
        self.assertAlmostEqual(tr["segments"][1]["start"], 5.18, places=2)
        self.assertEqual(tr["segments"][3]["words"][0]["word"], "And")
        self.assertAlmostEqual(tr["segments"][3]["start"], 10.3, places=2)

    def test_wsl_hf_worker_writes_beam_config_and_passes_config_path(self):
        from subtitle_translation import mfa_wsl_hf_worker as worker

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_path = root / "w.wav"
            wav_path.write_bytes(b"RIFF")
            item_id = "a" * 64
            manifest_path = root / "manifest.json"
            manifest_path.write_text(
                json.dumps({"entries": [{"id": item_id, "audio": str(wav_path), "lab_text": "hello world"}]}),
                encoding="utf-8",
            )
            output_path = root / "out.json"
            captured: dict[str, object] = {}

            def fake_run(cmd, env=None, check=False):
                captured["cmd"] = list(cmd)
                cfg_idx = cmd.index("--config_path") + 1
                captured["config_yaml"] = Path(cmd[cfg_idx]).read_text(encoding="utf-8")
                return SimpleNamespace(returncode=0)

            fake_probe = {
                "ok": True,
                "mfa_version": "3.4.0",
                "praatio_version": "6.2.0",
                "mfa_bin": "/usr/bin/mfa",
                "model": {"model_id": "MontrealCorpusTools/english_mfa", "revision": "abc123", "ready": True},
                "environment_sha256": "e" * 64,
                "detail": None,
            }
            with patch.object(worker, "run_probe", return_value=fake_probe), \
                 patch.object(worker.subprocess, "run", side_effect=fake_run):
                rc = worker.run_align(
                    manifest_path=manifest_path,
                    output_path=output_path,
                    aligner_bin="/usr/bin/mfa",
                    model_id="MontrealCorpusTools/english_mfa",
                    dialect="english_us_mfa",
                    num_jobs=2,
                    use_g2p=True,
                    single_speaker=True,
                    beam=25,
                    retry_beam=100,
                )
            self.assertEqual(rc, 0)
            self.assertIn("--config_path", captured["cmd"])
            self.assertIn("beam: 25", str(captured["config_yaml"]))
            self.assertIn("retry_beam: 100", str(captured["config_yaml"]))


class ParakeetSubwordPunctuationTimingTests(unittest.TestCase):
    def test_trailing_exclamation_token_does_not_stretch_word_end(self):
        from subtitle_translation.asr.normalize import aggregate_subword_tokens_to_words

        words = aggregate_subword_tokens_to_words(
            [" Hello", "!", " Next"],
            [0.50, 3.40, 3.60],
            end_timestamps=[0.95, 3.60, 4.10],
        )
        self.assertEqual([w.word for w in words], ["Hello!", "Next"])
        self.assertAlmostEqual(words[0].start, 0.50)
        self.assertAlmostEqual(words[0].end, 0.95)
        self.assertAlmostEqual(words[1].start, 3.60)
        self.assertAlmostEqual(words[1].end, 4.10)

    def test_closing_quote_and_bracket_tokens_do_not_stretch_word_end(self):
        from subtitle_translation.asr.normalize import aggregate_subword_tokens_to_words

        quoted = aggregate_subword_tokens_to_words(
            [" Hello", "!", '"', " Next"],
            [0.50, 3.40, 3.50, 3.60],
            end_timestamps=[0.95, 3.50, 3.60, 4.10],
        )
        self.assertEqual([w.word for w in quoted], ['Hello!"', "Next"])
        self.assertAlmostEqual(quoted[0].start, 0.50)
        self.assertAlmostEqual(quoted[0].end, 0.95)

        parenthesized = aggregate_subword_tokens_to_words(
            [" (", "Hello", ")", " Next"],
            [0.42, 0.50, 3.40, 3.60],
            end_timestamps=[0.46, 0.95, 3.60, 4.10],
        )
        self.assertEqual([w.word for w in parenthesized], ["(Hello)", "Next"])
        self.assertAlmostEqual(parenthesized[0].start, 0.42)
        self.assertAlmostEqual(parenthesized[0].end, 0.95)

    def test_contraction_and_hyphen_lexical_continuations_preserve_true_end(self):
        from subtitle_translation.asr.normalize import aggregate_subword_tokens_to_words

        contraction = aggregate_subword_tokens_to_words(
            [" don", "'", "t"],
            [1.00, 1.22, 1.25],
            end_timestamps=[1.20, 1.25, 1.45],
        )
        self.assertEqual([w.word for w in contraction], ["don't"])
        self.assertAlmostEqual(contraction[0].start, 1.00)
        self.assertAlmostEqual(contraction[0].end, 1.45)

        hyphenated = aggregate_subword_tokens_to_words(
            [" well", "-", "known"],
            [2.00, 2.25, 2.30],
            end_timestamps=[2.22, 2.28, 2.70],
        )
        self.assertEqual([w.word for w in hyphenated], ["well-known"])
        self.assertAlmostEqual(hyphenated[0].start, 2.00)
        self.assertAlmostEqual(hyphenated[0].end, 2.70)

    def test_standalone_punctuation_token_keeps_own_timing(self):
        from subtitle_translation.asr.normalize import aggregate_subword_tokens_to_words

        words = aggregate_subword_tokens_to_words(
            [" Hello", " —", " Next"],
            [0.50, 1.50, 2.00],
            end_timestamps=[0.90, 1.65, 2.40],
        )
        self.assertEqual([w.word for w in words], ["Hello", "—", "Next"])
        self.assertAlmostEqual(words[1].start, 1.50)
        self.assertAlmostEqual(words[1].end, 1.65)


class ParakeetOnnxCudaVerificationTests(unittest.TestCase):
    @staticmethod
    def _make_fake_modules(
        *,
        available_providers: list[str],
        encoder_providers: list[str],
        decoder_providers: list[str],
        cuda_load_error: Exception | None = None,
    ):
        import types

        load_calls: list[dict[str, object]] = []

        class FakeSession:
            def __init__(self, provs: list[str]) -> None:
                self._provs = list(provs)

            def get_providers(self) -> list[str]:
                return list(self._provs)

        class FakeAdapter:
            def __init__(self, enc_provs: list[str], dec_provs: list[str]) -> None:
                self.asr = SimpleNamespace(
                    _encoder=FakeSession(enc_provs),
                    _decoder_joint=FakeSession(dec_provs),
                )

            def with_timestamps(self):
                return self

            def recognize(self, _audio_path: str):
                return SimpleNamespace(text="hello", tokens=[" hello"], timestamps=[0.1], end_timestamps=[0.5])

        fake_ort = types.ModuleType("onnxruntime")
        fake_ort.get_available_providers = lambda: list(available_providers)  # type: ignore[attr-defined]
        fake_ort.preload_dlls = lambda: None  # type: ignore[attr-defined]

        fake_onnx_asr = types.ModuleType("onnx_asr")

        def fake_load_model(model_name, **kwargs):
            load_calls.append({"model": model_name, **kwargs})
            req_provs = kwargs.get("providers") or []
            if cuda_load_error is not None and "CUDAExecutionProvider" in req_provs:
                raise cuda_load_error
            if "CUDAExecutionProvider" in req_provs:
                return FakeAdapter(encoder_providers, decoder_providers)
            return FakeAdapter(["CPUExecutionProvider"], ["CPUExecutionProvider"])

        fake_onnx_asr.load_model = fake_load_model  # type: ignore[attr-defined]
        return fake_ort, fake_onnx_asr, load_calls

    def test_subprocess_worker_silent_cpu_fallback_raises_on_explicit_cuda_and_warns_on_auto(self):
        import sys

        from subtitle_translation.asr import subprocess_worker as sw

        fake_ort, fake_onnx_asr, _calls = self._make_fake_modules(
            available_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            encoder_providers=["CPUExecutionProvider"],
            decoder_providers=["CPUExecutionProvider"],
        )
        with patch.dict(sys.modules, {"onnxruntime": fake_ort, "onnx_asr": fake_onnx_asr}):
            with self.assertRaises(RuntimeError) as ctx:
                sw.load_parakeet({"model": "nemo-parakeet-tdt-0.6b-v3", "device": "cuda"})
            self.assertIn("ASR_DEVICE=cpu", str(ctx.exception))
            self.assertIn("cudnn64_9.dll", str(ctx.exception))

            stderr_buf = io.StringIO()
            with patch("sys.stderr", stderr_buf):
                state = sw.load_parakeet({"model": "nemo-parakeet-tdt-0.6b-v3", "device": "auto"})
            self.assertEqual(state["effective_device"], "cpu")
            self.assertEqual(state["device"], "cpu")
            self.assertIn("CPUExecutionProvider", state["fallback_reason"])
            self.assertIn("WARNING:", stderr_buf.getvalue())

    def test_in_process_parakeet_backend_detects_silent_cpu_fallback_and_cuda_init_error(self):
        import sys

        from subtitle_translation.asr.backends import parakeet as pk_mod
        from subtitle_translation.asr.schema import AsrSettings

        fake_ort, fake_onnx_asr, _calls = self._make_fake_modules(
            available_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            encoder_providers=["CPUExecutionProvider"],
            decoder_providers=["CPUExecutionProvider"],
        )
        with (
            patch.dict(sys.modules, {"onnxruntime": fake_ort, "onnx_asr": fake_onnx_asr}),
            patch.object(pk_mod, "load_managed_provider_runtime", return_value=None),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                pk_mod.ParakeetBackend(AsrSettings(provider="parakeet", model="nemo-parakeet-tdt-0.6b-v3", device="cuda"))
            self.assertIn("ASR_DEVICE=cpu", str(ctx.exception))

            logged: list[tuple[str, str]] = []
            with patch.object(pk_mod, "log", side_effect=lambda lvl, msg: logged.append((lvl, msg))):
                backend = pk_mod.ParakeetBackend(
                    AsrSettings(provider="parakeet", model="nemo-parakeet-tdt-0.6b-v3", device="auto")
                )
            self.assertEqual(backend.effective_device, "cpu")
            self.assertTrue(bool(backend.fallback_reason))
            self.assertTrue(any(lvl == "WARNING" and "CPUExecutionProvider" in msg for lvl, msg in logged))

        # Also verify explicit CUDA error during load_model: raises on cuda, retries CPU on auto
        fake_ort2, fake_onnx_asr2, calls2 = self._make_fake_modules(
            available_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            encoder_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            decoder_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            cuda_load_error=RuntimeError("LoadLibrary failed for cudnn64_9.dll"),
        )
        with (
            patch.dict(sys.modules, {"onnxruntime": fake_ort2, "onnx_asr": fake_onnx_asr2}),
            patch.object(pk_mod, "load_managed_provider_runtime", return_value=None),
        ):
            with self.assertRaises(RuntimeError) as ctx2:
                pk_mod.ParakeetBackend(AsrSettings(provider="parakeet", model="nemo-parakeet-tdt-0.6b-v3", device="cuda"))
            self.assertIn("cudnn64_9.dll", str(ctx2.exception))

            logged2: list[tuple[str, str]] = []
            with patch.object(pk_mod, "log", side_effect=lambda lvl, msg: logged2.append((lvl, msg))):
                backend2 = pk_mod.ParakeetBackend(
                    AsrSettings(provider="parakeet", model="nemo-parakeet-tdt-0.6b-v3", device="auto")
                )
            self.assertEqual(backend2.effective_device, "cpu")
            self.assertIn("cudnn64_9.dll", backend2.fallback_reason)
            self.assertEqual(calls2[-1]["providers"], ["CPUExecutionProvider"])
            self.assertTrue(any(lvl == "WARNING" for lvl, _ in logged2))

    def test_parakeet_cuda_succeeds_when_all_sessions_run_on_cuda(self):
        import sys

        from subtitle_translation.asr import subprocess_worker as sw

        fake_ort, fake_onnx_asr, _calls = self._make_fake_modules(
            available_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            encoder_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            decoder_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
        )
        with patch.dict(sys.modules, {"onnxruntime": fake_ort, "onnx_asr": fake_onnx_asr}):
            state = sw.load_parakeet({"model": "nemo-parakeet-tdt-0.6b-v3", "device": "cuda"})
        self.assertEqual(state["effective_device"], "cuda")
        self.assertEqual(state["fallback_reason"], "")

    def test_partial_session_fallback_and_managed_subprocess_warning_propagation(self):
        import sys

        from subtitle_translation.asr import subprocess_worker as sw
        from subtitle_translation.asr.backends import parakeet as pk_mod
        from subtitle_translation.asr.schema import AsrSettings

        # Partial fallback: encoder on CUDA, decoder_joint silently dropped to CPU
        fake_ort, fake_onnx_asr, _calls = self._make_fake_modules(
            available_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            encoder_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            decoder_providers=["CPUExecutionProvider"],
        )
        with patch.dict(sys.modules, {"onnxruntime": fake_ort, "onnx_asr": fake_onnx_asr}):
            with self.assertRaises(RuntimeError) as ctx:
                sw.load_parakeet({"model": "nemo-parakeet-tdt-0.6b-v3", "device": "cuda"})
            self.assertIn("_decoder_joint", str(ctx.exception))

            with patch("sys.stderr", io.StringIO()):
                state = sw.load_parakeet({"model": "nemo-parakeet-tdt-0.6b-v3", "device": "auto"})
            self.assertEqual(state["effective_device"], "cpu")
            self.assertIn("_decoder_joint", state["fallback_reason"])

        # Managed subprocess path propagates effective_device and logs WARNING on fallback
        class FakeClient:
            def __init__(self, _cmd):
                self.started = False
                self.closed = False

            def start(self):
                self.started = True

            def request(self, _payload):
                return {
                    "ok": True,
                    "runtime_version": "0.13.0",
                    "effective_device": "cpu",
                    "fallback_reason": "ONNX Runtime silently fell back to CPUExecutionProvider",
                    "session_providers": {"_encoder": ["CPUExecutionProvider"]},
                }

            def close(self):
                self.closed = True

        fake_managed = SimpleNamespace(python_command=("python",), package_version="0.13.0")
        logged: list[tuple[str, str]] = []
        with (
            patch.object(pk_mod, "load_managed_provider_runtime", return_value=fake_managed),
            patch.object(pk_mod, "SubprocessAsrClient", FakeClient),
            patch.object(pk_mod, "log", side_effect=lambda lvl, msg: logged.append((lvl, msg))),
        ):
            backend = pk_mod.ParakeetBackend(
                AsrSettings(provider="parakeet", model="nemo-parakeet-tdt-0.6b-v3", device="auto")
            )
        self.assertEqual(backend.effective_device, "cpu")
        self.assertIn("CPUExecutionProvider", backend.fallback_reason)
        self.assertEqual(backend.session_providers, {"_encoder": ["CPUExecutionProvider"]})
        self.assertTrue(any(lvl == "WARNING" and "CPUExecutionProvider" in msg for lvl, msg in logged))


if __name__ == "__main__":
    unittest.main()

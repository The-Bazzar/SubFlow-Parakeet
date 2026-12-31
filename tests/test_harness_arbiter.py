import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import translate_srt as t
from subtitle_translation import cli
from subtitle_translation.chapters import Chapter
from subtitle_translation.harness.arbiter import (
    extract_part_tail_context,
    import_verified_bundle,
    lint_bundle_deliverables,
    run_commit_review,
    run_verify_bundle,
    write_translated_metadata,
)
from subtitle_translation.harness.bundle import (
    DEFAULT_SENTENCE_PART_SIZE,
    prepare_job_bundle,
    verify_input_integrity,
)
from subtitle_translation.source_review import SourceUnit, load_review


def _write_sample_whisper_json(directory: Path) -> Path:
    path = directory / "sample.json"
    payload = {
        "language": "en",
        "segments": [
            {
                "start": 0.0,
                "end": 3.5,
                "text": "Welcome back to Pie thon pep eight.",
                "words": [
                    {"word": "Welcome", "start": 0.0, "end": 0.5},
                    {"word": "back", "start": 0.5, "end": 0.9},
                    {"word": "to", "start": 0.9, "end": 1.1},
                    {"word": "Pie", "start": 1.1, "end": 1.6},
                    {"word": "thon", "start": 1.6, "end": 2.0},
                    {"word": "pep", "start": 2.0, "end": 2.6},
                    {"word": "eight.", "start": 2.6, "end": 3.5},
                ],
            },
            {
                "start": 3.6,
                "end": 7.2,
                "text": "It defines the official style guide for Python code.",
                "words": [
                    {"word": "It", "start": 3.6, "end": 3.9},
                    {"word": "defines", "start": 3.9, "end": 4.4},
                    {"word": "the", "start": 4.4, "end": 4.6},
                    {"word": "official", "start": 4.6, "end": 5.2},
                    {"word": "style", "start": 5.2, "end": 5.7},
                    {"word": "guide", "start": 5.7, "end": 6.1},
                    {"word": "for", "start": 6.1, "end": 6.3},
                    {"word": "Python", "start": 6.3, "end": 6.8},
                    {"word": "code.", "start": 6.8, "end": 7.2},
                ],
            },
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class HarnessArbiterTests(unittest.TestCase):
    def _create_bundle(self, directory: Path, *, mfa_enabled: bool = True, split_enabled: bool = True, part_size: int = 1):
        source_path = _write_sample_whisper_json(directory)
        source = t.load_transcript(str(source_path))
        units = [
            SourceUnit(id=s.index, text=s.text, start=s.start, end=s.end, source_id=f"whisperx:{s.index}")
            for s in source.segments
        ]
        chapters = [Chapter(id=1, start_time=0.0, title="Intro"), Chapter(id=2, start_time=65.9, title="Style Guide")]
        job_dir = prepare_job_bundle(
            project_dir=directory,
            source_json_path=source_path,
            source_units=units,
            source_lang_code="en",
            target_lang_code="zh",
            source_lang_name="English",
            target_lang_name="Chinese",
            mfa_enabled=mfa_enabled,
            split_enabled=split_enabled,
            skip_knowledge=False,
            glossary_prompt="Build glossary.",
            translate_prompt="Translate subtitles.",
            split_prompt="Split naturally.",
            metadata={"title": "PEP 8 Guide", "url": "https://example.com/v", "description": "About PEP 8", "tags": ["python"]},
            chapters=chapters,
            sentence_part_size=part_size,
        )
        return source_path, source, chapters, job_dir

    def test_bundle_hides_timestamps_and_detects_input_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, job_dir = self._create_bundle(Path(tmp))
            raw_asr = json.loads((job_dir / "input" / "raw_asr.json").read_text(encoding="utf-8"))
            self.assertEqual(set(raw_asr["units"][0]), {"id", "text"})
            meta = json.loads((job_dir / "input" / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["chapters"], [{"id": 1, "title": "Intro"}, {"id": 2, "title": "Style Guide"}])

            verify_input_integrity(job_dir)
            (job_dir / "input" / "raw_asr.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_input_integrity(job_dir)

    def test_commit_review_rejects_local_edit_violation_and_fallback_glossary(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, job_dir = self._create_bundle(Path(tmp))
            (job_dir / "out" / "glossary.md").write_text(f"{t.GLOSSARY_FALLBACK_MARKER}\n## fallback", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(
                json.dumps(
                    {
                        "edits": [
                            {
                                "id": 1,
                                "en": "pep eight Pie thon Welcome back to.",
                                "basis": "readability",
                                "reason": "reordered",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            report = run_commit_review(job_dir)
            self.assertFalse(report["ok"])
            codes = {e["code"] for e in report["errors"]}
            self.assertIn("fallback_glossary", codes)
            self.assertIn("review_validation_failed", codes)

    def test_full_two_gate_roundtrip_and_import_to_pending_mfa_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path, source, chapters, job_dir = self._create_bundle(root, mfa_enabled=True, split_enabled=True, part_size=1)
            (job_dir / "out" / "glossary.md").write_text("# Glossary\n- PEP 8: Python 官方风格指南\n", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(
                json.dumps(
                    {
                        "edits": [
                            {
                                "id": 1,
                                "en": "Welcome back to Python PEP 8.",
                                "basis": "context",
                                "reason": "Fix ASR homophone Pie thon pep eight -> Python PEP 8",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                exit_code = cli.main(["_harness-tool", "commit-review", "--job-dir", str(job_dir)])
            self.assertEqual(exit_code, 0)
            commit_out = json.loads(stdout.getvalue())
            self.assertTrue(commit_out["ok"])
            self.assertEqual(commit_out["sentence_count"], 2)
            self.assertEqual(len(commit_out["parts"]), 2)

            # Part 1 and Part 2 outputs
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 1,
                                "zh": "欢迎回到 Python PEP 8",
                                "source_parts": ["Welcome back to", "Python PEP 8."],
                                "target_parts": ["欢迎回到", "Python PEP 8"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (job_dir / "out" / "subtitles_part_002.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 2,
                                "zh": "它定义了 Python 代码的官方风格指南",
                                "source_parts": ["It defines the official style guide", "for Python code."],
                                "target_parts": ["它定义了官方风格指南", "适用于 Python 代码"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (job_dir / "out" / "metadata.json").write_text(
                json.dumps(
                    {
                        "title": "PEP 8 指南",
                        "description": "关于 PEP 8",
                        "tags": ["Python"],
                        "chapters": [{"id": 1, "title": "简介"}, {"id": 2, "title": "风格指南"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            stdout2 = io.StringIO()
            with contextlib.redirect_stdout(stdout2):
                verify_code = cli.main(["_harness-tool", "verify-bundle", "--job-dir", str(job_dir)])
            self.assertEqual(verify_code, 0)
            verify_out = json.loads(stdout2.getvalue())
            self.assertTrue(verify_out["ok"])
            self.assertEqual(verify_out["event_count"], 4)

            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            imported = import_verified_bundle(
                job_dir,
                source,
                ctx,
                {"backend": "harness", "provider": "antigravity", "model": "gemini-4-neon-high"},
            )
            self.assertTrue(imported.text_checkpoint.is_file())
            self.assertEqual(len(imported.transcript.segments), 2)
            self.assertEqual(imported.transcript.segments[0].text, "Welcome back to Python PEP 8.")
            self.assertEqual(imported.transcript.segments[0].split_status, t.SplitStatus.OK)
            for seg in imported.transcript.segments:
                self.assertEqual(seg.segment_timing["quality"], "pending")
                self.assertTrue(seg.translation_key)
                self.assertTrue(seg.event_plan_key)
                for ev in seg.split_events:
                    self.assertIsNone(ev.start)
                    self.assertIsNone(ev.end)
                    self.assertEqual(len(ev.id), 24)
            # Immutable source_review pointer is published and valid.
            self.assertIsNotNone(imported.review)
            pointer = root / "sample.source_review.json"
            self.assertTrue(pointer.is_file())
            loaded_review = load_review(
                pointer,
                imported.review["input_sha256"],
                Path(ctx.glossary).read_text(encoding="utf-8"),
                [
                    SourceUnit(id=s.index, text=s.text, start=s.start, end=s.end, source_id=f"whisperx:{s.index}")
                    for s in source.segments
                ],
            )
            self.assertIsNotNone(loaded_review)

            # Metadata output uses floored original chapter timestamps (65.9 -> 00:01:05).
            desc_path = write_translated_metadata(ctx, imported.translated_metadata, chapters)
            self.assertIsNotNone(desc_path)
            desc_content = Path(desc_path).read_text(encoding="utf-8")
            self.assertIn("00:00:00 简介", desc_content)
            self.assertIn("00:01:05 风格指南", desc_content)

    def test_verify_bundle_catches_source_span_mismatch_and_glossary_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, job_dir = self._create_bundle(Path(tmp), mfa_enabled=True, split_enabled=True, part_size=10)
            (job_dir / "out" / "glossary.md").write_text("# Glossary\n- PEP 8: PEP 8\n", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
            self.assertTrue(run_commit_review(job_dir)["ok"])

            # Bad source_parts (skips a word) and placeholder translation
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 1,
                                "zh": "欢迎回来",
                                "source_parts": ["Welcome", "pep eight."],
                                "target_parts": ["欢迎", "pep 8"],
                            },
                            {
                                "id": 2,
                                "zh": "TODO",
                                "source_parts": ["It defines the official style guide for Python code."],
                                "target_parts": ["..."],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (job_dir / "out" / "metadata.json").write_text(
                json.dumps({"title": "T", "description": "D", "tags": [], "chapters": [{"id": 1, "title": "A"}]}),
                encoding="utf-8",
            )
            report = run_verify_bundle(job_dir)
            self.assertFalse(report["ok"])
            codes = {e["code"] for e in report["errors"]}
            self.assertIn("source_range_error", codes)
            self.assertIn("placeholder_translation", codes)
            self.assertIn("missing_chapter_ids", codes)

            # Mutating glossary after commit-review must also be caught.
            (job_dir / "out" / "glossary.md").write_text("# Glossary changed", encoding="utf-8")
            drift = run_verify_bundle(job_dir)
            self.assertFalse(drift["ok"])
            self.assertIn("glossary_changed_after_commit", {e["code"] for e in drift["errors"]})

    def test_commit_review_reports_english_source_lint_warnings_and_clears_when_fixed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path = root / "noisy.json"
            noisy_segments = [
                {"start": 0.0, "end": 2.0, "text": "I think at this point, Most people saw it."},
                {"start": 2.0, "end": 4.0, "text": "let alone posted on r slash anti-work."},
                {"start": 4.0, "end": 6.0, "text": "I am kind of of the opinion."},
            ]
            source_path.write_text(json.dumps({"language": "en", "segments": noisy_segments}), encoding="utf-8")
            source = t.load_transcript(str(source_path))
            units = [
                SourceUnit(id=s.index, text=s.text, start=s.start, end=s.end, source_id=f"parakeet:{s.index}")
                for s in source.segments
            ]
            job_dir = prepare_job_bundle(
                project_dir=root,
                source_json_path=source_path,
                source_units=units,
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=True,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="Glossary.",
                translate_prompt="Translate.",
                split_prompt="Split.",
                proofread_prompt="Proofread.",
                metadata={"title": "Noisy", "url": "", "description": "", "tags": []},
                chapters=[],
            )
            task_md = (job_dir / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("source_lint_warnings", task_md)
            self.assertIn("display_source_parts", task_md)

            (job_dir / "out" / "glossary.md").write_text("# Glossary\n- r/antiwork: r/antiwork\n", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
            report = run_commit_review(job_dir)
            self.assertTrue(report["ok"])
            warnings = report.get("source_lint_warnings") or []
            codes = {w["code"] for w in warnings}
            self.assertIn("mid_sentence_cap_after_comma", codes)
            self.assertIn("lowercase_start", codes)
            self.assertIn("spoken_symbol_form", codes)
            self.assertIn("duplicate_adjacent_word", codes)

            # Fix the ASR punctuation, capitalization, and accidental duplicate word
            (job_dir / "out" / "source_review.json").write_text(
                json.dumps(
                    {
                        "edits": [
                            {
                                "id": 1,
                                "en": "I think at this point, most people saw it,",
                                "basis": "readability",
                                "reason": "Fix mid-sentence cap after comma and connect fragment",
                            },
                            {
                                "id": 2,
                                "en": "let alone posted on r/antiwork.",
                                "basis": "context",
                                "reason": "Normalize spoken subreddit notation",
                            },
                            {
                                "id": 3,
                                "en": "I am kind of the opinion.",
                                "basis": "readability",
                                "reason": "Remove accidental ASR duplicate 'of'",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            clean_report = run_commit_review(job_dir)
            self.assertTrue(clean_report["ok"])
            self.assertEqual(clean_report.get("source_lint_warnings", []), [])

    def test_display_source_parts_validates_preserves_mfa_source_and_exports_cleaned_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path = root / "clip.json"
            source_path.write_text(
                json.dumps(
                    {
                        "language": "en",
                        "segments": [
                            {
                                "start": 0.0,
                                "end": 4.0,
                                "text": "He posted on r slash anti-work and left.",
                                "words": [
                                    {"word": "He", "start": 0.0, "end": 0.3},
                                    {"word": "posted", "start": 0.3, "end": 0.8},
                                    {"word": "on", "start": 0.8, "end": 1.0},
                                    {"word": "r", "start": 1.0, "end": 1.2},
                                    {"word": "slash", "start": 1.2, "end": 1.6},
                                    {"word": "anti-work", "start": 1.6, "end": 2.4},
                                    {"word": "and", "start": 2.4, "end": 2.7},
                                    {"word": "left.", "start": 2.7, "end": 3.8},
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            source = t.load_transcript(str(source_path))
            units = [SourceUnit(id=1, text=source.segments[0].text, start=0.0, end=4.0, source_id="parakeet:1")]
            job_dir = prepare_job_bundle(
                project_dir=root,
                source_json_path=source_path,
                source_units=units,
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=False,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="Glossary.",
                translate_prompt="Translate.",
                split_prompt="Split.",
                metadata={"title": "Demo", "url": "", "description": "", "tags": []},
                chapters=[],
            )
            (job_dir / "out" / "glossary.md").write_text("# Glossary\n- r/antiwork: r/antiwork\n", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
            self.assertTrue(run_commit_review(job_dir)["ok"])

            # Invalid display_source_parts length must be rejected by verify-bundle
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 1,
                                "zh": "他在 r/antiwork 发了帖就走了",
                                "source_parts": ["He posted on r slash anti-work", "and left."],
                                "display_source_parts": ["He posted on r/antiwork"],
                                "target_parts": ["他在 r/antiwork 发了帖", "然后就走了"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            bad = run_verify_bundle(job_dir)
            self.assertFalse(bad["ok"])
            self.assertIn("invalid_display_source", {e["code"] for e in bad["errors"]})

            # Valid display_source_parts passes verify-bundle and exports cleaned English while preserving raw en for timing
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 1,
                                "zh": "他在 r/antiwork 发了帖就走了",
                                "source_parts": ["He posted on r slash anti-work", "and left."],
                                "display_source_parts": ["He posted on r/antiwork", "and left."],
                                "target_parts": ["他在 r/antiwork 发了帖", "然后就走了"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            ok_rep = run_verify_bundle(job_dir)
            self.assertTrue(ok_rep["ok"])

            ctx = t.TranscriptContext.from_json(str(source_path), "", "en", "zh")
            imported = import_verified_bundle(job_dir, source, ctx, {"backend": "harness", "provider": "antigravity"})
            seg = imported.transcript.segments[0]
            self.assertEqual(seg.split_events[0].en, "He posted on r slash anti-work")
            self.assertEqual(seg.split_events[0].display_en, "He posted on r/antiwork")
            # Second event is identical to raw en -> display_en omitted cleanly
            self.assertEqual(seg.split_events[1].display_en, "")
            self.assertTrue(t.source_events_are_valid(seg))

            # Roundtrip JSON serialization preserves display_en only where set
            dumped = seg.split_events[0].to_json()
            self.assertEqual(dumped["display_en"], "He posted on r/antiwork")
            self.assertNotIn("display_en", seg.split_events[1].to_json())
            self.assertEqual(t.SplitEvent.from_json(dumped).display_en, "He posted on r/antiwork")

            # Exported ASS and SRT show cleaned display_en!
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
            t.export_subtitles(imported.transcript, ctx, str(template), env={"SUBTITLE_ZH_PUNCTUATION": "1"})
            bilingual_ass = Path(ctx.bilingual_ass).read_text(encoding="utf-8")
            source_ass = Path(ctx.source_ass).read_text(encoding="utf-8")
            source_srt = Path(ctx.split_source_srt).read_text(encoding="utf-8")
            self.assertIn("He posted on r/antiwork", bilingual_ass)
            self.assertNotIn("r slash anti-work", bilingual_ass)
            self.assertIn("He posted on r/antiwork", source_ass)
            self.assertIn("He posted on r/antiwork", source_srt)

    def test_verify_bundle_emits_non_blocking_quality_warnings_and_clears_when_fixed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path = root / "clip.json"
            source_path.write_text(
                json.dumps(
                    {
                        "language": "en",
                        "segments": [
                            {
                                "start": 0.0,
                                "end": 5.0,
                                "text": 'Well, Most people posted on r slash anti-work about the the "quote.',
                                "words": [],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            units = [
                SourceUnit(
                    id=1,
                    text='Well, Most people posted on r slash anti-work about the the "quote.',
                    start=0.0,
                    end=5.0,
                    source_id="parakeet:1",
                )
            ]
            job_dir = prepare_job_bundle(
                project_dir=root,
                source_json_path=source_path,
                source_units=units,
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=True,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="Glossary.",
                translate_prompt="Translate.",
                split_prompt="Split.",
                metadata={"title": "Demo", "url": "", "description": "", "tags": []},
                chapters=[],
            )
            (job_dir / "out" / "glossary.md").write_text("# Glossary\n- r/antiwork: r/antiwork\n", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
            self.assertTrue(run_commit_review(job_dir)["ok"])

            # Uncleaned display + unbalanced/double corner brackets + trailing punctuation + very long Chinese event -> ok=True with warnings
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 1,
                                "zh": "「大多数人在 r/antiwork 发了关于『那句引语』的超级长而且没有闭合括号的一整句话用来测试超长分屏告警。",
                                "source_parts": ['Well, Most people posted on r slash anti-work about the the "quote.'],
                                "target_parts": ["「大多数人在 r/antiwork 发了关于『那句引语』的超级长而且没有闭合括号的一整句话用来测试超长分屏告警。"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            warned = run_verify_bundle(job_dir)
            self.assertTrue(warned["ok"])
            codes = {w["code"] for w in warned.get("quality_warnings", [])}
            self.assertIn("spoken_symbol_in_display", codes)
            self.assertIn("duplicate_word_in_display", codes)
            self.assertIn("mid_sentence_cap_in_display", codes)
            self.assertIn("unbalanced_quotes_in_display", codes)
            self.assertIn("unbalanced_zh_brackets", codes)
            self.assertIn("double_corner_brackets_in_zh", codes)
            self.assertIn("trailing_zh_punctuation", codes)
            self.assertIn("overlong_target_event", codes)

            # Fix via display_source_parts + balanced concise Chinese -> zero quality_warnings
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": 1,
                                "zh": "「大多数人在 r/antiwork 发了那句引语」。",
                                "source_parts": ['Well, Most people posted on r slash anti-work about the the "quote.'],
                                "display_source_parts": ['Well, most people posted on r/antiwork about the "quote."'],
                                "target_parts": ["「大多数人在 r/antiwork 发了那句引语」"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            clean = run_verify_bundle(job_dir)
            self.assertTrue(clean["ok"])
            self.assertNotIn("quality_warnings", clean)

            # Verify single-part import preserves clean target_parts[0] rather than overwriting with prose zh
            ctx = t.TranscriptContext.from_json(str(source_path), source_lang="en", target_lang="zh")
            imported = import_verified_bundle(
                job_dir,
                t.load_transcript(str(source_path)),
                ctx,
                {"provider": "deepseek", "model": "deepseek-v4-pro"},
            )
            self.assertEqual(imported.transcript.segments[0].split_events[0].zh, "「大多数人在 r/antiwork 发了那句引语」")

    def test_zh_em_dash_lint_and_prompt_freshness_defaults(self):
        self.assertEqual(DEFAULT_SENTENCE_PART_SIZE, 40)

        # Single legitimate abrupt interruption does not trigger em-dash warnings.
        single_cut = lint_bundle_deliverables(
            {
                1: {
                    "whole": "等一下——你刚才说什么",
                    "source_parts": ["Wait—what did you just say?"],
                    "target_parts": ["等一下——你刚才说什么"],
                }
            },
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual([w["code"] for w in single_cut], [])

        # Paired parenthetical em-dashes in one sentence trigger paired_em_dash_in_zh.
        paired = lint_bundle_deliverables(
            {
                1: {
                    "whole": "这件事——说实话——挺离谱的",
                    "source_parts": ["This thing, honestly, is pretty absurd."],
                    "target_parts": ["这件事——说实话——挺离谱的"],
                }
            },
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertIn("paired_em_dash_in_zh", {w["code"] for w in paired})

        # Excessive bundle-wide em-dash density (>=10 sentences, >=4 and >=8%) triggers excessive_em_dash_in_zh.
        many_rows = {}
        for sid in range(1, 13):
            zh_line = f"第{sid}句——硬塞破折号" if sid <= 4 else f"第{sid}句正常表达"
            many_rows[sid] = {
                "whole": zh_line,
                "source_parts": [f"Sentence {sid}."],
                "target_parts": [zh_line],
            }
        excessive = lint_bundle_deliverables(
            many_rows,
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertIn("excessive_em_dash_in_zh", {w["code"] for w in excessive})

        # TASK.md includes periodic prompt refresh, small-word/imagery guard, and anti-anchoring rewrite.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path = _write_sample_whisper_json(root)
            units = [SourceUnit(id=1, start=0.0, end=2.0, text="Hello world.", source_id="parakeet:1")]
            job_dir = prepare_job_bundle(
                project_dir=root,
                source_json_path=source_path,
                source_units=units,
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=True,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="Glossary.",
                translate_prompt="Translate.",
                split_prompt="Split.",
                proofread_prompt="Proofread.",
                metadata={"title": "Demo", "url": "", "description": "", "tags": []},
                chapters=[],
            )
            task_text = (job_dir / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("every 3 parts", task_text)
            self.assertIn("do not patch word-by-word on top of the draft", task_text)
            self.assertIn("严控破折号", task_text)
            self.assertIn("盘古空格", task_text)
            self.assertIn("12–20 字", task_text)
            self.assertIn("40–70 字符", task_text)

    def test_zh_quote_comma_and_26_char_lint_thresholds(self):
        # Mid-cue English-style comma inside closing Chinese corner quote triggers warning.
        mid_quote = lint_bundle_deliverables(
            {
                1: {
                    "whole": "「话虽如此，」他说",
                    "source_parts": ["Still, he said,"],
                    "target_parts": ["「话虽如此，」他说"],
                }
            },
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual([w["code"] for w in mid_quote], ["english_style_quote_comma_in_zh"])

        # Natural Chinese dialogue punctuation without comma before 」 passes cleanly.
        clean_quote = lint_bundle_deliverables(
            {
                1: {
                    "whole": "「话虽如此」他说",
                    "source_parts": ["Still, he said,"],
                    "target_parts": ["「话虽如此」他说"],
                }
            },
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual(clean_quote, [])

        # Trailing comma before closing quote at end of cue triggers only trailing_zh_punctuation (no duplicate).
        trailing_quote = lint_bundle_deliverables(
            {
                1: {
                    "whole": "「话虽如此，」",
                    "source_parts": ["Still,"],
                    "target_parts": ["「话虽如此，」"],
                }
            },
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual([w["code"] for w in trailing_quote], ["trailing_zh_punctuation"])

        # 27 compact chars now triggers overlong_target_event (threshold 26), while 26 passes.
        over_26 = "这是一条刻意拉到二十七个汉字长度的单屏中文测试字幕样例"
        self.assertEqual(len(over_26), 27)
        over_warn = lint_bundle_deliverables(
            {1: {"whole": over_26, "source_parts": ["Long line."], "target_parts": [over_26]}},
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual([w["code"] for w in over_warn], ["overlong_target_event"])

        exact_26 = over_26[:26]
        ok_26 = lint_bundle_deliverables(
            {1: {"whole": exact_26, "source_parts": ["Line."], "target_parts": [exact_26]}},
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual(ok_26, [])

        # English source span > 90 chars triggers overlong_en_event even when Chinese is concise.
        en_91 = "But then most of the guests seemed to have been other wealthy people and foreign dignitaries"
        self.assertGreater(len(en_91), 90)
        en_warn = lint_bundle_deliverables(
            {1: {"whole": "其余宾客多为达官显贵和外国使节", "source_parts": [en_91], "target_parts": ["其余宾客多为达官显贵和外国使节"]}},
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual([w["code"] for w in en_warn], ["overlong_en_event"])

        en_ok = "But then most of the guests seemed to be wealthy nobles and foreign dignitaries."
        self.assertLessEqual(len(en_ok), 90)
        en_clean = lint_bundle_deliverables(
            {1: {"whole": "其余宾客多为达官显贵和外国使节", "source_parts": [en_ok], "target_parts": ["其余宾客多为达官显贵和外国使节"]}},
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual(en_clean, [])

    def test_compact_subtitle_schema_partial_batch_verify_and_tail_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path = root / "sample.json"
            source_path.write_text(
                json.dumps(
                    {
                        "language": "en",
                        "segments": [
                            {"start": 0.0, "end": 1.5, "text": "Hello world.", "words": [{"word": "Hello", "start": 0.0, "end": 0.7}, {"word": "world.", "start": 0.7, "end": 1.5}]},
                            {"start": 1.6, "end": 4.2, "text": "It is cool, and it works fast.", "words": [{"word": "It", "start": 1.6, "end": 1.8}, {"word": "is", "start": 1.8, "end": 2.0}, {"word": "cool,", "start": 2.0, "end": 2.4}, {"word": "and", "start": 2.5, "end": 2.7}, {"word": "it", "start": 2.7, "end": 2.9}, {"word": "works", "start": 2.9, "end": 3.4}, {"word": "fast.", "start": 3.4, "end": 4.2}]},
                            {"start": 4.5, "end": 6.0, "text": "See you next time.", "words": [{"word": "See", "start": 4.5, "end": 4.8}, {"word": "you", "start": 4.8, "end": 5.1}, {"word": "next", "start": 5.1, "end": 5.5}, {"word": "time.", "start": 5.5, "end": 6.0}]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            units = [
                SourceUnit(id=1, start=0.0, end=1.5, text="Hello world.", source_id="parakeet:1"),
                SourceUnit(id=2, start=1.6, end=4.2, text="It is cool, and it works fast.", source_id="parakeet:2"),
                SourceUnit(id=3, start=4.5, end=6.0, text="See you next time.", source_id="parakeet:3"),
            ]
            job_dir = prepare_job_bundle(
                project_dir=root,
                source_json_path=source_path,
                source_units=units,
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=True,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="Glossary.",
                translate_prompt="Translate.",
                split_prompt="Split.",
                proofread_prompt="Proofread.",
                proofread_enabled=False,
                sentence_part_size=2,
                metadata={"title": "Demo", "url": "", "description": "desc", "tags": []},
                chapters=[],
            )
            task_text = (job_dir / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("PROOFREAD=0", task_text)
            self.assertIn("Do NOT blindly re-read or `edit_file` every completed part file", task_text)
            self.assertIn("unsplit shorthand", task_text)

            (job_dir / "out" / "glossary.md").write_text("# Glossary\n- Demo: 示例\n", encoding="utf-8")
            (job_dir / "out" / "source_review.json").write_text(json.dumps({"edits": []}), encoding="utf-8")
            commit = run_commit_review(job_dir)
            self.assertTrue(commit["ok"])
            self.assertEqual(len(commit["parts"]), 2)

            # Part 1 uses compact zero-redundancy schema:
            # - id=1: unsplit shorthand without source_parts/target_parts + display_source
            # - id=2: split without redundant "zh"
            (job_dir / "out" / "subtitles_part_001.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {"id": 1, "zh": "你好世界", "display_source": "Hello, world!"},
                            {
                                "id": 2,
                                "source_parts": ["It is cool,", "and it works fast."],
                                "target_parts": ["这玩意很酷", "而且跑得飞快"],
                            },
                        ]
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            # Partial batch verify succeeds for part 1 even though part 2 and metadata.json do not exist yet!
            part1_report = run_verify_bundle(job_dir, parts="1")
            self.assertTrue(part1_report["ok"], part1_report)
            self.assertTrue(part1_report["partial"])
            self.assertEqual(part1_report["parts_checked"], [1])
            self.assertEqual(part1_report["sentence_count"], 2)
            self.assertEqual(part1_report["event_count"], 3)

            # Tail context extraction pulls compact entries AND source text cleanly for the next batch session
            tail = extract_part_tail_context(job_dir, "out/subtitles_part_001.json", max_items=2)
            self.assertEqual(len(tail), 2)
            self.assertEqual(tail[0]["id"], 1)
            self.assertEqual(tail[0]["source"], "Hello world.")
            self.assertEqual(tail[0]["translation"], "你好世界")
            self.assertEqual(tail[1]["source"], "It is cool, and it works fast.")
            self.assertEqual(tail[1]["translation"], "这玩意很酷 / 而且跑得飞快")

            # Multi-part target_parts missing source_parts must still fail cleanly
            (job_dir / "out" / "subtitles_part_002.json").write_text(
                json.dumps({"items": [{"id": 3, "target_parts": ["下期", "再见"]}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            bad_part2 = run_verify_bundle(job_dir, parts="2")
            self.assertFalse(bad_part2["ok"])
            self.assertEqual(bad_part2["errors"][0]["code"], "invalid_split")

            # Single-element target_parts omitting source_parts & zh succeeds + full bundle imports derived whole
            (job_dir / "out" / "subtitles_part_002.json").write_text(
                json.dumps({"items": [{"id": 3, "target_parts": ["我们下期再见"]}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (job_dir / "out" / "metadata.json").write_text(
                json.dumps({"title": "示例", "description": "简介", "tags": [], "chapters": []}, ensure_ascii=False),
                encoding="utf-8",
            )
            full_report = run_verify_bundle(job_dir)
            self.assertTrue(full_report["ok"], full_report)
            self.assertEqual(full_report["sentence_count"], 3)
            self.assertEqual(full_report["event_count"], 4)

            ctx = t.TranscriptContext.from_json(str(source_path), source_lang="en", target_lang="zh")
            imported = import_verified_bundle(
                job_dir,
                t.load_transcript(str(source_path)),
                ctx,
                {"provider": "antigravity", "model": "gemini-4-carbon-high"},
            )
            self.assertEqual(imported.transcript.segments[0].split_events[0].zh, "你好世界")
            self.assertEqual(imported.transcript.segments[0].split_events[0].display_en, "Hello, world!")
            self.assertEqual(imported.transcript.segments[1].translation, "这玩意很酷，而且跑得飞快")
            self.assertEqual(imported.transcript.segments[2].split_events[0].zh, "我们下期再见")

    def test_compact_input_json_proofread_omission_and_frame_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_path = root / "sample.json"
            source_path.write_text(
                json.dumps(
                    {
                        "language": "en",
                        "segments": [
                            {"start": 12.8, "end": 15.0, "text": "First line.", "words": []},
                            {"start": 45.2, "end": 48.0, "text": "Second line.", "words": []},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            video_path = root / "sample.mkv"
            video_path.write_bytes(b"fake-video")
            units = [
                SourceUnit(id=1, start=12.8, end=15.0, text="First line.", source_id="parakeet:1"),
                SourceUnit(id=2, start=45.2, end=48.0, text="Second line.", source_id="parakeet:2"),
            ]

            # PROOFREAD=0 with bound video -> omits proofread_prompt.md, compact 1-line JSON, adds read-only "t" on sentences_part
            job_with_vid = prepare_job_bundle(
                project_dir=root / "with_vid",
                source_json_path=source_path,
                source_units=units,
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=False,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="Glossary.",
                translate_prompt="Translate.",
                split_prompt="Split.",
                proofread_prompt="Proofread.",
                proofread_enabled=False,
                video_path=video_path,
                max_inspect_frames=12,
                metadata={"title": "Demo", "url": "", "description": "", "tags": []},
                chapters=[],
            )
            raw_asr_text = (job_with_vid / "input" / "raw_asr.json").read_text(encoding="utf-8")
            self.assertEqual(len(raw_asr_text.splitlines()), 4)  # header + 2 unit lines + closer
            raw_asr = json.loads(raw_asr_text)
            self.assertEqual(set(raw_asr["units"][0]), {"id", "text"})
            self.assertFalse((job_with_vid / "input" / "prompts" / "proofread_prompt.md").exists())
            self.assertNotIn("proofread_prompt.md", (job_with_vid / "TASK.md").read_text(encoding="utf-8"))

            (job_with_vid / "out" / "glossary.md").write_text("# Glossary\n- Demo: 示例\n", encoding="utf-8")
            (job_with_vid / "out" / "source_review.json").write_text('{"edits":[]}', encoding="utf-8")
            self.assertTrue(run_commit_review(job_with_vid)["ok"])
            part_text = (job_with_vid / "work" / "sentences_part_001.json").read_text(encoding="utf-8")
            self.assertEqual(len(part_text.splitlines()), 4)
            part_data = json.loads(part_text)
            self.assertEqual(part_data["sentences"][0], {"id": 1, "t": 12, "source": "First line."})
            self.assertEqual(part_data["sentences"][1], {"id": 2, "t": 45, "source": "Second line."})

            # Without video (or quota=0) -> no "t" field on sentences_part; PROOFREAD=1 includes proofread_prompt.md
            job_no_vid = prepare_job_bundle(
                project_dir=root / "no_vid",
                source_json_path=source_path,
                source_units=units,
                source_lang_code="en",
                target_lang_code="zh",
                source_lang_name="English",
                target_lang_name="Chinese",
                mfa_enabled=False,
                split_enabled=True,
                skip_knowledge=False,
                glossary_prompt="Glossary.",
                translate_prompt="Translate.",
                split_prompt="Split.",
                proofread_prompt="Proofread.",
                proofread_enabled=True,
                video_path=None,
                metadata={"title": "Demo", "url": "", "description": "", "tags": []},
                chapters=[],
            )
            self.assertTrue((job_no_vid / "input" / "prompts" / "proofread_prompt.md").is_file())
            (job_no_vid / "out" / "glossary.md").write_text("# Glossary\n- Demo: 示例\n", encoding="utf-8")
            (job_no_vid / "out" / "source_review.json").write_text('{"edits":[]}', encoding="utf-8")
            self.assertTrue(run_commit_review(job_no_vid)["ok"])
            no_vid_part = json.loads((job_no_vid / "work" / "sentences_part_001.json").read_text(encoding="utf-8"))
            self.assertEqual(no_vid_part["sentences"][0], {"id": 1, "source": "First line."})

    def test_lint_catches_curly_quotes_colon_clause_splits_dangling_cuts_and_translationese(self):
        # Curly quotes, trailing colon, splittable long ZH/EN, dangling cut, and translationese are all caught
        warnings = lint_bundle_deliverables(
            {
                1: {
                    "whole": "那感觉仿佛迎来了“历史的终结”：",
                    "source_parts": ["It felt like the end of history:"],
                    "target_parts": ["那感觉仿佛迎来了“历史的终结”："],
                },
                2: {
                    "whole": "或许这种无忧无虑的娱乐方式，不能再照老路走下去了",
                    "source_parts": ["The music still sounded different, because studios had not yet shifted online."],
                    "target_parts": ["或许这种无忧无虑的娱乐方式，不能再照老路走下去了"],
                },
                3: {
                    "whole": "但这次乘组里不只有持证上岗的宇航员",
                    "source_parts": ["But the crew wasn't just made up of", "credentialed astronauts."],
                    "target_parts": ["但这次乘组里不只有", "持证上岗的宇航员"],
                },
                4: {
                    "whole": "它作为一个主流概念却也骤然戛然而止",
                    "source_parts": ["As a mainstream concept it abruptly ended."],
                    "target_parts": ["它作为一个主流概念却也骤然戛然而止"],
                },
            },
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        codes = {w["code"] for w in warnings}
        self.assertIn("curly_quotes_in_zh", codes)
        self.assertIn("trailing_zh_punctuation", codes)
        self.assertIn("splittable_long_zh_event", codes)
        self.assertIn("splittable_long_en_event", codes)
        self.assertIn("dangling_zh_split_boundary", codes)
        self.assertIn("translationese_phrase_in_zh", codes)

        # English curly apostrophes (don’t / 90’s) and clean balanced splits produce zero warnings
        clean = lint_bundle_deliverables(
            {
                1: {
                    "whole": "她说「I don’t know」，回忆起 90’s 年代",
                    "source_parts": ["She said I don't know,", "recalling the 90s."],
                    "target_parts": ["她说「I don’t know」", "回忆起 90’s 年代"],
                },
                2: {
                    "whole": "但这次乘组里，不只有持证上岗的职业宇航员",
                    "source_parts": ["But the crew", "wasn't just credentialed astronauts."],
                    "target_parts": ["但这次乘组里", "不只有持证上岗的职业宇航员"],
                },
            },
            {},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertEqual(clean, [])

    def test_build_metadata_payload_strips_duplicate_chapters_when_original_chapters_present(self):
        from subtitle_translation.harness.bundle import build_metadata_payload

        desc = "Intro paragraph.\n\nCHAPTERS:\n00:00 - Opening\n03:25 - Middle\n"
        with_chapters = build_metadata_payload(
            {"title": "T", "url": "", "description": desc, "tags": []},
            [Chapter(id=1, start_time=0.0, title="Opening")],
        )
        self.assertEqual(with_chapters["description"], "Intro paragraph.")

        without_chapters = build_metadata_payload(
            {"title": "T", "url": "", "description": desc, "tags": []},
            [],
        )
        self.assertIn("00:00 - Opening", without_chapters["description"])


if __name__ == "__main__":
    unittest.main()

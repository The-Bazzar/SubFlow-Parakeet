"""Tests for export-only subtitle display timing smoothing and MFA window clamping."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import translate_srt as t
from subtitle_translation import proofread, windowed_mfa
from subtitle_translation.display_timing import (
    DisplayTimingConfig,
    apply_display_timing,
    load_scene_cuts,
)
from subtitle_translation.gui import config_api


SAMPLE_TEMPLATE = """[Script Info]
Title: Test
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: bi-zh,Arial,60,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,20,20,30,1
Style: bi-en,Arial,40,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,20,20,30,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


class DisplayTimingTests(unittest.TestCase):
    def test_disabled_by_default_when_env_omitted_or_empty(self):
        self.assertFalse(DisplayTimingConfig.from_env(None).enabled)
        self.assertFalse(DisplayTimingConfig.from_env({}).enabled)
        events = [
            t.SplitEvent(1.0, 2.0, "Hello", "你好"),
            t.SplitEvent(2.3, 3.5, "world.", "世界。"),
        ]
        out, stats = apply_display_timing(events, DisplayTimingConfig.from_env({}))
        self.assertEqual([e.end for e in out], [2.0, 3.5])
        self.assertFalse(stats.changed)

    def test_short_gaps_bridge_continuously_while_long_pauses_linger(self):
        events = [
            t.SplitEvent(1.00, 2.50, "First clause,", "第一句，"),
            t.SplitEvent(2.85, 4.10, "second clause.", "第二句。"),
            t.SplitEvent(5.90, 6.20, "Yes.", "是的。"),
        ]
        config = DisplayTimingConfig(
            gap_bridge_seconds=0.8,
            tail_hold_seconds=0.35,
            min_duration_seconds=0.8,
            min_gap_seconds=0.08,
            respect_scene_cuts=True,
        )
        out, stats = apply_display_timing(events, config)
        # Input SplitEvents must never be mutated in-place.
        self.assertEqual([e.end for e in events], [2.50, 4.10, 6.20])
        # Event 0: gap 0.35s <= 0.8s -> bridged directly to 2.85
        self.assertAlmostEqual(out[0].start, 1.00)
        self.assertAlmostEqual(out[0].end, 2.85)
        # Event 1: gap 1.80s > 0.8s -> tail hold +0.35s -> 4.45
        self.assertAlmostEqual(out[1].start, 2.85)
        self.assertAlmostEqual(out[1].end, 4.45)
        # Event 2 (final short 0.30s utterance): min_duration 0.80s -> 6.70 (> 6.20 + 0.35)
        self.assertAlmostEqual(out[2].start, 5.90)
        self.assertAlmostEqual(out[2].end, 6.70)
        self.assertEqual(stats.bridged_count, 1)
        self.assertEqual(stats.tail_held_count, 2)
        self.assertEqual(stats.overlap_fixed_count, 0)

    def test_scene_cuts_prevent_cross_shot_bleed_when_enabled(self):
        events = [
            t.SplitEvent(10.00, 11.00, "Shot one.", "镜头一。"),
            t.SplitEvent(11.50, 12.50, "Shot two.", "镜头二。"),
            t.SplitEvent(14.50, 15.50, "Shot three.", "镜头三。"),
        ]
        cuts = (11.20, 12.65)
        config_respect = DisplayTimingConfig(
            gap_bridge_seconds=0.8,
            tail_hold_seconds=0.35,
            min_duration_seconds=0.8,
            respect_scene_cuts=True,
        )
        out_respect, stats_respect = apply_display_timing(events, config_respect, scene_cuts=cuts)
        # Short gap [11.00, 11.50] has cut at 11.20 -> ends cleanly on cut
        self.assertAlmostEqual(out_respect[0].end, 11.20)
        # Long gap [12.50, 14.50] wants 12.85, clamped to cut at 12.65
        self.assertAlmostEqual(out_respect[1].end, 12.65)
        self.assertEqual(stats_respect.scene_cut_clamped_count, 2)

        config_ignore = DisplayTimingConfig(
            gap_bridge_seconds=0.8,
            tail_hold_seconds=0.35,
            min_duration_seconds=0.8,
            respect_scene_cuts=False,
        )
        out_ignore, stats_ignore = apply_display_timing(events, config_ignore, scene_cuts=cuts)
        self.assertAlmostEqual(out_ignore[0].end, 11.50)
        self.assertAlmostEqual(out_ignore[1].end, 12.85)
        self.assertEqual(stats_ignore.scene_cut_clamped_count, 0)

    def test_accidental_overlap_is_trimmed_cleanly_without_shrinking_below_min(self):
        events = [
            t.SplitEvent(848.028, 850.928, "Talk to you soon.", "回头见。"),
            t.SplitEvent(850.548, 853.098, "Sorry for the break.", "抱歉休息一阵。"),
        ]
        config = DisplayTimingConfig(gap_bridge_seconds=0.8, tail_hold_seconds=0.35)
        out, stats = apply_display_timing(events, config)
        self.assertAlmostEqual(out[0].end, 850.548)
        self.assertAlmostEqual(out[1].start, 850.548)
        self.assertEqual(stats.overlap_fixed_count, 1)

    def test_export_subtitles_and_proofread_reexport_only_keep_json_lossless(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = root / "template.ass"
            template.write_text(SAMPLE_TEMPLATE, encoding="utf-8")
            (root / ".env").write_text(
                "SUBTITLE_GAP_BRIDGE_SECONDS=0.8\n"
                "SUBTITLE_TAIL_HOLD_SECONDS=0.35\n"
                "SUBTITLE_MIN_DURATION_SECONDS=0.8\n"
                "SUBTITLE_MIN_GAP_SECONDS=0.08\n"
                "SUBTITLE_RESPECT_SCENE_CUTS=1\n",
                encoding="utf-8",
            )
            video_dir = root / "clip"
            video_dir.mkdir()
            beautified = video_dir / "demo.beautified.json"
            payload = {
                "language": "en",
                "pipeline": {"format": "json-first-transcript"},
                "subtitle_languages": {"source": "en", "target": "zh"},
                "segments": [
                    {
                        "id": 1,
                        "start": 1.0,
                        "end": 4.1,
                        "text": "First clause, second clause.",
                        "translation": "第一句，第二句。",
                        "event_plan_key": "ep1",
                        "translation_key": "tr1",
                        "segment_timing": {"quality": "aligned", "basis": "mfa_words"},
                        "split_events": [
                            {
                                "id": "1:0",
                                "start": 1.0,
                                "end": 2.5,
                                "en": "First clause,",
                                "zh": "第一句，",
                                "source_range": [0, 14],
                            },
                            {
                                "id": "1:1",
                                "start": 2.85,
                                "end": 4.1,
                                "en": "second clause.",
                                "zh": "第二句。",
                                "source_range": [14, 28],
                            },
                        ],
                    }
                ],
            }
            beautified.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            scenes_path = video_dir / "demo.scenes.json"
            scenes_path.write_text(
                json.dumps({"scene_changes": [{"index": 1, "time": 9.9}]}),
                encoding="utf-8",
            )
            self.assertEqual(load_scene_cuts(scenes_path), (9.9,))

            with patch.dict(os.environ, {"SUBTITLE_TRANSLATION_PROJECT_DIR": str(root)}):
                rc = proofread.main([str(beautified), "--reexport-only"])
            self.assertEqual(rc, 0)

            ass_text = (video_dir / "demo.en-zh.ass").read_text(encoding="utf-8")
            # First event bridged from 2.50 -> 2.85, second held from 4.10 -> 4.45
            self.assertIn("Dialogue: 0,0:00:01.00,0:00:02.85,", ass_text)
            self.assertIn("Dialogue: 0,0:00:02.85,0:00:04.45,", ass_text)

            # Raw acoustic timestamps in .beautified.json remain untouched
            saved = json.loads(beautified.read_text(encoding="utf-8"))
            self.assertAlmostEqual(saved["segments"][0]["split_events"][0]["end"], 2.5)
            self.assertAlmostEqual(saved["segments"][0]["split_events"][1]["end"], 4.1)

    def test_plan_windows_clamps_padding_at_adjacent_midpoint(self):
        review = {
            "source_map": [
                {"id": 1, "range": [0, 5]},
                {"id": 2, "range": [6, 11]},
            ],
            "items": [
                {"id": 1, "input_range": [10.0, 14.0]},
                {"id": 2, "input_range": [14.08, 18.0]},
            ],
        }
        seg1 = t.TranscriptSegment(1, 10.0, 14.0, "hello", source_range=[0, 5])
        seg2 = t.TranscriptSegment(2, 14.08, 18.0, "world", source_range=[6, 11])
        groups = windowed_mfa.plan_windows(review, [seg1, seg2], 20.0, padding_seconds=0.25)
        self.assertEqual(len(groups), 2)
        # Adjacent windows must not overlap when padding exceeds half the gap.
        self.assertLessEqual(groups[0]["end_sample"], groups[1]["start_sample"])
        # Outer edges still receive full 0.25s padding.
        self.assertEqual(groups[0]["start_sample"], round(9.75 * 16000))
        self.assertEqual(groups[1]["end_sample"], round(18.25 * 16000))

    def test_config_api_validates_display_timing_keys(self):
        errors = config_api.validate_env_updates({
            "SUBTITLE_GAP_BRIDGE_SECONDS": "0.8",
            "SUBTITLE_TAIL_HOLD_SECONDS": "0.35",
            "SUBTITLE_MIN_DURATION_SECONDS": "0.8",
            "SUBTITLE_MIN_GAP_SECONDS": "0.08",
            "SUBTITLE_RESPECT_SCENE_CUTS": "1",
        })
        self.assertEqual(errors, [])

        bad = config_api.validate_env_updates({
            "SUBTITLE_GAP_BRIDGE_SECONDS": "9.0",
            "SUBTITLE_TAIL_HOLD_SECONDS": "-0.1",
            "SUBTITLE_RESPECT_SCENE_CUTS": "maybe",
        })
        self.assertEqual(len(bad), 3)


if __name__ == "__main__":
    unittest.main()

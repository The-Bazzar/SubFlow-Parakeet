"""Unit tests for #2 multi-track original audio selection."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
from unittest import mock

from subtitle_translation import audio_select, stages
from subtitle_translation.config import ProjectConfig
from subtitle_translation.process import CommandResult


class AudioSelectTests(unittest.TestCase):
    def test_youtube_ai_dub_track0_and_english_original_track1_picks_original(self) -> None:
        streams = [
            {
                "index": 1,
                "tags": {"language": "zh", "title": "Chinese (auto-dubbed)"},
                "disposition": {"default": 1, "dub": 1, "original": 0},
            },
            {
                "index": 2,
                "tags": {"language": "en", "title": "English (original)"},
                "disposition": {"default": 0, "dub": 0, "original": 1},
            },
        ]
        sel = audio_select.select_audio_stream_from_streams(streams)
        self.assertFalse(sel.ambiguous)
        self.assertEqual(sel.stream_index, 2)
        self.assertEqual(sel.map_spec, "0:2")
        self.assertEqual(sel.filter_spec, "[0:2]")
        self.assertEqual(sel.reason, "original_audio_stream")

    def test_excludes_ad_commentary_and_effects_tracks(self) -> None:
        streams = [
            {"index": 1, "tags": {"language": "eng", "title": "English (AD)"}, "disposition": {"visual_impaired": 1}},
            {"index": 2, "tags": {"language": "eng", "title": "Director Commentary"}, "disposition": {"comment": 1}},
            {"index": 3, "tags": {"language": "zxx", "title": "M&E Isolated Score"}, "disposition": {"clean_effects": 1}},
            {"index": 4, "tags": {"language": "en", "title": "Main Dialogue"}, "disposition": {}},
        ]
        sel = audio_select.select_audio_stream_from_streams(streams)
        self.assertFalse(sel.ambiguous)
        self.assertEqual(sel.stream_index, 4)
        self.assertEqual(sel.map_spec, "0:4")

    def test_adr_and_roman_numeral_vi_are_not_misclassified_as_audio_description(self) -> None:
        adr = audio_select.describe_track({"index": 1, "tags": {"language": "en", "title": "ADR Dialogue Track"}})
        vi = audio_select.describe_track({"index": 2, "tags": {"language": "en", "title": "Episode VI Main Audio"}})
        ad_real = audio_select.describe_track({"index": 3, "tags": {"language": "en", "title": "English AD"}})
        vi_bracket = audio_select.describe_track({"index": 4, "tags": {"language": "en", "title": "English (VI)"}})

        self.assertEqual(adr.role, "dialogue")
        self.assertEqual(vi.role, "dialogue")
        self.assertEqual(ad_real.role, "description")
        self.assertEqual(vi_bracket.role, "description")

    def test_norm_lang_handles_iso1_b2t_and_title_fallback(self) -> None:
        self.assertEqual(audio_select.norm_lang("en", "")[0], "eng")
        self.assertEqual(audio_select.norm_lang("chi", "")[0], "zho")
        self.assertEqual(audio_select.norm_lang("ger", "")[0], "deu")
        self.assertEqual(audio_select.norm_lang("und", "日本語オリジナル")[0], "jpn")
        self.assertEqual(audio_select.norm_lang("zh", "粤语原声")[0], "yue")

    def test_single_track_preserves_default_behavior(self) -> None:
        sel = audio_select.select_audio_stream_from_streams([{"index": 1, "tags": {"language": "en"}}])
        self.assertIsNone(sel.stream_index)
        self.assertEqual(sel.map_spec, "0:a:0?")
        self.assertEqual(sel.filter_spec, "[0:a]")

    def test_ambiguous_multi_track_falls_back_gracefully_with_warning(self) -> None:
        streams = [
            {"index": 1, "tags": {"language": "en", "title": "Track A"}, "disposition": {}},
            {"index": 2, "tags": {"language": "en", "title": "Track B"}, "disposition": {}},
        ]
        sel = audio_select.select_audio_stream_from_streams(streams)
        self.assertTrue(sel.ambiguous)
        self.assertIsNone(sel.stream_index)
        self.assertEqual(sel.map_spec, "0:a:0?")
        self.assertIn("0:1", sel.candidates_summary)
        self.assertIn("0:2", sel.candidates_summary)

    def test_prepare_and_extract_audio_wire_selected_stream_index(self) -> None:
        probe_payload = json.dumps({
            "streams": [
                {"index": 1, "tags": {"language": "zh", "title": "配音"}, "disposition": {"dub": 1}},
                {"index": 2, "tags": {"language": "en", "title": "Original"}, "disposition": {"original": 1}},
            ]
        })
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            original = root / "clip.original.mkv"
            original.write_bytes(b"video")
            config = ProjectConfig(root, {"PREPARE_VIDEO_ENCODER": "libx264"})
            seen_cmds: list[list[str]] = []

            def fake_run(args, **kwargs):
                seen_cmds.append(list(args))
                out = pathlib.Path(args[-4]) if "-loglevel" in args else pathlib.Path(args[-1])
                out.write_bytes(b"ok")
                return CommandResult(tuple(args), 0)

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch.object(
                    audio_select,
                    "capture_command",
                    return_value=CommandResult(("ffprobe",), 0, probe_payload, ""),
                ),
                mock.patch.object(stages, "run_command", side_effect=fake_run),
            ):
                prep = stages.prepare_video(original, config)
                self.assertTrue(prep.success)
                ext = stages.extract_audio(original, config)
                self.assertTrue(ext.success)

        self.assertIn("[0:2]aresample=async=1:out_sample_fmt=s16[aout]", seen_cmds[0])
        self.assertIn("-map", seen_cmds[1])
        self.assertEqual(seen_cmds[1][seen_cmds[1].index("-map") + 1], "0:2")


if __name__ == "__main__":
    unittest.main()

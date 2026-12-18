"""Unit tests for #1 HDR (PQ/HLG) 203-nit burn copy, color passthrough, and libass BT.2020 layout."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))

import translate_srt as t
from subtitle_translation import audio_select, hdr_ass, stages
from subtitle_translation.config import ProjectConfig
from subtitle_translation.process import CommandResult


SAMPLE_WHITE_ASS = """[Script Info]
Title: Demo
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: bi-zh,Noto Sans,72,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,2,0,0,60,1
Style: bi-en,Cascadia Code,44,&H00FFFFFF,&H0000FFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,1,2,0,0,20,1
Style: yellow,Noto Sans,72,&H0000FFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,1,2,0,0,20,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,bi-zh,,0,0,0,,你好\\N{\\rbi-en}Hello
Dialogue: 0,0:00:03.00,0:00:05.00,bi-zh,,0,0,0,,{\\1c&H0000FF&}自定义红字
Dialogue: 0,0:00:05.00,0:00:07.00,bi-zh,,0,0,0,Banner,特效字幕
Dialogue: 0,0:00:07.00,0:00:09.00,yellow,,0,0,0,,非纯白样式
"""


class HdrAssTests(unittest.TestCase):
    def test_pq_and_hlg_203_nit_codes_match_bt2408(self) -> None:
        self.assertEqual(hdr_ass.reference_white_code({"color_transfer": "smpte2084"}), 0x94)
        self.assertEqual(hdr_ass.reference_white_code({"color_transfer": "arib-std-b67"}), 0xBF)

        # Lower MaxCLL / mastering luminance caps target below 203 nit
        capped_pq = hdr_ass.reference_white_code({
            "color_transfer": "smpte2084",
            "side_data_list": [{"side_data_type": "Content light level metadata", "max_content": 120}],
        })
        self.assertLess(capped_pq, 0x94)

    def test_build_hdr_burn_ass_adapts_plain_white_and_skips_sdr_and_custom_fx(self) -> None:
        sdr = {"color_space": "bt709", "color_transfer": "bt709"}
        self.assertEqual(hdr_ass.build_hdr_burn_ass(SAMPLE_WHITE_ASS, sdr), SAMPLE_WHITE_ASS)

        pq = {"color_space": "bt2020nc", "color_transfer": "smpte2084", "width": 3840, "height": 2160}
        adapted = hdr_ass.build_hdr_burn_ass(SAMPLE_WHITE_ASS, pq)
        self.assertIn("YCbCr Matrix: None", adapted)
        self.assertIn("LayoutResX: 3840", adapted)
        self.assertIn("LayoutResY: 2160", adapted)
        # Ordinary bilingual white dialogue gets PQ 0x94 on both lines
        self.assertIn(r"Dialogue: 0,0:00:01.00,0:00:03.00,bi-zh,,0,0,0,,{\1c&H949494&}你好\N{\rbi-en}{\1c&H949494&}Hello", adapted)
        # Custom color, Effect field, and non-white style remain untouched
        self.assertIn(r"Dialogue: 0,0:00:03.00,0:00:05.00,bi-zh,,0,0,0,,{\1c&H0000FF&}自定义红字", adapted)
        self.assertIn("Dialogue: 0,0:00:05.00,0:00:07.00,bi-zh,,0,0,0,Banner,特效字幕", adapted)
        self.assertIn("Dialogue: 0,0:00:07.00,0:00:09.00,yellow,,0,0,0,,非纯白样式", adapted)

    def test_bt2020_matrix_is_none_and_90_degree_rotation_swaps_layout_res(self) -> None:
        self.assertEqual(hdr_ass.ass_ycbcr_matrix({"color_space": "bt2020nc", "color_range": "tv"}), "None")
        self.assertEqual(hdr_ass.ass_ycbcr_matrix({"color_space": "bt2020c", "color_range": "pc"}), "None")
        self.assertEqual(hdr_ass.ass_ycbcr_matrix({"color_space": "bt709", "color_range": "tv"}), "TV.709")
        self.assertEqual(hdr_ass.ass_ycbcr_matrix({"color_space": "bt709", "color_range": "pc"}), "PC.709")
        self.assertEqual(hdr_ass.ass_ycbcr_matrix({"color_space": "smpte170m", "color_range": "tv"}), "TV.601")

        # 90-degree vertical phone video swaps display dimensions
        dims = hdr_ass.display_dimensions({
            "width": 1920,
            "height": 1080,
            "sample_aspect_ratio": "1:1",
            "tags": {"rotate": "90"},
        })
        self.assertEqual(dims, (1080, 1920))

        # Non-square SAR adjusts display width
        sar_dims = hdr_ass.display_dimensions({"width": 1440, "height": 1080, "sample_aspect_ratio": "4:3"})
        self.assertEqual(sar_dims, (1920, 1080))

    def test_write_ass_writes_bt2020_none_and_layout_res_without_overwriting_explicit_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl = root / "template.ass"
            tpl.write_text(
                "[Script Info]\nTitle:\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname\nStyle: bi-zh,Arial\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
                encoding="utf-8",
            )
            out = root / "out.ass"
            events = [t.SplitEvent(0.0, 2.0, "Hello", "你好")]
            t.write_ass(
                str(out),
                str(tpl),
                "HDR Clip",
                events,
                t.AssOutputMode.BILINGUAL,
                video_info={"width": 3840, "height": 2160, "color_space": "bt2020nc", "color_range": "tv"},
            )
            rendered = out.read_text(encoding="utf-8")
            self.assertIn("YCbCr Matrix: None", rendered)
            self.assertIn("LayoutResX: 3840", rendered)
            self.assertIn("LayoutResY: 2160", rendered)

            # Template with explicit non-zero LayoutResX/Y is respected
            tpl2 = root / "template2.ass"
            tpl2.write_text(
                "[Script Info]\nTitle:\nScriptType: v4.00+\nLayoutResX: 1280\nLayoutResY: 720\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname\nStyle: bi-zh,Arial\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
                encoding="utf-8",
            )
            out2 = root / "out2.ass"
            t.write_ass(
                str(out2),
                str(tpl2),
                "Custom Layout",
                events,
                t.AssOutputMode.BILINGUAL,
                video_info={"width": 3840, "height": 2160, "color_space": "bt709"},
            )
            rendered2 = out2.read_text(encoding="utf-8")
            self.assertIn("YCbCr Matrix: TV.709", rendered2)
            self.assertIn("LayoutResX: 1280", rendered2)
            self.assertNotIn("LayoutResX: 3840", rendered2)

    def test_burn_video_hdr_10bit_passes_color_tags_p010le_and_cleans_temp_ass(self) -> None:
        hdr_probe = json.dumps({
            "streams": [{
                "width": 3840,
                "height": 2160,
                "pix_fmt": "yuv420p10le",
                "color_range": "tv",
                "color_space": "bt2020nc",
                "color_transfer": "smpte2084",
                "color_primaries": "bt2020",
            }]
        })
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            video = root / "hdr.mkv"
            video.write_bytes(b"video")
            sub = root / "hdr.en-zh.ass"
            sub.write_text(SAMPLE_WHITE_ASS, encoding="utf-8")
            out = root / "burned.mkv"
            config = ProjectConfig(root, {"BURN_OVC": "hevc_nvenc", "BURN_OVCOPTS": "qp=20"})

            captured_cmd: list[str] = []
            temp_ass_contents: list[str] = []

            def fake_run(args, **kwargs):
                captured_cmd.extend(args)
                vf = args[args.index("-vf") + 1]
                # Extract the ass path from ass='...'
                ass_arg = vf.split("ass='", 1)[1].split("'", 1)[0].replace("\\:", ":")
                temp_ass_contents.append(pathlib.Path(ass_arg).read_text(encoding="utf-8"))
                out.write_bytes(b"burned-video")
                return CommandResult(tuple(args), 0)

            with (
                mock.patch.object(ProjectConfig, "resolve_tool", return_value="ffmpeg"),
                mock.patch.object(
                    hdr_ass,
                    "capture_command",
                    return_value=CommandResult(("ffprobe",), 0, hdr_probe, ""),
                ),
                mock.patch.object(
                    audio_select,
                    "capture_command",
                    return_value=CommandResult(("ffprobe",), 0, '{"streams":[{"index":1}]}', ""),
                ),
                mock.patch.object(stages, "run_command", side_effect=fake_run),
            ):
                res = stages.burn_video(video, sub, config, output=str(out))

            self.assertTrue(res.success)
            # Source ASS is completely untouched
            self.assertEqual(sub.read_text(encoding="utf-8"), SAMPLE_WHITE_ASS)
            # Temp ASS copy had 203-nit PQ tag and was cleaned up after burn
            self.assertEqual(len(temp_ass_contents), 1)
            self.assertIn(r"{\1c&H949494&}", temp_ass_contents[0])
            self.assertEqual(list(root.glob("*.hdr.*.ass")), [])

            # Color passthrough + 10-bit p010le verified on hevc_nvenc
            for flag, val in (
                ("-color_range", "tv"),
                ("-colorspace", "bt2020nc"),
                ("-color_trc", "smpte2084"),
                ("-color_primaries", "bt2020"),
                ("-pix_fmt", "p010le"),
            ):
                self.assertIn(flag, captured_cmd)
                self.assertEqual(captured_cmd[captured_cmd.index(flag) + 1], val)

        # 8-bit encoder safely omits p010le
        args_8bit = hdr_ass.ffmpeg_color_passthrough_args(
            {"pix_fmt": "yuv420p10le", "color_space": "bt2020nc"},
            encoder="h264_nvenc",
        )
        self.assertNotIn("-pix_fmt", args_8bit)
        self.assertIn("-colorspace", args_8bit)


if __name__ == "__main__":
    unittest.main()

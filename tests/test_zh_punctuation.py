"""Table-driven unit tests for #5 Chinese subtitle punctuation normalizer."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))

import translate_srt as t
from subtitle_translation.zh_punctuation import (
    is_chinese_lang,
    normalize_zh_subtitle_text,
    should_normalize_zh_punctuation,
)


class ZhPunctuationTests(unittest.TestCase):
    def test_table_driven_protection_and_terminal_rules(self) -> None:
        cases = [
            # Checklist canonical example: URL, version, ratio, decimal, comma + trailing period
            (
                "打开 https://a.com/v1.2, 设置 16:9 和 3.14。",
                "打开 https://a.com/v1.2，设置 16:9 和 3.14",
            ),
            # Preserve terminal ? ! and normalize ellipsis to standard ……
            ("真的吗?", "真的吗？"),
            ("太棒了!", "太棒了！"),
            ("等等...", "等等……"),
            ("等等…", "等等……"),
            ("等等……", "等等……"),
            # Convert Chinese curly quotes to corner brackets 「」 and insert Pangu spacing
            ("那感觉仿佛迎来了“历史的终结”", "那感觉仿佛迎来了「历史的终结」"),
            ("这一时期后来也被追称为“漫长的90年代”", "这一时期后来也被追称为「漫长的 90 年代」"),
            ("打破‘金发傻妞’刻板印象。", "打破「金发傻妞」刻板印象"),
            # Protect English curly-apostrophe contractions/possessives/decades while normalizing outer quotes
            ("她说“I don’t know”。", "她说「I don’t know」"),
            ("回到 90’s 年代，查看 users’ 文件夹。", "回到 90’s 年代，查看 users’ 文件夹"),
            # Strip trailing period/comma/colon including inside closing quote
            ("他说「今天就到这里。」", "他说「今天就到这里」"),
            ("先这样吧，", "先这样吧"),
            ("这是他留给世人的哲理：", "这是他留给世人的哲理"),
            # Protect CLI flags, paths, commands
            (
                "运行 python -m app --flag=a,b 并查看 C:\\Users\\demo\\a.txt。",
                "运行 python -m app --flag=a,b 并查看 C:\\Users\\demo\\a.txt",
            ),
            (
                "配置文件在 /etc/app/config.json, 别删了。",
                "配置文件在 /etc/app/config.json，别删了",
            ),
            # Protect dotted abbreviations, contractions, possessives, thousands commas
            (
                "在 U.S. 地区, e.g. can't 出现 1,000 次。",
                "在 U.S. 地区，e.g. can't 出现 1,000 次",
            ),
            (
                "这是 users' 文件夹, 别乱改!",
                "这是 users' 文件夹，别乱改！",
            ),
            # Protect IPv6 addresses and bracketed endpoints
            (
                "监听 ::1 和 [fe80::1]:8080, 然后重启。",
                "监听 ::1 和 [fe80::1]:8080，然后重启",
            ),
            # Protect pure English quoted phrases
            (
                '屏幕写着 "Hello, world!", 很有意思。',
                '屏幕写着 "Hello, world!"，很有意思',
            ),
            # Strip stray spaces around Chinese punctuation
            ("你好 ， 世界 ； 测试 ： 成功 。", "你好，世界；测试：成功"),
            # Pure English text without CJK is untouched
            ("Hello, world! v3.0.1 is out.", "Hello, world! v3.0.1 is out."),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_zh_subtitle_text(raw), expected)

    def test_export_only_hook_does_not_mutate_transcript_or_run_when_disabled(self) -> None:
        self.assertTrue(is_chinese_lang("zh"))
        self.assertTrue(is_chinese_lang("zh-Hans"))
        self.assertFalse(is_chinese_lang("en"))
        self.assertTrue(should_normalize_zh_punctuation({"ZH_PUNCTUATION_NORMALIZE": "1"}))
        self.assertFalse(should_normalize_zh_punctuation({"ZH_PUNCTUATION_NORMALIZE": "0"}))
        self.assertFalse(should_normalize_zh_punctuation({}))

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl = root / "template.ass"
            tpl.write_text(
                "[Script Info]\nTitle:\nScriptType: v4.00+\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname\nStyle: bi-zh,Arial\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
                encoding="utf-8",
            )
            src_json = root / "clip.json"
            src_json.write_text("{}", encoding="utf-8")
            ctx = t.TranscriptContext.from_json(str(src_json), "", "en", "zh")
            ev = t.SplitEvent(0.0, 2.0, "Open it.", "打开 https://a.com/v1.2, 设置 3.14。")
            seg = t.TranscriptSegment(
                index=1,
                start=0.0,
                end=2.0,
                text="Open it.",
                translation="打开 https://a.com/v1.2, 设置 3.14。",
                split_events=[ev],
                split_status=t.SplitStatus.UNSPLIT,
            )
            tr = t.Transcript(str(src_json), "en", [seg], {})

            t.export_subtitles(tr, ctx, str(tpl), env={"ZH_PUNCTUATION_NORMALIZE": "1"})
            # Underlying transcript event stays untouched!
            self.assertEqual(tr.segments[0].split_events[0].zh, "打开 https://a.com/v1.2, 设置 3.14。")
            # Exported ASS/SRT has normalized text
            ass_text = pathlib.Path(ctx.bilingual_ass).read_text(encoding="utf-8")
            self.assertIn("打开 https://a.com/v1.2，设置 3.14\\N", ass_text)
            srt_text = pathlib.Path(ctx.split_target_srt).read_text(encoding="utf-8")
            self.assertIn("打开 https://a.com/v1.2，设置 3.14", srt_text)


if __name__ == "__main__":
    unittest.main()

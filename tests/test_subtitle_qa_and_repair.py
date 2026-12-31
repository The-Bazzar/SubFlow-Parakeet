from __future__ import annotations

import copy
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fakes import FakeLLM
from subtitle_translation import bilingual_translation as bt
from subtitle_translation import subtitle_qa
from subtitle_translation import translate_cli as t
from subtitle_translation.llm_session import ChatSession
from subtitle_translation.project_metadata import GLOSSARY_FALLBACK_MARKER
from subtitle_translation.transcript_models import Transcript, TranscriptContext, TranscriptSegment


class SubtitleQaCoreTests(unittest.TestCase):
    def test_audit_bilingual_row_detects_all_five_defect_classes(self) -> None:
        terms = subtitle_qa.parse_glossary_terms("| Parakeet | 鹦鹉引擎 |")
        rep_flags = subtitle_qa.audit_bilingual_row("Hello there", "测试测试测试测试测试测试测试测试测试")
        self.assertEqual([f["code"] for f in rep_flags], ["repetition_degradation"])
        self.assertEqual(rep_flags[0]["severity"], "danger")

        leak_flags = subtitle_qa.audit_bilingual_row(
            "This is a long enough English sentence for leakage check.",
            "This is still completely untranslated English output text.",
            source_lang="en",
            target_lang="zh",
        )
        self.assertIn("untranslated_target", [f["code"] for f in leak_flags])
        self.assertTrue(
            all(f["severity"] == "danger" for f in leak_flags if f["code"] == "untranslated_target")
        )

        drift_and_term = subtitle_qa.audit_bilingual_row(
            "Parakeet reached 2048 tokens in 2026.",
            "新引擎表现很好。",
            terms=terms,
        )
        by_code = {f["code"]: f for f in drift_and_term}
        self.assertIn("number_drift", by_code)
        self.assertEqual(by_code["number_drift"]["severity"], "warn")
        self.assertIn("glossary_term_mismatch", by_code)
        self.assertEqual(by_code["glossary_term_mismatch"]["severity"], "warn")
        for flag in drift_and_term:
            self.assertEqual(set(flag.keys()), {"code", "severity", "label", "message"})

        wide_flags = subtitle_qa.audit_bilingual_row(
            "Short",
            "这是一条非常非常非常非常非常非常非常非常非常非常非常非常非常非常长的字幕",
            max_visual_width=40.0,
        )
        self.assertIn("overwide_target", [f["code"] for f in wide_flags])
        self.assertTrue(all(f["severity"] == "warn" for f in wide_flags if f["code"] == "overwide_target"))

    def test_audit_bilingual_rows_includes_number_drift_and_overwide(self) -> None:
        rows = [
            {
                "id": 1,
                "source": "RTX 5090 costs 1999 dollars",
                "target": "新显卡非常非常非常非常非常非常非常非常非常非常非常非常非常非常昂贵",
            }
        ]
        warnings = subtitle_qa.audit_bilingual_rows(rows)
        self.assertTrue(any(w["code"] == "number_drift" for w in warnings))
        self.assertFalse(any(w["code"] == "overwide_target" for w in warnings))

        wide_warnings = subtitle_qa.audit_bilingual_rows(rows, max_visual_width=40.0)
        self.assertTrue(any(w["code"] == "overwide_target" for w in wide_warnings))

        no_drift = subtitle_qa.audit_bilingual_rows(rows, check_number_drift=False)
        self.assertFalse(any(w["code"] == "number_drift" for w in no_drift))

    def test_detect_number_drift_skips_three_digit_chinese_hundreds_only_with_marker(self) -> None:
        self.assertEqual(subtitle_qa.detect_number_drift("It took 125 minutes.", "花了一百二十五分钟。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It took 125 minutes.", "工具很好用。"), ["125"])
        self.assertEqual(subtitle_qa.detect_number_drift("It costs 250 dollars.", "新显卡很贵。"), ["250"])

    def test_detect_number_drift_catches_codex_four_pairs_and_accepts_good_translations(self) -> None:
        # 1. Substring trap: 15 must NOT match inside 150
        self.assertEqual(subtitle_qa.detect_number_drift("It took 15 minutes.", "耗时150分钟。"), ["15"])
        self.assertEqual(subtitle_qa.detect_number_drift("It took 15 minutes.", "耗时十五分钟。"), [])

        # 2. Kind trap: 25% must NOT match 25倍 or plain 25
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 25%.", "增长了25倍。"), ["25%"])
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 25%.", "增长了25。"), ["25%"])
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 25%.", "增长了百分之二十五。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 25 percent.", "增长了百分之二十五。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 12.5%.", "增长了百分之十二点五。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 100%.", "增长了百分百。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 5%.", "增长了百分之五。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It rose by 5%.", "增长了五倍。"), ["5%"])
        self.assertEqual(subtitle_qa.detect_number_drift("It is 25x faster.", "快了二十五倍。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It is 10× faster.", "快了10%。"), ["10×"])

        # 3. Ordinal/global exemption trap: "第一次" must NOT mask 1986 vs 1987
        self.assertEqual(
            subtitle_qa.detect_number_drift("It premiered in 1986.", "这部片子于1987年第一次公映。"),
            ["1986"],
        )
        self.assertEqual(
            subtitle_qa.detect_number_drift("It premiered in 1986.", "该片于一九八六年公映。"),
            [],
        )
        self.assertEqual(
            subtitle_qa.detect_number_drift("It launched in 2025.", "它在二零二五年上线。"),
            [],
        )

        # 4. Hundreds exemption trap: "两百" must NOT mask 125
        self.assertEqual(subtitle_qa.detect_number_drift("She spent 125 minutes.", "她花了两百分钟。"), ["125"])
        self.assertEqual(subtitle_qa.detect_number_drift("She spent 125 minutes.", "她花了一百二十五分钟。"), [])

    def test_detect_number_drift_handles_scales_multiset_versions_and_idioms(self) -> None:
        # Scale normalization: Arabic <-> Chinese scale <-> English scale
        self.assertEqual(subtitle_qa.detect_number_drift("We gained 200,000 users.", "我们获得了二十万用户。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("We gained 200,000 users.", "我们获得了20万用户。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("We gained 200,000 users.", "我们获得了二十五万用户。"), ["200,000"])
        self.assertEqual(subtitle_qa.detect_number_drift("It reached 1.5 million views.", "播放量达一百五十万。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It reached 1.5 million views.", "播放量达150万。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Worth 2.5 billion dollars.", "价值二十五亿美元。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("We gained 20k subscribers.", "涨了两万订阅。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Over 500M downloads.", "下载量超过五亿。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Over 500M downloads.", "下载量超过5000万。"), ["500M"])
        self.assertEqual(subtitle_qa.detect_number_drift("Revenue hit 150 million.", "营收达一亿五千万。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Pi is roughly 3.14.", "圆周率大约是三点一四。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Year 2025 arrived.", "两千零二十五年到了。"), [])

        # Zero-bridged Chinese numerals must NOT shift the trailing digit upward
        self.assertEqual(subtitle_qa.detect_number_drift("Room 105 is ready.", "一百零五号房间已就绪。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("In 2005 it launched.", "两千零五年它上线了。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Population is 10,005.", "人口有一万零五。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Count is 100,000,005.", "数量是一亿零五。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Room 150 is ready.", "一百零五号房间已就绪。"), ["150"])
        self.assertEqual(subtitle_qa.detect_number_drift("Fee is 2500 dollars.", "费用两千零五美元。"), ["2500"])

        # Trillion <-> 万亿 (10^12) exact scale
        self.assertEqual(subtitle_qa.detect_number_drift("Market cap is 1.5 trillion.", "市值达1.5万亿。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Market cap is 1.5 trillion.", "市值达一点五万亿。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Market cap is 15 trillion.", "市值达1.5万亿。"), ["15 trillion"])

        # Duplicate number multiset check
        self.assertEqual(subtitle_qa.detect_number_drift("Score went from 20 to 20.", "分数从20开始。"), ["20"])
        self.assertEqual(subtitle_qa.detect_number_drift("Score went from 20 to 20.", "分数从20变到20。"), [])

        # Version tokens preserve compound structure and digit boundaries
        self.assertEqual(subtitle_qa.detect_number_drift("Upgrade to v3.0.1.", "升级到v3.0.2。"), ["v3.0.1"])
        self.assertEqual(subtitle_qa.detect_number_drift("Upgrade to v3.0.1.", "升级到13.0.1。"), ["v3.0.1"])
        self.assertEqual(subtitle_qa.detect_number_drift("Upgrade to v3.0.1.", "升级到v3.0.1。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Upgrade to v3.0.1.", "升级到3.0.1。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Running 3.14.2 now.", "当前运行3.14.2。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("Running 3.14.2 now.", "当前运行3.14和2。"), ["3.14.2"])

        # Models, identifiers, and Chinese non-numeric idioms
        self.assertEqual(subtitle_qa.detect_number_drift("RTX 5090 costs 1999", "新显卡很贵"), ["5090", "1999"])
        self.assertEqual(subtitle_qa.detect_number_drift("Use x86_64 and UTF-8.", "使用标准编码。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("We waited 10 minutes.", "这十分重要。"), ["10"])
        self.assertEqual(subtitle_qa.detect_number_drift("It took 1000 steps.", "成百上千。"), ["1000"])
        self.assertEqual(subtitle_qa.detect_number_drift("There are 10000000 items.", "千万不要错过。"), ["10000000"])
        self.assertEqual(subtitle_qa.detect_number_drift("He is 10000 years old.", "万一出错了。"), ["10000"])
        self.assertEqual(subtitle_qa.detect_number_drift("Pick 1 or 2 items.", "选一个或两个。"), [])

    def test_detect_number_drift_unit_conversion_restraint_is_scoped(self) -> None:
        self.assertEqual(subtitle_qa.detect_number_drift("About 10 miles away.", "大约16公里外。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("About 10 miles away.", "大概十英里外。"), [])
        self.assertEqual(subtitle_qa.detect_number_drift("It took 15 minutes.", "约150分钟。"), ["15"])
        self.assertEqual(
            subtitle_qa.detect_number_drift("About 10 miles in 15 minutes.", "大约16公里，用了150分钟。"),
            ["15"],
        )
        # One converted metric target expression may only exempt one source imperial number
        self.assertEqual(
            subtitle_qa.detect_number_drift(
                "About 10 miles here and 500 miles there.",
                "大约16公里，那里有900英里。",
            ),
            ["500"],
        )

    def test_harness_lint_surfaces_number_drift_for_percent_to_multiplier(self) -> None:
        from subtitle_translation.harness.lint import lint_bundle_deliverables

        seg = TranscriptSegment(1, 0.0, 2.0, "It rose by 25%.")
        warnings = lint_bundle_deliverables(
            {1: {"whole": "增长了25倍。", "target_parts": ["增长了25倍"]}},
            {1: seg},
            source_lang_code="en",
            target_lang_code="zh",
        )
        self.assertTrue(any(w["code"] == "number_drift" and "25%" in w["message"] for w in warnings))

    def test_glossary_compliance_supports_short_aliases_curly_quotes_and_pangu_spacing(self) -> None:
        glossary = "\n".join(
            [
                "| 原词 | 推荐中文译名 | 考据与翻译说明 |",
                "| :--- | :--- | :--- |",
                "| `Shrek` | 《怪物史瑞克》 | 2001 年大片；首次提全称，后续口播可自然简称《史瑞克》。 |",
                "| `the long 1990s` | “漫长的90年代” | 文化史分期概念。 |",
                "| `end of history` | “历史的终结” | 福山名言。 |",
                "| `President George Bush` | 乔治·布什总统（或小布什总统） | 时任总统。 |",
                "| `VMAs` | MTV 音乐录影带大奖（VMA） | 颁奖礼。 |",
            ]
        )
        terms = subtitle_qa.parse_glossary_terms(glossary)

        # Short-form alias from column 3 passes cleanly, while totally wrong translation still fails
        self.assertEqual(
            subtitle_qa.check_glossary_compliance("Shrek was huge.", "《史瑞克》当时火遍全球", terms),
            [],
        )
        self.assertEqual(
            subtitle_qa.check_glossary_compliance("Shrek was huge.", "《怪物史瑞克》当时火遍全球", terms),
            [],
        )
        self.assertEqual(
            len(subtitle_qa.check_glossary_compliance("Shrek was huge.", "那部绿巨人动画火遍全球", terms)),
            1,
        )

        # Curly quotes stripped and Pangu space differences tolerated for CJK terms
        self.assertEqual(
            subtitle_qa.check_glossary_compliance(
                "It felt like the end of history in the long 1990s.",
                "那感觉仿佛迎来了「历史的终结」，也就是「漫长的 90 年代」",
                terms,
            ),
            [],
        )

        # Parenthetical short aliases and acronyms are recognized
        self.assertEqual(
            subtitle_qa.check_glossary_compliance(
                "President George Bush watched the VMAs.",
                "小布什总统看了 VMA 颁奖礼",
                terms,
            ),
            [],
        )


class DirectApiQaRepairTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = TranscriptContext.from_json("video.json", source_lang="en", target_lang="zh")
        s1 = TranscriptSegment(1, 0, 3, "Parakeet costs 1999 dollars.")
        s2 = TranscriptSegment(2, 3, 6, "Have a nice day.")
        for seg in (s1, s2):
            seg.segment_timing = {"quality": "pending", "text_planned": True}
        self.transcript = Transcript("video.json", "en", [s1, s2], {"_source_first_input": "source"})
        self.llm = FakeLLM()
        self.calls: list[dict] = []
        sleep = patch.object(time, "sleep")
        self.addCleanup(sleep.stop)
        sleep.start()

    def test_qa_repair_only_retries_flagged_items_once_and_accepts_fix(self) -> None:
        glossary = "| Parakeet | 鹦鹉引擎 |"
        repair_retry_templates = []

        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            if len(self.calls) == 1:
                ans = json.dumps({
                    "items": [
                        {"id": 1, "zh": "这个工具非常贵。"},
                        {"id": 2, "zh": "祝你今天愉快。"},
                    ]
                })
            else:
                repair_retry_templates.append(kwargs.get("retry_template"))
                ans = json.dumps({
                    "items": [{"id": 1, "zh": "鹦鹉引擎售价 1999 美元。"}]
                })
            assert validator is not None
            return ans, validator(ans)

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask):
            changed = bt.translate_events(
                self.transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
                glossary_markdown=glossary,
            )
        self.assertTrue(changed)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(repair_retry_templates), 1)
        self.assertEqual(repair_retry_templates[0].attempts, 1)
        self.assertEqual([i["id"] for i in self.calls[1]["items"]], [1])
        self.assertEqual(self.transcript.segments[0].translation, "鹦鹉引擎售价 1999 美元。")
        self.assertEqual(self.transcript.segments[1].translation, "祝你今天愉快。")

    def test_qa_repair_error_keeps_original_translation(self) -> None:
        glossary = "| Parakeet | 鹦鹉引擎 |"

        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            if len(self.calls) == 1:
                ans = json.dumps({
                    "items": [
                        {"id": 1, "zh": "这个工具非常贵。"},
                        {"id": 2, "zh": "祝你今天愉快。"},
                    ]
                })
                assert validator is not None
                return ans, validator(ans)
            raise RuntimeError("transient repair error")

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask):
            bt.translate_events(
                self.transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
                glossary_markdown=glossary,
            )
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.transcript.segments[0].translation, "这个工具非常贵。")

    def test_qa_repair_rejects_identical_or_worse_defects(self) -> None:
        glossary = "| Parakeet | 鹦鹉引擎 |"

        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            if len(self.calls) == 1:
                ans = json.dumps({
                    "items": [
                        {"id": 1, "zh": "这个工具非常贵。"},
                        {"id": 2, "zh": "祝你今天愉快。"},
                    ]
                })
            else:
                ans = json.dumps({
                    "items": [{"id": 1, "zh": "测试测试测试测试测试测试测试测试测试"}]
                })
            assert validator is not None
            return ans, validator(ans)

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask):
            bt.translate_events(
                self.transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
                glossary_markdown=glossary,
            )
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.transcript.segments[0].translation, "这个工具非常贵。")

        # Equal warning score ((0, 2) -> (0, 2)) must also be rejected.
        self.calls.clear()
        self.transcript.segments[0].translation = ""
        self.transcript.segments[0].translation_key = ""
        self.transcript.segments[1].translation = ""
        self.transcript.segments[1].translation_key = ""

        def ask_equal(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            if len(self.calls) == 1:
                ans = json.dumps({
                    "items": [
                        {"id": 1, "zh": "这个工具非常贵。"},
                        {"id": 2, "zh": "祝你今天愉快。"},
                    ]
                })
            else:
                ans = json.dumps({
                    "items": [{"id": 1, "zh": "这玩意儿太贵了。"}]
                })
            assert validator is not None
            return ans, validator(ans)

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask_equal):
            bt.translate_events(
                self.transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
                glossary_markdown=glossary,
            )
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.transcript.segments[0].translation, "这个工具非常贵。")

    def test_qa_repair_rolls_back_session_history_when_rejected(self) -> None:
        glossary = "| Parakeet | 鹦鹉引擎 |"
        captured_sessions: list[ChatSession] = []
        post_translate_messages: list[dict] = []

        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            captured_sessions.append(session)
            if len(self.calls) == 1:
                ans = json.dumps({
                    "items": [
                        {"id": 1, "zh": "这个工具非常贵。"},
                        {"id": 2, "zh": "祝你今天愉快。"},
                    ]
                })
                session.messages.append({"role": "user", "content": content})
                session.messages.append({"role": "assistant", "content": ans})
                post_translate_messages[:] = copy.deepcopy(session.messages)
            else:
                ans = json.dumps({
                    "items": [{"id": 1, "zh": "测试测试测试测试测试测试测试测试测试"}]
                })
                session.messages.append({"role": "user", "content": content})
                session.messages.append({"role": "assistant", "content": ans})
                session.last_prompt_tokens = 123
                session.usage_messages = 4
                session.request_start = 99.0
            assert validator is not None
            return ans, validator(ans)

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask):
            bt.translate_events(
                self.transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
                glossary_markdown=glossary,
            )
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.transcript.segments[0].translation, "这个工具非常贵。")
        session = captured_sessions[0]
        self.assertEqual(session.messages, post_translate_messages)
        self.assertIsNone(session.last_prompt_tokens)
        self.assertIsNone(session.usage_messages)
        self.assertIsNone(session.request_start)

    def test_qa_repair_disabled_issues_no_extra_call_and_logs_warning(self) -> None:
        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            ans = json.dumps({
                "items": [
                    {"id": 1, "zh": "这个工具非常贵。"},
                    {"id": 2, "zh": "祝你今天愉快。"},
                ]
            })
            assert validator is not None
            return ans, validator(ans)

        stderr = io.StringIO()
        with (
            patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask),
            patch("sys.stderr", stderr),
        ):
            bt.translate_events(
                self.transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=False,
                glossary_markdown="| Parakeet | 鹦鹉引擎 |",
            )
        self.assertEqual(len(self.calls), 1)
        self.assertIn("number_drift", stderr.getvalue())
        self.assertIn("glossary_term_mismatch", stderr.getvalue())

    def test_qa_repair_flags_and_fixes_15_to_150_drift(self) -> None:
        s1 = TranscriptSegment(1, 0, 3, "It took 15 minutes.")
        s1.segment_timing = {"quality": "pending", "text_planned": True}
        transcript = Transcript("video.json", "en", [s1], {"_source_first_input": "source"})

        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            if len(self.calls) == 1:
                ans = json.dumps({"items": [{"id": 1, "zh": "耗时150分钟。"}]})
            else:
                ans = json.dumps({"items": [{"id": 1, "zh": "耗时十五分钟。"}]})
            assert validator is not None
            return ans, validator(ans)

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask):
            bt.translate_events(
                transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
            )
        self.assertEqual(len(self.calls), 2)
        self.assertIn("15", self.calls[1]["items"][0]["qa_issues"][0])
        self.assertEqual(transcript.segments[0].translation, "耗时十五分钟。")

    def test_qa_repair_rejects_candidate_that_introduces_new_number_drift(self) -> None:
        glossary = "| Parakeet | 鹦鹉引擎 |\n| SubFlow | 字幕流 |"
        s1 = TranscriptSegment(1, 0, 3, "Parakeet and SubFlow took 15 minutes.")
        s1.segment_timing = {"quality": "pending", "text_planned": True}
        transcript = Transcript("video.json", "en", [s1], {"_source_first_input": "source"})

        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            if len(self.calls) == 1:
                # 2 glossary_term_mismatch warnings, 0 number_drift
                ans = json.dumps({"items": [{"id": 1, "zh": "这两个工具耗时15分钟。"}]})
            else:
                # Fixes both glossary terms (score (0, 2) -> (0, 1)) BUT introduces new number_drift (15 -> 150)!
                ans = json.dumps({"items": [{"id": 1, "zh": "鹦鹉引擎和字幕流耗时150分钟。"}]})
            assert validator is not None
            return ans, validator(ans)

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask):
            bt.translate_events(
                transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
                glossary_markdown=glossary,
            )
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(transcript.segments[0].translation, "这两个工具耗时15分钟。")

    def test_qa_repair_rejects_candidate_swapping_or_adding_drift_when_already_drifting(self) -> None:
        glossary = "| Parakeet | 鹦鹉引擎 |\n| SubFlow | 字幕流 |"
        s1 = TranscriptSegment(1, 0, 3, "RTX 5090 on Parakeet and SubFlow costs 1999.")
        s1.segment_timing = {"quality": "pending", "text_planned": True}
        transcript = Transcript("video.json", "en", [s1], {"_source_first_input": "source"})

        def ask(session, content, validator=None, **kwargs):
            payload = json.loads(content)
            self.calls.append(copy.deepcopy(payload))
            if len(self.calls) == 1:
                # 2 glossary mismatches + 1 number_drift (missing 1999)
                ans = json.dumps({"items": [{"id": 1, "zh": "这两个工具支持RTX 5090。"}]})
            else:
                # Fixes both glossary terms (score (0,3)->(0,1)) and keeps 1999 missing,
                # BUT newly drops 5090! Multiset drift guard MUST reject this.
                ans = json.dumps({"items": [{"id": 1, "zh": "鹦鹉引擎和字幕流很贵。"}]})
            assert validator is not None
            return ans, validator(ans)

        with patch.object(ChatSession, "ask_validated", autospec=True, side_effect=ask):
            bt.translate_events(
                transcript,
                self.ctx,
                self.llm,
                "style",
                split_enabled=False,
                qa_repair=True,
                glossary_markdown=glossary,
            )
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(transcript.segments[0].translation, "这两个工具支持RTX 5090。")

    def test_translate_cli_wires_qa_repair_env_and_strips_fallback_marker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_json = root / "video.json"
            src_json.write_text(
                json.dumps(
                    {
                        "language": "en",
                        "segments": [
                            {"id": 1, "start": 0.0, "end": 2.0, "text": "Parakeet runs fast."}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            tpl = root / "template.ass"
            tpl.write_text(
                "[Script Info]\nTitle:\nScriptType: v4.00+\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname\nStyle: bi-zh,Arial\nStyle: bi-en,Arial\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
                encoding="utf-8",
            )
            glossary_file = root / "glossary.md"
            glossary_file.write_text(
                f"{GLOSSARY_FALLBACK_MARKER}\n| Parakeet | 鹦鹉引擎 |\n",
                encoding="utf-8",
            )
            captured: list[dict] = []

            def fake_translate_events(*args, **kwargs):
                captured.append(dict(kwargs))
                return False

            base_env = {
                "TRANSLATE_PROVIDER": "deepseek",
                "DEEPSEEK_API_KEY": "sk-test",
                "MFA_ENABLED": "0",
                "PIPELINE_SKIP_KNOWLEDGE": "1",
                "PIPELINE_SKIP_SCENE_DETECTION": "1",
                "PROOFREAD": "0",
                "SPLIT_ENABLED": "0",
            }
            for env_extra, expected_flag in (({}, False), ({"TRANSLATE_QA_REPAIR": "1"}, True)):
                captured.clear()
                env = {**base_env, **env_extra}
                with (
                    patch.dict("os.environ", {"SUBTITLE_TRANSLATION_PROJECT_DIR": str(root)}),
                    patch.object(t, "load_env", return_value=env),
                    patch.object(t, "translate_llm_from_env", return_value=FakeLLM()),
                    patch.object(bt, "translate_events", side_effect=fake_translate_events),
                    patch.object(t, "export_subtitles"),
                ):
                    t.main([str(src_json), "-t", str(tpl)])
                self.assertEqual(len(captured), 1)
                self.assertIs(captured[0]["qa_repair"], expected_flag)
                self.assertEqual(captured[0]["glossary_markdown"], "| Parakeet | 鹦鹉引擎 |")


class MonitorSemanticQcTests(unittest.TestCase):
    def test_monitor_load_subtitle_document_populates_read_time_qa_flags_without_modifying_disk(self) -> None:
        from subtitle_translation.gui.subtitle_studio import load_subtitle_document

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_dir = root / "proj"
            proj_dir.mkdir()
            (proj_dir / ".env").write_text("SOURCE_LANG=en\nTARGET_LANG=zh\n", encoding="utf-8")

            vid_dir = root / "video_proj"
            vid_dir.mkdir()
            (vid_dir / "glossary.md").write_text(
                f"{GLOSSARY_FALLBACK_MARKER}\n| Parakeet | 鹦鹉引擎 |\n",
                encoding="utf-8",
            )

            sub_path = vid_dir / "demo.beautified.json"
            payload = {
                "language": "en",
                "subtitle_languages": {"source": "en", "target": "zh"},
                "pipeline": {"source": "translate_srt.py", "format": "json-first-transcript"},
                "segments": [
                    {
                        "id": 1,
                        "start": 0.0,
                        "end": 4.0,
                        "text": "Parakeet hit 2048 tokens.",
                        "translation": "新引擎表现不错。",
                        "event_plan_key": "ep-1",
                        "translation_key": "tr-1",
                        "split_events": [
                            {
                                "id": "1:0",
                                "start": 0.0,
                                "end": 4.0,
                                "en": "Parakeet hit 2048 tokens.",
                                "zh": "新引擎表现不错。",
                                "source_range": [0, 25],
                            }
                        ],
                    },
                    {
                        "id": 2,
                        "start": 4.0,
                        "end": 7.0,
                        "text": "Hello world.",
                        "translation": "测试测试测试测试测试测试测试测试测试",
                        "event_plan_key": "ep-2",
                        "translation_key": "tr-2",
                        "split_events": [
                            {
                                "id": "2:0",
                                "start": 4.0,
                                "end": 7.0,
                                "en": "Hello world.",
                                "zh": "测试测试测试测试测试测试测试测试测试",
                                "source_range": [0, 12],
                            }
                        ],
                    },
                    {
                        "id": 3,
                        "start": 7.0,
                        "end": 10.0,
                        "text": "Clean line.",
                        "translation": "正常字幕。",
                        "event_plan_key": "ep-3",
                        "translation_key": "tr-3",
                        "split_events": [
                            {
                                "id": "3:0",
                                "start": 7.0,
                                "end": 10.0,
                                "en": "Clean line.",
                                "zh": "正常字幕。",
                                "source_range": [0, 11],
                            }
                        ],
                    },
                ],
            }
            sub_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            before_bytes = sub_path.read_bytes()

            doc = load_subtitle_document(sub_path, proj_dir)

            self.assertEqual(sub_path.read_bytes(), before_bytes)
            self.assertNotIn("qa_flags", sub_path.read_text(encoding="utf-8"))
            self.assertEqual(doc["stats"]["qa_issues"], 2)

            ev1_flags = {f["code"]: f for f in doc["segments"][0]["split_events"][0]["qa_flags"]}
            self.assertIn("glossary_term_mismatch", ev1_flags)
            self.assertIn("number_drift", ev1_flags)
            self.assertEqual(ev1_flags["glossary_term_mismatch"]["severity"], "warn")
            self.assertEqual(ev1_flags["number_drift"]["severity"], "warn")

            ev2_flags = {f["code"]: f for f in doc["segments"][1]["split_events"][0]["qa_flags"]}
            self.assertIn("repetition_degradation", ev2_flags)
            self.assertEqual(ev2_flags["repetition_degradation"]["severity"], "danger")

            ev3_flags = doc["segments"][2]["split_events"][0]["qa_flags"]
            self.assertEqual(ev3_flags, [])

    def test_monitor_load_subtitle_document_uses_display_en_and_zh_visual_width(self) -> None:
        from subtitle_translation.gui.subtitle_studio import load_subtitle_document

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_dir = root / "proj"
            proj_dir.mkdir()
            vid_dir = root / "video_proj"
            vid_dir.mkdir()
            (vid_dir / "glossary.md").write_text("| Parakeet | 鹦鹉引擎 |\n", encoding="utf-8")
            sub_path = vid_dir / "demo.beautified.json"
            payload = {
                "language": "en",
                "subtitle_languages": {"source": "en", "target": "zh"},
                "pipeline": {"source": "translate_srt.py", "format": "json-first-transcript"},
                "segments": [
                    {
                        "id": 1,
                        "start": 0.0,
                        "end": 5.0,
                        "text": "Parakeet works.",
                        "translation": "这是一条非常非常非常非常非常非常非常非常非常非常非常非常非常非常长的字幕",
                        "event_plan_key": "ep-1",
                        "translation_key": "tr-1",
                        "split_events": [
                            {
                                "id": "1:0",
                                "start": 0.0,
                                "end": 5.0,
                                "en": "Parakeet works.",
                                "display_en": "It works.",
                                "zh": "这是一条非常非常非常非常非常非常非常非常非常非常非常非常非常非常长的字幕",
                                "source_range": [0, 15],
                            }
                        ],
                    }
                ],
            }
            sub_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            doc = load_subtitle_document(sub_path, proj_dir)
            ev_flags = [f["code"] for f in doc["segments"][0]["split_events"][0]["qa_flags"]]
            self.assertNotIn("glossary_term_mismatch", ev_flags)
            self.assertIn("overwide_target", ev_flags)

    def test_monitor_load_subtitle_document_flags_number_drift_despite_ordinal(self) -> None:
        from subtitle_translation.gui.subtitle_studio import load_subtitle_document

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_dir = root / "proj"
            proj_dir.mkdir()
            vid_dir = root / "video_proj"
            vid_dir.mkdir()
            sub_path = vid_dir / "demo.beautified.json"
            payload = {
                "language": "en",
                "subtitle_languages": {"source": "en", "target": "zh"},
                "pipeline": {"source": "translate_srt.py", "format": "json-first-transcript"},
                "segments": [
                    {
                        "id": 1,
                        "start": 0.0,
                        "end": 4.0,
                        "text": "It premiered in 1986.",
                        "translation": "这部片子于1987年第一次公映。",
                        "event_plan_key": "ep-1",
                        "translation_key": "tr-1",
                        "split_events": [
                            {
                                "id": "1:0",
                                "start": 0.0,
                                "end": 4.0,
                                "en": "It premiered in 1986.",
                                "zh": "这部片子于1987年第一次公映。",
                                "source_range": [0, 21],
                            }
                        ],
                    }
                ],
            }
            sub_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            doc = load_subtitle_document(sub_path, proj_dir)
            ev_flags = {f["code"]: f for f in doc["segments"][0]["split_events"][0]["qa_flags"]}
            self.assertIn("number_drift", ev_flags)
            self.assertIn("1986", ev_flags["number_drift"]["message"])

    def test_p1c_signs_units_conversions_repair_harness_and_monitor_split_recheck(self) -> None:
        from subtitle_translation.gui.subtitle_studio import load_subtitle_document
        from subtitle_translation.harness.lint import lint_bundle_deliverables

        # 1. Four new failure pairs from P1-C handoff matrix
        self.assertEqual(subtitle_qa.detect_number_drift("It took 15 minutes.", "耗时15小时。"), ["15"])
        self.assertEqual(subtitle_qa.detect_number_drift("The temperature dropped to -20 degrees.", "气温降到了20度。"), ["-20"])
        self.assertEqual(subtitle_qa.detect_number_drift("About 10 miles away.", "大约9999公里外。"), ["10"])
        self.assertEqual(subtitle_qa.detect_number_drift("The show ran for 90 minutes.", "节目时长1小时30分钟。"), [])

        # 2. Valid expressions must return [] (zero false positives)
        for src, tgt in (
            ("It took 15 minutes.", "耗时15分钟。"),
            ("It took 15 minutes.", "耗时十五分钟。"),
            ("The temperature dropped to -20 degrees.", "气温降到了零下20度。"),
            ("The temperature dropped to -20 degrees.", "气温降到了-20度。"),
            ("The temperature dropped to -20 degrees.", "气温降到了负二十度。"),
            ("About 10 miles away.", "大约16公里外。"),
            ("About 10 miles away.", "约16公里外。"),
            ("The show ran for 90 minutes.", "节目时长一个半小时。"),
            ("The show ran for 90 minutes.", "节目时长1.5小时。"),
            ("It lasted 30 minutes.", "持续了半小时。"),
            ("It lasted 120 minutes.", "持续了2小时。"),
            ("It lasted 90 seconds.", "持续了1分30秒。"),
            ("It is 68 degrees Fahrenheit.", "现在约20摄氏度。"),
            ("Range is 10-20 minutes.", "范围是10到20分钟。"),
            ("Keep COVID-19 safe.", "做好COVID-19防护。"),
        ):
            with self.subTest(valid=(src, tgt)):
                self.assertEqual(subtitle_qa.detect_number_drift(src, tgt), [])

        # 3. Wrong conversions or partial masking in same sentence must still be flagged
        for src, tgt, expected in (
            ("The show ran for 90 minutes.", "节目时长2小时30分钟。", ["90"]),
            ("The show ran for 90 minutes and the break was 30 minutes.", "节目时长1小时30分钟。", ["30"]),
            ("About 10 miles in 15 minutes.", "大约16公里，耗时15小时。", ["15"]),
            ("It is 68 degrees Fahrenheit.", "现在约200摄氏度。", ["68"]),
        ):
            with self.subTest(invalid=(src, tgt)):
                self.assertEqual(subtitle_qa.detect_number_drift(src, tgt), expected)

        # 4. Direct-API repair: valid duration/distance conversions trigger 0 repair calls,
        # while unit mismatch / dropped sign / absurd conversion DO trigger repair.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = TranscriptContext.from_json(str(root / "demo.json"), source_lang="en", target_lang="zh")
            s_valid = TranscriptSegment(1, 0, 3, "The show ran for 90 minutes and covered 10 miles.")
            s_bad = TranscriptSegment(2, 3, 6, "It took 15 minutes at -20 degrees.")
            for seg in (s_valid, s_bad):
                seg.segment_timing = {"quality": "pending", "text_planned": True}
            tr = Transcript(str(root / "demo.json"), "en", [s_valid, s_bad], {"_source_first_input": "src"})

            call_items: list[list[int]] = []

            def fake_ask(session, content, validator=None, **kwargs):
                payload = json.loads(content)
                ids = [item["id"] for item in payload["items"]]
                call_items.append(ids)
                if len(call_items) == 1:
                    ans = json.dumps({
                        "items": [
                            {"id": 1, "zh": "节目时长1小时30分钟，行程约16公里。"},
                            {"id": 2, "zh": "在20度下耗时15小时。"},
                        ]
                    }, ensure_ascii=False)
                else:
                    ans = json.dumps({
                        "items": [
                            {"id": 2, "zh": "在零下20度下耗时15分钟。"},
                        ]
                    }, ensure_ascii=False)
                return ans, validator(ans)

            with patch.object(time, "sleep"), patch.object(ChatSession, "ask_validated", autospec=True, side_effect=fake_ask):
                bt.translate_events(tr, ctx, FakeLLM(), "style", None, split_enabled=False, qa_repair=True)
            # Round 1 translates [1, 2]; Round 2 repairs ONLY [2] (NOT valid conversion [1]!)
            self.assertEqual(call_items, [[1, 2], [2]])
            self.assertEqual(tr.segments[0].translation, "节目时长1小时30分钟，行程约16公里。")
            self.assertEqual(tr.segments[1].translation, "在零下20度下耗时15分钟。")

        # 5. Harness lint surfaces unit/sign/absurd-conversion warnings and does not warn on valid duration conversion
        seg_bad = TranscriptSegment(1, 0.0, 2.0, "The temperature dropped to -20 degrees.")
        seg_good = TranscriptSegment(2, 2.0, 4.0, "The show ran for 90 minutes.")
        harness_warns = lint_bundle_deliverables(
            {
                1: {"whole": "气温降到了20度。", "target_parts": ["气温降到了20度"]},
                2: {"whole": "节目时长1小时30分钟。", "target_parts": ["节目时长1小时30分钟"]},
            },
            {1: seg_bad, 2: seg_good},
            source_lang_code="en",
            target_lang_code="zh",
        )
        drift_sids = [w["sentence_id"] for w in harness_warns if w["code"] == "number_drift"]
        self.assertEqual(drift_sids, [1])

        # 6. Monitor read-time QA rechecks split cues at whole-sentence level without masking real defects
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_dir = root / "proj"
            proj_dir.mkdir()
            vid_dir = root / "video_proj"
            vid_dir.mkdir()
            sub_path = vid_dir / "demo.beautified.json"
            payload = {
                "language": "en",
                "subtitle_languages": {"source": "en", "target": "zh"},
                "pipeline": {"source": "translate_srt.py", "format": "json-first-transcript"},
                "segments": [
                    {
                        "id": 1,
                        "start": 0.0,
                        "end": 4.0,
                        "text": "After waiting 15 minutes, the bus finally arrived.",
                        "translation": "我们终于等到了车，足足等了15分钟。",
                        "event_plan_key": "ep-1",
                        "translation_key": "tr-1",
                        "split_events": [
                            {"id": "1:0", "start": 0.0, "end": 2.0, "en": "After waiting 15 minutes,", "zh": "我们终于等到了车", "source_range": [0, 25]},
                            {"id": "1:1", "start": 2.0, "end": 4.0, "en": "the bus finally arrived.", "zh": "足足等了15分钟", "source_range": [25, 50]},
                        ],
                    },
                    {
                        "id": 2,
                        "start": 4.0,
                        "end": 8.0,
                        "text": "About 10 miles away, it took 15 minutes.",
                        "translation": "大约16公里外，耗时15小时。",
                        "event_plan_key": "ep-2",
                        "translation_key": "tr-2",
                        "split_events": [
                            {"id": "2:0", "start": 4.0, "end": 6.0, "en": "About 10 miles away,", "zh": "大约16公里外", "source_range": [0, 20]},
                            {"id": "2:1", "start": 6.0, "end": 8.0, "en": "it took 15 minutes.", "zh": "耗时15小时", "source_range": [20, 40]},
                        ],
                    },
                ],
            }
            sub_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            doc = load_subtitle_document(sub_path, proj_dir)
            seg1_codes = [f["code"] for ev in doc["segments"][0]["split_events"] for f in ev["qa_flags"]]
            self.assertNotIn("number_drift", seg1_codes)
            seg2_ev0_codes = [f["code"] for f in doc["segments"][1]["split_events"][0]["qa_flags"]]
            seg2_ev1_codes = [f["code"] for f in doc["segments"][1]["split_events"][1]["qa_flags"]]
            self.assertNotIn("number_drift", seg2_ev0_codes)
            self.assertIn("number_drift", seg2_ev1_codes)


class ProjectMetadataGuardTests(unittest.TestCase):
    def test_read_video_metadata_fields_ignores_non_dict_info_json(self) -> None:
        from subtitle_translation.project_metadata import read_video_metadata_fields

        for raw_payload in ("[]", "null", '"string"'):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src_json = root / "demo.json"
                src_json.write_text("{}", encoding="utf-8")
                ctx = TranscriptContext.from_json(str(src_json), source_lang="en", target_lang="zh")
                Path(ctx.info_json).write_text(raw_payload, encoding="utf-8")

                fields = read_video_metadata_fields(ctx)
                self.assertEqual(fields["title"], ctx.base)
                self.assertEqual(fields["webpage_url"], "")
                self.assertEqual(fields["uploader"], "")
                self.assertEqual(fields["upload_time"], "")
                self.assertEqual(fields["tags"], [])


if __name__ == "__main__":
    unittest.main()

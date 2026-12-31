import unittest
from types import SimpleNamespace

from subtitle_translation.model_context import estimate
from subtitle_translation.translation_context import TranslationContext


class TranslationContextTests(unittest.TestCase):
    def test_budget_without_usage_reserves_output_and_preserves_system(self):
        policy = TranslationContext(1000, "en", "zh", {"max_completion_tokens": 500})
        system = {"role": "system", "content": "glossary"}
        history = [system, {"role": "user", "content": "x" * 500}, {"role": "assistant", "content": "a" * 300}]
        session = SimpleNamespace(messages=history, last_prompt_tokens=None)
        policy.remember(1, "hello", "你好")
        policy.prepare(session, "short")
        self.assertEqual(len(session.messages[1]["content"]), 500)
        policy.prepare(session, "文" * 130)
        self.assertIs(session.messages[0], system)
        self.assertIn("hello", session.messages[1]["content"])
        policy.prepare(session, "文" * 400)
        self.assertEqual(session.messages, [system])
        self.assertGreater(estimate("文" * 130), estimate("a" * 130))

    def test_remember_replaces_existing_item_id_without_duplicating(self):
        policy = TranslationContext(2000, "en", "zh", {})
        policy.remember(1, "Parakeet costs 1999 dollars.", "这个工具非常贵。")
        policy.remember(2, "Have a nice day.", "祝你今天愉快。")
        policy.remember(1, "Parakeet costs 1999 dollars.", "鹦鹉引擎售价 1999 美元。")
        self.assertEqual(
            list(policy.recent),
            [
                (1, "Parakeet costs 1999 dollars.", "鹦鹉引擎售价 1999 美元。"),
                (2, "Have a nice day.", "祝你今天愉快。"),
            ],
        )

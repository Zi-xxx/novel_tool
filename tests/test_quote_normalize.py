from __future__ import annotations

import unittest

from core.rule_base import Context
from rules.quote_normalize import QuoteNormalizeRule


class QuoteNormalizeRuleTests(unittest.TestCase):
    def apply(self, text: str, **options: object) -> tuple[str, Context]:
        config = {"quote_normalize": options} if options else {}
        ctx = Context(config=config)
        result = QuoteNormalizeRule().apply(text, ctx)
        return result, ctx

    def test_default_corner_style_converts_variants(self) -> None:
        source = '他低声说："你好，“世界”。"\n「保留」与‘重点’'
        expected = '他低声说：「你好，「世界」。」\n「保留」与『重点』'

        result, ctx = self.apply(source)

        self.assertEqual(result, expected)
        self.assertEqual(
            ctx.report["quote_normalize"],
            {
                "target_style": "corner",
                "converted": 6,
                "by_source": {'"': 2, "“": 1, "”": 1, "‘": 1, "’": 1},
                "unbalanced": {},
            },
        )

    def test_curly_style_converts_corner_and_fullwidth_straight_quotes(self) -> None:
        result, ctx = self.apply(
            "「她说『好』」和＂直引号＂", target_style="curly"
        )

        self.assertEqual(result, "“她说‘好’”和“直引号”")
        report = ctx.report["quote_normalize"]
        self.assertEqual(report["target_style"], "curly")
        self.assertEqual(report["converted"], 6)
        self.assertEqual(report["by_source"], {"「": 1, "」": 1, "『": 1, "』": 1, "＂": 2})

    def test_odd_straight_quote_is_left_untouched_and_reported(self) -> None:
        source = '他说："只有开引号'

        result, ctx = self.apply(source)

        self.assertEqual(result, source)
        self.assertEqual(
            ctx.report["quote_normalize"],
            {
                "target_style": "corner",
                "converted": 0,
                "by_source": {},
                "unbalanced": {'"': 1},
            },
        )

    def test_odd_straight_quote_does_not_affect_other_quotes(self) -> None:
        source = '"落单 和 “成对”'

        result, ctx = self.apply(source)

        self.assertEqual(result, '"落单 和 「成对」')
        report = ctx.report["quote_normalize"]
        self.assertEqual(report["converted"], 2)
        self.assertEqual(report["unbalanced"], {'"': 1})

    def test_no_quotes_still_writes_report_and_keeps_text(self) -> None:
        result, ctx = self.apply("没有任何引号的正文。")

        self.assertEqual(result, "没有任何引号的正文。")
        self.assertEqual(
            ctx.report["quote_normalize"],
            {
                "target_style": "corner",
                "converted": 0,
                "by_source": {},
                "unbalanced": {},
            },
        )

    def test_ascii_apostrophes_are_not_treated_as_quotes(self) -> None:
        source = "It's fine, isn't it?"

        result, ctx = self.apply(source)

        self.assertEqual(result, source)
        self.assertEqual(ctx.report["quote_normalize"]["converted"], 0)
        self.assertEqual(ctx.report["quote_normalize"]["unbalanced"], {})

    def test_english_quotes_and_apostrophes(self) -> None:
        result, ctx = self.apply(
            "He said 'Don't go.' and 'hello'."
        )
        self.assertEqual(result, "He said 『Don't go.』 and 『hello』.")
        self.assertEqual(
            ctx.report["quote_normalize"],
            {
                "target_style": "corner",
                "converted": 4,
                "by_source": {"'": 4},
                "unbalanced": {},
            },
        )

        result, ctx = self.apply("‘Don’t go,’ she said.")
        self.assertEqual(result, "『Don’t go,』 she said.")
        self.assertEqual(ctx.report["quote_normalize"]["converted"], 2)
        self.assertEqual(ctx.report["quote_normalize"]["by_source"], {"‘": 1, "’": 1})
        self.assertEqual(ctx.report["quote_normalize"]["unbalanced"], {})

        result, ctx = self.apply('"Don\'t go."', target_style="curly")
        self.assertEqual(result, "“Don't go.”")
        self.assertEqual(ctx.report["quote_normalize"]["by_source"], {'"': 2})

    def test_odd_straight_single_quote_is_left_untouched(self) -> None:
        source = "He said 'hello"

        result, ctx = self.apply(source)

        self.assertEqual(result, source)
        self.assertEqual(
            ctx.report["quote_normalize"],
            {
                "target_style": "corner",
                "converted": 0,
                "by_source": {},
                "unbalanced": {"'": 1},
            },
        )

    def test_invalid_target_style_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "target_style"):
            self.apply("正文", target_style="straight")


if __name__ == "__main__":
    unittest.main()

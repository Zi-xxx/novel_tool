from __future__ import annotations

import unittest
from pathlib import Path

from core.io import read_text
from core.pipeline import Pipeline
from core.rule_base import Context
from rules.quote_classify import QuoteClassifyRule
from rules.quote_signals import _window_after, _window_before

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_WORDLISTS = {
    "sv": ["说", "道", "低声", "嘀咕", "追问"],
    "nt": ["所谓", "是个", "叫做"],
}
DEFAULT_OPTIONS = {
    "context_chars": 8,
    "speech_verbs": "sv",
    "non_dialogue_triggers": "nt",
}


def classify(
    text: str,
    *,
    options: dict[str, object] | None = None,
    wordlists: dict[str, list[str]] | None = None,
) -> tuple[str, Context]:
    ctx = Context(
        config={
            "quote_classify": dict(DEFAULT_OPTIONS if options is None else options)
        },
        wordlists=dict(DEFAULT_WORDLISTS if wordlists is None else wordlists),
    )
    result = QuoteClassifyRule().apply(text, ctx)
    return result, ctx


class QuoteClassifyRuleTests(unittest.TestCase):
    def test_dialogue_via_speech_verb_with_derived_dao_suffix(self) -> None:
        source = '他低声道“快走”'

        result, ctx = classify(source)

        self.assertIs(result, source)
        self.assertEqual(
            ctx.classifications,
            [
                {
                    "start": 4,
                    "end": 8,
                    "content": "快走",
                    "context": "他低声道",
                    "label": "dialogue",
                    "matched_rule": "speech_verb:低声道",
                }
            ],
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["text_length"], len(source))
        self.assertEqual(
            (report["context_chars"], report["total"], report["counts"], report["propagated"]),
            (8, 1, {"dialogue": 1, "special": 0, "unknown": 0}, 0),
        )
        self.assertEqual(report["by_matched_rule"]["speech_verb"], 1)
        self.assertEqual(report["speech_verb_hits"], {"低声道": 1})
        self.assertEqual(report["speech_verb_excluded"], {})
        self.assertEqual(report["unknown_items"], [])
        self.assertEqual(report["unknown_omitted"], 0)

    def test_dialogue_via_adjacent_colon(self) -> None:
        source = "屏幕显示：“提示内容很长”"

        result, ctx = classify(source)

        self.assertEqual(result, source)
        self.assertEqual(len(ctx.classifications), 1)
        record = ctx.classifications[0]
        self.assertEqual(record["start"], 5)
        self.assertEqual(record["end"], 13)
        self.assertEqual(record["content"], "提示内容很长")
        self.assertEqual(record["context"], "屏幕显示：")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "colon")

    def test_dialogue_via_colon_before_whitespace_or_newline(self) -> None:
        source = "屏幕显示：\n  “提示内容很长”"

        _, ctx = classify(source)

        record = ctx.classifications[0]
        self.assertEqual(record["start"], 8)
        self.assertEqual(record["end"], 16)
        self.assertEqual(record["context"], "屏幕显示：\n  ")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "colon")

    def test_special_via_non_dialogue_trigger(self) -> None:
        source = "这所谓“绝对防御位置”"

        result, ctx = classify(source)

        self.assertEqual(result, source)
        self.assertEqual(
            ctx.classifications,
            [
                {
                    "start": 3,
                    "end": 11,
                    "content": "绝对防御位置",
                    "context": "这所谓",
                    "label": "special",
                    "matched_rule": "non_dialogue_trigger:所谓",
                }
            ],
        )

    def test_single_char_triggers_require_adjacency_while_multi_char_use_window(
        self,
    ) -> None:
        wordlists = {
            "sv": DEFAULT_WORDLISTS["sv"],
            "nt": ["所谓", "的", "成"],
        }
        options = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
        }

        # 单字触发词紧邻开引号前命中
        _, ctx = classify(
            "一样的“唐妩姐姐”", options=options, wordlists=wordlists
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("special", "non_dialogue_trigger:的"),
        )

        _, ctx = classify(
            "已经把对手变成“蒸汽姬”", options=options, wordlists=wordlists
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("special", "non_dialogue_trigger:成"),
        )

        # 单字只在窗口内出现、并不紧邻开引号：不误触发
        _, ctx = classify(
            "她买的花“很漂亮”", options=options, wordlists=wordlists
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("unknown", "fallback"),
        )

        # 多字触发词仍在窗口内任意位置命中（“所谓”与引号间隔“的”）
        _, ctx = classify(
            "这所谓的“绝对防御位置”很长",
            options=options,
            wordlists=wordlists,
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("special", "non_dialogue_trigger:所谓"),
        )

    def test_post_quote_trigger_marks_attributive_quotes_as_special(self) -> None:
        wordlists = {
            "sv": DEFAULT_WORDLISTS["sv"],
            "nt": ["所谓"],
            "pq": ["的", "地", "一样"],
        }
        base_options = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
        }
        options = {**base_options, "post_quote_triggers": "pq"}

        source = "大有一副“有本事冲我来，别碰我的安安”的英勇就义架势。"
        # 未配置后置触发词表时保持原行为
        _, ctx = classify(source, options=base_options, wordlists=wordlists)
        self.assertEqual(ctx.classifications[0]["label"], "unknown")
        self.assertEqual(ctx.classifications[0]["matched_rule"], "fallback")

        # 闭引号后紧跟“的”：作定语/称谓，归 special
        _, ctx = classify(source, options=options, wordlists=wordlists)
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("special", "post_quote_trigger:的"),
        )

        # 行首绰号引号后接“的+人物”，不应被误判为 line_start_quote 对话
        _, ctx = classify(
            "“蒸汽姬”的许嘉怡歪了歪脑袋。",
            options=options,
            wordlists=wordlists,
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("special", "post_quote_trigger:的"),
        )

        # 强对话信号（言语动词 / 冒号）仍优先于后置触发词
        _, ctx = classify(
            "他低声道“快走”的瞬间", options=options, wordlists=wordlists
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("dialogue", "speech_verb:低声道"),
        )

        _, ctx = classify(
            "屏幕显示：“提示内容很长”的说明",
            options=options,
            wordlists=wordlists,
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("dialogue", "colon"),
        )

    def test_consistent_special_propagates_to_unknown_occurrences(self) -> None:
        wordlists = {
            "sv": DEFAULT_WORDLISTS["sv"],
            "nt": ["所谓", "成"],
            "pq": ["的"],
        }
        options = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
            "post_quote_triggers": "pq",
        }

        # 后出现的 special 可以向前传播给先前无上下文线索的同一内容
        _, ctx = classify(
            "她是“蒸汽姬”。后来她已经烧成“蒸汽姬”。",
            options=options,
            wordlists=wordlists,
        )
        self.assertEqual(
            [record["label"] for record in ctx.classifications],
            ["special", "special"],
        )
        self.assertEqual(
            [record["matched_rule"] for record in ctx.classifications],
            [
                "consistent_special:non_dialogue_trigger:成",
                "non_dialogue_trigger:成",
            ],
        )
        self.assertEqual(
            ctx.report["quote_classify"]["counts"],
            {"dialogue": 0, "special": 2, "unknown": 0},
        )
        self.assertEqual(ctx.report["quote_classify"]["propagated"], 1)

        # 传播也可以由前向后
        _, ctx = classify(
            "她已经烧成“蒸汽姬”。而她也是“蒸汽姬”。",
            options=options,
            wordlists=wordlists,
        )
        self.assertEqual(
            [record["label"] for record in ctx.classifications],
            ["special", "special"],
        )
        self.assertEqual(
            ctx.classifications[1]["matched_rule"],
            "consistent_special:non_dialogue_trigger:成",
        )
        self.assertEqual(ctx.report["quote_classify"]["propagated"], 1)

        # 没有任何一次 special 时，重复内容仍保持 unknown
        _, ctx = classify(
            "她是“蒸汽姬”。而她也是“蒸汽姬”。",
            options=options,
            wordlists=wordlists,
        )
        self.assertEqual(
            [record["label"] for record in ctx.classifications],
            ["unknown", "unknown"],
        )
        self.assertEqual(ctx.report["quote_classify"]["propagated"], 0)

    def test_consistency_propagation_does_not_override_dialogue(self) -> None:
        wordlists = {"sv": DEFAULT_WORDLISTS["sv"], "nt": ["成"], "pq": ["的"]}
        options = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
            "post_quote_triggers": "pq",
        }
        _, ctx = classify(
            "她已经烧成“蒸汽姬”。\n“蒸汽姬”\n",
            options=options,
            wordlists=wordlists,
        )
        self.assertEqual(
            [record["label"] for record in ctx.classifications],
            ["special", "dialogue"],
        )
        self.assertEqual(
            [record["matched_rule"] for record in ctx.classifications],
            ["non_dialogue_trigger:成", "standalone_line"],
        )
        self.assertEqual(ctx.report["quote_classify"]["propagated"], 0)

    def test_consistency_propagation_can_be_disabled(self) -> None:
        wordlists = {"sv": DEFAULT_WORDLISTS["sv"], "nt": ["成"], "pq": ["的"]}
        options = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
            "post_quote_triggers": "pq",
            "consistency_propagation": False,
        }
        _, ctx = classify(
            "她是“蒸汽姬”。后来她已经烧成“蒸汽姬”。",
            options=options,
            wordlists=wordlists,
        )
        self.assertEqual(
            [record["label"] for record in ctx.classifications],
            ["unknown", "special"],
        )
        self.assertEqual(
            [record["matched_rule"] for record in ctx.classifications],
            ["fallback", "non_dialogue_trigger:成"],
        )
        self.assertEqual(ctx.report["quote_classify"]["propagated"], 0)

    def test_context_structure_patterns_classify_special(self) -> None:
        wordlists = {"sv": DEFAULT_WORDLISTS["sv"], "nt": [], "pq": []}
        options = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
            "post_quote_triggers": "pq",
            "consistency_propagation": False,
            "non_dialogue_patterns": [
                {
                    "name": "naming_frame",
                    "before": r"(?:成了?|当作)\s*$",
                    "after": r"^\s*的",
                },
                {
                    "name": "label_frame",
                    "before": r"一副\s*$",
                    "after": r"^\s*的?[^。！？\n]{0,8}架势",
                },
                {
                    "name": "naming_verb",
                    "before": r"(?:成了?|当作|称作|所谓(?:的)?)\s*$",
                },
                {
                    "name": "meta_reference",
                    "after": r"^\s*(?:这|那)(?:[一二三四五六七八九十\d]+)?(?:个)?(?:字|词|话|句)",
                },
            ],
        }
        cases = (
            ("她已经烧成“蒸汽姬”的许嘉怡", "naming_frame"),
            (
                "大有一副“有本事冲我来，别碰我的安安”的英勇就义架势。",
                "label_frame",
            ),
            ("他把对手当成“超级赛亚人”后转身。", "naming_verb"),
            ("“我要吃小孩”这五个字写在脸上。", "meta_reference"),
        )
        for source, pattern_name in cases:
            with self.subTest(source=source):
                _, ctx = classify(source, options=options, wordlists=wordlists)
                self.assertEqual(len(ctx.classifications), 1)
                record = ctx.classifications[0]
                self.assertEqual(record["label"], "special")
                self.assertEqual(
                    record["matched_rule"],
                    f"non_dialogue_pattern:{pattern_name}",
                )

        # 仅 before 的模板排在 line_start_quote 之后，不抢行首对话
        _, ctx = classify(
            "变成\n“绝对防御位置”很长", options=options, wordlists=wordlists
        )
        record = ctx.classifications[0]
        self.assertEqual(
            (record["label"], record["matched_rule"]),
            ("dialogue", "line_start_quote"),
        )

        # 未配置 name 时使用默认名 pattern_<序号>
        default_named = {
            **options,
            "non_dialogue_patterns": [
                {"after": r"^\s*这五个字"},
            ],
        }
        _, ctx = classify(
            "“我要吃小孩”这五个字写在脸上。",
            options=default_named,
            wordlists=wordlists,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "special")
        self.assertEqual(
            record["matched_rule"], "non_dialogue_pattern:pattern_1"
        )

    def test_short_quote_is_special_but_punctuated_short_quote_is_unknown(self) -> None:
        neutral = "停顿片刻，屏幕显示"
        cases = (
            ("嗯", "special", "short_quote"),
            ("走吧", "special", "short_quote"),
            ("好！", "unknown", "fallback"),
            ("好~", "unknown", "fallback"),
            ("好～", "unknown", "fallback"),
        )
        for content, expected_label, expected_rule in cases:
            with self.subTest(content=content):
                result, ctx = classify(neutral + f"“{content}”")

                self.assertEqual(len(ctx.classifications), 1)
                record = ctx.classifications[0]
                self.assertEqual(record["content"], content)
                self.assertEqual(record["context"], "顿片刻，屏幕显示")
                self.assertEqual(record["label"], expected_label)
                self.assertEqual(record["matched_rule"], expected_rule)
                self.assertEqual(
                    ctx.report["quote_classify"]["counts"][expected_label], 1
                )

    def test_standalone_line_quote_is_dialogue(self) -> None:
        source = "她转过头来。\n“我们走吧。”\n旁边写着“行内内容”四个字。\n"

        result, ctx = classify(source)

        self.assertEqual(result, source)
        standalone = ctx.classifications[0]
        self.assertEqual(standalone["content"], "我们走吧。")
        self.assertEqual(standalone["label"], "dialogue")
        self.assertEqual(standalone["matched_rule"], "standalone_line")
        inline = ctx.classifications[1]
        self.assertEqual(inline["content"], "行内内容")
        self.assertEqual(inline["label"], "unknown")
        self.assertEqual(inline["matched_rule"], "fallback")

    def test_indented_standalone_line_and_short_standalone_quote(self) -> None:
        source = "她沉默片刻。\n   “嗯”   \n"

        _, ctx = classify(source)

        self.assertEqual(len(ctx.classifications), 1)
        record = ctx.classifications[0]
        self.assertEqual(record["content"], "嗯")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "standalone_line")

    def test_nested_same_type_double_quotes_are_one_outer_fragment(self) -> None:
        source = "前文。\n““才不要！希罗酱是我的！””\n后文。"

        result, ctx = classify(source)

        self.assertEqual(result, source)
        self.assertEqual(len(ctx.classifications), 1)
        record = ctx.classifications[0]
        self.assertEqual(record["content"], "“才不要！希罗酱是我的！”")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "standalone_line")
        self.assertEqual(
            source[record["start"]:record["end"]], "““才不要！希罗酱是我的！””"
        )

    def test_priority_speech_verb_beats_trigger_and_trigger_beats_short_quote(
        self,
    ) -> None:
        _, ctx = classify('他低声道所谓“一段很长的话”')
        self.assertEqual(ctx.classifications[0]["label"], "dialogue")
        self.assertEqual(ctx.classifications[0]["matched_rule"], "speech_verb:低声道")

        _, ctx = classify('所谓“好”')
        self.assertEqual(ctx.classifications[0]["label"], "special")
        self.assertEqual(
            ctx.classifications[0]["matched_rule"], "non_dialogue_trigger:所谓"
        )

    def test_line_start_quote_with_following_narrative_is_dialogue(self) -> None:
        source = "“小雪……你到底想干什么——”魔女因子被收回去了。\n"

        result, ctx = classify(source)

        self.assertEqual(result, source)
        self.assertEqual(len(ctx.classifications), 1)
        record = ctx.classifications[0]
        self.assertEqual(record["start"], 0)
        self.assertEqual(record["content"], "小雪……你到底想干什么——")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "line_start_quote")

        # 行首半角/全角空白均可；闭合后允许空白再接叙述
        indented = "  \u3000“她来了。” 门外传来脚步声。\n"
        _, ctx = classify(indented)
        record = ctx.classifications[0]
        self.assertEqual(record["content"], "她来了。")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "line_start_quote")

    def test_line_start_quote_with_short_unpunctuated_word_is_special(self) -> None:
        cases = (
            ("“嗯”她点了点头。", "嗯"),
            ("“走吧”她挥了挥手。", "走吧"),
        )
        for source, content in cases:
            with self.subTest(source=source):
                _, ctx = classify(source)

                record = ctx.classifications[0]
                self.assertEqual(record["content"], content)
                self.assertEqual(record["label"], "special")
                self.assertEqual(record["matched_rule"], "short_quote")

    def test_line_start_short_quote_with_punctuation_is_dialogue(self) -> None:
        _, ctx = classify("“好！”她笑着说。")

        record = ctx.classifications[0]
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "line_start_quote")

    def test_inline_quote_is_not_captured_by_line_start_quote(self) -> None:
        source = "天啊，就差把“我要吃小孩”这五个字写在脸上了！"

        _, ctx = classify(source)

        self.assertEqual(len(ctx.classifications), 1)
        record = ctx.classifications[0]
        self.assertEqual(record["content"], "我要吃小孩")
        self.assertEqual(record["label"], "unknown")
        self.assertEqual(record["matched_rule"], "fallback")

    def test_line_start_quote_requires_non_quote_text_after_closing(self) -> None:
        source = "“甲”“乙”她转身离开。\n"

        _, ctx = classify(source)

        self.assertEqual(len(ctx.classifications), 2)
        self.assertEqual(
            [record["matched_rule"] for record in ctx.classifications],
            ["short_quote", "short_quote"],
        )

    def test_line_start_quote_priority_after_standalone_before_trigger(self) -> None:
        _, ctx = classify("前文。\n“整行引号内容。”\n")
        self.assertEqual(ctx.classifications[0]["matched_rule"], "standalone_line")

        _, ctx = classify("所谓\n“绝对防御位置”很长。")
        record = ctx.classifications[0]
        self.assertEqual(record["context"], "所谓\n")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "line_start_quote")

    def test_english_quotes_are_detected_with_apostrophes_inside(self) -> None:
        cases = (
            ('"Hello," she said.\n', "Hello,", "dialogue", "line_start_quote"),
            ("'Don't go,' she said.\n", "Don't go,", "dialogue", "line_start_quote"),
            ("'It's fine,' she said.\n", "It's fine,", "dialogue", "line_start_quote"),
            ("‘Don’t go,’ she said.\n", "Don’t go,", "dialogue", "line_start_quote"),
            ('"Good morning!"\n', "Good morning!", "dialogue", "standalone_line"),
        )
        for source, content, label, rule in cases:
            with self.subTest(source=source):
                _, ctx = classify(source)

                self.assertEqual(len(ctx.classifications), 1)
                record = ctx.classifications[0]
                self.assertEqual(record["content"], content)
                self.assertEqual(record["label"], label)
                self.assertEqual(record["matched_rule"], rule)

        _, ctx = classify('He said, "Don\'t go."\n')
        record = ctx.classifications[0]
        self.assertEqual(record["content"], "Don't go.")
        # 开引号前紧邻逗号、引号后到行尾 → 被逗号尾置台词规则接住（此前落 unknown）
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "comma_trailing")

    def test_all_supported_quote_variants_are_detected(self) -> None:
        variants = (
            ("“", "”"),
            ("‘", "’"),
            ("「", "」"),
            ("『", "』"),
            ('"', '"'),
            ("'", "'"),
            ("＂", "＂"),
            ("＇", "＇"),
        )
        for opening, closing in variants:
            with self.subTest(variant=opening + closing):
                source = f"屏幕显示{opening}提示内容很长{closing}"

                result, ctx = classify(source)

                self.assertEqual(result, source)
                self.assertEqual(len(ctx.classifications), 1)
                record = ctx.classifications[0]
                self.assertEqual(
                    set(record),
                    {
                        "start",
                        "end",
                        "content",
                        "context",
                        "label",
                        "matched_rule",
                    },
                )
                self.assertEqual(record["start"], 4)
                self.assertEqual(record["end"], 12)
                self.assertEqual(record["content"], "提示内容很长")
                self.assertEqual(record["context"], "屏幕显示")
                self.assertEqual(record["label"], "unknown")
                self.assertEqual(record["matched_rule"], "fallback")
                self.assertEqual(source[record["start"]:record["end"]], source[4:12])

    def test_nested_quotes_are_classified_as_one_outer_fragment(self) -> None:
        source = "他低声道：“她只说‘好’。”"

        _, ctx = classify(source)

        self.assertEqual(len(ctx.classifications), 1)
        record = ctx.classifications[0]
        self.assertEqual(record["content"], "她只说‘好’。")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "speech_verb:低声道")

    def test_context_window_is_configurable_and_defaults_to_eight(self) -> None:
        source = "嘀咕" + "甲" * 8 + "“这是一段很长的话”"
        base_options = {"speech_verbs": "sv", "non_dialogue_triggers": "nt"}

        _, default_ctx = classify(source, options=base_options)
        default_record = default_ctx.classifications[0]
        self.assertEqual(default_record["context"], "甲" * 8)
        self.assertEqual(default_record["label"], "unknown")
        self.assertEqual(default_ctx.report["quote_classify"]["context_chars"], 8)

        _, wide_ctx = classify(
            source, options={**base_options, "context_chars": 10}
        )
        wide_record = wide_ctx.classifications[0]
        self.assertEqual(wide_record["context"], "嘀咕" + "甲" * 8)
        self.assertEqual(wide_record["label"], "dialogue")
        self.assertEqual(wide_record["matched_rule"], "speech_verb:嘀咕")
        self.assertEqual(wide_ctx.report["quote_classify"]["context_chars"], 10)

    def test_apostrophes_are_not_misread_as_single_quotes(self) -> None:
        source = "It's fine, isn't it?"

        result, ctx = classify(source)

        self.assertEqual(result, source)
        self.assertEqual(ctx.classifications, [])
        report = ctx.report["quote_classify"]
        self.assertEqual(
            (report["context_chars"], report["total"], report["counts"], report["propagated"]),
            (8, 0, {"dialogue": 0, "special": 0, "unknown": 0}, 0),
        )
        self.assertTrue(all(count == 0 for count in report["by_matched_rule"].values()))

    def test_invalid_options_raise_clear_errors(self) -> None:
        cases = (
            ({"context_chars": 8, "non_dialogue_triggers": "nt"}, None),
            ({"context_chars": 8, "speech_verbs": "sv"}, None),
            (
                {
                    "context_chars": 8,
                    "speech_verbs": "missing",
                    "non_dialogue_triggers": "nt",
                },
                None,
            ),
            (
                {
                    "context_chars": -1,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                },
                None,
            ),
            (
                {
                    "context_chars": True,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                },
                None,
            ),
            (
                {
                    "context_chars": 8,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                    "post_quote_triggers": "missing",
                },
                None,
            ),
            (
                {
                    "context_chars": 8,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                    "consistency_propagation": "yes",
                },
                None,
            ),
            (
                {
                    "context_chars": 8,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                    "non_dialogue_patterns": "not-a-list",
                },
                None,
            ),
            (
                {
                    "context_chars": 8,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                    "non_dialogue_patterns": [{"name": "empty"}],
                },
                None,
            ),
            (
                {
                    "context_chars": 8,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                    "non_dialogue_patterns": [{"name": "bad", "before": "("}],
                },
                None,
            ),
            (
                {
                    "context_chars": 8,
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                    "non_dialogue_patterns": [
                        {"name": "dup", "after": "^的"},
                        {"name": "dup", "after": "^地"},
                    ],
                },
                None,
            ),
            (
                {
                    "context_chars": "8",
                    "speech_verbs": "sv",
                    "non_dialogue_triggers": "nt",
                },
                None,
            ),
        )
        for options, wordlists in cases:
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    classify("正文", options=options, wordlists=wordlists)


class QuoteClassifyObservabilityTests(unittest.TestCase):
    def _options(self, **extra: object) -> dict[str, object]:
        options: dict[str, object] = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
            "speech_verb_exclusions": "ex",
        }
        options.update(extra)
        return options

    def _wordlists(self) -> dict[str, list[str]]:
        return {
            "sv": ["喝", "喊", "说", "道", "低声"],
            "nt": [],
            "ex": ["喝了一口", "喝了", "摇旗呐喊"],
        }

    def test_speech_verb_exclusions_ignore_false_positives(self) -> None:
        cases = (
            ("她喝了一口“不短的一句话内容”", "喝了一口"),
            ("人群在摇旗呐喊着“再叫几声听听”", "摇旗呐喊"),
        )
        for source, phrase in cases:
            with self.subTest(source=source):
                _, ctx = classify(
                    source,
                    options=self._options(),
                    wordlists=self._wordlists(),
                )
                record = ctx.classifications[0]
                self.assertEqual(record["label"], "unknown")
                self.assertEqual(record["matched_rule"], "fallback")
                report = ctx.report["quote_classify"]
                self.assertEqual(report["speech_verb_hits"], {})
                self.assertEqual(report["speech_verb_excluded"], {phrase: 1})

    def test_speech_verb_exclusions_keep_legitimate_usage(self) -> None:
        _, ctx = classify(
            "她喝道“快走”",
            options=self._options(),
            wordlists=self._wordlists(),
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "speech_verb:喝道")
        report = ctx.report["quote_classify"]
        self.assertEqual(report["speech_verb_hits"], {"喝道": 1})
        self.assertEqual(report["speech_verb_excluded"], {})

    def test_unknown_items_include_context_and_respect_limit(self) -> None:
        source = "甲“第一段未知内容”。\n乙“第二段未知内容”。"
        _, ctx = classify(
            source,
            options=self._options(unknown_report_limit=1),
            wordlists={"sv": ["说"], "nt": [], "ex": []},
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["counts"]["unknown"], 2)
        self.assertEqual(len(report["unknown_items"]), 1)
        item = report["unknown_items"][0]
        self.assertEqual(item["content"], "第一段未知内容")
        self.assertEqual(item["context"], "甲")
        self.assertEqual(item["right"], "。\n乙“第二段未知内容”。")
        self.assertEqual(item["matched_rule"], "fallback")
        self.assertEqual(report["unknown_omitted"], 1)
        self.assertEqual(report["by_matched_rule"]["fallback"], 2)

    def test_report_records_trigger_and_pattern_hits(self) -> None:
        _, ctx = classify("这所谓“绝对防御”很长。", wordlists={"sv": ["说"], "nt": ["所谓"], "ex": []})
        report = ctx.report["quote_classify"]
        self.assertEqual(report["trigger_hits"], {"所谓": 1})
        self.assertEqual(report["by_matched_rule"]["non_dialogue_trigger"], 1)

    def test_invalid_exclusion_and_report_limit_config_raise(self) -> None:
        bad_options = (
            {**self._options(), "speech_verb_exclusions": "missing"},
            {**self._options(), "unknown_report_limit": -1},
            {**self._options(), "unknown_report_limit": "10"},
            {**self._options(), "unknown_report_limit": True},
        )
        for options in bad_options:
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    classify("她低声说“快走”", options=options, wordlists=self._wordlists())


class QuoteClassifyPipelineIntegrationTests(unittest.TestCase):
    def test_project_pipeline_classifies_without_rewriting_and_reports_counts(
        self,
    ) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        source = (
            '他低声道："快走。"\n'
            "这所谓“绝对防御位置”很长。\n"
            "屏幕显示“嗯”。\n"
            "屏幕显示“好！”。\n"
            "屏幕显示：\n"
            "“最后一段也不短”\n"
        )

        output = pipeline.run(source)

        self.assertEqual(
            output,
            "[旁白] 他低声道：\n"
            "[他] 快走。\n"
            "[旁白] 这所谓【绝对防御位置】很长。\n"
            "[旁白] 屏幕显示【嗯】。\n"
            "[旁白] 屏幕显示\n"
            "[未知] 好！\n"
            "[旁白] 。\n"
            "[旁白] 屏幕显示：\n"
            "[未知] 最后一段也不短\n",
        )
        self.assertEqual(
            [rule.name for rule in pipeline.rules],
            [
                "quote_normalize",
                "ellipsis_normalize",
                "soft_wrap_join",
                "quote_classify",
                "speaker_attribution",
                "speaker_alias",
                "yovoice_formatter",
            ],
        )

        records = pipeline.context.classifications
        self.assertEqual(
            [record["label"] for record in records],
            ["dialogue", "special", "special", "unknown", "dialogue"],
        )
        self.assertEqual(
            [record["matched_rule"] for record in records],
            [
                "speech_verb:低声道",
                "non_dialogue_pattern:naming_verb",
                "short_quote",
                "fallback",
                "colon",
            ],
        )
        report = pipeline.context.report["quote_classify"]
        self.assertEqual(
            (report["context_chars"], report["total"], report["counts"], report["propagated"]),
            (8, 5, {"dialogue": 2, "special": 2, "unknown": 1}, 0),
        )
        self.assertEqual(report["by_matched_rule"]["speech_verb"], 1)
        self.assertEqual(report["by_matched_rule"]["colon"], 1)
        self.assertEqual(report["by_matched_rule"]["non_dialogue_pattern"], 1)
        self.assertEqual(report["by_matched_rule"]["short_quote"], 1)
        self.assertEqual(report["by_matched_rule"]["fallback"], 1)
        self.assertEqual(report["pattern_hits"], {"naming_verb": 1})
        self.assertEqual(len(report["unknown_items"]), 1)
        self.assertEqual(report["unknown_items"][0]["content"], "好！")
        self.assertEqual(report["unknown_omitted"], 0)
        # 文本改写规则排在 quote_classify 之前，偏移对应分类时的文本；
        # 其后只有只读归属与格式输出规则，因此偏移对下游始终有效。
        for record in records:
            fragment = source[record["start"]:record["end"]]
            self.assertEqual(fragment[0] + record["content"] + fragment[-1], fragment)
            self.assertEqual(fragment[1:-1], record["content"])


    def test_non_dialogue_quotes_wordlist_has_top_priority(self) -> None:
        wordlists = {
            "sv": DEFAULT_WORDLISTS["sv"],
            "nt": [],
            "ndq": ["自由世界", "混沌心海", "平然异世界"],
        }
        options = {
            "context_chars": 8,
            "speech_verbs": "sv",
            "non_dialogue_triggers": "nt",
            "non_dialogue_quotes": "ndq",
            "consistency_propagation": False,
        }
        cases = (
            ("我本来是想朴素点叫「平然异世界」的但是算了", "平然异世界"),
            ("屏幕显示：「自由世界」", "自由世界"),
            ("「混沌心海」\n", "混沌心海"),
            ("睡前打开「混沌心\n海」论坛", "混沌心海"),
        )
        for source, term in cases:
            with self.subTest(source=source):
                _, ctx = classify(
                    source, options=options, wordlists=wordlists
                )
                self.assertEqual(len(ctx.classifications), 1)
                record = ctx.classifications[0]
                self.assertEqual(record["label"], "special")
                self.assertEqual(
                    record["matched_rule"], f"non_dialogue_quote:{term}"
                )
                self.assertEqual(
                    ctx.report["quote_classify"]["non_dialogue_quote_hits"],
                    {term: 1},
                )
                self.assertEqual(
                    ctx.report["quote_classify"]["by_matched_rule"][
                        "non_dialogue_quote"
                    ],
                    1,
                )

        # 不在词表中的相似内容仍按既有规则判为台词
        _, ctx = classify(
            "他低声说「自由世界贰」", options=options, wordlists=wordlists
        )
        self.assertEqual(ctx.classifications[0]["label"], "dialogue")

    def test_real_config_term_suffix_and_title_frame_patterns(self) -> None:
        pipeline = Pipeline.from_config("config/rules.yaml")
        source = (
            "本文本质上是类似于「自由世界」系列的东西。"
            "肚皮上被人用签字笔写着「排卵日人妻」，十分显眼。"
        )
        pipeline.run(source)
        records = pipeline.context.classifications
        self.assertEqual(
            [record["matched_rule"] for record in records],
            [
                "non_dialogue_pattern:term_suffix",
                "non_dialogue_pattern:title_frame",
            ],
        )
        self.assertTrue(all(record["label"] == "special" for record in records))
        self.assertEqual(
            pipeline.context.report["quote_classify"]["pattern_hits"],
            {"term_suffix": 1, "title_frame": 1},
        )


class QuoteClassifyDialogueRecoveryTests(unittest.TestCase):
    """右侧标签动词（post_speech_verb）与逗号尾置台词（comma_trailing）的判定。"""

    RECOVERY_WORDLISTS = {
        "sv": ["说", "道", "问", "答", "叹"],
        "nt": ["所谓", "是个", "叫做"],
        "ex": ["知道", "疑问", "回答", "小说", "叹了口气"],
    }
    RECOVERY_OPTIONS = {
        "context_chars": 8,
        "speech_verbs": "sv",
        "non_dialogue_triggers": "nt",
        "speech_verb_exclusions": "ex",
    }

    def test_post_speech_verb_recovers_closing_tag(self) -> None:
        source = "许嘉怡站在那里。「你什么时候来的？」许嘉怡问。"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "post_speech_verb:问")
        report = ctx.report["quote_classify"]
        self.assertEqual(report["post_speech_verb_hits"], {"问": 1})
        self.assertEqual(report["by_matched_rule"]["post_speech_verb"], 1)

    def test_post_speech_verb_allows_following_clause_after_comma(self) -> None:
        source = "她把伞递过去。「……」许嘉怡说，然后把伞递过去。"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "post_speech_verb:说")

    def test_post_speech_verb_accepts_pronoun_subject(self) -> None:
        source = "雨还在下。「……」她说。"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        self.assertEqual(ctx.classifications[0]["matched_rule"], "post_speech_verb:说")

    def test_post_speech_verb_rescues_short_quote_before_special(self) -> None:
        source = "「好」他说。"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "post_speech_verb:说")

    def test_post_speech_verb_exclusions_block_nonspeech_tail(self) -> None:
        # 引号前用句号，隔离 comma_trailing（逗号引导的同类句子现由 comma_trailing 接住）
        cases = (
            ("她愣了一下。「这算什么」我不知道。", "道", "知道"),
            ("她歪了歪头。「真的假的」他有个疑问。", "问", "疑问"),
            ("她抿了抿嘴。「好的呀」她不知道怎么回答。", "答", "回答"),
            ("她把书合上。「长篇故事」这是新出的长篇小说。", "说", "小说"),
        )
        for source, _form, phrase in cases:
            with self.subTest(source=source):
                _, ctx = classify(
                    source,
                    options=self.RECOVERY_OPTIONS,
                    wordlists=self.RECOVERY_WORDLISTS,
                )
                record = ctx.classifications[-1]
                self.assertEqual(record["label"], "unknown")
                self.assertEqual(record["matched_rule"], "fallback")
                report = ctx.report["quote_classify"]
                self.assertIn(phrase, report["post_speech_verb_rejected"])
                self.assertEqual(report["post_speech_verb_hits"], {})

    def test_post_speech_verb_ignores_adjacent_quote(self) -> None:
        source = "「走吧。」「真的？」许嘉怡说。"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        first, second = ctx.classifications
        self.assertEqual(first["label"], "unknown")
        self.assertEqual(first["matched_rule"], "fallback")
        self.assertEqual(second["matched_rule"], "post_speech_verb:说")

    def test_post_speech_verb_does_not_override_special_priority(self) -> None:
        source = "这所谓「绝对防御」他说。"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "special")
        self.assertEqual(record["matched_rule"], "non_dialogue_trigger:所谓")

    def test_post_speech_verb_switch_off_restores_old_behavior(self) -> None:
        options = dict(self.RECOVERY_OPTIONS, post_speech_verb=False)
        _, ctx = classify(
            "站在那里。「你什么时候来的？」许嘉怡问。",
            options=options,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        self.assertEqual(ctx.classifications[0]["label"], "unknown")
        self.assertEqual(ctx.report["quote_classify"]["post_speech_verb_hits"], {})

    def test_comma_trailing_recovers_line_end_dialogue(self) -> None:
        source = "唐妩把其中一罐递过去，「拿着，手都冻红了。」\n"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "comma_trailing")
        report = ctx.report["quote_classify"]
        self.assertEqual(report["comma_trailing_hits"], 1)
        self.assertEqual(report["by_matched_rule"]["comma_trailing"], 1)

    def test_comma_trailing_recovers_inline_dialogue(self) -> None:
        # 闭引号后同一行还有叙述（行内）也接住，不再要求“到行尾只剩空白”
        cases = (
            "唐妩把其中一罐递过去，「拿着，手都冻红了。」她转身走了。\n",
            "他有点不好意思地挠了挠头，「刚才走得急，把您的勺子落在店里了。这是新拿的，还有……」他从口袋里掏出筷子。\n",
            "老秦掰着\r\n手指算了算，「连工带料，怎么也得三十块。」徒弟吐了吐舌头。\n",
        )
        for source in cases:
            with self.subTest(source=source):
                _, ctx = classify(
                    source,
                    options=self.RECOVERY_OPTIONS,
                    wordlists=self.RECOVERY_WORDLISTS,
                )
                record = ctx.classifications[0]
                self.assertEqual(record["label"], "dialogue")
                self.assertEqual(record["matched_rule"], "comma_trailing")
                self.assertEqual(
                    ctx.report["quote_classify"]["comma_trailing_hits"], 1
                )

    def test_comma_trailing_rejects_inline_list_continuation(self) -> None:
        source = "她喜欢水果，「红富士」和青苹果都很甜。\n"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "unknown")
        self.assertEqual(record["matched_rule"], "fallback")
        self.assertEqual(
            ctx.report["quote_classify"]["comma_trailing_rejected"],
            {"list_after": 1},
        )

    def test_comma_trailing_rejects_enumeration_and_frame_clauses(self) -> None:
        cases = (
            ("牌子上写着四个大字，「禁止入内」\n", "禁止入内", "frame"),
            ("她想了很久，最后只回了三个字，「我不去」\n", "我不去", "frame"),
            ("标签上分别是，「社恐人士长名字」\n", "社恐人士长名字", "frame"),
        )
        for source, content, reason in cases:
            with self.subTest(source=source):
                _, ctx = classify(
                    source,
                    options=self.RECOVERY_OPTIONS,
                    wordlists=self.RECOVERY_WORDLISTS,
                )
                record = next(
                    item
                    for item in ctx.classifications
                    if item["content"] == content
                )
                self.assertEqual(record["label"], "unknown")
                self.assertEqual(record["matched_rule"], "fallback")
                report = ctx.report["quote_classify"]
                self.assertIn(reason, report["comma_trailing_rejected"])
                self.assertEqual(report["comma_trailing_hits"], 0)

    def test_comma_trailing_keeps_speech_measure_phrase(self) -> None:
        # “又补了一句，…”是言语动作，不是“三个字”式指称框架，必须仍判台词
        source = "她又补了一句，「不过伞骨断了一根，撑开的时候得小心一点。」\n"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        self.assertEqual(ctx.classifications[0]["matched_rule"], "comma_trailing")

    def test_comma_trailing_rejects_list_continuation_after_closing_quote(self) -> None:
        source = "他点了「红烧肉」，「清蒸鱼」\n"
        _, ctx = classify(
            source,
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        second = ctx.classifications[1]
        self.assertEqual(second["label"], "unknown")
        self.assertEqual(second["matched_rule"], "fallback")
        self.assertIn(
            "adjacent_quote",
            ctx.report["quote_classify"]["comma_trailing_rejected"],
        )

    def test_comma_trailing_only_fills_fallback_not_short_quote_or_special(self) -> None:
        # 内容 <= 2 且无标点：仍走 short_quote；有更高优先级证据时不被 comma_trailing 抢
        _, ctx = classify(
            "他点点头，「嗯」\n",
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        self.assertEqual(ctx.classifications[0]["matched_rule"], "short_quote")

        _, ctx = classify(
            "他低声说，「很长的一段内容」\n",
            options=self.RECOVERY_OPTIONS,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        record = ctx.classifications[0]
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "speech_verb:说")
        self.assertEqual(ctx.report["quote_classify"]["comma_trailing_hits"], 0)

    def test_comma_trailing_switch_off_restores_old_behavior(self) -> None:
        options = dict(self.RECOVERY_OPTIONS, comma_trailing_dialogue=False)
        _, ctx = classify(
            "唐妩把其中一罐递过去，「拿着，手都冻红了。」\n",
            options=options,
            wordlists=self.RECOVERY_WORDLISTS,
        )
        self.assertEqual(ctx.classifications[0]["label"], "unknown")
        self.assertEqual(ctx.report["quote_classify"]["comma_trailing_hits"], 0)

    def test_new_switches_require_boolean(self) -> None:
        for key in ("post_speech_verb", "comma_trailing_dialogue"):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    classify("「走吧。」\n", options={**self.RECOVERY_OPTIONS, key: "yes"})

    def test_report_contains_new_keys_even_when_nothing_hits(self) -> None:
        _, ctx = classify("「普通的一句话」\n")
        report = ctx.report["quote_classify"]
        self.assertEqual(report["post_speech_verb_hits"], {})
        self.assertEqual(report["post_speech_verb_rejected"], {})
        self.assertEqual(report["comma_trailing_hits"], 0)
        self.assertEqual(report["comma_trailing_rejected"], {})
        self.assertIn("post_speech_verb", report["by_matched_rule"])
        self.assertIn("comma_trailing", report["by_matched_rule"])


class QuotePairingTests(unittest.TestCase):
    """引号配对：LIFO 栈配对，未闭合开引号 / 孤儿闭引号只计数、不产记录。"""

    def test_unclosed_open_does_not_swallow_following_paragraphs(self) -> None:
        source = (
            "页脚有一行没写完的批注：「引号未闭合。\n\n"
            "顾清翻回扉页，上面印着本期的标题：「校样」。\n\n"
            "沈蔚推门进来，笑了：「又是那本错别字很多的稿子？」\n"
        )
        _, ctx = classify(source)
        self.assertEqual(
            [record["content"] for record in ctx.classifications],
            ["校样", "又是那本错别字很多的稿子？"],
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["unclosed_open"], 1)
        self.assertEqual(report["orphan_close"], 0)
        self.assertTrue(
            all(len(record["content"]) < 30 for record in ctx.classifications)
        )

    def test_unclosed_quote_after_colon_is_not_classified_as_dialogue(self) -> None:
        source = "他低声道：「这句话没有写完\n\n「下一句是完整的。」\n"
        _, ctx = classify(source)
        self.assertEqual(
            [record["content"] for record in ctx.classifications],
            ["下一句是完整的。"],
        )
        self.assertEqual(ctx.classifications[0]["label"], "dialogue")
        self.assertEqual(ctx.report["quote_classify"]["unclosed_open"], 1)

    def test_legitimate_quote_may_still_span_a_single_line_break(self) -> None:
        source = "老秦说：「这门槛\n得换了，底下的木头都糟了。」\n"
        _, ctx = classify(source)
        self.assertEqual(len(ctx.classifications), 1)
        record = ctx.classifications[0]
        self.assertEqual(record["content"], "这门槛\n得换了，底下的木头都糟了。")
        self.assertEqual(record["label"], "dialogue")
        self.assertEqual(record["matched_rule"], "speech_verb:说")
        report = ctx.report["quote_classify"]
        self.assertEqual((report["unclosed_open"], report["orphan_close"]), (0, 0))

    def test_nested_quotes_remain_a_single_outer_fragment(self) -> None:
        source = "作者写的是：「外面有人喊「救命」，快去开门。」\n"
        _, ctx = classify(source)
        self.assertEqual(len(ctx.classifications), 1)
        self.assertEqual(
            ctx.classifications[0]["content"], "外面有人喊「救命」，快去开门。"
        )
        report = ctx.report["quote_classify"]
        self.assertEqual((report["unclosed_open"], report["orphan_close"]), (0, 0))

    def test_orphan_close_quote_is_counted_but_not_recorded(self) -> None:
        source = "这里没有开引号，只有一个」结尾。\n"
        _, ctx = classify(source)
        self.assertEqual(ctx.classifications, [])
        report = ctx.report["quote_classify"]
        self.assertEqual(
            (report["total"], report["unclosed_open"], report["orphan_close"]),
            (0, 0, 1),
        )

    def test_unclosed_open_inside_closed_outer_is_not_double_counted(self) -> None:
        source = "「还有这儿，『「』，只有一个开引号，后面什么都没有。」\n"
        _, ctx = classify(source)
        self.assertEqual(len(ctx.classifications), 1)
        self.assertEqual(
            ctx.classifications[0]["content"],
            "还有这儿，『「』，只有一个开引号，后面什么都没有。",
        )
        report = ctx.report["quote_classify"]
        self.assertEqual((report["unclosed_open"], report["orphan_close"]), (0, 0))

    def test_unclosed_outer_keeps_inner_pair_as_its_own_fragment(self) -> None:
        source = "「甲「乙」丙\n"
        _, ctx = classify(source)
        self.assertEqual(
            [record["content"] for record in ctx.classifications], ["乙"]
        )
        self.assertEqual(ctx.report["quote_classify"]["unclosed_open"], 1)

    def test_curly_single_quote_keeps_word_apostrophe(self) -> None:
        source = "她低声说：‘Don't go.’\n"
        _, ctx = classify(source)
        self.assertEqual(len(ctx.classifications), 1)
        self.assertEqual(ctx.classifications[0]["content"], "Don't go.")
        report = ctx.report["quote_classify"]
        self.assertEqual((report["unclosed_open"], report["orphan_close"]), (0, 0))

    def test_fragments_are_ordered_non_overlapping_and_match_content(self) -> None:
        source = (
            "「甲」「乙」\n"
            "“丙『丁』戊”\n"
            '"己"他低声道：「庚」\n'
        )
        _, ctx = classify(source)
        spans = [(record["start"], record["end"]) for record in ctx.classifications]
        self.assertEqual(len(spans), 5)
        self.assertEqual(spans, sorted(spans))
        for (_, prev_end), (next_start, _) in zip(spans, spans[1:], strict=False):
            self.assertLessEqual(prev_end, next_start)
        for record in ctx.classifications:
            self.assertEqual(
                source[record["start"] + 1:record["end"] - 1], record["content"]
            )


class QuoteAdjacentTests(unittest.TestCase):
    """相邻引号继承（adjacent_dialogue）：紧贴前一 dialogue 片段的引号判 dialogue。"""

    WORDLISTS = {"sv": ["低声"], "nt": ["所谓"], "pq": ["的"]}
    OPTIONS = {
        "context_chars": 8,
        "speech_verbs": "sv",
        "non_dialogue_triggers": "nt",
        "post_quote_triggers": "pq",
    }

    def test_second_adjacent_quote_inherits_dialogue(self) -> None:
        source = "第三处，两个引号挨在一起：「真的？」「真的。」连个逗号都不肯给。\n"
        _, ctx = classify(source, options=self.OPTIONS, wordlists=self.WORDLISTS)
        first, second = ctx.classifications
        self.assertEqual(
            (first["label"], first["matched_rule"]), ("dialogue", "colon")
        )
        self.assertEqual(
            (second["label"], second["matched_rule"]),
            ("dialogue", "adjacent_dialogue:colon"),
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {"colon": 1})
        self.assertEqual(report["adjacent_dialogue_rejected"], {})
        self.assertIn("adjacent_dialogue", report["by_matched_rule"])
        self.assertEqual(report["by_matched_rule"]["adjacent_dialogue"], 1)

    def test_adjacent_dialogue_chains(self) -> None:
        source = "她低声道：「你给我站住，别跑！」「别跑！」「抓住他！」\n"
        _, ctx = classify(source, options=self.OPTIONS, wordlists=self.WORDLISTS)
        rules = [record["matched_rule"] for record in ctx.classifications]
        self.assertEqual(
            rules,
            [
                "speech_verb:低声道",
                "adjacent_dialogue:speech_verb",
                "adjacent_dialogue:adjacent_dialogue",
            ],
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(
            report["adjacent_dialogue_hits"],
            {"speech_verb": 1, "adjacent_dialogue": 1},
        )

    def test_pure_punctuation_adjacent_quote_is_not_inherited(self) -> None:
        source = "引号里只有一个标点：「……」「！」「——」，谁也说不清。\n"
        _, ctx = classify(source, options=self.OPTIONS, wordlists=self.WORDLISTS)
        self.assertEqual(
            [(r["label"], r["matched_rule"]) for r in ctx.classifications],
            [("dialogue", "colon"), ("unknown", "fallback"), ("unknown", "fallback")],
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {})
        self.assertEqual(
            report["adjacent_dialogue_rejected"],
            {"pure_punctuation": 1, "prev_unknown": 1},
        )

    def test_previous_special_does_not_allow_inheritance(self) -> None:
        source = "所谓「自由世界的白日梦」「自由、平等都是骗人的」\n"
        _, ctx = classify(source, options=self.OPTIONS, wordlists=self.WORDLISTS)
        first, second = ctx.classifications
        self.assertEqual(
            (first["label"], first["matched_rule"]),
            ("special", "non_dialogue_trigger:所谓"),
        )
        self.assertEqual(
            (second["label"], second["matched_rule"]), ("unknown", "fallback")
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {})
        self.assertEqual(report["adjacent_dialogue_rejected"], {"prev_special": 1})

    def test_explicit_post_trigger_still_wins_over_inheritance(self) -> None:
        source = "她低声道：「快点。」「蒸汽姬」的许嘉怡笑了。\n"
        _, ctx = classify(source, options=self.OPTIONS, wordlists=self.WORDLISTS)
        first, second = ctx.classifications
        self.assertEqual(
            (first["label"], first["matched_rule"]),
            ("dialogue", "speech_verb:低声道"),
        )
        self.assertEqual(
            (second["label"], second["matched_rule"]),
            ("special", "post_quote_trigger:的"),
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {})
        self.assertEqual(report["adjacent_dialogue_rejected"], {})

    def test_short_adjacent_reply_stays_short_quote(self) -> None:
        # short_quote 排在相邻继承之前：一字短回应仍判 special/short_quote。
        source = "她低声道：「真的？」「嗯」\n"
        _, ctx = classify(source, options=self.OPTIONS, wordlists=self.WORDLISTS)
        first, second = ctx.classifications
        self.assertEqual(first["matched_rule"], "speech_verb:低声道")
        self.assertEqual(
            (second["label"], second["matched_rule"]), ("special", "short_quote")
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {})
        self.assertEqual(report["adjacent_dialogue_rejected"], {})

    def test_whitespace_between_quotes_breaks_adjacency(self) -> None:
        source = "她低声道：「真的？」 「真的。」\n"
        _, ctx = classify(source, options=self.OPTIONS, wordlists=self.WORDLISTS)
        second = ctx.classifications[1]
        self.assertEqual(
            (second["label"], second["matched_rule"]), ("unknown", "fallback")
        )
        self.assertEqual(ctx.report["quote_classify"]["adjacent_dialogue_rejected"], {})

    def test_adjacent_switch_off_restores_unknown(self) -> None:
        options = dict(self.OPTIONS, adjacent_dialogue=False)
        source = "第三处，两个引号挨在一起：「真的？」「真的。」连个逗号都不肯给。\n"
        _, ctx = classify(source, options=options, wordlists=self.WORDLISTS)
        second = ctx.classifications[1]
        self.assertEqual(
            (second["label"], second["matched_rule"]), ("unknown", "fallback")
        )
        report = ctx.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {})
        self.assertEqual(report["adjacent_dialogue_rejected"], {})

    def test_adjacent_switch_requires_boolean(self) -> None:
        with self.assertRaises(ValueError):
            classify(
                "「走吧。」\n",
                options={**self.OPTIONS, "adjacent_dialogue": "yes"},
                wordlists=self.WORDLISTS,
            )

    def test_report_contains_adjacent_keys_even_when_nothing_hits(self) -> None:
        _, ctx = classify("「普通的一句话」\n")
        report = ctx.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {})
        self.assertEqual(report["adjacent_dialogue_rejected"], {})
        self.assertIn("adjacent_dialogue", report["by_matched_rule"])

    def test_syn06_second_adjacent_quote_recovers_with_real_config(self) -> None:
        source = (
            ROOT / "test_samples" / "syn_06_bug_quote_format.txt"
        ).read_text(encoding="utf-8-sig")
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        pipeline.run(source)
        second = next(
            record
            for record in pipeline.context.classifications
            if record["content"] == "真的。"
        )
        self.assertEqual(
            (second["label"], second["matched_rule"]),
            ("dialogue", "adjacent_dialogue:colon"),
        )
        report = pipeline.context.report["quote_classify"]
        self.assertEqual(report["adjacent_dialogue_hits"], {"colon": 1})
        self.assertEqual(
            report["adjacent_dialogue_rejected"],
            {"pure_punctuation": 1, "prev_unknown": 1},
        )


class QuoteCRLFWindowTests(unittest.TestCase):
    """CRLF 不能白占上下文窗口预算：同一内容 LF / CRLF 结果应一致。"""

    def test_crlf_window_counts_newline_once(self) -> None:
        self.assertEqual(_window_before("甲\n乙\r\n丙\n\n「", 8, 4), "\n丙\n\n")
        self.assertEqual(_window_after("「\r\n甲\r\n乙\r\n", 1, 4), "\n甲\n乙")

    def test_crlf_and_lf_classify_speech_verb_at_window_edge_same(self) -> None:
        wordlists = {"sv": ["答", "说"], "nt": ["所谓"]}
        lf = "唐妩答得飞快。\n\n「成交。」"
        crlf = "唐妩答得飞快。\r\n\r\n「成交。」"

        for source in (lf, crlf):
            with self.subTest(source=source):
                _, ctx = classify(source, wordlists=wordlists)
                record = ctx.classifications[0]
                self.assertEqual(record["context"], "妩答得飞快。\n\n")
                self.assertEqual(record["label"], "dialogue")
                self.assertEqual(record["matched_rule"], "speech_verb:答")

    def test_syn01_and_crlf_copy_classify_identically(self) -> None:
        lf, _ = read_text(ROOT / "test_samples" / "syn_01_standard_corner.txt")
        crlf, _ = read_text(ROOT / "test_samples" / "syn_09_gb18030_crlf.txt")
        pipeline_lf = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        pipeline_crlf = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        pipeline_lf.run(lf)
        pipeline_crlf.run(crlf)

        report_lf = pipeline_lf.context.report["quote_classify"]
        report_crlf = pipeline_crlf.context.report["quote_classify"]
        self.assertEqual(report_lf["by_matched_rule"], report_crlf["by_matched_rule"])
        self.assertEqual(
            [
                (record["label"], record["matched_rule"], record["context"])
                for record in pipeline_lf.context.classifications
            ],
            [
                (record["label"], record["matched_rule"], record["context"])
                for record in pipeline_crlf.context.classifications
            ],
        )


if __name__ == "__main__":
    unittest.main()

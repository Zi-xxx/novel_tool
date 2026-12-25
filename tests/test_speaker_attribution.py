from __future__ import annotations

import re
import unittest
from pathlib import Path

from core.rule_base import Context
from rules.speaker_attribution import SpeakerAttributionRule

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_WORDLISTS = {
    "sv": ["低声", "说", "道", "问", "冷笑"],
    "names": ["唐妩", "许嘉怡", "薇薇安"],
}
DEFAULT_OPTIONS = {
    "context_chars": 30,
    "speech_verbs": "sv",
    "character_names": "names",
}


def quote_span(text: str, index: int = 0) -> tuple[int, int]:
    """返回第 index 个「…」片段的 (start, end)。"""
    matches = list(re.finditer(r"「[^」]*」", text))
    match = matches[index]
    return match.start(), match.end()


def dialogue_record(text: str, index: int = 0) -> dict[str, object]:
    start, end = quote_span(text, index)
    return {
        "start": start,
        "end": end,
        "content": text[start + 1 : end - 1],
        "context": text[max(0, start - 8) : start],
        "label": "dialogue",
        "matched_rule": "synthetic",
    }


def run_attribution(
    text: str,
    records: list[dict[str, object]],
    *,
    options: dict[str, object] | None = None,
    wordlists: dict[str, list[str]] | None = None,
) -> tuple[Context, list[dict[str, object]]]:
    ctx = Context(
        config={
            "speaker_attribution": dict(DEFAULT_OPTIONS if options is None else options)
        },
        wordlists=dict(DEFAULT_WORDLISTS if wordlists is None else wordlists),
        classifications=[dict(record) for record in records],
    )
    before = [dict(record) for record in ctx.classifications]
    result = SpeakerAttributionRule().apply(text, ctx)
    assert result == text
    return ctx, before


class SpeakerAttributionRuleTests(unittest.TestCase):
    def test_explicit_name_before_speech_verb(self) -> None:
        source = "许嘉怡低声道：「快走。」"

        ctx, before = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(
            ctx.speakers,
            [
                {
                    "start": 7,
                    "end": 12,
                    "speaker": "许嘉怡",
                    "matched_rule": "explicit_name",
                }
            ],
        )
        # 不修改 ctx.classifications
        self.assertEqual(ctx.classifications, before)
        report = ctx.report["speaker_attribution"]
        self.assertEqual(
            (
                report["context_chars"],
                report["total_dialogue"],
                report["by_rule"],
                report["speaker_counts"],
                report["fallback_items"],
            ),
            (
                30,
                1,
                {
                    "explicit_name": 1,
                    "pronoun": 0,
                    "colon_subject": 0,
                    "colon_implied": 0,
                    "comma_subject": 0,
                    "post_quote": 0,
                    "narrative_subject": 0,
                    "fallback": 0,
                },
                {"许嘉怡": 1},
                [],
            ),
        )
        self.assertEqual(report["narration_chars"], 120)
        self.assertEqual(report["following_chars"], 80)

    def test_cleaning_removes_dui_object_modifiers_and_adverbs(self) -> None:
        cases = (
            ("唐妩对许嘉怡低声道：「快走。」", "唐妩"),
            ("站在门边的许嘉怡冷笑道：「哼。」", "许嘉怡"),
            ("许嘉怡转过身轻声说：「走吧。」", "许嘉怡"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(len(ctx.speakers), 1)
                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], "explicit_name")

    def test_pronoun_candidate_outputs_actual_token(self) -> None:
        cases = (
            ("他低声道：「快走。」", "他"),
            ("她慢悠悠地说：「快走。」", "她"),
            ("我低声道：「快走。」", "我"),
            ("咱们慢悠悠地说：「快走。」", "咱们"),
            ("爸爸低声道：「快走。」", "爸爸"),
            ("老师慢悠悠地说：「快走。」", "老师"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")
                self.assertEqual(
                    ctx.report["speaker_attribution"]["by_rule"]["pronoun"], 1
                )

    def test_line_start_quote_followed_by_narration_uses_post_quote_speaker(self) -> None:
        source = "「快走。」许嘉怡说。\n"

        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(len(ctx.speakers), 1)
        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "post_quote")
        self.assertEqual(
            ctx.report["speaker_attribution"]["by_rule"]["post_quote"], 1
        )

    def test_post_quote_pronoun_uses_pronoun_rule(self) -> None:
        source = "「快走。」她低声道。\n"

        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "她")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")

    def test_no_clue_falls_back_to_unknown_speaker(self) -> None:
        source = "前文没有任何言语提示。\n「这句话没有归属。」\n"

        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(
            ctx.speakers,
            [
                {
                    "start": 12,
                    "end": 22,
                    "speaker": "[未知]",
                    "matched_rule": "fallback",
                }
            ],
        )
        self.assertEqual(
            ctx.report["speaker_attribution"]["by_rule"]["fallback"], 1
        )

    def test_only_dialogue_records_produce_speakers_and_counts(self) -> None:
        source = (
            "许嘉怡低声道：「快走。」\n"
            + "啊" * 40
            + "\n所谓「甲」很长。\n"
            + "哦" * 40
            + "\n「无人认领的话」\n"
        )
        matches = list(re.finditer(r"「[^」]*」", source))
        labels = ("dialogue", "special", "dialogue")
        records = [
            {
                "start": match.start(),
                "end": match.end(),
                "content": match.group(0)[1:-1],
                "context": source[max(0, match.start() - 8) : match.start()],
                "label": label,
                "matched_rule": "synthetic",
            }
            for match, label in zip(matches, labels, strict=True)
        ]

        ctx, before = run_attribution(source, records)

        self.assertEqual(len(ctx.classifications), 3)
        self.assertEqual(ctx.classifications, before)
        self.assertEqual(len(ctx.speakers), 2)
        self.assertEqual(
            [item["speaker"] for item in ctx.speakers], ["许嘉怡", "[未知]"]
        )
        self.assertEqual(
            ctx.report["speaker_attribution"]["by_rule"],
            {
                "explicit_name": 1,
                "pronoun": 0,
                "colon_subject": 0,
                "colon_implied": 0,
                "comma_subject": 0,
                "post_quote": 0,
                "narrative_subject": 0,
                "fallback": 1,
            },
        )
        self.assertEqual(ctx.report["speaker_attribution"]["total_dialogue"], 2)

    def test_context_window_chars_is_configurable(self) -> None:
        source = "许嘉怡低声道：" + "甲" * 20 + "「快走。」"
        record = dialogue_record(source)

        default_ctx, _ = run_attribution(source, [record])
        self.assertEqual(default_ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(default_ctx.report["speaker_attribution"]["context_chars"], 30)

        narrow_ctx, _ = run_attribution(
            source,
            [record],
            options={**DEFAULT_OPTIONS, "context_chars": 10},
        )
        self.assertEqual(narrow_ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(narrow_ctx.speakers[0]["matched_rule"], "fallback")
        self.assertEqual(narrow_ctx.report["speaker_attribution"]["context_chars"], 10)

    def test_without_character_names_uses_conservative_heuristic(self) -> None:
        source = "小明低声道：「快走。」"
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options={"context_chars": 30, "speech_verbs": "sv"},
            wordlists={"sv": ["低声", "说"]},
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "小明")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "explicit_name")

    def test_with_character_names_non_names_are_not_guessed_as_names(self) -> None:
        source = "她用甜甜的声线调侃道：「快走。」"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        # 叙述句主语是代词：输出实际代词词形，不把“用甜甜的声线调侃”猜成人名
        self.assertEqual(ctx.speakers[0]["speaker"], "她")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")

    def test_invalid_options_raise_clear_errors(self) -> None:
        source = "许嘉怡低声道：「快走。」"
        record = dialogue_record(source)
        bad_options = (
            {"context_chars": 30, "character_names": "names"},
            {"context_chars": -1, "speech_verbs": "sv", "character_names": "names"},
            {"context_chars": True, "speech_verbs": "sv", "character_names": "names"},
            {"context_chars": 30, "speech_verbs": "sv", "character_names": "missing"},
            {"context_chars": 30, "speech_verbs": "sv", "character_names": ""},
        )
        for options in bad_options:
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    run_attribution(source, [record], options=options)

    def test_misaligned_offsets_or_text_length_are_rejected(self) -> None:
        source = "许嘉怡低声道：「快走。」"
        record = dialogue_record(source)

        # 偏移超出当前文本（例如分类后有规则缩短了文本）
        out_of_range = {**record, "end": len(source) + 1}
        with self.assertRaisesRegex(ValueError, "start/end"):
            run_attribution(source, [out_of_range])

        # quote_classify 记录的分类长度与当前文本不一致（中间插入了改长度规则）
        ctx = Context(
            config={"speaker_attribution": dict(DEFAULT_OPTIONS)},
            wordlists=dict(DEFAULT_WORDLISTS),
            classifications=[dict(record)],
            report={"quote_classify": {"text_length": len(source) + 1}},
        )
        with self.assertRaisesRegex(ValueError, "文本长度不一致"):
            SpeakerAttributionRule().apply(source, ctx)

        # 区间互相重叠同样拒绝
        overlap = [
            {**record, "start": 0, "end": 5},
            {**record, "start": 3, "end": 8},
        ]
        with self.assertRaisesRegex(ValueError, "重叠"):
            run_attribution(source, overlap)

        # 缺少 quote_classify 报告时仍做偏移边界校验
        out_of_range_ctx = Context(
            config={"speaker_attribution": dict(DEFAULT_OPTIONS)},
            wordlists=dict(DEFAULT_WORDLISTS),
            classifications=[dict(out_of_range)],
        )
        with self.assertRaisesRegex(ValueError, "start/end"):
            SpeakerAttributionRule().apply(source, out_of_range_ctx)



class SpeakerAttributionExtendedTests(unittest.TestCase):
    def test_colon_narration_subject_gives_explicit_name(self) -> None:
        source = "许嘉怡有些别扭地蹲下身，拍了拍：「快走。」"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "colon_subject")
        by_rule = ctx.report["speaker_attribution"]["by_rule"]
        self.assertEqual(by_rule["colon_subject"], 1)
        self.assertEqual(by_rule["narrative_subject"], 0)

    def test_colon_narration_subject_pronoun_gives_actual_token(self) -> None:
        source = "她有些别扭地蹲下身，拍了拍：「快走。」"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "她")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")

    def test_colon_narration_subject_not_at_start_is_not_guessed(self) -> None:
        source = "看着许嘉怡的唐妩挑了挑眉：「快走。」"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_colon_unresolved_does_not_use_listener_following_narration(self) -> None:
        source = "看着薇薇安的唐妩挑了挑眉：「快走。」\n薇薇安抿嘴轻笑。"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_colon_unresolved_following_name_not_in_guide_is_accepted(self) -> None:
        source = "那对胸脯剧烈起伏着，眼里写满醋意：「快走。」\n许嘉怡一边碎碎念。"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "post_quote")

    def test_following_narration_after_quote_line_attributes_next_paragraph(self) -> None:
        source = "「快走。」\n许嘉怡小声嘟囔着。"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "post_quote")

    def test_following_narration_pronoun_uses_actual_token(self) -> None:
        source = "「快走。」\n她低声说着。"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "她")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")

    def test_embedded_quote_does_not_break_following_attribution(self) -> None:
        source = "「不准欺负怡怡！」\n薇薇安听到唐妩要「惩罚」许嘉怡，立刻鼓起腮帮子。"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "薇薇安")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "post_quote")

    def test_following_narration_that_introduces_next_quote_is_not_used(self) -> None:
        source = "「快走。」\n许嘉怡低声道："
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_previous_complete_sentence_subject_is_last_resort(self) -> None:
        source = "唐妩慢悠悠地喝着茶。\n「快走。」"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "唐妩")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "narrative_subject")
        by_rule = ctx.report["speaker_attribution"]["by_rule"]
        self.assertEqual(by_rule["narrative_subject"], 1)
        self.assertEqual(by_rule["colon_subject"], 0)

    def test_speech_verb_exclusion_skips_non_speech_usage(self) -> None:
        source = "她喝了一口「快走。」"
        wordlists = {
            "sv": ["喝", "说"],
            "names": ["唐妩", "许嘉怡", "薇薇安"],
            "ex": ["喝了一口"],
        }
        plain, _ = run_attribution(
            source, [dialogue_record(source)], wordlists=wordlists
        )
        self.assertEqual(plain.speakers[0]["speaker"], "她")
        self.assertEqual(plain.speakers[0]["matched_rule"], "pronoun")

        excluded, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "speech_verb_exclusions": "ex"},
            wordlists=wordlists,
        )
        self.assertEqual(excluded.speakers[0]["speaker"], "[未知]")
        self.assertEqual(excluded.speakers[0]["matched_rule"], "fallback")

    def test_fallback_items_respect_limit_and_speaker_counts(self) -> None:
        source = "第一句「甲甲甲」\n第二句「乙乙乙」"
        records = [dialogue_record(source, 0), dialogue_record(source, 1)]
        ctx, _ = run_attribution(
            source,
            records,
            options={**DEFAULT_OPTIONS, "fallback_limit": 1},
        )
        report = ctx.report["speaker_attribution"]
        self.assertEqual(report["by_rule"]["fallback"], 2)
        self.assertEqual(report["speaker_counts"], {"[未知]": 2})
        self.assertEqual(len(report["fallback_items"]), 1)
        first = report["fallback_items"][0]
        self.assertEqual(first["content"], "甲甲甲")
        self.assertIn("start", first)
        self.assertIn("end", first)
        self.assertIn("previous", first)
        self.assertIn("next", first)

    def test_extended_invalid_options_raise(self) -> None:
        source = "许嘉怡低声道：「快走。」"
        record = dialogue_record(source)
        bad_options = (
            {**DEFAULT_OPTIONS, "narration_chars": -1},
            {**DEFAULT_OPTIONS, "following_chars": "80"},
            {**DEFAULT_OPTIONS, "fallback_limit": -1},
            {**DEFAULT_OPTIONS, "speech_verb_exclusions": "missing"},
            {**DEFAULT_OPTIONS, "speech_verb_exclusions": ""},
            {**DEFAULT_OPTIONS, "colon_implied_attribution": "yes"},
            {**DEFAULT_OPTIONS, "pronouns": "missing"},
            {**DEFAULT_OPTIONS, "pronouns": ""},
            {**DEFAULT_OPTIONS, "pronouns": 3},
        )
        for options in bad_options:
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    run_attribution(source, [record], options=options)

    def test_colon_implied_uses_clause_subject_with_listener_clue(self) -> None:
        source = (
            "看着许嘉怡那副赌气的可爱背影，唐妩有些好笑地摇了摇头，"
            "对薇薇安挑了挑眉：「快走。」"
        )
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "唐妩")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "colon_implied")
        report = ctx.report["speaker_attribution"]
        self.assertEqual(report["by_rule"]["colon_implied"], 1)
        self.assertTrue(report["colon_implied_attribution"])

    def test_colon_implied_falls_back_to_previous_paragraph_sentence(self) -> None:
        source = (
            "薇薇安抱着许嘉怡的脖子。那张小脸上满是认真，"
            "长睫毛扑闪扑闪地瞪着唐妩：「快走。」"
        )
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "薇薇安")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "colon_implied")

    def test_colon_implied_rejects_listener_as_speaker(self) -> None:
        source = (
            "唐妩靠在鞋柜旁。那张小脸上满是认真，"
            "长睫毛扑闪扑闪地瞪着唐妩：「快走。」"
        )
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_colon_implied_requires_listener_clue(self) -> None:
        source = "轻轻笑着，唐妩挑了挑眉：「快走。」"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_colon_implied_can_be_disabled_by_config(self) -> None:
        source = (
            "看着许嘉怡那副赌气的可爱背影，唐妩有些好笑地摇了摇头，"
            "对薇薇安挑了挑眉：「快走。」"
        )
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "colon_implied_attribution": False},
        )

        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")
        self.assertFalse(
            ctx.report["speaker_attribution"]["colon_implied_attribution"]
        )

    def test_leading_comma_continuation_requires_immediate_subject(self) -> None:
        positive = "「快走。」，许嘉怡低声道。"
        ctx, _ = run_attribution(positive, [dialogue_record(positive)])
        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "post_quote")

        negative = "「快走。」，但看着薇薇安的唐妩皱了皱眉。"
        ctx2, _ = run_attribution(negative, [dialogue_record(negative)])
        self.assertEqual(ctx2.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx2.speakers[0]["matched_rule"], "fallback")


class SpeakerPronounTokenTests(unittest.TestCase):
    def test_pronoun_tokens_are_preserved_across_attribution_paths(self) -> None:
        cases = (
            ("我低声道：「快走。」", "我"),
            ("「快走。」爸爸笑着说。", "爸爸"),
            ("老师有些无奈地叹了口气：「快走。」", "老师"),
            ("爷爷端起茶杯。\n「快走。」", "爷爷"),
            (
                "看着许嘉怡的作业，老师有些头疼地摇了摇头，"
                "对薇薇安挑了挑眉：「快走。」",
                "老师",
            ),
            ("「快走。」\n姐姐低声说着。", "姐姐"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")
                self.assertEqual(
                    ctx.report["speaker_attribution"]["speaker_counts"],
                    {expected: 1},
                )

    def test_default_pronoun_table_includes_kinship_titles_and_generic_people(self) -> None:
        cases = (
            ("爸爸低声道：「快走。」", "爸爸"),
            ("妈妈低声道：「快走。」", "妈妈"),
            ("爷爷慢悠悠地说：「快走。」", "爷爷"),
            ("老师慢悠悠地说：「快走。」", "老师"),
            ("医生低声道：「快走。」", "医生"),
            ("老板慢悠悠地说：「快走。」", "老板"),
            ("同学低声道：「快走。」", "同学"),
            ("大家慢悠悠地说：「快走。」", "大家"),
            ("对方低声道：「快走。」", "对方"),
            ("自己低声道：「快走。」", "自己"),
            ("俺低声道：「快走。」", "俺"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")

    def test_pronoun_wordlist_is_configurable_and_replaces_default(self) -> None:
        wordlists = {
            "sv": ["低声", "说", "道"],
            "names": ["唐妩"],
            "pr": ["班主任", "师尊"],
        }
        options = {**DEFAULT_OPTIONS, "pronouns": "pr"}

        source = "班主任严厉地说：「安静。」"
        ctx, _ = run_attribution(
            source, [dialogue_record(source)], options=options, wordlists=wordlists
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "班主任")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "pronoun")

        # 配置了自定义词表后，未列入词表的“爸爸”不再按代词处理
        other = "爸爸低声道：「快走。」"
        ctx2, _ = run_attribution(
            other, [dialogue_record(other)], options=options, wordlists=wordlists
        )
        self.assertEqual(ctx2.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx2.speakers[0]["matched_rule"], "fallback")

    def test_empty_pronoun_wordlist_disables_pronoun_attribution(self) -> None:
        source = "我低声道：「快走。」"
        wordlists = {"sv": ["低声", "说", "道"], "names": ["唐妩"], "pr": []}
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "pronouns": "pr"},
            wordlists=wordlists,
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_character_name_wins_over_title_suffix(self) -> None:
        source = "唐老师低声道：「快走。」"
        wordlists = {
            "sv": ["低声", "说", "道"],
            "names": ["唐老师"],
            "pr": ["老师"],
        }
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "pronouns": "pr"},
            wordlists=wordlists,
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "唐老师")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "explicit_name")

    def test_other_people_word_does_not_leak_he_pronoun(self) -> None:
        source = "「快走。」\n其他人笑了。"
        ctx, _ = run_attribution(source, [dialogue_record(source)])

        self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")


class SpeakerAttributionPositionTests(unittest.TestCase):
    def test_p0_1_fixed_cases(self) -> None:
        cases = (
            ("许嘉怡拉着唐妩说：「你去吧。」", "许嘉怡", "explicit_name"),
            ("许嘉怡看着唐妩说：「你去吧。」", "许嘉怡", "explicit_name"),
            ("唐妩拍着许嘉怡的肩说：「你去吧。」", "唐妩", "explicit_name"),
            ("他拉着唐妩说：「你去吧。」", "他", "pronoun"),
            ("唐妩拉着他说：「你去吧。」", "唐妩", "explicit_name"),
            ("唐妩对许嘉怡说：「你去吧。」", "唐妩", "explicit_name"),
            ("唐妩低声对许嘉怡说：「你去吧。」", "唐妩", "explicit_name"),
            ("唐妩说：「你去吧。」", "唐妩", "explicit_name"),
            ("唐妩和许嘉怡说：「你去吧。」", "唐妩", "explicit_name"),
            ("跟许嘉怡说：「你去吧。」", "[未知]", "fallback"),
            ("对许嘉怡说：「你去吧。」", "[未知]", "fallback"),
            ("面对许嘉怡说：「你去吧。」", "[未知]", "fallback"),
            ("唐妩让许嘉怡说：「你去吧。」", "许嘉怡", "explicit_name"),
            ("唐妩让她小声说：「你去吧。」", "唐妩", "explicit_name"),
            ("唐妩想要许嘉怡说：「你去吧。」", "唐妩", "explicit_name"),
            ("唐妩叫着许嘉怡说：「你去吧。」", "唐妩", "explicit_name"),
            ("站在门边的许嘉怡冷笑道：「哼。」", "许嘉怡", "explicit_name"),
            ("许嘉怡转过身轻声说：「走吧。」", "许嘉怡", "explicit_name"),
            ("唐妩和许嘉怡一起说：「我们走。」", "唐妩", "explicit_name"),
        )
        for source, expected, expected_rule in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], expected_rule)

    def test_causative_verbs_switch_to_known_object_name(self) -> None:
        for verb in (
            "让", "叫", "请", "吩咐", "命令", "逼", "劝", "哄",
            "要求", "允许", "准许", "打发", "指使",
        ):
            source = f"唐妩{verb}许嘉怡说：「你去吧。」"
            with self.subTest(verb=verb):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
                self.assertEqual(ctx.speakers[0]["matched_rule"], "explicit_name")

    def test_non_causative_forms_do_not_switch_speaker(self) -> None:
        cases = (
            "唐妩想要许嘉怡说：「你去吧。」",
            "唐妩需要许嘉怡说：「你去吧。」",
            "唐妩将要许嘉怡说：「你去吧。」",
            "唐妩叫着许嘉怡说：「你去吧。」",
            "唐妩叫了一声许嘉怡说：「你去吧。」",
            "唐妩喊着许嘉怡说：「你去吧。」",
            "唐妩让她小声说：「你去吧。」",
            "唐妩让他说：「你去吧。」",
        )
        for source in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], "唐妩")

    def test_clause_initial_preposition_object_yields_unknown(self) -> None:
        cases = (
            "对许嘉怡说：「你去吧。」",
            "对着许嘉怡说：「你去吧。」",
            "面对许嘉怡说：「你去吧。」",
            "跟许嘉怡说：「你去吧。」",
            "和许嘉怡说：「你去吧。」",
            "与许嘉怡说：「你去吧。」",
            "向许嘉怡说：「你去吧。」",
            "朝许嘉怡说：「你去吧。」",
            "冲许嘉怡说：「你去吧。」",
            "对她说：「你去吧。」",
        )
        for source in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
                self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_subject_with_preposition_object_still_attributes_to_subject(self) -> None:
        for source in (
            "唐妩跟许嘉怡说：「你去吧。」",
            "唐妩向许嘉怡说：「你去吧。」",
        ):
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], "唐妩")

    def test_following_narration_ignores_names_beyond_first_clause(self) -> None:
        cases = (
            "「你好」一阵风吹过，许嘉怡低声说",
            "「你好」，一阵风吹过，许嘉怡低声说",
            "「你好」一阵风吹过；许嘉怡低声说",
        )
        for source in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
                self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")

    def test_following_narration_keeps_first_clause_subject(self) -> None:
        cases = (
            ("「你好」她低声说", "她", "pronoun"),
            ("「你好」，她低声说", "她", "pronoun"),
            ("「你好」唐妩拍着许嘉怡的肩说", "唐妩", "post_quote"),
            (
                "「不准欺负怡怡！」\n薇薇安听到唐妩要「惩罚」许嘉怡，立刻鼓起腮帮子。",
                "薇薇安",
                "post_quote",
            ),
        )
        for source, expected, expected_rule in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(source, [dialogue_record(source)])

                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], expected_rule)

    def test_name_overlap_warnings_are_recorded_without_changing_order(self) -> None:
        wordlists = {
            "sv": ["低声", "说", "道", "问", "冷笑"],
            "names": ["唐妩", "许嘉怡", "薇薇安", "小许"],
        }
        options = {
            "context_chars": 30,
            "speech_verbs": "sv",
            "character_names": "names",
        }
        source = "小许嘉怡拉着唐妩说：「你去吧。」"
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options=options,
            wordlists=wordlists,
        )
        # 排序键不变：仍按最早位置取「小许」，只额外记录词表重叠告警
        self.assertEqual(ctx.speakers[0]["speaker"], "小许")
        self.assertEqual(
            ctx.report["speaker_attribution"]["name_overlap_warnings"],
            [
                {
                    "start": 0,
                    "end": 4,
                    "names": ["许嘉怡", "小许"],
                    "fragment": "小许嘉怡",
                }
            ],
        )

        no_overlap = "小许拉着许嘉怡说：「你去吧。」"
        ctx2, _ = run_attribution(
            no_overlap,
            [dialogue_record(no_overlap)],
            options=options,
            wordlists=wordlists,
        )
        self.assertEqual(ctx2.speakers[0]["speaker"], "小许")
        self.assertEqual(
            ctx2.report["speaker_attribution"]["name_overlap_warnings"], []
        )

        plain, _ = run_attribution(source, [dialogue_record(source)])
        self.assertEqual(
            plain.report["speaker_attribution"]["name_overlap_warnings"], []
        )

    def test_name_overlap_warnings_respect_limit(self) -> None:
        wordlists = {
            "sv": ["说"],
            "names": ["许嘉怡", "小许"],
        }
        options = {"context_chars": 30, "speech_verbs": "sv", "character_names": "names"}
        source = "小许嘉怡说：「你去吧。」\n" * 25
        records = [
            dialogue_record(source, index)
            for index in range(source.count("「"))
        ]
        ctx, _ = run_attribution(
            source, records, options=options, wordlists=wordlists
        )
        self.assertEqual(
            len(ctx.report["speaker_attribution"]["name_overlap_warnings"]), 20
        )


COMMA_WORDLISTS = {
    "sv": ["低声", "说", "道", "问", "冷笑"],
    "names": ["唐妩", "许嘉怡", "薇薇安", "苏晚"],
}


def comma_record(text: str, index: int = 0) -> dict[str, object]:
    """返回 ``matched_rule="comma_trailing"`` 的对话记录（模拟引号分类结果）。"""
    record = dialogue_record(text, index)
    record["matched_rule"] = "comma_trailing"
    return record


class CommaSubjectAttributionTests(unittest.TestCase):
    """comma_subject：逗号台词取逗号前同一句内离逗号最近的分句主语。"""

    def test_comma_clause_name_gives_comma_subject(self) -> None:
        source = "唐妩把其中一罐递过去，「拿着，手都冻红了。」"
        ctx, _ = run_attribution(
            source, [comma_record(source)], wordlists=COMMA_WORDLISTS
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("唐妩", "comma_subject"),
        )
        report = ctx.report["speaker_attribution"]
        self.assertEqual(report["by_rule"]["comma_subject"], 1)
        self.assertEqual(report["by_rule"]["fallback"], 0)

    def test_comma_clause_pronoun_gives_pronoun(self) -> None:
        source = "他有点不好意思地挠了挠头，「刚才走得急，把您的勺子落在店里了。」"
        ctx, _ = run_attribution(
            source, [comma_record(source)], wordlists=COMMA_WORDLISTS
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("他", "pronoun"),
        )

    def test_nearest_subject_clause_wins(self) -> None:
        cases = (
            # 最后一个分句无主语（被烫得直吸气），向左回退到有主语的分句
            ("苏晚猛喝了一大口，被烫得直吸气，「嘶——好烫好烫烫——」", "苏晚"),
            # 多个分句都有主语时取离逗号最近的那个
            ("唐妩看了许嘉怡一眼，许嘉怡低下头，「对不起。」", "许嘉怡"),
            ("苏晚把杯子推过去，薇薇安摆摆手，「不用了。」", "薇薇安"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(
                    source, [comma_record(source)], wordlists=COMMA_WORDLISTS
                )
                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], "comma_subject")

    def test_hard_wrapped_clause_and_quote_boundary(self) -> None:
        # 允许跨单个硬换行取分句主语；已闭合的前一段引号内部的人名不外泄
        cases = (
            ("她看着窗外，唐妩把杯\r\n往桌上放，「喝吧。」", "唐妩"),
            ("「不是我拿的。」薇薇安摆摆手，「我没拿。」", "薇薇安", 1),
        )
        for item in cases:
            source, expected = item[0], item[1]
            index = item[2] if len(item) > 2 else 0
            with self.subTest(source=source):
                ctx, _ = run_attribution(
                    source,
                    [comma_record(source, index)],
                    wordlists=COMMA_WORDLISTS,
                )
                self.assertEqual(ctx.speakers[0]["speaker"], expected)
                self.assertEqual(ctx.speakers[0]["matched_rule"], "comma_subject")

    def test_unresolved_comma_subject_falls_back_without_borrowing(self) -> None:
        # 主语“老陈”不在词表：不得借用上一句的言语动词（唐妩）或引号后的听者反应
        cases = (
            "唐妩低声说：「走吧。」\n\n老陈摆摆手，「不用了。」",
            "老陈摆摆手，「不用了。」唐妩没接话，低头喝茶。",
        )
        for source, index in ((cases[0], 1), (cases[1], 0)):
            with self.subTest(source=source):
                ctx, _ = run_attribution(
                    source,
                    [comma_record(source, index)],
                    wordlists=COMMA_WORDLISTS,
                )
                self.assertEqual(
                    (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
                    ("[未知]", "fallback"),
                )

    def test_only_comma_trailing_records_use_comma_subject(self) -> None:
        source = "唐妩把其中一罐递过去，「拿着，手都冻红了。」"
        ctx, _ = run_attribution(
            source, [dialogue_record(source)], wordlists=COMMA_WORDLISTS
        )
        self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")
        self.assertEqual(
            ctx.report["speaker_attribution"]["by_rule"]["comma_subject"], 0
        )


ATTRIBUTIVE_WORDLISTS = {
    "sv": ["低声", "说", "道", "问", "冷笑"],
    "names": ["唐妩", "许嘉怡", "薇薇安"],
    "pr": ["老师", "班主任", "同学", "父亲", "朋友", "她", "他"],
}
ATTRIBUTIVE_OPTIONS = {**DEFAULT_OPTIONS, "pronouns": "pr"}


class AttributiveSubjectTests(unittest.TestCase):
    """人名/称谓作定语（X的老师）时不得把 X 当说话人。"""

    def test_colon_subject_attributive_name_resolves_head_title(self) -> None:
        for source in (
            "许嘉怡的老师推门进来，扶了扶眼镜：「都堵在走廊里做什么？」",
            "许嘉怡的老师站在廊下，手里捏着一封信，说：「这封信得今晚送出去。」",
        ):
            with self.subTest(source=source):
                ctx, _ = run_attribution(
                    source,
                    [dialogue_record(source)],
                    options=ATTRIBUTIVE_OPTIONS,
                    wordlists=ATTRIBUTIVE_WORDLISTS,
                )
                self.assertEqual(
                    (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
                    ("老师", "pronoun"),
                )

    def test_explicit_speech_verb_attributive_name_resolves_head_title(self) -> None:
        source = "许嘉怡的老师低声道：「都堵在走廊里做什么？」"
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options=ATTRIBUTIVE_OPTIONS,
            wordlists=ATTRIBUTIVE_WORDLISTS,
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("老师", "pronoun"),
        )

    def test_pronoun_attributive_resolves_head_title(self) -> None:
        source = "她的老师推门进来：「怎么了？」"
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options=ATTRIBUTIVE_OPTIONS,
            wordlists=ATTRIBUTIVE_WORDLISTS,
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("老师", "pronoun"),
        )

    def test_de_que_is_not_treated_as_attributive(self) -> None:
        cases = (
            (
                "许嘉怡的确低声道：「快走。」",
                "许嘉怡",
                "explicit_name",
            ),
            (
                "许嘉怡的确很生气：「快走。」",
                "许嘉怡",
                "colon_subject",
            ),
        )
        for source, expected, expected_rule in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(
                    source,
                    [dialogue_record(source)],
                    options=ATTRIBUTIVE_OPTIONS,
                    wordlists=ATTRIBUTIVE_WORDLISTS,
                )
                self.assertEqual(
                    (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
                    (expected, expected_rule),
                )

    def test_attributive_guard_does_not_leap_to_later_object_name(self) -> None:
        source = "许嘉怡的老师看着唐妩说：「别闹。」"
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options=ATTRIBUTIVE_OPTIONS,
            wordlists=ATTRIBUTIVE_WORDLISTS,
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("老师", "pronoun"),
        )

    def test_non_title_head_and_appositive_fall_back(self) -> None:
        cases = (
            "许嘉怡的声音响起来：「别闹。」",
            "许嘉怡的同学唐妩说：「别闹。」",
            "看着许嘉怡的老师说：「别闹。」",
        )
        for source in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(
                    source,
                    [dialogue_record(source)],
                    options=ATTRIBUTIVE_OPTIONS,
                    wordlists=ATTRIBUTIVE_WORDLISTS,
                )
                self.assertEqual(
                    (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
                    ("[未知]", "fallback"),
                )

    def test_comma_and_post_quote_paths_use_same_guard(self) -> None:
        comma_source = "许嘉怡的老师推门进来，「都堵在走廊里做什么？」"
        ctx, _ = run_attribution(
            comma_source,
            [comma_record(comma_source)],
            options=ATTRIBUTIVE_OPTIONS,
            wordlists=ATTRIBUTIVE_WORDLISTS,
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("老师", "pronoun"),
        )

        post_source = "「都堵在走廊里做什么？」许嘉怡的老师推门进来。"
        ctx2, _ = run_attribution(
            post_source,
            [dialogue_record(post_source)],
            options=ATTRIBUTIVE_OPTIONS,
            wordlists=ATTRIBUTIVE_WORDLISTS,
        )
        self.assertEqual(
            (ctx2.speakers[0]["speaker"], ctx2.speakers[0]["matched_rule"]),
            ("老师", "pronoun"),
        )

    def test_causative_object_attributive_resolves_head_title(self) -> None:
        source = "唐妩让许嘉怡的老师说：「你去吧。」"
        ctx, _ = run_attribution(
            source,
            [dialogue_record(source)],
            options=ATTRIBUTIVE_OPTIONS,
            wordlists=ATTRIBUTIVE_WORDLISTS,
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("老师", "pronoun"),
        )


def quoted_record(
    text: str, opening: str, closing: str, *, label: str = "special", rule: str = "synthetic"
) -> dict[str, object]:
    """构造任意定界符的引号记录（用于非对话引号打码测试）。"""
    start = text.index(opening)
    end = text.index(closing, start + 1) + len(closing)
    return {
        "start": start,
        "end": end,
        "content": text[start + 1 : end - 1],
        "context": text[max(0, start - 8) : start],
        "label": label,
        "matched_rule": rule,
    }


class ParagraphAndQuoteIsolationTests(unittest.TestCase):
    """归属上下文只读叙述：空行段落截断 + 所有引号内部打码。"""

    def test_cross_paragraph_speech_verb_and_narration_are_clipped(self) -> None:
        cases = (
            ("唐妩低声说：「你先走。」\n\n「走吧。」\n", 1),
            ("唐妩把杯子重重放在桌上。\n\n「走吧。」\n", 0),
        )
        for source, index in cases:
            with self.subTest(source=source):
                ctx, _ = run_attribution(
                    source, [dialogue_record(source, index)]
                )
                self.assertEqual(
                    (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
                    ("[未知]", "fallback"),
                )

    def test_cross_paragraph_following_reaction_is_ignored(self) -> None:
        source = "「走吧。」\n\n唐妩没动，低头收拾杯子。\n"
        ctx, _ = run_attribution(source, [dialogue_record(source)])
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("[未知]", "fallback"),
        )

    def test_paragraph_clipping_lets_inline_tag_take_over(self) -> None:
        source = "「……三天。」许嘉怡咬着牙说。\n\n「五天。」唐妩答得飞快。\n"
        ctx, _ = run_attribution(source, [dialogue_record(source, 1)])
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("唐妩", "post_quote"),
        )

    def test_non_dialogue_quote_interior_is_ignored(self) -> None:
        source = "屏幕上写着“唐妩说：别动”，「快走！」"
        records = [
            quoted_record(
                source, "“", "”", label="special", rule="non_dialogue_pattern:title_frame"
            ),
            dialogue_record(source),
        ]
        ctx, _ = run_attribution(source, records)
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("[未知]", "fallback"),
        )

    def test_previous_dialogue_interior_is_ignored(self) -> None:
        source = "「唐妩说：快走。」「什么？」"
        records = [dialogue_record(source, 0), dialogue_record(source, 1)]
        ctx, _ = run_attribution(source, records)
        self.assertEqual(
            (ctx.speakers[1]["speaker"], ctx.speakers[1]["matched_rule"]),
            ("[未知]", "fallback"),
        )

    def test_following_narration_embedded_quote_interior_is_ignored(self) -> None:
        source = "「快走。」屏幕上“唐妩”两个字亮了起来。"
        records = [
            dialogue_record(source),
            quoted_record(source, "“", "”"),
        ]
        ctx, _ = run_attribution(source, records)
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("[未知]", "fallback"),
        )

    def test_switches_off_restore_old_behavior(self) -> None:
        narrative = "唐妩把杯子重重放在桌上。\n\n「走吧。」\n"
        ctx, _ = run_attribution(
            narrative,
            [dialogue_record(narrative, 0)],
            options={**DEFAULT_OPTIONS, "paragraph_boundary_clipping": False},
        )
        self.assertEqual(
            (ctx.speakers[0]["speaker"], ctx.speakers[0]["matched_rule"]),
            ("唐妩", "narrative_subject"),
        )
        self.assertFalse(
            ctx.report["speaker_attribution"]["paragraph_boundary_clipping"]
        )

        quote = "屏幕上写着“唐妩说：别动”，「快走！」"
        records = [
            quoted_record(quote, "“", "”", label="special"),
            dialogue_record(quote),
        ]
        ctx2, _ = run_attribution(
            quote,
            records,
            options={**DEFAULT_OPTIONS, "mask_quote_interiors": False},
        )
        self.assertEqual(
            (ctx2.speakers[0]["speaker"], ctx2.speakers[0]["matched_rule"]),
            ("唐妩", "explicit_name"),
        )
        self.assertFalse(ctx2.report["speaker_attribution"]["mask_quote_interiors"])

    def test_invalid_switch_values_raise(self) -> None:
        for key, value in (
            ("paragraph_boundary_clipping", "yes"),
            ("mask_quote_interiors", 1),
        ):
            with self.subTest(key=key):
                source = "「快走。」"
                with self.assertRaises(ValueError):
                    run_attribution(
                        source,
                        [dialogue_record(source)],
                        options={**DEFAULT_OPTIONS, key: value},
                    )


if __name__ == "__main__":
    unittest.main()

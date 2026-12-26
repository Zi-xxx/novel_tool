"""说话人归属细化策略测试（默认全部关闭；逐条独立开关验证）。"""

from __future__ import annotations

import re
import unittest

from core.rule_base import Context
from rules.speaker_attribution import SpeakerAttributionRule
from rules.speaker_evidence.aggressive import SPEAKER_STRATEGY_KEYS

DEFAULT_WORDLISTS = {
    "sv": ["低声", "说", "道", "问", "冷笑", "嘟囔"],
    "names": ["唐妩", "许嘉怡", "薇薇安"],
}
DEFAULT_OPTIONS = {
    "context_chars": 30,
    "speech_verbs": "sv",
    "character_names": "names",
}


def dialogue_record(
    text: str,
    index: int = 0,
    *,
    quote_rule: str = "synthetic",
) -> dict[str, object]:
    matches = list(re.finditer(r"「[^」]*」", text))
    match = matches[index]
    return {
        "start": match.start(),
        "end": match.end(),
        "content": text[match.start() + 1 : match.end() - 1],
        "context": text[max(0, match.start() - 8) : match.start()],
        "label": "dialogue",
        "matched_rule": quote_rule,
    }


def run_attribution(
    text: str,
    records: list[dict[str, object]],
    *,
    options: dict[str, object] | None = None,
) -> Context:
    merged = dict(DEFAULT_OPTIONS if options is None else options)
    ctx = Context(
        config={"speaker_attribution": merged},
        wordlists=dict(DEFAULT_WORDLISTS),
        classifications=[dict(record) for record in records],
    )
    SpeakerAttributionRule().apply(text, ctx)
    return ctx


class StrategyBaselineTests(unittest.TestCase):
    def test_all_off_is_identical_to_omitted_flags(self) -> None:
        source = (
            "「你来了。」\n\n许嘉怡低声道。\n\n"
            "唐妩把杯子放下。\n雨点打在窗上。\n「走吧。」\n\n"
            "许嘉怡看着唐妩说：「坐吧。」\n「嗯。」\n"
        )
        records = [
            dialogue_record(source, index, quote_rule="standalone_line")
            for index in range(4)
        ]
        omitted = run_attribution(source, records)
        explicit_off = run_attribution(
            source,
            records,
            options={
                **DEFAULT_OPTIONS,
                **{key: False for key in SPEAKER_STRATEGY_KEYS},
            },
        )
        self.assertEqual(omitted.speakers, explicit_off.speakers)
        self.assertEqual(omitted.report, explicit_off.report)
        report = explicit_off.report["speaker_attribution"]
        self.assertNotIn("enabled_strategies", report)
        self.assertNotIn("by_strategy", report)

    def test_invalid_flag_type_raises(self) -> None:
        source = "「你来了。」\n\n许嘉怡低声道。"
        record = dialogue_record(source)
        with self.assertRaises(ValueError):
            run_attribution(
                source,
                [record],
                options={**DEFAULT_OPTIONS, "post_quote_tag_rejoin": "yes"},
            )


class PostQuoteTagRejoinTests(unittest.TestCase):
    def test_blank_line_pure_tag_paragraph_rejoins_speaker(self) -> None:
        source = "「你来了。」\n\n许嘉怡低声道。"
        baseline = run_attribution(source, [dialogue_record(source)])
        self.assertEqual(baseline.speakers[0]["speaker"], "[未知]")

        ctx = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "post_quote_tag_rejoin": True},
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(
            ctx.speakers[0]["matched_rule"], "strategy_post_quote_tag_rejoin"
        )
        report = ctx.report["speaker_attribution"]
        self.assertEqual(report["by_strategy"]["post_quote_tag_rejoin"], 1)
        self.assertEqual(report["enabled_strategies"], ["post_quote_tag_rejoin"])

    def test_tag_with_trailing_particle_is_accepted(self) -> None:
        source = "「走吧。」\n\n许嘉怡低声说着。"
        ctx = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "post_quote_tag_rejoin": True},
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")

    def test_action_reaction_and_negated_paragraphs_are_rejected(self) -> None:
        cases = (
            "「你来了。」\n\n唐妩没动，低头收拾杯子。",
            "「你来了。」\n\n许嘉怡不想说。",
            "「你来了。」\n\n许嘉怡低声道：「坐吧。」",
            "「你来了。」\n\n许嘉怡低声道，声音有点抖。",
        )
        for source in cases:
            with self.subTest(source=source):
                ctx = run_attribution(
                    source,
                    [dialogue_record(source)],
                    options={**DEFAULT_OPTIONS, "post_quote_tag_rejoin": True},
                )
                self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
                self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")
                report = ctx.report["speaker_attribution"]
                self.assertEqual(report["by_strategy"]["post_quote_tag_rejoin"], 0)


class NarrativeSubjectPersistenceTests(unittest.TestCase):
    def test_ambient_sentence_after_subject_reuses_earlier_subject(self) -> None:
        source = (
            "唐妩把杯子放下，转身去拿伞。\n"
            "雨点噼里啪啦地打在窗玻璃上。\n"
            "「走吧。」"
        )
        baseline = run_attribution(source, [dialogue_record(source)])
        self.assertEqual(baseline.speakers[0]["speaker"], "[未知]")

        ctx = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "narrative_subject_persistence": True},
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "唐妩")
        self.assertEqual(
            ctx.speakers[0]["matched_rule"],
            "strategy_narrative_subject_persistence",
        )
        report = ctx.report["speaker_attribution"]
        self.assertEqual(report["by_strategy"]["narrative_subject_persistence"], 1)

    def test_existing_narrative_subject_is_not_overridden(self) -> None:
        source = (
            "唐妩把杯子放下。\n"
            "许嘉怡走了过来。\n"
            "「走吧。」"
        )
        baseline = run_attribution(source, [dialogue_record(source)])
        self.assertEqual(baseline.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(
            baseline.speakers[0]["matched_rule"], "narrative_subject"
        )
        ctx = run_attribution(
            source,
            [dialogue_record(source)],
            options={**DEFAULT_OPTIONS, "narrative_subject_persistence": True},
        )
        self.assertEqual(ctx.speakers[0]["speaker"], "许嘉怡")
        self.assertEqual(ctx.speakers[0]["matched_rule"], "narrative_subject")

    def test_does_not_cross_blank_line_or_guess_when_last_sentence_has_person(self) -> None:
        cases = (
            (
                "唐妩把杯子放下。\n\n"
                "雨点噼里啪啦地打在窗玻璃上。\n"
                "「走吧。」"
            ),
            (
                "唐妩把杯子放下。\n"
                "雨点打在许嘉怡的窗上。\n"
                "「走吧。」"
            ),
            (
                "唐妩把杯子放下。\n"
                "雨点打在许嘉怡的窗上。\n"
                "风越吹越大。\n"
                "「走吧。」"
            ),
        )
        for source in cases:
            with self.subTest(source=source):
                ctx = run_attribution(
                    source,
                    [dialogue_record(source)],
                    options={
                        **DEFAULT_OPTIONS,
                        "narrative_subject_persistence": True,
                    },
                )
                self.assertEqual(ctx.speakers[0]["speaker"], "[未知]")
                self.assertEqual(ctx.speakers[0]["matched_rule"], "fallback")


class TurnAlternationTests(unittest.TestCase):
    def test_two_participants_alternate_for_standalone_fallbacks(self) -> None:
        source = (
            "许嘉怡看了唐妩一眼，说：「你来了。」\n"
            "「嗯。」\n"
            "「坐吧。」"
        )
        records = [
            dialogue_record(source, 0),
            dialogue_record(source, 1, quote_rule="standalone_line"),
            dialogue_record(source, 2, quote_rule="standalone_line"),
        ]
        baseline = run_attribution(source, records)
        self.assertEqual(
            [item["speaker"] for item in baseline.speakers],
            ["许嘉怡", "[未知]", "[未知]"],
        )
        ctx = run_attribution(
            source,
            records,
            options={**DEFAULT_OPTIONS, "turn_alternation_dialogue": True},
        )
        self.assertEqual(
            [item["speaker"] for item in ctx.speakers],
            ["许嘉怡", "唐妩", "许嘉怡"],
        )
        self.assertEqual(
            [item["matched_rule"] for item in ctx.speakers],
            [
                baseline.speakers[0]["matched_rule"],
                "strategy_turn_alternation_dialogue",
                "strategy_turn_alternation_dialogue",
            ],
        )
        report = ctx.report["speaker_attribution"]
        self.assertEqual(report["by_strategy"]["turn_alternation_dialogue"], 2)

    def test_three_or_one_participants_do_not_guess(self) -> None:
        cases = (
            (
                "许嘉怡、唐妩和薇薇安都在场。许嘉怡说：「来了。」\n"
                "屋外的雨声忽然大了起来，三个人都看着桌上的杯子。\n"
                "「嗯。」",
            ),
            (
                "「嗯。」\n「好。」",
            ),
        )
        for (source,) in cases:
            records = [
                dialogue_record(source, index, quote_rule="standalone_line")
                for index in range(len(list(re.finditer(r"「[^」]*」", source))))
            ]
            ctx = run_attribution(
                source,
                records,
                options={**DEFAULT_OPTIONS, "turn_alternation_dialogue": True},
            )
            self.assertEqual(
                ctx.speakers[-1]["matched_rule"], "fallback", source
            )

    def test_non_standalone_fallback_breaks_alternation_anchor(self) -> None:
        source = (
            "许嘉怡看了唐妩一眼，说：「你来了。」\n"
            "「嗯。」\n"
            "「好。」"
        )
        records = [
            dialogue_record(source, 0),
            dialogue_record(source, 1, quote_rule="synthetic"),
            dialogue_record(source, 2, quote_rule="standalone_line"),
        ]
        baseline = run_attribution(source, records)
        self.assertEqual(baseline.speakers[1]["speaker"], "[未知]")
        self.assertEqual(baseline.speakers[2]["speaker"], "[未知]")
        ctx = run_attribution(
            source,
            records,
            options={**DEFAULT_OPTIONS, "turn_alternation_dialogue": True},
        )
        self.assertEqual(ctx.speakers[1]["speaker"], "[未知]")
        self.assertEqual(ctx.speakers[2]["speaker"], "[未知]")


class InheritPreviousSpeakerTests(unittest.TestCase):
    def test_remaining_fallback_inherits_last_known_speaker(self) -> None:
        source = "许嘉怡说：「来了。」\n\n「嗯。」\n\n「好。」"
        records = [
            dialogue_record(source, index) for index in range(3)
        ]
        baseline = run_attribution(source, records)
        self.assertEqual(
            [item["speaker"] for item in baseline.speakers],
            ["许嘉怡", "[未知]", "[未知]"],
        )
        ctx = run_attribution(
            source,
            records,
            options={**DEFAULT_OPTIONS, "inherit_previous_speaker": True},
        )
        self.assertEqual(
            [item["speaker"] for item in ctx.speakers],
            ["许嘉怡", "许嘉怡", "许嘉怡"],
        )
        self.assertEqual(
            [item["matched_rule"] for item in ctx.speakers],
            [
                "explicit_name",
                "strategy_inherit_previous_speaker",
                "strategy_inherit_previous_speaker",
            ],
        )
        report = ctx.report["speaker_attribution"]
        self.assertEqual(report["by_strategy"]["inherit_previous_speaker"], 2)

    def test_without_previous_known_speaker_stays_unknown(self) -> None:
        source = "「嗯。」\n「走吧。」"
        records = [dialogue_record(source, index) for index in range(2)]
        ctx = run_attribution(
            source,
            records,
            options={**DEFAULT_OPTIONS, "inherit_previous_speaker": True},
        )
        self.assertEqual(
            [item["speaker"] for item in ctx.speakers], ["[未知]", "[未知]"]
        )

    def test_existing_conclusion_is_not_overridden(self) -> None:
        source = "许嘉怡说：「来了。」\n\n唐妩低声道：「嗯。」"
        records = [dialogue_record(source, index) for index in range(2)]
        ctx = run_attribution(
            source,
            records,
            options={**DEFAULT_OPTIONS, "inherit_previous_speaker": True},
        )
        self.assertEqual(
            [item["speaker"] for item in ctx.speakers], ["许嘉怡", "唐妩"]
        )


if __name__ == "__main__":
    unittest.main()

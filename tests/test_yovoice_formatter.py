from __future__ import annotations

import re
import unittest
from pathlib import Path

from core.pipeline import Pipeline
from core.rule_base import Context
from rules.yovoice_formatter import YovoiceFormatterRule

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_OPTIONS = {
    "narration_prefix": "[旁白] ",
    "unknown_speaker": "[未知]",
    "label_map": {
        "dialogue": "{speaker} {content}",
        "unknown": "[未知] {content}",
    },
    "inline_map": {"special": "【{content}】"},
    "line_ending": "lf",
    "trailing_newline": True,
}
STORY_OPTIONS = {**DEFAULT_OPTIONS, "mode": "story"}


def build_records(
    text: str, labels: list[str], *, pattern: str = r"「[^」]*」"
) -> list[dict[str, object]]:
    matches = list(re.finditer(pattern, text))
    assert len(matches) == len(labels), (len(matches), len(labels))
    return [
        {
            "start": match.start(),
            "end": match.end(),
            "content": match.group(0)[1:-1],
            "context": "",
            "label": label,
            "matched_rule": "synthetic",
        }
        for match, label in zip(matches, labels, strict=True)
    ]


def run_formatter(
    text: str,
    records: list[dict[str, object]],
    *,
    speakers: list[dict[str, object]] | None = None,
    options: dict[str, object] | None = None,
) -> tuple[str, Context]:
    ctx = Context(
        config={"yovoice_formatter": dict(DEFAULT_OPTIONS if options is None else options)},
        classifications=[dict(record) for record in records],
        speakers=list(speakers or []),
    )
    output = YovoiceFormatterRule().apply(text, ctx)
    return output, ctx


class YovoiceFormatterRuleTests(unittest.TestCase):
    def test_dialogue_special_and_narration_are_rendered_line_by_line(self) -> None:
        source = "前文叙述。「对话内容」后文接着。所谓「重点提示」结束。"
        records = build_records(source, ["dialogue", "special"])
        speakers = [
            {
                "start": records[0]["start"],
                "end": records[0]["end"],
                "speaker": "唐妩",
                "matched_rule": "explicit_name",
            }
        ]

        output, ctx = run_formatter(source, records, speakers=speakers)

        self.assertEqual(
            output,
            "[旁白] 前文叙述。\n"
            "[唐妩] 对话内容\n"
            "[旁白] 后文接着。所谓【重点提示】结束。\n",
        )
        self.assertNotIn("「", output)
        self.assertNotIn("」", output)
        self.assertEqual(
            ctx.report["yovoice_formatter"],
            {
                "total": 2,
                "rendered_by_label": {"dialogue": 1, "special": 1},
                "inlined_by_label": {"special": 1},
                "unmapped_total": 0,
                "unmapped_by_label": {},
                "dialogue_without_speaker": 0,
                "lines": 3,
                "warnings": [],
            },
        )

    def test_dialogue_uses_speaker_from_ctx_and_brackets_placeholders(self) -> None:
        source = "「甲台词」「乙台词」「丙台词」"
        records = build_records(source, ["dialogue", "dialogue", "dialogue"])
        speakers = [
            {
                "start": records[0]["start"],
                "end": records[0]["end"],
                "speaker": "我",
                "matched_rule": "pronoun",
            },
            {
                "start": records[1]["start"],
                "end": records[1]["end"],
                "speaker": "[未知]",
                "matched_rule": "fallback",
            },
        ]

        output, ctx = run_formatter(source, records, speakers=speakers)

        self.assertEqual(
            output,
            "[我] 甲台词\n[未知] 乙台词\n[未知] 丙台词\n",
        )
        self.assertEqual(
            ctx.report["yovoice_formatter"]["dialogue_without_speaker"], 2
        )

    def test_other_labels_use_label_map_and_unmapped_labels_warn_as_narration(self) -> None:
        source = "「字幕一」「字幕二」「没配置」"
        records = build_records(source, ["caption", "caption", "mystery"])
        options = {
            **DEFAULT_OPTIONS,
            "label_map": {
                **DEFAULT_OPTIONS["label_map"],
                "caption": "[字幕] {content}",
            },
        }

        output, ctx = run_formatter(source, records, options=options)

        self.assertEqual(
            output,
            "[字幕] 字幕一\n[字幕] 字幕二\n[旁白] 没配置\n",
        )
        report = ctx.report["yovoice_formatter"]
        self.assertEqual(
            report["rendered_by_label"],
            {"caption": 2, "mystery": 1},
        )
        self.assertEqual(report["unmapped_total"], 1)
        self.assertEqual(report["unmapped_by_label"], {"mystery": 1})
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("mystery", report["warnings"][0])

    def test_unknown_label_uses_configured_template(self) -> None:
        source = "屏幕显示「嗯」结束。"
        records = build_records(source, ["unknown"])

        output, _ = run_formatter(source, records)

        self.assertEqual(output, "[旁白] 屏幕显示\n[未知] 嗯\n[旁白] 结束。\n")

    def test_inline_label_is_replaced_inside_single_narration_line(self) -> None:
        source = (
            "她没有顺着唐妩的逗弄继续去欺负已经快要烧成「蒸汽姬」的许嘉怡，"
            "反而像是哄小孩子似的，有些娇憨地歪了歪脑袋。"
        )
        records = build_records(source, ["special"])

        output, ctx = run_formatter(source, records)

        self.assertEqual(
            output,
            "[旁白] 她没有顺着唐妩的逗弄继续去欺负已经快要烧成【蒸汽姬】的许嘉怡，"
            "反而像是哄小孩子似的，有些娇憨地歪了歪脑袋。\n",
        )
        report = ctx.report["yovoice_formatter"]
        self.assertEqual(report["rendered_by_label"], {"special": 1})
        self.assertEqual(report["inlined_by_label"], {"special": 1})
        self.assertEqual(report["lines"], 1)

    def test_consecutive_inline_labels_and_newlines_keep_paragraphs(self) -> None:
        source = "第一行「甲」和「乙」。\n第二行「丙」。\n"
        records = build_records(source, ["special", "special", "special"])

        output, ctx = run_formatter(source, records)

        self.assertEqual(
            output,
            "[旁白] 第一行【甲】和【乙】。\n"
            "[旁白] 第二行【丙】。\n",
        )
        self.assertEqual(
            ctx.report["yovoice_formatter"]["inlined_by_label"], {"special": 3}
        )

    def test_inline_map_is_optional_and_can_customize_wrapper(self) -> None:
        source = "所谓「重点」。"
        records = build_records(source, ["special"])
        options = {
            **DEFAULT_OPTIONS,
            "inline_map": {"special": "『{content}』"},
        }

        output, ctx = run_formatter(source, records, options=options)

        self.assertEqual(output, "[旁白] 所谓『重点』。\n")
        self.assertEqual(
            ctx.report["yovoice_formatter"]["inlined_by_label"], {"special": 1}
        )

        line_render_options = {
            **DEFAULT_OPTIONS,
            "inline_map": {},
            "label_map": {
                **DEFAULT_OPTIONS["label_map"],
                "special": "[旁白] {content}",
            },
        }
        line_output, line_ctx = run_formatter(
            source, records, options=line_render_options
        )
        self.assertEqual(line_output, "[旁白] 所谓\n[旁白] 重点\n[旁白] 。\n")
        self.assertEqual(
            line_ctx.report["yovoice_formatter"]["inlined_by_label"], {}
        )

    def test_consumes_classifications_without_rescanning_quotes(self) -> None:
        source = "这里有一个未分类的「引号」和已分类的「台词」。"
        start = source.index("「台词」")
        end = start + len("「台词」")
        records = [
            {
                "start": start,
                "end": end,
                "content": "台词",
                "context": "",
                "label": "dialogue",
                "matched_rule": "synthetic",
            }
        ]

        output, _ = run_formatter(source, records)

        # 未进入 classifications 的「引号」原样保留在旁白中
        self.assertEqual(
            output,
            "[旁白] 这里有一个未分类的「引号」和已分类的\n"
            "[未知] 台词\n"
            "[旁白] 。\n",
        )

    def test_paragraph_breaks_are_preserved(self) -> None:
        source = "第一段。\n「第一句」\n\n「第二句」\n第二段。\n"
        records = build_records(source, ["dialogue", "dialogue"])

        output, _ = run_formatter(source, records)

        self.assertEqual(
            output,
            "[旁白] 第一段。\n"
            "[未知] 第一句\n"
            "\n"
            "[未知] 第二句\n"
            "[旁白] 第二段。\n",
        )

    def test_content_braces_and_line_endings_do_not_break_templates(self) -> None:
        source = "「含{花括号}的台词」"
        records = build_records(source, ["dialogue"])
        options = {
            **DEFAULT_OPTIONS,
            "line_ending": "crlf",
            "trailing_newline": False,
        }

        output, _ = run_formatter(source, records, options=options)

        self.assertEqual(output, "[未知] 含{花括号}的台词")

    def test_misaligned_offsets_and_bad_config_are_rejected(self) -> None:
        source = "正文「台词」"
        records = build_records(source, ["dialogue"])

        bad_records = [{**records[0], "start": 0, "end": 99}]
        with self.assertRaises(ValueError):
            run_formatter(source, bad_records)

        overlapping = [
            {"start": 0, "end": 4, "content": "正文", "label": "unknown"},
            {"start": 2, "end": 6, "content": "文「台", "label": "unknown"},
        ]
        with self.assertRaises(ValueError):
            run_formatter(source, overlapping)

        for options in (
            {"narration_prefix": "[旁白] "},
            {**DEFAULT_OPTIONS, "label_map": {"dialogue": "[{unknown}] {content}"}},
            {**DEFAULT_OPTIONS, "label_map": {"dialogue": 123}},
            {**DEFAULT_OPTIONS, "inline_map": "special"},
            {**DEFAULT_OPTIONS, "inline_map": {"special": 123}},
            {**DEFAULT_OPTIONS, "inline_map": {"special": "【{bad}】"}},
            {**DEFAULT_OPTIONS, "inline_map": {"special": "【{content}】", "dialogue": "【{content}】"}},
            {**DEFAULT_OPTIONS, "line_ending": "mac"},
            {**DEFAULT_OPTIONS, "trailing_newline": "yes"},
            {**DEFAULT_OPTIONS, "unknown_speaker": "  "},
            {**DEFAULT_OPTIONS, "mode": "unknown"},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    run_formatter(source, records, options=options)


class YovoiceStoryModeTests(unittest.TestCase):
    """故事模式输出：按 YoVoice 的剧本解析规则验证能被识别为多角色文本。"""

    @staticmethod
    def _speakers(
        records: list[dict[str, object]], names: list[str | None]
    ) -> list[dict[str, object]]:
        speakers = []
        for record, name in zip(records, names, strict=True):
            if name is not None:
                speakers.append(
                    {
                        "start": record["start"],
                        "end": record["end"],
                        "speaker": name,
                        "matched_rule": "synthetic",
                    }
                )
        return speakers

    def _assert_yovoice_script(
        self, output: str, *, expected_names: set[str] | None = None
    ) -> set[str]:
        """按 YoVoice manuscript.ts 的剧本行规则检查输出。"""
        script_line = re.compile(r"^([\w·・_\- ]{1,16}?)\s*[：:]\s*(\S[\s\S]*)$")
        verb_end = re.compile(r"(说道|问道|答道|笑道|喊道|叫道|叹道|骂道|吼道|嚷道|哭道|应道|回答|说|道|问|答|喊|叫|嚷|叹|骂|吼)$")
        narrator = re.compile(r"^(旁白|叙述|画外音|narrator|narration)$", re.IGNORECASE)
        labels = {
            "注", "注意", "提示", "备注", "说明", "时间", "地点", "场景", "人物", "背景",
            "note", "scene", "time", "place",
        }
        lines = 0
        names: set[str] = set()
        for raw_line in output.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            match = script_line.match(line)
            if not match:
                continue
            name = match.group(1).strip()
            self.assertTrue(name)
            self.assertFalse(verb_end.search(name), line)
            self.assertNotIn(name.lower(), labels)
            self.assertFalse(name.isdigit())
            lines += 1
            if not narrator.match(name):
                names.add(name)
        self.assertGreaterEqual(lines, 3)
        self.assertGreaterEqual(len(names), 2)
        if expected_names is not None:
            self.assertEqual(names, expected_names)
        return names

    def test_story_mode_outputs_script_lines_and_drops_redundant_speaker_label(
        self,
    ) -> None:
        source = (
            "前文叙述。\n"
            "许嘉怡：“你带伞了吗？”\n"
            "唐妩说：“没带。”\n"
        )
        records = build_records(
            source,
            ["dialogue", "dialogue"],
            pattern=r"“[^”]*”",
        )
        speakers = self._speakers(records, ["许嘉怡", "唐妩"])

        output, ctx = run_formatter(
            source, records, speakers=speakers, options=STORY_OPTIONS
        )

        self.assertEqual(
            output,
            "旁白：前文叙述。\n"
            "许嘉怡：你带伞了吗？\n"
            "旁白：唐妩说：\n"
            "唐妩：没带。\n",
        )
        self.assertEqual(
            ctx.report["yovoice_formatter"]["story_format"], "script"
        )
        self.assertEqual(ctx.report["yovoice_formatter"]["lines"], 4)
        self._assert_yovoice_script(output, expected_names={"许嘉怡", "唐妩"})

    def test_story_mode_inlines_special_quotes_inside_narration(self) -> None:
        source = (
            "所谓「重点」结束。\n"
            "甲说：“好。”\n"
            "乙说：“行。”\n"
        )
        records = build_records(
            source,
            ["special", "dialogue", "dialogue"],
            pattern=r"(?:「[^」]*」|“[^”]*”)",
        )
        speakers = self._speakers(
            [records[1], records[2]], ["甲", "乙"]
        )

        output, ctx = run_formatter(
            source, records, speakers=speakers, options=STORY_OPTIONS
        )

        self.assertEqual(
            output,
            "旁白：所谓【重点】结束。\n"
            "旁白：甲说：\n"
            "甲：好。\n"
            "旁白：乙说：\n"
            "乙：行。\n",
        )
        self.assertNotIn("「", output)
        self.assertNotIn("」", output)
        report = ctx.report["yovoice_formatter"]
        self.assertEqual(report["inlined_by_label"], {"special": 1})
        self.assertEqual(report["story_format"], "script")
        self._assert_yovoice_script(output, expected_names={"甲", "乙"})

    def test_story_mode_single_speaker_uses_narrator_label_so_yovoice_detects_script(
        self,
    ) -> None:
        source = "前文叙述。\n「你好」\n「再见」\n"
        records = build_records(source, ["dialogue", "dialogue"])
        speakers = self._speakers(records, ["甲", "甲"])

        output, ctx = run_formatter(
            source, records, speakers=speakers, options=STORY_OPTIONS
        )

        self.assertEqual(
            output,
            "叙述者：前文叙述。\n"
            "甲：你好\n"
            "甲：再见\n",
        )
        self.assertEqual(
            ctx.report["yovoice_formatter"]["story_format"], "script"
        )
        self._assert_yovoice_script(output, expected_names={"甲", "叙述者"})

    def test_story_mode_unknown_speaker_uses_narration_label_when_needed(
        self,
    ) -> None:
        source = "前文。「甲」「乙」\n后文。\n"
        records = build_records(source, ["dialogue", "dialogue"])

        output, ctx = run_formatter(
            source, records, options=STORY_OPTIONS
        )

        self.assertEqual(
            output,
            "叙述者：前文。\n"
            "未知：甲\n"
            "未知：乙\n"
            "叙述者：后文。\n",
        )
        report = ctx.report["yovoice_formatter"]
        self.assertEqual(report["dialogue_without_speaker"], 2)
        self.assertEqual(report["story_format"], "script")
        self._assert_yovoice_script(
            output, expected_names={"未知", "叙述者"}
        )

    def test_story_mode_sanitizes_speaker_names_for_yovoice_script_lines(
        self,
    ) -> None:
        source = "「一」「二」「三」"
        records = build_records(
            source, ["dialogue", "dialogue", "dialogue"]
        )
        speakers = self._speakers(
            records, ["[未知]", "张：三", "小王子认真地说"]
        )

        output, ctx = run_formatter(
            source, records, speakers=speakers, options=STORY_OPTIONS
        )

        self.assertEqual(
            output,
            "未知：一\n"
            "张三：二\n"
            "小王子认真地说·：三\n",
        )
        self.assertEqual(
            ctx.report["yovoice_formatter"]["story_format"], "script"
        )
        self._assert_yovoice_script(
            output,
            expected_names={"未知", "张三", "小王子认真地说·"},
        )

    def test_story_mode_keeps_chapter_heading_unprefixed(self) -> None:
        source = (
            "第6章 值班表的秘密\n"
            "“甲台词”\n"
            "“乙台词”\n"
            "“甲又说完了”\n"
        )
        records = build_records(
            source, ["dialogue", "dialogue", "dialogue"], pattern=r"“[^”]*”"
        )
        speakers = self._speakers(records, ["甲", "乙", "甲"])

        output, _ctx = run_formatter(
            source, records, speakers=speakers, options=STORY_OPTIONS
        )

        self.assertEqual(
            output,
            "第6章 值班表的秘密\n"
            "甲：甲台词\n"
            "乙：乙台词\n"
            "甲：甲又说完了\n",
        )
        self._assert_yovoice_script(output, expected_names={"甲", "乙"})

    def test_story_mode_falls_back_to_quotes_when_script_requirements_are_not_met(
        self,
    ) -> None:
        # 只有一个说话人且没有旁白：YoVoice 剧本判定会失败，退回引号格式。
        source = "「一」\n「二」\n「三」"
        records = build_records(
            source, ["dialogue", "dialogue", "dialogue"]
        )
        speakers = self._speakers(records, ["甲", "甲", "甲"])

        output, ctx = run_formatter(
            source, records, speakers=speakers, options=STORY_OPTIONS
        )

        self.assertEqual(output, "“一”\n“二”\n“三”\n")
        self.assertEqual(
            ctx.report["yovoice_formatter"]["story_format"], "novel"
        )

        # 行数不足 3 行时也用引号格式，避免输出 YoVoice 不认的剧本行。
        short_source = "前文。「你好」"
        short_records = build_records(short_source, ["dialogue"])
        short_speakers = self._speakers(short_records, ["甲"])
        short_output, short_ctx = run_formatter(
            short_source,
            short_records,
            speakers=short_speakers,
            options=STORY_OPTIONS,
        )
        self.assertEqual(short_output, "前文。“你好”\n")
        self.assertEqual(
            short_ctx.report["yovoice_formatter"]["story_format"], "novel"
        )


class YovoicePipelineIntegrationTests(unittest.TestCase):
    def test_project_pipeline_uses_attributed_speaker_and_yovoice_lines(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        source = (
            "许嘉怡低声道：「快走。」\n"
            "所谓「绝对防御」很长。\n"
            "屏幕显示“嗯”。\n"
        )

        output = pipeline.run(source)

        self.assertEqual(
            output,
            "叙述者：许嘉怡低声道：\n"
            "许嘉怡：快走。\n"
            "叙述者：所谓【绝对防御】很长。\n"
            "叙述者：屏幕显示【嗯】。\n",
        )
        self.assertEqual(
            pipeline.context.speakers,
            [
                {
                    "start": 7,
                    "end": 12,
                    "speaker": "许嘉怡",
                    "matched_rule": "explicit_name",
                }
            ],
        )
        self.assertEqual(
            pipeline.context.report["yovoice_formatter"],
            {
                "total": 3,
                "rendered_by_label": {"dialogue": 1, "special": 2},
                "inlined_by_label": {"special": 2},
                "unmapped_total": 0,
                "unmapped_by_label": {},
                "dialogue_without_speaker": 0,
                "lines": 4,
                "warnings": [],
                "story_format": "script",
            },
        )

    def test_dialogue_pronoun_and_title_tokens_render_their_brackets(self) -> None:
        source = "「甲台词」「乙台词」"
        records = build_records(source, ["dialogue", "dialogue"])
        speakers = [
            {
                "start": records[0]["start"],
                "end": records[0]["end"],
                "speaker": "我",
                "matched_rule": "pronoun",
            },
            {
                "start": records[1]["start"],
                "end": records[1]["end"],
                "speaker": "爸爸",
                "matched_rule": "pronoun",
            },
        ]

        output, ctx = run_formatter(source, records, speakers=speakers)

        self.assertEqual(output, "[我] 甲台词\n[爸爸] 乙台词\n")
        self.assertEqual(
            ctx.report["yovoice_formatter"]["dialogue_without_speaker"], 0
        )


if __name__ == "__main__":
    unittest.main()

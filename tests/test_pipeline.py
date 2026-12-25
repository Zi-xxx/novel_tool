from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import yaml

from core.pipeline import Pipeline, PipelineConfigError
from core.rule_base import Context, Rule

ROOT = Path(__file__).resolve().parents[1]


class AddPrefixRule(Rule):
    name = "add_prefix"

    def apply(self, text: str, ctx: Context) -> str:
        ctx.report.setdefault(self.name, []).append("ran")
        return str(self.options(ctx).get("tag", "A")) + text


class AddSuffixRule(Rule):
    name = "add_suffix"

    def apply(self, text: str, ctx: Context) -> str:
        ctx.report.setdefault(self.name, []).append("ran")
        return text + str(self.options(ctx).get("tag", "B"))


class WrapRule(Rule):
    name = "wrap"

    def apply(self, text: str, ctx: Context) -> str:
        ctx.report.setdefault(self.name, []).append("ran")
        options = self.options(ctx)
        return f"{options.get('open', '[')}{text}{options.get('close', ']')}"


class ReportOnlyRule(Rule):
    """只读取 ctx 并写报告，不修改文本。"""

    name = "audit"

    def apply(self, text: str, ctx: Context) -> str:
        ctx.report["audit"] = {
            "previous_rules": sorted(key for key in ctx.report if key != "audit"),
            "wordlist_keys": sorted(ctx.wordlists),
        }
        return text


class JsonOutputRule(Rule):
    """测试用输出格式：替换 pipeline 的最后一项即可改变输出。"""

    name = "json_output"

    def apply(self, text: str, ctx: Context) -> str:
        return json.dumps({"text": text}, ensure_ascii=False)


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.tmp = Path(temp_dir.name)

    def write_config(self, data: dict, name: str = "rules.yaml") -> Path:
        path = self.tmp / name
        path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        return path

    def test_rules_run_in_yaml_order_with_shared_context(self) -> None:
        data = {
            "config": {
                "add_prefix": {"tag": "甲"},
                "add_suffix": {"tag": "乙"},
            },
            "pipeline": [
                "tests.test_pipeline:AddPrefixRule",
                "tests.test_pipeline:AddSuffixRule",
            ],
        }
        pipeline = Pipeline.from_config(self.write_config(data))

        result = pipeline.run("正文")

        self.assertEqual(result, "甲正文乙")
        self.assertEqual([rule.name for rule in pipeline.rules], ["add_prefix", "add_suffix"])
        self.assertEqual(pipeline.context.config, data["config"])
        # 后执行的规则能读到先执行规则写入的同一份结构化报告
        self.assertEqual(
            pipeline.context.report,
            {"add_prefix": ["ran"], "add_suffix": ["ran"]},
        )
        self.assertEqual(
            list(pipeline.context.report), ["add_prefix", "add_suffix"]
        )

    def test_reordering_yaml_reverses_execution_order(self) -> None:
        base = {
            "config": {
                "wrap": {"open": "[", "close": "]"},
                "add_suffix": {"tag": "!"},
            },
        }
        suffix_then_wrap = self.write_config(
            {**base, "pipeline": [
                "tests.test_pipeline:AddSuffixRule",
                "tests.test_pipeline:WrapRule",
            ]},
            "suffix_then_wrap.yaml",
        )
        wrap_then_suffix = self.write_config(
            {**base, "pipeline": [
                "tests.test_pipeline:WrapRule",
                "tests.test_pipeline:AddSuffixRule",
            ]},
            "wrap_then_suffix.yaml",
        )

        self.assertEqual(
            Pipeline.from_config(suffix_then_wrap).run("正文"), "[正文!]"
        )
        self.assertEqual(
            Pipeline.from_config(wrap_then_suffix).run("正文"), "[正文]!"
        )

    def test_report_only_rule_keeps_text_and_reads_previous_report(self) -> None:
        data = {
            "config": {"add_prefix": {"tag": "A"}, "add_suffix": {"tag": "B"}},
            "wordlists": {"names": ["唐妩", "许嘉怡"]},
            "pipeline": [
                "tests.test_pipeline:AddPrefixRule",
                "tests.test_pipeline:ReportOnlyRule",
                "tests.test_pipeline:AddSuffixRule",
            ],
        }
        pipeline = Pipeline.from_config(self.write_config(data))

        result = pipeline.run("正文")

        self.assertEqual(result, "A正文B")
        self.assertEqual(
            pipeline.context.report["audit"],
            {"previous_rules": ["add_prefix"], "wordlist_keys": ["names"]},
        )
        self.assertNotIn("audit", pipeline.context.report["add_suffix"])

    def test_run_file_detects_gbk_and_custom_last_rule_controls_output_format(self) -> None:
        config = self.write_config(
            {
                "output_encoding": "utf-8",
                "config": {"add_suffix": {"tag": "!"}},
                "pipeline": [
                    "tests.test_pipeline:AddSuffixRule",
                    "tests.test_pipeline:JsonOutputRule",
                ],
            }
        )
        input_path = self.tmp / "input.txt"
        input_path.write_bytes("你好，世界".encode("gb18030"))
        output_path = self.tmp / "nested" / "output.json"
        pipeline = Pipeline.from_config(config)

        returned = pipeline.run_file(input_path, output_path)

        expected = json.dumps({"text": "你好，世界!"}, ensure_ascii=False)
        self.assertEqual(returned, expected)
        self.assertEqual(output_path.read_bytes().decode("utf-8"), expected)
        self.assertEqual(
            json.loads(output_path.read_text(encoding="utf-8")),
            {"text": "你好，世界!"},
        )

    def test_wordlists_support_inline_lists_and_relative_files(self) -> None:
        (self.tmp / "extra_words.txt").write_text(
            "  丙  \n\n丁\n", encoding="utf-8"
        )
        path = self.write_config(
            {
                "wordlists": {"names": ["甲", "乙"], "extra": "extra_words.txt"},
                "pipeline": ["tests.test_pipeline:ReportOnlyRule"],
            }
        )
        pipeline = Pipeline.from_config(path)

        pipeline.run("正文")

        self.assertEqual(
            pipeline.context.wordlists,
            {"names": ["甲", "乙"], "extra": ["丙", "丁"]},
        )

    def test_real_project_config_runs_end_to_end(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        input_path = self.tmp / "in.txt"
        output_path = self.tmp / "out.txt"
        input_path.write_bytes('他说："你好，“世界”。"\r\n'.encode("utf-8"))

        output = pipeline.run_file(input_path, output_path)

        self.assertEqual(output, "[旁白] 他说：\n[他] 你好，「世界」。\n")
        self.assertEqual(
            output_path.read_bytes(),
            "[旁白] 他说：\n[他] 你好，「世界」。\n".encode("utf-8"),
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
        self.assertEqual(pipeline.context.report["quote_normalize"]["converted"], 4)
        self.assertEqual(
            pipeline.context.report["ellipsis_normalize"]["replaced_runs"], 0
        )

    def test_real_project_config_handles_gbk_input(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        input_path = self.tmp / "gbk.txt"
        output_path = self.tmp / "out.txt"
        input_path.write_bytes("「保留」和“转换”".encode("gb18030"))

        pipeline.run_file(input_path, output_path)

        self.assertEqual(
            output_path.read_text(encoding="utf-8"),
            "[旁白] 【保留】和【转换】\n",
        )

    def test_real_config_treats_nahanzhe_quote_as_speech(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")

        pipeline.run("唐妩内心在呐喊着“再叫几声姐姐听听”。\n")

        records = pipeline.context.classifications
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["label"], "dialogue")
        self.assertTrue(str(records[0]["matched_rule"]).startswith("speech_verb"))

    def test_invalid_rule_registration_raises_config_error(self) -> None:
        cases = {
            "not a rule subclass": "tests.test_pipeline:unittest",
            "abstract rule": "tests.test_pipeline:Rule",
            "missing module": "no_such_module_xyz:SomeRule",
        }
        for label, entry in cases.items():
            with self.subTest(label=label):
                path = self.write_config({"pipeline": [entry]})
                with self.assertRaises(PipelineConfigError):
                    Pipeline.from_config(path)

    def test_missing_or_empty_pipeline_is_rejected(self) -> None:
        for data in ({}, {"pipeline": []}, {"pipeline": "not-a-list"}):
            with self.subTest(data=data):
                path = self.write_config(data)
                with self.assertRaises(PipelineConfigError):
                    Pipeline.from_config(path)

    def test_malformed_wordlists_are_rejected(self) -> None:
        path = self.write_config(
            {
                "wordlists": [],
                "pipeline": ["tests.test_pipeline:ReportOnlyRule"],
            }
        )
        with self.assertRaisesRegex(PipelineConfigError, "词表"):
            Pipeline.from_config(path)

    def test_invalid_output_encoding_is_rejected_at_load_time(self) -> None:
        path = self.write_config(
            {
                "output_encoding": "no-such-encoding",
                "pipeline": ["tests.test_pipeline:ReportOnlyRule"],
            }
        )
        with self.assertRaisesRegex(PipelineConfigError, "输出编码"):
            Pipeline.from_config(path)

    def test_same_pipeline_instance_can_run_multiple_times(self) -> None:
        data = {
            "config": {"add_prefix": {"tag": "A"}, "add_suffix": {"tag": "B"}},
            "pipeline": [
                "tests.test_pipeline:AddPrefixRule",
                "tests.test_pipeline:AddSuffixRule",
            ],
        }
        pipeline = Pipeline.from_config(self.write_config(data))

        first = pipeline.run("正文")
        first_report = dict(pipeline.context.report)
        second = pipeline.run("下一章")

        self.assertEqual(first, "A正文B")
        self.assertEqual(second, "A下一章B")
        self.assertEqual(first_report, {"add_prefix": ["ran"], "add_suffix": ["ran"]})
        # 第二次运行不累积上一次的 report 条目
        self.assertEqual(
            pipeline.context.report, {"add_prefix": ["ran"], "add_suffix": ["ran"]}
        )
        self.assertEqual(pipeline.context.config, data["config"])

    def test_length_changing_rule_between_classify_and_attribution_is_rejected(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        insert_at = [rule.name for rule in pipeline.rules].index(
            "speaker_attribution"
        )
        pipeline.rules.insert(insert_at, AddSuffixRule())

        with self.assertRaisesRegex(ValueError, "quote_classify.*speaker_attribution"):
            pipeline.run("许嘉怡低声道：「快走。」\n")

    def test_real_pipeline_reuses_classifications_and_speakers_across_runs(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        text = "许嘉怡低声道：「快走。」\n他没有回头，低声道：「别管我。」\n"
        wordlists_before = {
            key: list(value) for key, value in pipeline.context.wordlists.items()
        }

        first = pipeline.run(text)
        first_classifications = [dict(item) for item in pipeline.context.classifications]
        first_speakers = [dict(item) for item in pipeline.context.speakers]
        first_report = {
            key: value for key, value in pipeline.context.report.items()
        }
        # 此前复跑会因 ctx.classifications 残留上一次的偏移而抛 ValueError
        second = pipeline.run(text)

        self.assertEqual(second, first)
        self.assertEqual(pipeline.context.classifications, first_classifications)
        self.assertEqual(pipeline.context.speakers, first_speakers)
        self.assertEqual(pipeline.context.report, first_report)
        self.assertEqual(pipeline.context.wordlists, wordlists_before)
        self.assertTrue(pipeline.context.config)


if __name__ == "__main__":
    unittest.main()

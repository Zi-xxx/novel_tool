from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from core.pipeline import Pipeline
from core.rule_base import Context
from rules.ellipsis_normalize import EllipsisNormalizeRule

ROOT = Path(__file__).resolve().parents[1]


class EllipsisNormalizeRuleTests(unittest.TestCase):
    def apply(self, text: str, **options: object) -> tuple[str, Context]:
        config = {"ellipsis_normalize": options} if options else {}
        ctx = Context(config=config)
        result = EllipsisNormalizeRule().apply(text, ctx)
        return result, ctx

    def test_default_double_form_normalizes_dot_runs_and_ellipsis(self) -> None:
        source = "等等......真的吗.....还是…这样.........结束"
        expected = "等等……真的吗……还是……这样……结束"

        result, ctx = self.apply(source)

        self.assertEqual(result, expected)
        report = ctx.report["ellipsis_normalize"]
        self.assertEqual(report["form"], "double")
        self.assertEqual(report["target"], "……")
        self.assertEqual(report["min_dots"], 3)
        self.assertEqual(report["scanned_runs"], 4)
        self.assertEqual(report["replaced_runs"], 4)
        self.assertEqual(
            report["by_source"],
            {".....": 1, "......": 1, ".........": 1, "…": 1},
        )

    def test_decimals_single_dots_and_short_dot_runs_are_untouched(self) -> None:
        source = "圆周率约 3.14，范围 1..9，句末一个点. 和两个点.. 都保持原样。"

        result, ctx = self.apply(source)

        self.assertEqual(result, source)
        report = ctx.report["ellipsis_normalize"]
        self.assertEqual(report["scanned_runs"], 0)
        self.assertEqual(report["replaced_runs"], 0)
        self.assertEqual(report["by_source"], {})

    def test_single_form_and_custom_min_dots(self) -> None:
        result, ctx = self.apply("等等..好....", form="single", min_dots=2)

        self.assertEqual(result, "等等…好…")
        report = ctx.report["ellipsis_normalize"]
        self.assertEqual(report["form"], "single")
        self.assertEqual(report["target"], "…")
        self.assertEqual(report["scanned_runs"], 2)
        self.assertEqual(report["replaced_runs"], 2)
        self.assertEqual(report["by_source"], {"..": 1, "....": 1})

    def test_already_canonical_ellipsis_is_counted_but_not_replaced(self) -> None:
        result, ctx = self.apply("已经规范……")

        self.assertEqual(result, "已经规范……")
        report = ctx.report["ellipsis_normalize"]
        self.assertEqual(report["scanned_runs"], 1)
        self.assertEqual(report["replaced_runs"], 0)
        self.assertEqual(report["by_source"], {})

    def test_invalid_options_raise_value_error(self) -> None:
        cases = (
            {"form": "dots"},
            {"min_dots": 1},
            {"min_dots": True},
            {"min_dots": "3"},
        )
        for options in cases:
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    self.apply("正文...", **options)


class EllipsisPipelineIntegrationTests(unittest.TestCase):
    def test_project_config_registers_new_rule_with_quote_and_output_rules(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")

        output = pipeline.run('他沉默了片刻......然后说："……好吧。"\n')

        # 只有一个说话人且整段不足 3 行，按 YoVoice 的剧本判定条件退回保留引号格式
        self.assertEqual(output, "他沉默了片刻……然后说：“……好吧。”\n")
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
        self.assertEqual(
            pipeline.context.report["ellipsis_normalize"],
            {
                "form": "double",
                "target": "……",
                "min_dots": 3,
                "scanned_runs": 2,
                "replaced_runs": 1,
                "by_source": {"......": 1},
            },
        )
        self.assertEqual(pipeline.context.report["quote_normalize"]["converted"], 2)

    def test_yaml_options_configure_new_rule(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "rules.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {
                        "config": {
                            "ellipsis_normalize": {
                                "form": "single",
                                "min_dots": 2,
                            },
                            "output_text": {"trailing_newline": False},
                        },
                        "pipeline": [
                            "rules.ellipsis_normalize:EllipsisNormalizeRule",
                            "rules.output_text:TextOutputRule",
                        ],
                    },
                    allow_unicode=True,
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            pipeline = Pipeline.from_config(config_path)

            result = pipeline.run("等等....")

        self.assertEqual(result, "等等…")
        self.assertEqual(
            pipeline.context.report["ellipsis_normalize"]["form"], "single"
        )
        self.assertEqual(
            pipeline.context.report["ellipsis_normalize"]["min_dots"], 2
        )


if __name__ == "__main__":
    unittest.main()

"""软换行合并规则与纯逻辑单测。"""

from __future__ import annotations

import unittest
from pathlib import Path

from core.pipeline import Pipeline
from core.rule_base import Context
from core.soft_wrap import is_fixed_width_wrap, join_soft_wraps, wrap_metrics
from rules.soft_wrap_join import SoftWrapJoinRule

ROOT = Path(__file__).resolve().parent.parent


def _wrapped_sample(width: int = 35, lines_per_para: int = 4) -> str:
    """生成每段按固定宽度折行的中文叙述样本（无引号）。"""
    unit = "这一段文字用来模拟固定行宽折行的小说正文内容，句子本身很长但是被回车截断，"
    raw = unit * 8
    para = "\n".join(raw[i * width : (i + 1) * width] for i in range(lines_per_para))
    return f"　　{para}\n\n{para}\n"


class SoftWrapHelpersTests(unittest.TestCase):
    def test_wrap_metrics_and_detection(self) -> None:
        text = _wrapped_sample()
        total, modal, dense, density = wrap_metrics(text)
        self.assertEqual(total, 8)
        self.assertEqual(modal, 35)
        self.assertEqual(dense, 8)
        self.assertEqual(density, 1.0)
        self.assertTrue(is_fixed_width_wrap(text))

    def test_detection_ignores_normal_line_by_line_text(self) -> None:
        text = "「你好。」\n他点点头。\n「走吧。」\n两人一起离开。\n"
        self.assertFalse(is_fixed_width_wrap(text))
        self.assertFalse(is_fixed_width_wrap(""))

    def test_join_soft_wraps_merges_paragraph_and_keeps_blank_lines(self) -> None:
        text = "　　第一段前半句，\r\n第一段后半句。\r\n\r\n　　第二段内容。\r\n"
        merged, removed = join_soft_wraps(text)
        self.assertEqual(merged, "第一段前半句，第一段后半句。\n\n第二段内容。\n")
        self.assertEqual(removed, 1)

    def test_join_soft_wraps_does_not_merge_across_blank_line(self) -> None:
        text = "第一行内容。\n\n第二行内容。\n"
        merged, removed = join_soft_wraps(text)
        self.assertEqual(merged, text)
        self.assertEqual(removed, 0)


class SoftWrapJoinRuleTests(unittest.TestCase):
    def test_rule_merges_wrapped_paragraphs_and_reports(self) -> None:
        text = _wrapped_sample()
        ctx = Context()
        result = SoftWrapJoinRule().apply(text, ctx)
        self.assertNotIn("\n", result.split("\n\n")[0])
        self.assertEqual(len(result.strip().split("\n\n")), 2)
        self.assertEqual(
            ctx.report["soft_wrap_join"],
            {
                "detected": True,
                "mode": "paragraph",
                "modal_length": 35,
                "density": 1.0,
                "source_lines": 8,
                "merged_lines": 2,
                "removed_breaks": 6,
            },
        )

    def test_rule_leaves_normal_text_untouched(self) -> None:
        text = "　　他说：「你好。」\n她点点头。\n"
        ctx = Context()
        result = SoftWrapJoinRule().apply(text, ctx)
        self.assertEqual(result, text)
        self.assertEqual(ctx.report["soft_wrap_join"]["detected"], False)
        self.assertEqual(ctx.report["soft_wrap_join"]["removed_breaks"], 0)

    def test_rule_option_validation(self) -> None:
        for options in (
            {"join_mode": "sentence"},
            {"min_line_length": 1},
            {"min_line_length": True},
            {"tolerance": -1},
            {"min_density": 0},
            {"min_density": 1.5},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                SoftWrapJoinRule().apply("普通文本", Context(config={"soft_wrap_join": options}))

    def test_pipeline_does_not_insert_narration_inside_sentence(self) -> None:
        text = _wrapped_sample()
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        output = pipeline.run(text)
        self.assertTrue(pipeline.context.report["soft_wrap_join"]["detected"])
        lines = output.splitlines()
        self.assertEqual(len(lines), 3)  # 两段旁白 + 中间一个空行
        self.assertTrue(lines[0].startswith("[旁白] "))
        self.assertEqual(sum(1 for line in lines if line.startswith("[旁白] ")), 2)
        self.assertNotIn("\n[旁白] ", lines[0])

    def test_real_project_config_keeps_normal_sample_unchanged(self) -> None:
        # 显式指定逐行排版的合成样例：syn_01 是 UTF-8/LF、无软换行，报告计数稳定。
        sample = ROOT / "test_samples" / "syn_01_standard_corner.txt"
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        output = pipeline.run(sample.read_text(encoding="utf-8-sig"))
        self.assertFalse(pipeline.context.report["soft_wrap_join"]["detected"])
        self.assertEqual(len(output.splitlines()), 73)


if __name__ == "__main__":
    unittest.main()

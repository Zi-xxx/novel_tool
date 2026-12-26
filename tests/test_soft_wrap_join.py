"""固定行宽软换行合并小工具与纯逻辑单测。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.pipeline import Pipeline
from special_formats.tools.soft_wrap_join import (
    SoftWrapJoinTool,
    is_fixed_width_wrap,
    join_soft_wraps,
    wrap_metrics,
)
from ui.services.special_format_service import (
    convert_special_format_file,
    preview_special_format_file,
)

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


class SoftWrapJoinToolTests(unittest.TestCase):
    def test_preview_reports_wrapped_paragraphs_and_samples(self) -> None:
        preview = SoftWrapJoinTool().preview(_wrapped_sample(), sample_limit=1)

        self.assertEqual(preview.tool_id, "soft-wrap-join")
        self.assertEqual(preview.matched_count, 2)
        self.assertEqual(preview.skipped_count, 0)
        self.assertEqual(len(preview.samples), 1)
        self.assertEqual(preview.samples[0].line_number, 1)
        self.assertIn(" ↵ ", preview.samples[0].before)
        self.assertNotIn("\n", preview.samples[0].before)
        self.assertNotIn(" ↵ ", preview.samples[0].after)
        self.assertIn("检测到固定行宽 35 字", preview.summary)
        self.assertIn("可合并 2 段", preview.summary)
        self.assertIn("删除 6 处软换行", preview.summary)

    def test_convert_merges_paragraphs_and_is_idempotent(self) -> None:
        tool = SoftWrapJoinTool()
        text = _wrapped_sample()
        result = tool.convert(text)

        paragraphs = result.text.strip().split("\n\n")
        self.assertEqual(len(paragraphs), 2)
        self.assertNotIn("\n", paragraphs[0])
        self.assertNotIn("\n", paragraphs[1])
        self.assertEqual(paragraphs[0], paragraphs[1])
        self.assertEqual(result.converted_count, 2)
        self.assertEqual(result.skipped_count, 0)
        self.assertTrue(result.changed)
        self.assertIn("已合并 2 段，删除 6 处软换行", result.summary)

        twice = tool.convert(result.text)
        self.assertEqual(twice.text, result.text)
        self.assertEqual(twice.converted_count, 0)
        self.assertFalse(twice.changed)

    def test_normal_text_is_untouched_and_preview_has_no_hits(self) -> None:
        tool = SoftWrapJoinTool()
        text = "　　他说：「你好。」\n她点点头。\n"
        preview = tool.preview(text)
        result = tool.convert(text)

        self.assertEqual(preview.matched_count, 0)
        self.assertEqual(preview.samples, ())
        self.assertIn("未检测到固定行宽排版", preview.summary)
        self.assertEqual(result.text, text)
        self.assertEqual(result.converted_count, 0)
        self.assertFalse(result.changed)
        self.assertIn("文本未改动", result.summary)

    def test_detected_but_no_internal_wrap_is_not_a_hit(self) -> None:
        # 8 个固定宽度单行段落之间都有空行：检测到固定行宽，但没有段内折行可合并。
        line = "这一段是固定行宽的单行段落内容，字符数足够触发固定行宽判断。"
        self.assertGreaterEqual(len(line), 25)
        text = "\n\n".join([line] * 8) + "\n"
        tool = SoftWrapJoinTool()
        preview = tool.preview(text)
        result = tool.convert(text)

        self.assertEqual(preview.matched_count, 0)
        self.assertIn("没有可合并的段内折行", preview.summary)
        self.assertEqual(result.text, text)
        self.assertFalse(result.changed)

    def test_preprocessed_text_runs_through_main_pipeline(self) -> None:
        text = SoftWrapJoinTool().convert(_wrapped_sample()).text
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        output = pipeline.run(text)

        lines = output.splitlines()
        self.assertEqual(len(lines), 2)  # 两段旁白，各自完整一行
        self.assertEqual(lines[0], lines[1])
        self.assertTrue(lines[0].startswith("这一段文字用来模拟"))
        self.assertNotIn("[旁白]", output)
        self.assertNotIn("soft_wrap_join", pipeline.context.report)

    def test_service_preview_and_convert_file_keeps_source_and_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "wrapped.txt"
            target = root / "out.txt"
            text = _wrapped_sample().replace("\n", "\r\n")
            source.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))

            preview = preview_special_format_file(source, "soft-wrap-join")
            self.assertEqual(preview.input_encoding, "utf-8-sig")
            self.assertEqual(preview.preview.matched_count, 2)
            self.assertIn("可合并 2 段", preview.preview.summary)

            result = convert_special_format_file(source, target, "soft-wrap-join")
            self.assertEqual(result.conversion.converted_count, 2)
            self.assertTrue(result.conversion.changed)
            self.assertEqual(
                target.read_bytes(),
                b"\xef\xbb\xbf"
                + result.conversion.text.encode("utf-8"),
            )
            self.assertEqual(source.read_bytes(), b"\xef\xbb\xbf" + text.encode("utf-8"))

    def test_main_pipeline_no_longer_contains_soft_wrap_rule(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        self.assertNotIn("soft_wrap_join", [rule.name for rule in pipeline.rules])

        sample = ROOT / "test_samples" / "syn_01_standard_corner.txt"
        output = pipeline.run(sample.read_text(encoding="utf-8-sig"))
        self.assertEqual(len(output.splitlines()), 61)
        self.assertNotIn("soft_wrap_join", pipeline.context.report)


if __name__ == "__main__":
    unittest.main()

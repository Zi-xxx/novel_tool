"""特殊格式工具箱与内置小工具的单元测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from special_formats import get_tool, list_tools
from special_formats.tools.colon_dialogue import ColonDialogueTool
from special_formats.tools.soft_wrap_join import SoftWrapJoinTool
from ui.services.special_format_service import (
    convert_special_format_file,
    preview_special_format_file,
)


class SpecialFormatRegistryTests(unittest.TestCase):
    def test_registry_exposes_builtin_tools(self) -> None:
        tools = list_tools()
        self.assertTrue(tools)
        ids = [tool.tool_id for tool in tools]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("colon-dialogue", ids)
        self.assertIn("soft-wrap-join", ids)

        tool = get_tool("colon-dialogue")
        self.assertIsInstance(tool, ColonDialogueTool)
        self.assertEqual(tool.title, "行首冒号台词转引号")

        soft_wrap = get_tool("soft-wrap-join")
        self.assertIsInstance(soft_wrap, SoftWrapJoinTool)
        self.assertEqual(soft_wrap.title, "固定行宽软换行合并")

    def test_unknown_tool_rejected(self) -> None:
        with self.assertRaises(ValueError):
            get_tool("missing-tool")


class ColonDialogueToolTests(unittest.TestCase):
    def test_preview_only_counts_convertible_lines(self) -> None:
        text = ": 第一句\n：第二句\nName: 元数据\n普通: 不是行首冒号\n"
        preview = ColonDialogueTool().preview(text, sample_limit=1)

        self.assertEqual(preview.total_lines, 4)
        self.assertEqual(preview.matched_count, 2)
        self.assertEqual(preview.skipped_count, 0)
        self.assertEqual(len(preview.samples), 1)
        self.assertEqual(preview.samples[0].line_number, 1)
        self.assertEqual(preview.samples[0].after, "「第一句」")
        self.assertIn("可转换 2 行", preview.summary)

    def test_convert_preserves_indent_newlines_and_skips_quoted_content(self) -> None:
        text = (
            "Name: test\n"
            "　　她走近。\r\n"
            ": 你好\r\n"
            "： 第二句……\r\n"
            "普通: 不是行首冒号\n"
            ":: 连续冒号\n"
            ": 已有「引号」跳过\n"
            ":   \n"
        )
        result = ColonDialogueTool().convert(text)

        expected = (
            "Name: test\n"
            "　　她走近。\r\n"
            "「你好」\r\n"
            "「第二句……」\r\n"
            "普通: 不是行首冒号\n"
            ":: 连续冒号\n"
            ": 已有「引号」跳过\n"
            ":   \n"
        )
        self.assertEqual(result.text, expected)
        self.assertEqual(result.converted_count, 2)
        self.assertEqual(result.skipped_count, 2)
        self.assertTrue(result.changed)
        self.assertEqual(
            [item.reason for item in result.skipped_samples],
            ["连续冒号，疑似非台词行", "内容含引号，已跳过以避免嵌套引号"],
        )

    def test_convert_preserves_leading_indent_and_no_trailing_newline(self) -> None:
        result = ColonDialogueTool().convert("\u3000: 台词")

        self.assertEqual(result.text, "\u3000「台词」")
        self.assertEqual(result.converted_count, 1)
        self.assertFalse(result.text.endswith("\n"))

    def test_convert_is_idempotent(self) -> None:
        tool = ColonDialogueTool()
        once = tool.convert("她问：\n: 谁？\n")
        twice = tool.convert(once.text)

        self.assertEqual(once.text, "她问：\n「谁？」\n")
        self.assertEqual(twice.text, once.text)
        self.assertEqual(twice.converted_count, 0)
        self.assertFalse(twice.changed)


class SpecialFormatServiceTests(unittest.TestCase):
    def test_preview_and_convert_file_preserve_encoding_and_newlines(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "raw.txt"
            target = root / "out.txt"
            source.write_bytes(b"\xef\xbb\xbf: \xe4\xbd\xa0\xe5\xa5\xbd\r\n\xe6\x99\xae\xe9\x80\x9a\r\n")

            preview = preview_special_format_file(source, "colon-dialogue")
            self.assertEqual(preview.input_encoding, "utf-8-sig")
            self.assertEqual(preview.preview.matched_count, 1)

            result = convert_special_format_file(source, target, "colon-dialogue")
            self.assertEqual(result.conversion.converted_count, 1)
            self.assertEqual(
                target.read_bytes(),
                b"\xef\xbb\xbf\xe3\x80\x8c\xe4\xbd\xa0\xe5\xa5\xbd\xe3\x80\x8d\r\n\xe6\x99\xae\xe9\x80\x9a\r\n",
            )
            # 原文件保持不变
            self.assertEqual(
                source.read_bytes(),
                b"\xef\xbb\xbf: \xe4\xbd\xa0\xe5\xa5\xbd\r\n\xe6\x99\xae\xe9\x80\x9a\r\n",
            )

    def test_refuses_to_overwrite_input_file(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            source = Path(raw) / "raw.txt"
            source.write_text(": 你好\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                convert_special_format_file(source, source, "colon-dialogue")
            self.assertEqual(source.read_text(encoding="utf-8"), ": 你好\n")


if __name__ == "__main__":
    unittest.main()

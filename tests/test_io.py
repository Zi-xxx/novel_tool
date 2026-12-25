from __future__ import annotations

import codecs
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.io import TextDecodeError, atomic_write_bytes, decode_bytes, read_text, write_text


class EncodingTests(unittest.TestCase):
    def test_plain_utf8(self) -> None:
        text, encoding = decode_bytes("中文「引号」".encode("utf-8"))
        self.assertEqual(text, "中文「引号」")
        self.assertEqual(encoding, "utf-8")

    def test_utf8_with_bom_strips_bom(self) -> None:
        text, encoding = decode_bytes(codecs.BOM_UTF8 + "正文".encode("utf-8"))
        self.assertEqual(text, "正文")
        self.assertEqual(encoding, "utf-8-sig")

    def test_gb18030(self) -> None:
        text, encoding = decode_bytes("中文测试，引号「」".encode("gb18030"))
        self.assertEqual(text, "中文测试，引号「」")
        self.assertEqual(encoding, "gb18030")

    def test_utf16_and_utf32_with_bom(self) -> None:
        cases = (
            (codecs.BOM_UTF16_LE + "BOM 正文".encode("utf-16-le"), "utf-16-le"),
            (codecs.BOM_UTF16_BE + "BOM 正文".encode("utf-16-be"), "utf-16-be"),
            (codecs.BOM_UTF32_LE + "BOM 正文".encode("utf-32-le"), "utf-32-le"),
            (codecs.BOM_UTF32_BE + "BOM 正文".encode("utf-32-be"), "utf-32-be"),
        )
        for raw, expected_label in cases:
            with self.subTest(label=expected_label):
                text, detected = decode_bytes(raw)
                self.assertEqual(text, "BOM 正文")
                self.assertEqual(detected, expected_label)

    def test_undecodable_bytes_raise_clear_error(self) -> None:
        with self.assertRaises(TextDecodeError):
            decode_bytes(b"\xff\xff\xff")

    def test_read_and_write_keep_line_endings_and_create_parents(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "in.txt"
            source.write_bytes("第一行\r\n第二行".encode("gb18030"))
            text, encoding = read_text(source)
            self.assertEqual(text, "第一行\r\n第二行")
            self.assertEqual(encoding, "gb18030")

            target = root / "a" / "b" / "out.txt"
            write_text(target, text, encoding="utf-8")
            self.assertEqual(target.read_bytes(), "第一行\r\n第二行".encode("utf-8"))

    def test_unknown_write_encoding_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "输出编码"):
                write_text(Path(temp_dir) / "out.txt", "正文", encoding="no-such")

    def test_atomic_write_creates_parents_and_leaves_no_temp_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "nested" / "out.txt"

            atomic_write_bytes(target, b"new")

            self.assertEqual(target.read_bytes(), b"new")
            self.assertEqual(
                sorted(p.name for p in target.parent.iterdir()), ["out.txt"]
            )

    def test_failed_atomic_write_keeps_existing_file_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "out.txt"
            target.write_bytes(b"old")

            with mock.patch("core.io.os.replace", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    write_text(target, "新内容", encoding="utf-8")

            self.assertEqual(target.read_bytes(), b"old")
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["out.txt"])


if __name__ == "__main__":
    unittest.main()

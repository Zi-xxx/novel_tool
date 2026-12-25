from __future__ import annotations

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import main as cli_main
from core.name_candidates import render_candidate_report, scan_name_candidates
from ui.services.name_candidates_service import (
    append_to_characters,
    character_editor_entry,
    scan_candidates_from_file,
    wordlists_for_scan,
)
from ui.services.editors_store import EditorEntry

ROOT = Path(__file__).resolve().parents[1]


def _names(candidates: list[dict[str, object]]) -> list[str]:
    return [str(item["name"]) for item in candidates]


class ScanNameCandidatesTests(unittest.TestCase):
    def test_extracts_candidates_and_excludes_existing_and_pronouns(self) -> None:
        text = (
            "苔丝点点头：「走吧。」\n"
            "安卡希雅低声说：「我早就知道。」\n"
            "佳颖姐笑着走过来，对李梦说：「别急。」\n"
            "李梦回了句：「知道了。」\n"
        )
        candidates = scan_name_candidates(
            text,
            existing_names=["唐妩", "许嘉怡"],
            pronouns=["我", "你", "她"],
        )
        names = _names(candidates)
        self.assertIn("苔丝", names)
        self.assertIn("安卡希雅", names)
        self.assertIn("佳颖姐", names)
        self.assertIn("李梦", names)
        for excluded in ("唐妩", "许嘉怡", "我", "你", "她"):
            self.assertNotIn(excluded, names)
        for item in candidates:
            self.assertEqual(item["count"], text.count(item["name"]))
            self.assertTrue(item["sources"])
            self.assertTrue(item["examples"])

    def test_existing_name_prefix_and_suffix_fragments_are_filtered(self) -> None:
        text = "许嘉怡低声道：「走吧。」\n许嘉怡点点头，许嘉怡笑了。"
        candidates = scan_name_candidates(
            text,
            existing_names=["许嘉怡"],
        )
        self.assertNotIn("许嘉", _names(candidates))
        self.assertNotIn("嘉怡", _names(candidates))
        self.assertNotIn("许嘉怡有", _names(candidates))

    def test_existing_name_with_title_suffix_is_kept(self) -> None:
        text = "唐妩姐姐坏心眼。唐妩姐姐笑了。"
        candidates = scan_name_candidates(text, existing_names=["唐妩"])
        self.assertIn("唐妩姐姐", _names(candidates))

    def test_min_count_and_limit(self) -> None:
        text = "李梦说：「走。」\n李梦点头。\n杨冰说：「等一下。」"
        candidates = scan_name_candidates(
            text, min_count=2, limit=1
        )
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["name"], "李梦")
        self.assertEqual(candidates[0]["count"], 2)

    def test_render_report(self) -> None:
        self.assertEqual(render_candidate_report([]), "未发现候选人名。")
        text = "李梦说：「走。」\n李梦点点头。"
        candidates = scan_name_candidates(text, min_count=2)
        report = render_candidate_report(candidates)
        self.assertIn("候选人名（共 1 项", report)
        self.assertIn("李梦", report)
        self.assertIn("频次=2", report)
        self.assertIn("例:", report)


class NameCandidatesServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.config = ROOT / "config"
        self.input_path = self.tmp / "novel.txt"
        self.input_path.write_text(
            "苔丝点点头：「走吧。」\n李梦说：「一起去。」\n李梦笑了。\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def _editor(self, eol: str = "\n", bom: bool = False) -> EditorEntry:
        path = self.tmp / "characters.txt"
        raw = ("唐妩\n许嘉怡\n").replace("\n", eol).encode("utf-8")
        if bom:
            raw = b"\xef\xbb\xbf" + raw
        path.write_bytes(raw)
        return EditorEntry(
            id="characters",
            title="人物名表",
            path=path,
            path_label="characters.txt",
            type="line_list",
            write_path=path,
        )

    def test_wordlists_and_scan_candidates_from_project_config(self) -> None:
        words = wordlists_for_scan(self.config / "rules.yaml")
        self.assertIn("唐妩", words["characters"])
        self.assertIn("我", words["pronouns"])
        candidates = scan_candidates_from_file(
            self.input_path, config_path=self.config / "rules.yaml"
        )
        names = _names(candidates)
        self.assertIn("苔丝", names)
        self.assertIn("李梦", names)
        self.assertNotIn("唐妩", names)
        self.assertNotIn("许嘉怡", names)

    def test_append_to_characters_dedupes_and_preserves_format(self) -> None:
        entry = self._editor(eol="\r\n", bom=True)
        added = append_to_characters(["苔丝", "李梦", "唐妩", "  ", "苔丝"], entry=entry)
        self.assertEqual(added, ["苔丝", "李梦"])
        raw = entry.write_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(
            raw.decode("utf-8-sig"),
            "唐妩\r\n许嘉怡\r\n苔丝\r\n李梦\r\n",
        )
        self.assertEqual(append_to_characters(["苔丝"], entry=entry), [])

        # 加入后再次扫描不再出现已加入的词（显式传入更新后的词表）
        updated = entry.write_path.read_text(encoding="utf-8-sig").splitlines()
        filtered = scan_name_candidates(
            self.input_path.read_text(encoding="utf-8"),
            existing_names=updated,
        )
        self.assertNotIn("苔丝", _names(filtered))
        self.assertNotIn("李梦", _names(filtered))

    def test_character_editor_entry_is_declared(self) -> None:
        entry = character_editor_entry(self.config / "editors.yaml")
        self.assertEqual(entry.id, "characters")
        self.assertEqual(entry.path.name, "characters.txt")


class ScanNamesCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.input_path = self.tmp / "novel.txt"
        self.input_path.write_text(
            "苔丝点点头：「走吧。」\n李梦说：「一起去。」\n李梦笑了。\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def test_scan_names_prints_report_and_writes_nothing(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli_main.main(
                [
                    str(self.input_path),
                    "--scan-names",
                    "--min-count",
                    "2",
                    "-c",
                    str(ROOT / "config" / "rules.yaml"),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("李梦", buffer.getvalue())
        self.assertIn("频次=2", buffer.getvalue())
        self.assertEqual(list(self.tmp.glob("*.txt")), [self.input_path])

    def test_normal_cli_still_requires_output(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer):
            code = cli_main.main([str(self.input_path)])
        self.assertEqual(code, 1)
        self.assertIn("缺少输出文件路径", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()

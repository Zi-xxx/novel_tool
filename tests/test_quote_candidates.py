from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from core.quote_candidates import scan_quote_candidates
from core.text.quote_fragments import iter_quote_fragments
from ui.services.editors_store import EditorEntry
from ui.services.quote_candidates_service import (
    append_to_non_dialogue_quotes,
    non_dialogue_quote_editor_entry,
    scan_quote_candidates_from_file,
)

ROOT = Path(__file__).resolve().parents[1]


def _names(candidates: list[dict[str, object]]) -> list[str]:
    return [str(item["name"]) for item in candidates]


class ScanQuoteCandidatesTests(unittest.TestCase):
    def test_scan_groups_quotes_with_labels_and_examples(self) -> None:
        text = (
            "本文类似于「自由世界」系列的东西。\n"
            "他低声道：「走吧。」\n"
            "打开「混沌心海」论坛，又见「自由世界」系列。\n"
        )
        classifications = [
            {
                "start": start,
                "label": "special" if "自由世界" in text[start:end] else "dialogue",
                "matched_rule": (
                    "non_dialogue_pattern:term_suffix"
                    if "自由世界" in text[start:end]
                    else "speech_verb:低声道"
                ),
            }
            for start, end in iter_quote_fragments(text)
        ]
        candidates = scan_quote_candidates(
            text,
            existing_quotes=["已收录"],
            classifications=classifications,
        )
        by_name = {item["name"]: item for item in candidates}
        self.assertIn("自由世界", by_name)
        self.assertEqual(by_name["自由世界"]["count"], 2)
        self.assertEqual(by_name["自由世界"]["label"], "special")
        self.assertEqual(by_name["自由世界"]["examples"][0]["line"], 1)
        self.assertIn("系列", by_name["自由世界"]["examples"][0]["after"])
        self.assertEqual(by_name["走吧。"]["label"], "dialogue")
        self.assertIn("混沌心海", by_name)

    def test_existing_quotes_ignore_whitespace_and_newlines(self) -> None:
        text = "睡前打开「混沌心\n海」论坛。"
        self.assertEqual(
            scan_quote_candidates(text, existing_quotes=["混沌心海"]), []
        )

    def test_min_count_and_limit(self) -> None:
        text = "「自由世界」系列和「自由世界」论坛，还有「走吧。」"
        candidates = scan_quote_candidates(text, min_count=2, limit=1)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["name"], "自由世界")
        self.assertEqual(candidates[0]["count"], 2)


class QuoteCandidatesServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.wordlist = self.tmp / "non_dialogue_quotes.txt"
        self.wordlist.write_text("", encoding="utf-8")
        wl = ROOT / "config" / "wordlists"
        self.cfg = self.tmp / "rules.yaml"
        self.cfg.write_text(
            "output_encoding: utf-8\n"
            "config:\n"
            "  quote_classify:\n"
            "    context_chars: 8\n"
            "    speech_verbs: speech_verbs\n"
            "    non_dialogue_triggers: non_dialogue_triggers\n"
            "    non_dialogue_quotes: non_dialogue_quotes\n"
            f"wordlists:\n"
            f"  speech_verbs: {wl / 'speech_verbs.txt'}\n"
            f"  non_dialogue_triggers: {wl / 'non_dialogue_triggers.txt'}\n"
            f"  non_dialogue_quotes: {self.wordlist}\n"
            "pipeline:\n"
            "  - rules.quote_normalize:QuoteNormalizeRule\n"
            "  - rules.quote_classify:QuoteClassifyRule\n",
            encoding="utf-8",
        )
        self.input_path = self.tmp / "novel.txt"
        self.input_path.write_text(
            "本文类似于「自由世界」系列。\n"
            "他低声道：「走吧。」\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def _entry(self) -> EditorEntry:
        return EditorEntry(
            id="non_dialogue_quotes",
            title="非对话引号词表",
            path=self.wordlist,
            path_label="non_dialogue_quotes.txt",
            type="line_list",
            write_path=self.wordlist,
        )

    def test_real_config_declares_editor(self) -> None:
        entry = non_dialogue_quote_editor_entry()
        self.assertEqual(entry.id, "non_dialogue_quotes")
        self.assertTrue(entry.path.is_file())

    def test_scan_append_and_rescan_excludes_added_terms(self) -> None:
        candidates = scan_quote_candidates_from_file(
            self.input_path, config_path=self.cfg
        )
        self.assertIn("自由世界", _names(candidates))
        self.assertIn("走吧。", _names(candidates))

        added = append_to_non_dialogue_quotes(
            ["自由世界", "自由世界", "混沌心海"], entry=self._entry()
        )
        self.assertEqual(added, ["自由世界", "混沌心海"])
        self.assertEqual(
            self.wordlist.read_text(encoding="utf-8"),
            "自由世界\n混沌心海\n",
        )

        after = scan_quote_candidates_from_file(
            self.input_path, config_path=self.cfg
        )
        self.assertNotIn("自由世界", _names(after))
        self.assertIn("走吧。", _names(after))

    def test_append_preserves_crlf_and_bom(self) -> None:
        self.wordlist.write_bytes(
            b"\xef\xbb\xbf" + "已有\r\n".encode("utf-8")
        )
        append_to_non_dialogue_quotes(["自由世界"], entry=self._entry())
        self.assertEqual(
            self.wordlist.read_bytes(),
            b"\xef\xbb\xbf" + "已有\r\n自由世界\r\n".encode("utf-8"),
        )


if __name__ == "__main__":
    unittest.main()

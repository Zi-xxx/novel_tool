"""规则说明服务单测：docstring、配置段、引用词表、源码与兜底说明。"""

from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path

from core.rule_base import Context, Rule
from ui.services.paths import rules_config_path
from ui.services.rule_docs import (
    extract_yaml_block,
    load_rule_doc,
    load_rule_docs,
    render_config_text,
    render_source_text,
)

ACTIVE_ENTRIES = [
    "rules.quote_normalize:QuoteNormalizeRule",
    "rules.ellipsis_normalize:EllipsisNormalizeRule",
    "rules.quote_classify:QuoteClassifyRule",
    "rules.speaker_attribution:SpeakerAttributionRule",
    "rules.yovoice_formatter:YovoiceFormatterRule",
]

SAMPLE_CONFIG = """\
# 示例 rules.yaml
output_encoding: utf-8

config:
  demo_rule:
    mode: fast      # 行内注释保留
    nested:
      key: value
    # 段内说明
    other: 1
  other_rule:
    flag: true

pipeline:
  - fake_rule_module:DemoRule

wordlists:
  words: demo_words.txt
"""


class RuleDocsServiceTests(unittest.TestCase):
    def test_real_rules_have_docstring_config_source_and_wordlists(self) -> None:
        docs = load_rule_docs(ACTIVE_ENTRIES, rules_config_path())
        self.assertEqual(len(docs), 5)
        for doc in docs:
            with self.subTest(entry=doc.entry):
                self.assertEqual(doc.load_error, "")
                self.assertEqual(doc.description_source, "docstring")
                self.assertTrue(doc.description.strip())
                self.assertNotIn("``", doc.description)
                self.assertTrue(doc.config_configured)
                self.assertIsInstance(doc.config_values, dict)
                self.assertIn(doc.name, doc.config_yaml)
                self.assertTrue(doc.config_yaml.startswith(f"{doc.name}:"))
                self.assertIn(f"class {doc.class_name}", doc.source)
                self.assertTrue(doc.source_path.endswith(".py"))
                self.assertIsInstance(doc.source_line, int)

        titles = {doc.name: doc.title for doc in docs}
        self.assertEqual(titles["quote_classify"], "引号分类")
        self.assertEqual(titles["yovoice_formatter"], "Yovoice 格式输出")

        classify = next(doc for doc in docs if doc.name == "quote_classify")
        self.assertEqual(
            [(ref.name, ref.source, ref.count) for ref in classify.wordlists],
            [
                ("speech_verbs", "wordlists/speech_verbs.txt", 16),
                ("speech_verb_exclusions", "wordlists/speech_verb_exclusions.txt", 68),
                ("non_dialogue_triggers", "wordlists/non_dialogue_triggers.txt", 12),
                ("post_quote_triggers", "wordlists/post_quote_triggers.txt", 15),
                ("non_dialogue_quotes", "wordlists/non_dialogue_quotes.txt", 0),
            ],
        )
        config_text = render_config_text(classify)
        self.assertIn("context_chars: 8", config_text)
        # 配置段应完整保留到下一个规则段之前，且不串入其它段
        self.assertIn("non_dialogue_patterns:", config_text)
        self.assertNotIn("speaker_attribution:", config_text)
        self.assertIn("speech_verbs -> wordlists/speech_verbs.txt（16 条词条）", config_text)

        attribution = next(
            doc for doc in docs if doc.name == "speaker_attribution"
        )
        attribution_text = render_config_text(attribution)
        character_count = len(
            (rules_config_path().parent / "wordlists" / "characters.txt")
            .read_text(encoding="utf-8")
            .splitlines()
        )
        self.assertIn(
            f"characters -> wordlists/characters.txt（{character_count} 条词条）",
            attribution_text,
        )
        self.assertIn(
            "pronouns -> wordlists/pronouns.txt（344 条词条）",
            attribution_text,
        )

        source_text = render_source_text(classify)
        self.assertIn("rules/quote_classify.py:", source_text)
        self.assertIn("class QuoteClassifyRule", source_text)

    def test_extract_yaml_block_keeps_comments_and_stops_at_next_key(self) -> None:
        block = extract_yaml_block(SAMPLE_CONFIG, "config", "demo_rule")
        self.assertEqual(
            block,
            "demo_rule:\n"
            "  mode: fast      # 行内注释保留\n"
            "  nested:\n"
            "    key: value\n"
            "  # 段内说明\n"
            "  other: 1",
        )
        self.assertEqual(extract_yaml_block(SAMPLE_CONFIG, "config", "missing"), "")
        self.assertEqual(extract_yaml_block(SAMPLE_CONFIG, "nope", "x"), "")
        self.assertNotIn("other_rule", block)
        self.assertNotIn("pipeline", block)

    def test_missing_docstring_gets_informative_fallback(self) -> None:
        module = types.ModuleType("fake_rule_module")

        class DocRule(Rule):
            """有说明的规则。"""

            name = "demo_rule"
            title = "示例规则"

            def apply(self, text: str, ctx: Context) -> str:
                return text

        class NoDocRule(Rule):
            name = "no_doc_rule"
            title = "无注释规则"

            def apply(self, text: str, ctx: Context) -> str:
                return text

        DocRule.__qualname__ = "DocRule"
        NoDocRule.__qualname__ = "NoDocRule"
        module.DocRule = DocRule  # type: ignore[attr-defined]
        module.NoDocRule = NoDocRule  # type: ignore[attr-defined]
        sys.modules["fake_rule_module"] = module
        try:
            with tempfile.TemporaryDirectory() as raw:
                cfg = Path(raw) / "rules.yaml"
                cfg.write_text(SAMPLE_CONFIG, encoding="utf-8")
                with_doc = load_rule_doc("fake_rule_module:DocRule", cfg)
                self.assertEqual(with_doc.description_source, "docstring")
                self.assertEqual(with_doc.description, "有说明的规则。")
                self.assertTrue(with_doc.config_configured)
                self.assertIn("mode: fast", with_doc.config_yaml)

                no_doc = load_rule_doc("fake_rule_module:NoDocRule", cfg)
                self.assertEqual(no_doc.description_source, "fallback")
                self.assertIn("无注释规则", no_doc.description)
                self.assertIn("no_doc_rule", no_doc.description)
                self.assertFalse(no_doc.config_configured)
                self.assertEqual(no_doc.config_yaml, "")
                self.assertIn("没有 no_doc_rule 配置段", render_config_text(no_doc))
                # source of a class defined in a test file is still readable
                self.assertIn("class NoDocRule", no_doc.source)
        finally:
            sys.modules.pop("fake_rule_module", None)

    def test_unimportable_rule_returns_error_doc_instead_of_raising(self) -> None:
        doc = load_rule_doc("rules.future:FutureRule", rules_config_path())
        self.assertIn("ModuleNotFoundError", doc.load_error)
        self.assertEqual(doc.title, "FutureRule")
        self.assertEqual(doc.description_source, "fallback")
        self.assertIn("无法加载", doc.description)
        self.assertEqual(doc.source, "")
        self.assertTrue(doc.source_path == "")

    def test_wordlist_load_failure_is_reported_not_raised(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            cfg = Path(raw) / "rules.yaml"
            cfg.write_text(
                "config:\n"
                "  demo_rule:\n"
                "    words: words\n"
                "wordlists:\n"
                "  words: missing_words.txt\n"
                "pipeline:\n"
                "  - fake_rule_module:WordRule\n",
                encoding="utf-8",
            )
            module = types.ModuleType("fake_rule_module")
            cls = type(
                "WordRule",
                (Rule,),
                {
                    "__doc__": "使用词表的规则。",
                    "name": "demo_rule",
                    "title": "词表规则",
                    "apply": lambda self, text, ctx: text,
                },
            )
            module.WordRule = cls  # type: ignore[attr-defined]
            sys.modules["fake_rule_module"] = module
            try:
                word_doc = load_rule_doc("fake_rule_module:WordRule", cfg)
            finally:
                sys.modules.pop("fake_rule_module", None)
            self.assertTrue(word_doc.wordlist_error)
            self.assertEqual(len(word_doc.wordlists), 1)
            self.assertEqual(word_doc.wordlists[0].name, "words")
            self.assertIn("加载失败", render_config_text(word_doc))

    def test_missing_config_file_raises_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(ValueError):
                load_rule_doc(
                    "rules.quote_normalize:QuoteNormalizeRule",
                    Path(raw) / "missing.yaml",
                )


if __name__ == "__main__":
    unittest.main()

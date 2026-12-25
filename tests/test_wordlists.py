from __future__ import annotations

import codecs
import re
import shutil
import tempfile
import unittest
from collections.abc import Iterable
from pathlib import Path

import yaml

from core.io import load_wordlists
from core.pipeline import Pipeline
from core.rule_base import Context, Rule

ROOT = Path(__file__).resolve().parents[1]
WORDLIST_DIR = ROOT / "config" / "wordlists"


def _forms_with_suffix(cores: Iterable[str], suffix: str = "道") -> dict[str, str]:
    """把核心词展开为可匹配形式，返回 ``形式 -> 核心词``。

    词表只存核心词；匹配时派生 ``核心词 + 道``。核心词本身以“道”结尾时
    （如“道”）不再追加，避免出现“道道”。
    """
    forms: dict[str, str] = {}
    for core in cores:
        forms[core] = core
        if not core.endswith(suffix):
            forms[core + suffix] = core
    return forms


def _find_matches(text: str, forms: dict[str, str]) -> list[dict[str, object]]:
    """最长优先扫描，保证“低声道”优先于“低声”或“道”。"""
    if not forms:
        return []
    ordered = sorted(forms, key=len, reverse=True)
    pattern = re.compile("|".join(re.escape(form) for form in ordered))
    return [
        {"word": match.group(0), "core": forms[match.group(0)], "start": match.start()}
        for match in pattern.finditer(text)
    ]


class WordlistProbeRule(Rule):
    """测试用规则：只读 ctx.wordlists 并写结构化报告，不修改文本。"""

    name = "wordlist_probe"

    def apply(self, text: str, ctx: Context) -> str:
        speech_forms = _forms_with_suffix(ctx.wordlists.get("speech_verbs", []))
        trigger_forms = {
            word: word for word in ctx.wordlists.get("non_dialogue_triggers", [])
        }
        ctx.report[self.name] = {
            "speech_verbs": _find_matches(text, speech_forms),
            "non_dialogue_triggers": _find_matches(text, trigger_forms),
        }
        return text


class ExternalWordlistTests(unittest.TestCase):
    def write_probe_project(self, tmp: Path) -> Path:
        """把真实 config/ 复制到临时目录，仅追加一条测试用探针规则。"""
        shutil.copytree(WORDLIST_DIR, tmp / "wordlists")
        data = yaml.safe_load((ROOT / "config" / "rules.yaml").read_text(encoding="utf-8"))
        entries = list(data["pipeline"])
        entries.insert(-1, "tests.test_wordlists:WordlistProbeRule")
        data["pipeline"] = entries
        config_path = tmp / "rules.yaml"
        config_path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        return config_path

    def test_project_config_loads_both_wordlists_into_context(self) -> None:
        pipeline = Pipeline.from_config(ROOT / "config" / "rules.yaml")
        wordlists = pipeline.context.wordlists

        self.assertEqual(
            set(wordlists),
            {
                "speech_verbs",
                "speech_verb_exclusions",
                "non_dialogue_triggers",
                "post_quote_triggers",
                "non_dialogue_quotes",
                "characters",
                "pronouns",
            },
        )
        self.assertIn("许嘉怡", wordlists["characters"])
        self.assertIn("唐妩", wordlists["characters"])
        self.assertIn("薇薇安", wordlists["characters"])
        for token in ("我", "他", "她", "大家", "爸爸", "妈妈", "老师", "医生", "老板", "同学"):
            self.assertIn(token, wordlists["pronouns"])
        self.assertEqual(
            wordlists["non_dialogue_triggers"],
            ["是个", "叫做", "所谓", "堪称", "算得上", "名为", "成", "的", "地", "得", "为", "作"],
        )
        for word in ("的", "一样", "之类"):
            self.assertIn(word, wordlists["post_quote_triggers"])
        for phrase in ("摇旗呐喊", "呐喊助威", "喝了一口"):
            self.assertIn(phrase, wordlists["speech_verb_exclusions"])
        # “呐喊着「…」”本身是言语行为，不能整词排除「呐喊」；只排除固定非言语搭配
        self.assertNotIn("呐喊", wordlists["speech_verb_exclusions"])
        speech = wordlists["speech_verbs"]
        for word in (
            "说", "道", "问", "喊", "答", "叫", "骂", "吼", "喝", "叹",
            "嘀咕", "嘟囔", "冷笑", "低声", "追问", "喃喃",
        ):
            self.assertIn(word, speech)
        # 只存核心词：除“道”本身外，不应出现带“道”后缀的条目
        self.assertEqual([word for word in speech if word.endswith("道")], ["道"])
        self.assertEqual(len(speech), len(set(speech)))

    def test_wordlist_files_are_utf8_one_word_per_line(self) -> None:
        expected = {
            "speech_verbs.txt": {"说", "道", "低声", "追问", "喃喃", "喝"},
            "speech_verb_exclusions.txt": {"摇旗呐喊", "呐喊助威", "呐喊声", "喝了一口"},
            "non_dialogue_triggers.txt": {
                "是个", "叫做", "所谓", "堪称", "算得上", "名为",
                "成", "的", "地", "得", "为", "作",
            },
            "post_quote_triggers.txt": {"的", "地", "得", "一样", "之类"},
            "pronouns.txt": {"我", "你", "他", "她", "我们", "爸爸", "老师", "医生"},
        }
        for filename, required in expected.items():
            with self.subTest(filename=filename):
                raw = (WORDLIST_DIR / filename).read_bytes()
                text = raw.decode("utf-8")  # 严格 UTF-8 解码
                self.assertFalse(raw.startswith(codecs.BOM_UTF8))
                lines = text.splitlines()

                self.assertTrue(lines)
                self.assertTrue(text.endswith("\n"))
                self.assertEqual(len(lines), len(set(lines)))
                for line in lines:
                    self.assertEqual(line, line.strip())
                    self.assertNotIn(" ", line)
                    self.assertNotIn("\t", line)
                self.assertTrue(required.issubset(lines))

    def test_loader_cleans_blank_lines_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp = Path(temp_dir)
            (tmp / "words.txt").write_text(
                "  甲  \n\n乙\n甲\n丙\n", encoding="utf-8"
            )
            loaded = load_wordlists(
                {"from_file": "words.txt", "inline": [" 丁 ", "丁", "", "戊"]},
                tmp,
            )

        self.assertEqual(
            loaded,
            {"from_file": ["甲", "乙", "丙"], "inline": ["丁", "戊"]},
        )

    def test_appending_word_to_wordlist_is_seen_by_rule_without_code_change(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp = Path(temp_dir)
            config_path = self.write_probe_project(tmp)
            sentence = "她呢喃道：「所谓规则，原来如此。」"

            # 追加前：词表里没有“呢喃”，句子里的“道”只能按核心词“道”命中
            before = Pipeline.from_config(config_path)
            before.run(sentence)
            self.assertNotIn("呢喃", before.context.wordlists["speech_verbs"])
            self.assertEqual(
                before.context.report["wordlist_probe"],
                {
                    "speech_verbs": [
                        {"word": "道", "core": "道", "start": 3}
                    ],
                    "non_dialogue_triggers": [
                        {"word": "所谓", "core": "所谓", "start": 6}
                    ],
                },
            )

            # 只往词表文件追加一个核心词：不改代码、不改 YAML
            speech_file = tmp / "wordlists" / "speech_verbs.txt"
            raw = speech_file.read_bytes()
            self.assertTrue(raw.endswith(b"\n"))
            speech_file.write_bytes(raw + "呢喃\n".encode("utf-8"))

            # 重新加载配置后，同一规则自动派生“呢喃道”并优先命中
            after = Pipeline.from_config(config_path)
            after.run(sentence)
            self.assertIn("呢喃", after.context.wordlists["speech_verbs"])
            self.assertEqual(
                after.context.report["wordlist_probe"],
                {
                    "speech_verbs": [
                        {"word": "呢喃道", "core": "呢喃", "start": 1}
                    ],
                    "non_dialogue_triggers": [
                        {"word": "所谓", "core": "所谓", "start": 6}
                    ],
                },
            )


if __name__ == "__main__":
    unittest.main()

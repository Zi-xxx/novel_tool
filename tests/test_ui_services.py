"""UI 服务层单测：编辑器配置、换行/BOM 保留、规则开关写回、运行报告。"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from ui.services.editors_store import (
    load_editors,
    parse_kv_document,
    parse_kv_value,
    serialize_kv_document,
    validate_yaml_text,
)
from ui.services.fileio import encode_document, read_document, write_document
from ui.services.paths import (
    config_dir,
    editors_config_path,
    project_root,
    rules_config_path,
)
from ui.services.rules_store import (
    RuleItem,
    format_rule_name,
    load_pipeline_items,
    save_pipeline_items,
)
from ui.services.runner import PipelineResult, run_pipeline, run_pipeline_result

# 运行报告类断言统一使用这篇逐行排版的合成样例（syn_01，UTF-8/LF），
# 不要用 glob 取“第一个 .txt”：目录里文件顺序变化会让断言指向别的样例。
NORMAL_SAMPLE = project_root() / "test_samples" / "syn_01_standard_corner.txt"


class EditorsStoreTests(unittest.TestCase):
    def test_real_config_lists_wordlists(self) -> None:
        entries = load_editors(editors_config_path())
        self.assertEqual(
            [entry.id for entry in entries],
            [
                "speech_verbs",
                "speech_verb_exclusions",
                "non_dialogue_triggers",
                "post_quote_triggers",
                "non_dialogue_quotes",
                "characters",
                "pronouns",
                "speaker_aliases",
            ],
        )
        self.assertTrue(all(entry.type == "line_list" for entry in entries[:-1]))
        self.assertEqual(entries[-1].type, "yaml_text")
        self.assertTrue(all(entry.path.is_file() for entry in entries))

    def test_add_editor_entry_by_config_only(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "wordlists").mkdir()
            (root / "wordlists" / "extra.txt").write_text("甲\n乙\n", encoding="utf-8")
            cfg = root / "editors.yaml"
            cfg.write_text(
                "editors:\n"
                "  - id: old\n"
                "    title: 旧词表\n"
                "    path: wordlists/old.txt\n"
                "    type: line_list\n"
                "  - id: extra\n"
                "    title: 新词表\n"
                "    path: wordlists/extra.txt\n"
                "    type: line_list\n",
                encoding="utf-8",
            )
            entries = load_editors(cfg, project_root=root)
            self.assertEqual([entry.id for entry in entries], ["old", "extra"])
            self.assertEqual(entries[1].title, "新词表")
            self.assertEqual(entries[1].path, root / "wordlists" / "extra.txt")
            self.assertEqual(entries[1].type, "line_list")

    def test_invalid_editor_type_and_duplicate_id_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            cfg = Path(raw) / "editors.yaml"
            cfg.write_text(
                "editors:\n"
                "  - id: a\n    path: x.txt\n    type: nope\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_editors(cfg, project_root=raw)
            cfg.write_text(
                "editors:\n"
                "  - id: a\n    path: x.txt\n    type: line_list\n"
                "  - id: a\n    path: y.txt\n    type: yaml_text\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_editors(cfg, project_root=raw)

    def test_kv_and_yaml_helpers(self) -> None:
        pairs = parse_kv_document("name: 测试\ncount: 3\nflag: true\n")
        self.assertEqual(pairs, {"name": "测试", "count": 3, "flag": True})
        dumped = serialize_kv_document(pairs)
        self.assertEqual(parse_kv_document(dumped), pairs)
        self.assertEqual(parse_kv_value("3"), 3)
        self.assertEqual(parse_kv_value("hello"), "hello")
        self.assertEqual(parse_kv_value(""), "")
        with self.assertRaises(ValueError):
            parse_kv_value("a: b")
        with self.assertRaises(ValueError):
            parse_kv_document("- a\n- b\n")
        validate_yaml_text("a: 1\n")
        with self.assertRaises(ValueError):
            validate_yaml_text("a: [1, 2\n")


class FileIOTests(unittest.TestCase):
    def test_preserve_crlf_bom_and_trailing_newline(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "sample.txt"
            original = b"\xef\xbb\xbfalpha\r\nbeta\r\n"
            path.write_bytes(original)

            doc = read_document(path)
            self.assertEqual(doc.text, "alpha\nbeta\n")
            self.assertEqual(doc.eol, "\r\n")
            self.assertTrue(doc.bom)

            write_document(path, doc.text, eol=doc.eol, bom=doc.bom)
            self.assertEqual(path.read_bytes(), original)

            write_document(path, "alpha\nbeta\ngamma\n", eol=doc.eol, bom=doc.bom)
            self.assertEqual(
                path.read_bytes(), b"\xef\xbb\xbfalpha\r\nbeta\r\ngamma\r\n"
            )

    def test_preserve_lf_without_final_newline(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "sample.txt"
            path.write_bytes(b"a\nb")
            doc = read_document(path)
            self.assertEqual(doc.text, "a\nb")
            self.assertEqual(doc.eol, "\n")
            self.assertFalse(doc.bom)
            self.assertEqual(encode_document(doc.text, eol=doc.eol), b"a\nb")

    def test_non_utf8_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "gbk.txt"
            path.write_bytes("中文".encode("gbk"))
            with self.assertRaises(ValueError):
                read_document(path)

    def test_write_document_is_atomic_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path = root / "rules.yaml"
            path.write_bytes(b"old\r\n")

            with mock.patch("core.io.os.replace", side_effect=OSError("boom")):
                with self.assertRaisesRegex(OSError, "boom"):
                    write_document(path, "new\n", eol="\r\n")

            self.assertEqual(path.read_bytes(), b"old\r\n")
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["rules.yaml"])


class RulesStoreTests(unittest.TestCase):
    def _copy_rules(self, folder: Path) -> Path:
        target = folder / "config" / "rules.yaml"
        target.parent.mkdir()
        shutil.copy2(rules_config_path(), target)
        return target

    def test_load_real_pipeline(self) -> None:
        items = load_pipeline_items(rules_config_path())
        self.assertEqual(
            [item.entry for item in items],
            [
                "rules.quote_normalize:QuoteNormalizeRule",
                "rules.ellipsis_normalize:EllipsisNormalizeRule",
                "rules.soft_wrap_join:SoftWrapJoinRule",
                "rules.quote_classify:QuoteClassifyRule",
                "rules.speaker_attribution:SpeakerAttributionRule",
                "rules.speaker_alias:SpeakerAliasRule",
                "rules.output_text:TextOutputRule",
                "rules.yovoice_formatter:YovoiceFormatterRule",
            ],
        )
        self.assertEqual(
            [item.enabled for item in items],
            [True, True, True, True, True, True, False, True],
        )

    def test_toggle_reorder_save_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            rules_path = self._copy_rules(tmp)
            before_text = rules_path.read_text(encoding="utf-8")

            items = load_pipeline_items(rules_path)
            items[0].enabled = False
            items[4], items[6] = items[6], items[4]
            save_pipeline_items(rules_path, items)

            saved_text = rules_path.read_text(encoding="utf-8")
            self.assertIn(
                "  # [disabled] - rules.quote_normalize:QuoteNormalizeRule",
                saved_text,
            )
            reloaded = load_pipeline_items(rules_path)
            self.assertEqual(
                [item.entry for item in reloaded],
                [item.entry for item in items],
            )
            self.assertEqual(
                [item.enabled for item in reloaded],
                [False, True, True, True, False, True, True, True],
            )
            # 非 pipeline 内容与注释保留
            self.assertIn("output_encoding: utf-8", saved_text)
            self.assertIn("# 外部词表：键名即 ctx.wordlists 的键", saved_text)
            self.assertIn("wordlists:", saved_text)
            self.assertNotEqual(before_text, saved_text)

    def test_unknown_rule_name_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            rules_path = self._copy_rules(Path(raw))
            items = load_pipeline_items(rules_path)
            items.insert(1, RuleItem("rules.future:FutureRule", True))
            items[-1].enabled = False
            save_pipeline_items(rules_path, items)
            reloaded = load_pipeline_items(rules_path)
            self.assertEqual(
                [item.entry for item in reloaded],
                [
                    "rules.quote_normalize:QuoteNormalizeRule",
                    "rules.future:FutureRule",
                    "rules.ellipsis_normalize:EllipsisNormalizeRule",
                    "rules.soft_wrap_join:SoftWrapJoinRule",
                    "rules.quote_classify:QuoteClassifyRule",
                    "rules.speaker_attribution:SpeakerAttributionRule",
                    "rules.speaker_alias:SpeakerAliasRule",
                    "rules.output_text:TextOutputRule",
                    "rules.yovoice_formatter:YovoiceFormatterRule",
                ],
            )
            self.assertFalse(reloaded[-1].enabled)

    def test_cannot_save_without_enabled_rule(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            rules_path = self._copy_rules(Path(raw))
            before = rules_path.read_bytes()
            items = load_pipeline_items(rules_path)
            for item in items:
                item.enabled = False
            with self.assertRaises(ValueError):
                save_pipeline_items(rules_path, items)
            self.assertEqual(rules_path.read_bytes(), before)

    def test_pipeline_comments_survive_toggle_and_reorder(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "rules.yaml"
            path.write_text(
                "pipeline:\n"
                "  # 引号阶段\n"
                "  - rules.quote_normalize:QuoteNormalizeRule  # 统一引号\n"
                "  # 分类阶段\n"
                "  - rules.quote_classify:QuoteClassifyRule  # 分类引号\n"
                "  # [disabled] - rules.output_text:TextOutputRule # 备用输出\n"
                "  - rules.yovoice_formatter:YovoiceFormatterRule\n"
                "  # 结尾说明\n"
                "output_encoding: utf-8\n",
                encoding="utf-8",
            )

            items = load_pipeline_items(path)

            self.assertEqual(
                [item.entry for item in items],
                [
                    "rules.quote_normalize:QuoteNormalizeRule",
                    "rules.quote_classify:QuoteClassifyRule",
                    "rules.output_text:TextOutputRule",
                    "rules.yovoice_formatter:YovoiceFormatterRule",
                ],
            )
            self.assertEqual(
                [item.enabled for item in items], [True, True, False, True]
            )
            self.assertEqual(items[0].comment, "# 统一引号")
            self.assertEqual(items[0].leading_comments, ("  # 引号阶段",))
            self.assertEqual(items[1].leading_comments, ("  # 分类阶段",))
            self.assertEqual(items[2].comment, "# 备用输出")
            self.assertEqual(items[3].trailing_comments, ("  # 结尾说明",))

            items[0].enabled = False
            items[2], items[3] = items[3], items[2]
            save_pipeline_items(path, items)

            saved = path.read_text(encoding="utf-8")
            self.assertIn(
                "  # 引号阶段\n"
                "  # [disabled] - rules.quote_normalize:QuoteNormalizeRule  # 统一引号\n",
                saved,
            )
            self.assertIn(
                "  # 分类阶段\n"
                "  - rules.quote_classify:QuoteClassifyRule  # 分类引号\n",
                saved,
            )
            self.assertIn(
                "  - rules.yovoice_formatter:YovoiceFormatterRule\n"
                "  # 结尾说明\n"
                "  # [disabled] - rules.output_text:TextOutputRule  # 备用输出\n",
                saved,
            )
            # 不改动 pipeline 之外的内容
            self.assertTrue(saved.endswith("output_encoding: utf-8\n"))
            parsed = yaml.safe_load(saved)
            self.assertEqual(
                parsed["pipeline"],
                [
                    "rules.quote_classify:QuoteClassifyRule",
                    "rules.yovoice_formatter:YovoiceFormatterRule",
                ],
            )
            # 再次读取不报错，且所有注释仍在
            reloaded = load_pipeline_items(path)
            self.assertEqual(
                [item.entry for item in reloaded],
                [
                    "rules.quote_normalize:QuoteNormalizeRule",
                    "rules.quote_classify:QuoteClassifyRule",
                    "rules.yovoice_formatter:YovoiceFormatterRule",
                    "rules.output_text:TextOutputRule",
                ],
            )
            self.assertEqual(
                [item.enabled for item in reloaded], [False, True, True, False]
            )
            for expected in (
                "  # 引号阶段",
                "# 统一引号",
                "  # 分类阶段",
                "# 分类引号",
                "  # 结尾说明",
                "# 备用输出",
            ):
                self.assertIn(expected, saved)


class RunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = NORMAL_SAMPLE

    def test_report_contains_counts_and_standalone_line(self) -> None:
        report = run_pipeline(self.sample)
        self.assertIn("dialogue        : 29", report)
        self.assertIn("special         : 0", report)
        self.assertIn("unknown         : 0", report)
        self.assertIn("standalone_line : 2", report)
        self.assertIn("line_start_quote: 12", report)
        self.assertIn("引号分类明细", report)
        self.assertIn("言语动词命中", report)
        self.assertIn("误判排除命中", report)
        self.assertNotIn("unknown 示例", report)
        self.assertIn("explicit_name   : 1", report)
        self.assertIn("pronoun         : 9", report)
        self.assertIn("colon_subject   : 4", report)
        self.assertIn("colon_implied   : 0", report)
        self.assertIn("comma_subject   : 1", report)
        self.assertIn("post_quote      : 10", report)
        self.assertIn("narrative_subject: 0", report)
        self.assertIn("fallback        : 4", report)
        self.assertIn("未归属示例", report)
        self.assertIn(
            "引号标准化 -> 省略号标准化 -> 软换行合并 -> 引号分类 -> 说话人归属 -> 说话人归并 -> Yovoice 格式输出",
            report,
        )
        self.assertIn("'引号分类':", report)
        self.assertIn("说话人归属", report)
        self.assertIn("Yovoice 输出", report)
        self.assertNotIn("quote_classify", report)

    def test_run_pipeline_result_returns_output_and_encoding(self) -> None:
        result = run_pipeline_result(self.sample)

        self.assertIsInstance(result, PipelineResult)
        self.assertEqual(result.report, run_pipeline(self.sample))
        self.assertEqual(result.output_encoding, "utf-8")
        self.assertIn("[唐妩] 你要是不拿，我就拿了。", result.output)
        self.assertIn("[许嘉怡] 你什么时候来的？", result.output)
        self.assertIn("[唐妩] 在你盯着鱼豆腐发呆的第三分钟。", result.output)
        self.assertEqual(len(result.output.splitlines()), 73)

    def test_disabled_rule_is_skipped_by_runner(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cfg_copy = tmp / "config"
            shutil.copytree(config_dir(), cfg_copy)
            rules_path = cfg_copy / "rules.yaml"
            items = load_pipeline_items(rules_path)
            for item in items:
                if item.entry == "rules.quote_normalize:QuoteNormalizeRule":
                    item.enabled = False
            save_pipeline_items(rules_path, items)

            report = run_pipeline(self.sample, rules_path)
            self.assertIn(
                "省略号标准化 -> 软换行合并 -> 引号分类 -> 说话人归属 -> 说话人归并 -> Yovoice 格式输出",
                report,
            )
            self.assertNotIn("引号标准化 ->", report)
            self.assertIn("dialogue        : 29", report)

    def test_rule_display_names_fall_back_for_unknown_rules(self) -> None:
        self.assertEqual(
            format_rule_name("rules.quote_classify:QuoteClassifyRule"),
            "引号分类（quote_classify）",
        )
        self.assertEqual(
            format_rule_name("rules.quote_normalize:QuoteNormalizeRule"),
            "引号标准化（quote_normalize）",
        )
        self.assertEqual(
            format_rule_name("rules.ellipsis_normalize:EllipsisNormalizeRule"),
            "省略号标准化（ellipsis_normalize）",
        )
        self.assertEqual(
            format_rule_name("rules.output_text:TextOutputRule"),
            "文本输出（output_text）",
        )
        self.assertEqual(
            format_rule_name("rules.speaker_attribution:SpeakerAttributionRule"),
            "说话人归属（speaker_attribution）",
        )
        self.assertEqual(
            format_rule_name("rules.yovoice_formatter:YovoiceFormatterRule"),
            "Yovoice 格式输出（yovoice_formatter）",
        )
        self.assertEqual(
            format_rule_name("rules.future:FutureRule"),
            "FutureRule  ·  rules.future",
        )
        self.assertEqual(format_rule_name("unknown"), "unknown")


if __name__ == "__main__":
    unittest.main()

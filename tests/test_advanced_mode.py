"""高级模式与输出格式预设的服务层测试。"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from core.pipeline import Pipeline, PipelineConfigError
from ui.services.advanced_mode import (
    RuleDraftItem,
    analyze_format,
    default_draft_items,
    diagnose_novel,
    recommendation_states,
    render_analysis_text,
    run_advanced_result,
    validate_draft,
)
from ui.services.output_formats import (
    DEFAULT_OUTPUT_FORMAT_ID,
    get_default_output_format,
    list_output_formats,
)
from ui.services.paths import config_dir, project_root
from ui.services.rule_catalog import DEFAULT_RULE_ENTRIES, RULE_CATALOG
from ui.services.runner import run_pipeline_result

SAMPLE = project_root() / "test_samples" / "syn_01_standard_corner.txt"


class RuleCatalogAndOutputFormatTests(unittest.TestCase):
    def test_catalog_has_six_builtin_rules_and_no_output_text(self) -> None:
        self.assertEqual(len(RULE_CATALOG), 6)
        self.assertEqual(
            [info.title for info in RULE_CATALOG],
            [
                "引号标准化",
                "省略号标准化",
                "引号分类",
                "说话人归属",
                "说话人归并",
                "Yovoice 格式输出",
            ],
        )
        self.assertTrue(all(info.summary for info in RULE_CATALOG))
        self.assertTrue(RULE_CATALOG[-1].required)
        self.assertNotIn(
            "rules.output_text:TextOutputRule", DEFAULT_RULE_ENTRIES
        )
        items = default_draft_items()
        self.assertTrue(all(item.enabled for item in items))
        self.assertEqual([item.entry for item in items], list(DEFAULT_RULE_ENTRIES))

    def test_only_yovoice_story_output_format_is_exposed(self) -> None:
        formats = list_output_formats()
        self.assertEqual(
            [item.format_id for item in formats], [DEFAULT_OUTPUT_FORMAT_ID]
        )
        self.assertEqual([item.title for item in formats], ["YoVoice 故事模式"])
        fmt = get_default_output_format()
        self.assertEqual(fmt.rule_entries, DEFAULT_RULE_ENTRIES)
        self.assertEqual(
            fmt.config_overrides, {"yovoice_formatter": {"mode": "story"}}
        )
        self.assertNotIn("tagged", fmt.title)
        self.assertNotIn("纯文本", " ".join(item.title for item in formats))


class PipelineOverrideTests(unittest.TestCase):
    def _copy_config(self, tmp: Path) -> Path:
        cfg = tmp / "config"
        shutil.copytree(config_dir(), cfg)
        return cfg / "rules.yaml"

    def test_runtime_override_ignores_pipeline_edits_without_writing_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            rules_path = self._copy_config(Path(raw))
            data = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
            data["pipeline"] = ["rules.ellipsis_normalize:EllipsisNormalizeRule"]
            data["config"]["yovoice_formatter"]["mode"] = "tagged"
            rules_path.write_text(
                yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            before = rules_path.read_text(encoding="utf-8")

            fmt = get_default_output_format()
            result = run_pipeline_result(
                SAMPLE,
                rules_path,
                rule_entries=fmt.rule_entries,
                config_overrides=fmt.config_overrides,
                output_format_title=fmt.title,
            )
            self.assertIn(
                "引号标准化 -> 省略号标准化 -> 引号分类 -> 说话人归属 -> 说话人归并 -> Yovoice 格式输出",
                result.report,
            )
            self.assertIn("输出格式   : YoVoice 故事模式", result.report)
            self.assertIn("唐妩：你要是不拿，我就拿了。", result.output)
            self.assertNotIn("[旁白]", result.output)
            # 覆盖只发生在本次运行，不写回 rules.yaml。
            self.assertEqual(rules_path.read_text(encoding="utf-8"), before)

            # 不传覆盖时仍按修改后的 YAML 运行，确认确实来自运行期覆盖。
            baseline = run_pipeline_result(SAMPLE, rules_path)
            self.assertIn("规则链     : 省略号标准化", baseline.report)
            self.assertNotIn("引号分类", baseline.report)

    def test_context_from_config_does_not_require_valid_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            rules_path = self._copy_config(Path(raw))
            data = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
            data["pipeline"] = ["not-a-valid-entry"]
            rules_path.write_text(
                yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            with self.assertRaises(PipelineConfigError):
                Pipeline.from_config(rules_path)
            context = Pipeline.context_from_config(rules_path)
            self.assertIn("quote_classify", context.config)


class AdvancedServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        cfg = self.tmp / "config"
        shutil.copytree(config_dir(), cfg)
        self.rules_path = cfg / "rules.yaml"
        self.context = Pipeline.context_from_config(self.rules_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_analyze_format_and_recommendation_states(self) -> None:
        text = "“你好……”她说。\n: 冒号台词\n「好」他说。\n等等...\n"
        analysis = analyze_format(text, self.context)
        style_labels = {label for label, _count in analysis.quote_style_counts}
        self.assertIn("弯引号“”/‘’", style_labels)
        self.assertIn("直角引号「」/『』", style_labels)
        self.assertTrue(analysis.quote_styles_mixed)
        self.assertGreater(analysis.quote_chars_not_target, 0)
        self.assertGreaterEqual(analysis.ellipsis_nonstandard, 1)
        self.assertTrue(analysis.special_hints)
        self.assertEqual(
            [hint.tool_id for hint in analysis.special_hints],
            ["colon-dialogue"],
        )
        self.assertTrue(any("混合引号风格" in warning for warning in analysis.warnings))
        rec_keys = [rec.key for rec in analysis.recommendations]
        self.assertIn("quote_normalize", rec_keys)
        self.assertIn("ellipsis_normalize", rec_keys)
        self.assertIn("quote_classify", rec_keys)
        self.assertIn("speaker_attribution", rec_keys)

        items = default_draft_items()
        states = {state.recommendation.key: state for state in recommendation_states(analysis, items)}
        self.assertTrue(states["quote_normalize"].adopted)
        self.assertIn("已采用", states["quote_normalize"].button_text)

        for item in items:
            if item.entry == "rules.quote_normalize:QuoteNormalizeRule":
                item.enabled = False
        states = {state.recommendation.key: state for state in recommendation_states(analysis, items)}
        self.assertFalse(states["quote_normalize"].adopted)
        self.assertIn("采用", states["quote_normalize"].button_text)
        self.assertNotIn("已采用", states["quote_normalize"].button_text)

    def test_static_conflict_validation(self) -> None:
        items = default_draft_items()
        self.assertEqual(validate_draft(items), [])
        codes = {conflict.code for conflict in validate_draft(items)}
        self.assertEqual(codes, set())

        # 关闭输出格式规则：必需输出缺失。
        disabled_formatter = [RuleDraftItem(i.entry, i.enabled) for i in items]
        disabled_formatter[-1].enabled = False
        codes = {c.code for c in validate_draft(disabled_formatter)}
        self.assertIn("formatter_disabled", codes)

        # 关闭引号分类：归属与输出都缺依赖。
        no_classify = [RuleDraftItem(i.entry, i.enabled) for i in items]
        no_classify[2].enabled = False
        codes = {c.code for c in validate_draft(no_classify)}
        self.assertIn("attribution_needs_classify", codes)
        self.assertIn("formatter_needs_classify", codes)

        # 关闭说话人归属：输出与归并都缺依赖。
        no_attribution = [RuleDraftItem(i.entry, i.enabled) for i in items]
        no_attribution[3].enabled = False
        codes = {c.code for c in validate_draft(no_attribution)}
        self.assertIn("formatter_needs_attribution", codes)
        self.assertIn("alias_needs_attribution", codes)

        # 标准化规则移到引号分类之后：改变文本长度会错位。
        late_norm = [RuleDraftItem(i.entry, i.enabled) for i in items]
        late_norm[0], late_norm[2] = late_norm[2], late_norm[0]
        codes = {c.code for c in validate_draft(late_norm)}
        self.assertIn("normalize_after_classify", codes)

        # 说话人归属移到引号分类之前。
        early_attr = [RuleDraftItem(i.entry, i.enabled) for i in items]
        early_attr[2], early_attr[3] = early_attr[3], early_attr[2]
        codes = {c.code for c in validate_draft(early_attr)}
        self.assertIn("classify_before_attribution", codes)

        # 说话人归属移到归并之后。
        late_attr = [RuleDraftItem(i.entry, i.enabled) for i in items]
        late_attr[3], late_attr[4] = late_attr[4], late_attr[3]
        codes = {c.code for c in validate_draft(late_attr)}
        self.assertIn("attribution_before_alias", codes)

        # 输出规则不在最后。
        early_formatter = [RuleDraftItem(i.entry, i.enabled) for i in items]
        early_formatter[4], early_formatter[5] = (
            early_formatter[5],
            early_formatter[4],
        )
        codes = {c.code for c in validate_draft(early_formatter)}
        self.assertIn("formatter_not_last", codes)

        # 关闭可选的标准化规则本身允许运行。
        no_norm = [RuleDraftItem(i.entry, i.enabled) for i in items]
        no_norm[0].enabled = False
        self.assertEqual(validate_draft(no_norm), [])

    def test_diagnose_novel_conflict_report_and_render(self) -> None:
        novel = self.tmp / "conflict.txt"
        novel.write_text(
            "他说所谓「自由」。\n“你好……”她说。\n「好」他说。\n",
            encoding="utf-8",
        )
        diagnosis = diagnose_novel(novel, config_path=self.rules_path)
        self.assertFalse(diagnosis.conflict_error)
        self.assertIsNotNone(diagnosis.conflicts)
        self.assertGreaterEqual(diagnosis.conflicts.conflict_total, 1)
        self.assertTrue(diagnosis.conflicts.groups)
        self.assertTrue(
            any(
                "short_quote" in group.alternative_kinds
                for group in diagnosis.conflicts.groups
            )
        )
        text = render_analysis_text(
            diagnosis,
            diagnosis.analysis,
            default_draft_items(),
            validate_draft(default_draft_items()),
        )
        self.assertIn("【格式体检】", text)
        self.assertIn("【文本级判定冲突（保守提示）】", text)
        self.assertIn("short_quote", text)
        self.assertIn("程序不会自动改优先级", text)

    def test_run_advanced_result_uses_draft_and_raises_on_conflict(self) -> None:
        before = self.rules_path.read_text(encoding="utf-8")
        items = default_draft_items()
        items[0].enabled = False  # 关闭引号标准化
        result = run_advanced_result(SAMPLE, items, config_path=self.rules_path)
        self.assertNotIn("引号标准化 ->", result.report)
        self.assertIn(
            "省略号标准化 -> 引号分类 -> 说话人归属 -> 说话人归并 -> Yovoice 格式输出",
            result.report,
        )
        self.assertEqual(self.rules_path.read_text(encoding="utf-8"), before)

        bad = [RuleDraftItem(i.entry, i.enabled) for i in items]
        bad[3].enabled = False
        with self.assertRaises(ValueError):
            run_advanced_result(SAMPLE, bad, config_path=self.rules_path)


if __name__ == "__main__":
    unittest.main()

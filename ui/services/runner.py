"""运行入口：UI 调用 ``run_pipeline_result(input_path)`` 获取报告与输出文本。"""

from __future__ import annotations

import pprint
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.io import read_text
from core.pipeline import Pipeline
from ui.services.paths import rules_config_path


@dataclass(frozen=True)
class PipelineResult:
    """一次管线运行的结果：可读报告、最终输出文本与输出编码。"""

    report: str
    output: str
    output_encoding: str


def _hits_text(hits: object) -> str:
    if not isinstance(hits, dict) or not hits:
        return "（无）"
    return "、".join(f"{key}×{value}" for key, value in hits.items())


def _inline(text: object) -> str:
    return " ".join(str(text).splitlines()).strip()


def run_pipeline_result(
    input_path: str | Path,
    config_path: str | Path | None = None,
    *,
    rule_entries: Sequence[str] | None = None,
    config_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    output_format_title: str | None = None,
) -> PipelineResult:
    """用最新配置运行一次管线，返回报告与最终输出文本。

    每次调用都从磁盘重新读取 rules.yaml 与词表，因此在其它页签保存后
    直接再运行即可生效，无需重启程序。``rule_entries`` / ``config_overrides``
    仅作用于本次运行，不会写回磁盘。
    """
    config = Path(config_path) if config_path is not None else rules_config_path()
    source = Path(input_path)
    pipeline = Pipeline.from_config(
        config,
        rule_entries=rule_entries,
        config_overrides=config_overrides,
    )
    text, input_encoding = read_text(source)
    output = pipeline.run(text)
    context = pipeline.context
    records = list(context.classifications)

    counts: dict[str, int] = {}
    rule_hits: dict[str, int] = {"standalone_line": 0, "line_start_quote": 0}
    for record in records:
        label = str(record.get("label", "?"))
        counts[label] = counts.get(label, 0) + 1
        rule = str(record.get("matched_rule", ""))
        base_rule = rule.split(":", 1)[0]
        if base_rule in rule_hits:
            rule_hits[base_rule] += 1

    chain = " -> ".join(rule.display_name for rule in pipeline.rules)
    title_by_name = {
        rule.name: rule.display_name for rule in pipeline.rules if rule.name
    }
    display_report = {
        title_by_name.get(key, key): value for key, value in context.report.items()
    }
    lines = [
        "运行报告",
        "=" * 60,
        f"输入文件   : {source}",
        f"输入编码   : {input_encoding}",
        f"输入字符数 : {len(text)}",
        f"输出字符数 : {len(output)}",
        f"规则配置   : {config}",
    ]
    if output_format_title:
        lines.append(f"输出格式   : {output_format_title}")
    lines.extend(
        [
            f"规则链     : {chain}",
            "",
            "分类计数",
            "-" * 60,
            f"total           : {len(records)}",
            f"dialogue        : {counts.get('dialogue', 0)}",
            f"special         : {counts.get('special', 0)}",
            f"unknown         : {counts.get('unknown', 0)}",
            f"standalone_line : {rule_hits['standalone_line']}",
            f"line_start_quote: {rule_hits['line_start_quote']}",
        ]
    )
    for label in sorted(k for k in counts if k not in ("dialogue", "special", "unknown")):
        lines.append(f"{label:<16}: {counts[label]}")
    if not records:
        lines.append("（未产生分类结果：quote_classify 可能已禁用或未注册）")

    quote_report = context.report.get("quote_classify")
    if isinstance(quote_report, dict):
        by_matched = quote_report.get("by_matched_rule", {})
        lines.extend(
            [
                "",
                "引号分类明细",
                "-" * 60,
                f"按匹配规则      : {_hits_text({k: v for k, v in by_matched.items() if v})}",
                f"言语动词命中    : {_hits_text(quote_report.get('speech_verb_hits'))}",
                f"误判排除命中    : {_hits_text(quote_report.get('speech_verb_excluded'))}",
                f"非对话触发词    : {_hits_text(quote_report.get('trigger_hits'))}",
                f"后置触发词      : {_hits_text(quote_report.get('post_quote_trigger_hits'))}",
                f"结构模板        : {_hits_text(quote_report.get('pattern_hits'))}",
                f"未闭合开引号    : {quote_report.get('unclosed_open', 0)}",
                f"孤儿闭引号      : {quote_report.get('orphan_close', 0)}",
            ]
        )
        unknown_items = quote_report.get("unknown_items", [])
        if isinstance(unknown_items, list) and unknown_items:
            lines.append(
                f"unknown 示例（共 {len(unknown_items)} + 省略 "
                f"{quote_report.get('unknown_omitted', 0)} 条）:"
            )
            for index, item in enumerate(unknown_items, start=1):
                lines.append(
                    f"  [{index}] “{_inline(item.get('content', ''))}”"
                    f" | 前: {_inline(item.get('context', ''))}"
                    f" | 后: {_inline(item.get('right', ''))}"
                )

    speaker_report = context.report.get("speaker_attribution")
    if isinstance(speaker_report, dict):
        by_rule = speaker_report.get("by_rule", {})
        lines.extend(
            [
                "",
                "说话人归属",
                "-" * 60,
                f"dialogue 总数   : {speaker_report.get('total_dialogue', 0)}",
            ]
        )
        for rule_name in (
            "explicit_name",
            "pronoun",
            "colon_subject",
            "colon_implied",
            "comma_subject",
            "post_quote",
            "narrative_subject",
            "fallback",
        ):
            lines.append(f"{rule_name:<16}: {by_rule.get(rule_name, 0)}")
        by_strategy = speaker_report.get("by_strategy")
        if isinstance(by_strategy, dict) and by_strategy:
            lines.append(f"细化策略命中    : {_hits_text(by_strategy)}")
        lines.append(
            f"说话人分布      : {_hits_text(speaker_report.get('speaker_counts'))}"
        )
        fallback_items = speaker_report.get("fallback_items", [])
        if isinstance(fallback_items, list) and fallback_items:
            lines.append(
                f"未归属示例（前 {len(fallback_items)} / 共 "
                f"{by_rule.get('fallback', 0)} 条）:"
            )
            for item in fallback_items:
                lines.append(
                    f"  “{_inline(item.get('content', ''))[:24]}”"
                    f" | 前: {_inline(item.get('previous', ''))[-24:]}"
                    f" | 后: {_inline(item.get('next', ''))[:24]}"
                )

    alias_report = context.report.get("speaker_alias")
    if isinstance(alias_report, dict) and alias_report.get("mapped_total"):
        lines.extend(
            [
                "",
                "说话人归并",
                "-" * 60,
                f"归并条数      : {alias_report.get('mapped_total', 0)}",
                f"分组 / 别名数 : {alias_report.get('groups', 0)} / {alias_report.get('aliases', 0)}",
            ]
        )
        for mapping, count in alias_report.get("by_alias", {}).items():
            lines.append(f"  {mapping:<28}: {count}")

    yovoice_report = context.report.get("yovoice_formatter")
    if isinstance(yovoice_report, dict):
        lines.extend(
            [
                "",
                "Yovoice 输出",
                "-" * 60,
                f"引号段总数      : {yovoice_report.get('total', 0)}",
                f"未映射 label 数 : {yovoice_report.get('unmapped_total', 0)}",
                f"未归属对话数    : {yovoice_report.get('dialogue_without_speaker', 0)}",
                f"输出行数        : {yovoice_report.get('lines', 0)}",
            ]
        )
        story_format = yovoice_report.get("story_format")
        if story_format == "script":
            lines.append("故事模式格式    : 剧本格式（旁白：内容 / 角色：台词）")
        elif story_format == "novel":
            lines.append("故事模式格式    : 引号小说格式（保留引号）")
        for label, count in yovoice_report.get("rendered_by_label", {}).items():
            lines.append(f"渲染 {label:<10}: {count}")
        inlined = yovoice_report.get("inlined_by_label")
        if isinstance(inlined, dict) and inlined:
            lines.append(f"内联替换        : {_hits_text(inlined)}")
        for warning in yovoice_report.get("warnings", []):
            lines.append(f"警告: {warning}")

    lines.extend(["", "规则报告", "-" * 60])
    if display_report:
        lines.append(pprint.pformat(display_report, sort_dicts=False, width=100))
    else:
        lines.append("（无）")
    return PipelineResult(
        report="\n".join(lines) + "\n",
        output=output,
        output_encoding=pipeline.output_encoding,
    )


def run_pipeline(
    input_path: str | Path,
    config_path: str | Path | None = None,
    *,
    rule_entries: Sequence[str] | None = None,
    config_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    output_format_title: str | None = None,
) -> str:
    """兼容旧调用：只返回可读报告字符串。"""
    return run_pipeline_result(
        input_path,
        config_path,
        rule_entries=rule_entries,
        config_overrides=config_overrides,
        output_format_title=output_format_title,
    ).report

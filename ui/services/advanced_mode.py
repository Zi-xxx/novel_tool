"""高级模式服务：格式体检、规则推荐、静态冲突校验与保守文本冲突提示。

本模块不写回 ``rules.yaml``，也不自动转换特殊格式；所有推荐都只是说明，
只有用户在界面上点击“采用”才会修改本次会话草稿的勾选。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.io import read_text
from core.pipeline import Pipeline
from core.rule_base import Context
from core.text.apostrophe import is_word_apostrophe
from core.text.quote_fragments import scan_quotes
from rules.ellipsis_normalize import EllipsisNormalizeRule
from rules.quote_conflict_scan import (
    QuoteConflictGroup,
    QuoteConflictReport,
    scan_quote_conflicts,
)
from rules.quote_normalize import QuoteNormalizeRule
from rules.speaker_attribution import (
    UNKNOWN_SPEAKER,
    SpeakerAttributionRule,
)
from rules.speaker_evidence.aggressive import SPEAKER_STRATEGY_KEYS
from special_formats.tools.colon_dialogue import ColonDialogueTool
from special_formats.tools.soft_wrap_join import SoftWrapJoinTool
from ui.services.output_formats import get_default_output_format
from ui.services.paths import rules_config_path
from ui.services.rule_catalog import RULE_CATALOG, rule_info
from ui.services.runner import PipelineResult, run_pipeline_result
from ui.services.strategy_catalog import (
    SPEAKER_STRATEGIES,
    SPEAKER_STRATEGY_DEFAULTS,
    SpeakerStrategyInfo,
)

_QUOTE_CHARS = frozenset("「」『』“”‘’\"'＂＇")
_QUOTE_STYLE_LABELS = {
    "corner": "直角引号「」/『』",
    "curly": "弯引号“”/‘’",
    "straight": "直引号 \"\" / ''",
}
_ELLIPSIS_RUN_RE = re.compile(r"[.…]+")
_LABEL_NAMES = {
    "dialogue": "对白（dialogue）",
    "special": "特殊用法（special）",
    "unknown": "未知（unknown）",
}
_RULE_RECOMMENDATION_BUTTON_KEYS = {
    "quote_normalize": "启用引号标准化",
    "ellipsis_normalize": "启用省略号标准化",
    "quote_classify": "启用引号分类",
    "speaker_attribution": "启用说话人归属",
}
_SPEAKER_PREFIX_ENTRIES = (
    "rules.quote_normalize:QuoteNormalizeRule",
    "rules.ellipsis_normalize:EllipsisNormalizeRule",
    "rules.quote_classify:QuoteClassifyRule",
)


@dataclass
class RuleDraftItem:
    """高级模式中的一条规则草稿（只存在本次页面会话里）。"""

    entry: str
    enabled: bool = True

    @property
    def title(self) -> str:
        info = rule_info(self.entry)
        return info.title if info is not None else self.entry

    @property
    def summary(self) -> str:
        info = rule_info(self.entry)
        return info.summary if info is not None else "未收录的规则条目"

    @property
    def required(self) -> bool:
        info = rule_info(self.entry)
        return bool(info and info.required)


def default_draft_items() -> list[RuleDraftItem]:
    """高级模式初始草稿：内置规则按默认情况全部勾选。"""
    return [RuleDraftItem(info.entry, info.default_enabled) for info in RULE_CATALOG]


@dataclass
class StrategyDraftItem:
    """高级模式中的一条说话人归属细化策略草稿（默认关闭，只存在本次会话）。"""

    key: str
    enabled: bool = False

    @property
    def info(self) -> SpeakerStrategyInfo | None:
        for info in SPEAKER_STRATEGIES:
            if info.key == self.key:
                return info
        return None

    @property
    def title(self) -> str:
        info = self.info
        return info.title if info is not None else self.key

    @property
    def summary(self) -> str:
        info = self.info
        return info.summary if info is not None else "未收录的细化策略"

    @property
    def tier(self) -> str:
        info = self.info
        return info.tier if info is not None else ""

    @property
    def risk(self) -> str:
        info = self.info
        return info.risk if info is not None else ""

    @property
    def label(self) -> str:
        info = self.info
        return info.label if info is not None else ""

    @property
    def detail(self) -> str:
        info = self.info
        return info.detail if info is not None else ""


def default_strategy_items() -> list[StrategyDraftItem]:
    """高级模式初始策略草稿：所有细化策略默认关闭。"""
    return [
        StrategyDraftItem(info.key, info.default_enabled)
        for info in SPEAKER_STRATEGIES
    ]


def strategy_config_overrides(
    strategies: Sequence[StrategyDraftItem],
) -> dict[str, bool]:
    """把策略草稿转成 ``speaker_attribution`` 的运行期配置覆盖。

    始终显式写出全部四个开关，避免用户在 ``rules.yaml`` 里手工改过的
    策略值泄漏进本次草稿；默认全部为 False。
    """
    overrides = {key: False for key in SPEAKER_STRATEGY_KEYS}
    for item in strategies:
        if item.key in overrides:
            overrides[item.key] = bool(item.enabled)
    return overrides


@dataclass(frozen=True)
class SpecialFormatHint:
    tool_id: str
    title: str
    message: str
    matched_count: int


@dataclass(frozen=True)
class RuleRecommendation:
    key: str
    title: str
    reason: str
    action: str  # "enable_rule"
    target: str


@dataclass(frozen=True)
class RecommendationState:
    recommendation: RuleRecommendation
    adopted: bool

    @property
    def button_text(self) -> str:
        if self.adopted:
            return f"已采用：{self.recommendation.title.removeprefix('启用')}"
        return f"采用：{self.recommendation.title}"


@dataclass(frozen=True)
class FormatAnalysis:
    char_count: int
    line_count: int
    quote_total: int
    unclosed_open: int
    orphan_close: int
    quote_style_counts: tuple[tuple[str, int], ...]
    quote_styles_mixed: bool
    quote_chars_not_target: int
    target_quote_style: str
    target_quote_label: str
    ellipsis_nonstandard: int
    target_ellipsis_text: str
    special_hints: tuple[SpecialFormatHint, ...]
    warnings: tuple[str, ...]
    recommendations: tuple[RuleRecommendation, ...]


@dataclass(frozen=True)
class StaticConflict:
    code: str
    message: str


@dataclass(frozen=True)
class StrategyExample:
    content: str
    before: str
    after: str
    matched_rule: str


@dataclass(frozen=True)
class StrategyEvaluation:
    """某条细化策略在本小说上“单独开启”相对保守基线的试算结果。"""

    strategy_id: str
    title: str
    tier: str
    risk: str
    summary: str
    hits: int
    examples: tuple[StrategyExample, ...] = ()
    error: str = ""


@dataclass(frozen=True)
class NovelDiagnosis:
    input_path: str
    input_encoding: str
    text_length: int
    analysis: FormatAnalysis
    conflicts: QuoteConflictReport | None
    conflict_error: str = ""
    strategy_evaluations: tuple[StrategyEvaluation, ...] = ()
    strategy_error: str = ""


def _quote_style_counts(text: str) -> tuple[tuple[str, int], ...]:
    corner = 0
    curly = 0
    straight = 0
    for index, ch in enumerate(text):
        if ch in "「」『』":
            corner += 1
        elif ch in "“”‘’":
            if ch == "’" and is_word_apostrophe(text, index):
                continue
            curly += 1
        elif ch in "\"'＂＇":
            if is_word_apostrophe(text, index):
                continue
            straight += 1
    counts = [
        (_QUOTE_STYLE_LABELS["corner"], corner),
        (_QUOTE_STYLE_LABELS["curly"], curly),
        (_QUOTE_STYLE_LABELS["straight"], straight),
    ]
    return tuple((label, count) for label, count in counts if count > 0)


def _quote_chars_not_target(text: str, target_style: str) -> int:
    allowed = (
        {"「", "」", "『", "』"}
        if target_style == "corner"
        else {"“", "”", "‘", "’"}
    )
    count = 0
    for index, ch in enumerate(text):
        if ch not in _QUOTE_CHARS:
            continue
        if is_word_apostrophe(text, index):
            continue
        if ch not in allowed:
            count += 1
    return count


def _ellipsis_nonstandard_count(text: str, options: Mapping[str, Any]) -> tuple[int, str]:
    form, min_dots = EllipsisNormalizeRule._options(options)
    target = "……" if form == "double" else "…"
    count = 0
    for match in _ELLIPSIS_RUN_RE.finditer(text):
        run = match.group(0)
        if "…" not in run and len(run) < min_dots:
            continue
        if run != target:
            count += 1
    return count, target


def _style_options(context: Context) -> tuple[str, dict[str, Any], dict[str, Any]]:
    quote_options = context.config.get("quote_normalize", {})
    if not isinstance(quote_options, Mapping):
        quote_options = {}
    ellipsis_options = context.config.get("ellipsis_normalize", {})
    if not isinstance(ellipsis_options, Mapping):
        ellipsis_options = {}
    target_style = QuoteNormalizeRule._style(quote_options)
    return target_style, dict(quote_options), dict(ellipsis_options)


def analyze_format(text: str, context: Context) -> FormatAnalysis:
    """读取文本与配置，生成格式事实、提醒和规则推荐（不修改草稿）。"""
    target_style, _quote_options, ellipsis_options = _style_options(context)
    scan = scan_quotes(text)
    style_counts = _quote_style_counts(text)
    quote_chars_not_target = _quote_chars_not_target(text, target_style)
    ellipsis_nonstandard, target_ellipsis = _ellipsis_nonstandard_count(
        text, ellipsis_options
    )

    special_hints: list[SpecialFormatHint] = []
    colon_preview = ColonDialogueTool().preview(text)
    if colon_preview.matched_count > 0:
        special_hints.append(
            SpecialFormatHint(
                tool_id=colon_preview.tool_id,
                title="行首冒号台词转引号",
                message=(
                    f"检测到 {colon_preview.matched_count} 行行首冒号台词，"
                    "可先用「特殊格式处理」转成标准引号。"
                ),
                matched_count=colon_preview.matched_count,
            )
        )
    soft_wrap_preview = SoftWrapJoinTool().preview(text)
    if soft_wrap_preview.matched_count > 0:
        special_hints.append(
            SpecialFormatHint(
                tool_id=soft_wrap_preview.tool_id,
                title="固定行宽软换行合并",
                message=(
                    f"检测到 {soft_wrap_preview.matched_count} 段固定行宽软换行，"
                    "可先用「特殊格式处理」合并成段落。"
                ),
                matched_count=soft_wrap_preview.matched_count,
            )
        )

    warnings: list[str] = []
    if scan.unclosed_open > 0 or scan.orphan_close > 0:
        warnings.append(
            f"引号配对异常：未闭合开引号 {scan.unclosed_open} 个、"
            f"孤立闭引号 {scan.orphan_close} 个。建议先人工检查或到「特殊格式处理」"
            "确认；高级模式不会自动改原文。"
        )
    if len(style_counts) >= 2:
        detail = "、".join(f"{label} {count} 个" for label, count in style_counts)
        warnings.append(
            f"检测到混合引号风格（{detail}）。引号标准化会按当前配置统一为"
            f"{_QUOTE_STYLE_LABELS[target_style]}；如果这不是你想要的风格，"
            "请修改 config/rules.yaml 的 quote_normalize.target_style 后重新分析。"
        )
    if not text.strip():
        warnings.append("文本内容为空或只有空白。")

    recommendations: list[RuleRecommendation] = []
    if quote_chars_not_target > 0:
        recommendations.append(
            RuleRecommendation(
                key="quote_normalize",
                title=_RULE_RECOMMENDATION_BUTTON_KEYS["quote_normalize"],
                reason=(
                    f"检测到 {quote_chars_not_target} 个引号字符与当前目标风格"
                    f"（{_QUOTE_STYLE_LABELS[target_style]}）不同；先统一引号，"
                    "后续分类和输出才不会被多种写法干扰。"
                ),
                action="enable_rule",
                target="rules.quote_normalize:QuoteNormalizeRule",
            )
        )
    if ellipsis_nonstandard > 0:
        recommendations.append(
            RuleRecommendation(
                key="ellipsis_normalize",
                title=_RULE_RECOMMENDATION_BUTTON_KEYS["ellipsis_normalize"],
                reason=(
                    f"检测到 {ellipsis_nonstandard} 处省略号写法与当前目标形式"
                    f"（{target_ellipsis}）不同；建议先统一省略号，让断句更稳定。"
                ),
                action="enable_rule",
                target="rules.ellipsis_normalize:EllipsisNormalizeRule",
            )
        )
    if scan.fragments:
        recommendations.append(
            RuleRecommendation(
                key="quote_classify",
                title=_RULE_RECOMMENDATION_BUTTON_KEYS["quote_classify"],
                reason=(
                    f"检测到 {len(scan.fragments)} 个引号片段，需要先判断哪些是对白、"
                    "哪些是特殊用法。"
                ),
                action="enable_rule",
                target="rules.quote_classify:QuoteClassifyRule",
            )
        )
        recommendations.append(
            RuleRecommendation(
                key="speaker_attribution",
                title=_RULE_RECOMMENDATION_BUTTON_KEYS["speaker_attribution"],
                reason=(
                    f"检测到 {len(scan.fragments)} 个引号片段，需要根据上下文判断"
                    "说话人；证据不足时会保守地保留未知。"
                ),
                action="enable_rule",
                target="rules.speaker_attribution:SpeakerAttributionRule",
            )
        )

    return FormatAnalysis(
        char_count=len(text),
        line_count=len(text.splitlines()),
        quote_total=len(scan.fragments),
        unclosed_open=scan.unclosed_open,
        orphan_close=scan.orphan_close,
        quote_style_counts=style_counts,
        quote_styles_mixed=len(style_counts) >= 2,
        quote_chars_not_target=quote_chars_not_target,
        target_quote_style=target_style,
        target_quote_label=_QUOTE_STYLE_LABELS[target_style],
        ellipsis_nonstandard=ellipsis_nonstandard,
        target_ellipsis_text=target_ellipsis,
        special_hints=tuple(special_hints),
        warnings=tuple(warnings),
        recommendations=tuple(recommendations),
    )


def recommendation_states(
    analysis: FormatAnalysis, items: Sequence[RuleDraftItem]
) -> list[RecommendationState]:
    """根据当前草稿勾选状态，给出每条推荐是否已采用。"""
    enabled_by_entry = {item.entry: item.enabled for item in items}
    states: list[RecommendationState] = []
    for recommendation in analysis.recommendations:
        adopted = bool(enabled_by_entry.get(recommendation.target, False))
        states.append(RecommendationState(recommendation, adopted))
    return states


def validate_draft(
    items: Sequence[RuleDraftItem],
    strategies: Sequence[StrategyDraftItem] = (),
) -> list[StaticConflict]:
    """静态硬冲突校验：缺依赖、顺序非法、输出规则缺失等。

    返回空列表表示可以按当前草稿运行；每条冲突都给出可操作的修正说明。
    """
    conflicts: list[StaticConflict] = []
    all_entries = [item.entry for item in items]
    enabled = [item.entry for item in items if item.enabled]
    position = {entry: index for index, entry in enumerate(enabled)}

    if not all_entries:
        return [StaticConflict("empty", "规则链为空，请至少启用「Yovoice 格式输出」。")]

    quote_norm = "rules.quote_normalize:QuoteNormalizeRule"
    ellipsis_norm = "rules.ellipsis_normalize:EllipsisNormalizeRule"
    quote_classify = "rules.quote_classify:QuoteClassifyRule"
    attribution = "rules.speaker_attribution:SpeakerAttributionRule"
    alias = "rules.speaker_alias:SpeakerAliasRule"
    formatter = "rules.yovoice_formatter:YovoiceFormatterRule"

    if formatter not in all_entries:
        conflicts.append(
            StaticConflict(
                "missing_formatter",
                "规则链缺少「Yovoice 格式输出」；当前输出格式必须保留它。",
            )
        )
    elif formatter not in enabled:
        conflicts.append(
            StaticConflict(
                "formatter_disabled",
                "当前输出格式是 YoVoice 故事模式，必须启用「Yovoice 格式输出」。",
            )
        )
    elif enabled[-1] != formatter:
        conflicts.append(
            StaticConflict(
                "formatter_not_last",
                "「Yovoice 格式输出」必须排在所有启用规则的最后一条。",
            )
        )

    if attribution in enabled and quote_classify not in enabled:
        conflicts.append(
            StaticConflict(
                "attribution_needs_classify",
                "「说话人归属」需要「引号分类」先生成对白清单，请启用引号分类或关闭说话人归属。",
            )
        )
    if formatter in enabled and quote_classify not in enabled:
        conflicts.append(
            StaticConflict(
                "formatter_needs_classify",
                "YoVoice 故事模式需要「引号分类」提供对白与旁白，请启用引号分类。",
            )
        )
    if formatter in enabled and attribution not in enabled:
        conflicts.append(
            StaticConflict(
                "formatter_needs_attribution",
                "YoVoice 故事模式需要「说话人归属」区分角色，请启用说话人归属。",
            )
        )
    if alias in enabled and attribution not in enabled:
        conflicts.append(
            StaticConflict(
                "alias_needs_attribution",
                "「说话人归并」需要「说话人归属」先生成说话人结果，请启用说话人归属或关闭说话人归并。",
            )
        )
    enabled_strategies = [item for item in strategies if item.enabled]
    if enabled_strategies and attribution not in enabled:
        titles = "、".join(f"「{item.title}」" for item in enabled_strategies)
        conflicts.append(
            StaticConflict(
                "strategy_needs_attribution",
                f"已启用说话人归属策略{titles}，但「说话人归属」规则没有启用；"
                "请启用说话人归属，或关闭这些细化策略。",
            )
        )

    if quote_norm in enabled and quote_classify in enabled:
        if position[quote_norm] > position[quote_classify]:
            conflicts.append(
                StaticConflict(
                    "normalize_after_classify",
                    "「引号标准化」会改变文本长度，必须排在「引号分类」之前，否则引号位置会错位。",
                )
            )
    if ellipsis_norm in enabled and quote_classify in enabled:
        if position[ellipsis_norm] > position[quote_classify]:
            conflicts.append(
                StaticConflict(
                    "normalize_after_classify",
                    "「省略号标准化」会改变文本长度，必须排在「引号分类」之前，否则引号位置会错位。",
                )
            )
    if quote_classify in enabled and attribution in enabled:
        if position[quote_classify] > position[attribution]:
            conflicts.append(
                StaticConflict(
                    "classify_before_attribution",
                    "「引号分类」必须排在「说话人归属」之前，否则归属规则拿不到对白列表。",
                )
            )
    if attribution in enabled and alias in enabled:
        if position[attribution] > position[alias]:
            conflicts.append(
                StaticConflict(
                    "attribution_before_alias",
                    "「说话人归属」必须排在「说话人归并」之前。",
                )
            )
    return conflicts


def enabled_entries(items: Sequence[RuleDraftItem]) -> tuple[str, ...]:
    return tuple(item.entry for item in items if item.enabled)


def _run_speaker_with_options(
    current_text: str,
    base_context: Context,
    attr_options: Mapping[str, Any],
) -> list[dict[str, Any]]:
    variant_config = dict(base_context.config)
    variant_config["speaker_attribution"] = dict(attr_options)
    variant_context = Context(
        config=variant_config,
        wordlists=base_context.wordlists,
        config_dir=base_context.config_dir,
    )
    variant_context.report = dict(base_context.report)
    variant_context.classifications = [
        dict(record) for record in base_context.classifications
    ]
    SpeakerAttributionRule().apply(current_text, variant_context)
    return [dict(item) for item in variant_context.speakers]


def evaluate_speaker_strategies(
    text: str,
    config_path: str | Path,
) -> tuple[tuple[StrategyEvaluation, ...], str]:
    """分别单独开启每条细化策略，试算相对保守基线的补全句数与示例。

    只跑一次前置规则（引号标准化 / 省略号标准化 / 引号分类），随后在内存里
    用不同策略开关重复运行说话人归属，避免为每条策略重跑整条管线。
    返回 ``(逐条策略试算结果, 错误信息)``；失败不阻塞格式体检。
    """
    try:
        path = Path(config_path)
        pipeline = Pipeline.from_config(
            path,
            rule_entries=_SPEAKER_PREFIX_ENTRIES,
            config_overrides={
                "speaker_attribution": dict(SPEAKER_STRATEGY_DEFAULTS)
            },
        )
        current = text
        context = pipeline.context
        for rule in pipeline.rules:
            current = rule.apply(current, context)

        config_attr = context.config.get("speaker_attribution", {})
        if not isinstance(config_attr, Mapping):
            raise ValueError("config.speaker_attribution 必须是映射")
        base_options = {
            **SPEAKER_STRATEGY_DEFAULTS,
            **{key: value for key, value in config_attr.items()},
        }
        # 保守基线：所有策略开关强制关闭。
        base_options = {**base_options, **SPEAKER_STRATEGY_DEFAULTS}
        baseline = _run_speaker_with_options(current, context, base_options)
        dialogue_records = [
            record
            for record in context.classifications
            if record.get("label") == "dialogue"
        ]
        evaluations: list[StrategyEvaluation] = []
        for info in SPEAKER_STRATEGIES:
            options = {**base_options, **SPEAKER_STRATEGY_DEFAULTS}
            options[info.key] = True
            try:
                variant = _run_speaker_with_options(current, context, options)
                hits = 0
                examples: list[StrategyExample] = []
                for index, (base_item, variant_item) in enumerate(
                    zip(baseline, variant, strict=False)
                ):
                    if base_item.get("matched_rule") != "fallback":
                        continue
                    after = variant_item.get("speaker")
                    if not isinstance(after, str) or after == UNKNOWN_SPEAKER:
                        continue
                    if (
                        variant_item.get("matched_rule") == "fallback"
                        and after == base_item.get("speaker")
                    ):
                        continue
                    hits += 1
                    if len(examples) < 2:
                        content = ""
                        if index < len(dialogue_records):
                            content = str(
                                dialogue_records[index].get("content", "")
                            )
                        examples.append(
                            StrategyExample(
                                content=content,
                                before=str(base_item.get("speaker", UNKNOWN_SPEAKER)),
                                after=after,
                                matched_rule=str(
                                    variant_item.get("matched_rule", "")
                                ),
                            )
                        )
                evaluations.append(
                    StrategyEvaluation(
                        strategy_id=info.key,
                        title=info.title,
                        tier=info.tier,
                        risk=info.risk,
                        summary=info.summary,
                        hits=hits,
                        examples=tuple(examples),
                    )
                )
            except Exception as exc:  # 单条策略试算失败不拖垮其它策略
                evaluations.append(
                    StrategyEvaluation(
                        strategy_id=info.key,
                        title=info.title,
                        tier=info.tier,
                        risk=info.risk,
                        summary=info.summary,
                        hits=0,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
        return tuple(evaluations), ""
    except Exception as exc:
        return (), f"{type(exc).__name__}: {exc}"


def diagnose_novel(
    input_path: str | Path,
    *,
    config_path: str | Path | None = None,
) -> NovelDiagnosis:
    """读取小说文件并完成格式体检、保守文本级冲突扫描与策略试算。"""
    source = Path(input_path)
    text, input_encoding = read_text(source)
    path = Path(config_path) if config_path is not None else rules_config_path()
    context = Pipeline.context_from_config(path)
    analysis = analyze_format(text, context)
    try:
        conflicts = scan_quote_conflicts(text, context)
        conflict_error = ""
    except Exception as exc:  # 配置/词表问题不应挡住格式体检展示
        conflicts = None
        conflict_error = f"{type(exc).__name__}: {exc}"
    strategy_evaluations, strategy_error = evaluate_speaker_strategies(text, path)
    return NovelDiagnosis(
        input_path=str(source),
        input_encoding=input_encoding,
        text_length=len(text),
        analysis=analysis,
        conflicts=conflicts,
        conflict_error=conflict_error,
        strategy_evaluations=strategy_evaluations,
        strategy_error=strategy_error,
    )


def run_advanced_result(
    input_path: str | Path,
    items: Sequence[RuleDraftItem],
    *,
    strategies: Sequence[StrategyDraftItem] = (),
    config_path: str | Path | None = None,
) -> PipelineResult:
    """按高级模式草稿运行；只覆盖本次规则链、输出格式与策略开关，不写回 YAML。"""
    conflicts = validate_draft(items, strategies)
    if conflicts:
        raise ValueError("；".join(conflict.message for conflict in conflicts))
    output_format = get_default_output_format()
    overrides: dict[str, dict[str, Any]] = {
        section: dict(values)
        for section, values in output_format.config_overrides.items()
    }
    speaker_overrides = overrides.setdefault("speaker_attribution", {})
    speaker_overrides.update(strategy_config_overrides(strategies))
    config = Path(config_path) if config_path is not None else rules_config_path()
    return run_pipeline_result(
        input_path,
        config,
        rule_entries=enabled_entries(items),
        config_overrides=overrides,
        output_format_title=output_format.title,
    )


def _inline(text: str, limit: int = 36) -> str:
    flat = " ".join(str(text).split())
    if len(flat) <= limit:
        return flat
    return flat[: max(0, limit - 1)] + "…"


def _render_conflict_examples(group: QuoteConflictGroup) -> list[str]:
    lines: list[str] = []
    for example in group.examples:
        alt = "、".join(example.alternative_rules)
        lines.append(
            f"    - “{_inline(example.content)}” | 前：{_inline(example.left, 18)}"
            f" | 后：{_inline(example.right, 18)}"
            f" | 当前：{example.current_rule}；另一方向证据：{alt}"
        )
    return lines


def render_analysis_text(
    diagnosis: NovelDiagnosis | None,
    analysis: FormatAnalysis | None,
    items: Sequence[RuleDraftItem],
    static_conflicts: Sequence[StaticConflict],
    *,
    strategies: Sequence[StrategyDraftItem] = (),
    error: str = "",
) -> str:
    """把体检结果、推荐、静态冲突和文本级冲突拼成只读文本面板内容。"""
    lines: list[str] = ["【格式体检】"]
    if error:
        lines.append(error)
    elif diagnosis is None or analysis is None:
        lines.append("请选择小说文件后点击「分析文件」。")
    else:
        lines.extend(
            [
                f"文件：{diagnosis.input_path}",
                f"编码：{diagnosis.input_encoding}    字符数：{diagnosis.text_length}    行数：{analysis.line_count}",
                (
                    f"引号片段：{analysis.quote_total} 个"
                    f"（未闭合开引号 {analysis.unclosed_open}，孤儿闭引号 {analysis.orphan_close}）"
                ),
                (
                    "引号风格："
                    + (
                        "、".join(f"{label} {count} 个" for label, count in analysis.quote_style_counts)
                        if analysis.quote_style_counts
                        else "未检测到"
                    )
                ),
                (
                    f"省略号：{analysis.ellipsis_nonstandard} 处与当前目标形式"
                    f"（{analysis.target_ellipsis_text}）不同"
                ),
            ]
        )
        if analysis.special_hints:
            lines.append("")
            lines.append("【特殊格式提示（只建议，不自动转换原文）】")
            for hint in analysis.special_hints:
                lines.append(f"- {hint.title}：{hint.message}")
        if analysis.warnings:
            lines.append("")
            lines.append("【需要注意】")
            for warning in analysis.warnings:
                lines.append(f"- {warning}")

        states = recommendation_states(analysis, items)
        lines.append("")
        lines.append("【推荐项（点击“采用”才会修改本次勾选）】")
        if states:
            for state in states:
                marker = "已采用" if state.adopted else "待采用"
                lines.append(
                    f"- [{marker}] {state.recommendation.title}：{state.recommendation.reason}"
                )
        else:
            lines.append("- 当前文件没有需要额外推荐的规则调整。")

    if strategies or (
        diagnosis is not None
        and (diagnosis.strategy_evaluations or diagnosis.strategy_error)
    ):
        lines.append("")
        lines.append("【说话人归属细化策略（默认关闭，单独开启试算）】")
        if diagnosis is None or analysis is None:
            lines.append("- 尚未分析小说。")
        elif diagnosis.strategy_error:
            lines.append(f"- 无法试算：{diagnosis.strategy_error}")
        elif not diagnosis.strategy_evaluations:
            lines.append("- 暂无可试算的细化策略。")
        else:
            adopted = {item.key: item.enabled for item in strategies}
            for result in diagnosis.strategy_evaluations:
                marker = "已启用" if adopted.get(result.strategy_id) else "未启用"
                if result.error:
                    lines.append(
                        f"- [{marker}] {result.title}（{result.tier} · {result.risk}）："
                        f"试算失败：{result.error}"
                    )
                    continue
                lines.append(
                    f"- [{marker}] {result.title}（{result.tier} · {result.risk}）："
                    f"单独开启可补 {result.hits} 句。{result.summary}"
                )
                for example in result.examples:
                    lines.append(
                        f"    示例：“{_inline(example.content)}” "
                        f"（{example.before} → {example.after}，{example.matched_rule}）"
                    )
            lines.append(
                "- 提示：以上是每条策略单独开启、相对全部关闭时的试算结果；"
                "多条同时开启可能叠加或互相影响，策略只接管原本为 [未知] 的对白。"
            )

    lines.append("")
    lines.append("【静态冲突（必须修正后才能按此方案运行）】")
    if static_conflicts:
        for conflict in static_conflicts:
            lines.append(f"- {conflict.message}")
    else:
        lines.append("- 无。")

    lines.append("")
    lines.append("【文本级判定冲突（保守提示）】")
    if diagnosis is None or analysis is None:
        lines.append("- 尚未分析小说。")
    elif diagnosis.conflict_error:
        lines.append(f"- 无法完成冲突扫描：{diagnosis.conflict_error}")
    elif diagnosis.conflicts is None:
        lines.append("- 暂无冲突扫描结果。")
    else:
        report = diagnosis.conflicts
        if not report.has_conflicts:
            lines.append(
                f"- 共扫描 {report.total_quotes} 个引号片段，未发现同时命中相反结论证据的情况。"
            )
        else:
            lines.append(
                f"- 共扫描 {report.total_quotes} 个引号片段，其中 {report.conflict_total} 个"
                "同时命中了方向相反的规则证据（下面按当前默认优先级分组展示）。"
            )
            for index, group in enumerate(report.groups, start=1):
                alt_kinds = "、".join(group.alternative_kinds)
                alt_examples = "、".join(group.alternative_rule_examples)
                lines.append(
                    f"{index}. 默认 {_LABEL_NAMES.get(group.current_label, group.current_label)}"
                    f"（{group.current_kind}） ↔ 另一方向 "
                    f"{_LABEL_NAMES.get(group.alternative_label, group.alternative_label)}"
                    f"（{alt_kinds}）：{group.count} 处"
                )
                lines.append(f"   另一方向证据示例：{alt_examples}")
                lines.extend(_render_conflict_examples(group))
            lines.append(
                "- 提示：程序不会自动改优先级；可调整词表、引号分类相关开关"
                "（如 post_speech_verb、comma_trailing_dialogue、adjacent_dialogue）"
                "或引号标准化目标后，再点「分析文件」查看变化。"
            )
    return "\n".join(lines) + "\n"

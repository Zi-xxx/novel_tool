"""界面使用内置规则目录与一句话简介。

高级模式和一键处理都按这里的稳定顺序编排规则，不读取 ``rules.yaml`` 中
可能被手工改过的 ``pipeline`` 启停/排序；规则参数和词表仍从配置文件读取。
``output_text`` 仅保留代码和旧配置兼容，不再出现在界面规则列表中。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RuleInfo:
    """一条面向用户的内置规则说明。"""

    entry: str
    rule_id: str
    title: str
    stage: str
    summary: str
    default_enabled: bool = True
    required: bool = False


RULE_CATALOG: tuple[RuleInfo, ...] = (
    RuleInfo(
        entry="rules.quote_normalize:QuoteNormalizeRule",
        rule_id="quote_normalize",
        title="引号标准化",
        stage="文本标准化",
        summary="把弯引号、直角引号、直引号统一成同一种引号风格。",
    ),
    RuleInfo(
        entry="rules.ellipsis_normalize:EllipsisNormalizeRule",
        rule_id="ellipsis_normalize",
        title="省略号标准化",
        stage="文本标准化",
        summary="把连续句点和单双省略号统一成标准形式。",
    ),
    RuleInfo(
        entry="rules.quote_classify:QuoteClassifyRule",
        rule_id="quote_classify",
        title="引号分类",
        stage="引号分类",
        summary="判断每个引号片段是对白、特殊用法，还是暂时无法确定。",
    ),
    RuleInfo(
        entry="rules.speaker_attribution:SpeakerAttributionRule",
        rule_id="speaker_attribution",
        title="说话人归属",
        stage="说话人归属",
        summary="根据上下文证据判断每句对白是谁说的；证据不足时保留未知。",
    ),
    RuleInfo(
        entry="rules.speaker_alias:SpeakerAliasRule",
        rule_id="speaker_alias",
        title="说话人归并",
        stage="说话人归属",
        summary="按别名表把同一角色的不同称呼合并成同一个名字。",
    ),
    RuleInfo(
        entry="rules.yovoice_formatter:YovoiceFormatterRule",
        rule_id="yovoice_formatter",
        title="Yovoice 格式输出",
        stage="输出格式",
        summary="按 YoVoice 故事模式输出「旁白：」与「角色：台词」文本。",
        required=True,
    ),
)

DEFAULT_RULE_ENTRIES: tuple[str, ...] = tuple(info.entry for info in RULE_CATALOG)
RULE_INFO_BY_ENTRY: dict[str, RuleInfo] = {
    info.entry: info for info in RULE_CATALOG
}


def rule_info(entry: str) -> RuleInfo | None:
    """按 ``模块路径:类名`` 查找内置规则说明；未知条目返回 ``None``。"""
    return RULE_INFO_BY_ENTRY.get(entry)


def default_rule_items() -> list[tuple[str, bool]]:
    """返回默认勾选状态：所有内置规则按默认启用（当前全部启用）。"""
    return [(info.entry, info.default_enabled) for info in RULE_CATALOG]

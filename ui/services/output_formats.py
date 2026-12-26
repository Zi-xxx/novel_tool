"""界面可选的输出格式预设。

界面目前只保留「YoVoice 故事模式」：旧版 ``tagged`` 标签模式经实测无法被
YoVoice 故事模式识别，不再作为界面选项；纯文本输出代码和配置继续保留以兼容
旧命令行/YAML 用法，但界面不提供。输出格式规则链与参数覆盖只在运行期生效，
不会改写 ``rules.yaml``。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ui.services.rule_catalog import DEFAULT_RULE_ENTRIES
from ui.services.strategy_catalog import SPEAKER_STRATEGY_DEFAULTS


@dataclass(frozen=True)
class OutputFormat:
    """一个输出格式预设：固定规则链 + 运行期配置覆盖。"""

    format_id: str
    title: str
    description: str
    rule_entries: tuple[str, ...]
    config_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)


YOVOICE_STORY_FORMAT_ID = "yovoice_story"
YOVOICE_STORY_FORMAT = OutputFormat(
    format_id=YOVOICE_STORY_FORMAT_ID,
    title="YoVoice 故事模式",
    description="输出「旁白：」与「角色：台词」文本，可直接导入 YoVoice 故事模式。",
    rule_entries=DEFAULT_RULE_ENTRIES,
    config_overrides={
        "yovoice_formatter": {"mode": "story"},
        "speaker_attribution": dict(SPEAKER_STRATEGY_DEFAULTS),
    },
)
OUTPUT_FORMATS: tuple[OutputFormat, ...] = (YOVOICE_STORY_FORMAT,)
DEFAULT_OUTPUT_FORMAT_ID = YOVOICE_STORY_FORMAT_ID


def list_output_formats() -> tuple[OutputFormat, ...]:
    """返回界面可选输出格式（当前仅 YoVoice 故事模式）。"""
    return OUTPUT_FORMATS


def get_output_format(format_id: str) -> OutputFormat:
    """按 id 取输出格式；不存在时抛出 ``ValueError``。"""
    for item in OUTPUT_FORMATS:
        if item.format_id == format_id:
            return item
    raise ValueError(f"未知输出格式: {format_id!r}")


def get_default_output_format() -> OutputFormat:
    return get_output_format(DEFAULT_OUTPUT_FORMAT_ID)


def output_format_titles() -> tuple[str, ...]:
    return tuple(item.title for item in OUTPUT_FORMATS)


def find_output_format_by_title(title: str) -> OutputFormat | None:
    for item in OUTPUT_FORMATS:
        if item.title == title:
            return item
    return None

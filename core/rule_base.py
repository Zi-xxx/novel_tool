"""核心抽象：规则基类与规则间共享的上下文。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar


@dataclass
class Context:
    """一次处理流程中规则共享的状态。

    config:    全部规则配置，按规则名分组；规则用 ``Rule.options(ctx)`` 取自己的部分。
    report:    结构化报告。规则可只写这里而不修改文本，后续规则也可读取。
    wordlists: 已加载的词表，名称 -> 词条列表。
    classifications: 分类结果列表。分类规则追加结构化条目而不改文本，每条含
                     ``start``、``end``、``content``、``context``、``label``、``matched_rule``。
    speakers:   说话人归属列表（每条 dialogue 分类一个），每条含 ``start``、``end``、
                ``speaker``、``matched_rule``；由 SpeakerAttribution 规则产出，
                供输出格式规则读取。
    """

    config: Mapping[str, Any] = field(default_factory=dict)
    report: dict[str, Any] = field(default_factory=dict)
    wordlists: dict[str, list[str]] = field(default_factory=dict)
    classifications: list[dict[str, Any]] = field(default_factory=list)
    speakers: list[dict[str, Any]] = field(default_factory=list)
    config_dir: Path | None = None  # rules.yaml 所在目录，供规则解析同目录配置文件


class Rule(ABC):
    """所有规则的基类。

    子类声明唯一的 ``name`` 并实现 ``apply``；可选声明 ``title`` 作为界面/报告中
    显示的中文名称（不填则回退到 ``name``）。新增规则不需要修改框架代码，
    只要在 YAML 的 ``pipeline`` 中写入 ``模块路径:类名`` 即可。
    """

    name: ClassVar[str] = ""
    title: ClassVar[str] = ""

    @property
    def display_name(self) -> str:
        """用户可读名称：优先中文 ``title``，否则内部 ``name`` / 类名。"""
        return self.title or self.name or type(self).__name__

    @abstractmethod
    def apply(self, text: str, ctx: Context) -> str:
        """处理文本并返回新文本；只写报告时原样返回 ``text``。"""

    def options(self, ctx: Context) -> Mapping[str, Any]:
        """取 ``ctx.config[self.name]``；未配置时返回空映射。"""
        if not self.name:
            raise ValueError(f"{type(self).__name__} 未声明 name")
        raw = ctx.config.get(self.name, {})
        if raw is None:
            return {}
        if not isinstance(raw, Mapping):
            raise ValueError(
                f"config.{self.name} 必须是映射，实际为 {type(raw).__name__}"
            )
        return raw

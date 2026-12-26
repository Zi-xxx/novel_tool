"""特殊格式小工具的公共接口与结果结构。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class FormatSample:
    """预览里的一条命中示例。"""

    line_number: int
    before: str
    after: str


@dataclass(frozen=True)
class FormatSkipped:
    """看起来像目标格式、但被工具保守跳过的行。"""

    line_number: int
    reason: str
    text: str


@dataclass(frozen=True)
class FormatPreview:
    """某个小工具对一篇文本的局部命中预览。"""

    tool_id: str
    total_lines: int
    matched_count: int
    skipped_count: int
    samples: tuple[FormatSample, ...]
    skipped_samples: tuple[FormatSkipped, ...]
    summary: str


@dataclass(frozen=True)
class FormatConversion:
    """一次转换的结果。"""

    tool_id: str
    text: str
    total_lines: int
    converted_count: int
    skipped_count: int
    skipped_samples: tuple[FormatSkipped, ...]
    changed: bool
    summary: str


class SpecialFormatTool(ABC):
    """单一职责的特殊格式转换器。

    实现约定：
    - 只做表示形式转换，不推断说话人，不改写语义；
    - ``preview`` 只读，不写文件；
    - ``convert`` 是纯函数，重复调用应幂等；
    - 不确定的行宁可跳过并在 ``FormatSkipped`` 说明原因，不要猜。
    """

    tool_id: str
    title: str
    summary: str
    notes: tuple[str, ...] = ()

    @abstractmethod
    def preview(self, text: str, *, sample_limit: int = 20) -> FormatPreview:
        """返回当前文本的命中数量和前几条转换前后示例。"""

    @abstractmethod
    def convert(self, text: str) -> FormatConversion:
        """把命中的特殊格式转换为标准格式文本。"""

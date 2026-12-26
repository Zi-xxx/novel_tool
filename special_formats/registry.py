"""特殊格式小工具清单。

新增小工具：在 ``tools/`` 下新增单一职责模块，并在这里追加到 ``_TOOL_TYPES``；
UI 会自动在“特殊格式处理”页列出，不需要改主流程和页面代码。
"""

from __future__ import annotations

from special_formats.base import SpecialFormatTool
from special_formats.tools.colon_dialogue import ColonDialogueTool
from special_formats.tools.soft_wrap_join import SoftWrapJoinTool

_TOOL_TYPES: tuple[type[SpecialFormatTool], ...] = (
    ColonDialogueTool,
    SoftWrapJoinTool,
)


def list_tools() -> tuple[SpecialFormatTool, ...]:
    """按登记顺序返回小工具实例。"""
    return tuple(tool_type() for tool_type in _TOOL_TYPES)


def get_tool(tool_id: str) -> SpecialFormatTool:
    """按 tool_id 取小工具；不存在时抛 ValueError。"""
    for tool in list_tools():
        if tool.tool_id == tool_id:
            return tool
    available = "、".join(tool.tool_id for tool in list_tools()) or "（无）"
    raise ValueError(f"未知特殊格式工具 {tool_id!r}；可用: {available}")

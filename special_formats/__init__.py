"""特殊格式处理工具箱。

主流程只处理标准小说文本；这里的每个小工具只负责把一种特殊格式转换成
标准格式，由用户在主流程之前手动选择、预览并另存。工具之间互不依赖，
新增工具只需实现 ``SpecialFormatTool`` 并在 ``registry`` 中登记。
"""

from special_formats.base import (
    FormatConversion,
    FormatPreview,
    FormatSample,
    FormatSkipped,
    SpecialFormatTool,
)
from special_formats.registry import get_tool, list_tools

__all__ = [
    "FormatConversion",
    "FormatPreview",
    "FormatSample",
    "FormatSkipped",
    "SpecialFormatTool",
    "get_tool",
    "list_tools",
]

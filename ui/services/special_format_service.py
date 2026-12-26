"""特殊格式处理服务：读文件、调用小工具、另存标准格式文件。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.io import read_text, write_text
from special_formats import FormatConversion, FormatPreview, get_tool


@dataclass(frozen=True)
class SpecialFormatFilePreview:
    """一篇文件在某个小工具下的预览结果。"""

    input_path: Path
    input_encoding: str
    preview: FormatPreview


@dataclass(frozen=True)
class SpecialFormatFileResult:
    """一次文件转换结果。"""

    input_path: Path
    output_path: Path
    input_encoding: str
    conversion: FormatConversion


def preview_special_format_file(
    input_path: str | Path,
    tool_id: str,
    *,
    sample_limit: int = 20,
) -> SpecialFormatFilePreview:
    """只读预览：不在主流程运行，也不写文件。"""
    source = Path(input_path)
    tool = get_tool(tool_id)
    text, encoding = read_text(source)
    preview = tool.preview(text, sample_limit=sample_limit)
    return SpecialFormatFilePreview(
        input_path=source,
        input_encoding=encoding,
        preview=preview,
    )


def convert_special_format_file(
    input_path: str | Path,
    output_path: str | Path,
    tool_id: str,
) -> SpecialFormatFileResult:
    """把输入文件转换成标准格式并写到新文件；禁止覆盖输入文件本身。"""
    source = Path(input_path)
    target = Path(output_path)
    if source.resolve() == target.resolve():
        raise ValueError("输出文件不能与输入文件相同，以免覆盖原文")
    tool = get_tool(tool_id)
    text, encoding = read_text(source)
    conversion = tool.convert(text)
    write_text(target, conversion.text, encoding=encoding)
    return SpecialFormatFileResult(
        input_path=source,
        output_path=target,
        input_encoding=encoding,
        conversion=conversion,
    )

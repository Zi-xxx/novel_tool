"""固定行宽软换行合并。

部分小说（如从论坛/文库抓取的文本）按固定字数折行，段落内部的回车只是排版
换行，并非语义换行。直接交给主流程会把每个折行单独当成一段，导致旁白被拦腰
截断并插入说话人标签。

本工具先判断文本是否符合固定行宽排版：只有检测到才合并段内软换行、保留段落间
空行；未检测到时原样返回。它只改排版，不推断说话人，也不改写任何文字。
"""

from __future__ import annotations

from collections import Counter

from special_formats.base import (
    FormatConversion,
    FormatPreview,
    FormatSample,
    SpecialFormatTool,
)

DEFAULT_MIN_LINE_LENGTH = 25
DEFAULT_TOLERANCE = 2
DEFAULT_MIN_DENSITY = 0.25
DEFAULT_MIN_LINES = 8

_PARAGRAPH_BREAK_MARK = " ↵ "


def wrap_metrics(
    text: str, *, tolerance: int = DEFAULT_TOLERANCE, min_line_length: int = DEFAULT_MIN_LINE_LENGTH
) -> tuple[int, int, int, float]:
    """返回 ``(非空行数, 众数行宽, 密集行数, 密集占比)``。

    行宽按去首尾空白后的字符数统计；「密集行」指长度不少于 ``min_line_length``
    且与众数行宽相差不超过 ``tolerance`` 的行。
    """
    lengths = [
        len(line.strip())
        for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if line.strip()
    ]
    if not lengths:
        return 0, 0, 0, 0.0
    modal_length, _ = Counter(lengths).most_common(1)[0]
    dense = sum(
        1
        for length in lengths
        if length >= min_line_length and abs(length - modal_length) <= tolerance
    )
    return len(lengths), modal_length, dense, dense / len(lengths)


def is_fixed_width_wrap(
    text: str,
    *,
    min_line_length: int = DEFAULT_MIN_LINE_LENGTH,
    tolerance: int = DEFAULT_TOLERANCE,
    min_density: float = DEFAULT_MIN_DENSITY,
    min_lines: int = DEFAULT_MIN_LINES,
) -> bool:
    """判断文本是否采用固定行宽软换行排版。

    同时要求众数行宽不小于 ``min_line_length``、密集行占比不低于 ``min_density``，
    且密集行数量至少为 ``min_lines``，避免短文本或正常逐行排版被误判。
    """
    total, modal_length, dense, density = wrap_metrics(
        text, tolerance=tolerance, min_line_length=min_line_length
    )
    return (
        total >= min_lines
        and modal_length >= min_line_length
        and dense >= min_lines
        and density >= min_density
    )


def join_soft_wraps(text: str) -> tuple[str, int]:
    """把每个段落内的软换行合并为一行，保留段落间空行。

    返回 ``(新文本, 删除的软换行数)``。段内各行直接拼接（中文无词边界），
    行首全角缩进随 ``strip()`` 去除；段落间空行按原数量保留；输出统一使用 LF。
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    buf = ""
    removed = 0
    for raw in normalized.split("\n"):
        line = raw.strip()
        if not line:
            if buf:
                out.append(buf)
                buf = ""
            out.append("")
            continue
        if buf:
            removed += 1
        buf += line
    if buf:
        out.append(buf)
    return "\n".join(out), removed


def _merged_paragraphs(text: str) -> list[tuple[int, str, str]]:
    """返回可合并段落的 ``(起始行号, 合并前示例, 合并后文本)``，行号从 1 开始。"""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs: list[tuple[int, str, str]] = []
    start_line = 0
    lines: list[str] = []

    def flush() -> None:
        nonlocal start_line, lines
        if len(lines) > 1:
            paragraphs.append(
                (
                    start_line,
                    _PARAGRAPH_BREAK_MARK.join(lines),
                    "".join(lines),
                )
            )
        start_line = 0
        lines = []

    for line_number, raw in enumerate(normalized.split("\n"), start=1):
        line = raw.strip()
        if not line:
            flush()
            continue
        if not lines:
            start_line = line_number
        lines.append(line)
    flush()
    return paragraphs


class SoftWrapJoinTool(SpecialFormatTool):
    """把固定行宽折行的段落合并成一行。"""

    tool_id = "soft-wrap-join"
    title = "固定行宽软换行合并"
    summary = "识别按固定行宽折行的文本，把每个段落内的软换行合并成一行。"
    notes = (
        (
            "只处理固定行宽排版（默认众数行宽至少 25 字、接近众数行宽的行占比至少 25%、"
            "密集行至少 8 行）；未检测到时不会命中。"
        ),
        "合并时去掉段内换行和行首缩进，保留段落间空行；输出统一使用 LF 换行。",
        "只改排版，不推断说话人；转换结果请另存为新文件。",
    )

    def __init__(
        self,
        *,
        min_line_length: int = DEFAULT_MIN_LINE_LENGTH,
        tolerance: int = DEFAULT_TOLERANCE,
        min_density: float = DEFAULT_MIN_DENSITY,
        min_lines: int = DEFAULT_MIN_LINES,
    ) -> None:
        if min_line_length < 2:
            raise ValueError("min_line_length 必须 >= 2")
        if tolerance < 0:
            raise ValueError("tolerance 必须 >= 0")
        if not 0 < min_density <= 1:
            raise ValueError("min_density 必须在 (0, 1] 之间")
        if min_lines < 1:
            raise ValueError("min_lines 必须 >= 1")
        self.min_line_length = min_line_length
        self.tolerance = tolerance
        self.min_density = min_density
        self.min_lines = min_lines

    def _analyze(self, text: str) -> tuple[bool, int, float, list[tuple[int, str, str]], str, int]:
        detected = is_fixed_width_wrap(
            text,
            min_line_length=self.min_line_length,
            tolerance=self.tolerance,
            min_density=self.min_density,
            min_lines=self.min_lines,
        )
        _total, modal_length, _dense, density = wrap_metrics(
            text, tolerance=self.tolerance, min_line_length=self.min_line_length
        )
        if not detected:
            return False, modal_length, density, [], text, 0
        paragraphs = _merged_paragraphs(text)
        output, removed = join_soft_wraps(text)
        return True, modal_length, density, paragraphs, output, removed

    def preview(self, text: str, *, sample_limit: int = 20) -> FormatPreview:
        detected, modal_length, density, paragraphs, _output, removed = self._analyze(text)
        total_lines = len(text.splitlines())
        limit = max(0, sample_limit)
        samples = tuple(
            FormatSample(line_number=number, before=before, after=after)
            for number, before, after in paragraphs[:limit]
        )
        if not detected:
            summary = (
                f"共 {total_lines} 行：未检测到固定行宽排版"
                f"（众数行宽 {modal_length} 字，密集行占比 {density:.3f}），不会改动"
            )
        elif not paragraphs:
            summary = (
                f"共 {total_lines} 行：检测到固定行宽 {modal_length} 字"
                f"（密集行占比 {density:.3f}），但没有可合并的段内折行"
            )
        else:
            summary = (
                f"共 {total_lines} 行：检测到固定行宽 {modal_length} 字"
                f"（密集行占比 {density:.3f}），可合并 {len(paragraphs)} 段、"
                f"删除 {removed} 处软换行"
            )
        return FormatPreview(
            tool_id=self.tool_id,
            total_lines=total_lines,
            matched_count=len(paragraphs),
            skipped_count=0,
            samples=samples,
            skipped_samples=(),
            summary=summary,
        )

    def convert(self, text: str) -> FormatConversion:
        detected, modal_length, density, paragraphs, output, removed = self._analyze(text)
        total_lines = len(text.splitlines())
        if not detected:
            summary = (
                f"未检测到固定行宽排版（众数行宽 {modal_length} 字，"
                f"密集行占比 {density:.3f}），文本未改动"
            )
        elif not paragraphs:
            summary = (
                f"检测到固定行宽 {modal_length} 字，但没有可合并的段内折行，"
                "文本未改动"
            )
        else:
            summary = f"已合并 {len(paragraphs)} 段，删除 {removed} 处软换行"
        return FormatConversion(
            tool_id=self.tool_id,
            text=output,
            total_lines=total_lines,
            converted_count=len(paragraphs),
            skipped_count=0,
            skipped_samples=(),
            changed=output != text,
            summary=summary,
        )

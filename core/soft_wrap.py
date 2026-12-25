"""固定行宽软换行的检测与合并纯逻辑。

部分小说（如从论坛/文库抓取的文本）按固定字数折行，段落内部的回车只是排版
换行，并非语义换行。逐行渲染时会在句中插入多余的 ``[旁白]`` 标签。本模块提供
「检测固定行宽排版 + 段落内软换行合并」的纯函数，供规则调用与单测使用。
"""

from __future__ import annotations

from collections import Counter


def wrap_metrics(
    text: str, *, tolerance: int = 2, min_line_length: int = 25
) -> tuple[int, int, int, float]:
    """返回 ``(非空行数, 众数行宽, 密集行数, 密集占比)``。

    行宽按去首尾空白后的字符数统计；「密集行」指长度不少于 ``min_line_length``
    且与众数行宽相差不超过 ``tolerance`` 的行。
    """
    lengths = [
        len(line.strip()) for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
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
    min_line_length: int = 25,
    tolerance: int = 2,
    min_density: float = 0.25,
    min_lines: int = 8,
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
    行首全角缩进随 ``strip()`` 去除；段落间空行按原数量保留。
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

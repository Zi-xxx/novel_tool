"""归属上下文的文本窗口工具：段落边界、引号内部打码与共享字符集。"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

# 引号字符（判断片段/叙述是否以引号开头用）。
_OPEN_QUOTE_CHARS = frozenset("“「『\"'＂＇")
# 冒号前叙述句的常见开头状语：跳过它们后再找主语。
_LEADING_FILLERS_RE = re.compile(
    r"^(?:(?:说到这里|说着|说完|随后|接着|然后|这时|此时|此刻|只见|于是|终于"
    r"|半晌|片刻)[，,]?\s*)+"
)
# 段落边界：空行（归属上下文遇之即截断；单换行可能是硬折行，不视为边界）。
_PARAGRAPH_BREAK_RE = re.compile(r"\r?\n[ \t\u3000]*\r?\n")
# 闭引号后紧邻处是否直接是空行（允许定界符与换行之间夹空白）。
_LEADING_PARAGRAPH_BREAK_RE = re.compile(
    r"[ \t\u3000]*\r?\n[ \t\u3000]*\r?\n"
)


def _paragraph_before(text: str, pos: int, max_chars: int) -> str:
    """返回 ``text[:pos]`` 中最后一个空行段落边界之后的部分，最多取末尾 ``max_chars`` 个字符。

    只在 ``pos - max_chars`` 附近回看，避免对每个引号都切片整段前缀。
    """
    if max_chars <= 0:
        return ""
    scan_start = max(0, pos - max_chars - 8)
    last_end: int | None = None
    for match in _PARAGRAPH_BREAK_RE.finditer(text, scan_start, pos):
        last_end = match.end()
    if last_end is None:
        return text[max(0, pos - max_chars):pos]
    return text[last_end:pos][-max_chars:]


def _mask_quote_interiors(
    text: str, classifications: Iterable[Mapping[str, Any]]
) -> str:
    """把所有引号片段内部替换为空格（保留定界符与换行，偏移不变）。

    归属只应消费叙述文字：别人对白里的“你/我”、被引用的“唐妩说……”、
    标题/所谓内容中的名字，都不能当作当前台词的说话人线索。
    """
    chars = list(text)
    length = len(chars)
    for record in classifications:
        start = record.get("start")
        end = record.get("end")
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
        ):
            continue
        inner_start = max(0, start + 1)
        inner_end = min(length, end - 1)
        for index in range(inner_start, inner_end):
            if chars[index] not in "\r\n":
                chars[index] = " "
    return "".join(chars)

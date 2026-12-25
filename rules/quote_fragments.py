"""引号片段扫描：方向性引号用 LIFO 栈配对，直引号沿用逐行正则。

为什么不用一条贪婪正则：``「(?:「[^」]*」|[^「」])*」`` 这类“最外层优先”的写法，
一旦某个开引号没有自己的闭引号，就会一路向后借一个 ``」`` 当闭合，把中间若干段
正文与好几对正常引号全吞成一条“台词”（syn_06 的 359 字片段、sample_14 的 104 字
片段都是这个成因）。栈配对的规则是“闭引号只配最近的同族未闭合开引号”：
配不到开引号的闭引号记为孤儿，始终配不到闭引号的开引号记为未闭合，
两者都不会再拉后面的引号垫背。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 四族有方向的引号：只有同族才互相配对（「」/『』/“”/‘’）。
_OPEN_QUOTES = {"「": "「」", "『": "『』", "“": "“”", "‘": "‘’"}
_CLOSE_QUOTES = {"」": "「」", "』": "『』", "”": "“”", "’": "‘’"}
_DIRECTIONAL_RE = re.compile(r"[「」『』“”‘’]")
# 直引号（开闭同形）：原正则已限定在同一行内配对，原样沿用。
_STRAIGHT_RE = re.compile(
    r'"[^"\n]*"'
    r"|＂[^＂\n]*＂"
    r"|(?<![A-Za-z0-9])'(?:[^'\n]|(?<=[A-Za-z0-9])'(?=[A-Za-z0-9]))*'(?![A-Za-z0-9])"
    r"|＇[^＇\n]*＇"
)


@dataclass(frozen=True)
class QuoteScan:
    """一次引号扫描的结果。

    ``fragments``：已闭合片段 ``(start, end)`` 的半开区间，含首尾引号，按偏移
    升序且互不重叠；被外层片段包住的内层嵌套不单独列出（仍算外层一个片段）。
    ``unclosed_open``：没配上闭引号的同族开引号个数；已被某个外层片段包住的
    不计（那属于片段内部的嵌套内容）。
    ``orphan_close``：找不到同族开引号的闭引号个数。
    """

    fragments: tuple[tuple[int, int], ...]
    unclosed_open: int = 0
    orphan_close: int = 0


def _is_word_apostrophe(text: str, index: int) -> bool:
    """ASCII 字母/数字之间的 ``’`` 视为撇号（Don't / John's），不当闭引号。

    与 ``rules.quote_normalize._is_word_apostrophe`` 同一判定。
    """
    if index <= 0 or index + 1 >= len(text):
        return False
    prev_ch, next_ch = text[index - 1], text[index + 1]
    return (
        prev_ch.isascii()
        and prev_ch.isalnum()
        and next_ch.isascii()
        and next_ch.isalnum()
    )


def scan_quotes(text: str) -> QuoteScan:
    """扫描文本，返回已闭合引号片段以及未闭合开引号 / 孤儿闭引号的计数。"""
    stack: list[tuple[str, int]] = []
    pairs: list[tuple[int, int]] = []
    unclosed: list[int] = []
    orphan_close = 0

    for match in _DIRECTIONAL_RE.finditer(text):
        ch = match.group(0)
        index = match.start()
        family = _OPEN_QUOTES.get(ch)
        if family is not None:
            stack.append((family, index))
            continue
        if ch == "’" and _is_word_apostrophe(text, index):
            continue
        family = _CLOSE_QUOTES[ch]
        position = -1
        for depth in range(len(stack) - 1, -1, -1):
            if stack[depth][0] == family:
                position = depth
                break
        if position < 0:
            orphan_close += 1
            continue
        # 同族开引号上方压着别的族的未闭合开引号：它们是错误恢复的牺牲品，记未闭合。
        for _other_family, open_index in stack[position + 1:]:
            unclosed.append(open_index)
        pairs.append((stack[position][1], index + 1))
        del stack[position:]

    unclosed.extend(open_index for _family, open_index in stack)

    # 只保留最外层片段：被已保留片段完整包住的内层对不单独成条。
    pairs.sort(key=lambda span: (span[0], -span[1]))
    kept: list[tuple[int, int]] = []
    for start, end in pairs:
        if kept and start >= kept[-1][0] and end <= kept[-1][1]:
            continue
        kept.append((start, end))

    fragments = list(kept)
    for match in _STRAIGHT_RE.finditer(text):
        start, end = match.span()
        if any(
            start < other_end and other_start < end
            for other_start, other_end in fragments
        ):
            continue
        fragments.append((start, end))
    fragments.sort()

    unclosed_open = sum(
        1
        for open_index in unclosed
        if not any(start <= open_index < end for start, end in kept)
    )
    return QuoteScan(tuple(fragments), unclosed_open, orphan_close)


def iter_quote_fragments(text: str) -> list[tuple[int, int]]:
    """只返回已闭合片段的偏移列表（引号候选扫描等只读场景使用）。"""
    return list(scan_quotes(text).fragments)
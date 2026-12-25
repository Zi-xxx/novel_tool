"""撇号判定：ASCII 字母/数字之间的直引号 ``'`` 或弯引号 ``’`` 视为撇号。"""

from __future__ import annotations


def is_word_apostrophe(text: str, index: int) -> bool:
    """``text[index]`` 是 ``'`` 或 ``’`` 且夹在 ASCII 字母/数字之间时视为撇号。

    例如 ``Don't``、``John's`` 中的引号属于单词内部，引号标准化与引号配对都应
    原样保留、不当引号处理。
    """
    if index <= 0 or index + 1 >= len(text):
        return False
    if text[index] not in ("'", "’"):
        return False
    prev_ch, next_ch = text[index - 1], text[index + 1]
    return (
        prev_ch.isascii()
        and prev_ch.isalnum()
        and next_ch.isascii()
        and next_ch.isalnum()
    )

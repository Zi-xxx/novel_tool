"""引号变体标准化规则。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from core.rule_base import Context, Rule


# 目标风格 -> {引号类别: (开引号, 闭引号)}
_TARGETS: dict[str, dict[str, tuple[str, str]]] = {
    "corner": {"double": ("「", "」"), "single": ("『", "』")},
    "curly": {"double": ("“", "”"), "single": ("‘", "’")},
}

# 源字符 -> (引号类别, 角色)；straight 表示开闭同形，需要按出现次序配对。
_SOURCE: dict[str, tuple[str, str]] = {
    "“": ("double", "open"),
    "”": ("double", "close"),
    "「": ("double", "open"),
    "」": ("double", "close"),
    "‘": ("single", "open"),
    "’": ("single", "close"),
    "『": ("single", "open"),
    "』": ("single", "close"),
    '"': ("double", "straight"),
    "＂": ("double", "straight"),
    "'": ("single", "straight"),
    "＇": ("single", "straight"),
}


def _is_word_apostrophe(text: str, index: int) -> bool:
    """ASCII 字母/数字之间的 ``'`` 或 ``’`` 视为撇号（如 Don't、John's），不当引号。"""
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


class QuoteNormalizeRule(Rule):
    """把成对的引号变体转换为统一风格。

    配置（``config.quote_normalize``）：
      target_style: ``corner``（默认，双引号「」、单引号『』）
                    或 ``curly``（双引号“”、单引号‘’）。

    设计取舍：
    - 有方向的中英文引号按原方向映射，不做配对改写，因此可与正文中的括号共存。
    - 同形的直引号 ``"`` / ``＂`` / ``'`` / ``＇`` 按出现次序交替作为开、闭引号；
      如果某个字符出现奇数次，则全部保留原样并记入报告的 ``unbalanced``，避免一个
      落单引号把后文全部翻转。
    - 英文撇号（ASCII 字母/数字之间的 ``'`` 或 ``’``，如 It's、Don't）不当作引号，
      原样保留也不计入统计；因此 ``'Don't go.'`` 这类英文单引号对话可正常转换。
    - 无论是否改动了文本，都会把统计写入 ``ctx.report["quote_normalize"]``。
    """

    name = "quote_normalize"
    title = "引号标准化"

    def apply(self, text: str, ctx: Context) -> str:
        style = self._style(self.options(ctx))
        target = _TARGETS[style]

        straight_counts = Counter(
            ch
            for index, ch in enumerate(text)
            if _SOURCE.get(ch, ("", ""))[1] == "straight"
            and not _is_word_apostrophe(text, index)
        )
        # 只有出现偶数次的同形引号才参与转换；状态记录“当前是否处于开引号内”。
        straight_open = {
            ch: False for ch, count in straight_counts.items() if count % 2 == 0
        }

        converted: Counter[str] = Counter()
        output: list[str] = []
        for index, ch in enumerate(text):
            if _is_word_apostrophe(text, index):
                output.append(ch)
                continue
            kind, role = _SOURCE.get(ch, ("", ""))
            if role == "open":
                replacement = target[kind][0]
            elif role == "close":
                replacement = target[kind][1]
            elif role == "straight" and ch in straight_open:
                index_in_quote = 1 if straight_open[ch] else 0
                replacement = target[kind][index_in_quote]
                straight_open[ch] = not straight_open[ch]
            else:
                output.append(ch)
                continue

            if replacement != ch:
                converted[ch] += 1
            output.append(replacement)

        ctx.report[self.name] = {
            "target_style": style,
            "converted": sum(converted.values()),
            "by_source": dict(sorted(converted.items())),
            "unbalanced": {
                ch: count
                for ch, count in sorted(straight_counts.items())
                if count % 2
            },
        }
        return "".join(output)

    @staticmethod
    def _style(options: Mapping[str, Any]) -> str:
        style = options.get("target_style", "corner")
        if not isinstance(style, str) or style not in _TARGETS:
            allowed = "、".join(_TARGETS)
            raise ValueError(
                f"config.quote_normalize.target_style 必须是 {allowed}，实际为 {style!r}"
            )
        return style

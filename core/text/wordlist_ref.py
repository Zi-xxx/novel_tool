"""词表引用解析：把规则配置里的词表键名解析为 ``ctx.wordlists`` 中的词条列表。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.rule_base import Context


def resolve_wordlist(
    options: Mapping[str, Any],
    option_name: str,
    ctx: Context,
    *,
    owner: str,
) -> list[str]:
    """读取必填词表引用（``options[option_name]`` 为 ``ctx.wordlists`` 的键名）。

    ``owner`` 是报错文案中的配置位置前缀（如 ``config.quote_classify``），
    便于用户直接定位到 rules.yaml 里对应的规则配置段。
    """
    reference = options.get(option_name)
    if not isinstance(reference, str) or not reference:
        raise ValueError(
            f"{owner}.{option_name} 必须配置为 wordlists 中的词表名"
        )
    if reference not in ctx.wordlists:
        available = "、".join(ctx.wordlists) or "（无）"
        raise ValueError(
            f"{owner}.{option_name} 引用了未加载的词表 {reference!r}；"
            f"可用词表: {available}"
        )
    return ctx.wordlists[reference]

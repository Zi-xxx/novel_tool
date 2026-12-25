"""言语动词词表的共享工具：形式派生、误判排除与命中定位。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from core.rule_base import Context


def speech_forms(cores: Iterable[str]) -> list[str]:
    """核心词展开为可匹配形式：核心词本身 + ``核心词道``（已以“道”结尾则不再追加）。

    返回按长度降序排列并去重的列表，便于同位置优先匹配更长的形式。
    """
    forms: list[str] = []
    seen: set[str] = set()
    for core in cores:
        if not core:
            continue
        candidates = (core,) if core.endswith("道") else (core, core + "道")
        for form in candidates:
            if form not in seen:
                seen.add(form)
                forms.append(form)
    forms.sort(key=len, reverse=True)
    return forms


def resolve_exclusions(
    options: Mapping[str, Any],
    option_name: str,
    ctx: Context,
) -> list[str]:
    """读取可选的误判排除短语词表；未配置时返回空列表。"""
    reference = options.get(option_name)
    if reference is None:
        return []
    if not isinstance(reference, str) or not reference:
        raise ValueError(
            f"{option_name} 必须配置为 wordlists 中的词表名"
        )
    if reference not in ctx.wordlists:
        available = "、".join(ctx.wordlists) or "（无）"
        raise ValueError(
            f"{option_name} 引用了未加载的词表 {reference!r}；可用词表: {available}"
        )
    return [phrase for phrase in ctx.wordlists[reference] if phrase]


def exclusion_spans(
    text: str, exclusions: Iterable[str]
) -> list[tuple[int, int, str]]:
    """返回排除短语在 ``text`` 中的全部出现区间 ``(start, end, phrase)``。"""
    spans: list[tuple[int, int, str]] = []
    for phrase in exclusions:
        if not phrase:
            continue
        start = 0
        while True:
            index = text.find(phrase, start)
            if index == -1:
                break
            spans.append((index, index + len(phrase), phrase))
            start = index + 1
    return spans


def _is_excluded(
    start: int, end: int, spans: list[tuple[int, int, str]]
) -> bool:
    return any(s <= start and end <= e for s, e, _ in spans)


def find_speech_hit(
    text: str,
    forms: Iterable[str],
    exclusions: Iterable[str] = (),
) -> tuple[int, int, str] | None:
    """在 ``text`` 中找离末尾最近（即离引号最近）且未被排除的言语动词命中。

    返回 ``(start, end, form)``；同位置优先更长形式。排除短语覆盖的命中被忽略，
    例如 ``呐喊`` 中的 ``喊``、``喝了一口柠檬水`` 中的 ``喝``。
    """
    spans = exclusion_spans(text, exclusions)
    best: tuple[int, int, str] | None = None
    for form in forms:
        if not form:
            continue
        start = 0
        while True:
            index = text.find(form, start)
            if index == -1:
                break
            end = index + len(form)
            if not _is_excluded(index, end, spans):
                # 先比结束位置（离引号越近越好），结束位置相同优先更长形式：
                # “低声道”应压过其内部的“道”，而不是被更靠右的“道”截胡。
                if best is None or (end, len(form)) > (best[1], len(best[2])):
                    best = (index, end, form)
            start = index + 1
    return best


def excluded_hit_counts(
    text: str,
    forms: Iterable[str],
    exclusions: Iterable[str],
) -> dict[str, int]:
    """统计被排除短语覆盖的言语动词命中次数（键为排除短语）。

    仅当排除短语区间内确实包含某个言语动词形式时才计数，避免无关短语进入报告。
    """
    form_list = [form for form in forms if form]
    candidates = []
    for start, end, phrase in exclusion_spans(text, exclusions):
        fragment = text[start:end]
        if any(form in fragment for form in form_list):
            candidates.append((start, end, phrase))
    # 同一处命中可能被多个短语覆盖（“喝了一口”同时含“喝了”），只记最长/最具体的。
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    selected: list[tuple[int, int, str]] = []
    for start, end, phrase in candidates:
        if any(s <= start and end <= e for s, e, _ in selected):
            continue
        selected.append((start, end, phrase))
    counts: dict[str, int] = {}
    for _start, _end, phrase in selected:
        counts[phrase] = counts.get(phrase, 0) + 1
    return counts

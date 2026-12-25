"""引号候选扫描：列出书中所有引号片段，供人工勾选加入非对话引号词表。

只读文本，不修改任何文件。扫描结果自动排除已在 ``non_dialogue_quotes`` 中的词条，
并汇总每个引号内容的出现次数、当前分类标签、匹配规则与上下文例句（含行号），
便于人工判断哪些是专名/书名/引用、哪些是真台词。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from core.text.quote_fragments import iter_quote_fragments

_TERMINAL_RE = re.compile(r"[。！？!?…]+$")
_EXAMPLE_RADIUS = 18
_MAX_EXAMPLES = 3
_LABEL_WEIGHT = {"unknown": 1.6, "special": 1.2, "dialogue": 1.0}


def _compact(value: str) -> str:
    return "".join(value.split())


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def scan_quote_candidates(
    text: str,
    *,
    existing_quotes: Iterable[str] = (),
    classifications: Iterable[Mapping[str, Any]] | None = None,
    min_count: int = 1,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """扫描文本中的引号片段，排除 ``existing_quotes`` 后按非对话可能性排序。

    ``classifications`` 的 ``start`` 偏移须与传入 ``text`` 对应（即由
    ``QuoteClassifyRule`` 在该文本上产出）；未提供时标签为空、按未知处理。

    每项结果含 ``name``（展示文本）、``key``（去空白匹配键）、``count``、
    ``first_index``、``label``（主要标签）、``matched_rule``（主要匹配规则）、
    ``labels`` / ``rules``（分布计数）与 ``examples``（行号、前后文、标签）。
    """
    excluded = {_compact(str(word)) for word in existing_quotes if _compact(str(word))}
    by_start: dict[int, Mapping[str, Any]] = {}
    if classifications is not None:
        for record in classifications:
            by_start[int(record["start"])] = record

    hits: dict[str, dict[str, Any]] = {}
    for start, end in iter_quote_fragments(text):
        content = text[start + 1:end - 1]
        key = _compact(content)
        if not key or key in excluded:
            continue
        display = " ".join(content.split())
        record = by_start.get(start)
        label = str(record["label"]) if record is not None else "unknown"
        matched_rule = str(record["matched_rule"]) if record is not None else ""

        entry = hits.get(key)
        if entry is None:
            entry = {
                "name": display,
                "key": key,
                "count": 0,
                "first_index": start,
                "labels": {},
                "rules": {},
                "examples": [],
            }
            hits[key] = entry
        entry["count"] += 1
        entry["labels"][label] = entry["labels"].get(label, 0) + 1
        entry["rules"][matched_rule] = entry["rules"].get(matched_rule, 0) + 1

        before = text[max(0, start - _EXAMPLE_RADIUS):start].replace("\n", " ")
        after = text[end:end + _EXAMPLE_RADIUS].replace("\n", " ")
        example = {
            "line": _line_of(text, start),
            "before": before,
            "content": display,
            "after": after,
            "label": label,
            "matched_rule": matched_rule,
        }
        if example not in entry["examples"]:
            entry["examples"].append(example)
            del entry["examples"][_MAX_EXAMPLES:]

    results: list[dict[str, Any]] = []
    for entry in hits.values():
        if entry["count"] < min_count:
            continue
        entry["label"] = max(
            entry["labels"],
            key=lambda item: (
                entry["labels"][item],
                item == "unknown",
                item == "special",
            ),
        )
        entry["matched_rule"] = (
            max(entry["rules"], key=lambda item: entry["rules"][item])
            if entry["rules"]
            else ""
        )
        results.append(entry)

    def rank(item: dict[str, Any]) -> tuple[float, int, int, str]:
        weight = _LABEL_WEIGHT.get(item["label"], 1.0)
        # 专名/书名通常不含句末标点，略提权以便排在台词前面
        if not _TERMINAL_RE.search(item["name"]):
            weight *= 1.15
        return (-item["count"] * weight, -item["count"], item["first_index"], item["name"])

    results.sort(key=rank)
    return results[:limit] if limit is not None else results

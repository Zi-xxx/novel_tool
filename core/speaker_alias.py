"""说话人归并（别名归一）的纯逻辑：配置读写、校验、链式收敛与命中预览。

配置文件默认为 ``config/speaker_aliases.yaml``，结构::

    groups:
      - canonical: 小明
        aliases: [李明, 同桌]

每个分组表示：把 ``aliases`` 中的说话人标签在输出时统一写成 ``canonical``。
``canonical`` 本身也可以是另一组的 ``alias``，形成链式收敛（如
``李明 -> 小明 -> 男主`` 最终都输出 ``男主``）；环路会被校验拒绝。

``[未知]``（以及自定义 ``unknown_speaker``）禁止参与归并：它是“未归属”
占位，不是人物，把它并入某人会把全部漏判硬塞过去。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

from core.io import read_text, write_text

DEFAULT_UNKNOWN_SPEAKER = "[未知]"
DEFAULT_CONFIG_NAME = "speaker_aliases.yaml"


class AliasError(ValueError):
    """说话人归并配置不合法。"""


def _clean_name(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise AliasError(f"{field} 必须是字符串，实际为 {value!r}")
    name = value.strip()
    if not name:
        raise AliasError(f"{field} 不能为空")
    if "[" in name or "]" in name:
        raise AliasError(f"{field} 不能包含方括号：{name!r}")
    return name


def normalize_groups(
    raw: Any, *, unknown_speaker: str = DEFAULT_UNKNOWN_SPEAKER
) -> list[dict[str, Any]]:
    """校验并规范化分组列表；空配置返回 ``[]``。"""
    if raw is None:
        return []
    if isinstance(raw, list):
        groups = raw
    elif isinstance(raw, dict):
        groups = raw.get("groups", [])
    else:
        raise AliasError("归并配置顶层必须是映射（或分组列表）")
    if groups is None:
        return []
    if not isinstance(groups, list):
        raise AliasError("groups 必须是列表")

    result: list[dict[str, Any]] = []
    seen_canonical: set[str] = set()
    for index, item in enumerate(groups, start=1):
        if not isinstance(item, dict):
            raise AliasError(f"第 {index} 个分组必须是映射，实际为 {item!r}")
        canonical = _clean_name(item.get("canonical"), f"第 {index} 组的 canonical")
        if canonical == unknown_speaker:
            raise AliasError(f"禁止把 {unknown_speaker!r} 作为输出人物名")
        raw_aliases = item.get("aliases", [])
        if not isinstance(raw_aliases, list):
            raise AliasError(f"第 {index} 组的 aliases 必须是列表")
        aliases: list[str] = []
        for alias in raw_aliases:
            name = _clean_name(alias, f"第 {index} 组的 alias")
            if name == unknown_speaker:
                raise AliasError(f"禁止把 {unknown_speaker!r} 归入任何人物")
            if name not in aliases:
                aliases.append(name)
        if canonical in seen_canonical:
            raise AliasError(f"输出人物名 {canonical!r} 出现在多个分组中")
        seen_canonical.add(canonical)
        result.append({"canonical": canonical, "aliases": aliases})
    resolve_alias_map(result, unknown_speaker=unknown_speaker)
    return result


def parse_groups_yaml(
    text: str, *, unknown_speaker: str = DEFAULT_UNKNOWN_SPEAKER
) -> list[dict[str, Any]]:
    """解析 YAML 文本并校验；空文本返回 ``[]``。"""
    if not text.strip():
        return []
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise AliasError(f"YAML 语法错误：{exc}") from exc
    return normalize_groups(data, unknown_speaker=unknown_speaker)


def serialize_groups_yaml(groups: list[dict[str, Any]]) -> str:
    """把分组序列化为可读 YAML；空配置给出带注释的空模板。"""
    if not groups:
        return (
            "# 说话人归并配置：把多个识别到的说话人标签统一为同一个输出人物名\n"
            "# groups:\n"
            "#   - canonical: 小明\n"
            "#     aliases: [李明, 同桌]\n"
            "groups: []\n"
        )
    payload = {
        "groups": [
            {"canonical": g["canonical"], "aliases": list(g["aliases"])}
            for g in groups
        ]
    }
    return yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)


def load_groups(
    path: str | Path, *, unknown_speaker: str = DEFAULT_UNKNOWN_SPEAKER
) -> list[dict[str, Any]]:
    """读取配置；文件不存在时返回 ``[]``。"""
    target = Path(path)
    if not target.is_file():
        return []
    text, _ = read_text(target)
    return parse_groups_yaml(text, unknown_speaker=unknown_speaker)


def save_groups(path: str | Path, groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """校验并原子写回配置，返回规范化后的分组。"""
    normalized = normalize_groups({"groups": groups})
    write_text(Path(path), serialize_groups_yaml(normalized), encoding="utf-8")
    return normalized


def merge_groups(
    current: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    *,
    replace: bool = False,
    unknown_speaker: str = DEFAULT_UNKNOWN_SPEAKER,
) -> list[dict[str, Any]]:
    """合并或覆盖两份分组配置，并整体校验。"""
    if replace:
        return normalize_groups(incoming, unknown_speaker=unknown_speaker)
    merged: list[dict[str, Any]] = []
    by_canonical: dict[str, dict[str, Any]] = {}
    for group in [*current, *incoming]:
        canonical = group["canonical"]
        if canonical in by_canonical:
            target = by_canonical[canonical]
            for alias in group.get("aliases", []):
                if alias not in target["aliases"]:
                    target["aliases"].append(alias)
        else:
            copied = {
                "canonical": canonical,
                "aliases": list(group.get("aliases", [])),
            }
            merged.append(copied)
            by_canonical[canonical] = copied
    return normalize_groups(merged, unknown_speaker=unknown_speaker)


def resolve_alias_map(
    groups: list[dict[str, Any]], *, unknown_speaker: str = DEFAULT_UNKNOWN_SPEAKER
) -> dict[str, str]:
    """把分组展开为 ``别名 -> 最终输出名`` 的直达映射，并检测冲突与环。

    链式映射（``A -> B``、``B -> C``）收敛为 ``A -> C``、``B -> C``；
    同一别名归属多个不同输出名、或首尾相接成环时抛 ``AliasError``。
    """
    direct: dict[str, str] = {}
    owners: dict[str, str] = {}
    for group in groups:
        canonical = _clean_name(group.get("canonical"), "canonical")
        if canonical == unknown_speaker:
            raise AliasError(f"禁止把 {unknown_speaker!r} 作为输出人物名")
        raw_aliases = group.get("aliases", [])
        if not isinstance(raw_aliases, list):
            raise AliasError("aliases 必须是列表")
        for alias in raw_aliases:
            name = _clean_name(alias, "alias")
            if name == unknown_speaker:
                raise AliasError(f"禁止把 {unknown_speaker!r} 归入任何人物")
            owner = owners.setdefault(name, canonical)
            if owner != canonical:
                raise AliasError(
                    f"说话人 {name!r} 同时归入 {owner!r} 与 {canonical!r}，请去除冲突"
                )
            if name != canonical:
                direct[name] = canonical

    resolved: dict[str, str] = {}
    for name in direct:
        path: list[str] = []
        cursor = name
        while cursor in direct:
            if cursor in path:
                chain = " -> ".join([*path, cursor])
                raise AliasError(f"归并配置存在循环：{chain}")
            path.append(cursor)
            cursor = direct[cursor]
        resolved[name] = cursor
    return resolved


def apply_aliases(
    speakers: list[dict[str, Any]], alias_map: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """按映射改写说话人归属列表，返回新列表与统计；不修改输入对象。"""
    updated: list[dict[str, Any]] = []
    by_alias: Counter[str] = Counter()
    details: list[dict[str, Any]] = []
    for item in speakers:
        copied = dict(item)
        original = str(copied.get("speaker", ""))
        target = alias_map.get(original)
        if target and target != original:
            copied["speaker"] = target
            copied["original_speaker"] = original
            by_alias[f"{original} -> {target}"] += 1
            details.append(
                {
                    "start": copied.get("start"),
                    "end": copied.get("end"),
                    "original": original,
                    "canonical": target,
                }
            )
        updated.append(copied)
    return updated, {
        "mapped_total": sum(by_alias.values()),
        "by_alias": dict(by_alias),
        "details": details,
    }


def _inline(text: Any) -> str:
    return " ".join(str(text).splitlines()).strip()


def collect_speaker_occurrences(
    text: str, speakers: list[dict[str, Any]], *, context_chars: int = 24
) -> dict[str, list[dict[str, Any]]]:
    """按说话人汇总每次命中：行号、台词、前后上下文与原文偏移。"""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in speakers:
        start = item.get("start")
        end = item.get("end")
        speaker = str(item.get("speaker", ""))
        if (
            not speaker
            or isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or not (0 <= start < end <= len(text))
        ):
            continue
        grouped[speaker].append(
            {
                "start": start,
                "end": end,
                "line": text.count("\n", 0, start) + 1,
                "content": _inline(text[start:end]),
                "previous": _inline(text[max(0, start - context_chars) : start]),
                "next": _inline(text[end : end + context_chars]),
                "matched_rule": str(item.get("matched_rule", "")),
                "original_speaker": item.get("original_speaker"),
            }
        )
    return dict(grouped)


def summarize_speakers(speakers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按出现频次降序汇总说话人及其归属规则分布。"""
    counts: Counter[str] = Counter()
    rules: dict[str, Counter[str]] = defaultdict(Counter)
    for item in speakers:
        name = str(item.get("speaker", ""))
        if not name:
            continue
        counts[name] += 1
        rules[name][str(item.get("matched_rule", ""))] += 1
    return [
        {
            "speaker": name,
            "count": count,
            "rules": dict(rules[name]),
        }
        for name, count in sorted(
            counts.items(), key=lambda pair: (-pair[1], pair[0])
        )
    ]

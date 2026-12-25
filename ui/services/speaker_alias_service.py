"""说话人归并页签的服务层：小说分析、配置读写与导入导出。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.io import read_text
from core.pipeline import Pipeline
from core.speaker_alias import (
    DEFAULT_CONFIG_NAME,
    AliasError,
    collect_speaker_occurrences,
    load_groups,
    merge_groups,
    parse_groups_yaml,
    save_groups,
)
from ui.services.paths import config_write_dir, rules_config_path


def aliases_config_path() -> Path:
    """归并配置的可写路径（打包环境为 exe 旁 config/）。"""
    return config_write_dir() / DEFAULT_CONFIG_NAME


def load_alias_groups() -> list[dict[str, Any]]:
    return load_groups(aliases_config_path())


def save_alias_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return save_groups(aliases_config_path(), groups)


def import_alias_groups(
    source: str | Path, *, replace: bool = False
) -> list[dict[str, Any]]:
    """从外部 YAML 导入分组；``replace=True`` 覆盖，否则与现有配置合并。"""
    text, _ = read_text(source)
    incoming = parse_groups_yaml(text)
    merged = merge_groups(load_alias_groups(), incoming, replace=replace)
    return save_alias_groups(merged)


def export_alias_groups(target: str | Path) -> list[dict[str, Any]]:
    """把当前配置导出到外部 YAML，不改动当前生效配置。"""
    groups = load_alias_groups()
    save_groups(target, groups)
    return groups


def analyze_novel(
    novel_path: str | Path, config_path: str | Path | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """执行到 ``speaker_attribution`` 为止，返回归一化文本与说话人归属列表。

    只跑到归属规则，保证返回的 ``start``/``end`` 与归一化文本偏移一致；
    归并配置由界面在展示阶段即时套用，避免分析被旧配置污染。
    """
    pipeline = Pipeline.from_config(
        Path(config_path) if config_path is not None else rules_config_path()
    )
    text, _ = read_text(novel_path)
    speakers: list[dict[str, Any]] = []
    for rule in pipeline.rules:
        text = rule.apply(text, pipeline.context)
        if rule.name == "speaker_attribution":
            speakers = list(pipeline.context.speakers)
            break
    return text, speakers


def occurrences_for(
    text: str, speakers: list[dict[str, Any]], speaker: str
) -> list[dict[str, Any]]:
    grouped = collect_speaker_occurrences(text, speakers)
    return grouped.get(speaker, [])


__all__ = [
    "AliasError",
    "aliases_config_path",
    "analyze_novel",
    "export_alias_groups",
    "import_alias_groups",
    "load_alias_groups",
    "occurrences_for",
    "save_alias_groups",
]

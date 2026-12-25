"""读取 ``config/editors.yaml`` 并把条目解析为可编辑文件。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from core.paths import get_config_path, get_writable_path
from ui.services.paths import editors_config_path

ALLOWED_TYPES = ("line_list", "kv", "yaml_text")


@dataclass(frozen=True)
class EditorEntry:
    id: str
    title: str
    path: Path
    path_label: str
    type: str
    write_path: Path = field(default_factory=Path)

    @property
    def read_path(self) -> Path:
        return self.path


def load_editors(
    config_path: str | Path | None = None,
    project_root: str | Path | None = None,
) -> list[EditorEntry]:
    """解析编辑器配置；path 相对项目根目录。"""
    cfg = Path(config_path) if config_path is not None else editors_config_path()
    try:
        text = cfg.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ValueError(f"无法读取编辑器配置 {cfg}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"编辑器配置 YAML 解析失败 {cfg}: {exc}") from exc
    if data is None:
        raise ValueError("editors.yaml 为空，至少配置一条编辑器")
    if not isinstance(data, Mapping):
        raise ValueError("editors.yaml 顶层必须是映射")
    raw_entries = data.get("editors")
    if not isinstance(raw_entries, list):
        raise ValueError("editors.yaml 的 editors 必须是列表")

    entries: list[EditorEntry] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_entries, start=1):
        if not isinstance(raw, Mapping):
            raise ValueError(f"editors 第 {index} 项必须是映射")
        path_value = raw.get("path")
        if not isinstance(path_value, str) or not path_value.strip():
            raise ValueError(f"editors 第 {index} 项的 path 必须是非空字符串")
        raw_id = raw.get("id")
        if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
            entry_id = Path(path_value.strip()).stem
        elif isinstance(raw_id, str):
            entry_id = raw_id.strip()
        else:
            raise ValueError(f"editors 第 {index} 项的 id 必须是字符串")
        if entry_id in seen_ids:
            raise ValueError(f"editors 中存在重复 id: {entry_id!r}")
        seen_ids.add(entry_id)

        kind = raw.get("type")
        if kind not in ALLOWED_TYPES:
            raise ValueError(
                f"editors 第 {index} 项（{entry_id}）的 type 必须是 "
                f"{'/'.join(ALLOWED_TYPES)} 之一，实际为 {kind!r}"
            )
        title_value = raw.get("title")
        if title_value is None:
            title = entry_id
        elif isinstance(title_value, str) and title_value.strip():
            title = title_value.strip()
        else:
            raise ValueError(f"editors 第 {index} 项的 title 必须是非空字符串")

        raw_path = Path(path_value.strip())
        if raw_path.is_absolute():
            resolved = raw_path
            write_target = raw_path
        elif project_root is not None:
            # 测试或显式指定工程目录：读写都相对该目录
            resolved = Path(project_root) / raw_path
            write_target = resolved
        else:
            # 运行时：读优先 exe 旁（缺失回退 _MEIPASS），写固定到 exe 旁
            resolved = get_config_path(raw_path)
            write_target = get_writable_path(raw_path)
        entries.append(
            EditorEntry(
                id=entry_id,
                title=title,
                path=resolved,
                path_label=path_value.strip(),
                type=str(kind),
                write_path=write_target,
            )
        )

    if not entries:
        raise ValueError("editors.yaml 未声明任何编辑器")
    return entries


def parse_line_list(text: str) -> list[str]:
    """一行一词；忽略空行与首尾空白。"""
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_kv_document(text: str) -> dict[str, Any]:
    """kv 类型按 YAML 映射解析；空文件视为空映射。"""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"kv 文件 YAML 解析失败: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise ValueError("kv 文件内容必须是 YAML 映射（每行 key: value）")
    pairs = dict(data)
    for key in pairs:
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"kv 的键必须是非空字符串，实际为 {key!r}")
    return pairs


def serialize_kv_document(pairs: Mapping[str, Any]) -> str:
    """按原有键顺序输出 YAML 映射，末尾带换行。"""
    if not isinstance(pairs, Mapping):
        raise ValueError("kv 内容必须是映射")
    return yaml.safe_dump(
        dict(pairs),
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )


def format_kv_value(value: Any) -> str:
    """表格/输入框中展示的值文本。"""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value
    return str(value)


def parse_kv_value(raw: str) -> Any:
    """把输入框文本解析为 YAML 标量（字符串/数字/布尔/null）。"""
    if raw.strip() == "":
        return ""
    try:
        value = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ValueError(f"值不是合法的 YAML 标量: {exc}") from exc
    if isinstance(value, (dict, list)):
        raise ValueError("值必须是标量，不能是映射或列表")
    return value


def validate_yaml_text(text: str) -> None:
    """保存前校验整段 YAML 语法。"""
    try:
        yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML 语法错误: {exc}") from exc

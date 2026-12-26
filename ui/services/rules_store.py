"""旧规则链读写：``rules.yaml`` 的 ``pipeline`` 条目行（界面已改用高级模式草稿）。

禁用的规则不删除，写成 YAML 注释：
``  # [disabled] - rules.quote_normalize:QuoteNormalizeRule``
YAML 解析时它自动被忽略，因此 ``core/pipeline.py`` 不需要任何改动。

注释规则：
- 规则行的行尾注释保存在 ``RuleItem.comment``，切换启用/禁用或重排时跟随该规则；
- ``pipeline`` 块内的独立注释行保存在相邻条目的 ``leading_comments`` /
  ``trailing_comments`` 中，重排时随条目移动；块外注释保持原样。
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from ui.services.fileio import read_document, write_document

_ACTIVE_ITEM = re.compile(
    r"^(?P<indent>[ \t]*)-[ \t]+(?P<body>\S.*?)[ \t]*$"
)
_DISABLED_ITEM = re.compile(
    r"^(?P<indent>[ \t]*)#[ \t]*\[disabled\][ \t]*-[ \t]+(?P<body>\S.*?)[ \t]*$"
)
_PIPELINE_KEY = re.compile(r"^pipeline[ \t]*:[ \t]*(?:#.*)?$")
_ANY_PIPELINE_KEY = re.compile(r"^pipeline[ \t]*:")
_COMMENT_LINE = re.compile(r"^[ \t]*#")


class RulesFormatError(ValueError):
    """rules.yaml 的 pipeline 块不是本 UI 支持的可无损改写格式。"""


@dataclass
class RuleItem:
    entry: str
    enabled: bool = True
    comment: str = ""
    leading_comments: tuple[str, ...] = ()
    trailing_comments: tuple[str, ...] = ()


@dataclass
class _BlockToken:
    kind: str  # "item" 或 "comment"
    line_index: int
    raw: str
    enabled: bool = True
    entry: str = ""
    comment: str = ""


@dataclass
class _PipelineScan:
    pipeline_idx: int
    block_start: int
    block_end: int  # 不含
    indent: str
    tokens: list[_BlockToken]


def _resolve_rule_meta(module_name: str, class_name: str) -> tuple[str, str] | None:
    """导入规则类，返回 ``(title, name)``；无法导入时返回 None。"""
    try:
        module = importlib.import_module(module_name)
        rule_cls = getattr(module, class_name)
    except Exception:
        return None
    title = getattr(rule_cls, "title", "")
    name = getattr(rule_cls, "name", "")
    return (
        title if isinstance(title, str) else "",
        name if isinstance(name, str) and name else class_name,
    )


def format_rule_name(entry: str) -> str:
    """把 ``module:Class`` 显示为中文规则名；未知规则名回退为可读名称。"""
    text = entry.strip()
    if ":" in text:
        module, class_name = (part.strip() for part in text.split(":", 1))
        if module and class_name:
            meta = _resolve_rule_meta(module, class_name)
            if meta is not None:
                title, rule_id = meta
                if title:
                    return f"{title}（{rule_id}）"
            return f"{class_name}  ·  {module}"
    return text


def _split_entry_comment(raw: str) -> tuple[str, str]:
    """把条目行剩余部分拆为 ``(entry, 行尾注释)``；注释保留开头的 ``#``。"""
    text = raw.strip()
    match = re.search(r"[ \t]+(?P<comment>#.*)$", text)
    if match is None:
        return text, ""
    return text[: match.start()].strip(), match.group("comment").strip()


def _scan_pipeline(lines: list[str]) -> _PipelineScan:
    """定位 pipeline 块，并顺序收集块内的规则条目与独立注释行。"""
    pipeline_idx: int | None = None
    for index, line in enumerate(lines):
        if _PIPELINE_KEY.match(line):
            pipeline_idx = index
            break
        if _ANY_PIPELINE_KEY.match(line):
            raise RulesFormatError(
                "仅支持块列表形式的 pipeline（每行 `- 模块:类名`），"
                f"第 {index + 1} 行为：{line.strip()!r}"
            )
    if pipeline_idx is None:
        raise RulesFormatError("找不到顶层 `pipeline:` 块")

    tokens: list[_BlockToken] = []
    indent: str | None = None
    index = pipeline_idx + 1
    while index < len(lines):
        line = lines[index]
        if line.strip() == "":
            if tokens:
                break
            index += 1
            continue
        active = _ACTIVE_ITEM.match(line)
        disabled = _DISABLED_ITEM.match(line)
        if active or disabled:
            match = active or disabled
            assert match is not None
            entry, comment = _split_entry_comment(match.group("body"))
            if indent is None:
                indent = match.group("indent")
            tokens.append(
                _BlockToken(
                    kind="item",
                    line_index=index,
                    raw=line,
                    enabled=active is not None,
                    entry=entry,
                    comment=comment,
                )
            )
            index += 1
            continue
        if line[:1].isspace() and _COMMENT_LINE.match(line):
            tokens.append(_BlockToken(kind="comment", line_index=index, raw=line))
            index += 1
            continue
        if line[:1].isspace():
            raise RulesFormatError(
                f"第 {index + 1} 行无法识别为规则条目：{line.strip()!r}；"
                "禁用规则请使用 `# [disabled] - 模块:类名`"
            )
        break

    if not any(token.kind == "item" for token in tokens):
        raise RulesFormatError("pipeline 块没有规则条目")
    return _PipelineScan(
        pipeline_idx=pipeline_idx,
        block_start=tokens[0].line_index,
        block_end=tokens[-1].line_index + 1,
        indent=indent if indent is not None else "  ",
        tokens=tokens,
    )


def load_pipeline_items(config_path: str | Path) -> list[RuleItem]:
    """按原始顺序读取启用 / 禁用规则，并保留行尾注释与块内注释行。"""
    path = Path(config_path)
    doc = read_document(path)
    lines = doc.text.split("\n")
    scan = _scan_pipeline(lines)

    items: list[RuleItem] = []
    pending_comments: list[str] = []
    for token in scan.tokens:
        if token.kind == "comment":
            pending_comments.append(token.raw)
            continue
        if not token.entry:
            raise RulesFormatError(f"第 {token.line_index + 1} 行的规则名为空")
        items.append(
            RuleItem(
                entry=token.entry,
                enabled=token.enabled,
                comment=token.comment,
                leading_comments=tuple(pending_comments),
            )
        )
        pending_comments = []
    if pending_comments:
        items[-1].trailing_comments = tuple(pending_comments)

    try:
        data = yaml.safe_load(doc.text)
    except yaml.YAMLError as exc:
        raise RulesFormatError(f"rules.yaml YAML 解析失败: {exc}") from exc
    if not isinstance(data, Mapping):
        raise RulesFormatError("rules.yaml 顶层必须是映射")
    raw_pipeline = data.get("pipeline")
    if raw_pipeline != [item.entry for item in items if item.enabled]:
        raise RulesFormatError(
            "pipeline 块无法完整解析（可能含有不支持的排版或额外条目），"
            "为避免写坏配置，本次不修改该文件"
        )
    return items


def _normalize_inline_comment(comment: str) -> str:
    text = comment.strip()
    if not text:
        return ""
    if not text.startswith("#"):
        text = f"# {text}"
    return text


def _normalize_comment_lines(comments: Iterable[str]) -> tuple[str, ...]:
    result: list[str] = []
    for raw in comments:
        stripped = raw.strip()
        if not stripped:
            continue
        if not stripped.startswith("#"):
            raise ValueError(f"注释行必须以 # 开头: {raw!r}")
        result.append(raw.rstrip())
    return tuple(result)


def _format_comment_line(raw: str, indent: str) -> str:
    """独立注释行保留原有缩进；无缩进时补到 pipeline 条目缩进。"""
    stripped = raw.strip()
    if raw[:1].isspace():
        return raw.rstrip()
    return f"{indent}{stripped}"


def _render_item_lines(item: RuleItem, indent: str) -> list[str]:
    rendered: list[str] = [
        _format_comment_line(raw, indent)
        for raw in item.leading_comments
        if raw.strip()
    ]
    if item.enabled:
        line = f"{indent}- {item.entry}"
    else:
        line = f"{indent}# [disabled] - {item.entry}"
    if item.comment:
        line += f"  {item.comment}"
    rendered.append(line)
    rendered.extend(
        _format_comment_line(raw, indent)
        for raw in item.trailing_comments
        if raw.strip()
    )
    return rendered


def save_pipeline_items(config_path: str | Path, items: list[RuleItem]) -> None:
    """把规则顺序与开关写回 YAML；其余键、注释与换行风格保持不变。"""
    if not items:
        raise ValueError("pipeline 至少需要一条规则")
    cleaned: list[RuleItem] = []
    for item in items:
        entry = item.entry.strip()
        if not entry:
            raise ValueError("规则条目不能为空")
        cleaned.append(
            RuleItem(
                entry=entry,
                enabled=bool(item.enabled),
                comment=_normalize_inline_comment(item.comment),
                leading_comments=_normalize_comment_lines(item.leading_comments),
                trailing_comments=_normalize_comment_lines(item.trailing_comments),
            )
        )
    if not any(item.enabled for item in cleaned):
        raise ValueError("至少保留一条启用规则")

    path = Path(config_path)
    doc = read_document(path)
    try:
        before = yaml.safe_load(doc.text)
    except yaml.YAMLError as exc:
        raise RulesFormatError(f"rules.yaml YAML 解析失败: {exc}") from exc
    if not isinstance(before, Mapping):
        raise RulesFormatError("rules.yaml 顶层必须是映射")

    lines = doc.text.split("\n")
    scan = _scan_pipeline(lines)

    new_lines: list[str] = []
    for item in cleaned:
        new_lines.extend(_render_item_lines(item, scan.indent))

    new_text = "\n".join(
        lines[: scan.block_start] + new_lines + lines[scan.block_end :]
    )

    try:
        after = yaml.safe_load(new_text)
    except yaml.YAMLError as exc:
        raise RulesFormatError(f"生成的 rules.yaml 无法解析，已取消保存: {exc}") from exc
    if not isinstance(after, Mapping):
        raise RulesFormatError("生成的 rules.yaml 顶层不是映射，已取消保存")
    expected_enabled = [item.entry for item in cleaned if item.enabled]
    if after.get("pipeline") != expected_enabled:
        raise RulesFormatError("生成的 pipeline 与预期不一致，已取消保存")
    before_other = {k: v for k, v in before.items() if k != "pipeline"}
    after_other = {k: v for k, v in after.items() if k != "pipeline"}
    if before_other != after_other:
        raise RulesFormatError("改写 pipeline 时影响了其它配置键，已取消保存")

    write_document(path, new_text, eol=doc.eol, bom=doc.bom)

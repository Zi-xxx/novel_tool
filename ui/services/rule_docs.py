"""规则说明服务：把规则类的注释（docstring）、配置段、引用词表与源码整理给界面。

不依赖 Tk，便于单测与在其它页面复用：

- ``load_rule_doc(entry, config_path)``：解析单条 ``模块路径:类名`` 的说明；
- ``load_rule_docs(entries, config_path)``：批量读取，配置只读一次；
- ``extract_yaml_block(text, section, key)``：从 rules.yaml 原样截取
  ``config.<规则名>`` 段落，保留行内注释。

规则类没有写 docstring 时会生成一段兜底说明（``description_source="fallback"``），
不会让界面出现空说明；导入失败也会返回带错误信息的对象而不是抛出异常。
"""

from __future__ import annotations

import importlib
import inspect
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from core.io import load_wordlists
from ui.services.paths import project_root, rules_config_path

_RST_INLINE = re.compile(r"``([^`]+)``")
_KEY_LINE = re.compile(r"^(?P<indent>[ \t]*)(?P<key>[^\s#][^:]*?)[ \t]*:(?:[ \t]+(?P<rest>.*))?$")


@dataclass(frozen=True)
class WordlistRef:
    """规则配置引用到的词表。"""

    name: str
    source: str
    count: int | None
    error: str = ""


@dataclass(frozen=True)
class RuleDoc:
    entry: str
    title: str
    name: str
    module: str
    class_name: str
    description: str
    description_source: str  # "docstring" 或 "fallback"
    config_key: str
    config_yaml: str
    config_values: Any
    config_configured: bool
    wordlists: tuple[WordlistRef, ...]
    source: str
    source_path: str
    source_line: int | None
    load_error: str = ""
    source_note: str = ""
    wordlist_error: str = ""


def _split_entry(entry: str) -> tuple[str, str]:
    text = entry.strip()
    if ":" not in text:
        return "", text
    module, class_name = (part.strip() for part in text.split(":", 1))
    return module, class_name


def _clean_description(raw: str) -> str:
    text = inspect.cleandoc(raw)
    return _RST_INLINE.sub(r"\1", text).strip()


def _fallback_description(
    title: str, name: str, entry: str, config_values: Any
) -> str:
    lines = [
        f"规则「{title}」（{name}）由 {entry} 实现。",
        "该规则类尚未编写 docstring 注释，界面显示的是自动生成的兜底说明。",
    ]
    if isinstance(config_values, Mapping) and config_values:
        params = "、".join(str(key) for key in config_values)
        lines.append(f"在 rules.yaml 的 config.{name} 中已配置的参数：{params}。")
    else:
        lines.append(
            f"rules.yaml 的 config.{name} 中暂无该规则的参数配置，"
            "运行时将使用规则内置默认值。"
        )
    return "\n".join(lines)


def extract_yaml_block(text: str, section: str, key: str) -> str:
    """原样截取 ``section.key`` 配置段（保留注释），返回相对缩进后的文本。

    找不到返回空字符串。只识别块映射写法（``section:`` 下缩进的 ``key:``）。
    """
    lines = text.splitlines()
    section_pattern = re.compile(
        rf"^{re.escape(section)}[ \t]*:[ \t]*(?:#.*)?$"
    )
    section_start: int | None = None
    for index, line in enumerate(lines):
        if section_pattern.match(line):
            section_start = index
            break
    if section_start is None:
        return ""

    child_indent: str | None = None
    child_start: int | None = None
    for index in range(section_start + 1, len(lines)):
        line = lines[index]
        if not line.strip():
            continue
        if line[0] not in " \t":
            break  # 到达下一个顶层键
        match = _KEY_LINE.match(line)
        if match is None:
            continue
        indent = match.group("indent")
        if child_indent is None:
            child_indent = indent
        if indent != child_indent:
            continue  # 更深层是上一个子键的内容
        if match.group("key").strip() == key:
            child_start = index
            break
    if child_start is None or child_indent is None:
        return ""

    base_len = len(child_indent)
    block: list[str] = [lines[child_start][base_len:]]
    for index in range(child_start + 1, len(lines)):
        line = lines[index]
        if not line.strip():
            # 空行只有在后面仍是本段的内容时才保留
            probe = index + 1
            while probe < len(lines) and not lines[probe].strip():
                probe += 1
            if probe < len(lines) and _is_deeper(lines[probe], base_len):
                block.append("")
                continue
            break
        if _is_deeper(line, base_len):
            block.append(line[base_len:])
            continue
        break
    while block and not block[-1].strip():
        block.pop()
    return "\n".join(block)


def _is_deeper(line: str, base_len: int) -> bool:
    """该行是否比基准缩进更深（行首空白数大于 base_len）。"""
    leading = len(line) - len(line.lstrip(" \t"))
    return leading > base_len


def _load_wordlist_counts(
    data: Mapping[str, Any], base_dir: Path
) -> tuple[dict[str, list[str]], str]:
    spec = data.get("wordlists")
    if not isinstance(spec, Mapping):
        spec = {}
    try:
        loaded = load_wordlists(spec, base_dir)
    except Exception as exc:  # 词表缺失/编码错误不阻塞规则说明展示
        return {}, f"{type(exc).__name__}: {exc}"
    return loaded, ""


def _wordlist_refs(
    name: str,
    values: Any,
    wordlist_spec: Mapping[str, Any],
    loaded: Mapping[str, list[str]],
    load_error: str,
) -> tuple[WordlistRef, ...]:
    if not isinstance(values, Mapping):
        return ()
    refs: list[WordlistRef] = []
    seen: set[str] = set()
    for param, value in values.items():
        if not isinstance(value, str) or value not in wordlist_spec:
            continue
        if value in seen:
            continue
        seen.add(value)
        source = wordlist_spec[value]
        source_label = source if isinstance(source, str) else "（内联列表）"
        if load_error:
            refs.append(WordlistRef(value, source_label, None, load_error))
        else:
            refs.append(WordlistRef(value, source_label, len(loaded.get(value, []))))
    return tuple(refs)


def _read_config(config_path: str | Path) -> tuple[str, Mapping[str, Any]]:
    path = Path(config_path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ValueError(f"无法读取规则配置 {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"规则配置 YAML 解析失败 {path}: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, Mapping):
        raise ValueError("rules.yaml 顶层必须是映射")
    return text, data


def load_rule_doc(
    entry: str,
    config_path: str | Path | None = None,
) -> RuleDoc:
    """解析单条规则的说明信息；规则导入失败时不抛异常，写入 ``load_error``。"""
    path = Path(config_path) if config_path is not None else rules_config_path()
    text, data = _read_config(path)
    parser = _DocParser(text, data, path)
    return parser.build(entry)


def load_rule_docs(
    entries: Iterable[str],
    config_path: str | Path | None = None,
) -> list[RuleDoc]:
    """批量读取规则说明；rules.yaml 只读取解析一次。"""
    path = Path(config_path) if config_path is not None else rules_config_path()
    text, data = _read_config(path)
    parser = _DocParser(text, data, path)
    return [parser.build(entry) for entry in entries]


class _DocParser:
    def __init__(
        self, text: str, data: Mapping[str, Any], path: Path
    ) -> None:
        self.text = text
        self.data = data
        self.path = path
        config = data.get("config")
        self.config_map: Mapping[str, Any] = config if isinstance(config, Mapping) else {}
        raw_wordlists = data.get("wordlists")
        self.wordlist_spec: Mapping[str, Any] = (
            raw_wordlists if isinstance(raw_wordlists, Mapping) else {}
        )
        self.loaded_wordlists, self.wordlist_error = _load_wordlist_counts(
            data, path.parent
        )

    def build(self, entry: str) -> RuleDoc:
        module_name, class_name = _split_entry(entry)
        rule_cls: Any = None
        load_error = ""
        if not module_name or not class_name:
            load_error = "规则条目必须是 `模块路径:类名` 格式"
        else:
            try:
                module = importlib.import_module(module_name)
                rule_cls = getattr(module, class_name)
            except Exception as exc:
                load_error = f"{type(exc).__name__}: {exc}"
            else:
                if not isinstance(rule_cls, type):
                    load_error = f"{entry!r} 不是类"
                    rule_cls = None

        title = class_name or entry
        name = class_name or entry
        raw_doc = ""
        if rule_cls is not None:
            raw_title = getattr(rule_cls, "title", "")
            raw_name = getattr(rule_cls, "name", "")
            if isinstance(raw_title, str) and raw_title.strip():
                title = raw_title.strip()
            if isinstance(raw_name, str) and raw_name.strip():
                name = raw_name.strip()
            # 只认规则类自身定义的 docstring，避免误显示基类的说明
            own_doc = rule_cls.__dict__.get("__doc__")
            if isinstance(own_doc, str):
                raw_doc = own_doc

        description = _clean_description(raw_doc) if raw_doc.strip() else ""
        description_source = "docstring"
        if not description:
            description_source = "fallback"
            if load_error:
                description = (
                    f"规则「{title}」（{class_name}）无法加载：{load_error}\n"
                    "请检查规则条目拼写、模块是否可导入以及依赖是否完整。"
                )
            else:
                description = _fallback_description(
                    title, name, entry, self.config_map.get(name)
                )

        config_key = name
        config_yaml = extract_yaml_block(self.text, "config", config_key)
        config_configured = config_key in self.config_map
        config_values = self.config_map.get(config_key)
        wordlists = _wordlist_refs(
            name,
            config_values,
            self.wordlist_spec,
            self.loaded_wordlists,
            self.wordlist_error,
        )

        source = ""
        source_path = ""
        source_line: int | None = None
        source_note = ""
        if rule_cls is not None:
            try:
                source = inspect.getsource(rule_cls).rstrip()
                source_file = inspect.getsourcefile(rule_cls) or inspect.getfile(rule_cls)
                source_path = _relative_posix(Path(source_file))
                source_line = inspect.getsourcelines(rule_cls)[1]
            except (OSError, TypeError) as exc:
                source_note = (
                    f"无法读取规则源码（{type(exc).__name__}: {exc}）；"
                    f"打包环境下可能未附带 .py 源文件，规则类为 {module_name}.{class_name}。"
                )

        return RuleDoc(
            entry=entry.strip(),
            title=title,
            name=name,
            module=module_name,
            class_name=class_name,
            description=description,
            description_source=description_source,
            config_key=config_key,
            config_yaml=config_yaml,
            config_values=config_values,
            config_configured=config_configured,
            wordlists=wordlists,
            source=source,
            source_path=source_path,
            source_line=source_line,
            load_error=load_error,
            source_note=source_note,
            wordlist_error=self.wordlist_error,
        )


def _relative_posix(path: Path) -> str:
    try:
        return path.resolve().relative_to(project_root().resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def render_config_text(doc: RuleDoc) -> str:
    """“配置内容”页的纯文本：rules.yaml 原始配置段 + 引用词表摘要。"""
    lines: list[str] = [f"# config.{doc.config_key}（来自 rules.yaml）", ""]
    if doc.config_yaml and doc.config_configured:
        lines.append(doc.config_yaml)
    elif doc.config_yaml:
        lines.append(doc.config_yaml)
        lines.append("")
        lines.append(f"（注意：config.{doc.config_key} 未成功解析为映射，请检查 YAML）")
    else:
        lines.append(f"rules.yaml 的 config 中没有 {doc.config_key} 配置段。")
        if doc.config_values is None:
            lines.append("该规则运行时将使用内置默认值。")
    if doc.wordlists:
        lines.extend(["", "# 引用的词表（顶层 wordlists）", ""])
        for ref in doc.wordlists:
            if ref.error:
                lines.append(f"{ref.name} -> {ref.source}（加载失败：{ref.error}）")
            else:
                lines.append(f"{ref.name} -> {ref.source}（{ref.count} 条词条）")
    elif doc.wordlist_error:
        lines.extend(["", f"# 词表加载失败：{doc.wordlist_error}"])
    return "\n".join(lines).rstrip() + "\n"


def render_source_text(doc: RuleDoc) -> str:
    """“源码”页的纯文本：文件位置 + 规则类源码。"""
    if not doc.source:
        return (doc.source_note or "（没有可显示的源码）") + "\n"
    location = doc.source_path or doc.module
    if doc.source_line is not None:
        location = f"{location}:{doc.source_line}"
    return f"# {location}\n\n{doc.source}\n"

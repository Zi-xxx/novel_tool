"""引号候选扫描与写入非对话引号词表的无界面服务。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.io import read_text
from core.pipeline import Pipeline
from core.quote_candidates import scan_quote_candidates
from ui.services.editors_store import EditorEntry, load_editors, parse_line_list
from ui.services.fileio import read_document, write_document
from ui.services.paths import editors_config_path, rules_config_path


def non_dialogue_quote_editor_entry(
    config_path: str | Path | None = None,
) -> EditorEntry:
    """返回 ``editors.yaml`` 中 id 为 ``non_dialogue_quotes`` 的编辑器条目。"""
    cfg = Path(config_path) if config_path is not None else editors_config_path()
    for entry in load_editors(cfg):
        if entry.id == "non_dialogue_quotes":
            return entry
    raise ValueError("editors.yaml 未声明 non_dialogue_quotes 词表编辑器")


def classify_quotes_in_file(
    input_path: str | Path,
    *,
    config_path: str | Path | None = None,
) -> tuple[str, list[dict[str, Any]], Pipeline]:
    """按 rules.yaml 执行到 quote_classify 为止，返回 ``(分类时文本, 分类记录, 管线)``。

    调用方据此可把 ``classifications`` 的偏移与扫描文本严格对齐；
    管线保留以便读取当前非对话引号词表。
    """
    cfg = Path(config_path) if config_path is not None else rules_config_path()
    raw, _ = read_text(input_path)
    pipeline = Pipeline.from_config(cfg)
    text = raw
    for rule in pipeline.rules:
        if rule.name == "quote_classify":
            text = rule.apply(text, pipeline.context)
            break
        text = rule.apply(text, pipeline.context)
    return text, list(pipeline.context.classifications), pipeline


def scan_quote_candidates_from_file(
    input_path: str | Path,
    *,
    config_path: str | Path | None = None,
    min_count: int = 1,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """读取小说文本并扫描引号候选，排除已在 non_dialogue_quotes 中的词条。"""
    text, classifications, pipeline = classify_quotes_in_file(
        input_path, config_path=config_path
    )
    option = pipeline.context.config.get("quote_classify", {})
    ref = option.get("non_dialogue_quotes", "non_dialogue_quotes") if isinstance(option, dict) else "non_dialogue_quotes"
    existing = pipeline.context.wordlists.get(ref, [])
    return scan_quote_candidates(
        text,
        existing_quotes=existing,
        classifications=classifications,
        min_count=min_count,
        limit=limit,
    )


def append_to_non_dialogue_quotes(
    names: list[str] | tuple[str, ...],
    *,
    entry: EditorEntry | None = None,
) -> list[str]:
    """把勾选的引号短语去重追加到 non_dialogue_quotes.txt，保留换行风格与 BOM。"""
    target = entry if entry is not None else non_dialogue_quote_editor_entry()
    doc = read_document(target.write_path)
    existing = parse_line_list(doc.text)
    seen = set(existing)
    added: list[str] = []
    for name in names:
        clean = str(name).strip()
        if clean and clean not in seen:
            seen.add(clean)
            existing.append(clean)
            added.append(clean)
    if added:
        body = "\n".join(existing) + "\n"
        write_document(target.write_path, body, eol=doc.eol, bom=doc.bom)
    return added

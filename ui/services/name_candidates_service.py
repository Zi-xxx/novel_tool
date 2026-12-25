"""人名候选扫描与写入人物名表的无界面服务。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from core.io import load_wordlists, read_text
from core.name_candidates import scan_name_candidates
from ui.services.editors_store import EditorEntry, load_editors, parse_line_list
from ui.services.fileio import read_document, write_document
from ui.services.paths import editors_config_path, rules_config_path


def character_editor_entry(
    config_path: str | Path | None = None,
) -> EditorEntry:
    """返回 ``editors.yaml`` 中 id 为 ``characters`` 的编辑器条目。"""
    cfg = Path(config_path) if config_path is not None else editors_config_path()
    for entry in load_editors(cfg):
        if entry.id == "characters":
            return entry
    raise ValueError("editors.yaml 未声明 characters 词表编辑器")


def wordlists_for_scan(
    config_path: str | Path | None = None,
) -> dict[str, list[str]]:
    """按 rules.yaml 的 speaker_attribution 配置加载扫描所需词表。"""
    cfg = Path(config_path) if config_path is not None else rules_config_path()
    text, _ = read_text(cfg)
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise ValueError("rules.yaml 顶层必须是映射")
    config = data.get("config", {})
    options = config.get("speaker_attribution", {}) if isinstance(config, dict) else {}
    if not isinstance(options, dict):
        options = {}
    words = load_wordlists(data.get("wordlists", {}), cfg.resolve().parent)
    return {
        "characters": words.get(options.get("character_names", "characters"), []),
        "pronouns": words.get(options.get("pronouns", "pronouns"), []),
        "speech_verbs": words.get(options.get("speech_verbs", "speech_verbs"), []),
        "exclusions": words.get(
            options.get("speech_verb_exclusions", "speech_verb_exclusions"), []
        ),
    }


def scan_candidates_from_file(
    input_path: str | Path,
    *,
    config_path: str | Path | None = None,
    min_count: int = 1,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """读取小说文本并扫描候选人名，排除已有词表与代词表词条。"""
    text, _ = read_text(input_path)
    words = wordlists_for_scan(config_path)
    return scan_name_candidates(
        text,
        existing_names=words["characters"],
        pronouns=words["pronouns"],
        speech_verbs=words["speech_verbs"],
        exclusions=words["exclusions"],
        min_count=min_count,
        limit=limit,
    )


def append_to_characters(
    names: list[str] | tuple[str, ...],
    *,
    entry: EditorEntry | None = None,
) -> list[str]:
    """把勾选的候选去重追加到人物名表，保留原换行风格与 BOM 并原子写。"""
    target = entry if entry is not None else character_editor_entry()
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

"""证据来源 2：逗号尾置台词前的分句主语（``comma_subject``）。"""

from __future__ import annotations

import re

from rules.speaker_evidence.names import _subject_from_start
from rules.speaker_evidence.pronouns import _PronounMatcher
from rules.speaker_evidence.window import (
    _LEADING_FILLERS_RE,
    _PARAGRAPH_BREAK_RE,
)

# comma_subject（逗号台词的主语）：取逗号前同一句的分句主语。句内断句符与空行
# （允许跨单个硬换行，如“老秦掰着\n手指算了算，”；空行与句末标点仍截断）。
_COMMA_TAIL_BREAKS = frozenset("。！？!?；;：:「」『』“”‘’\"'＂＇")
_COMMA_CLAUSE_SPLIT_RE = re.compile(r"[，,；;、]")


def _from_comma_clause(
    text: str,
    start: int,
    narration_chars: int,
    names: list[str],
    pronouns: _PronounMatcher,
) -> tuple[str, str] | None:
    """开引号前紧邻逗号时，取同一句内离逗号最近的分句主语（人物名/代词）。

    仅用于 ``matched_rule="comma_trailing"`` 的片段：这类引号前没有言语动词或
    冒号，最可靠的线索是逗号前那句叙述的主语（如 ``唐妩把其中一罐递过去，
    「拿着。」``、``他有点不好意思地挠了挠头，「…」``）。从逗号向前找到最近的
    句末标点/冒号/引号/空行作为句首，再按逗号/分号/顿号把句子拆成分句，从右往左
    取第一个以人物名或代词开头的分句；允许跨单个硬换行（``老秦掰着\\n手指算了算，``）。
    """
    raw = text[max(0, start - narration_chars):start]
    trimmed = raw.rstrip(" \t\u3000")
    if not trimmed or trimmed[-1] not in "，,":
        return None
    body = trimmed[:-1]
    cut = -1
    for index in range(len(body) - 1, -1, -1):
        if body[index] in _COMMA_TAIL_BREAKS:
            cut = index
            break
    for blank in _PARAGRAPH_BREAK_RE.finditer(body):
        cut = max(cut, blank.end() - 1)
    tail = body[cut + 1:].strip()
    if not tail:
        return None
    tail = _LEADING_FILLERS_RE.sub("", tail, count=1).lstrip()
    if not tail:
        return None
    for clause in reversed(_COMMA_CLAUSE_SPLIT_RE.split(tail)):
        part = clause.strip()
        if not part:
            continue
        resolved = _subject_from_start(part, names, pronouns)
        if resolved is not None:
            return resolved
    return None

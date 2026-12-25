"""证据来源 3、4：冒号引导句的最后一句叙述，以及句首无主语时的听者线索回填。"""

from __future__ import annotations

import re

from rules.speaker_evidence.names import _subject_from_start
from rules.speaker_evidence.pronouns import _PronounMatcher
from rules.speaker_evidence.window import _LEADING_FILLERS_RE, _OPEN_QUOTE_CHARS

# 冒号引导句中的“听者/对象”标记：其后紧跟已知人名时，该人名视为听者而非说话人。
# 特意不含“看着/见到”这类可能出现在“看着X的Y……”定语中的词，避免把定语里的
# 名字误当听者；只有明确指向对象的介词/视线动词才参与推断。
_LISTENER_MARKERS = (
    "对着",
    "冲着",
    "朝着",
    "向着",
    "瞪着",
    "盯着",
    "望着",
    "看向",
    "望向",
    "瞥向",
    "对",
    "向",
    "朝",
    "冲",
)


def _colon_guide(
    text: str, start: int, narration_chars: int
) -> tuple[str, int] | None:
    """开引号前紧跟冒号时，返回 ``(最后一句叙述, 该句绝对起始偏移)``。

    返回值已去掉冒号、句首引导状语与前导空白。
    """
    window_start = max(0, start - narration_chars)
    window = text[window_start:start].rstrip()
    if not window.endswith(("：", ":")):
        return None
    body = window[:-1].rstrip()
    boundary = -1
    for index in range(len(body) - 1, -1, -1):
        if body[index] in "。！？!?\n」』”’\"":
            boundary = index
            break
    raw_segment = body[boundary + 1 :]
    segment = raw_segment.strip()
    if not segment:
        return None
    leading = len(raw_segment) - len(raw_segment.lstrip())
    segment_start = window_start + boundary + 1 + leading
    cleaned = _LEADING_FILLERS_RE.sub("", segment, count=1).lstrip()
    if not cleaned:
        return None
    removed = len(segment) - len(cleaned)
    return cleaned, segment_start + removed


def _listener_names(sentence: str, names: list[str]) -> set[str]:
    """找出引导句中“对/向/瞪着…… + 已知人名”的听者名单（排除否定前缀）。"""
    listeners: set[str] = set()
    for name in names:
        if not name:
            continue
        position = sentence.find(name)
        while position >= 0:
            prefix = sentence[max(0, position - 3):position]
            matched = False
            for marker in _LISTENER_MARKERS:
                if not prefix.endswith(marker):
                    continue
                if prefix[: -len(marker)].endswith(("不", "没")):
                    continue
                matched = True
                break
            if matched:
                listeners.add(name)
            position = sentence.find(name, position + 1)
    return listeners


def _clause_subject(
    sentence: str, names: list[str], pronouns: _PronounMatcher
) -> tuple[str, str] | None:
    """返回引导句中第一个以人名/代词开头的逗号分句的主语。"""
    for clause in re.split(r"[，,；;]", sentence):
        part = clause.strip()
        if not part:
            continue
        resolved = _subject_from_start(part, names, pronouns)
        if resolved is not None:
            return resolved
    return None


def _previous_paragraph_sentence(
    text: str, guide_start: int, narration_chars: int
) -> str | None:
    """取与冒号引导句同一段、紧邻其前的完整叙述句（不跨行）。"""
    prefix = text[max(0, guide_start - narration_chars):guide_start]
    paragraph = prefix.rsplit("\n", 1)[-1].rstrip()
    if not paragraph or paragraph[-1] not in "。！？!?":
        return None
    inner = paragraph[:-1]
    boundary = -1
    for index, ch in enumerate(inner):
        if ch in "。！？!?":
            boundary = index
    sentence = inner[boundary + 1 :].strip()
    if not sentence or sentence[0] in _OPEN_QUOTE_CHARS:
        return None
    cleaned = _LEADING_FILLERS_RE.sub("", sentence, count=1).lstrip()
    return cleaned or None


def _from_colon_implied(
    text: str,
    guide_start: int,
    guide: str,
    narration_chars: int,
    names: list[str],
    pronouns: _PronounMatcher,
) -> tuple[str, str] | None:
    """冒号引导句句首没有主语时，借助听者线索保守回填说话人。

    仅当引导句包含“对/向/瞪着…… + 已知人名”的听者线索才尝试：
      1. 先找引导句内以人名/代词开头的分句（如“看着X……，唐妩……：”）；
      2. 否则取同一段内紧邻引导句之前的完整叙述句的主语；
    若候选恰为听者本人则放弃，避免把听者误判为说话人。
    """
    listeners = _listener_names(guide, names)
    if not listeners:
        return None
    candidate = _clause_subject(guide, names, pronouns)
    if candidate is not None:
        return candidate if candidate[0] not in listeners else None
    previous = _previous_paragraph_sentence(text, guide_start, narration_chars)
    if previous is None:
        return None
    resolved = _subject_from_start(previous, names, pronouns)
    if resolved is None or resolved[0] in listeners:
        return None
    return resolved

"""证据来源 6（叙述兜底）：开引号前最后一个完整叙述句的主语（``narrative_subject``）。"""

from __future__ import annotations

from rules.speaker_evidence.names import _subject_from_start
from rules.speaker_evidence.pronouns import _PronounMatcher
from rules.speaker_evidence.window import (
    _LEADING_FILLERS_RE,
    _OPEN_QUOTE_CHARS,
    _paragraph_before,
)


def _from_previous_sentence(
    text: str,
    start: int,
    narration_chars: int,
    names: list[str],
    pronouns: _PronounMatcher,
    clip_paragraph: bool = True,
) -> tuple[str, str] | None:
    """兜底：开引号前最后一个完整叙述句以人物名/代词开头时取该主语。

    仅在前面所有更明确线索（言语动词、冒号引导、引号后紧邻叙述）都未命中时
    使用；跳过以引号结尾的上一句对白，以及以冒号收尾的引导语；遇空行段落
    边界则截断（``clip_paragraph``），不从上一段借主语。
    """
    if clip_paragraph:
        raw = _paragraph_before(text, start, narration_chars)
    else:
        raw = text[max(0, start - narration_chars):start]
    window = raw.rstrip(" \t\r\n")
    if not window or window.endswith(("：", ":")):
        return None
    stripped_raw = raw[len(window):]
    ends_sentence = window[-1] in "。！？!?" or "\n" in stripped_raw or "\r" in stripped_raw
    if not ends_sentence:
        return None
    if window[0] in _OPEN_QUOTE_CHARS or window[-1] in "」』”’\"'":
        return None
    body = window[:-1] if window[-1] in "。！？!?" else window
    boundary = -1
    for index in range(len(body) - 1, -1, -1):
        if body[index] in "。！？!?\n":
            boundary = index
            break
    segment = body[boundary + 1 :].strip()
    if not segment or segment[0] in _OPEN_QUOTE_CHARS:
        return None
    segment = _LEADING_FILLERS_RE.sub("", segment, count=1).lstrip()
    if not segment:
        return None
    return _subject_from_start(segment, names, pronouns)

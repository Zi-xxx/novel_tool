"""证据来源 1：开引号前上下文中的言语动词，取该分句的主语（含兼语改写）。"""

from __future__ import annotations

from core.text.speech_utils import find_speech_hit
from rules.speaker_evidence.names import (
    _causative_override,
    _clean_candidate,
    _resolve_candidate,
    _starts_with_listener_object,
)
from rules.speaker_evidence.pronouns import _PronounMatcher

_CLAUSE_BREAKS = frozenset(
    "，。！？；：、,.!?;:\n\r「」『』“”‘’\"'＂＇（）()《》〈〉【】[]—…~～"
)


def _from_context(
    window: str,
    speech_forms_list: list[str],
    names: list[str],
    exclusions: list[str],
    pronouns: _PronounMatcher,
) -> tuple[str, str] | None:
    """从开引号前上下文中的言语动词取候选指代（原有显式归属路径）。"""
    hit = find_speech_hit(window, speech_forms_list, exclusions)
    if hit is None:
        return None
    verb_index, _end, _form = hit
    prefix = window[:verb_index]
    cut = -1
    for index in range(len(prefix) - 1, -1, -1):
        if prefix[index] in _CLAUSE_BREAKS:
            cut = index
            break
    segment = prefix[cut + 1 :].lstrip(" \t\u3000")
    if _starts_with_listener_object(segment, names, pronouns):
        return None
    handled, causative = _causative_override(segment, names, pronouns)
    if handled:
        return causative
    return _resolve_candidate(
        _clean_candidate(segment, speech_forms_list), names, pronouns
    )

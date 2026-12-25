"""证据来源 5：闭引号后紧邻叙述句的主语（``post_quote``）。"""

from __future__ import annotations

from rules.speaker_evidence.names import _first_mention, _subject_from_start
from rules.speaker_evidence.pronouns import _PronounMatcher
from rules.speaker_evidence.window import (
    _LEADING_PARAGRAPH_BREAK_RE,
    _OPEN_QUOTE_CHARS,
)

# 引号后紧随叙述中，主语（人名/代词）离引号的最大距离，过远视为噪声。
_FOLLOWING_SUBJECT_MAX = 30


def _from_following_narration(
    text: str,
    end: int,
    following_chars: int,
    names: list[str],
    pronouns: _PronounMatcher,
    clip_paragraph: bool = True,
) -> tuple[str, str] | None:
    """从闭引号后紧邻的叙述句取主语归属（如 ``「……」\\n许嘉怡小声嘟囔着``）。

    只看引号后的第一句叙述：跳过空白/换行；若紧跟另一段引号、或叙述以冒号引
    出下一段对话，则不归属（避免把下一段对话的引导语当成当前说话人）；遇空行
    段落边界则截断（``clip_paragraph``）。逗号/分号续接时只认紧跟的主语；无标
    点直连时只在第一句的第一个分句内找最早提及，避免跨分句把环境描写后的
    人名当成说话人。
    """
    rest = text[end:end + following_chars]
    if clip_paragraph and _LEADING_PARAGRAPH_BREAK_RE.match(rest):
        return None
    cleaned = rest.lstrip(" \t\r\n\u3000")
    if not cleaned:
        return None
    if cleaned[0] in _OPEN_QUOTE_CHARS:
        return None
    # 闭引号后直接以逗号/分号接续同一句时，只有逗号后紧跟主语（人名或代词）
    # 才视为后置叙述；否则句中的名字多半是“但看着薇薇安……”这类宾语，不能当说话人。
    continued = cleaned[0] in "，,；;、"
    if continued:
        cleaned = cleaned[1:].lstrip()
        if not cleaned or cleaned[0] in _OPEN_QUOTE_CHARS:
            return None

    stop = len(cleaned)
    for index, ch in enumerate(cleaned):
        if ch in _OPEN_QUOTE_CHARS:
            stop = index
            break
        if ch in "。！？!?\n":
            stop = index
            break
    sentence = cleaned[:stop].strip()
    if not sentence:
        return None
    # 叙述以冒号收尾说明它是下一段引号的引导语，不属于当前引号。
    if sentence.endswith(("：", ":")):
        return None
    if continued:
        return _subject_from_start(sentence, names, pronouns)
    # 引号内嵌在叙述里（如“听到唐妩要「惩罚」许嘉怡”）时，引号前那截叙述
    # 仍可提供主语；若是冒号引出引号，则已在上面排除。只在第一个逗号/分句内
    # 查找，避免「一阵风吹过，许嘉怡低声说」这类跨分句捞到后文人名。
    first_clause = sentence
    for index, ch in enumerate(sentence):
        if ch in "，,；;":
            first_clause = sentence[:index]
            break
    mention = _first_mention(first_clause, names, pronouns)
    if mention is None:
        return None
    index, speaker, kind = mention
    if index > _FOLLOWING_SUBJECT_MAX:
        return None
    return speaker, kind

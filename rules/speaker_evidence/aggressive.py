"""说话人归属的进阶策略（默认关闭，仅在高级模式中由用户按需开启）。

所有策略都只接管保守证据链已经落到 ``fallback`` 的对白，不推翻
``explicit_name`` / ``pronoun`` / ``colon_subject`` 等已有明确证据的结论。
每个策略独立开关、独立计数，全部关闭时与保守基线完全一致。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from core.text.speech_utils import find_speech_hit
from rules.speaker_evidence.names import _subject_from_start
from rules.speaker_evidence.pronouns import _PronounMatcher
from rules.speaker_evidence.window import (
    _LEADING_FILLERS_RE,
    _LEADING_PARAGRAPH_BREAK_RE,
    _OPEN_QUOTE_CHARS,
    _PARAGRAPH_BREAK_RE,
    _paragraph_before,
)

UNKNOWN_SPEAKER = "[未知]"

SPEAKER_STRATEGY_KEYS = (
    "post_quote_tag_rejoin",
    "narrative_subject_persistence",
    "turn_alternation_dialogue",
    "inherit_previous_speaker",
)

_QUOTE_DELIMS = frozenset("「」『』“”‘’\"'＂＇")
# “纯言语标签段”长度上限：独立成段的“许嘉怡低声道。”通常很短。
_TAG_PARAGRAPH_MAX = 60
_NEGATIONS = ("不", "没", "未", "别")


def strategy_flags(options: Mapping[str, Any]) -> dict[str, bool]:
    """读取四条策略开关，要求都是布尔值，缺省关闭。"""
    flags: dict[str, bool] = {}
    for key in SPEAKER_STRATEGY_KEYS:
        value = options.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(
                f"config.speaker_attribution.{key} 必须是布尔值，实际为 {value!r}"
            )
        flags[key] = value
    return flags


def strategy_matched_rule(key: str) -> str:
    return f"strategy_{key}"


def _has_quote_delimiter(text: str) -> bool:
    return any(ch in _QUOTE_DELIMS for ch in text)


def _segment_has_person_mention(
    segment: str, names: list[str], pronouns: _PronounMatcher
) -> bool:
    """不套用定语守卫，只要句中出现人名/代词就算“提到了人物”。"""
    if any(name and name in segment for name in names):
        return True
    for match in pronouns.finditer(segment):
        token = match.group(0)
        if (
            token in ("他", "它")
            and match.start() > 0
            and segment[match.start() - 1] == "其"
        ):
            continue
        return True
    return False


def _from_post_quote_tag_paragraph(
    text: str,
    end: int,
    following_chars: int,
    names: list[str],
    pronouns: _PronounMatcher,
    forms: list[str],
    exclusions: list[str],
) -> tuple[str, str] | None:
    """空行后紧邻纯言语标签段时，回接该标签段的主语。

    仅处理与闭引号之间隔着空行的下一段；单换行由保守的 ``post_quote`` 处理。
    下一段必须是一句短标签：不含引号、不含句内句末标点、最后一个分句以
    言语动词收尾且没有否定词（``许嘉怡低声道。`` / ``许嘉怡低声说着。``）。
    动作或反应段（``唐妩没动，低头收拾杯子。``）不会被当作标签。
    """
    rest = text[end : end + following_chars]
    match = _LEADING_PARAGRAPH_BREAK_RE.match(rest)
    if match is None:
        return None
    after = rest[match.end() :]
    if not after.strip():
        return None
    raw_para = _PARAGRAPH_BREAK_RE.split(after, maxsplit=1)[0]
    para = "".join(raw_para.split()).strip()
    if not para or len(para) > _TAG_PARAGRAPH_MAX:
        return None
    if _has_quote_delimiter(para) or "：" in para or ":" in para:
        return None

    body = para.rstrip("。！？!?… \t\u3000")
    if not body or any(ch in "。！？!?" for ch in body):
        return None
    subject_text = _LEADING_FILLERS_RE.sub("", body, count=1).lstrip()
    if not subject_text:
        return None
    resolved = _subject_from_start(subject_text, names, pronouns)
    if resolved is None:
        return None

    last_clause = re.split(r"[，,；;]", body)[-1].strip()
    probe = last_clause.rstrip("着了")
    if not probe:
        return None
    hit = find_speech_hit(probe, forms, exclusions)
    if hit is None or hit[1] != len(probe):
        return None
    prefix = probe[: hit[0]]
    if any(neg in prefix for neg in _NEGATIONS):
        return None
    return resolved


def _complete_sentences(window: str, *, trailing_complete: bool = False) -> list[str]:
    """把段落窗口拆成以句末标点/换行为界的完整句子。

    ``trailing_complete=True`` 表示窗口末尾紧跟换行（引号在下一行），此时
    末尾没有句号的一行也视为完整句子。
    """
    segments: list[str] = []
    start = 0
    for index, ch in enumerate(window):
        if ch in "。！？!?\n":
            segment = window[start:index].strip()
            if segment:
                segments.append(segment)
            start = index + 1
    trailing = window[start:].strip()
    if trailing and trailing_complete:
        segments.append(trailing)
    return segments


def _from_narrative_persistence(
    text: str,
    start: int,
    narration_chars: int,
    names: list[str],
    pronouns: _PronounMatcher,
    clip_paragraph: bool = True,
) -> tuple[str, str] | None:
    """紧邻引号的叙述句没有人物主语时，沿用同段更早叙述句的主语。

    只在“最后一句完整叙述句里完全没有任何人物名/代词”时向前找最近
    1~2 个完整叙述句的主语；最后一句若提到人物但保守规则没认出（例如
    定语或宾语位置），不在这里猜测。不跨空行段落，不处理引号内文本。
    """
    if clip_paragraph:
        raw = _paragraph_before(text, start, narration_chars)
    else:
        raw = text[max(0, start - narration_chars) : start]
    window = raw.rstrip(" \t\r\n")
    if not window or window.endswith(("：", ":")):
        return None
    stripped_raw = raw[len(window) :]
    ends_sentence = (
        window[-1] in "。！？!?" or "\n" in stripped_raw or "\r" in stripped_raw
    )
    if not ends_sentence:
        return None
    if window[0] in _OPEN_QUOTE_CHARS or window[-1] in "」』”’\"'":
        return None
    # 仅当窗口本身以句末标点/换行收尾时才把它当完整段落；残句保守放弃。
    trailing_newline = "\n" in stripped_raw or "\r" in stripped_raw
    if window[-1] not in "。！？!?\n" and not trailing_newline:
        return None

    segments = _complete_sentences(
        window, trailing_complete=trailing_newline and window[-1] not in "。！？!?"
    )
    if not segments:
        return None
    last_segment = segments[-1]
    if (
        last_segment[0] in _OPEN_QUOTE_CHARS
        or _has_quote_delimiter(last_segment)
        or last_segment.endswith(("：", ":"))
    ):
        return None
    # 最后一句若出现人物名/代词，说明保守规则已经尝试过按主语解析；
    # 这里不再从宾语/定语位置猜人。
    if _segment_has_person_mention(last_segment, names, pronouns):
        return None
    if _subject_from_start(last_segment, names, pronouns) is not None:
        return None

    looked = 0
    for segment in reversed(segments[:-1]):
        if looked >= 2:
            break
        if (
            not segment
            or segment[0] in _OPEN_QUOTE_CHARS
            or _has_quote_delimiter(segment)
            or segment.endswith(("：", ":"))
        ):
            continue
        cleaned = _LEADING_FILLERS_RE.sub("", segment, count=1).lstrip()
        if not cleaned:
            continue
        if _segment_has_person_mention(segment, names, pronouns):
            # 更早一句提到过人物：只接受它作主语；若人物在宾语/定语等
            # 其它位置，停止向前找，避免越过这个人物去拿更早的主语。
            return _subject_from_start(cleaned, names, pronouns)
        looked += 1
        resolved = _subject_from_start(cleaned, names, pronouns)
        if resolved is not None:
            return resolved
    return None


def _scene_block_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """返回包含 [start, end) 的空行分隔块的起止偏移。"""
    before = text[:start]
    block_start = 0
    for match in _PARAGRAPH_BREAK_RE.finditer(before):
        block_start = match.end()
    match = _PARAGRAPH_BREAK_RE.search(text, end)
    block_end = match.start() if match is not None else len(text)
    return block_start, block_end


def _apply_turn_alternation(
    scan_text: str,
    pairs: Sequence[tuple[Mapping[str, Any], dict[str, Any]]],
    names: list[str],
    pronouns: _PronounMatcher,
) -> int:
    """两人对话轮换：仅对独立成段、无归属的对白，按同块两名参与者交替补全。

    一个空行块中必须恰好出现两个具体参与者（来自已知归属说话人与叙述中
    的已知人名，排除代词）；只从当前块内最近的已知说话人向后交替，不跨块
    猜测，也不处理非 ``standalone_line`` 的对白。
    """
    if not pairs:
        return 0
    blocks: list[tuple[tuple[int, int], list[tuple[Mapping[str, Any], dict[str, Any]]]]] = []
    for record, info in pairs:
        start = int(record["start"])
        end = int(record["end"])
        bounds = _scene_block_bounds(scan_text, start, end)
        if blocks and blocks[-1][0] == bounds:
            blocks[-1][1].append((record, info))
        else:
            blocks.append((bounds, [(record, info)]))

    hits = 0
    for (block_start, block_end), block_pairs in blocks:
        candidates: set[str] = set()
        for _record, info in block_pairs:
            speaker = info.get("speaker")
            if (
                isinstance(speaker, str)
                and speaker != UNKNOWN_SPEAKER
                and speaker not in pronouns.word_set
                and info.get("matched_rule") != "fallback"
            ):
                candidates.add(speaker)
        block_text = scan_text[block_start:block_end]
        for name in names:
            if name and name not in pronouns.word_set and name in block_text:
                candidates.add(name)
        if len(candidates) != 2:
            continue
        candidate_pair = tuple(candidates)
        last_speaker: str | None = None
        for record, info in block_pairs:
            speaker = info.get("speaker")
            matched_rule = info.get("matched_rule")
            if matched_rule == "fallback":
                # 中途遇到无法确认的其它对白时，轮换锚点断开，不跨过它猜测。
                if record.get("matched_rule") != "standalone_line":
                    last_speaker = None
                    continue
                if last_speaker is None:
                    continue
                other = (
                    candidate_pair[1]
                    if candidate_pair[0] == last_speaker
                    else candidate_pair[0]
                )
                info["speaker"] = other
                info["matched_rule"] = strategy_matched_rule(
                    "turn_alternation_dialogue"
                )
                last_speaker = other
                hits += 1
                continue
            if (
                isinstance(speaker, str)
                and speaker != UNKNOWN_SPEAKER
                and speaker in candidates
            ):
                last_speaker = speaker
            else:
                last_speaker = None
    return hits


def _apply_inherit_previous_speaker(
    pairs: Sequence[tuple[Mapping[str, Any], dict[str, Any]]],
) -> int:
    """高风险实验策略：所有仍为 fallback 的对白沿用最近一个已知说话人。"""
    last_speaker: str | None = None
    hits = 0
    for _record, info in pairs:
        speaker = info.get("speaker")
        matched_rule = info.get("matched_rule")
        if (
            isinstance(speaker, str)
            and speaker != UNKNOWN_SPEAKER
            and matched_rule != "fallback"
        ):
            last_speaker = speaker
            continue
        if matched_rule != "fallback" or last_speaker is None:
            continue
        info["speaker"] = last_speaker
        info["matched_rule"] = strategy_matched_rule("inherit_previous_speaker")
        hits += 1
    return hits

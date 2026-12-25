"""人名/代词候选的清洗与解析：定语守卫、兼语改写、最早提及与重叠告警。"""

from __future__ import annotations

import re
from typing import Any

from rules.speaker_evidence.pronouns import _PronounMatcher

# 这些词即使出现在动词前，也不是具体人名；不进入代词分支，直接回退 [未知]。
_NON_NAME_WORDS = frozenset({"声音", "两人", "三人", "二人"})
_TRAILING_PARTICLES = "着地得了"
_TRAILING_MODIFIERS = ("一声", "一句", "两声", "数声")
_LEADING_DEMONSTRATIVES = ("那个", "这个", "那位", "这位", "一名", "一个")
_DUI_RE = re.compile(r"(?<!面)对着?")
# 分句开头的介词对象：省略主语时其后的人名/代词是听者而非说话人。
# 「对」保持 (?<!面) 边界以免误吃「面对」中的「对」，「面对」单独列入。
_CLAUSE_INITIAL_PREPOSITION_RE = re.compile(
    r"^(?:(?<!面)对着?|面对|跟|和|与|向|朝|冲)"
)
# 兼语动词：``A + 兼语动词 + B + … + 言语动词`` 中 B 才是说话人。
# 按长度降序排列，避免短词先命中。
_CAUSATIVE_VERBS = (
    "吩咐", "命令", "要求", "允许", "准许", "打发", "指使",
    "让", "叫", "请", "逼", "劝", "哄",
)
# 兼语动词的非兼语形式（后接人名也不构成兼语）。
_CAUSATIVE_EXCLUSIONS = ("叫着", "叫了一声", "叫了两声", "喊着")
# 报告中保留多少条人名重叠告警（词表含重叠人名时提示歧义，不改归属排序）。
_NAME_OVERLAP_WARNING_LIMIT = 20


def _clean_candidate(raw: str, speech_forms_list: list[str]) -> str:
    """去掉“对XX”及尾部助词、言语动词/修饰，只保留核心指代。"""
    text = raw.strip()
    match = _DUI_RE.search(text)
    if match is not None and text[: match.start()].strip():
        text = text[: match.start()].strip()

    changed = True
    while text and changed:
        changed = False
        stripped = text.rstrip()
        if stripped != text:
            text = stripped
            changed = True
        if text and text[-1] in _TRAILING_PARTICLES:
            text = text[:-1]
            changed = True
            continue
        for modifier in _TRAILING_MODIFIERS:
            if text.endswith(modifier) and len(text) > len(modifier):
                text = text[: -len(modifier)]
                changed = True
                break
        if changed:
            continue
        for form in speech_forms_list:
            if text.endswith(form) and len(text) > len(form):
                text = text[: -len(form)]
                changed = True
                break
    return text.strip()


def _starts_with_listener_object(
    segment: str, names: list[str], pronouns: _PronounMatcher
) -> bool:
    """分句以介词开头且后接人物名/代词时，该人物是听者，放弃上下文归属。"""
    match = _CLAUSE_INITIAL_PREPOSITION_RE.match(segment.lstrip(" \t\u3000"))
    if match is None:
        return False
    rest = segment.lstrip(" \t\u3000")[match.end() :]
    if any(rest.startswith(name) for name in names if name):
        return True
    return pronouns.prefix_token(rest) is not None


def _is_attributive(text: str, token_end: int) -> bool:
    """提及后紧跟“的”时视为定语（“的确”除外，如“许嘉怡的确说”仍是主语）。"""
    return text.startswith("的", token_end) and not text.startswith("的确", token_end)


def _attributive_head_index(
    text: str, token_end: int, names: list[str], pronouns: _PronounMatcher
) -> tuple[int, str, str] | None:
    """“X的Y”中取称谓中心语 Y：返回 ``(index, Y, "pronoun")``，否则 None。

    仅当 Y 是词表里的称谓词（老师/班主任/父亲/朋友等）且后面没有紧跟另一个
    已知人名时成立；``许嘉怡的同学唐妩说`` 这类同位语保守放弃，避免把称谓
    当成说话人。Y 不是称谓（声音/手/书包等）同样返回 None。
    """
    index = token_end + 1  # 跳过“的”
    while index < len(text) and text[index] in " \t\u3000":
        index += 1
    rest = text[index:]
    head = pronouns.prefix_token(rest)
    if head is None:
        return None
    after = rest[len(head):].lstrip(" \t\u3000")
    if any(after.startswith(name) for name in names if name):
        return None
    return index, head, "pronoun"


def _causative_override(
    segment: str, names: list[str], pronouns: _PronounMatcher
) -> tuple[bool, tuple[str, str] | None]:
    """兼语结构 ``A + 兼语动词 + B + … + 言语动词`` 中取 B 为说话人。

    返回 ``(是否命中兼语结构, 解析结果)``：命中但解析不出（B 作定语且中心语
    不是称谓词）时返回 ``(True, None)``，阻止调用方退回把 A 当说话人。
    仅当兼语动词后紧接已知人物名时切换；后接代词（如「唐妩让她小声说」）
    视为回指主语，不切换，仍按最早位置归 A。
    """
    best: tuple[int, str] | None = None
    for verb in _CAUSATIVE_VERBS:
        index = segment.find(verb)
        while index >= 0:
            if any(segment.startswith(form, index) for form in _CAUSATIVE_EXCLUSIONS):
                index = segment.find(verb, index + 1)
                continue
            if best is None or index < best[0]:
                best = (index, verb)
            break
    if best is None:
        return False, None
    index, verb = best
    rest = segment[index + len(verb) :]
    for name in sorted((n for n in names if n), key=len, reverse=True):
        if rest.startswith(name):
            token_end = len(name)
            if _is_attributive(rest, token_end):
                head = _attributive_head_index(rest, token_end, names, pronouns)
                if head is None:
                    return True, None
                return True, (head[1], head[2])
            return True, (name, "name")
    return False, None


def _resolve_candidate(
    cleaned: str,
    names: list[str],
    pronouns: _PronounMatcher,
) -> tuple[str, str] | None:
    """把清洗后的候选解析为 ``(speaker, kind)``，kind 为 ``pronoun`` 或 ``name``。

    人物名与代词/称谓词按最早出现位置竞争（同位置长词优先），避免
    “主语 + 伴随动作 + 宾语 + 言语动词”把宾语当成说话人。配置了非空人物
    词表时只认可词表中的名字；未配置人物词表时才启用 2~4 字中文名的启发式，
    避免把“声线调侃”之类的叙述短语误当人名。
    代词/称谓词返回实际识别到的词形（如“我”“爸爸”“老师”），不再统一
    替换成 ``[代词]``。
    """
    if not cleaned:
        return None
    mention = _first_mention(cleaned, names, pronouns)
    if mention is not None:
        _index, speaker, kind = mention
        return speaker, kind
    if cleaned in pronouns.word_set:
        return cleaned, "pronoun"

    token = pronouns.extract(cleaned)
    if token is not None:
        return token, "pronoun"
    if names:
        return None

    # 无人物词表时的保守启发式：只接受直接黏在动词前、不含结构助词的 2~4 字中文名。
    candidate = cleaned
    for lead in _LEADING_DEMONSTRATIVES:
        if candidate.startswith(lead) and len(candidate) > len(lead):
            candidate = candidate[len(lead) :]
            break
    if candidate in pronouns.word_set:
        return candidate, "pronoun"
    if candidate in _NON_NAME_WORDS:
        return None
    if any(particle in candidate for particle in "的地得着了"):
        return None
    if 2 <= len(candidate) <= 4 and all(
        "\u4e00" <= ch <= "\u9fff" for ch in candidate
    ):
        return candidate, "name"
    return None


def _subject_from_start(
    fragment: str, names: list[str], pronouns: _PronounMatcher
) -> tuple[str, str] | None:
    """片段开头是人物名或代词/称谓词时，返回 ``(speaker, kind)``；否则 None。

    若开头的人名/代词作定语（``许嘉怡的老师``/``她的老师``），不把定语当作
    主语：中心语是词表称谓时返回该称谓（记 ``pronoun``），否则放弃；``的确``
    不算定语。
    """
    text = fragment.lstrip(" \t\r\n\u3000")
    if not text:
        return None
    for name in sorted((n for n in names if n), key=len, reverse=True):
        if text.startswith(name):
            token_end = len(name)
            if _is_attributive(text, token_end):
                head = _attributive_head_index(text, token_end, names, pronouns)
                return None if head is None else (head[1], head[2])
            return name, "name"
    token = pronouns.prefix_token(text)
    if token is not None:
        token_end = len(token)
        if _is_attributive(text, token_end):
            head = _attributive_head_index(text, token_end, names, pronouns)
            return None if head is None else (head[1], head[2])
        return token, "pronoun"
    return None


def _first_mention(
    fragment: str, names: list[str], pronouns: _PronounMatcher
) -> tuple[int, str, str] | None:
    """返回片段中最早出现的人物名或代词 ``(index, speaker, kind)``。

    代词会跳过“其他/其它”中的“他/它”。人物名优先于同位置的代词。
    最早的提及若是定语（``许嘉怡的老师``），只在它位于片段开头时按
    ``_attributive_head_index`` 取称谓中心语或放弃，不再往后寻找可能只是
    宾语的人名/代词（如 ``看着许嘉怡的老师说`` 不归给“老师”或“许嘉怡”）。
    """
    best: tuple[int, int, str, str] | None = None
    for name in names:
        if not name:
            continue
        index = fragment.find(name)
        if index >= 0:
            candidate = (index, -len(name), name, "name")
            if best is None or candidate < best:
                best = candidate
    for match in pronouns.finditer(fragment):
        token = match.group(0)
        if (
            token in ("他", "它")
            and match.start() > 0
            and fragment[match.start() - 1] == "其"
        ):
            continue
        candidate = (match.start(), -len(token), token, "pronoun")
        if best is None or candidate < best:
            best = candidate
    if best is None:
        return None
    index, _neg_len, token, kind = best
    token_end = index + len(token)
    if _is_attributive(fragment, token_end):
        if index != 0:
            return None
        return _attributive_head_index(fragment, token_end, names, pronouns)
    return index, token, kind


def _name_overlap_warnings(
    text: str, names: list[str], limit: int = _NAME_OVERLAP_WARNING_LIMIT
) -> list[dict[str, Any]]:
    """扫描文本中人名匹配区间的重叠，生成报告告警而不改变归属排序。

    典型场景：词表同时含「许嘉怡」和「小许」时，文本「小许嘉怡」会命中
    重叠区间 [0,2) 与 [1,4)，按最早位置取到「小许」。保留排序键不变，
    仅把歧义位置记入报告供人工核对词表。
    """
    hits: list[tuple[int, int, str]] = []
    for name in names:
        if not name:
            continue
        index = text.find(name)
        while index >= 0:
            hits.append((index, index + len(name), name))
            index = text.find(name, index + 1)
    hits.sort(key=lambda hit: (hit[0], -(hit[1] - hit[0])))

    warnings: list[dict[str, Any]] = []
    cluster: list[tuple[int, int, str]] = []
    cluster_end = -1

    def flush() -> bool:
        if len(cluster) > 1:
            start = min(hit[0] for hit in cluster)
            end = max(hit[1] for hit in cluster)
            warnings.append(
                {
                    "start": start,
                    "end": end,
                    "names": sorted(
                        {hit[2] for hit in cluster},
                        key=lambda name: (-len(name), name),
                    ),
                    "fragment": text[start:end],
                }
            )
        return len(warnings) >= limit

    for hit in hits:
        start, end, _name = hit
        if cluster and start < cluster_end:
            cluster.append(hit)
            cluster_end = max(cluster_end, end)
            continue
        if flush():
            return warnings
        cluster = [hit]
        cluster_end = end
    if len(warnings) < limit:
        flush()
    return warnings

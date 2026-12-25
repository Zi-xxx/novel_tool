"""说话人归属规则：消费 ``ctx.classifications`` 中的对话，产出 ``ctx.speakers``。

只做“显式人名 / 代词占位 / 叙述主语”的确定性归属，不做角色交替推断；
不修改 ``ctx.classifications``，也不改写文本。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from core.rule_base import Context, Rule
from rules.speech_utils import (
    find_speech_hit,
    resolve_exclusions,
    speech_forms,
)

UNKNOWN_SPEAKER = "[未知]"
MATCHED_RULES = (
    "explicit_name",
    "pronoun",
    "colon_subject",
    "colon_implied",
    "comma_subject",
    "post_quote",
    "narrative_subject",
    "fallback",
)

# 未配置 pronouns 词表时的内置兜底表（人称代词 + 常见亲属/职业称谓/泛指人物）。
# 真实项目在 config/rules.yaml 中配置更完整的 wordlists/pronouns.txt。
_DEFAULT_PRONOUNS = (
    "我", "你", "您", "他", "她", "它", "我们", "你们", "他们", "她们",
    "它们", "咱们", "咱", "俺", "自己", "自身", "本人", "大家", "大伙",
    "各位", "人家", "别人", "旁人", "对方", "彼此", "双方", "某人", "有人",
    "路人", "陌生人", "那人", "这人", "家伙",
    "爸爸", "妈妈", "爸", "妈", "父亲", "母亲", "老爸", "老妈", "爷爷",
    "奶奶", "外公", "外婆", "哥哥", "姐姐", "弟弟", "妹妹", "兄弟", "姐妹",
    "老公", "老婆", "丈夫", "妻子", "儿子", "女儿", "孩子", "小孩", "宝贝",
    "叔叔", "阿姨", "伯伯", "伯母", "舅舅", "舅妈", "姑姑", "姑父", "表哥",
    "表姐", "表弟", "表妹", "堂哥", "堂姐", "堂弟", "堂妹", "嫂子", "姐夫",
    "妹夫", "岳父", "岳母", "公公", "婆婆", "儿媳", "女婿",
    "老师", "教师", "同学", "学生", "校长", "主任", "教授", "博士", "医生",
    "大夫", "护士", "老板", "老板娘", "经理", "总裁", "董事长", "总监",
    "主管", "同事", "领导", "上司", "下属", "秘书", "助理", "司机", "厨师",
    "服务员", "店员", "店长", "房东", "邻居", "室友", "朋友", "好友",
    "闺蜜", "男朋友", "女朋友", "男友", "女友", "对象", "恋人", "爱人",
    "伴侣", "师傅", "师父", "徒弟", "师兄", "师姐", "师弟", "师妹", "前辈",
    "晚辈", "大叔", "大婶", "大爷", "大妈", "老先生", "老太太", "老人家",
    "小伙子", "小伙", "姑娘", "帅哥", "美女", "先生", "太太", "女士",
    "小姐", "少爷", "公子", "公主", "王子", "陛下", "殿下", "大人",
    "老爷", "夫人", "娘子", "相公", "王爷", "王妃", "太子", "皇上",
    "皇帝", "皇后", "娘娘", "属下", "在下", "老夫", "老娘", "警察",
    "律师", "法官", "记者", "作家", "歌手", "演员", "导演", "工程师",
    "程序员", "快递员", "外卖员", "教练",
    "男孩", "女孩", "男孩子", "女孩子", "男生", "女生", "少年", "少女",
    "男子", "女子", "男人", "女人", "婴儿", "老人", "老者", "年轻人",
    "小朋友",
)

# 这些词即使出现在动词前，也不是具体人名；不进入代词分支，直接回退 [未知]。
_NON_NAME_WORDS = frozenset({"声音", "两人", "三人", "二人"})


class _PronounMatcher:
    """代词/称谓词匹配器：长词优先，返回实际识别到的词（如 ``我``/``爸爸``/``老师``）。"""

    def __init__(self, words: Iterable[str]) -> None:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in words:
            word = item.strip()
            if word and word not in seen:
                seen.add(word)
                cleaned.append(word)
        self.words = tuple(sorted(cleaned, key=len, reverse=True))
        self.word_set = frozenset(self.words)
        self._regex = (
            re.compile("|".join(re.escape(word) for word in self.words))
            if self.words
            else None
        )

    def prefix_token(self, text: str) -> str | None:
        for word in self.words:
            if text.startswith(word):
                return word
        return None

    def extract(self, text: str) -> str | None:
        """从清洗后的候选片语中提取代词/称谓词，保留最长的实际词形。"""
        candidate = text.strip()
        if not candidate:
            return None
        if candidate in self.word_set:
            return candidate
        token = self.prefix_token(candidate)
        if token is not None:
            return token
        for word in self.words:
            if not candidate.endswith(word):
                continue
            extra = len(candidate) - len(word)
            if extra > (3 if len(word) == 1 else 2):
                continue
            start = len(candidate) - len(word)
            if word in ("他", "它") and start > 0 and candidate[start - 1] == "其":
                continue
            return word
        return None

    def finditer(self, fragment: str) -> Iterable[re.Match[str]]:
        if self._regex is None:
            return ()
        return self._regex.finditer(fragment)

_TRAILING_PARTICLES = "着地得了"
_TRAILING_MODIFIERS = ("一声", "一句", "两声", "数声")
_LEADING_DEMONSTRATIVES = ("那个", "这个", "那位", "这位", "一名", "一个")
_CLAUSE_BREAKS = frozenset(
    "，。！？；：、,.!?;:\n\r「」『』“”‘’\"'＂＇（）()《》〈〉【】[]—…~～"
)
_SENTENCE_BREAKS = frozenset("，。！？；,.!?;")
_DUI_RE = re.compile(r"(?<!面)对着?")
_OPEN_QUOTE_CHARS = frozenset("“「『\"'＂＇")
# 冒号前叙述句的常见开头状语：跳过它们后再找主语。
_LEADING_FILLERS_RE = re.compile(
    r"^(?:(?:说到这里|说着|说完|随后|接着|然后|这时|此时|此刻|只见|于是|终于"
    r"|半晌|片刻)[，,]?\s*)+"
)
# 引号后紧随叙述中，主语（人名/代词）离引号的最大距离，过远视为噪声。
_FOLLOWING_SUBJECT_MAX = 30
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
# 段落边界：空行（归属上下文遇之即截断；单换行可能是硬折行，不视为边界）。
_PARAGRAPH_BREAK_RE = re.compile(r"\r?\n[ \t\u3000]*\r?\n")
# 闭引号后紧邻处是否直接是空行（允许定界符与换行之间夹空白）。
_LEADING_PARAGRAPH_BREAK_RE = re.compile(
    r"[ \t\u3000]*\r?\n[ \t\u3000]*\r?\n"
)
# comma_subject（逗号台词的主语）：取逗号前同一句的分句主语。句内断句符与空行
# （允许跨单个硬换行，如“老秦掰着\n手指算了算，”；空行与句末标点仍截断）。
_COMMA_TAIL_BREAKS = frozenset("。！？!?；;：:「」『』“”‘’\"'＂＇")
_COMMA_CLAUSE_SPLIT_RE = re.compile(r"[，,；;、]")


def _paragraph_before(text: str, pos: int, max_chars: int) -> str:
    """返回 ``text[:pos]`` 中最后一个空行段落边界之后的部分，最多取末尾 ``max_chars`` 个字符。

    只在 ``pos - max_chars`` 附近回看，避免对每个引号都切片整段前缀。
    """
    if max_chars <= 0:
        return ""
    scan_start = max(0, pos - max_chars - 8)
    last_end: int | None = None
    for match in _PARAGRAPH_BREAK_RE.finditer(text, scan_start, pos):
        last_end = match.end()
    if last_end is None:
        return text[max(0, pos - max_chars):pos]
    return text[last_end:pos][-max_chars:]


def _mask_quote_interiors(
    text: str, classifications: Iterable[Mapping[str, Any]]
) -> str:
    """把所有引号片段内部替换为空格（保留定界符与换行，偏移不变）。

    归属只应消费叙述文字：别人对白里的“你/我”、被引用的“唐妩说……”、
    标题/所谓内容中的名字，都不能当作当前台词的说话人线索。
    """
    chars = list(text)
    length = len(chars)
    for record in classifications:
        start = record.get("start")
        end = record.get("end")
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
        ):
            continue
        inner_start = max(0, start + 1)
        inner_end = min(length, end - 1)
        for index in range(inner_start, inner_end):
            if chars[index] not in "\r\n":
                chars[index] = " "
    return "".join(chars)


def _resolve_wordlist(
    options: Mapping[str, Any], option_name: str, ctx: Context
) -> list[str]:
    reference = options.get(option_name)
    if not isinstance(reference, str) or not reference:
        raise ValueError(
            f"config.speaker_attribution.{option_name} 必须配置为 wordlists 中的词表名"
        )
    if reference not in ctx.wordlists:
        available = "、".join(ctx.wordlists) or "（无）"
        raise ValueError(
            f"config.speaker_attribution.{option_name} 引用了未加载的词表 {reference!r}；"
            f"可用词表: {available}"
        )
    return ctx.wordlists[reference]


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


def _colon_sentence(
    text: str, start: int, narration_chars: int
) -> str | None:
    """开引号前紧跟冒号时，返回最后一句叙述的内容（去掉冒号与引导状语）。"""
    guide = _colon_guide(text, start, narration_chars)
    return guide[0] if guide is not None else None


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


def _speaker_from_mentions(
    resolved: tuple[str, str], source_kind: str
) -> tuple[str, str]:
    speaker, kind = resolved
    if kind == "pronoun":
        # 代词/称谓词直接保留实际词形（如“我”“爸爸”“老师”），由输出规则加方括号。
        return speaker, "pronoun"
    return speaker, source_kind


class SpeakerAttributionRule(Rule):
    """为每条 ``dialogue`` 分类归属说话人，写入 ``ctx.speakers``。

    配置（``config.speaker_attribution``）：
      context_chars: 取开引号前多少个字符作为言语动词候选上下文，默认 30。
      narration_chars: 取开引号前多少个字符寻找“……：”叙述句主语，默认 120。
      following_chars: 闭引号后取多少个字符寻找紧邻叙述主语，默认 80。
      speech_verbs: 言语动词词表在 ``ctx.wordlists`` 中的键名（必填）。
      speech_verb_exclusions: 言语动词误判排除短语表键名（可选）。
      character_names: 人物名词表在 ``ctx.wordlists`` 中的键名（可选；
                       不配置或词表为空时退回内置的 2~4 字中文名启发式）。
      pronouns: 代词/称谓词词表在 ``ctx.wordlists`` 中的键名（可选；
                不配置时使用内置兜底表；词表可收录人称代词、亲属称谓、
                职业/身份称谓、泛指人物等，识别后保留实际词形，如
                ``speaker="我"``/``"爸爸"``/``"老师"``）。
      colon_implied_attribution: 冒号引导句没有句首主语时，是否启用“听者线索 +
                       分句/上一叙述句主语”的保守回填，默认 true。
      paragraph_boundary_clipping: 归属上下文遇空行段落边界即截断（不从上一段
                       借言语动词/叙述主语，也不跨段抓下一段反应），默认 true。
      mask_quote_interiors: 归属前把所有引号片段内部打码（保留定界符与偏移），
                       不从任何引号内部取人名/代词/言语动词，默认 true。
      fallback_limit: 报告中保留多少条 ``[未知]`` 示例，默认 10。

    归属优先级（下文“上下文”均指打码后的叙述文本；单换行不视为段落边界）：
      1. 上下文内离引号最近的未被排除言语动词，取该分句中最早出现的人物名
         或代词/称谓词（同位置长词优先）；候选先清洗 ``对XX``、尾部助词及
         ``低声/冷笑/一声`` 等修饰。分句以介词对象开头（省略主语）时放弃
         归属；兼语结构 ``A + 兼语动词 + B + 言语动词`` 在 B 为已知人物名
         时改取 B。
         候选是代词/称谓词 → ``speaker`` 为实际词形、``matched_rule="pronoun"``；
         命中人物词表/保守中文名启发式 → ``matched_rule="explicit_name"``。
      2. 仅 ``matched_rule="comma_trailing"`` 的片段（开引号前紧邻逗号、无言语
         动词/冒号证据）：取同一句内离逗号最近、以人物名/代词开头的分句主语
         （如 ``唐妩把其中一罐递过去，「拿着。」``）；人名记 ``comma_subject``，
         代词记 ``pronoun``；允许跨单个硬换行，不跨句末标点、引号、冒号与空行。
         解析不到（主语不在词表或无主语）时直接回退 ``[未知]``，不再走 3~7，
         避免从上一句的言语动词或引号后的听者反应借主语。
      3. 开引号前紧邻冒号，且最后一小句以人物名或代词开头 → 取该主语；
         人名记 ``colon_subject``，代词记 ``pronoun``。
      4. 冒号引导句句首没有主语，但句内含“对/向/瞪着 + 已知人名”的听者线索时，
         取引导句内以人名/代词开头的逗号分句主语，或同段紧邻上一完整叙述句
         的主语（候选不能是听者本人）→ 人名记 ``colon_implied``，代词记
         ``pronoun``；受 ``colon_implied_attribution`` 开关控制。
      5. 闭引号后第一句紧邻叙述（同一空行段落内）的首个分句内的人物名/代词
         （离引号不超过 30 字）→ 人名记 ``post_quote``，代词记 ``pronoun``；
         若开引号前是以冒号结尾的引导语但第 3 步没解析出主语，则跳过此步，
         避免误判为听者。
      6. 开引号前同一空行段落内最后一个完整叙述句以人物名/代词开头 → 人名记
         ``narrative_subject``，代词记 ``pronoun``。
      以上直接取人名/代词的路径都先做定语守卫：``X的老师`` 不把 X 当说话人——
      中心语是词表称谓且后面没有紧跟另一个人名时取中心语（记 ``pronoun``），
      否则放弃（``X的声音``、``X的同学Y`` 均回退）；``X的确`` 不算定语。
      7. 其余 → ``speaker="[未知]"``、``matched_rule="fallback"``。

    本规则不改写文本、不修改 ``ctx.classifications``；每条 ``ctx.speakers`` 元素：
      ``{"start": int, "end": int, "speaker": str, "matched_rule": str}``，
    ``start``/``end`` 与对应 classification 相同，供输出规则按区间匹配。

    进入本规则时会先校验偏移完整性：若存在 ``ctx.report["quote_classify"]``
    且其中记录了 ``text_length``，该长度必须等于当前文本长度；同时每条
    ``ctx.classifications`` 的 ``start``/``end`` 必须是整数且满足
    ``0 <= start < end <= len(text)``、按 ``start`` 排序后互不重叠。任一条件
    不满足直接抛 ``ValueError``——避免在 quote_classify 与本规则之间插入改变
    文本长度的规则后，静默按错位偏移产出错误的说话人归属。

    报告写入 ``ctx.report["speaker_attribution"]``：``context_chars``、
    ``narration_chars``、``following_chars``、``colon_implied_attribution``、
    ``paragraph_boundary_clipping``、``mask_quote_interiors``、
    ``total_dialogue``、``by_rule``（各 matched_rule 命中条数）、``speaker_counts``
    （各 speaker 出现次数）、``fallback_items``（最多 ``fallback_limit`` 条
    ``[未知]`` 的上下文示例）与 ``name_overlap_warnings``（最多 20 条人名词表
    匹配区间重叠告警，仅提示歧义、不改变归属排序）。
    """

    name = "speaker_attribution"
    title = "说话人归属"

    def apply(self, text: str, ctx: Context) -> str:
        self._validate_classifications(text, ctx)
        options = self.options(ctx)
        context_chars = self._context_chars(options)
        narration_chars = self._narration_chars(options)
        following_chars = self._following_chars(options)
        colon_implied_enabled = self._colon_implied_attribution(options)
        paragraph_clipping = self._paragraph_boundary_clipping(options)
        mask_quotes = self._mask_quote_interiors(options)
        fallback_limit = self._fallback_limit(options)
        forms = speech_forms(_resolve_wordlist(options, "speech_verbs", ctx))
        exclusions = resolve_exclusions(
            options, "speech_verb_exclusions", ctx
        )
        names = self._names(options, ctx)
        pronouns = self._pronouns(options, ctx)
        scan_text = (
            _mask_quote_interiors(text, ctx.classifications)
            if mask_quotes
            else text
        )

        counts = {rule: 0 for rule in MATCHED_RULES}
        speaker_counts: dict[str, int] = {}
        fallback_items: list[dict[str, Any]] = []
        speakers: list[dict[str, Any]] = []
        for record in ctx.classifications:
            if record.get("label") != "dialogue":
                continue
            start = record.get("start")
            end = record.get("end")
            if (
                isinstance(start, bool)
                or isinstance(end, bool)
                or not isinstance(start, int)
                or not isinstance(end, int)
            ):
                raise ValueError(f"classification 的 start/end 必须是整数: {record!r}")

            window = (
                _paragraph_before(scan_text, start, context_chars)
                if paragraph_clipping
                else scan_text[max(0, start - context_chars):start]
            )

            colon_guide = _colon_guide(scan_text, start, narration_chars)
            colon_sentence = colon_guide[0] if colon_guide is not None else None

            resolved = _from_context(window, forms, names, exclusions, pronouns)
            if resolved is not None:
                speaker, matched_rule = _speaker_from_mentions(
                    resolved, "explicit_name"
                )
            else:
                resolved = (
                    _subject_from_start(colon_sentence, names, pronouns)
                    if colon_sentence is not None
                    else None
                )
                if resolved is not None:
                    speaker, matched_rule = _speaker_from_mentions(
                        resolved, "colon_subject"
                    )
                else:
                    implied = None
                    if colon_implied_enabled and colon_guide is not None:
                        implied = _from_colon_implied(
                            scan_text,
                            colon_guide[1],
                            colon_guide[0],
                            narration_chars,
                            names,
                            pronouns,
                        )
                    if implied is not None:
                        speaker, matched_rule = _speaker_from_mentions(
                            implied, "colon_implied"
                        )
                    else:
                        following = _from_following_narration(
                            scan_text,
                            end,
                            following_chars,
                            names,
                            pronouns,
                            clip_paragraph=paragraph_clipping,
                        )
                        if colon_sentence is not None:
                            # 冒号引导语没解析出主语时，引号后的叙述常是在写
                            # 听者的反应；只有叙述主语未在该引导句里出现（不是
                            # 已提到的宾语）才采信。
                            if (
                                following is not None
                                and following[1] == "name"
                                and following[0] not in colon_sentence
                            ):
                                resolved = following
                            else:
                                resolved = None
                        else:
                            resolved = following
                        if resolved is not None:
                            speaker, matched_rule = _speaker_from_mentions(
                                resolved, "post_quote"
                            )
                        else:
                            resolved = _from_previous_sentence(
                                scan_text,
                                start,
                                narration_chars,
                                names,
                                pronouns,
                                clip_paragraph=paragraph_clipping,
                            )
                            if resolved is not None:
                                speaker, matched_rule = _speaker_from_mentions(
                                    resolved, "narrative_subject"
                                )
                            else:
                                speaker, matched_rule = (
                                    UNKNOWN_SPEAKER,
                                    "fallback",
                                )

            # 逗号尾置台词（comma_trailing）没有言语动词/冒号证据，只认逗号前同一句内
            # 离逗号最近的分句主语；解析不到（主语不在词表/无主语）时直接回退 [未知]，
            # 不再从上一句的言语动词或引号后的听者反应借主语。
            if record.get("matched_rule") == "comma_trailing":
                comma_resolved = _from_comma_clause(
                    scan_text, start, narration_chars, names, pronouns
                )
                if comma_resolved is not None:
                    speaker, matched_rule = _speaker_from_mentions(
                        comma_resolved, "comma_subject"
                    )
                else:
                    speaker, matched_rule = UNKNOWN_SPEAKER, "fallback"

            speakers.append(
                {
                    "start": start,
                    "end": end,
                    "speaker": speaker,
                    "matched_rule": matched_rule,
                }
            )
            counts[matched_rule] += 1
            speaker_counts[speaker] = speaker_counts.get(speaker, 0) + 1
            if matched_rule == "fallback" and len(fallback_items) < fallback_limit:
                fallback_items.append(
                    {
                        "start": start,
                        "end": end,
                        "content": str(record.get("content", "")),
                        "previous": text[max(0, start - 30):start],
                        "next": text[end:end + 30],
                    }
                )

        ctx.speakers.extend(speakers)
        ctx.report[self.name] = {
            "context_chars": context_chars,
            "narration_chars": narration_chars,
            "following_chars": following_chars,
            "colon_implied_attribution": colon_implied_enabled,
            "paragraph_boundary_clipping": paragraph_clipping,
            "mask_quote_interiors": mask_quotes,
            "total_dialogue": len(speakers),
            "by_rule": counts,
            "speaker_counts": speaker_counts,
            "fallback_items": fallback_items,
            "name_overlap_warnings": _name_overlap_warnings(text, names),
        }
        return text

    @staticmethod
    def _validate_classifications(text: str, ctx: Context) -> None:
        """校验 classifications 的偏移与当前文本一致，防止规则顺序错位后静默归属。"""
        length = len(text)
        quote_report = ctx.report.get("quote_classify")
        recorded_length: object = None
        if isinstance(quote_report, Mapping):
            recorded_length = quote_report.get("text_length")
            if (
                isinstance(recorded_length, int)
                and not isinstance(recorded_length, bool)
                and recorded_length != length
            ):
                raise ValueError(
                    "quote_classify 记录的分类文本长度与 speaker_attribution 当前"
                    f"文本长度不一致（分类时 {recorded_length}，当前 {length}）；"
                    "speaker_attribution 必须紧跟 quote_classify，两者之间不能"
                    "插入改变文本长度的规则"
                )

        spans: list[tuple[int, int]] = []
        for record in ctx.classifications:
            if not isinstance(record, Mapping):
                raise ValueError(
                    f"ctx.classifications 的条目必须是映射，实际为 {record!r}"
                )
            start = record.get("start")
            end = record.get("end")
            if (
                isinstance(start, bool)
                or isinstance(end, bool)
                or not isinstance(start, int)
                or not isinstance(end, int)
                or not (0 <= start < end <= length)
            ):
                raise ValueError(
                    "ctx.classifications 的 start/end 与当前文本不一致；"
                    "speaker_attribution 必须在 quote_classify 之后运行，"
                    "且两者之间不能有改变文本长度的规则"
                    f"（问题条目: {record!r}，文本长度 {length}，"
                    "quote_classify 记录的长度 "
                    f"{recorded_length if recorded_length is not None else '（无）'}）"
                )
            spans.append((start, end))

        previous_end = 0
        for start, end in sorted(spans):
            if start < previous_end:
                raise ValueError(
                    "ctx.classifications 的 start/end 区间互相重叠；"
                    f"文本长度 {length}，区间 {spans!r}"
                )
            previous_end = end

    @staticmethod
    def _context_chars(options: Mapping[str, Any]) -> int:
        return _non_negative_int(
            options, "context_chars", 30
        )

    @staticmethod
    def _narration_chars(options: Mapping[str, Any]) -> int:
        return _non_negative_int(options, "narration_chars", 120)

    @staticmethod
    def _following_chars(options: Mapping[str, Any]) -> int:
        return _non_negative_int(options, "following_chars", 80)

    @staticmethod
    def _colon_implied_attribution(options: Mapping[str, Any]) -> bool:
        value = options.get("colon_implied_attribution", True)
        if not isinstance(value, bool):
            raise ValueError(
                "config.speaker_attribution.colon_implied_attribution 必须是布尔值，"
                f"实际为 {value!r}"
            )
        return value

    @staticmethod
    def _paragraph_boundary_clipping(options: Mapping[str, Any]) -> bool:
        value = options.get("paragraph_boundary_clipping", True)
        if not isinstance(value, bool):
            raise ValueError(
                "config.speaker_attribution.paragraph_boundary_clipping 必须是"
                f"布尔值，实际为 {value!r}"
            )
        return value

    @staticmethod
    def _mask_quote_interiors(options: Mapping[str, Any]) -> bool:
        value = options.get("mask_quote_interiors", True)
        if not isinstance(value, bool):
            raise ValueError(
                "config.speaker_attribution.mask_quote_interiors 必须是布尔值，"
                f"实际为 {value!r}"
            )
        return value

    @staticmethod
    def _fallback_limit(options: Mapping[str, Any]) -> int:
        return _non_negative_int(options, "fallback_limit", 10)

    @staticmethod
    def _names(options: Mapping[str, Any], ctx: Context) -> list[str]:
        reference = options.get("character_names")
        if reference is None:
            return []
        if not isinstance(reference, str) or not reference:
            raise ValueError(
                "config.speaker_attribution.character_names 必须配置为 "
                "wordlists 中的词表名"
            )
        if reference not in ctx.wordlists:
            available = "、".join(ctx.wordlists) or "（无）"
            raise ValueError(
                f"config.speaker_attribution.character_names 引用了未加载的词表 "
                f"{reference!r}；可用词表: {available}"
            )
        return ctx.wordlists[reference]

    @staticmethod
    def _pronouns(
        options: Mapping[str, Any], ctx: Context
    ) -> _PronounMatcher:
        reference = options.get("pronouns")
        if reference is None:
            return _PronounMatcher(_DEFAULT_PRONOUNS)
        if not isinstance(reference, str) or not reference:
            raise ValueError(
                "config.speaker_attribution.pronouns 必须配置为 wordlists 中的词表名"
            )
        if reference not in ctx.wordlists:
            available = "、".join(ctx.wordlists) or "（无）"
            raise ValueError(
                f"config.speaker_attribution.pronouns 引用了未加载的词表 "
                f"{reference!r}；可用词表: {available}"
            )
        return _PronounMatcher(ctx.wordlists[reference])


def _non_negative_int(
    options: Mapping[str, Any], key: str, default: int
) -> int:
    value = options.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            f"config.speaker_attribution.{key} 必须是 >= 0 的整数，"
            f"实际为 {value!r}"
        )
    return value

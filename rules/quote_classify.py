"""引号片段分类规则：只产出结构化分类，不改写文本。"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from core.rule_base import Context, Rule
from rules.quote_fragments import scan_quotes
from rules.speech_utils import (
    excluded_hit_counts,
    exclusion_spans,
    find_speech_hit,
    resolve_exclusions,
    speech_forms,
)

LABELS = ("dialogue", "special", "unknown")
MATCHED_RULE_KINDS = (
    "non_dialogue_quote",
    "speech_verb",
    "colon",
    "standalone_line",
    "non_dialogue_pattern",
    "post_quote_trigger",
    "line_start_quote",
    "non_dialogue_trigger",
    "post_speech_verb",
    "short_quote",
    "adjacent_dialogue",
    "comma_trailing",
    "consistent_special",
    "fallback",
)
_UNKNOWN_RIGHT_CHARS = 20
_COLON_CHARS = (":", "：")
_SHORT_QUOTE_MAX = 2
_QUOTE_CHARS = frozenset("“”‘’「」『』\"'＂＇")

# 右侧标签动词（post_speech_verb）：闭引号后同一句内“主语 + 言语动词”收尾的窗口长度与截断符。
_POST_SPEECH_MAX_CHARS = 24
_POST_SPEECH_STOP_CHARS = frozenset("\n\r。！？!?；;，,：:「」『』“”\"'＂＇")
# 逗号尾置台词（comma_trailing）：排除“列举/指称”前分句的框架词。
_TRAILING_CLAUSE_BREAKS = frozenset("\n\r。！？!?；;：:「」『』“”\"'＂＇")
_TRAILING_EXCLUDE_RE = re.compile(
    r"(?:：|:|分别是|写着|字样|大字|小字|标语|招牌|标题|口号"
    r"|(?:[一二两三四五六七八九十百\d]+|[几半])\s*个?\s*(?:字|词))"
)
# 闭引号后同一行紧跟列举接续词（“「红富士」和青苹果…”）时不算台词。
_TRAILING_LIST_AFTER_RE = re.compile(r"^(?:以及|还有|和|与|及|或|、|；|;|等)")

# 引号片段的定位与配对由 rules.quote_fragments.scan_quotes 负责（方向性引号走 LIFO
# 栈配对，直引号走逐行正则）：未闭合的开引号不会再借用后文的闭引号，原样留在文本里，
# 只在报告里计数 unclosed_open / orphan_close，不进入 ctx.classifications。


def _has_letter_or_digit(text: str) -> bool:
    """是否至少含一个文字（Unicode L*）或数字（N*）字符；纯标点/空白/空串返回 False。"""
    return any(unicodedata.category(ch)[0] in ("L", "N") for ch in text)


def _has_punctuation(text: str) -> bool:
    """Unicode 标点（P*）或符号（S*，如 ~、～、＋）均视为标点。"""
    return any(unicodedata.category(ch)[0] in ("P", "S") for ch in text)


def _follows_colon(text: str, start: int) -> bool:
    """开引号前跳过空白/换行后，是否紧跟冒号。"""
    index = start - 1
    while index >= 0 and text[index].isspace():
        index -= 1
    return index >= 0 and text[index] in _COLON_CHARS


def _ordered_words(words: Iterable[str]) -> list[str]:
    ordered = list(dict.fromkeys(word for word in words if word))
    ordered.sort(key=len, reverse=True)
    return ordered


def _trigger_hits(trigger: str, context: str) -> bool:
    """触发词命中：多字词在上下文窗口内即可；单字词须紧邻开引号前（允许空白）。

    单字词（如“的”“成”）在窗口中任意位置匹配容易误伤（“我的天啊”“成功”），
    因此只在排除尾部空白后紧邻开引号时命中。
    """
    if len(trigger) == 1:
        return context.rstrip().endswith(trigger)
    return trigger in context


def _post_quote_trigger(
    text: str, end: int, triggers: list[str]
) -> str | None:
    """返回紧跟在闭引号之后的后置触发词（允许行内空格/制表符/全角空格）。"""
    rest = text[end:].lstrip(" \t\u3000")
    for trigger in triggers:
        if trigger and rest.startswith(trigger):
            return trigger
    return None


def _post_speech_tag(
    text: str,
    end: int,
    forms: list[str],
    exclusions: list[str],
) -> tuple[str | None, str | None]:
    """闭引号后同一分句内“标签动词收尾”的言语动词命中。

    返回 ``(命中形式, 被排除短语)``：
      - 命中：闭引号后跳过空白与一个前导逗号，取到第一个分句/句末标点/下一个引号为止，
        分句以某个言语动词形式收尾且未被排除（如 ``」许嘉怡问。``、``」她说，然后…``）；
      - 被排除：分句以言语动词收尾但该命中落在 ``exclusions`` 短语内
        （如 ``」我不知道。`` 中的 ``知道`` 覆盖 ``道``），仅用于报告统计。
      - 相邻引号（``」」``、``」“…”``）与行尾一律不命中。
    """
    rest = text[end : end + _POST_SPEECH_MAX_CHARS]
    stripped = rest.lstrip(" \t\u3000")
    if not stripped or stripped[0] in _QUOTE_CHARS or stripped[0] in "\n\r":
        return None, None
    if stripped[0] in "，,":
        stripped = stripped[1:].lstrip(" \t\u3000")
        if not stripped or stripped[0] in _QUOTE_CHARS or stripped[0] in "\n\r":
            return None, None

    seg_end = len(stripped)
    for index, ch in enumerate(stripped):
        if ch in _POST_SPEECH_STOP_CHARS:
            seg_end = index
            break
    seg = stripped[:seg_end].strip()
    if not seg:
        return None, None

    spans = exclusion_spans(seg, exclusions)
    for form in forms:
        if not form or not seg.endswith(form):
            continue
        index = len(seg) - len(form)
        covered = next(
            (
                phrase
                for start, stop, phrase in spans
                if start <= index and index + len(form) <= stop
            ),
            None,
        )
        if covered is not None:
            return None, covered
        return form, None
    return None, None


def _comma_trailing_dialogue(
    content: str,
    text: str,
    start: int,
    end: int,
) -> tuple[bool, str | None]:
    """开引号前紧邻逗号、前分句不是指称框架，且引号内容像台词。

    闭引号后到行尾只剩空白（尾置）或同一行紧跟叙述（行内，如
    ``挠了挠头，「…」他从口袋里…``）都算；同一行紧跟列举接续词
    （``「红富士」和青苹果``）不算。

    返回 ``(是否命中, 未命中原因)``；原因用于报告：``frame``（前分句是「写着/分别是/
    数量+字词」这类指称框架）、``adjacent_quote``（逗号前是闭引号，属并列接续）、
    ``short_content``（内容长度 <= 2 且不含标点）、``list_after``（闭引号后同行
    紧跟列举接续词）。
    """
    before = text[:start].rstrip(" \t\u3000")
    if not before or before[-1] not in "，,":
        return False, None
    after = text[end:].lstrip(" \t\u3000")
    if after and _TRAILING_LIST_AFTER_RE.match(after):
        return False, "list_after"
    if not (len(content) > _SHORT_QUOTE_MAX or _has_punctuation(content)):
        return False, "short_content"

    comma_index = len(before) - 1
    clause_start = 0
    for index in range(comma_index - 1, -1, -1):
        if text[index] in _TRAILING_CLAUSE_BREAKS:
            clause_start = index + 1
            break
    clause = text[clause_start:comma_index].strip()
    if not clause:
        return False, "adjacent_quote"
    if _TRAILING_EXCLUDE_RE.search(clause):
        return False, "frame"
    return True, None


_PATTERN_RIGHT_CHARS = 64
_CompiledPattern = tuple[
    str, re.Pattern[str] | None, re.Pattern[str] | None
]


def _compile_patterns(
    options: Mapping[str, Any],
) -> list[_CompiledPattern]:
    """解析并编译 ``non_dialogue_patterns`` 上下文结构模板。

    每项为 ``{"name": 可选, "before": 正则(可选), "after": 正则(可选)}``，
    至少配置 ``before`` / ``after`` 之一；``name`` 缺省为 ``pattern_<序号>``。
    """
    raw = options.get("non_dialogue_patterns")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(
            "config.quote_classify.non_dialogue_patterns 必须是列表，"
            f"实际为 {type(raw).__name__}"
        )

    compiled: list[_CompiledPattern] = []
    names: set[str] = set()
    for index, item in enumerate(raw, start=1):
        where = f"config.quote_classify.non_dialogue_patterns[{index}]"
        if not isinstance(item, Mapping):
            raise ValueError(f"{where} 必须是包含 name/before/after 的映射")
        extra = sorted(set(item) - {"name", "before", "after"})
        if extra:
            raise ValueError(
                f"{where} 含未知字段 {extra}；仅支持 name/before/after"
            )
        raw_name = item.get("name")
        if raw_name is None:
            name = f"pattern_{index}"
        elif isinstance(raw_name, str) and raw_name.strip():
            name = raw_name.strip()
        else:
            raise ValueError(f"{where}.name 必须是非空字符串")
        if name in names:
            raise ValueError(f"{where}.name 重复: {name!r}")
        names.add(name)

        before = item.get("before")
        after = item.get("after")
        if before is None and after is None:
            raise ValueError(f"{where}（{name}）至少需要配置 before 或 after 之一")
        parts: list[re.Pattern[str] | None] = []
        for key, value in (("before", before), ("after", after)):
            if value is None:
                parts.append(None)
                continue
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{where}.{key} 必须是非空正则字符串")
            try:
                parts.append(re.compile(value))
            except re.error as exc:
                raise ValueError(f"{where}.{key} 正则无效: {exc}") from exc
        compiled.append((name, parts[0], parts[1]))
    return compiled


def _window_before(text: str, start: int, max_chars: int) -> str:
    """取开引号前至多 ``max_chars`` 个字符；CRLF 按 1 个换行计数并归一为 ``\\n``。

    否则 ``\\r`` 会白占窗口预算，使同一内容在 LF 与 CRLF 文本里得到不同上下文。
    """
    if max_chars <= 0:
        return ""
    index = start
    remaining = max_chars
    while index > 0 and remaining > 0:
        if text[index - 1] == "\n" and index >= 2 and text[index - 2] == "\r":
            index -= 2
        else:
            index -= 1
        remaining -= 1
    return text[index:start].replace("\r\n", "\n")


def _window_after(text: str, end: int, max_chars: int) -> str:
    """取闭引号后至多 ``max_chars`` 个字符；CRLF 按 1 个换行计数并归一为 ``\\n``。"""
    if max_chars <= 0:
        return ""
    index = end
    remaining = max_chars
    length = len(text)
    while index < length and remaining > 0:
        if text[index] == "\r" and index + 1 < length and text[index + 1] == "\n":
            index += 2
        else:
            index += 1
        remaining -= 1
    return text[end:index].replace("\r\n", "\n")


def _match_patterns(
    patterns: list[_CompiledPattern], context: str, right: str
) -> tuple[str | None, str | None]:
    """返回 ``(含 after 的模板名, 仅 before 的模板名)``，各自按配置顺序取首个命中。

    含 ``after`` 的模板（可同时配 ``before``）：``after`` 须在闭引号后的右窗口
    命中，若配了 ``before`` 还须在开引号前左窗口命中；仅 ``before`` 的模板只看左窗口。
    """
    after_name: str | None = None
    before_name: str | None = None
    for name, before_re, after_re in patterns:
        if after_re is not None:
            if after_name is not None:
                continue
            if not after_re.search(right):
                continue
            if before_re is not None and not before_re.search(context):
                continue
            after_name = name
            continue
        if (
            before_name is None
            and before_re is not None
            and before_re.search(context)
        ):
            before_name = name
    return after_name, before_name


def _consistency_key(content: str) -> str:
    """一致性传播的归并键：忽略首尾空白并把连续空白（含换行）折叠为单空格。"""
    return " ".join(content.split())


def _propagate_special(
    records: list[dict[str, Any]], counts: dict[str, int]
) -> int:
    """全文一致传播：相同引号内容只要有一次首轮判为 special，其余 unknown 继承 special。

    只覆盖 ``unknown``（没有上下文线索）的片段，不覆盖已判为 ``dialogue`` 的片段；
    继承后的 ``matched_rule`` 记为 ``consistent_special:<源规则>``。
    """
    sources: dict[str, str] = {}
    for record in records:
        if record["label"] != "special":
            continue
        key = _consistency_key(str(record["content"]))
        if key and key not in sources:
            sources[key] = str(record["matched_rule"])

    propagated = 0
    for record in records:
        if record["label"] != "unknown":
            continue
        key = _consistency_key(str(record["content"]))
        source_rule = sources.get(key)
        if not source_rule:
            continue
        record["label"] = "special"
        record["matched_rule"] = f"consistent_special:{source_rule}"
        propagated += 1

    if propagated:
        counts["unknown"] -= propagated
        counts["special"] += propagated
    return propagated


def _is_standalone_line(text: str, start: int, end: int) -> bool:
    """引号片段是否独占一整行（忽略行首尾空白）。"""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    return not text[line_start:start].strip() and not text[end:line_end].strip()


def _is_line_start_quote(text: str, start: int, end: int) -> bool:
    """引号位于行首（允许行首空白）且闭合后紧跟非引号文本（叙述/言语动词）。

    行尾只有空白的是整行引号，交给 ``standalone_line``；闭合后紧跟另一引号
    （如 ``“甲”“乙”``）不算后接叙述。引号内长度与标点条件在 ``_classify`` 中判断。
    """
    line_start = text.rfind("\n", 0, start) + 1
    if text[line_start:start].strip():
        return False
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    index = end
    while index < line_end and text[index].isspace():
        index += 1
    if index >= line_end:
        return False
    return text[index] not in _QUOTE_CHARS


@dataclass(frozen=True)
class _Signals:
    """单条引号片段的全部判定证据，供 ``_classify`` 按固定优先级裁决。"""

    content: str
    context: str
    colon_adjacent: bool
    standalone_line: bool
    line_start_quote: bool
    after_pattern: str | None
    post_trigger: str | None
    before_pattern: str | None
    speech_hit: tuple[int, int, str] | None
    triggers: list[str]
    non_dialogue_quote: str | None = None
    post_speech_hit: str | None = None
    comma_trailing: bool = False
    # 紧贴在前一个 dialogue 片段之后时，前段的规则类别（如 ``colon``）；不紧贴或前段非
    # dialogue 时为 None。
    adjacent_source: str | None = None


def _classify(signals: _Signals) -> tuple[str, str]:
    """按优先级返回 ``(label, matched_rule)``。"""
    # 用户显式维护的非对话引号词表优先级最高：即使命中言语动词或冒号也不当台词。
    if signals.non_dialogue_quote is not None:
        return "special", f"non_dialogue_quote:{signals.non_dialogue_quote}"
    if signals.speech_hit is not None:
        return "dialogue", f"speech_verb:{signals.speech_hit[2]}"
    if signals.colon_adjacent:
        return "dialogue", "colon"
    if signals.standalone_line:
        return "dialogue", "standalone_line"
    # 闭引号后直接命中结构模板或“的/地/得/一样/之类”等后置触发词时，引号作定语/称谓，
    # 优先按 special；否则行首的“「绰号」的某某……”会被误判为 line_start_quote 对话。
    if signals.after_pattern is not None:
        return "special", f"non_dialogue_pattern:{signals.after_pattern}"
    if signals.post_trigger is not None:
        return "special", f"post_quote_trigger:{signals.post_trigger}"
    if signals.line_start_quote and (
        len(signals.content) > _SHORT_QUOTE_MAX
        or _has_punctuation(signals.content)
    ):
        return "dialogue", "line_start_quote"
    if signals.before_pattern is not None:
        return "special", f"non_dialogue_pattern:{signals.before_pattern}"
    for trigger in signals.triggers:
        if _trigger_hits(trigger, signals.context):
            return "special", f"non_dialogue_trigger:{trigger}"
    # 右侧“人名/代词 + 言语动词”标签（如 `「……」许嘉怡问。`）先于短引号判定，
    # 让 `「好」他说。` 落 dialogue 而非被 short_quote 吞成 special。
    if signals.post_speech_hit is not None:
        return "dialogue", f"post_speech_verb:{signals.post_speech_hit}"
    if (
        len(signals.content) <= _SHORT_QUOTE_MAX
        and not _has_punctuation(signals.content)
    ):
        return "special", "short_quote"
    # 相邻引号继承：紧贴在前一个 dialogue 片段之后的引号（纯标点/空内容除外）视作
    # 连续对白；排在 short_quote 之后，一字短回应（「嗯」「好」）仍按 short_quote 处理。
    if signals.adjacent_source is not None and _has_letter_or_digit(
        signals.content
    ):
        return "dialogue", f"adjacent_dialogue:{signals.adjacent_source}"
    # 逗号尾置台词：仅接住走到这里的 unknown（short_quote 等既有 special 不受影响）。
    if signals.comma_trailing:
        return "dialogue", "comma_trailing"
    return "unknown", "fallback"


def _resolve_wordlist(
    options: Mapping[str, Any], option_name: str, ctx: Context
) -> list[str]:
    reference = options.get(option_name)
    if not isinstance(reference, str) or not reference:
        raise ValueError(
            f"config.quote_classify.{option_name} 必须配置为 wordlists 中的词表名"
        )
    if reference not in ctx.wordlists:
        available = "、".join(ctx.wordlists) or "（无）"
        raise ValueError(
            f"config.quote_classify.{option_name} 引用了未加载的词表 {reference!r}；"
            f"可用词表: {available}"
        )
    return ctx.wordlists[reference]


class QuoteClassifyRule(Rule):
    """定位引号片段并按上下文分类，结果追加到 ``ctx.classifications``。

    配置（``config.quote_classify``）：
      context_chars: 向前取多少个字符作为上下文 N，默认 8，须为 >= 0 的整数；
                       窗口按字符计，CRLF 算一个换行（``\r`` 不占用额外预算）。
      speech_verbs: 言语动词词表在 ``ctx.wordlists`` 中的键名（必填）。
      non_dialogue_triggers: 非对话触发词表在 ``ctx.wordlists`` 中的键名（必填）。
        多字触发词在上下文窗口内任意位置匹配即可（如“所谓”“是个”）；
        单字触发词（如“的”“成”）只在其紧邻开引号前（允许空白）时生效。
      post_quote_triggers: 后置触发词表键名（可选）；闭引号后紧随 ``的/一样/之类``
        等词时（如 ``“蒸汽姬”的许嘉怡``），引号通常是定语或称谓而非台词。
      non_dialogue_quotes: 非对话引号词表键名（可选）；一行一个专名/书名/引用短语，
        与引号内文本精确匹配（忽略所有空白，含换行），命中即判 ``special``
        并内联回旁白，优先级高于言语动词、冒号与结构模板。
      non_dialogue_patterns: 可选的结构模板列表；每项为映射，字段：
        ``name``（可选，默认 ``pattern_<序号>``，须唯一）、
        ``before``（可选，正则，匹配开引号前窗口，建议用 ``$`` 锚定引号前）、
        ``after``（可选，正则，匹配闭引号后最多 64 字符，建议用 ``^`` 锚定引号后），
        至少配置 ``before`` 或 ``after`` 之一。含 ``after`` 的模板（可同时配
        ``before``，两者都须命中）在行首分支之前判定；仅 ``before`` 的模板在
        行首分支之后、词表触发词之前判定；命中 ``matched_rule="non_dialogue_pattern:<name>"``。
      consistency_propagation: 是否开启全文一致性传播，布尔值，默认 ``true``；
        同一引号内容（忽略首尾与连续空白）只要有一次首轮判为 ``special``，
        其余原本 ``unknown`` 的相同片段继承 ``special``，但不覆盖 ``dialogue``。
      speech_verb_exclusions: 言语动词误判排除短语表键名（可选）；短语出现区间
        覆盖到某个言语动词时（如 ``呐喊`` 中的 ``喊``、``喝了一口`` 中的
        ``喝``、``知道`` 中的 ``道``），该次命中被忽略并继续寻找其它命中；
        该词表同时用于左侧上下文窗口与右侧标签动词的排除。
      post_speech_verb: 是否启用右侧标签动词证据，布尔值，默认 ``true``；
        闭引号后同一分句内以言语动词收尾（如 ``「……」许嘉怡问。``、
        ``「……」她说，然后把伞递过去。``，右侧可带一个前导逗号），且分句首
        不是引号、命中未被排除短语覆盖时，判 ``dialogue`` 并记
        ``post_speech_verb:<命中形式>``；仅排在既有触发词/结构模板之后，
        用于接住原本会落 ``short_quote``/``unknown`` 的尾置标签。
      comma_trailing_dialogue: 是否启用逗号尾置台词证据，布尔值，默认 ``true``；
        开引号前紧邻逗号、引号内长度 > 2 或含标点时，判 ``dialogue`` 并记
        ``comma_trailing``；仅紧贴 ``fallback`` 之前，只改写原本 ``unknown`` 的片段。
        闭引号后到行尾只剩空白（尾置）或同一行紧跟叙述（行内）都算；排除
        “写着/分别是/冒号/数量+字”这类指称框架前分句、“闭引号+逗号”的并列接续，
        以及闭引号后同行紧跟“和/与/及/以及/或/、/；/等”的列举接续。
      adjacent_dialogue: 是否启用相邻引号继承，布尔值，默认 ``true``；
        当前片段紧贴（零间隙）在前一个已判 ``dialogue`` 的闭合片段之后、
        且引号内容至少含一个文字或数字字符（非纯标点/空内容）时，判 ``dialogue``
        并记 ``adjacent_dialogue:<前段规则类别>``（如 ``adjacent_dialogue:colon``）；
        排在 ``short_quote`` 之后、``comma_trailing`` 之前：一字短回应仍走
        ``short_quote``，显式的词表/模板/后置触发词证据仍然优先。
      unknown_report_limit: 报告中保留多少条 ``unknown`` 明细（含左右上下文），
        默认 20，须为 >= 0 的整数。
    词表文件路径统一在 YAML 顶层 ``wordlists`` 中配置，本规则不写死任何路径或词表名。

    判定优先级：
      1. 引号内文本命中 ``non_dialogue_quotes`` 词表 → ``special``
         （最高优先级，用户显式指定的专名/引用不会被言语动词或冒号覆盖）
      2. 上下文含未被排除的言语动词（核心词及派生的 ``XX道``）→ ``dialogue``
      3. 开引号前跳过空白/换行后紧跟冒号（``:`` / ``：``）→ ``dialogue``
      4. 引号片段独占一整行（忽略行首尾空白）→ ``dialogue``
      5. 闭引号后的结构模板（含 ``after``）或后置触发词
         （``的/地/得/一样/之类/这句话…``）→ ``special``
         （先于行首分支，避免行首“「绰号」的某某……”被误判为对话）
      6. 行首引号（允许行首空白）且闭合后紧跟非引号文本，且引号内长度 > 2
         或含标点 → ``dialogue``
      7. 仅匹配开引号前的结构模板 → 非对话触发词
         （多字窗口内匹配 / 单字紧邻匹配）→ ``special``
      8. 右侧同一分句以未被排除的言语动词收尾（``post_speech_verb=true``）
         → ``dialogue``
      9. 引号内长度 <= 2 且不含标点 → ``special``
     10. 紧贴前一个 ``dialogue`` 片段且内容含文字/数字（``adjacent_dialogue=true``）
         → ``dialogue``
     11. 逗号尾置台词（``comma_trailing_dialogue=true``）且前分句不是指称/列举
         框架、闭引号后同行不是列举接续 → ``dialogue``
     12. 其余 → ``unknown``

    后处理（``consistency_propagation=true``）：全文相同引号内容若有一次首轮为
    ``special``，其余 ``unknown`` 继承 ``special``（``consistent_special:<源规则>``）。

    每条结果的字段：
      start / end: 整个引号片段（含首尾引号）在传入文本中的半开区间偏移。
      content:     引号内文本。
      context:     开引号前最多 N 个字符的原文（不 strip）。
      label:       ``dialogue`` / ``special`` / ``unknown``。
      matched_rule: ``non_dialogue_quote:<词条>``、``speech_verb:<命中形式>``、
                    ``colon``、``standalone_line``、``line_start_quote``、
                    ``non_dialogue_pattern:<模板名>``、
                    ``non_dialogue_trigger:<触发词>``、``post_quote_trigger:<触发词>``、
                    ``post_speech_verb:<命中形式>``、``short_quote``、
                    ``adjacent_dialogue:<前段规则类别>``、
                    ``comma_trailing``、``consistent_special:<源 matched_rule>`` 或 ``fallback``。

    引号覆盖与配对：中文弯引号（``“”`` / ``‘’``）、直角引号（``「」`` / ``『』``）
    按 LIFO 栈配对——闭引号只配最近的同族未闭合开引号，被外层包住的内层嵌套仍只算
    外层一个片段；英文直引号（``"..."`` / ``'...'``）及全角直引号沿用逐行内的正则配对，
    英文引号内部的撇号（如 ``Don't`` / ``John's``）不会被误作闭合引号。
    未闭合的开引号不会再借用后文的闭引号吞并中间正文：它们原样留在文本里，
    不产生分类记录，只在报告里计数 ``unclosed_open``；配不到同族开引号的闭引号
    同样留在文本里，只计数 ``orphan_close``。

    本规则原样返回文本，不修改字符；报告写入 ``ctx.report["quote_classify"]``：
    ``text_length``（分类时的文本长度，供后续只读规则校验偏移是否仍与文本一致）、
    ``context_chars``、``total``、``counts``、``propagated``、``by_matched_rule``
    （各匹配规则类别条数）、``speech_verb_hits`` / ``speech_verb_excluded``
    （各言语动词命中与被排除短语命中次数）、``trigger_hits``、
    ``post_quote_trigger_hits``、``pattern_hits``、``non_dialogue_quote_hits``
    （各词/模板命中次数）、``post_speech_verb_hits``（各右侧标签动词命中次数）、
    ``post_speech_verb_rejected``（右侧动词被排除短语挡掉、仍落 unknown 的次数，
    按短语计数）、``comma_trailing_hits``（逗号尾置台词命中条数）、
    ``comma_trailing_rejected``（结构像尾置但被 ``frame``/``adjacent_quote``/
    ``short_content``/``list_after`` 挡掉、仍落 unknown 的次数）、
    ``adjacent_dialogue_hits``（按前段规则类别计数的相邻继承命中次数）、
    ``adjacent_dialogue_rejected``（紧邻但没救成、仍落 unknown 的次数：``pure_punctuation``
    为纯标点/空内容，``prev_unknown`` / ``prev_special`` 为前段不是 dialogue）、
    ``unclosed_open``（未闭合开引号个数）、
    ``orphan_close``（孤儿闭引号个数）、
    ``unknown_items``（最多 ``unknown_report_limit`` 条 unknown 的左右上下文）与
    ``unknown_omitted``（未列入明细的 unknown 条数）。
    """

    name = "quote_classify"
    title = "引号分类"

    def apply(self, text: str, ctx: Context) -> str:
        options = self.options(ctx)
        context_chars = self._context_chars(options)
        unknown_report_limit = self._unknown_report_limit(options)
        quote_words = self._non_dialogue_quotes(options, ctx)
        forms = speech_forms(_resolve_wordlist(options, "speech_verbs", ctx))
        exclusions = resolve_exclusions(
            options, "speech_verb_exclusions", ctx
        )
        triggers = _ordered_words(
            _resolve_wordlist(options, "non_dialogue_triggers", ctx)
        )
        post_triggers = self._post_triggers(options, ctx)
        patterns = _compile_patterns(options)
        consistency_propagation = self._consistency_propagation(options)
        post_speech_enabled = self._bool_option(
            options, "post_speech_verb", True
        )
        comma_trailing_enabled = self._bool_option(
            options, "comma_trailing_dialogue", True
        )
        adjacent_enabled = self._bool_option(options, "adjacent_dialogue", True)

        records: list[dict[str, Any]] = []
        counts = {label: 0 for label in LABELS}
        speech_verb_hits: dict[str, int] = {}
        speech_verb_excluded: dict[str, int] = {}
        trigger_hits: dict[str, int] = {}
        post_trigger_hits: dict[str, int] = {}
        pattern_hits: dict[str, int] = {}
        non_dialogue_quote_hits: dict[str, int] = {}
        post_speech_verb_hits: dict[str, int] = {}
        post_speech_verb_rejected: dict[str, int] = {}
        comma_trailing_hits = 0
        comma_trailing_rejected: dict[str, int] = {}
        adjacent_dialogue_hits: dict[str, int] = {}
        adjacent_dialogue_rejected: dict[str, int] = {}

        scan = scan_quotes(text)
        for start, end in scan.fragments:
            fragment = text[start:end]
            content = fragment[1:-1]
            # 相邻继承只看前一个已闭合片段的最终标签与类别；传播阶段不会把 dialogue 改掉，
            # 所以此处看到的标签就是最终标签。
            previous = records[-1] if records else None
            adjacent = previous is not None and previous["end"] == start
            previous_label = str(previous["label"]) if adjacent else None
            adjacent_source: str | None = None
            if adjacent_enabled and adjacent and previous_label == "dialogue":
                adjacent_source = str(previous["matched_rule"]).partition(":")[0]
            context = _window_before(text, start, context_chars)
            colon_adjacent = _follows_colon(text, start)
            standalone_line = _is_standalone_line(text, start, end)
            line_start_quote = _is_line_start_quote(text, start, end)
            post_trigger = _post_quote_trigger(text, end, post_triggers)
            after_pattern, before_pattern = _match_patterns(
                patterns,
                context,
                _window_after(text, end, _PATTERN_RIGHT_CHARS),
            )
            speech_hit = find_speech_hit(context, forms, exclusions)
            if speech_hit is not None:
                form = speech_hit[2]
                speech_verb_hits[form] = speech_verb_hits.get(form, 0) + 1
            for phrase, count in excluded_hit_counts(
                context, forms, exclusions
            ).items():
                speech_verb_excluded[phrase] = (
                    speech_verb_excluded.get(phrase, 0) + count
                )

            post_speech_hit: str | None = None
            post_speech_blocked: str | None = None
            if post_speech_enabled:
                post_speech_hit, post_speech_blocked = _post_speech_tag(
                    text, end, forms, exclusions
                )
            comma_trailing = False
            comma_trailing_reason: str | None = None
            if comma_trailing_enabled:
                comma_trailing, comma_trailing_reason = (
                    _comma_trailing_dialogue(content, text, start, end)
                )

            quote_word = quote_words.get("".join(content.split()))
            label, matched_rule = _classify(
                _Signals(
                    content=content,
                    context=context,
                    colon_adjacent=colon_adjacent,
                    standalone_line=standalone_line,
                    line_start_quote=line_start_quote,
                    after_pattern=after_pattern,
                    post_trigger=post_trigger,
                    before_pattern=before_pattern,
                    speech_hit=speech_hit,
                    triggers=triggers,
                    non_dialogue_quote=quote_word,
                    post_speech_hit=post_speech_hit,
                    comma_trailing=comma_trailing,
                    adjacent_source=adjacent_source,
                )
            )
            kind, _, detail = matched_rule.partition(":")
            if kind == "non_dialogue_quote":
                non_dialogue_quote_hits[detail] = (
                    non_dialogue_quote_hits.get(detail, 0) + 1
                )
            elif kind == "non_dialogue_trigger":
                trigger_hits[detail] = trigger_hits.get(detail, 0) + 1
            elif kind == "post_quote_trigger":
                post_trigger_hits[detail] = (
                    post_trigger_hits.get(detail, 0) + 1
                )
            elif kind == "non_dialogue_pattern":
                pattern_hits[detail] = pattern_hits.get(detail, 0) + 1
            elif kind == "post_speech_verb":
                post_speech_verb_hits[detail] = (
                    post_speech_verb_hits.get(detail, 0) + 1
                )
            elif kind == "adjacent_dialogue":
                adjacent_dialogue_hits[detail] = (
                    adjacent_dialogue_hits.get(detail, 0) + 1
                )
            elif kind == "comma_trailing":
                comma_trailing_hits += 1

            # 拒绝计数只统计“本可被新规则救、却因限制条件仍落 unknown”的片段，
            # 已由其它规则判成 dialogue/special 的不计，避免调参信号被噪声淹没。
            if label == "unknown" and post_speech_blocked is not None:
                post_speech_verb_rejected[post_speech_blocked] = (
                    post_speech_verb_rejected.get(post_speech_blocked, 0) + 1
                )
            if label == "unknown" and comma_trailing_reason is not None:
                comma_trailing_rejected[comma_trailing_reason] = (
                    comma_trailing_rejected.get(comma_trailing_reason, 0) + 1
                )
            if adjacent_enabled and label == "unknown" and previous_label is not None:
                adjacent_reason: str | None = None
                if previous_label != "dialogue":
                    adjacent_reason = f"prev_{previous_label}"
                elif not _has_letter_or_digit(content):
                    adjacent_reason = "pure_punctuation"
                if adjacent_reason is not None:
                    adjacent_dialogue_rejected[adjacent_reason] = (
                        adjacent_dialogue_rejected.get(adjacent_reason, 0) + 1
                    )

            records.append(
                {
                    "start": start,
                    "end": end,
                    "content": content,
                    "context": context,
                    "label": label,
                    "matched_rule": matched_rule,
                }
            )
            counts[label] += 1

        propagated = 0
        if consistency_propagation:
            propagated = _propagate_special(records, counts)

        by_matched_rule = {kind: 0 for kind in MATCHED_RULE_KINDS}
        for record in records:
            kind = str(record["matched_rule"]).partition(":")[0]
            by_matched_rule[kind] = by_matched_rule.get(kind, 0) + 1

        unknown_records = [
            record for record in records if record["label"] == "unknown"
        ]
        unknown_items = [
            {
                "start": record["start"],
                "end": record["end"],
                "content": record["content"],
                "context": record["context"],
                "right": text[
                    record["end"]:record["end"] + _UNKNOWN_RIGHT_CHARS
                ],
                "matched_rule": record["matched_rule"],
            }
            for record in unknown_records[:unknown_report_limit]
        ]

        ctx.classifications.extend(records)
        ctx.report[self.name] = {
            "text_length": len(text),
            "context_chars": context_chars,
            "total": len(records),
            "counts": counts,
            "propagated": propagated,
            "by_matched_rule": by_matched_rule,
            "speech_verb_hits": speech_verb_hits,
            "speech_verb_excluded": speech_verb_excluded,
            "trigger_hits": trigger_hits,
            "post_quote_trigger_hits": post_trigger_hits,
            "pattern_hits": pattern_hits,
            "non_dialogue_quote_hits": non_dialogue_quote_hits,
            "post_speech_verb_hits": post_speech_verb_hits,
            "post_speech_verb_rejected": post_speech_verb_rejected,
            "comma_trailing_hits": comma_trailing_hits,
            "comma_trailing_rejected": comma_trailing_rejected,
            "adjacent_dialogue_hits": adjacent_dialogue_hits,
            "adjacent_dialogue_rejected": adjacent_dialogue_rejected,
            "unclosed_open": scan.unclosed_open,
            "orphan_close": scan.orphan_close,
            "unknown_items": unknown_items,
            "unknown_omitted": len(unknown_records) - len(unknown_items),
        }
        return text

    @staticmethod
    def _non_dialogue_quotes(
        options: Mapping[str, Any], ctx: Context
    ) -> dict[str, str]:
        """非对话引号词表：忽略所有空白后精确匹配，返回 ``{紧凑键: 原词条}``。"""
        if options.get("non_dialogue_quotes") is None:
            return {}
        lookup: dict[str, str] = {}
        for word in _ordered_words(
            _resolve_wordlist(options, "non_dialogue_quotes", ctx)
        ):
            key = "".join(word.split())
            if key and key not in lookup:
                lookup[key] = word
        return lookup

    @staticmethod
    def _post_triggers(
        options: Mapping[str, Any], ctx: Context
    ) -> list[str]:
        reference = options.get("post_quote_triggers")
        if reference is None:
            return []
        return _ordered_words(
            _resolve_wordlist(options, "post_quote_triggers", ctx)
        )

    @staticmethod
    def _consistency_propagation(options: Mapping[str, Any]) -> bool:
        value = options.get("consistency_propagation", True)
        if not isinstance(value, bool):
            raise ValueError(
                "config.quote_classify.consistency_propagation 必须是布尔值，"
                f"实际为 {value!r}"
            )
        return value

    @staticmethod
    def _bool_option(
        options: Mapping[str, Any], option_name: str, default: bool
    ) -> bool:
        value = options.get(option_name, default)
        if not isinstance(value, bool):
            raise ValueError(
                f"config.quote_classify.{option_name} 必须是布尔值，"
                f"实际为 {value!r}"
            )
        return value

    @staticmethod
    def _unknown_report_limit(options: Mapping[str, Any]) -> int:
        value = options.get("unknown_report_limit", 20)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(
                "config.quote_classify.unknown_report_limit 必须是 >= 0 的整数，"
                f"实际为 {value!r}"
            )
        return value

    @staticmethod
    def _context_chars(options: Mapping[str, Any]) -> int:
        value = options.get("context_chars", 8)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(
                "config.quote_classify.context_chars 必须是 >= 0 的整数，"
                f"实际为 {value!r}"
            )
        return value

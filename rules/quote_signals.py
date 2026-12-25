"""引号分类的证据提取与后处理（纯函数）：窗口、模式模板、触发词、尾置标签与一致性传播。

本模块只提供“证据”，不决定优先级、不读写 ``ctx``；12 级判定顺序只在
``rules.quote_classify._classify`` 一处，新增或调整证据时不要在这里写裁决。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from core.text.speech_utils import exclusion_spans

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

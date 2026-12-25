"""候选人名扫描：从小说文本中提取可能是人名的词，供人工确认后加入人物名表。

只读文本，不修改任何文件。扫描结果自动排除已在人物名表与代词/称谓表中的词条，
并按出现频次与首次出现位置排序，附命中线索与上下文例句供人工判断。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from rules.speech_utils import exclusion_spans, speech_forms

# 与 config/wordlists/speech_verbs.txt 保持一致的内置兜底动词表
_DEFAULT_SPEECH_VERBS = (
    "说", "道", "问", "喊", "答", "叫", "骂", "吼", "喝",
    "叹", "嘀咕", "嘟囔", "冷笑", "低声", "追问", "喃喃",
)
_CLAUSE_BREAKS = frozenset(
    "，。！？；：、,.!?;:\n\r「」『』“”‘’\"'＂＇（）()《》〈〉【】[]—…~～"
)
_OPEN_QUOTE_CHARS = frozenset("“「『\"'＂＇")
_LEADING_CHINESE_RE = re.compile(r"[\u4e00-\u9fff]{2,4}")
_PARTICLES = frozenset("的地得着了")
# 明显不是人名开头的虚词/代词/动作词，用于过滤窗口切错的片段
_BAD_STARTS = frozenset(
    "这那我你您他她它咱个一二两三四五六七八九十不没很就都也又还"
    "在是有把被让给跟和与对向朝冲从到为用以而但却并且或若如因所"
    "见听说道问笑走来去坐站转抬低点摇拍拉抱摸盯望瞪皱抿咬喝吃"
    "先前后左右上下里外只但更最太真挺稍略忽猛突渐已曾将正要会能"
    "可该应得须请想觉感似像偏心暗轻慢快好不容易"
)
# 常见非人名双字词：避免「身体/发出/现在/什么」等高频普通词占据候选列表前列
_COMMON_NON_NAMES = frozenset(
    "身体 发出 分析 开始 每一 现在 之后 每次 尽管 浑身 刺激 什么 怎么 这样 那样 "
    "因为 所以 但是 如果 虽然 已经 还是 就是 只是 不过 时候 地方 东西 事情 问题 "
    "办法 声音 表情 眼神 动作 房间 门口 床上 手里 眼前 心里 脸上 嘴角 胸口 脑袋 "
    "头发 手指 目光 脸色 空气 窗户 灯光 月光 白天 晚上 今天 明天 昨天 刚才 突然 "
    "忽然 慢慢 轻轻 悄悄 急忙 连忙 立刻 马上 终于 居然 竟然 果然 当然 一定 可能 "
    "应该 必须 需要 觉得 感觉 知道 明白 看见 听见 发现 希望 想要 准备 结束 继续 "
    "停止 出现 消失 进入 离开 回到 来到 走到 坐在 站在 躺在 放下 拿起 转过 抬起 "
    "低下 看着 听着 说着 问道 回答 点头 摇头 笑意 语气 神态 姿势 温度 味道 颜色 "
    "一阵 一点 一些 一切 所有 任何 其他 别人 双方 彼此 同时 一起 一起 各自 更加 "
    "非常 特别 十分 有点 有些 完全 根本 几乎 简直 终于 一直 始终 从来 永远 偶尔 "
    "而且 并且 或者 以及 于是 然后 接着 随后 因此 否则 不管 无论 只要 只有 除非 "
    "让她 让他 把我 把你 给他 给她 你们 我们 他们 她们 它们 自己 大家 众人 人群".split()
)
_TITLE_RE = re.compile(
    r"([\u4e00-\u9fff]{1,3})"
    r"(?:姐|哥|嫂|阿姨|叔叔|伯伯|舅舅|姑姑|老师|医生|老板|经理|"
    r"少爷|小姐|先生|太太|夫人|公子|姑娘|同学|师傅|队长|部长|"
    r"校长|主任|教授|大人|陛下|殿下|总)"
)
_TITLE_SUFFIX_RE = re.compile(
    r"^(?:小|老|大)?(?:姐姐|哥哥|嫂子|阿姨|叔叔|伯伯|舅舅|姑姑|老师|医生|"
    r"老板|经理|少爷|小姐|先生|太太|夫人|公子|姑娘|同学|师傅|总|姐|哥|嫂)$"
)
_EXAMPLE_RADIUS = 14
_MAX_EXAMPLES = 2


def _clause_start(text: str, end: int) -> tuple[str, int]:
    """返回 ``text[:end]`` 最后一个分句的内容及其绝对起点。"""
    cut = -1
    for index in range(end - 1, -1, -1):
        if text[index] in _CLAUSE_BREAKS:
            cut = index
            break
    raw = text[cut + 1 : end]
    stripped = raw.lstrip(" \t\u3000")
    return stripped, cut + 1 + len(raw) - len(stripped)


def _prefix_names(segment: str) -> tuple[str, ...]:
    """取分句开头的 2~4 字中文前缀（短词在前，交由频次筛选）。"""
    match = _LEADING_CHINESE_RE.match(segment)
    if match is None:
        return ()
    token = match.group(0)
    return tuple(token[:size] for size in (2, 3, 4))


def _existing_index(existing: set[str]) -> tuple[set[str], dict[str, list[str]]]:
    """预处理已有词表：真前缀集合 + 按首字分组的词条，避免逐词线性扫描。"""
    prefixes: set[str] = set()
    by_first: dict[str, list[str]] = {}
    for word in existing:
        for size in range(2, len(word)):
            prefixes.add(word[:size])
        by_first.setdefault(word[0], []).append(word)
    return prefixes, by_first


def _redundant_with_existing(
    name: str, index: tuple[set[str], dict[str, list[str]]]
) -> bool:
    """排除已有词条的片段或「已有名 + 普通字」的窗口切错；保留「已有名 + 称谓」。"""
    prefixes, by_first = index
    # name 是某个更长已有词条的真前缀
    if name in prefixes:
        return True
    for word in by_first.get(name[0], ()):
        if name.startswith(word) and name != word:
            if not _TITLE_SUFFIX_RE.match(name[len(word) :]):
                return True
    return False


def _valid_candidate(
    name: str, excluded: set[str], existing_index: tuple[set[str], dict[str, list[str]]]
) -> bool:
    if name in excluded or _redundant_with_existing(name, existing_index):
        return False
    if len(name) < 2 or len(name) > 4:
        return False
    if any(ch in _PARTICLES for ch in name):
        return False
    if name[0] in _BAD_STARTS or name in _COMMON_NON_NAMES:
        return False
    return all("\u4e00" <= ch <= "\u9fff" for ch in name)


def _record(
    hits: dict[str, dict[str, Any]],
    name: str,
    index: int,
    source: str,
    text: str,
) -> None:
    entry = hits.get(name)
    if entry is None:
        entry = {
            "name": name,
            "count": 0,
            "first_index": index,
            "sources": set(),
            "examples": [],
        }
        hits[name] = entry
    entry["sources"].add(source)
    start = max(0, index - _EXAMPLE_RADIUS)
    end = min(len(text), index + len(name) + _EXAMPLE_RADIUS)
    example = text[start:end].replace("\n", " ")
    if example not in entry["examples"]:
        entry["examples"].append(example)
        del entry["examples"][_MAX_EXAMPLES:]


def _speech_hits(
    text: str, forms: list[str], spans: list[tuple[int, int, str]]
) -> list[tuple[int, int, str]]:
    """列出文本中所有未被排除短语覆盖的言语动词命中，同位置只保留最长形式。"""
    best: dict[int, tuple[int, int, str]] = {}
    for form in forms:
        if not form:
            continue
        start = 0
        while True:
            index = text.find(form, start)
            if index == -1:
                break
            end = index + len(form)
            if not any(s <= index and end <= e for s, e, _ in spans):
                prev = best.get(index)
                if prev is None or len(form) > len(prev[2]):
                    best[index] = (index, end, form)
            start = index + 1
    return [best[key] for key in sorted(best)]


def scan_name_candidates(
    text: str,
    *,
    existing_names: Iterable[str] = (),
    pronouns: Iterable[str] = (),
    speech_verbs: Iterable[str] = _DEFAULT_SPEECH_VERBS,
    exclusions: Iterable[str] = (),
    min_count: int = 1,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """扫描文本中的候选人名，排除 ``existing_names`` 与 ``pronouns``。

    线索包括：言语动词前分句主语、冒号引导句主语、闭引号后叙述主语及
    「X姐 / X老师 / X阿姨」等称谓构词。返回按 ``(-count, first_index)``
    排序的字典列表，每项含 ``name`` / ``count`` / ``first_index`` /
    ``sources`` / ``examples``；``count`` 为该词在全文中的实际出现次数。
    """
    excluded = {word.strip() for word in (*existing_names, *pronouns) if word.strip()}
    # 只以文本中实际出现的已有词条做冗余过滤，避免词表里的组合词误杀真实人名
    existing = {word.strip() for word in existing_names if word.strip() and word.strip() in text}
    existing_index = _existing_index(existing)
    forms = speech_forms(speech_verbs)
    hit_spans = exclusion_spans(text, exclusions)
    hits: dict[str, dict[str, Any]] = {}

    def add(name: str, index: int, source: str) -> None:
        if _valid_candidate(name, excluded, existing_index):
            _record(hits, name, index, source, text)

    # 1. 言语动词前分句主语
    for verb_index, _end, _form in _speech_hits(text, forms, hit_spans):
        segment, base = _clause_start(text, verb_index)
        for name in _prefix_names(segment):
            add(name, base, "speech_verb")

    # 2. 冒号引导句主语（含文本开头，如「许嘉怡点点头：「走吧。」」）
    for match in re.finditer(r"(?:^|[。！？!?\n\r])", text):
        tail = text[match.end() :].lstrip(" \t\u3000")
        colon = tail.find("：")
        if colon == -1:
            colon = tail.find(":")
        if colon == -1 or colon > 60:
            continue
        base = len(text) - len(tail)
        for name in _prefix_names(tail[:colon]):
            add(name, base, "colon")

    # 3. 闭引号后第一句叙述主语
    for match in re.finditer(r"[」』”’\"']", text):
        rest = text[match.end() :].lstrip(" \t\u3000\n")
        if not rest or rest[0] in _OPEN_QUOTE_CHARS:
            continue
        stop = len(rest)
        for index, ch in enumerate(rest):
            if ch in _OPEN_QUOTE_CHARS or ch in "。！？!?\n":
                stop = index
                break
        first = rest[:stop].lstrip("，,；;、 \t\u3000")
        if first:
            base = len(text) - len(first)
            for name in _prefix_names(first):
                add(name, base, "post_quote")

    # 4. 称谓构词（如「佳颖姐」「王阿姨」「霍玲姐」）
    for match in _TITLE_RE.finditer(text):
        name = match.group(0)
        if 2 <= len(name) <= 4:
            add(name, match.start(), "title")

    results: list[dict[str, Any]] = []
    for entry in hits.values():
        start = 0
        count = 0
        while True:
            index = text.find(entry["name"], start)
            if index == -1:
                break
            count += 1
            start = index + 1
        entry["count"] = count
        entry["sources"] = sorted(entry["sources"])
        if count >= min_count:
            results.append(entry)
    def rank(item: dict[str, Any]) -> tuple[float, int, int, str]:
        score = float(item["count"])
        sources = item["sources"]
        if "title" in sources:
            score *= 1.5
        if "colon" in sources:
            score *= 1.2
        if len(sources) >= 2:
            score *= 1.2
        return (-score, -len(item["name"]), item["first_index"], item["name"])

    results.sort(key=rank)
    return results[:limit] if limit is not None else results


def render_candidate_report(candidates: list[dict[str, Any]]) -> str:
    """把候选列表渲染为 CLI/报告可读的纯文本。"""
    if not candidates:
        return "未发现候选人名。"
    lines = [f"候选人名（共 {len(candidates)} 项，按频次降序）："]
    for index, item in enumerate(candidates, start=1):
        sources = "/".join(item["sources"])
        lines.append(
            f"  {index:>3}. {item['name']}  "
            f"频次={item['count']}  线索={sources}"
        )
        for example in item["examples"]:
            lines.append(f"        例: {example}")
    return "\n".join(lines)

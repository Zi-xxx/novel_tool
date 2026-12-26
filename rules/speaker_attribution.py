"""说话人归属规则：消费 ``ctx.classifications`` 中的对话，产出 ``ctx.speakers``。

保守证据链只做“显式人名 / 代词占位 / 叙述主语”的确定性归属，不做角色交替推断；
可选的四条细化策略默认全部关闭，开启后也只接管保守链落到 ``fallback`` 的对白，
不推翻已有明确证据结论，不修改 ``ctx.classifications``，也不改写文本。

证据提取按来源拆在 ``rules.speaker_evidence`` 子包里（纯函数、无状态）；
本模块只负责选项解析、按类 docstring 的优先级顺序调用各证据并组装报告。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.rule_base import Context, Rule
from core.text.defaults import DEFAULT_PRONOUNS
from core.text.speech_utils import resolve_exclusions, speech_forms
from core.text.wordlist_ref import resolve_wordlist
from rules.speaker_evidence.aggressive import (
    SPEAKER_STRATEGY_KEYS,
    _apply_inherit_previous_speaker,
    _apply_turn_alternation,
    _from_narrative_persistence,
    _from_post_quote_tag_paragraph,
    strategy_flags,
    strategy_matched_rule,
)
from rules.speaker_evidence.colon import _colon_guide, _from_colon_implied
from rules.speaker_evidence.comma import _from_comma_clause
from rules.speaker_evidence.names import _name_overlap_warnings, _subject_from_start
from rules.speaker_evidence.narrative import _from_previous_sentence
from rules.speaker_evidence.post_quote import _from_following_narration
from rules.speaker_evidence.pronouns import _PronounMatcher
from rules.speaker_evidence.verb import _from_context
from rules.speaker_evidence.window import _mask_quote_interiors, _paragraph_before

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
# 未配置 pronouns 词表时的兜底表在 core/text/defaults.py（全项目唯一一份）。
# 真实项目在 config/rules.yaml 中配置更完整的 wordlists/pronouns.txt。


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
      以下细化策略默认全部关闭，仅在高级模式中按需开启，且都只接管保守
      证据链落到 ``fallback`` 的对白（不推翻已有明确证据结论）：
      post_quote_tag_rejoin: 空行后紧邻纯言语标签段（如 ``「走吧。」\\n\\n许嘉怡低声道。``）
                       时回接该段主语。
      narrative_subject_persistence: 紧邻引号的叙述句没有人物主语时，沿用同段
                       更早 1~2 个完整叙述句的主语。
      turn_alternation_dialogue: 同一空行块恰有两名明确参与者时，对独立成段
                       且无归属的对白按已知说话人轮换补全。
      inherit_previous_speaker: 高风险实验策略，所有剩余 ``fallback`` 沿用
                       最近一个已知说话人。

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
    匹配区间重叠告警，仅提示歧义、不改变归属排序）；只有开启至少一条细化
    策略时才额外写入 ``enabled_strategies`` 与 ``by_strategy``。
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
        flags = strategy_flags(options)
        forms = speech_forms(
            resolve_wordlist(
                options, "speech_verbs", ctx, owner="config.speaker_attribution"
            )
        )
        exclusions = resolve_exclusions(
            options,
            "speech_verb_exclusions",
            ctx,
            owner="config.speaker_attribution",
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
        pairs: list[tuple[Mapping[str, Any], dict[str, Any]]] = []
        strategy_hits = {key: 0 for key in SPEAKER_STRATEGY_KEYS if flags[key]}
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

            # 细化策略只接管保守结果 fallback；逗号尾置台词保留其既有守卫。
            if (
                speaker == UNKNOWN_SPEAKER
                and matched_rule == "fallback"
                and record.get("matched_rule") != "comma_trailing"
            ):
                if flags["post_quote_tag_rejoin"]:
                    resolved = _from_post_quote_tag_paragraph(
                        scan_text,
                        end,
                        following_chars,
                        names,
                        pronouns,
                        forms,
                        exclusions,
                    )
                    if resolved is not None:
                        speaker = resolved[0]
                        matched_rule = strategy_matched_rule("post_quote_tag_rejoin")
                        strategy_hits["post_quote_tag_rejoin"] += 1
                if (
                    speaker == UNKNOWN_SPEAKER
                    and matched_rule == "fallback"
                    and flags["narrative_subject_persistence"]
                ):
                    resolved = _from_narrative_persistence(
                        scan_text,
                        start,
                        narration_chars,
                        names,
                        pronouns,
                        clip_paragraph=paragraph_clipping,
                    )
                    if resolved is not None:
                        speaker = resolved[0]
                        matched_rule = strategy_matched_rule(
                            "narrative_subject_persistence"
                        )
                        strategy_hits["narrative_subject_persistence"] += 1

            speaker_info: dict[str, Any] = {
                "start": start,
                "end": end,
                "speaker": speaker,
                "matched_rule": matched_rule,
            }
            speakers.append(speaker_info)
            pairs.append((record, speaker_info))

        if flags["turn_alternation_dialogue"]:
            strategy_hits["turn_alternation_dialogue"] = _apply_turn_alternation(
                scan_text, pairs, names, pronouns
            )
        if flags["inherit_previous_speaker"]:
            strategy_hits["inherit_previous_speaker"] = (
                _apply_inherit_previous_speaker(pairs)
            )

        for record, info in pairs:
            speaker = info["speaker"]
            matched_rule = info["matched_rule"]
            start = info["start"]
            end = info["end"]
            if matched_rule not in counts:
                counts[matched_rule] = 0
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
        report: dict[str, Any] = {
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
        if any(flags.values()):
            report["enabled_strategies"] = [
                key for key in SPEAKER_STRATEGY_KEYS if flags[key]
            ]
            report["by_strategy"] = {
                key: strategy_hits.get(key, 0)
                for key in SPEAKER_STRATEGY_KEYS
                if flags[key]
            }
        ctx.report[self.name] = report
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
            return _PronounMatcher(DEFAULT_PRONOUNS)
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

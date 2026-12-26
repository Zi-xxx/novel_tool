"""引号分类的保守冲突扫描（只读，不参与主流程裁决）。

同一引号片段可能同时命中方向相反的规则证据（例如既有对话言语动词，
又命中非对话触发词；或既有前置言语动词，又满足短引号条件）。主流程仍按
``rules.quote_classify._classify`` 的固定优先级给出默认结果；本模块只把
这些重叠证据统计出来，供高级模式展示数量、示例和当前默认结果，不改变分类。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.rule_base import Context
from core.text.quote_fragments import scan_quotes
from core.text.speech_utils import find_speech_hit, resolve_exclusions, speech_forms
from core.text.wordlist_ref import resolve_wordlist
from rules.quote_classify import QuoteClassifyRule, _classify, _Signals
from rules.quote_signals import (
    _PATTERN_RIGHT_CHARS,
    _SHORT_QUOTE_MAX,
    _comma_trailing_dialogue,
    _compile_patterns,
    _follows_colon,
    _has_letter_or_digit,
    _has_punctuation,
    _is_line_start_quote,
    _is_standalone_line,
    _match_patterns,
    _ordered_words,
    _post_quote_trigger,
    _post_speech_tag,
    _trigger_hits,
    _window_after,
    _window_before,
)

_EXAMPLE_RIGHT_CHARS = 24


@dataclass(frozen=True)
class QuoteConflictExample:
    content: str
    left: str
    right: str
    current_rule: str
    alternative_rules: tuple[str, ...]


@dataclass(frozen=True)
class QuoteConflictGroup:
    current_label: str
    current_kind: str
    alternative_label: str
    alternative_kinds: tuple[str, ...]
    alternative_rule_examples: tuple[str, ...]
    count: int
    examples: tuple[QuoteConflictExample, ...]


@dataclass(frozen=True)
class QuoteConflictReport:
    total_quotes: int
    conflict_total: int
    groups: tuple[QuoteConflictGroup, ...]
    group_limit: int

    @property
    def has_conflicts(self) -> bool:
        return self.conflict_total > 0


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


def scan_quote_conflicts(
    text: str,
    context: Context,
    *,
    example_limit: int = 2,
    group_limit: int = 12,
) -> QuoteConflictReport:
    """扫描引号片段中同时命中相反方向证据的情况。

    返回的 ``groups`` 按冲突数量从多到少排序，最多保留 ``group_limit`` 组；
    ``conflict_total`` 始终是全部冲突片段数。``context`` 只需包含 ``config`` 与
    ``wordlists``，可来自 ``Pipeline.context_from_config``。
    """
    rule = QuoteClassifyRule()
    options = rule.options(context)
    context_chars = rule._context_chars(options)
    quote_words = rule._non_dialogue_quotes(options, context)
    forms = speech_forms(
        resolve_wordlist(
            options, "speech_verbs", context, owner="config.quote_classify"
        )
    )
    exclusions = resolve_exclusions(
        options,
        "speech_verb_exclusions",
        context,
        owner="config.quote_classify",
    )
    triggers = _ordered_words(
        resolve_wordlist(
            options,
            "non_dialogue_triggers",
            context,
            owner="config.quote_classify",
        )
    )
    post_triggers = rule._post_triggers(options, context)
    patterns = _compile_patterns(options)
    post_speech_enabled = rule._bool_option(options, "post_speech_verb", True)
    comma_trailing_enabled = rule._bool_option(
        options, "comma_trailing_dialogue", True
    )
    adjacent_enabled = rule._bool_option(options, "adjacent_dialogue", True)

    scan = scan_quotes(text)
    records: list[dict[str, Any]] = []
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    conflict_total = 0

    for start, end in scan.fragments:
        fragment = text[start:end]
        content = fragment[1:-1]
        previous = records[-1] if records else None
        adjacent = previous is not None and previous["end"] == start
        previous_label = str(previous["label"]) if adjacent else None
        adjacent_source: str | None = None
        if adjacent_enabled and adjacent and previous_label == "dialogue":
            adjacent_source = str(previous["matched_rule"]).partition(":")[0]

        context_text = _window_before(text, start, context_chars)
        colon_adjacent = _follows_colon(text, start)
        standalone_line = _is_standalone_line(text, start, end)
        line_start_quote = _is_line_start_quote(text, start, end)
        post_trigger = _post_quote_trigger(text, end, post_triggers)
        after_pattern, before_pattern = _match_patterns(
            patterns,
            context_text,
            _window_after(text, end, _PATTERN_RIGHT_CHARS),
        )
        speech_hit = find_speech_hit(context_text, forms, exclusions)
        quote_word = quote_words.get("".join(content.split()))

        post_speech_hit: str | None = None
        if post_speech_enabled:
            post_speech_hit, _blocked = _post_speech_tag(
                text, end, forms, exclusions
            )
        comma_trailing = False
        if comma_trailing_enabled:
            comma_trailing, _reason = _comma_trailing_dialogue(
                content, text, start, end
            )

        label, matched_rule = _classify(
            _Signals(
                content=content,
                context=context_text,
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
        records.append(
            {
                "end": end,
                "label": label,
                "matched_rule": matched_rule,
            }
        )

        dialogue_evidence: list[str] = []
        special_evidence: list[str] = []
        if quote_word is not None:
            special_evidence.append(f"non_dialogue_quote:{quote_word}")
        if speech_hit is not None:
            dialogue_evidence.append(f"speech_verb:{speech_hit[2]}")
        if colon_adjacent:
            dialogue_evidence.append("colon")
        if standalone_line:
            dialogue_evidence.append("standalone_line")
        if after_pattern is not None:
            special_evidence.append(f"non_dialogue_pattern:{after_pattern}")
        if post_trigger is not None:
            special_evidence.append(f"post_quote_trigger:{post_trigger}")
        if line_start_quote and (
            len(content) > _SHORT_QUOTE_MAX or _has_punctuation(content)
        ):
            dialogue_evidence.append("line_start_quote")
        if before_pattern is not None:
            special_evidence.append(f"non_dialogue_pattern:{before_pattern}")
        matched_triggers = [
            trigger for trigger in triggers if _trigger_hits(trigger, context_text)
        ]
        special_evidence.extend(
            f"non_dialogue_trigger:{trigger}" for trigger in matched_triggers
        )
        if post_speech_hit is not None:
            dialogue_evidence.append(f"post_speech_verb:{post_speech_hit}")
        if (
            len(content) <= _SHORT_QUOTE_MAX
            and not _has_punctuation(content)
        ):
            special_evidence.append("short_quote")
        if adjacent_source is not None and _has_letter_or_digit(content):
            dialogue_evidence.append(f"adjacent_dialogue:{adjacent_source}")
        if comma_trailing:
            dialogue_evidence.append("comma_trailing")

        dialogue_evidence = _dedupe(dialogue_evidence)
        special_evidence = _dedupe(special_evidence)
        if label == "dialogue":
            opposing = special_evidence
            alternative_label = "special"
        elif label == "special":
            opposing = dialogue_evidence
            alternative_label = "dialogue"
        else:
            opposing = []
            alternative_label = ""
        if not opposing:
            continue

        conflict_total += 1
        current_kind = matched_rule.partition(":")[0]
        key = (label, current_kind, alternative_label)
        group = grouped.get(key)
        if group is None:
            group = {
                "current_label": label,
                "current_kind": current_kind,
                "alternative_label": alternative_label,
                "alternative_kinds": set(),
                "alternative_rule_examples": [],
                "count": 0,
                "examples": [],
            }
            grouped[key] = group
        group["count"] += 1
        for rule_text in opposing:
            kind = rule_text.partition(":")[0]
            group["alternative_kinds"].add(kind)
            examples: list[str] = group["alternative_rule_examples"]
            if rule_text not in examples and len(examples) < 3:
                examples.append(rule_text)
        if len(group["examples"]) < max(0, example_limit):
            group["examples"].append(
                QuoteConflictExample(
                    content=content,
                    left=context_text,
                    right=text[end : end + _EXAMPLE_RIGHT_CHARS],
                    current_rule=matched_rule,
                    alternative_rules=tuple(opposing),
                )
            )

    ordered = sorted(
        grouped.values(),
        key=lambda item: (
            -int(item["count"]),
            str(item["current_kind"]),
            str(item["alternative_label"]),
        ),
    )
    groups = tuple(
        QuoteConflictGroup(
            current_label=str(item["current_label"]),
            current_kind=str(item["current_kind"]),
            alternative_label=str(item["alternative_label"]),
            alternative_kinds=tuple(sorted(item["alternative_kinds"])),
            alternative_rule_examples=tuple(item["alternative_rule_examples"]),
            count=int(item["count"]),
            examples=tuple(item["examples"]),
        )
        for item in ordered[: max(0, group_limit)]
    )
    return QuoteConflictReport(
        total_quotes=len(scan.fragments),
        conflict_total=conflict_total,
        groups=groups,
        group_limit=max(0, group_limit),
    )

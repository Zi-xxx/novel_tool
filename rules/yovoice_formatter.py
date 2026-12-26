"""Yovoice 可解析格式输出规则（放在规则链最后一条）。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from core.rule_base import Context, Rule

_TOKEN_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_ALLOWED_TOKENS = frozenset({"content", "speaker"})
# YoVoice 故事模式按纯文本行切分章节；标题行保持原样才能被它识别成章节名。
_CHAPTER_HEADING_RE = re.compile(
    r"^\s*(第[0-9０-９零〇一二两三四五六七八九十百千]+[章回节卷集部篇幕](?:\s|$|[:：、.．·\-—]).{0,40}"
    r"|第[0-9０-９零〇一二两三四五六七八九十百千]+[章回节卷集部篇幕]"
    r"|(?:chapter|part|book)\s+(?:\d+|[ivxlcdm]+|[a-z-]+)\b.{0,60}"
    r"|(?:序章|序言|序|楔子|引子|前言|尾声|后记|终章|番外.{0,20}|prologue|epilogue|interlude)(?:\s.{0,40})?)\s*$",
    re.IGNORECASE,
)
# YoVoice 剧本行 "名字：台词" 的名字只能包含字母数字和这些连接符，最长 16 字。
_SCRIPT_NAME_EXTRA = frozenset("·・_- ")
# 以说话动词结尾的名字会被 YoVoice 当成“某某说”叙述而不是角色名。
_SCRIPT_VERB_ENDINGS = tuple("说道问答喊叫嚷叹骂吼")
# YoVoice 认为这些名字是说明性标签而不是角色。
_SCRIPT_LABEL_NAMES = frozenset(
    {
        "注",
        "注意",
        "提示",
        "备注",
        "说明",
        "时间",
        "地点",
        "场景",
        "人物",
        "背景",
        "note",
        "scene",
        "time",
        "place",
    }
)
# YoVoice 会把完全同名的说话人当成旁白，角色名若撞上也要加后缀避开。
_SCRIPT_NARRATOR_NAMES = frozenset(
    {"旁白", "叙述", "画外音", "narrator", "narration"}
)


def _has_word(text: str) -> bool:
    """是否包含字母/数字/汉字；YoVoice 会丢弃纯标点的行。"""
    return any(ch.isalnum() for ch in text)


def _safe_script_name(raw: str, fallback: str = "未知") -> str:
    """把说话人转成 YoVoice 剧本行可识别的名字。

    ``[未知]`` 这类带括号占位会去掉括号；含不允许的标点会被过滤；超过 16 字
    会截断；以“说/道/问/答”等结尾的名字会加 ``·``，避免被 YoVoice 当成
    叙述行（如“小王子认真地说：”）。
    """
    text = _single_line(raw).strip()
    if len(text) >= 2 and text[0] in "[【" and text[-1] in "]】":
        text = text[1:-1].strip()
    text = "".join(
        ch for ch in text if ch.isalnum() or ch in _SCRIPT_NAME_EXTRA
    )
    text = " ".join(text.split()).strip()
    if not text:
        return fallback
    text = text[:16].strip()
    if (
        text.endswith(_SCRIPT_VERB_ENDINGS)
        or text.lower() in _SCRIPT_LABEL_NAMES
        or text.lower() in _SCRIPT_NARRATOR_NAMES
        or text.isdigit()
    ):
        text = text[:15].rstrip() + "·"
    return text


def _is_speaker_label(chunk: str, raw_speaker: str, safe_speaker: str) -> bool:
    """判断叙述块是否只是 ``许嘉怡：`` 这种纯说话人标签（剧本模式下应省掉）。"""
    text = chunk.strip()
    if not text or text[-1] not in "：:":
        return False
    label = text[:-1].strip().strip(" \t\u3000[]【】\"'“”‘’")
    if not label:
        return False
    raw = raw_speaker.strip().strip("[]【】 \t\u3000")
    return label in {raw, safe_speaker} or _safe_script_name(label) in {
        _safe_script_name(raw),
        safe_speaker,
    }


def _speaker_tag(speaker: str) -> str:
    """把说话人渲染为 ``[名称]``；已带方括号的占位值（如 ``[未知]``）原样保留。

    代词/称谓词保留实际词形，例如 ``我`` → ``[我]``、``爸爸`` → ``[爸爸]``。
    """
    text = speaker.strip()
    if not text:
        return "[未知]"
    if text.startswith("[") and text.endswith("]") and len(text) >= 2:
        return text
    return f"[{text}]"


def _render_template(template: str, content: str, speaker: str | None) -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        if token == "content":
            return content
        if token == "speaker":
            return speaker if speaker is not None else ""
        return match.group(0)

    return _TOKEN_RE.sub(replace, template)


def _single_line(content: str) -> str:
    """引号内容若跨行，压成一行，保证每个引号段只输出一行。"""
    if "\n" not in content and "\r" not in content:
        return content
    return " ".join(part.strip() for part in content.splitlines() if part.strip())


def _append_narration(
    lines: list[str],
    chunk: str,
    prefix: str,
    *,
    has_following: bool,
) -> None:
    """把叙述块按源文本换行拆成 ``[旁白] 行``，并保留段落间的空行。"""
    if not chunk:
        return
    normalized = chunk.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = normalized.split("\n")
    while raw_lines and not raw_lines[0].strip():
        raw_lines.pop(0)
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()

    if not raw_lines:
        # 两个引号段之间只有空行（至少两个换行）：保留一个空行作为段落分隔。
        if has_following and normalized.count("\n") >= 2 and lines and lines[-1] != "":
            lines.append("")
        return

    pending_blank = False
    for raw in raw_lines:
        line = raw.strip()
        if not line:
            pending_blank = True
            continue
        if pending_blank and lines and lines[-1] != "":
            lines.append("")
        pending_blank = False
        lines.append(prefix + line)


class YovoiceFormatterRule(Rule):
    """只消费 ``ctx.classifications``（及 ``ctx.speakers``），输出 yovoice 格式文本。

    不重新扫描引号：按每条 classification 的 ``start``/``end`` 把当前全文切成
    “叙述段 + 引号段”交替。

    **故事模式（``mode: story``，默认配置使用）**：输出 YoVoice「故事模式」
    导入用的剧本格式——每行 ``旁白：内容`` / ``角色：台词``，保留章节标题行；
    YoVoice 会按行首名字识别每个说话人。非对话引号仍按 ``inline_map`` 内联，
    例如 ``special`` 渲染为 ``【蒸汽姬】``。当对话说话人不足两个时，按 YoVoice
    的判定条件自动调整（单个说话人且有旁白时旁白标为“叙述者”；不满足剧本
    条件时退回保留 ``“引号”`` 的小说格式），避免导入后整本被当作旁白。

    **旧版标签模式（``mode: tagged``）**：每段输出一行：

    - 叙述段 → ``narration_prefix + 该行文本``（默认 ``[旁白] ``）；
    - 引号段 → 若 ``label`` 在 ``inline_map`` 中，则**不切断旁白**，直接把
      ``inline_map[label]`` 渲染结果就地嵌入当前旁白行（例如 ``special``
      渲染为 ``【蒸汽姬】``，整句仍是一行旁白）；
    - 否则按 ``label_map[label]`` 模板渲染为独立一行，支持 ``{content}`` 与
      ``{speaker}``；``dialogue`` 的 ``{speaker}`` 从 ``ctx.speakers`` 按
      ``(start, end)`` 对应取值，找不到时用 ``unknown_speaker``（默认
      ``[未知]``），并渲染为 ``[名称]`` 标签；
    - 两处都未配置的 label 归入旁白并写入报告警告。

    配置（``config.yovoice_formatter``）：
      mode: ``story``（故事模式）或 ``tagged``（旧版方括号标签，默认）。
      label_map: label -> 行级模板字符串（必填，映射表全部由 YAML 提供）。
      inline_map: label -> 旁白内联模板字符串（可选）；label 不能与
                  ``label_map`` 重复，重复会报错。
      narration_prefix: 旧版标签模式的旁白行前缀，默认 ``"[旁白] "``。
      unknown_speaker: 未归属对话的说话人占位，默认 ``"[未知]"``。
      line_ending: ``lf``（默认）或 ``crlf``。
      trailing_newline: 非空输出结尾是否补一个换行，默认 ``true``。

    报告写入 ``ctx.report["yovoice_formatter"]``：``total``、
    ``rendered_by_label``（各 label 渲染条数）、``inlined_by_label``（内联
    嵌入旁白的条数）、``unmapped_total`` / ``unmapped_by_label``（未映射
    label 条数）、``dialogue_without_speaker``、``lines``、``warnings``；
    故事模式额外写入 ``story_format``（``script`` 或 ``novel``）。
    """

    name = "yovoice_formatter"
    title = "Yovoice 格式输出"

    def apply(self, text: str, ctx: Context) -> str:
        options = self.options(ctx)
        mode = options.get("mode", "tagged")
        if mode not in ("tagged", "story"):
            raise ValueError(
                "config.yovoice_formatter.mode 必须是 tagged 或 story，"
                f"实际为 {mode!r}"
            )
        label_map = self._template_map(options, "label_map", required=True)
        inline_map = self._template_map(options, "inline_map", required=False)
        overlap = sorted(set(label_map) & set(inline_map))
        if overlap:
            raise ValueError(
                "config.yovoice_formatter 中以下 label 同时出现在 "
                f"label_map 与 inline_map: {overlap}；每个 label 只能选一种渲染方式"
            )
        narration_prefix = self._string_option(
            options, "narration_prefix", "[旁白] "
        )
        unknown_speaker = self._string_option(
            options, "unknown_speaker", "[未知]"
        )
        if not unknown_speaker.strip():
            raise ValueError(
                "config.yovoice_formatter.unknown_speaker 不能为空字符串"
            )
        trailing_newline = options.get("trailing_newline", True)
        if not isinstance(trailing_newline, bool):
            raise ValueError(
                "config.yovoice_formatter.trailing_newline 必须是布尔值"
            )
        newline = self._newline(options)

        records = self._ordered_records(ctx, text)
        speaker_by_span: dict[tuple[int, int], str] = {}
        for item in ctx.speakers:
            start = item.get("start")
            end = item.get("end")
            speaker = item.get("speaker")
            if (
                isinstance(start, int)
                and not isinstance(start, bool)
                and isinstance(end, int)
                and not isinstance(end, bool)
                and isinstance(speaker, str)
                and speaker
            ):
                speaker_by_span[(start, end)] = speaker

        if mode == "story":
            return self._apply_story(
                text,
                ctx,
                records,
                speaker_by_span,
                inline_map=inline_map,
                label_map=label_map,
                unknown_speaker=unknown_speaker,
                newline=newline,
                trailing_newline=trailing_newline,
            )

        lines: list[str] = []
        rendered_by_label: dict[str, int] = {}
        inlined_by_label: dict[str, int] = {}
        unmapped_by_label: dict[str, int] = {}
        dialogue_without_speaker = 0
        cursor = 0
        narration_parts: list[str] = []

        def flush_narration(has_following: bool) -> None:
            if not narration_parts:
                return
            _append_narration(
                lines,
                "".join(narration_parts),
                narration_prefix,
                has_following=has_following,
            )
            narration_parts.clear()

        for record in records:
            start = record["start"]
            end = record["end"]
            label = str(record.get("label", ""))
            content = _single_line(str(record.get("content", "")))

            speaker_tag: str | None = None
            if label == "dialogue":
                raw_speaker = speaker_by_span.get((start, end))
                if not raw_speaker:
                    raw_speaker = unknown_speaker
                if raw_speaker in (unknown_speaker, "[未知]"):
                    dialogue_without_speaker += 1
                speaker_tag = _speaker_tag(raw_speaker)

            inline_template = inline_map.get(label)
            if inline_template is not None:
                # 内联标签：把替换后的文本直接拼回旁白，不拆行、不单独成行。
                if start > cursor:
                    narration_parts.append(text[cursor:start])
                narration_parts.append(
                    _render_template(inline_template, content, speaker_tag)
                )
                cursor = end
                rendered_by_label[label] = rendered_by_label.get(label, 0) + 1
                inlined_by_label[label] = inlined_by_label.get(label, 0) + 1
                continue

            if start > cursor:
                narration_parts.append(text[cursor:start])
            flush_narration(has_following=True)

            template = label_map.get(label)
            if template is None:
                unmapped_by_label[label] = unmapped_by_label.get(label, 0) + 1
                rendered = narration_prefix + content
            else:
                rendered = _render_template(template, content, speaker_tag)

            rendered_by_label[label] = rendered_by_label.get(label, 0) + 1
            lines.append(rendered)
            cursor = end

        if cursor < len(text):
            narration_parts.append(text[cursor:])
        flush_narration(has_following=False)

        warnings = [
            f"label {label!r} 未在 config.yovoice_formatter.label_map / inline_map "
            f"中配置，共 {count} 条，已按旁白处理"
            for label, count in unmapped_by_label.items()
        ]
        ctx.report[self.name] = {
            "total": len(records),
            "rendered_by_label": rendered_by_label,
            "inlined_by_label": inlined_by_label,
            "unmapped_total": sum(unmapped_by_label.values()),
            "unmapped_by_label": unmapped_by_label,
            "dialogue_without_speaker": dialogue_without_speaker,
            "lines": len(lines),
            "warnings": warnings,
        }

        output = newline.join(lines)
        if trailing_newline and output:
            output += newline
        return output

    def _apply_story(
        self,
        text: str,
        ctx: Context,
        records: list[dict[str, Any]],
        speaker_by_span: dict[tuple[int, int], str],
        *,
        inline_map: dict[str, str],
        label_map: dict[str, str],
        unknown_speaker: str,
        newline: str,
        trailing_newline: bool,
    ) -> str:
        """输出 YoVoice「故事模式」导入文本。

        YoVoice 导入纯文本时只有两种方式能识别说话人：整本书是剧本格式
        （每行 ``名字：台词`` / ``旁白：内容``），或者段落里保留中文引号和
        “某某说”。本项目已经算出了每条对话的说话人，因此优先输出剧本格式：
        YoVoice 会按行首名字分角色，旁白归旁白，不会再把 ``[旁白]`` 当作正文。

        为了让 YoVoice 稳定判定为剧本格式（它要求至少 3 行、至少 2 个不同
        角色名），全书只有一个说话人且存在旁白时，旁白改用“叙述者”标签；
        不满足剧本条件时退回保留引号的小说格式，至少让 YoVoice 能拆出对白。
        """
        paragraphs: list[list[tuple[Any, ...]]] = []
        current: list[tuple[Any, ...]] = []

        def flush_paragraph() -> None:
            nonlocal current
            if any(part[0] != "text" or part[1].strip() for part in current):
                paragraphs.append(current)
            current = []

        def add_text(chunk: str) -> None:
            if not chunk:
                return
            normalized = chunk.replace("\r\n", "\n").replace("\r", "\n")
            pieces = normalized.split("\n")
            for index, piece in enumerate(pieces):
                if piece:
                    current.append(("text", piece))
                if index < len(pieces) - 1:
                    flush_paragraph()

        rendered_by_label: dict[str, int] = {}
        inlined_by_label: dict[str, int] = {}
        unmapped_by_label: dict[str, int] = {}
        dialogue_without_speaker = 0
        cursor = 0

        for record in records:
            start = record["start"]
            end = record["end"]
            label = str(record.get("label", ""))
            content = _single_line(str(record.get("content", "")))
            if start > cursor:
                add_text(text[cursor:start])

            inline_template = inline_map.get(label)
            if inline_template is not None:
                add_text(_render_template(inline_template, content, None))
                rendered_by_label[label] = rendered_by_label.get(label, 0) + 1
                inlined_by_label[label] = inlined_by_label.get(label, 0) + 1
                cursor = end
                continue

            template = label_map.get(label)
            if template is None:
                unmapped_by_label[label] = unmapped_by_label.get(label, 0) + 1
                rendered_by_label[label] = rendered_by_label.get(label, 0) + 1
                add_text(content)
                cursor = end
                continue

            rendered_by_label[label] = rendered_by_label.get(label, 0) + 1
            if label in ("dialogue", "unknown"):
                raw_speaker = (
                    speaker_by_span.get((start, end))
                    if label == "dialogue"
                    else None
                )
                if not raw_speaker:
                    raw_speaker = unknown_speaker
                if raw_speaker in (unknown_speaker, "[未知]"):
                    dialogue_without_speaker += 1
                current.append(
                    (
                        "cue",
                        content,
                        raw_speaker,
                        _safe_script_name(raw_speaker),
                    )
                )
            else:
                add_text(_render_template(template, content, None))
            cursor = end

        if cursor < len(text):
            add_text(text[cursor:])
        flush_paragraph()

        script_items: list[tuple[str, str, str]] = []
        novel_lines: list[str] = []
        speaker_names: set[str] = set()
        cue_lines = 0
        narration_lines = 0

        for parts in paragraphs:
            if (
                len(parts) == 1
                and parts[0][0] == "text"
                and len(parts[0][1].strip()) <= 60
                and _CHAPTER_HEADING_RE.match(parts[0][1].strip())
            ):
                heading = parts[0][1].strip()
                script_items.append(("heading", "", heading))
                novel_lines.append(heading)
                continue

            novel_parts: list[str] = []
            for part in parts:
                if part[0] == "text":
                    novel_parts.append(part[1])
                else:
                    novel_parts.append(f"“{part[1].strip()}”")
            novel_line = "".join(novel_parts).strip()
            if novel_line:
                novel_lines.append(novel_line)

            actions: list[tuple[str, str, str, str]] = []
            buffer: list[str] = []
            for part in parts:
                if part[0] == "text":
                    buffer.append(part[1])
                    continue
                chunk = "".join(buffer).strip()
                buffer.clear()
                if chunk:
                    actions.append(("text", chunk, "", ""))
                actions.append(part)
            chunk = "".join(buffer).strip()
            if chunk:
                actions.append(("text", chunk, "", ""))

            cleaned: list[tuple[str, str, str]] = []
            for index, action in enumerate(actions):
                if action[0] == "text":
                    if (
                        index + 1 < len(actions)
                        and actions[index + 1][0] == "cue"
                        and _is_speaker_label(
                            action[1], actions[index + 1][2], actions[index + 1][3]
                        )
                    ):
                        continue
                    cleaned.append(("narration", "", action[1]))
                else:
                    cleaned.append(("cue", action[3], action[1].strip()))

            for kind, speaker, content in cleaned:
                if not _has_word(content):
                    continue
                script_items.append((kind, speaker, content))
                if kind == "narration":
                    narration_lines += 1
                else:
                    cue_lines += 1
                    speaker_names.add(speaker)

        distinct_speakers = sorted(speaker_names)
        use_script = cue_lines + narration_lines >= 3 and (
            len(distinct_speakers) >= 2
            or (len(distinct_speakers) == 1 and narration_lines > 0)
        )

        if use_script:
            narration_label = "旁白"
            if len(distinct_speakers) == 1:
                for candidate in ("叙述者", "叙述者旁白", "旁白叙述"):
                    if candidate not in speaker_names:
                        narration_label = candidate
                        break
            lines: list[str] = []
            for kind, speaker, content in script_items:
                if kind == "heading":
                    lines.append(content)
                elif kind == "narration":
                    lines.append(f"{narration_label}：{content}")
                else:
                    lines.append(f"{speaker}：{content}")
            story_format = "script"
        else:
            lines = novel_lines
            story_format = "novel"

        warnings = [
            f"label {label!r} 未在 config.yovoice_formatter.label_map / inline_map "
            f"中配置，共 {count} 条，已按旁白处理"
            for label, count in unmapped_by_label.items()
        ]
        ctx.report[self.name] = {
            "total": len(records),
            "rendered_by_label": rendered_by_label,
            "inlined_by_label": inlined_by_label,
            "unmapped_total": sum(unmapped_by_label.values()),
            "unmapped_by_label": unmapped_by_label,
            "dialogue_without_speaker": dialogue_without_speaker,
            "lines": len(lines),
            "warnings": warnings,
            "story_format": story_format,
        }

        output = newline.join(lines)
        if trailing_newline and output:
            output += newline
        return output

    @staticmethod
    def _ordered_records(ctx: Context, text: str) -> list[dict[str, Any]]:
        """校验并排序 classifications 的偏移；不重新扫描文本。"""
        ordered = sorted(
            ctx.classifications,
            key=lambda record: (
                record.get("start", 0),
                record.get("end", 0),
            ),
        )
        previous_end = 0
        for record in ordered:
            start = record.get("start")
            end = record.get("end")
            if (
                isinstance(start, bool)
                or isinstance(end, bool)
                or not isinstance(start, int)
                or not isinstance(end, int)
                or not (0 <= start < end <= len(text))
                or start < previous_end
            ):
                raise ValueError(
                    "ctx.classifications 的 start/end 与当前文本不一致或互相重叠；"
                    "YovoiceFormatter 必须位于 quote_classify 之后，且两者之间不能有"
                    f"改变文本长度的规则（问题条目: {record!r}，文本长度 {len(text)}）"
                )
            previous_end = end
        return ordered

    @staticmethod
    def _template_map(
        options: Mapping[str, Any], key: str, *, required: bool
    ) -> dict[str, str]:
        raw = options.get(key)
        if raw is None and not required:
            return {}
        if not isinstance(raw, Mapping):
            raise ValueError(
                f"config.yovoice_formatter.{key} 必须配置为 label -> 模板字符串映射"
            )
        result: dict[str, str] = {}
        for label, template in raw.items():
            if not isinstance(label, str) or not label:
                raise ValueError(
                    f"config.yovoice_formatter.{key} 的 label 必须是非空字符串，"
                    f"实际为 {label!r}"
                )
            if not isinstance(template, str):
                raise ValueError(
                    f"config.yovoice_formatter.{key}.{label} 必须是字符串模板，"
                    f"实际为 {template!r}"
                )
            unknown = set(_TOKEN_RE.findall(template)) - _ALLOWED_TOKENS
            if unknown:
                allowed = "、".join("{" + token + "}" for token in sorted(_ALLOWED_TOKENS))
                raise ValueError(
                    f"config.yovoice_formatter.{key}.{label} 含未知占位符 "
                    f"{sorted(unknown)}；仅支持 {allowed}"
                )
            result[label] = template
        return result

    @staticmethod
    def _string_option(
        options: Mapping[str, Any], key: str, default: str
    ) -> str:
        value = options.get(key, default)
        if not isinstance(value, str):
            raise ValueError(
                f"config.yovoice_formatter.{key} 必须是字符串，实际为 {value!r}"
            )
        return value

    @staticmethod
    def _newline(options: Mapping[str, Any]) -> str:
        line_ending = options.get("line_ending", "lf")
        if line_ending == "lf":
            return "\n"
        if line_ending == "crlf":
            return "\r\n"
        raise ValueError(
            "config.yovoice_formatter.line_ending 必须是 lf 或 crlf，"
            f"实际为 {line_ending!r}"
        )

"""行首冒号台词转引号。

只处理形如 ``: 台词`` / ``：台词`` 的独立行：保留行首缩进和原换行符，
把冒号标记换成成对直角引号 ``「」``，让标准引号流程能识别成对话。
不匹配 ``Name: 内容`` 这种冒号前有文本的元数据/字段行。
"""

from __future__ import annotations

import re

from special_formats.base import (
    FormatConversion,
    FormatPreview,
    FormatSample,
    FormatSkipped,
    SpecialFormatTool,
)

_PREFIX_RE = re.compile(r"^([ \t\u3000]*)([:：])(.*)$")
_QUOTE_CHARS = frozenset("「」『』“”‘’\"'＂＇")


def _split_ending(line: str) -> tuple[str, str]:
    """拆出行尾换行符，保留原始 LF / CRLF / CR。"""
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith(("\n", "\r")):
        return line[:-1], line[-1]
    return line, ""


def _trim_horizontal(text: str) -> str:
    return text.strip(" \t\u3000")


class ColonDialogueTool(SpecialFormatTool):
    """把行首冒号台词转换为标准引号行。"""

    tool_id = "colon-dialogue"
    title = "行首冒号台词转引号"
    summary = "把独占一行的「: 台词」或「：台词」转换成「台词」。"
    notes = (
        "只匹配行首冒号（允许行首缩进）；Name:、Caption:、Tags: 等字段行不会命中。",
        "内容里已有引号的行会跳过，避免生成嵌套引号。",
        "只改表示形式，不推断这句话是谁说的。",
    )

    def _scan(
        self, text: str
    ) -> tuple[
        list[tuple[int, str, str, str]],
        list[FormatSkipped],
        list[str],
    ]:
        lines = text.splitlines(keepends=True)
        converted: list[tuple[int, str, str, str]] = []
        skipped: list[FormatSkipped] = []
        output_lines: list[str] = []
        for index, line in enumerate(lines, start=1):
            body, ending = _split_ending(line)
            match = _PREFIX_RE.match(body)
            if match is None:
                output_lines.append(line)
                continue
            indent, _marker, rest = match.groups()
            content = _trim_horizontal(rest)
            if not content:
                output_lines.append(line)
                continue
            if content.startswith((":", "：")):
                skipped.append(
                    FormatSkipped(
                        line_number=index,
                        reason="连续冒号，疑似非台词行",
                        text=body.strip(),
                    )
                )
                output_lines.append(line)
                continue
            if any(ch in _QUOTE_CHARS for ch in content):
                skipped.append(
                    FormatSkipped(
                        line_number=index,
                        reason="内容含引号，已跳过以避免嵌套引号",
                        text=body.strip(),
                    )
                )
                output_lines.append(line)
                continue
            after_body = f"{indent}「{content}」"
            output_lines.append(after_body + ending)
            converted.append((index, body.strip(), after_body.strip(), ending))
        return converted, skipped, output_lines

    def preview(self, text: str, *, sample_limit: int = 20) -> FormatPreview:
        converted, skipped, _ = self._scan(text)
        samples = tuple(
            FormatSample(line_number=number, before=before, after=after)
            for number, before, after, _ending in converted[: max(0, sample_limit)]
        )
        skipped_samples = tuple(skipped[: max(0, sample_limit)])
        total_lines = len(text.splitlines())
        summary = (
            f"共 {total_lines} 行：可转换 {len(converted)} 行，"
            f"跳过 {len(skipped)} 行"
        )
        return FormatPreview(
            tool_id=self.tool_id,
            total_lines=total_lines,
            matched_count=len(converted),
            skipped_count=len(skipped),
            samples=samples,
            skipped_samples=skipped_samples,
            summary=summary,
        )

    def convert(self, text: str) -> FormatConversion:
        converted, skipped, output_lines = self._scan(text)
        output = "".join(output_lines)
        summary = f"已转换 {len(converted)} 行，跳过 {len(skipped)} 行"
        return FormatConversion(
            tool_id=self.tool_id,
            text=output,
            total_lines=len(text.splitlines()),
            converted_count=len(converted),
            skipped_count=len(skipped),
            skipped_samples=tuple(skipped),
            changed=output != text,
            summary=summary,
        )

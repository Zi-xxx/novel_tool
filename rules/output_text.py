"""纯文本输出格式规则（注册在 pipeline 最后一项）。"""

from __future__ import annotations

from core.rule_base import Context, Rule


class TextOutputRule(Rule):
    """把正文序列化为纯文本字符串，由 Pipeline 负责写入文件。

    配置（``config.output_text``）：
      line_ending: ``lf``（默认）或 ``crlf``。
      trailing_newline: 非空文本结尾是否补一个换行，默认 ``true``。
    """

    name = "output_text"
    title = "文本输出"

    def apply(self, text: str, ctx: Context) -> str:
        options = self.options(ctx)
        line_ending = options.get("line_ending", "lf")
        if line_ending == "lf":
            newline = "\n"
        elif line_ending == "crlf":
            newline = "\r\n"
        else:
            raise ValueError(
                "config.output_text.line_ending 必须是 lf 或 crlf，"
                f"实际为 {line_ending!r}"
            )

        trailing_newline = options.get("trailing_newline", True)
        if not isinstance(trailing_newline, bool):
            raise ValueError("config.output_text.trailing_newline 必须是布尔值")

        output = text.replace("\r\n", "\n").replace("\r", "\n")
        if trailing_newline and output and not output.endswith("\n"):
            output += "\n"
        if newline != "\n":
            output = output.replace("\n", newline)
        return output

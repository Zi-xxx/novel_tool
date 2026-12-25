"""固定行宽软换行合并规则（放在 quote_classify 之前）。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.rule_base import Context, Rule
from core.soft_wrap import is_fixed_width_wrap, join_soft_wraps, wrap_metrics


class SoftWrapJoinRule(Rule):
    """自动识别固定行宽排版的软换行，把每个段落合并成一行。

    某些小说按固定字数折行，段落内部的回车只是排版换行。若不做合并，后续的
    输出格式规则会给每个折行单独加 ``[旁白]``，把整句拦腰截断并插入说话人标签。
    本规则只在检测到固定行宽排版时生效：合并段落内换行、保留段落间空行；
    未检测到时原文原样返回，不影响逐行排版的小说。

    因会改变文本长度，必须排在 ``quote_classify`` 之前；合并后引号分类的上下文
    窗口也不再被段内回车割裂。

    配置（``config.soft_wrap_join``）：
      min_line_length: 众数行宽下限，默认 25
      tolerance:       行宽容差，默认 2
      min_density:     密集行占比阈值，默认 0.25
      min_lines:       密集行最少条数，默认 8
      join_mode:       仅 ``paragraph``（整段合并为一行）

    报告写入 ``ctx.report["soft_wrap_join"]``：``detected``、``mode``、
    ``modal_length``、``density``、``source_lines``、``merged_lines``、
    ``removed_breaks``。
    """

    name = "soft_wrap_join"
    title = "软换行合并"

    def apply(self, text: str, ctx: Context) -> str:
        options = self.options(ctx)
        min_line_length = self._int_option(options, "min_line_length", 25, minimum=2)
        tolerance = self._int_option(options, "tolerance", 2, minimum=0)
        min_density = self._float_option(options, "min_density", 0.25)
        min_lines = self._int_option(options, "min_lines", 8, minimum=1)
        mode = options.get("join_mode", "paragraph")
        if mode != "paragraph":
            raise ValueError(
                "config.soft_wrap_join.join_mode 仅支持 'paragraph'，"
                f"实际为 {mode!r}"
            )

        detected = is_fixed_width_wrap(
            text,
            min_line_length=min_line_length,
            tolerance=tolerance,
            min_density=min_density,
            min_lines=min_lines,
        )
        total, modal_length, _, density = wrap_metrics(
            text, tolerance=tolerance, min_line_length=min_line_length
        )
        if detected:
            merged, removed = join_soft_wraps(text)
        else:
            merged, removed = text, 0

        ctx.report[self.name] = {
            "detected": detected,
            "mode": mode,
            "modal_length": modal_length,
            "density": round(density, 3),
            "source_lines": total,
            "merged_lines": total - removed,
            "removed_breaks": removed,
        }
        return merged

    @staticmethod
    def _int_option(
        options: Mapping[str, Any], key: str, default: int, *, minimum: int
    ) -> int:
        value = options.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(
                f"config.soft_wrap_join.{key} 必须是 >= {minimum} 的整数，"
                f"实际为 {value!r}"
            )
        return value

    @staticmethod
    def _float_option(
        options: Mapping[str, Any], key: str, default: float
    ) -> float:
        value = options.get(key, default)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 < float(value) <= 1
        ):
            raise ValueError(
                f"config.soft_wrap_join.{key} 必须是 (0, 1] 之间的数值，"
                f"实际为 {value!r}"
            )
        return float(value)

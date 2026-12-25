"""省略号标准化规则。"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from typing import Any

from core.rule_base import Context, Rule

_ELLIPSIS = "…"
_FORMS = {"double": _ELLIPSIS * 2, "single": _ELLIPSIS}
_RUN_RE = re.compile(r"[.…]+")


class EllipsisNormalizeRule(Rule):
    """把连续句点和省略号统一为指定形式。

    配置（``config.ellipsis_normalize``）：
      form: ``double``（默认，规范形式 ``……``）或 ``single``（``…``）。
      min_dots: 纯 ASCII 句点连续出现至少多少次才转为省略号，默认 3，须为 >= 2 的整数。

    含 ``…`` 的连续段一律改写为目标形式；纯 ASCII 句点不足 ``min_dots`` 的保持原样
    （例如小数 ``3.14``、范围 ``1..9``）。统计写入 ``ctx.report["ellipsis_normalize"]``。
    """

    name = "ellipsis_normalize"
    title = "省略号标准化"

    def apply(self, text: str, ctx: Context) -> str:
        form, min_dots = self._options(self.options(ctx))
        target = _FORMS[form]
        scanned_runs = 0
        replaced: Counter[str] = Counter()

        def replace(match: re.Match[str]) -> str:
            nonlocal scanned_runs
            run = match.group(0)
            if _ELLIPSIS not in run and len(run) < min_dots:
                return run

            scanned_runs += 1
            if run == target:
                return run
            replaced[run] += 1
            return target

        output = _RUN_RE.sub(replace, text)
        ctx.report[self.name] = {
            "form": form,
            "target": target,
            "min_dots": min_dots,
            "scanned_runs": scanned_runs,
            "replaced_runs": sum(replaced.values()),
            "by_source": dict(sorted(replaced.items())),
        }
        return output

    @staticmethod
    def _options(options: Mapping[str, Any]) -> tuple[str, int]:
        form = options.get("form", "double")
        if not isinstance(form, str) or form not in _FORMS:
            raise ValueError(
                "config.ellipsis_normalize.form 必须是 double 或 single，"
                f"实际为 {form!r}"
            )

        min_dots = options.get("min_dots", 3)
        if isinstance(min_dots, bool) or not isinstance(min_dots, int) or min_dots < 2:
            raise ValueError(
                "config.ellipsis_normalize.min_dots 必须是 >= 2 的整数，"
                f"实际为 {min_dots!r}"
            )
        return form, min_dots

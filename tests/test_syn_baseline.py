"""syn_01~syn_10 合成样例的聚合基线快照与质量门。

与 ``test_golden_samples.py`` 的分工：
- golden 快照锁定 26 个样例的逐字节输出与上下文哈希，任何行为变化都会失败；
  固定行宽样例会先经 ``SoftWrapJoinTool`` 预处理（见 test_golden_samples.py）；
- 本文件锁定 10 篇 ``syn_*.txt`` 的可读聚合指标（引号分类、分类规则命中、
  归属方法分布、逐篇计数），并按快照里的 ``thresholds`` 守住两条质量门：
  ``unknown_ratio``（未分类引号占比）与 ``fallback_ratio``（说话人回退占比）。

规则行为有意调整后，按需更新基线快照（thresholds 不会被自动放宽）：

    $env:NOVEL_TOOL_UPDATE_GOLDEN = "1"
    python -m unittest tests.test_syn_baseline

阈值调整属于质量门变更，需人工评审后修改 ``tests/golden/syn_baseline.json``。
"""

from __future__ import annotations

import json
import os
import unittest
from collections import Counter
from pathlib import Path

from core.io import read_text
from core.pipeline import Pipeline
from special_formats.tools.soft_wrap_join import SoftWrapJoinTool

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "rules.yaml"
SAMPLES_DIR = ROOT / "test_samples"
SNAPSHOT_PATH = Path(__file__).resolve().parent / "golden" / "syn_baseline.json"
UPDATE_ENV = "NOVEL_TOOL_UPDATE_GOLDEN"
SCOPE = "test_samples/syn_*.txt"
SECTIONS = ("summary", "by_classify_rule", "by_attribution_method", "per_sample")
# (阈值键, 摘要指标键)：超过阈值即视为行为退化，更新快照也不会自动放行
GATES = (
    ("unknown_ratio_max", "unknown_ratio"),
    ("fallback_ratio_max", "fallback_ratio"),
)


def _ratio(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def _compute_baseline() -> dict[str, object]:
    """用默认配置逐篇运行 syn 样例，汇总可读的聚合基线。"""
    pipeline = Pipeline.from_config(CONFIG_PATH)
    soft_wrap = SoftWrapJoinTool()
    totals: Counter[str] = Counter()
    classify_rules: Counter[str] = Counter()
    attribution_methods: Counter[str] = Counter()
    per_sample: dict[str, dict[str, int]] = {}

    for path in sorted(SAMPLES_DIR.glob("syn_*.txt")):
        source, _encoding = read_text(path)
        # 固定行宽折行先走特殊格式小工具，模拟用户「预处理 -> 主流程」的流程。
        source = soft_wrap.convert(source).text
        pipeline.run(source)
        report = pipeline.context.report
        quote_report = report["quote_classify"]
        speaker_report = report["speaker_attribution"]
        counts = quote_report["counts"]
        # by_rule 是真实计数；fallback_items 受 fallback_limit 截断，不能用于统计
        fallback = speaker_report["by_rule"].get("fallback", 0)

        totals["samples"] += 1
        totals["quotes_total"] += quote_report["total"]
        totals["dialogue"] += counts.get("dialogue", 0)
        totals["special"] += counts.get("special", 0)
        totals["unknown"] += counts.get("unknown", 0)
        totals["speaker_total"] += speaker_report["total_dialogue"]
        totals["fallback"] += fallback
        totals["unclosed_open"] += quote_report.get("unclosed_open", 0)
        totals["orphan_close"] += quote_report.get("orphan_close", 0)
        totals["name_overlap_warnings"] += len(
            speaker_report.get("name_overlap_warnings", [])
        )
        classify_rules.update(
            {key: value for key, value in quote_report["by_matched_rule"].items() if value}
        )
        attribution_methods.update(
            {key: value for key, value in speaker_report["by_rule"].items() if value}
        )
        per_sample[path.name] = {
            "total": quote_report["total"],
            "dialogue": counts.get("dialogue", 0),
            "special": counts.get("special", 0),
            "unknown": counts.get("unknown", 0),
            "fallback": fallback,
        }

    summary = {
        "samples": totals["samples"],
        "quotes_total": totals["quotes_total"],
        "dialogue": totals["dialogue"],
        "special": totals["special"],
        "unknown": totals["unknown"],
        "unknown_ratio": _ratio(totals["unknown"], totals["quotes_total"]),
        "speaker_total": totals["speaker_total"],
        "fallback": totals["fallback"],
        "fallback_ratio": _ratio(totals["fallback"], totals["speaker_total"]),
        "unclosed_open": totals["unclosed_open"],
        "orphan_close": totals["orphan_close"],
        "name_overlap_warnings": totals["name_overlap_warnings"],
    }
    return {
        "scope": SCOPE,
        "summary": summary,
        "by_classify_rule": dict(sorted(classify_rules.items())),
        "by_attribution_method": dict(sorted(attribution_methods.items())),
        "per_sample": per_sample,
    }


def _section_diff(
    saved: dict[str, object], current: dict[str, object]
) -> list[str]:
    problems: list[str] = []
    for key in ("summary", "by_classify_rule", "by_attribution_method"):
        saved_values = saved.get(key, {})
        current_values = current[key]
        assert isinstance(saved_values, dict) and isinstance(current_values, dict)
        changed = sorted(
            item
            for item in set(saved_values) | set(current_values)
            if saved_values.get(item) != current_values.get(item)
        )
        if changed:
            details = "、".join(
                f"{item}: {saved_values.get(item)} → {current_values.get(item)}"
                for item in changed
            )
            problems.append(f"{key} 与快照不一致：{details}")

    saved_samples = saved.get("per_sample", {})
    current_samples = current["per_sample"]
    assert isinstance(saved_samples, dict) and isinstance(current_samples, dict)
    for name in sorted(set(saved_samples) | set(current_samples)):
        if name not in saved_samples:
            problems.append(f"per_sample[{name}]: 快照中没有该样例（新增样例请更新快照）")
        elif name not in current_samples:
            problems.append(f"per_sample[{name}]: 样例文件已不存在")
        elif saved_samples[name] != current_samples[name]:
            problems.append(
                f"per_sample[{name}]: 快照 {saved_samples[name]} → 当前 {current_samples[name]}"
            )
    return problems


class SynBaselineTests(unittest.TestCase):
    maxDiff = None

    def test_syn_baseline_and_quality_gates(self) -> None:
        current = _compute_baseline()
        payload = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))

        if os.environ.get(UPDATE_ENV) == "1":
            payload.update({key: current[key] for key in SECTIONS})
            payload["scope"] = SCOPE
            SNAPSHOT_PATH.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            payload = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))

        problems = _section_diff(payload, current)
        if problems:
            self.fail(
                "syn 聚合基线与快照不一致：\n"
                + "\n".join(problems)
                + f"\n如为有意的规则改动，请设置 {UPDATE_ENV}=1 后重新运行本测试以更新快照。"
            )

        thresholds = payload.get("thresholds", {})
        summary = current["summary"]
        violations: list[str] = []
        for limit_key, metric_key in GATES:
            limit = thresholds.get(limit_key)
            if limit is None:
                continue
            value = summary[metric_key]
            if value > limit:
                violations.append(
                    f"{metric_key}={value:.4f} 超过阈值 {limit:.4f}"
                )
        if violations:
            self.fail(
                "syn 基线质量门未通过：\n"
                + "\n".join(violations)
                + "\n如为有意的行为退化，需评审后调整 tests/golden/syn_baseline.json 的 thresholds。"
            )


if __name__ == "__main__":
    unittest.main()

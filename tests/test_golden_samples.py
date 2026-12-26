"""全样例行为快照：锁定 ``test_samples/*.txt`` 经默认配置流水线的输出与上下文。

固定行宽软换行属于特殊格式，正式流程要求先经「特殊格式处理」的小工具转换再
运行主流程；因此快照计算前会显式调用 ``SoftWrapJoinTool``（对普通样例原样返回），
以覆盖“手动预处理 -> 主流程”的完整用法。

用途：纯重构（搬移函数、拆模块）期间，任何输出字节、分类/归属结果或报告数值的
变化都会让本测试失败。规则行为的有意调整，应在评审中单独确认后更新快照：

    $env:NOVEL_TOOL_UPDATE_GOLDEN = "1"
    python -m unittest tests.test_golden_samples
"""

from __future__ import annotations

import hashlib
import json
import os
import unittest
from pathlib import Path

from core.io import read_text
from core.pipeline import Pipeline
from special_formats.tools.soft_wrap_join import SoftWrapJoinTool

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "rules.yaml"
SAMPLES_DIR = ROOT / "test_samples"
SNAPSHOT_PATH = Path(__file__).resolve().parent / "golden" / "samples_snapshot.json"
UPDATE_ENV = "NOVEL_TOOL_UPDATE_GOLDEN"


def _canonical_sha256(value: object) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sample_files() -> list[Path]:
    return sorted(SAMPLES_DIR.glob("*.txt"))


def _compute_snapshot() -> dict[str, dict[str, object]]:
    """逐份样例运行默认流水线，记录输出文本与上下文的摘要。"""
    pipeline = Pipeline.from_config(CONFIG_PATH)
    soft_wrap = SoftWrapJoinTool()
    snapshot: dict[str, dict[str, object]] = {}
    for path in _sample_files():
        source, _encoding = read_text(path)
        source = soft_wrap.convert(source).text
        output = pipeline.run(source)
        ctx = pipeline.context
        snapshot[path.name] = {
            "output_sha256": hashlib.sha256(output.encode("utf-8")).hexdigest(),
            "output_chars": len(output),
            "output_lines": len(output.splitlines()),
            "report_sha256": _canonical_sha256(ctx.report),
            "classifications_sha256": _canonical_sha256(ctx.classifications),
            "speakers_sha256": _canonical_sha256(ctx.speakers),
        }
    return snapshot


class GoldenSamplesTests(unittest.TestCase):
    def test_all_samples_match_snapshot(self) -> None:
        current = _compute_snapshot()
        if os.environ.get(UPDATE_ENV) == "1":
            SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "config": "config/rules.yaml",
                "samples": current,
            }
            SNAPSHOT_PATH.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        saved = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))["samples"]
        problems: list[str] = []
        for name in sorted(set(saved) | set(current)):
            if name not in saved:
                problems.append(f"{name}: 快照中没有该样例（新增样例请更新快照）")
            elif name not in current:
                problems.append(f"{name}: 样例文件已不存在")
            elif saved[name] != current[name]:
                fields = sorted(set(saved[name]) | set(current[name]))
                diff = [
                    field
                    for field in fields
                    if saved[name].get(field) != current[name].get(field)
                ]
                problems.append(f"{name}: {'、'.join(diff)} 与快照不一致")
        if problems:
            self.fail(
                "样例行为与快照不一致：\n"
                + "\n".join(problems)
                + f"\n如为有意的规则改动，请设置 {UPDATE_ENV}=1 后重新运行本测试以更新快照。"
            )


if __name__ == "__main__":
    unittest.main()

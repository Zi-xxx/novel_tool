"""命令行入口：python main.py input.txt output.txt

候选人名扫描：python main.py input.txt --scan-names [--min-count 2] [--limit 100]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from core.io import TextDecodeError, read_text
from core.name_candidates import render_candidate_report, scan_name_candidates
from core.pipeline import Pipeline, PipelineConfigError

DEFAULT_CONFIG = Path(__file__).resolve().parent / "config" / "rules.yaml"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按 YAML 配置顺序处理小说文本（规则插件化、配置驱动）"
    )
    parser.add_argument("input", type=Path, help="输入文本路径，自动检测编码")
    parser.add_argument(
        "output",
        type=Path,
        nargs="?",
        help="输出文件路径（--scan-names 模式下可省略）",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help=f"规则配置文件（默认: {DEFAULT_CONFIG}）",
    )
    parser.add_argument(
        "--scan-names",
        action="store_true",
        help="只读扫描输入文本中的候选人名并打印，不生成输出文件",
    )
    parser.add_argument(
        "--min-count",
        type=int,
        default=1,
        help="候选人名最低出现次数（默认: 1，仅 --scan-names 有效）",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="最多显示多少条候选（默认: 100，仅 --scan-names 有效）",
    )
    return parser


def _scan_names(args: argparse.Namespace) -> int:
    if args.min_count < 1 or args.limit < 1:
        print("错误: --min-count 与 --limit 必须 >= 1", file=sys.stderr)
        return 1
    pipeline = Pipeline.from_config(args.config)
    wordlists = pipeline.context.wordlists
    options = pipeline.context.config.get("speaker_attribution", {})
    text, _ = read_text(args.input)
    candidates = scan_name_candidates(
        text,
        existing_names=wordlists.get(options.get("character_names", "characters"), []),
        pronouns=wordlists.get(options.get("pronouns", "pronouns"), []),
        speech_verbs=wordlists.get(options.get("speech_verbs", "speech_verbs"), ()),
        exclusions=wordlists.get(
            options.get("speech_verb_exclusions", "speech_verb_exclusions"), ()
        ),
        min_count=args.min_count,
        limit=args.limit,
    )
    print(render_candidate_report(candidates))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.scan_names:
            return _scan_names(args)
        if args.output is None:
            print("错误: 缺少输出文件路径 output", file=sys.stderr)
            return 1
        pipeline = Pipeline.from_config(args.config)
        pipeline.run_file(args.input, args.output)
    except (PipelineConfigError, TextDecodeError, OSError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    chain = " -> ".join(rule.display_name for rule in pipeline.rules)
    print(f"完成: {args.input} -> {args.output} [{chain}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

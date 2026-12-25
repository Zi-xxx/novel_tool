"""说话人归并规则：按用户配置把多个说话人标签统一为一个输出人物名。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.rule_base import Context, Rule
from core.speaker_alias import (
    DEFAULT_CONFIG_NAME,
    DEFAULT_UNKNOWN_SPEAKER,
    apply_aliases,
    load_groups,
    normalize_groups,
    resolve_alias_map,
)


class SpeakerAliasRule(Rule):
    """只读文本，仅改写 ``ctx.speakers`` 中的 ``speaker`` 字段。

    必须位于 ``speaker_attribution`` 之后、``yovoice_formatter`` 之前。
    归并配置默认从 ``rules.yaml`` 同目录的 ``speaker_aliases.yaml`` 读取，
    也可在 ``config.speaker_alias.aliases_file`` 指定其它文件名，或通过
    ``config.speaker_alias.groups`` 直接内联分组。

    配置（``config.speaker_alias``）：
      aliases_file: 归并配置文件名，默认 ``speaker_aliases.yaml``。
      groups:       可选，直接内联分组列表（优先级高于 ``aliases_file``）。

    报告写入 ``ctx.report["speaker_alias"]``：``groups``、``aliases``、
    ``mapped_total``、``by_alias``（``原名 -> 输出名: 条数``）。
    """

    name = "speaker_alias"
    title = "说话人归并"

    def apply(self, text: str, ctx: Context) -> str:
        options = self.options(ctx)
        yovoice = ctx.config.get("yovoice_formatter", {})
        unknown_speaker = (
            yovoice.get("unknown_speaker", DEFAULT_UNKNOWN_SPEAKER)
            if isinstance(yovoice, dict)
            else DEFAULT_UNKNOWN_SPEAKER
        )
        raw_groups = options.get("groups")
        if raw_groups is None:
            file_name = options.get("aliases_file", DEFAULT_CONFIG_NAME)
            if not isinstance(file_name, str) or not file_name.strip():
                raise ValueError("config.speaker_alias.aliases_file 必须是非空字符串")
            path = Path(file_name)
            if not path.is_absolute() and ctx.config_dir is not None:
                path = ctx.config_dir / path
            groups = load_groups(path, unknown_speaker=unknown_speaker)
        else:
            groups = normalize_groups(raw_groups, unknown_speaker=unknown_speaker)

        alias_map = resolve_alias_map(groups, unknown_speaker=unknown_speaker)
        if not alias_map:
            ctx.report[self.name] = {
                "groups": len(groups),
                "aliases": 0,
                "mapped_total": 0,
                "by_alias": {},
            }
            return text

        ctx.speakers, stats = apply_aliases(ctx.speakers, alias_map)
        ctx.report[self.name] = {
            "groups": len(groups),
            "aliases": len(alias_map),
            "mapped_total": stats["mapped_total"],
            "by_alias": stats["by_alias"],
        }
        return text

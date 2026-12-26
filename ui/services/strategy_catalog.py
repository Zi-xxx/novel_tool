"""高级模式中的说话人归属细化策略目录。

这些策略默认全部关闭；目录只提供界面展示与本次会话草稿的配置覆盖映射，
不会写回 ``rules.yaml``。一键处理预设会显式把这些开关锁为 ``false``。
"""

from __future__ import annotations

from dataclasses import dataclass

from rules.speaker_evidence.aggressive import SPEAKER_STRATEGY_KEYS


@dataclass(frozen=True)
class SpeakerStrategyInfo:
    key: str
    title: str
    tier: str  # 补漏型 / 实验型
    risk: str  # 低风险 / 中风险 / 高风险
    summary: str
    detail: str
    default_enabled: bool = False

    @property
    def label(self) -> str:
        return f"{self.tier} · {self.risk}"


SPEAKER_STRATEGIES: tuple[SpeakerStrategyInfo, ...] = (
    SpeakerStrategyInfo(
        key="post_quote_tag_rejoin",
        title="空行后纯言语标签段回接",
        tier="补漏型",
        risk="低风险",
        summary="对白与下一段“许嘉怡低声道。”之间隔着空行时，把该标签段的主语接回对白。",
        detail=(
            "只接管原本为 [未知] 的对白；下一段必须是不含引号、不含句内标点的短句，"
            "并且最后一个分句以言语动词收尾（如“许嘉怡低声道。”）。"
            "“唐妩没动，低头收拾杯子。”这类动作或反应段不会被当作标签。"
        ),
    ),
    SpeakerStrategyInfo(
        key="narrative_subject_persistence",
        title="叙述主语延续",
        tier="补漏型",
        risk="中风险",
        summary="引号前最后一句叙述没有人物主语时，沿用同段更早叙述句的主语。",
        detail=(
            "只接管原本为 [未知] 的对白；不跨空行段落。若最后一句叙述里已经出现"
            "人物名/代词，只是位置不是主语（如定语或宾语），本策略不会替它猜人。"
        ),
    ),
    SpeakerStrategyInfo(
        key="turn_alternation_dialogue",
        title="两人对话轮换",
        tier="实验型",
        risk="中高风险",
        summary="同一空行块恰有两名明确参与者时，独立成段的无归属对白按上一说话人交替补全。",
        detail=(
            "只处理独立成段（standalone_line）且原来为 [未知] 的对白；同一空行块中"
            "必须恰好出现两个具体人名/已知说话人（排除代词）。参与者多于两人、"
            "少于两人或没有已知说话人锚点时不会猜测。"
        ),
    ),
    SpeakerStrategyInfo(
        key="inherit_previous_speaker",
        title="沿用上一个说话人",
        tier="实验型",
        risk="高风险",
        summary="所有仍未归属的对白都沿用最近一个已知说话人，适合愿意承担误归属风险时使用。",
        detail=(
            "只接管原本为 [未知] 的对白，但会跨空行、跨场景沿用最近一个已知说话人；"
            "没有已知说话人可用时仍保留 [未知]。误归属风险最高，建议先看试算示例。"
        ),
    ),
)
_BY_KEY = {info.key: info for info in SPEAKER_STRATEGIES}
SPEAKER_STRATEGY_DEFAULTS: dict[str, bool] = {
    info.key: info.default_enabled for info in SPEAKER_STRATEGIES
}


def speaker_strategy_info(key: str) -> SpeakerStrategyInfo | None:
    return _BY_KEY.get(key)


__all__ = [
    "SPEAKER_STRATEGIES",
    "SPEAKER_STRATEGY_DEFAULTS",
    "SPEAKER_STRATEGY_KEYS",
    "SpeakerStrategyInfo",
    "speaker_strategy_info",
]

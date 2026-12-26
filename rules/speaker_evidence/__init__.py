"""说话人归属的证据子模块：每个模块对应一类证据来源，全部是无状态的纯函数。

- pronouns：代词/称谓词匹配器 ``_PronounMatcher``
- window：归属上下文的段落窗口、引号内部打码与共享字符集
- names：人名/代词候选的清洗与解析（定语守卫、兼语、最早提及、重叠告警）
- verb：开引号前上下文中的言语动词（优先级 1）
- comma：逗号尾置台词的逗号前分句主语（优先级 2）
- colon：冒号引导句主语与听者线索回填（优先级 3、4）
- post_quote：闭引号后紧邻叙述的主语（优先级 5）
- narrative：开引号前最后一个完整叙述句的主语（优先级 6）
- aggressive：默认关闭的细化策略（空行后纯言语标签段回接、叙述主语延续、
  两人对话轮换、沿用上一个说话人），只接管保守链的 fallback

依赖方向：pronouns、window ← names ← verb、comma、colon、post_quote、narrative、
aggressive ← 规则主模块 ``rules.speaker_attribution``。子模块不 import 规则主模块，
归属裁定顺序只在主模块 ``SpeakerAttributionRule.apply`` 一处。
"""

from __future__ import annotations

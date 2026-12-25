"""核心层文本共享工具：引号配对、言语动词命中、词表引用、撇号判定与内置兜底词表。

``core/`` 内的候选人名/候选引号扫描与 ``rules/`` 的规则共用这里的实现；
依赖方向只允许 ``rules → core``，core 内模块不得反向导入 ``rules``。
"""

from __future__ import annotations

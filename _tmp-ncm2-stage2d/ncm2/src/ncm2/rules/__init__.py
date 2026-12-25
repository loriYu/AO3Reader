"""规则识别与只读诊断（NCM2-P1-B，方案 B）。

本包为规则识别 / 建议 / 只读诊断层：

- ``constants``：从 NCM1 固定版本迁入的内建规则、词典与规则集版本留痕；
- ``engine``：规则匹配 / 排序 / 替换 / 校验纯函数；
- ``ad_diagnosis``：广告识别与诊断纯函数（只诊断，不删除、不落盘）；
- ``suggestion``：复用既有元数据 / 归一 / 标签 / 完结模块的只读候选建议；
- ``service``：聚合编排，产出只读诊断结果。

硬边界（与《第一阶段规则处理实施范围》一致）：
- 纯函数层不访问数据库、文件系统、Qt、网络，不持有跨调用共享可变状态；
- 本批不实现规则持久化编辑、不写回书目、不触发云端动作；
- NCM1 未接线的 ``byline`` / ``titleclean`` 不在本包接入。
"""

from __future__ import annotations

from . import (  # noqa: F401
    ad_diagnosis,
    adlexicon,
    constants,
    engine,
    rule_store,
    service,
    suggestion,
)

__all__ = [
    "ad_diagnosis", "adlexicon", "constants", "engine",
    "rule_store", "service", "suggestion",
]

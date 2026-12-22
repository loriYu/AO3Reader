"""完结状态保守识别（基于结尾片段关键词）。

口径：
- 只看正文结尾片段；缺章节信息、正文过短或无命中词时置 ``未知``，交人工 / 后续扫描；
- 未完结信号优先于完结信号；不在信息不足时把残篇判为已完结；
- 完整章节结构解析、残篇截断双页签识别归后续批次。
"""

from __future__ import annotations

from ..models import COMPLETION_FINISHED, COMPLETION_UNFINISHED, COMPLETION_UNKNOWN

_TAIL_LENGTH = 600
_MIN_BODY_LENGTH = 200

_FINISHED_MARKERS = (
    "全文完", "大结局", "完结", "正文完", "番外完",
    "（完）", "(完)", "（全文完）", "【完】", "【全文完】",
)
_UNFINISHED_MARKERS = ("未完待续", "待续", "未完")


def detect_completion(body: str) -> str:
    """依据结尾片段关键词返回完结状态枚举值。"""
    text = (body or "").strip()
    if len(text) < _MIN_BODY_LENGTH:
        return COMPLETION_UNKNOWN

    tail = text[-_TAIL_LENGTH:]
    if any(marker in tail for marker in _UNFINISHED_MARKERS):
        return COMPLETION_UNFINISHED
    if any(marker in tail for marker in _FINISHED_MARKERS):
        return COMPLETION_FINISHED
    return COMPLETION_UNKNOWN

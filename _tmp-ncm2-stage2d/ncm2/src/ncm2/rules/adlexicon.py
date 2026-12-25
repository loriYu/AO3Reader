"""自定义广告词 / 正则注入层（迁入自 NCM1 ``modules/adlexicon.py``）。

口径：
- NCM1 内建默认广告词表即为空（``RuleStore.ad_keywords = []``），广告词来自用户
  手工补充或规则生成确认；本批不臆造默认广告词，也不做规则持久化编辑；
- 本层为进程内存态：``set_extra_ad_keywords`` / ``set_extra_ad_patterns`` 在
  诊断会话内注入额外词，不落库、不写文件、不写 ``rules.json``；
- 正则编译失败的条目丢弃（与 NCM1 一致）；额外正则忽略大小写。

纯函数边界：本模块不访问数据库、文件系统、Qt、网络；词表为模块级可变状态，
仅由显式注入接口改写，诊断本身不修改它。
"""

from __future__ import annotations

import re
from typing import Optional

#: 进程内额外广告词（小写去重保序，默认空）。
_EXTRA_AD_KEYWORDS: list[str] = []
#: 进程内额外广告正则（默认空）。
_EXTRA_AD_PATTERNS: list[re.Pattern[str]] = []


def set_extra_ad_keywords(words: Optional[list[str]]) -> None:
    """注入额外广告词（去空白、按小写去重保序，保留原词大小写）；``None`` 清空。"""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in words or []:
        word = str(raw or "").strip()
        if not word:
            continue
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(word)
    _EXTRA_AD_KEYWORDS[:] = cleaned


def set_extra_ad_patterns(patterns: Optional[list[object]]) -> None:
    """注入额外广告正则；已编译正则直接保留，字符串编译失败的条目丢弃；忽略大小写。``None`` 清空。"""
    compiled: list[re.Pattern[str]] = []
    for raw in patterns or []:
        if isinstance(raw, re.Pattern):
            compiled.append(raw)
            continue
        pattern = str(raw or "").strip()
        if not pattern:
            continue
        try:
            compiled.append(re.compile(pattern, re.I))
        except re.error:
            continue
    _EXTRA_AD_PATTERNS[:] = compiled


def extra_ad_keywords() -> list[str]:
    """当前额外广告词副本（只读视图）。"""
    return list(_EXTRA_AD_KEYWORDS)


def hit_extra_ad(text: str) -> bool:
    """文本是否命中任一额外广告词（子串包含，忽略大小写）或额外正则（search）。

    无额外词 / 正则时返回 ``False``。
    """
    if not text:
        return False
    if _EXTRA_AD_KEYWORDS:
        low = text.lower()
        if any(word.lower() in low for word in _EXTRA_AD_KEYWORDS):
            return True
    for pattern in _EXTRA_AD_PATTERNS:
        if pattern.search(text):
            return True
    return False

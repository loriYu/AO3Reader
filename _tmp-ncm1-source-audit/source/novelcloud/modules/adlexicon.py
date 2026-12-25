"""手工自定义广告规则表（纯关键词子串 + 自定义正则，忽略大小写命中）。

内置广告正则写死在 adclean.py / completion_scan.py；用户在「规则与词库」里手工补的
关键词、以及从广告段自动生成并确认保存的正则，集中放在这里，由 RuleStore 持久化到
rules.json，启动和规则变更时由 app.py 注入。书头、书尾、简介提取、完结判定四处的
清洗判定都叠加这张表。
"""
from __future__ import annotations

import re

_EXTRA: list[str] = []
_EXTRA_PATTERNS: list[re.Pattern] = []


def set_extra_ad_keywords(words) -> None:
    """注入手工广告词表；去空白、去重、保序。空表也允许。"""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in words or []:
        word = str(raw).strip()
        if not word:
            continue
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(word)
    _EXTRA[:] = cleaned


def set_extra_ad_patterns(patterns) -> None:
    """注入已编译的广告正则（target=ad 的启用规则）；编译失败的丢弃。"""
    compiled: list[re.Pattern] = []
    for raw in patterns or []:
        if isinstance(raw, re.Pattern):
            compiled.append(raw)
            continue
        try:
            compiled.append(re.compile(str(raw), re.I))
        except re.error:
            continue
    _EXTRA_PATTERNS[:] = compiled


def extra_ad_keywords() -> list[str]:
    return list(_EXTRA)


def hit_extra_ad(text: str) -> bool:
    """文本命中任一手工关键词（子串）或任一自定义广告正则，即判广告。"""
    if not text:
        return False
    if _EXTRA:
        low = text.lower()
        if any(word.lower() in low for word in _EXTRA):
            return True
    for pattern in _EXTRA_PATTERNS:
        if pattern.search(text):
            return True
    return False

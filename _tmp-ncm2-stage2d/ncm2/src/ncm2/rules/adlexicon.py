"""自定义广告词 / 正则（纯函数，上下文显式传递，无跨调用共享可变状态）。

迁入自 NCM1 ``modules/adlexicon.py``；命中语义保持一致：关键词子串包含、忽略大小写；
自定义正则 ``search``、忽略大小写；编译失败条目丢弃。

与 NCM1 的差异：NCM1 用模块级可变列表在进程内注入一次；本批去除模块级会话状态，
额外广告词 / 正则由诊断调用方作为参数显式传入。一次诊断注入的词不污染下一次诊断，
并发诊断之间互不影响。本层不做规则持久化、不落库、不写 ``rules.json``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence


def clean_extra_keywords(words: Iterable[object] | None) -> tuple[str, ...]:
    """去空白、按小写去重保序，返回不可变元组（保留原词大小写）。"""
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
    return tuple(cleaned)


def compile_extra_patterns(patterns: Iterable[object] | None) -> tuple[re.Pattern[str], ...]:
    """编译额外正则；已编译正则直接保留，字符串编译失败的条目丢弃；忽略大小写。"""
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
    return tuple(compiled)


@dataclass(frozen=True)
class DiagnosisContext:
    """一次诊断固定的不可变规则快照。

    额外广告词与编译后正则在诊断入口统一规范化为不可变元组；同一次诊断的
    正文、书头、简介、候选建议共用同一份快照，不重复消费生成器，跨诊断 /
    并发之间互不污染。本结构不持久化、不落库。
    """

    keywords: tuple[str, ...]
    patterns: tuple[re.Pattern[str], ...]


def build_context(
    words: Iterable[object] | None = None,
    patterns: Iterable[object] | None = None,
) -> DiagnosisContext:
    """在诊断入口把传入的广告词 / 正则规范化为一份不可变快照。"""
    return DiagnosisContext(clean_extra_keywords(words), compile_extra_patterns(patterns))


def hit_extra_ad(
    text: str,
    keywords: Sequence[object] | None = None,
    patterns: Sequence[re.Pattern[str]] | None = None,
) -> bool:
    """文本是否命中任一额外广告词（子串、忽略大小写）或额外正则（search）。

    无额外词 / 正则时返回 ``False``；上下文由调用方显式传入，模块内不保存会话状态。
    ``patterns`` 应为 :func:`compile_extra_patterns` 编译后的不可变序列。
    """
    if not text:
        return False
    if keywords:
        low = text.lower()
        if any(str(word).lower() in low for word in keywords):
            return True
    for pattern in patterns or ():
        if pattern.search(text):
            return True
    return False

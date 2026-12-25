"""规则引擎纯函数（迁入自 NCM1 ``modules/rules.py``）。

纯函数约束：不访问数据库、文件系统、Qt、网络；不持有跨调用共享可变状态；
相同输入与规则版本得到确定性结果。规则集数据来自 :mod:`constants`。
"""

from __future__ import annotations

import re
from typing import Optional

from . import constants

#: ReDoS 高危模式（对齐 NCM1 ``RISK_PATTERNS``）。
_RISK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\((?:[^()]*[+*][^()]*)\)[+*{]"),                      # (a+)+ / (a*)*
    re.compile(r"\((?:[^()]*\|[^()]*)\)[+*{]"),                        # (a|b)+ 分支内又量词
    re.compile(r"(?:\.\*){2,}"),                                        # .*.*
    re.compile(r"(?:\[[^\]]+\][+*]){2,}"),                              # [a-z]+[0-9]+...
)

#: 章节标题判定（逐字对齐 NCM1 ``parsers/txt.py`` CHAPTER_RE）。诊断排除章节行用；
#: 完整章节结构解析仍属完结识别专题，本批不做连续性校验。
_CHAPTER_RE = re.compile(
    r"^[\s\u3000]*(?:"
    r"(?:第\s*[0-9０-９零一二三四五六七八九十百千万两]{1,12}|[0-9０-９]{1,12})\s*"
    r"(?:章|节(?!课|车厢|日|假|目|奏|礼|约|度|期|录|庆|食)|卷|集(?![合和])|回(?![合来事去])|话|部(?![分赛游]))"
    r"(?:[^\n]{0,50})?"
    r"|[零一二三四五六七八九十百千万两]{1,12}\s*(?:章|节(?!课|车厢|日|假|目|奏|礼|约|度|期|录|庆|食)|卷|集(?![合和])|话|部(?![分赛游]))"
    r"(?:[^\n]{0,50})?"
    r"|(?:Chapter|CHAPTER|Section|SECTION|Part|PART|Episode|EPISODE|No\.|No)\s*[0-9]{1,4}(?:[^\n]{0,50})?"
    r"|(?:序章|楔子|前言|后记|尾声|终章|完结章)[^\n]{0,40}"
    r"|[^\n]{0,16}(?:番外|特别篇|小剧场)[^\n]{0,16}"
    r")[ \t　]*$",
)


def check_pattern(pattern: str) -> tuple[bool, str]:
    """正则合法性 / ReDoS 校验（对齐 NCM1 ``check_pattern``）。

    返回 ``(是否通过, 原因)``；不通过时原因非空。
    """
    if not pattern:
        return False, "正则不能为空"
    if len(pattern) > 300:
        return False, "正则过长（超过 300 字符）"
    try:
        re.compile(pattern)
    except re.error as exc:
        return False, f"正则语法错误：{exc}"
    for risk in _RISK_PATTERNS:
        if risk.search(pattern):
            return False, "正则存在灾难性回溯风险（嵌套量词），已拒绝"
    return True, ""


def enabled_rules(
    rules: Optional[list[dict[str, object]]] = None,
    target: Optional[str] = None,
) -> list[dict[str, object]]:
    """启用规则，按 ``(priority, id)`` 稳定排序（对齐 NCM1 ``enabled_rules``）。

    ``target`` 给定时，规则目标取 ``target`` / ``all`` / 空 之一即纳入。
    """
    source = list(constants.DEFAULT_RULES if rules is None else rules)
    active = [r for r in source if bool(r.get("enabled", True))]
    if target:
        active = [r for r in active if r.get("target") in (target, "all", None)]
    return sorted(
        active,
        key=lambda r: (int(r.get("priority", 100)), str(r.get("id", ""))),
    )


def apply(
    text: str,
    target: str = "filename",
    max_len: int = 20000,
    rules: Optional[list[dict[str, object]]] = None,
) -> str:
    """按启用规则逐条替换（对齐 NCM1 ``RuleStore.apply``）。

    - 空文本原样返回；超长文本只对前 ``max_len`` 字符应用规则，尾部原样保留；
    - 规则模式未通过校验、或单条替换抛 ``re.error`` 时跳过该条，不中断其余规则；
    - 纯函数：不写盘、不落库。
    """
    if not text:
        return text
    sample = text[:max_len]
    for rule in enabled_rules(rules, target):
        pattern = str(rule.get("pattern", ""))
        ok, _ = check_pattern(pattern)
        if not ok:
            continue
        replacement = str(rule.get("replacement", ""))
        try:
            sample = re.sub(pattern, replacement, sample)
        except re.error:
            continue
    return sample + text[max_len:]


def classify(token: str, lexicon: Optional[dict[str, tuple[str, ...]]] = None) -> Optional[str]:
    """把括号里的词归类为 ``version`` / ``status`` / ``quality``（对齐 NCM1 ``classify``）。

    命中任一词典值（子串、忽略大小写）即返回该类别；未命中返回 ``None``。
    """
    values = constants.DEFAULT_LEXICON if lexicon is None else lexicon
    token_norm = token.strip().lower()
    if not token_norm:
        return None
    for category, words in values.items():
        for word in words:
            if word and word.lower() in token_norm:
                return category
    return None


def is_chapter_line(line: str) -> bool:
    """保守判断一行是否为章节标题（诊断排除用，不做结构解析）。"""
    return bool(_CHAPTER_RE.match(line or ""))

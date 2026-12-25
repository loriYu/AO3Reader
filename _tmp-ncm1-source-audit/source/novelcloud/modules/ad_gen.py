"""从一段粘贴的广告原文，启发式提炼候选广告正则。

不是语义理解：把段里的变量（网址、群号、微信号、数字、日期、空白）抽象成通配，
固定中文话术保留为字面锚点。生成结果必须在原文上自测命中、通过 ReDoS 检查，
再交给界面预览，人工确认后才保存；提炼不出含中文锚点的规则时，退化为关键词子串。
"""
from __future__ import annotations

import re

# 变量 token：顺序很重要，先匹配更具体的网址/号段，再退到纯数字。
_URL = re.compile(
    r"https?://\S+|\bwww\.\S+|\b[^\s，。！？、：:；;（）()【】\[\]]*\."
    r"(?:com|net|org|cn|cc|xyz|top|info|me|la)\b[^\s，。！？、：:；;（）()【】\[\]]*",
    re.I,
)
_ACCOUNT = re.compile(
    r"(?:[Qq]{1,2}群?|群号|加群|进群|公众号|微信号?|微[Xx信]|v信|威信|扣扣|裙号)"
    r"\s*[:：]?\s*[\w\-、， ]{4,}",
    re.I,
)
_DATE = re.compile(r"\d{4}\s*[-年/]\s*\d{1,2}(?:[-月/]\s*\d{1,2}日?)?")
_NUMBER = re.compile(r"\d+")
_WS = re.compile(r"\s+")


def _tokens(text: str) -> list[tuple[str, str]]:
    """把文本切成 (类型, 片段)；类型 url/account/date/number/ws/literal。"""
    tokens: list[tuple[str, str]] = []
    i = 0
    pattern = re.compile(f"({_URL.pattern})|({_ACCOUNT.pattern})|({_DATE.pattern})|({_NUMBER.pattern})|({_WS.pattern})", re.I)
    last = 0
    for m in pattern.finditer(text):
        if m.start() > last:
            tokens.append(("literal", text[last:m.start()]))
        if m.group(1) is not None:
            tokens.append(("url", m.group(0)))
        elif m.group(2) is not None:
            tokens.append(("account", m.group(0)))
        elif m.group(3) is not None:
            tokens.append(("date", m.group(0)))
        elif m.group(4) is not None:
            tokens.append(("number", m.group(0)))
        else:
            tokens.append(("ws", m.group(0)))
        last = m.end()
    if last < len(text):
        tokens.append(("literal", text[last:]))
    return tokens


def _wildcard(kind: str) -> str:
    return {
        "url": r"\S*",
        "account": r"[\w\-、， ]{4,}",
        "date": r"\d{4}\s*[-年/]\s*\d{1,2}(?:[-月/]\s*\d{1,2}日?)?",
        "number": r"\d+",
        "ws": r"\s*",
    }.get(kind, r"")


def generate_ad_rule(text: str) -> dict:
    """返回候选：pattern（可能为空串）、keyword（退化用关键词）、ok、reason。"""
    raw = (text or "").strip()
    if not raw:
        return {"pattern": "", "keyword": "", "ok": False, "reason": "内容为空"}

    tokens = _tokens(raw)
    pieces: list[str] = []
    anchor_chars = 0
    for kind, chunk in tokens:
        if kind == "literal":
            esc = re.escape(chunk)
            pieces.append(esc)
            anchor_chars += sum(1 for ch in chunk if "\u4e00" <= ch <= "\u9fff")
        else:
            pieces.append(_wildcard(kind))

    pattern = "".join(pieces)
    keyword = _fallback_keyword(tokens)

    # 正则必须至少含 2 个中文字面锚点，否则太宽，退化为关键词子串。
    if anchor_chars < 2:
        return {"pattern": "", "keyword": keyword, "ok": False,
                "reason": "这段变量太多、没有可保留的中文锚点，已退化为关键词"}

    try:
        re.compile(pattern, re.I)
    except re.error as exc:
        return {"pattern": "", "keyword": keyword, "ok": False, "reason": f"正则语法错误：{exc}"}

    if not re.search(pattern, raw, re.I):
        return {"pattern": "", "keyword": keyword, "ok": False,
                "reason": "生成的规则没能命中原文，已退化为关键词"}

    return {"pattern": pattern, "keyword": keyword, "ok": True,
            "reason": "已生成候选规则，请在预览里确认命中范围"}


def _fallback_keyword(tokens: list[tuple[str, str]]) -> str:
    """取最长的连续中文片段作为退化关键词。"""
    best = ""
    for kind, chunk in tokens:
        if kind != "literal":
            continue
        zh = "".join(ch for ch in chunk if "\u4e00" <= ch <= "\u9fff")
        if len(zh) > len(best):
            best = zh
    return best[:20]

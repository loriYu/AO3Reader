"""待确认原因归类：把「；」分隔的长句子归一成少数几类，供弹窗汇总和待确认中心做筛选。

一条书可能同时命中多类（比如「作者缺失；版本差异待确认」），所以分类计数会大于书的总数，
这是故意的——用户要的是「按原因找书」，一本书有两条毛病就该在两个分类里都出现。
"""
from __future__ import annotations

CATEGORY_AUTHOR = "作者缺失"
CATEGORY_TITLE = "书名待定"
CATEGORY_VERSION = "版本差异"
CATEGORY_STATUS = "状态冲突"
CATEGORY_NAME = "文件名/编码"
CATEGORY_EXTRA = "疑似番外"
CATEGORY_INCOMPLETE = "残缺/截断"
CATEGORY_SAME = "疑似重复"
CATEGORY_OTHER = "其他原因"

# 扫尾判完结送待处理的细分档位（按 reason 文案识别），待整理页单独筛用。
SCAN_MAYBE = "疑似完结"
SCAN_BROKEN = "残缺"
SCAN_CUT = "截断"

ORDER = [CATEGORY_AUTHOR, CATEGORY_VERSION, CATEGORY_TITLE, CATEGORY_STATUS,
         CATEGORY_NAME, CATEGORY_EXTRA, CATEGORY_INCOMPLETE, CATEGORY_SAME,
         CATEGORY_OTHER]

CATEGORY_HINTS = {
    CATEGORY_AUTHOR: "识别不出作者。补作者，或明确留空后确认。",
    CATEGORY_VERSION: "同一本书有多个文件，更号/字数/章节/完结状态不一致；要选保留哪一版。",
    CATEGORY_TITLE: "书名没识别出来，需要手动填书名。",
    CATEGORY_STATUS: "完结状态和文件名/内容对不上；确认它到底是已完结还是未完。",
    CATEGORY_NAME: "文件名乱码、编码异常或命名不规范；需要修名/转码。",
    CATEGORY_EXTRA: "疑似独立番外内容；确认是并入正文还是单独处理。",
    CATEGORY_INCOMPLETE: "结尾残缺或被截断，正文没收住；需要补全、重新下载或重传。",
    CATEGORY_SAME: "可能和书库里另一本书是同一本；需要查重、合并或拆成两本。",
    CATEGORY_OTHER: "不属于以上已知类型的剩余原因；原因被擦空的旧书也会落这里。",
}

_SPLIT = "；;"


def split_reasons(text: str) -> list[str]:
    """把「作者缺失（允许留空，不猜测）；版本差异待确认：xxx」切成条目。

    只按全角/半角分号切：原因正文里常带逗号（「字符数 12 万，章节 300」），
    按逗号切会碎成一堆没意义的片段。
    """
    if not text:
        return []
    out: list[str] = []
    for piece in text.replace("\n", "；").replace(";", "；").split("；"):
        item = piece.strip(" 。.")
        if item:
            out.append(item)
    return out or [text.strip()]


def category_of(reason: str) -> str:
    """单条原因 → 分类名。"""
    text = reason or ""
    # 番外要排在「文件名」之前：这条原因里也带「文件名」三个字
    if "疑似独立番外" in text or "疑似番外" in text:
        return CATEGORY_EXTRA
    if "疑似同一本书" in text or "查重" in text:
        return CATEGORY_SAME
    if "残缺" in text or "截断" in text:
        return CATEGORY_INCOMPLETE
    if "作者缺失" in text or "没有作者" in text:
        return CATEGORY_AUTHOR
    # 版本差异原因会用「；」追加对比结论（新文件更完整/章节明显少于现有版本/
    # 两者差异不大），这些片段本身不带「版本差异」四个字，必须一起归到版本类，
    # 否则每本版本冲突书都会在「其他原因」里重复出现一次。
    if any(k in text for k in ("版本差异", "版本比较", "新文件", "现有版本", "两者差异")):
        return CATEGORY_VERSION
    if "无法确定书名" in text or ("书名" in text and "空" in text):
        return CATEGORY_TITLE
    if "状态冲突" in text or "完结状态" in text:
        return CATEGORY_STATUS
    if "乱码" in text or "编码" in text or "文件名" in text:
        return CATEGORY_NAME
    return CATEGORY_OTHER


def categories_of(reason_text: str) -> list[str]:
    """一本书的全部原因分类（去重，按固定顺序）。

    原因被擦空（历史「重新识别」把「作者缺失」剪掉、书却仍停在待确认）时归到「其他原因」，
    不然这类书在按原因筛选的界面上哪儿都点不到，看起来像是凭空少了。
    """
    if not (reason_text or "").strip():
        return [CATEGORY_OTHER]
    found: set[str] = set()
    for reason in split_reasons(reason_text):
        found.add(category_of(reason))
    return [name for name in ORDER if name in found]


def drop_category(text: str, category: str, limit: int = 255) -> str:
    """按分类整条删原因，剩下的用「；」拼回去。

    不能按关键字删：版本差异原因的对比结论（「新文件更完整（章节或字数更多）」）
    这半句本身不带「版本差异」，只删关键字会把它留在书里，
    定版删掉旧版后就成了「只剩一版却还挂着版本原因」的僵尸书。
    """
    kept = [r for r in split_reasons(text) if r and category_of(r) != category]
    return "；".join(kept)[:limit]


def summarize(reason_texts: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for text in reason_texts:
        for name in categories_of(text):
            counts[name] = counts.get(name, 0) + 1
    return counts


def short_note(reason_text: str, limit: int = 2) -> str:
    """给表格/弹窗用的一行简写，比如「作者缺失、版本差异」。"""
    if not (reason_text or "").strip():
        return "原因未记录（识别结果可能已齐，等你点头）"
    names = categories_of(reason_text)
    return "、".join(names[:limit]) if names else "需要确认"


def scan_kind(reason: str) -> str | None:
    """扫尾判完结送出的细分档位；不是扫尾原因返回 None。

    识别顺序：残缺 → 截断 → 疑似完结（完结状态待定）。
    """
    text = reason or ""
    if "残缺" in text:
        return SCAN_BROKEN
    if "截断" in text:
        return SCAN_CUT
    if "完结状态待定" in text:
        return SCAN_MAYBE
    return None

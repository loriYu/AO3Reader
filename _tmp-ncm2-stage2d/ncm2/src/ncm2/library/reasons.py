"""待整理原因九类细分归类（只读归类层，对齐 NCM1 固定 SHA eaa36658）。

语义基线：NCM1 ``modules/reasons.py``。本模块保留 NCM1 九类固定枚举、固定排序、
自由文本原因的切分 / 归类 / 汇总 / 简写 / 扫尾档位识别；同时提供 NCM2 既有五类
**结构化标记**到九类原因的只读映射。

边界（本批只读档 1）：
- 归类结果只在内存 / 视图层派生，**不写回数据库**，不修改原始标记；
- 不把自由文本或猜测关键词当成真实结构化标记；结构化标记无法准确映射的部分归入
  「其他原因」，并保留原始标记供检查；
- 同一条资料可命中多个类别，相同类别去重，排序与 NCM1 固定顺序一致；
- 不扩展九类枚举，不擅自增加同义类别。

NCM2 五类结构化标记 → NCM1 九类映射（不能一一对应的部分如实标注）：

| NCM2 标记（PENDING_REASON_*） | NCM1 类别 | 说明 |
| --- | --- | --- |
| ``重复/版本候选`` | 疑似重复 + 版本差异 | NCM2 候选记录同时承载「查重同一本」与「多版本对比」两种语义，一条标记命中两类 |
| ``作者待补`` | 作者缺失 | 直接对应 |
| ``完结状态待核`` | 状态冲突 | 完结状态与文件名 / 内容对不上，待人工确认 |
| ``书名待定`` | 书名待定 | 直接对应 |
| ``其他`` | 其他原因 | 直接对应 |

NCM1 九类中以下三类在 NCM2 五类结构化标记里**没有直接来源**，本批不从书名 / 简介 /
正文关键词反推归类：
- 文件名/编码（CATEGORY_NAME）；
- 疑似番外（CATEGORY_EXTRA）；
- 残缺/截断（CATEGORY_INCOMPLETE）。
"""

from __future__ import annotations

from . import models

# ---- NCM1 九类固定枚举（命名与取值对齐 reasons.py，不改字） ----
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

# NCM1 固定排序（注意：版本差异在书名待定之前）。
ORDER: list[str] = [
    CATEGORY_AUTHOR, CATEGORY_VERSION, CATEGORY_TITLE, CATEGORY_STATUS,
    CATEGORY_NAME, CATEGORY_EXTRA, CATEGORY_INCOMPLETE, CATEGORY_SAME,
    CATEGORY_OTHER,
]

CATEGORY_HINTS: dict[str, str] = {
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
    """单条自由文本原因 → 分类名。"""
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
    """按分类整条删原因，剩下的用「；」拼回去（对齐 NCM1 ``drop_category``）。

    不能按关键字删：版本差异原因的对比结论（「新文件更完整（章节或字数更多）」）
    这半句本身不带「版本差异」，只删关键字会把它留在书里，定版删掉旧版后就成了
    「只剩一版却还挂着版本原因」的僵尸书。
    """
    kept = [r for r in split_reasons(text) if r and category_of(r) != category]
    return "；".join(kept)[:limit]


def summarize(reason_texts: list[str]) -> dict[str, int]:
    """对一组自由文本原因汇总各类计数；一类可重复命中，计数大于书数是故意的。"""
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


# ---- NCM2 结构化标记 → NCM1 九类只读映射 ----

# 注意：通用「重复/版本候选」标记只说明资料处于候选待决议状态，不单独证明
# 「版本差异」或「疑似重复」；在没有其他可靠结构化证据时归入「其他原因」，
# 不得仅凭候选状态推导这两类。版本 / 疑似重复的独立结构化字段（如候选匹配依据、
# 版本关系）当前不在本函数的标记输入范围内，不在此处据自由文本或候选状态反推。
_MARKER_TO_CATEGORIES: dict[str, tuple[str, ...]] = {
    models.PENDING_REASON_CANDIDATE: (),
    models.PENDING_REASON_AUTHOR: (CATEGORY_AUTHOR,),
    models.PENDING_REASON_COMPLETION: (CATEGORY_STATUS,),
    models.PENDING_REASON_TITLE: (CATEGORY_TITLE,),
    models.PENDING_REASON_OTHER: (CATEGORY_OTHER,),
}

# 无结构化来源的 NCM1 类别（保留供文档 / 调试核对，不参与自动归类）。
CATEGORIES_WITHOUT_MARKER: tuple[str, ...] = (
    CATEGORY_VERSION, CATEGORY_SAME,
    CATEGORY_NAME, CATEGORY_EXTRA, CATEGORY_INCOMPLETE,
)


def categories_for_markers(markers: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """把 NCM2 结构化标记映射到 NCM1 九类（去重，按 NCM1 固定顺序）。

    - 已知标记按映射表归类；通用候选标记不含具体原因证据，不映射到版本差异 /
      疑似重复，仅在无其他可靠证据时随空口径落「其他原因」；
    - 未知标记不猜类别，归入「其他原因」；原始标记由调用方保留，本函数不回写、
      不改标记；
    - 空输入返回 [其他原因]，与 NCM1 空原因口径一致。
    """
    found: set[str] = set()
    unknown: bool = False
    for marker in markers or ():
        if marker in _MARKER_TO_CATEGORIES:
            found.update(_MARKER_TO_CATEGORIES[marker])
        else:
            unknown = True
    if not markers and not unknown:
        return (CATEGORY_OTHER,)
    if unknown:
        found.add(CATEGORY_OTHER)
    if not found:
        found.add(CATEGORY_OTHER)
    return tuple(name for name in ORDER if name in found)


def summarize_marker_groups(
    marker_groups: list[tuple[str, ...]],
) -> dict[str, int]:
    """对一组资料的结构化标记分组汇总九类计数（只读，供待整理页按类统计）。"""
    counts: dict[str, int] = {}
    for markers in marker_groups:
        for name in categories_for_markers(markers):
            counts[name] = counts.get(name, 0) + 1
    return counts

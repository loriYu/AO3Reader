"""完结状态保守识别与章节结构只读线索（IN-next-A A2）。

口径（保守、可解释，不冒充完整闭环）：
- ``detect_completion`` 沿用既有结尾关键词口径，返回 ``已完结 / 未完结 / 未知`` 三值，
  供入库链路落 ``books.completion``；
- ``analyze_chapters`` 在其之上做章节结构识别（章节标题 / 小节编号 / 番外 / 编号异常），
  产出**只读判定线索**：状态线索、原因、证据位置（行号 / 标题原文）与章节计数；
- 本批只产出候选与线索，**不自动写入完结状态**；正式完结状态仍须经既有人工确认 /
  写回链路（``writer``）；无法判断时保留 ``unknown``，不强行归类为已完结 / 未完结；
- 完整章节结构解析、残篇截断双页签判定的细化口径归后续批次，本批规则保守可复核。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import COMPLETION_FINISHED, COMPLETION_UNFINISHED, COMPLETION_UNKNOWN

_TAIL_LENGTH = 600
_MIN_BODY_LENGTH = 200

_FINISHED_MARKERS = (
    "全文完", "大结局", "完结", "正文完", "番外完",
    "（完）", "(完)", "（全文完）", "【完】", "【全文完】",
)
_UNFINISHED_MARKERS = ("未完待续", "待续", "未完")

# 章节标题：第X章/节/卷/回；番外；阿拉伯数字小节；Chapter N。
_CHAPTER_RE = re.compile(
    r"^\s*(?:"
    r"第\s*[0-9一二三四五六七八九十百零〇]+\s*[章节卷回篇]"
    r"|番外(?:篇|·|外篇)?[^\n]{0,20}"
    r"|Chapter\s+\d+"
    r"|\d{1,3}\s*[、.．]\s*\S"
    r"|\d{1,3}\s+\S"
    r")"
)
# 抽取可解析序号（中文数字保守转换 1–99）。
_CN_NUM = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_NUM_RE = re.compile(r"(\d{1,3})")
_CN_NUM_RE = re.compile(r"第\s*([0-9一二三四五六七八九十百零〇]+)\s*[章节卷回篇]")

# 线索状态（独立于 books.completion 三值枚举，仅作候选留痕）。
SIGNAL_FINISHED = "finished"
SIGNAL_UNFINISHED = "unfinished"
SIGNAL_PARTIAL = "partial"
SIGNAL_TRUNCATED = "truncated"
SIGNAL_UNKNOWN = "unknown"


def _cn_to_int(text: str) -> int | None:
    """保守把常见中文序号转阿拉伯数字（1–99）；超出范围返回 None。"""
    if text.isdigit():
        return int(text)
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        value = tens * 10 + ones
        return value if 1 <= value <= 99 else None
    if len(text) == 1 and text in _CN_NUM:
        return _CN_NUM[text]
    return None


def _chapter_number(title: str) -> int | None:
    m = _CN_NUM_RE.search(title)
    if m:
        return _cn_to_int(m.group(1))
    m = _NUM_RE.search(title)
    if m:
        return int(m.group(1))
    return None


@dataclass(frozen=True)
class ChapterEvidence:
    """单条章节证据：行号（1 起）、种类、标题原文。"""

    line_no: int
    kind: str
    text: str


@dataclass(frozen=True)
class CompletionSignal:
    """章节扫描只读线索（不落正式完结字段）。"""

    state: str
    reason: str
    chapter_count: int = 0
    chapter_numbers: tuple[int, ...] = field(default_factory=tuple)
    evidence: tuple[ChapterEvidence, ...] = field(default_factory=tuple)
    tail: str = ""


def detect_completion(body: str) -> str:
    """依据结尾片段关键词返回完结状态枚举值（既有口径，保持不变）。"""
    text = (body or "").strip()
    if len(text) < _MIN_BODY_LENGTH:
        return COMPLETION_UNKNOWN

    tail = text[-_TAIL_LENGTH:]
    if any(marker in tail for marker in _UNFINISHED_MARKERS):
        return COMPLETION_UNFINISHED
    if any(marker in tail for marker in _FINISHED_MARKERS):
        return COMPLETION_FINISHED
    return COMPLETION_UNKNOWN


def _is_short_chapter_line(line: str) -> bool:
    """数字小节标题行通常较短；过长行视为正文，避免误判。"""
    return len(line.strip()) <= 30


def _chapter_kind(title: str) -> str:
    if title.startswith("番外"):
        return "extra"
    if title.lower().startswith("chapter"):
        return "chapter_en"
    if _CN_NUM_RE.search(title):
        return "chapter_cn"
    return "section_num"


def match_chapter_line(line: str) -> bool:
    """判断单行是否命中章节标题规则。

    复用 :data:`_CHAPTER_RE` 与短行排除规则，正则、规则与顺序保持不变；
    供 :func:`analyze_chapters` 与流式章节扫描共用，避免规则重复实现。
    """
    stripped = line.strip()
    if not stripped:
        return False
    if not _CHAPTER_RE.match(stripped):
        return False
    if _NUM_RE.search(stripped) and not _CN_NUM_RE.search(stripped) and not _is_short_chapter_line(stripped):
        return False
    return True


def analyze_chapters(body: str) -> CompletionSignal:
    """识别章节结构并产出完结 / 残篇 / 截断只读线索。

    返回 ``CompletionSignal``；本函数只读正文，不写台账、不改完结字段。
    """
    text = (body or "").strip()
    if len(text) < _MIN_BODY_LENGTH:
        return CompletionSignal(
            state=SIGNAL_UNKNOWN,
            reason="正文过短，章节结构与完结状态均无法判断，保留待确认",
            tail=text[-_TAIL_LENGTH:],
        )

    lines = text.splitlines()
    evidence: list[ChapterEvidence] = []
    numbers: list[int] = []
    for idx, raw in enumerate(lines, start=1):
        if not match_chapter_line(raw):
            continue
        line = raw.strip()
        evidence.append(ChapterEvidence(line_no=idx, kind=_chapter_kind(line), text=line))
        num = _chapter_number(line)
        if num is not None:
            numbers.append(num)

    tail = text[-_TAIL_LENGTH:]
    has_unfinished = any(m in tail for m in _UNFINISHED_MARKERS)
    has_finished = any(m in tail for m in _FINISHED_MARKERS)
    chapter_count = len(evidence)

    # 编号按**原文出现顺序**保留（``numbers``），不得先排序再判乱序 / 跳号。
    # - 重复编号：集合去重后数量减少；
    # - 乱序：原文相邻编号出现回退（后一章编号 < 前一章）；
    # - 跳号（缺号）：仅在排序后的编号集合上比较相邻差，识别缺失的中间号。
    duplicate = len(numbers) != len(set(numbers))
    out_of_order = False
    for prev, curr in zip(numbers, numbers[1:]):
        if curr < prev:
            out_of_order = True
            break
    ordered = sorted(numbers)
    jumped = False
    if len(ordered) >= 2:
        jumped = any(b - a > 1 for a, b in zip(ordered, ordered[1:]))

    # 1) 结尾未完标记优先：明确连载中，不被章节结构覆盖。
    if has_unfinished:
        return CompletionSignal(
            state=SIGNAL_UNFINISHED,
            reason="结尾命中未完标记（待续 / 未完），线索为未完结",
            chapter_count=chapter_count,
            chapter_numbers=tuple(numbers),
            evidence=tuple(evidence),
            tail=tail,
        )

    # 2) 编号重复 / 乱序 / 跳号：结构存疑，归 partial 候选，交人工核对。
    structure_issue = duplicate or out_of_order or jumped
    issue_bits = []
    if duplicate:
        issue_bits.append("编号重复")
    if out_of_order:
        issue_bits.append("章节乱序")
    if jumped:
        issue_bits.append("编号跳号")
    if chapter_count >= 2 and structure_issue:
        return CompletionSignal(
            state=SIGNAL_PARTIAL,
            reason="章节编号存在" + "、".join(issue_bits) + "，结构存疑，待人工核对",
            chapter_count=chapter_count,
            chapter_numbers=tuple(numbers),
            evidence=tuple(evidence),
            tail=tail,
        )

    # 3) 结尾完结标记：有章节结构视为有头有尾；无章节结构仅关键词线索。
    if has_finished:
        if chapter_count >= 1:
            return CompletionSignal(
                state=SIGNAL_FINISHED,
                reason="结尾命中完结标记且识别到章节结构，线索为已完结（仍须人工确认）",
                chapter_count=chapter_count,
                chapter_numbers=tuple(numbers),
                evidence=tuple(evidence),
                tail=tail,
            )
        return CompletionSignal(
            state=SIGNAL_FINISHED,
            reason="结尾命中完结标记，但未识别到章节结构，仅关键词线索（仍须人工确认）",
            chapter_count=0,
            evidence=tuple(evidence),
            tail=tail,
        )

    # 4) 结尾无完结标记：末句无句末标点且段落过短，判截断候选；否则信息不足。
    last_para = next((ln for ln in reversed(lines) if ln.strip()), "")
    _END_PUNCT = "。！？…」』）"
    if last_para and last_para[-1] not in _END_PUNCT and len(last_para.strip()) < 20:
        return CompletionSignal(
            state=SIGNAL_TRUNCATED,
            reason="结尾无完结标记且末句未收束，疑似残篇 / 截断，待人工核对",
            chapter_count=chapter_count,
            chapter_numbers=tuple(numbers),
            evidence=tuple(evidence),
            tail=tail,
        )

    return CompletionSignal(
        state=SIGNAL_UNKNOWN,
        reason="结尾无完结 / 未完标记，章节信息不足，保留未知待确认",
        chapter_count=chapter_count,
        chapter_numbers=tuple(numbers),
        evidence=tuple(evidence),
        tail=tail,
    )

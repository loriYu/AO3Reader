"""重复资料候选识别（IN-next-A 接入候选 / 免查重对建模）。

判定顺序（保守，不自动合并 / 不自动覆盖 / 不删除重复文件）：

1. 内容指纹：SHA256 原始字节命中既有 ``book_files`` → ``duplicate``（幂等跳过）；
2. 免查重对：当前主体与既有书已被人工登记为不同书（active 排除对）→ 尊重排除关系，
   不再列为候选，返回 ``new``；
3. 题名 + 作者归一命中既有 ``books`` 但内容哈希不同 → ``candidate``（落待确认标记，
   交人工在候选对照中确认是否同书 / 版本）；
4. 否则 ``new``。

说明：
- 查重只认既有台账记录；不依据题材、作者名风格硬猜；
- 百万级规模下的题名索引 / FTS 检索归后续专题，本轮在隔离库内做精确相等 + 归一比对；
- 候选落库（``candidates``）与免查重对登记（``book_distinct_pairs``）由服务层在隔离库
  会话内完成，本模块只做只读判定与纯函数归一。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from ..orm import (
    DISTINCT_STATUS_ACTIVE,
    BookFileRow,
    BookRow,
    DistinctPairRow,
)
from ..validation import clean_author

STATE_DUPLICATE = "duplicate"
STATE_CANDIDATE = "candidate"
STATE_NEW = "new"

# 判定依据标记（落 candidates.match_basis）。
BASIS_HASH = "hash"
BASIS_TITLE_AUTHOR = "title_author"
BASIS_TITLE_ONLY = "title_only"

_BRACKETS = re.compile(r"[《》〈〉「」『』]")
_WS = re.compile(r"\s+")


def _norm_title(value: str) -> str:
    # 匹配用归一：去装饰括号、压掉全部空白、转小写；保留原始标题在 books.title。
    text = _BRACKETS.sub("", value or "")
    return _WS.sub("", text).lower()


def _norm_author(value: str) -> str:
    return _WS.sub("", clean_author(value)).lower()


def _is_distinct(session: Any, book_a: str | None, book_b: str | None) -> bool:
    """两本既有书是否存在生效中的「不同书」免查重对（无序、对称）。"""
    if not book_a or not book_b or book_a == book_b:
        return False
    low, high = sorted((book_a, book_b))
    pair = session.scalars(
        select(DistinctPairRow).where(
            DistinctPairRow.book_a == low,
            DistinctPairRow.book_b == high,
            DistinctPairRow.status == DISTINCT_STATUS_ACTIVE,
        )
    ).first()
    return pair is not None


@dataclass(frozen=True)
class DedupeResult:
    state: str
    existing_book_id: str = ""
    reason: str = ""
    basis: str = ""


def lookup(
    session: Any,
    sha256: str,
    title: str,
    author: str,
    self_book_id: str | None = None,
) -> DedupeResult:
    """在隔离库会话内查重，返回判定结果。

    ``self_book_id`` 为当前已入库主体（重复扫描 / 再处理场景）；新资料首次入库时
    为 ``None``，此时无既有免查重对可比对。
    """
    if sha256:
        file_row = session.scalars(
            select(BookFileRow).where(BookFileRow.sha256 == sha256)
        ).first()
        if file_row is not None:
            return DedupeResult(
                state=STATE_DUPLICATE,
                existing_book_id=file_row.book_id,
                reason="内容哈希已存在，幂等跳过",
                basis=BASIS_HASH,
            )

    norm_title = _norm_title(title)
    norm_author = _norm_author(author)
    if not norm_title:
        return DedupeResult(state=STATE_NEW, reason="标题为空，不做题名候选比对")

    # 隔离库内遍历既有台账，在 Python 内做归一比对；百万级题名索引 / FTS 检索归后续专题。
    # 比对以归一标题为准（括号 / 空白 / 标点 / 大小写差异均可对齐），原始标题保留在 books.title。
    rows = session.scalars(select(BookRow)).all()
    for row in rows:
        # 跳过当前主体自身（重复扫描 / 再处理场景），不与自己比对。
        if self_book_id and row.book_id == self_book_id:
            continue
        # 已登记为不同书的排除对：严格限定在当前主体与该既有书之间，尊重人工判定，
        # 不再列为候选；不扩大为全局免查重。
        if _is_distinct(session, self_book_id, row.book_id):
            continue
        if _norm_title(row.title) != norm_title:
            continue
        row_author = _norm_author(row.author)
        if norm_author:
            # 待入库有作者：必须作者归一相等才判同书候选；作者为空 / 不同作者不命中。
            if row_author == norm_author:
                return DedupeResult(
                    state=STATE_CANDIDATE,
                    existing_book_id=row.book_id,
                    reason="题名作者归一相同但内容哈希不同，候选待确认",
                    basis=BASIS_TITLE_AUTHOR,
                )
        else:
            # 待入库缺作者：保守按题名归一列候选（title_only），不凭作者猜测。
            return DedupeResult(
                state=STATE_CANDIDATE,
                existing_book_id=row.book_id,
                reason="题名归一相同且待入库缺作者，候选待确认",
                basis=BASIS_TITLE_ONLY,
            )

    return DedupeResult(state=STATE_NEW, reason="未命中既有记录")

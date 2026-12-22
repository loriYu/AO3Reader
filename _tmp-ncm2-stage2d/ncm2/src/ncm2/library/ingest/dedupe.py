"""重复资料候选识别。

判定顺序（保守，不自动合并 / 不自动覆盖）：
1. 内容指纹：SHA256 原始字节命中既有 ``book_files`` → ``duplicate``（幂等跳过）；
2. 题名 + 作者归一命中既有 ``books`` 但内容哈希不同 → ``candidate``（落待确认标记，
   交人工在候选对照中确认是否同书 / 版本）；
3. 否则 ``new``。

说明：
- 查重只认既有台账记录；不依据题材、作者名风格硬猜；
- 百万级规模下的题名索引 / FTS 检索归后续专题，本轮在隔离库内做精确相等 + 归一比对。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from ..orm import BookFileRow, BookRow
from ..validation import clean_author

STATE_DUPLICATE = "duplicate"
STATE_CANDIDATE = "candidate"
STATE_NEW = "new"

_BRACKETS = re.compile(r"[《》〈〉「」『』]")
_WS = re.compile(r"\s+")


def _norm_title(value: str) -> str:
    text = _BRACKETS.sub("", value or "")
    return _WS.sub("", text).lower()


def _norm_author(value: str) -> str:
    return _WS.sub("", clean_author(value)).lower()


@dataclass(frozen=True)
class DedupeResult:
    state: str
    existing_book_id: str = ""
    reason: str = ""


def lookup(session: Any, sha256: str, title: str, author: str) -> DedupeResult:
    """在隔离库会话内查重，返回判定结果。"""
    if sha256:
        file_row = session.scalars(
            select(BookFileRow).where(BookFileRow.sha256 == sha256)
        ).first()
        if file_row is not None:
            return DedupeResult(
                state=STATE_DUPLICATE,
                existing_book_id=file_row.book_id,
                reason="内容哈希已存在，幂等跳过",
            )

    norm_title = _norm_title(title)
    norm_author = _norm_author(author)
    if norm_title:
        candidates = session.scalars(
            select(BookRow).where(BookRow.title == title)
        ).all()
        for row in candidates:
            if _norm_author(row.author) == norm_author and norm_author != "":
                return DedupeResult(
                    state=STATE_CANDIDATE,
                    existing_book_id=row.book_id,
                    reason="题名作者相同但内容哈希不同，候选待确认",
                )
        if norm_author == "":
            for row in candidates:
                if _norm_title(row.title) == norm_title:
                    return DedupeResult(
                        state=STATE_CANDIDATE,
                        existing_book_id=row.book_id,
                        reason="题名相同且缺作者，候选待确认",
                    )

    return DedupeResult(state=STATE_NEW, reason="未命中既有记录")

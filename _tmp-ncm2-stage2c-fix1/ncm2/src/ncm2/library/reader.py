"""台账只读数据访问层（LibraryReader）。

数据层与 UI 分离：本模块不导入任何 Qt 组件；UI 只通过本模块返回的
``BookSummary / BookDetail / LibraryStatistics`` 取值，不直接拼 SQL。

口径：
- 只读：本类只提供查询 / 统计方法，不提供新增、修改、删除入口；
- 隔离：输入为隔离 ``Database``，不得传入正式库连接；
- 字段子集见 ``orm.py``；不映射旧版回收站、归档、云端位置等后续专题字段。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from ..db.database import Database
from .models import (
    COMPLETION_VALUES,
    BookDetail,
    BookSummary,
    LibraryStatistics,
)
from .orm import BookRow


# 允许的排序键；默认按标题拼音排序键。
SORT_TITLE = "title"
SORT_AUTHOR = "author"
SORT_UPDATED = "updated_at"
SORT_CREATED = "created_at"
SORT_RATING = "rating"
SORT_KEYS: tuple[str, ...] = (
    SORT_TITLE,
    SORT_AUTHOR,
    SORT_UPDATED,
    SORT_CREATED,
    SORT_RATING,
)


@dataclass(frozen=True)
class BookQuery:
    """列表查询条件（全部可选；缺省表示不限制）。"""

    keyword: str = ""
    completion: str | None = None
    rating: int | None = None
    source_platform: str | None = None
    body_cleaned: bool | None = None
    needs_confirm: bool | None = None
    confirmed: bool | None = None
    sort_key: str = SORT_TITLE
    sort_desc: bool = False
    limit: int | None = None
    offset: int = 0


def _like_any(column_values: Iterable[Any], term: str) -> Any:
    """在多列上做同一关键字的 OR 模糊匹配。"""
    pattern = f"%{term}%"
    return or_(*[col.like(pattern) for col in column_values])


class LibraryReader:
    """隔离库台账只读查询入口。"""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- 构造查询 ----

    def _apply_filters(self, stmt: Select[Any], q: BookQuery) -> Select[Any]:
        if q.keyword.strip():
            terms = [t for t in q.keyword.strip().split() if t]
            search_cols = (
                BookRow.title,
                BookRow.author,
                BookRow.series,
                BookRow.summary,
                BookRow.tags,
            )
            for term in terms:
                stmt = stmt.where(_like_any(search_cols, term))
        if q.completion in COMPLETION_VALUES:
            stmt = stmt.where(BookRow.completion == q.completion)
        if q.rating is not None:
            stmt = stmt.where(BookRow.rating == q.rating)
        if q.source_platform:
            stmt = stmt.where(BookRow.source_platform == q.source_platform)
        if q.body_cleaned is not None:
            stmt = stmt.where(BookRow.body_cleaned.is_(q.body_cleaned))
        if q.needs_confirm is not None:
            stmt = stmt.where(BookRow.needs_confirm.is_(q.needs_confirm))
        if q.confirmed is not None:
            stmt = stmt.where(BookRow.confirmed.is_(q.confirmed))
        return stmt

    def _apply_order(self, stmt: Select[Any], q: BookQuery) -> Select[Any]:
        column = {
            SORT_TITLE: BookRow.sort_title,
            SORT_AUTHOR: BookRow.sort_author,
            SORT_UPDATED: BookRow.updated_at,
            SORT_CREATED: BookRow.created_at,
            SORT_RATING: BookRow.rating,
        }.get(q.sort_key, BookRow.sort_title)
        ordered = column.desc() if q.sort_desc else column.asc()
        # 末位加 book_id 兜底，保证同键排序稳定（对齐旧版复合索引口径）。
        return stmt.order_by(ordered, BookRow.book_id.asc())

    # ---- 对外查询 ----

    def search(self, query: BookQuery | None = None) -> list[BookSummary]:
        q = query or BookQuery()
        stmt = self._apply_filters(select(BookRow), q)
        stmt = self._apply_order(stmt, q)
        if q.limit is not None:
            stmt = stmt.limit(q.limit).offset(q.offset)
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
        return [self._to_summary(r) for r in rows]

    def get_detail(self, book_id: str) -> BookDetail | None:
        if not book_id:
            return None
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                return None
            return BookDetail(
                summary=row.summary or "",
                sort_title=row.sort_title or "",
                sort_author=row.sort_author or "",
                base=self._to_summary(row),
            )

    def statistics(self) -> LibraryStatistics:
        with self._db.session() as s:
            total = s.scalar(select(func.count(BookRow.book_id))) or 0
            completion_rows = s.execute(
                select(BookRow.completion, func.count(BookRow.book_id))
                .group_by(BookRow.completion)
            ).all()
            rating_rows = s.execute(
                select(BookRow.rating, func.count(BookRow.book_id))
                .group_by(BookRow.rating)
            ).all()
            platform_rows = s.execute(
                select(BookRow.source_platform, func.count(BookRow.book_id))
                .where(BookRow.source_platform != "")
                .group_by(BookRow.source_platform)
            ).all()
        return LibraryStatistics(
            total=int(total),
            by_completion={str(k or "未知"): int(v) for k, v in completion_rows},
            by_rating={int(k): int(v) for k, v in rating_rows},
            by_platform={str(k): int(v) for k, v in platform_rows},
        )

    def platforms(self) -> list[str]:
        with self._db.session() as s:
            rows = s.execute(
                select(BookRow.source_platform)
                .where(BookRow.source_platform != "")
                .distinct()
                .order_by(BookRow.source_platform)
            ).all()
        return [str(r[0]) for r in rows]

    # ---- 映射 ----

    @staticmethod
    def _to_summary(r: BookRow) -> BookSummary:
        return BookSummary(
            book_id=r.book_id,
            title=r.title or "",
            author=r.author or "",
            series=r.series or "",
            completion=r.completion or "未知",
            rating=int(r.rating or 0),
            source_platform=r.source_platform or "",
            body_cleaned=bool(r.body_cleaned),
            confirmed=bool(r.confirmed),
            needs_confirm=bool(r.needs_confirm),
            title_flagged=bool(r.title_flagged),
            author_pending=bool(r.author_pending),
            tags=r.tags or "",
            created_at=r.created_at,
            updated_at=r.updated_at,
        )

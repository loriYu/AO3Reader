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
    ArchiveEntryView,
    BookDetail,
    BookSummary,
    LibraryStatistics,
    VersionView,
)
from .orm import ArchiveEntryRow, BookRow, BookVersionRow, VERSION_STATUS_CURRENT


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


class HistoryReader:
    """版本历史 / 归档副本只读查询（C-2）。

    口径：
    - 只读：只查询 ``book_versions`` / ``book_archive_entries``，不提供恢复、替换、
      删除、覆盖或重新归档入口；
    - 复用 C-1 已验收的版本留痕与归档条目记录，不重复判定内容、不新建内容实体；
    - 查询异常不吞掉：向上传播，由展示层捕获后明确显示“读取失败”，不伪造空成功；
    - 字段缺失以空串 / ``None`` 表示，展示层标“未知”，不猜测补造。
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- 版本历史 ----

    def list_versions(self, book_id: str) -> list[VersionView]:
        """列出某书全部版本（含历史 / 待确认），按观测时间、版本 id 升序。"""
        if not book_id:
            return []
        with self._db.session() as s:
            rows = list(
                s.scalars(
                    select(BookVersionRow)
                    .where(BookVersionRow.book_id == book_id)
                    .order_by(BookVersionRow.created_at, BookVersionRow.version_id)
                ).all()
            )
            return [self._version_view(r) for r in rows]

    def get_current_version(self, book_id: str) -> VersionView | None:
        """取当前有效版本；无 current 返回 ``None``。"""
        if not book_id:
            return None
        with self._db.session() as s:
            row = s.scalars(
                select(BookVersionRow)
                .where(
                    BookVersionRow.book_id == book_id,
                    BookVersionRow.status == VERSION_STATUS_CURRENT,
                )
            ).first()
            return self._version_view(row) if row is not None else None

    # ---- 归档副本 ----

    def list_archive_entries(self, book_id: str) -> list[ArchiveEntryView]:
        """列出某书归档副本记录（只读既有留痕，不触发重新核验 / 回写）。"""
        if not book_id:
            return []
        with self._db.session() as s:
            rows = list(
                s.scalars(
                    select(ArchiveEntryRow)
                    .where(ArchiveEntryRow.book_id == book_id)
                    .order_by(ArchiveEntryRow.created_at.asc(), ArchiveEntryRow.entry_id.asc())
                ).all()
            )
            return [self._archive_view(r) for r in rows]

    # ---- 映射 ----

    @staticmethod
    def _version_view(r: BookVersionRow) -> VersionView:
        return VersionView(
            version_id=r.version_id,
            book_id=r.book_id,
            source_path=r.source_path or "",
            sha256=r.sha256 or "",
            size=int(r.size or 0),
            status=r.status or "",
            relation=r.relation or "",
            basis=r.basis or "",
            parent_version_id=r.parent_version_id or "",
            original_name=r.original_name or "",
            task_id=r.task_id or None,
            created_at=r.created_at,
        )

    @staticmethod
    def _archive_view(r: ArchiveEntryRow) -> ArchiveEntryView:
        return ArchiveEntryView(
            entry_id=r.entry_id,
            book_id=r.book_id,
            version_id=r.version_id or "",
            version_no=int(r.version_no or 0),
            archive_path=r.archive_path or "",
            source_sha256=r.source_sha256 or "",
            archive_sha256=r.archive_sha256 or "",
            size=int(r.size or 0),
            kind=r.kind or "",
            status=r.status or "",
            parent_entry_id=r.parent_entry_id or "",
            task_id=r.task_id or None,
            note=r.note or "",
            created_at=r.created_at,
        )

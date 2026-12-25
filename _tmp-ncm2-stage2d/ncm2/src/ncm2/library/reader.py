"""台账只读数据访问层（LibraryReader）。

数据层与 UI 分离：本模块不导入任何 Qt 组件；UI 只通过本模块返回的
``BookSummary / BookDetail / LibraryStatistics`` 取值，不直接拼 SQL。

口径：
- 只读：本类只提供查询 / 统计方法，不提供新增、修改、删除入口；
- 隔离：输入为隔离 ``Database``，不得传入正式库连接；
- 字段子集见 ``orm.py``；不映射旧版回收站、归档、云端位置等后续专题字段；
- 分页 / 筛选 / 排序在 SQL 层完成（COUNT + LIMIT/OFFSET），不在 Python 里过滤
  当前已加载页；聚合元数据列只取标量统计，不读取正文内容。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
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
from .orm import (
    ArchiveEntryRow,
    BookFileRow,
    BookRow,
    BookVersionRow,
    RemoteIdentityLinkRow,
    VERSION_STATUS_CURRENT,
)
from .tags import parse_tags


# 允许的排序键；默认按标题拼音排序键。
SORT_TITLE = "title"
SORT_AUTHOR = "author"
SORT_UPDATED = "updated_at"
SORT_CREATED = "created_at"
SORT_RATING = "rating"
SORT_COMPLETION = "completion"
SORT_CHARS = "chars"
SORT_SIZE = "size"
SORT_SEQ = "seq"
SORT_CHAPTERS = "chapters"
SORT_KEYS: tuple[str, ...] = (
    SORT_TITLE,
    SORT_AUTHOR,
    SORT_COMPLETION,
    SORT_CHARS,
    SORT_SIZE,
    SORT_SEQ,
    SORT_CHAPTERS,
    SORT_UPDATED,
    SORT_CREATED,
    SORT_RATING,
)

# 资料列表默认每页条数（D8-2：禁止一次性加载全部资料正文）。
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 200

# 同步状态展示取值（仅做既有远端关联留痕的如实映射；无关联记未知）。
SYNC_UNKNOWN = "未知"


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
    # D8-2 逐列筛选。
    tag: str | None = None
    file_format: str | None = None
    sync_status: str | None = None
    chars_min: int | None = None
    chars_max: int | None = None
    size_min: int | None = None
    size_max: int | None = None
    chapters_min: int | None = None
    chapters_max: int | None = None
    seq_min: int | None = None
    seq_max: int | None = None
    sort_key: str = SORT_TITLE
    sort_desc: bool = False
    limit: int | None = None
    offset: int = 0


def _like_any(column_values: Iterable[Any], term: str) -> Any:
    """在多列上做同一关键字的 OR 模糊匹配。"""
    pattern = f"%{term}%"
    return or_(*[col.like(pattern) for col in column_values])


def _ext_of(path: str, original_name: str) -> str:
    """从文件路径 / 原名提取小写扩展名；无扩展名返回空串（不伪造格式）。"""
    name = original_name or path or ""
    suffix = Path(name).suffix.lower().lstrip(".")
    return suffix


class LibraryReader:
    """隔离库台账只读查询入口。"""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- 聚合标量子查询（按 book_id 关联，只取标量统计，不取正文）----

    @staticmethod
    def _current_value(col: Any, fallback_file_col: Any | None = None) -> Any:
        """当前版本优先的标量取值子查询，与展示层 ``_aggregate`` 同口径。

        取值顺序（每一层都按明确稳定次序取首条，不依赖数据库未声明顺序）：
        1. ``status=current`` 版本行：``created_at`` 降序、``version_id`` 降序首条；
        2. 无 current 版本时，回退最新观测版本（同一次序首条）；
        3. 仍无版本行时，回退文件留痕：``created_at`` 降序、``file_id`` 降序首条；
        4. 都没有则 0。
        """
        current = (
            select(col)
            .where(
                BookVersionRow.book_id == BookRow.book_id,
                BookVersionRow.status == VERSION_STATUS_CURRENT,
            )
            .order_by(
                BookVersionRow.created_at.desc(),
                BookVersionRow.version_id.desc(),
            )
            .limit(1)
            .scalar_subquery()
        )
        latest = (
            select(col)
            .where(BookVersionRow.book_id == BookRow.book_id)
            .order_by(
                BookVersionRow.created_at.desc(),
                BookVersionRow.version_id.desc(),
            )
            .limit(1)
            .scalar_subquery()
        )
        expr: Any = func.coalesce(current, latest, 0)
        if fallback_file_col is not None:
            file_sub = (
                select(fallback_file_col)
                .where(BookFileRow.book_id == BookRow.book_id)
                .order_by(
                    BookFileRow.created_at.desc(),
                    BookFileRow.file_id.desc(),
                )
                .limit(1)
                .scalar_subquery()
            )
            expr = func.coalesce(current, latest, file_sub, 0)
        return expr

    @staticmethod
    def _version_count() -> Any:
        return (
            select(func.count(BookVersionRow.version_id))
            .where(BookVersionRow.book_id == BookRow.book_id)
            .scalar_subquery()
        )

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
        if q.tag:
            stmt = stmt.where(BookRow.tags.like(f"%{q.tag}%"))

        # 聚合列区间筛选：在 SQL 层按当前版本优先口径取值比较（与展示值一致），不 Python 过滤当前页。
        if q.chars_min is not None:
            stmt = stmt.where(self._current_value(BookVersionRow.chars, BookFileRow.chars) >= q.chars_min)
        if q.chars_max is not None:
            stmt = stmt.where(self._current_value(BookVersionRow.chars, BookFileRow.chars) <= q.chars_max)
        if q.chapters_min is not None:
            stmt = stmt.where(self._current_value(BookVersionRow.chapter_count, BookFileRow.chapter_count) >= q.chapters_min)
        if q.chapters_max is not None:
            stmt = stmt.where(self._current_value(BookVersionRow.chapter_count, BookFileRow.chapter_count) <= q.chapters_max)
        if q.size_min is not None:
            stmt = stmt.where(self._current_value(BookVersionRow.size, BookFileRow.size) >= q.size_min)
        if q.size_max is not None:
            stmt = stmt.where(self._current_value(BookVersionRow.size, BookFileRow.size) <= q.size_max)
        if q.seq_min is not None:
            stmt = stmt.where(self._version_count() >= q.seq_min)
        if q.seq_max is not None:
            stmt = stmt.where(self._version_count() <= q.seq_max)

        # 格式筛选：既有版本 / 文件留痕的来源路径扩展名命中（真实路径后缀，不伪造）。
        if q.file_format:
            ext = q.file_format.strip().lower().lstrip(".")
            if ext:
                like = f"%.{ext}"
                has_version = select(BookVersionRow.version_id).where(
                    BookVersionRow.book_id == BookRow.book_id,
                    or_(
                        BookVersionRow.source_path.like(like),
                        BookVersionRow.original_name.like(like),
                    ),
                ).exists()
                has_file = select(BookFileRow.file_id).where(
                    BookFileRow.book_id == BookRow.book_id,
                    or_(
                        BookFileRow.source_path.like(like),
                        BookFileRow.original_name.like(like),
                    ),
                ).exists()
                stmt = stmt.where(or_(has_version, has_file))

        # 同步状态：仅映射既有远端关联留痕；无关联记未知。EXISTS 子查询判定，
        # 不把未 join 的链接表列直接挂到 books 条件上。
        if q.sync_status:
            link_exists = select(RemoteIdentityLinkRow.link_state).where(
                RemoteIdentityLinkRow.book_id == BookRow.book_id,
            )
            if q.sync_status == SYNC_UNKNOWN:
                stmt = stmt.where(~link_exists.exists())
            elif q.sync_status == "已关联":
                stmt = stmt.where(link_exists.exists())
            else:
                matched = select(RemoteIdentityLinkRow.link_state).where(
                    RemoteIdentityLinkRow.book_id == BookRow.book_id,
                    RemoteIdentityLinkRow.link_state == q.sync_status,
                ).exists()
                stmt = stmt.where(matched)
        return stmt

    def _order_expressions(self, q: BookQuery) -> list[Any]:
        """返回排序表达式列表；聚合列走版本留痕标量子查询。"""
        by_key = {
            SORT_TITLE: BookRow.sort_title,
            SORT_AUTHOR: BookRow.sort_author,
            SORT_COMPLETION: BookRow.completion,
            SORT_UPDATED: BookRow.updated_at,
            SORT_CREATED: BookRow.created_at,
            SORT_RATING: BookRow.rating,
            SORT_CHARS: self._current_value(BookVersionRow.chars, BookFileRow.chars),
            SORT_SIZE: self._current_value(BookVersionRow.size, BookFileRow.size),
            SORT_SEQ: self._version_count(),
            SORT_CHAPTERS: self._current_value(BookVersionRow.chapter_count, BookFileRow.chapter_count),
        }
        primary = by_key.get(q.sort_key, BookRow.sort_title)
        ordered = primary.desc() if q.sort_desc else primary.asc()
        # 末位加 book_id 兜底，保证同键排序稳定（对齐旧版复合索引口径）。
        return [ordered, BookRow.book_id.asc()]

    def _apply_order(self, stmt: Select[Any], q: BookQuery) -> Select[Any]:
        return stmt.order_by(*self._order_expressions(q))

    # ---- 对外查询 ----

    def count(self, query: BookQuery | None = None) -> int:
        """返回当前筛选条件下的资料总数（SQL COUNT，不分页）。"""
        q = query or BookQuery()
        stmt = self._apply_filters(select(func.count(BookRow.book_id)), q)
        with self._db.session() as s:
            return int(s.scalar(stmt) or 0)

    def list_page(self, query: BookQuery | None = None) -> tuple[int, list[BookSummary]]:
        """分页查询：返回 (筛选总数, 当页行)。COUNT + LIMIT/OFFSET 在 SQL 层完成。"""
        q = query or BookQuery()
        total = self.count(q)
        if total == 0:
            return 0, []
        limit = q.limit if q.limit is not None else DEFAULT_PAGE_SIZE
        limit = max(1, min(MAX_PAGE_SIZE, int(limit)))
        offset = max(0, int(q.offset))
        if offset >= total:
            return total, []
        stmt = self._apply_filters(select(BookRow), q)
        stmt = self._apply_order(stmt, q).limit(limit).offset(offset)
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
            agg = self._aggregate(s, [r.book_id for r in rows])
            return total, [self._to_summary(r, agg.get(r.book_id)) for r in rows]

    # ---- 批量聚合（只取标量统计与路径扩展名，不读正文内容）----

    @staticmethod
    def _aggregate(s: Session, book_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not book_ids:
            return {}
        versions = list(s.scalars(
            select(BookVersionRow)
            .where(BookVersionRow.book_id.in_(book_ids))
            .order_by(
                BookVersionRow.created_at.desc(),
                BookVersionRow.version_id.desc(),
            )
        ).all())
        files = list(s.scalars(
            select(BookFileRow)
            .where(BookFileRow.book_id.in_(book_ids))
            .order_by(
                BookFileRow.created_at.desc(),
                BookFileRow.file_id.desc(),
            )
        ).all())
        links = list(s.scalars(
            select(RemoteIdentityLinkRow).where(RemoteIdentityLinkRow.book_id.in_(book_ids))
        ).all())

        agg: dict[str, dict[str, Any]] = {bid: {} for bid in book_ids}
        by_version: dict[str, list[BookVersionRow]] = {}
        for v in versions:
            by_version.setdefault(v.book_id, []).append(v)
        for bid, vlist in by_version.items():
            # 与 SQL _current_value 同一稳定次序：created_at、主键降序首条。
            ordered = sorted(
                vlist,
                key=lambda v: (v.created_at or datetime.min, v.version_id or ""),
                reverse=True,
            )
            current = next((v for v in ordered if v.status == VERSION_STATUS_CURRENT), None)
            latest = ordered[0]
            base = current or latest
            agg[bid] = {
                "chars": int(base.chars or 0),
                "chapters": int(base.chapter_count or 0),
                "size": int(base.size or 0),
                "seq": len(vlist),
                "format": _ext_of(base.source_path or "", base.original_name or ""),
            }
        by_file: dict[str, list[BookFileRow]] = {}
        for f in files:
            by_file.setdefault(f.book_id, []).append(f)
        for bid, flist in by_file.items():
            # 同 SQL file_sub：created_at、file_id 降序首条；文件留痕仅在无版本行时回退补值。
            f = flist[0]
            entry = agg.setdefault(bid, {})
            entry.setdefault("chars", int(f.chars or 0))
            entry.setdefault("chapters", int(f.chapter_count or 0))
            entry.setdefault("size", int(f.size or 0))
            entry.setdefault("seq", entry.get("seq", 0))
            if not entry.get("format"):
                entry["format"] = _ext_of(f.source_path or "", f.original_name or "")
        for link in links:
            states = agg.setdefault(link.book_id, {}).setdefault("_link_states", [])
            states.append(link.link_state or "")
        for bid in book_ids:
            states = agg[bid].get("_link_states") or []
            if not states:
                agg[bid]["sync_status"] = SYNC_UNKNOWN
            elif "matched" in states:
                agg[bid]["sync_status"] = "已关联"
            else:
                agg[bid]["sync_status"] = states[0]
        return agg

    def search(self, query: BookQuery | None = None) -> list[BookSummary]:
        """兼容既有接口：返回当前页行（默认一页）。"""
        _, rows = self.list_page(query)
        return rows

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
            by_rating={int(k or 0): int(v) for k, v in rating_rows},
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
    def _to_summary(r: BookRow, agg: dict[str, Any] | None = None) -> BookSummary:
        agg = agg or {}
        tag_items = parse_tags(r.tags)
        tag_text = "、".join(item["t"] for item in tag_items)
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
            tag_text=tag_text,
            chars=int(agg.get("chars", 0) or 0),
            size=int(agg.get("size", 0) or 0),
            seq=int(agg.get("seq", 0) or 0),
            chapters=int(agg.get("chapters", 0) or 0),
            sync_status=str(agg.get("sync_status", SYNC_UNKNOWN) or SYNC_UNKNOWN),
            file_format=str(agg.get("format", "") or ""),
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

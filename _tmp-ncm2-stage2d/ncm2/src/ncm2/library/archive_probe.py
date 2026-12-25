"""归档副本只读核验（C-2 R1）。

职责：对库里已有的归档条目，回读其历史记录状态，并对**当前文件**做只读检查——
路径边界、存在性、实际大小、流式 SHA-256、以及 book / version 关联一致性，
把“数据库历史记录状态”与“本次观察状态”分开表达。

只读边界（严格保持）：
- 不调用 ``ArchiveService.verify_book`` / ``reconcile_pending`` 这类会回写状态的方法；
- 不回写 ``ArchiveEntryRow.status / note``，不改动 ``archive_sha256 / size /
  archive_path`` 等历史记录；
- 不重新归档，不修复、删除、移动或覆盖归档文件；
- 路径先经 ``PathGuard`` 限定在隔离归档根内；哈希按块流式读取，不全量载入内存；
- 关联缺失 / 版本不存在 / 归属冲突明确标注为关联异常，不误判为通过。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..core.hash_service import HashError, HashService
from ..core.path_guard import PathGuard, PathGuardError
from ..db.database import Database
from .models import (
    OBS_HASH_MISMATCH,
    OBS_INACCESSIBLE,
    OBS_LINK_CONFLICT,
    OBS_LINK_MISSING,
    OBS_MISSING,
    OBS_OK,
    OBS_PATH_INVALID,
    OBS_SIZE_MISMATCH,
    OBS_VERSION_MISSING,
    ArchiveEntryView,
    ArchiveProbeResult,
)
from .orm import (
    ARCHIVE_STATUS_VERIFIED,
    ArchiveEntryRow,
    BookRow,
    BookVersionRow,
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def _valid_sha256(value: str | None) -> bool:
    """合法 SHA256：非空且为 64 位小写十六进制。"""
    return bool(value) and bool(_SHA256_RE.fullmatch(value))


class ArchiveProbe:
    """归档副本只读核验器：只读取回记录 + 检查当前文件，不写库、不动文件。"""

    def __init__(self, db: Database, paths: Any) -> None:
        self._db = db
        # 归档副本只允许落在隔离归档根内；Library / Temp 不作为副本位置。
        self._guard = PathGuard([paths.archive])
        self._hash = HashService()

    # ---- 对外只读核验 ----

    def probe_entries(self, book_id: str) -> list[ArchiveProbeResult]:
        """核验某书全部归档条目；返回逐条只读核验结果（不回写库）。"""
        return self.probe_entries_with_progress(book_id)

    def probe_entries_with_progress(
        self, book_id: str, progress_cb=None,
    ) -> list[ArchiveProbeResult]:
        """核验某书全部归档条目；逐条只读核验后回调进度 ``progress_cb(done, total)``。

        进度回调为只读观察用途，不回写库、不改动历史记录状态；
        ``progress_cb`` 为 ``None`` 时行为与 :meth:`probe_entries` 一致。
        """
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
        total = len(rows)
        results: list[ArchiveProbeResult] = []
        for index, row in enumerate(rows, start=1):
            results.append(self._probe(row))
            if progress_cb is not None:
                progress_cb(index, total)
        return results

    def probe_entry(self, entry_id: str) -> ArchiveProbeResult | None:
        """核验单条归档条目（只核验该条，不连带同书其他条目）。

        记录不存在返回 ``None``；只读观察，不回写库、不改动历史记录状态。
        """
        if not entry_id:
            return None
        with self._db.session() as s:
            row = s.get(ArchiveEntryRow, entry_id)
        if row is None:
            return None
        return self._probe(row)

    # ---- 内部逐条核验 ----

    def _probe(self, r: ArchiveEntryRow) -> ArchiveProbeResult:
        entry = self._to_view(r)

        # 1) 关联核对（先不读文件）：资料存在性、版本关联、归属一致性。
        link = self._check_link(r)
        if link is not None:
            return self._result(entry, link, self._link_detail(link), None, None)

        # 2) 路径守卫：越界 / 非法 / 不可解析直接判路径异常。
        try:
            p = self._guard.resolve(r.archive_path)
        except PathGuardError as exc:
            return self._result(entry, OBS_PATH_INVALID, f"路径复核拒绝: {exc}", None, None)
        if not p.exists():
            return self._result(entry, OBS_MISSING, "归档副本缺失", None, None)
        if p.is_dir():
            return self._result(entry, OBS_PATH_INVALID, "归档路径是目录，不是文件", None, None)

        # 3) 实际大小。
        try:
            actual_size = p.stat().st_size
        except OSError as exc:
            return self._result(entry, OBS_INACCESSIBLE, f"读取文件状态失败: {exc}", None, None)

        # 4) 流式哈希（分块读取，不全量载入内存）。
        try:
            actual_sha = self._hash.hash_file(p)
        except (HashError, OSError, RuntimeError) as exc:
            return self._result(
                entry, OBS_INACCESSIBLE, f"副本哈希读取失败: {exc}", actual_size, None,
            )

        # 记录哈希齐备且合法，否则判不一致，不得跳过比较。
        if not _valid_sha256(r.archive_sha256):
            return self._result(
                entry, OBS_HASH_MISMATCH, "记录副本哈希缺失或格式非法", actual_size, actual_sha,
            )
        if not _valid_sha256(r.source_sha256):
            return self._result(
                entry, OBS_HASH_MISMATCH, "记录源哈希缺失或格式非法", actual_size, actual_sha,
            )

        if int(r.size or 0) != actual_size:
            return self._result(
                entry, OBS_SIZE_MISMATCH, "副本大小与记录不一致", actual_size, actual_sha,
            )
        if actual_sha != r.archive_sha256:
            return self._result(
                entry, OBS_HASH_MISMATCH, "副本哈希与记录不一致", actual_size, actual_sha,
            )
        if r.archive_sha256 != r.source_sha256:
            return self._result(
                entry, OBS_HASH_MISMATCH, "记录副本哈希与源哈希不一致", actual_size, actual_sha,
            )
        return self._result(entry, OBS_OK, "当前检查通过", actual_size, actual_sha)

    def _check_link(self, r: ArchiveEntryRow) -> str | None:
        """核对 book / version 关联；返回异常观察态，关联有效返回 ``None``。"""
        if not r.version_id:
            return OBS_LINK_MISSING
        with self._db.session() as s:
            version = s.get(BookVersionRow, r.version_id)
        if version is None:
            return OBS_VERSION_MISSING
        if version.book_id != r.book_id:
            return OBS_LINK_CONFLICT
        with self._db.session() as s:
            book = s.get(BookRow, r.book_id)
        if book is None:
            return OBS_LINK_MISSING
        return None

    @staticmethod
    def _link_detail(link: str) -> str:
        return {
            OBS_LINK_MISSING: "归档与资料关联缺失",
            OBS_VERSION_MISSING: "归档关联的版本不存在",
            OBS_LINK_CONFLICT: "归档归属与资料 / 版本冲突",
        }.get(link, "关联异常")

    @staticmethod
    def _result(
        entry: ArchiveEntryView,
        observed: str,
        detail: str,
        actual_size: int | None,
        actual_sha: str | None,
    ) -> ArchiveProbeResult:
        # 记录称已核验、但本次观察未通过：标记冲突，两类状态分别保留。
        conflict = entry.status == ARCHIVE_STATUS_VERIFIED and observed != OBS_OK
        return ArchiveProbeResult(
            entry=entry,
            observed=observed,
            recorded_status=entry.status,
            conflict=conflict,
            detail=detail,
            actual_size=actual_size,
            actual_sha256=actual_sha,
        )

    @staticmethod
    def _to_view(r: ArchiveEntryRow) -> ArchiveEntryView:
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

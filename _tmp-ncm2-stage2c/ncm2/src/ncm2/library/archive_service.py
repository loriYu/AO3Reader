"""本地归档与版本留痕编排服务（批次 C1–C3）。

职责：
- 归档前置核验：台账身份、路径边界、源文件存在性与内容哈希；
- 版本判定：按内容 SHA256 区分首个版本 / 变化新版本 / 内容未变化重复记录；
- 副本落盘：源字节经 M5b 只读取出，副本经 M5b 可逆写入；归档目标已存在时不静默覆盖；
- 回读校验：副本哈希与源哈希比对，不一致标 ``mismatch``，不记成功；
- 版本留痕：``book_files`` 指纹 + ``book_archive_entries`` 条目在隔离库事务内落库；
- 一致性核验：历史副本重算哈希，识别缺失 / 变化 / 一致。

边界：
- 只做本地隔离归档；不接云端、不删除 / 移动源资料、不实现回收站；
- 文件读取用于复制、副本写入等副作用全部经 M5b 统一入口；哈希 / 大小为只读计算；
- 一致性判定只认原始字节 SHA256，不凭文件名、扩展名或 mtime；
- 身份或内容无法确认时拒绝 / 待核验，核验失败不得标记为成功。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy import select

from ..core.hash_service import HashService
from ..core.path_guard import PathGuard, PathGuardError
from ..db.database import Database
from ..security.entry_point import ProtectedOperationEntry
from ..security.permit import OperationKind
from ..security.result import ExecutionResult
from .models import (
    ARCHIVE_PREVIEW_INVALID,
    ARCHIVE_PREVIEW_MISSING,
    ARCHIVE_PREVIEW_NOT_FOUND,
    ARCHIVE_PREVIEW_OK,
    ArchiveChange,
    ArchiveEntryView,
)
from .orm import (
    ARCHIVE_KIND_CHANGED,
    ARCHIVE_KIND_DUPLICATE,
    ARCHIVE_KIND_INITIAL,
    ARCHIVE_STATUS_MISMATCH,
    ARCHIVE_STATUS_MISSING,
    ARCHIVE_STATUS_VERIFIED,
    ArchiveEntryRow,
    BookFileRow,
    BookRow,
)


class ArchiveService:
    """本地归档编排：预览 / 归档 / 版本历史 / 一致性核验。"""

    def __init__(
        self,
        db: Database,
        entry: ProtectedOperationEntry | None,
        paths: Any,
    ) -> None:
        self._db = db
        self._entry = entry
        self._paths = paths
        self._guard = PathGuard([paths.library, paths.archive, paths.temp])
        self._hash = HashService()

    # ---- 前置核验（只读）----

    def _inspect(
        self, book_id: str, source_path: str
    ) -> tuple[BookRow | None, Path | None, str, int, str, str]:
        """核验台账、路径、源文件；返回 ``(row, resolved, sha, size, reason, status)``。"""
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
        if row is None:
            return None, None, "", 0, "台账中无此资料", ARCHIVE_PREVIEW_NOT_FOUND

        try:
            resolved = self._guard.resolve(source_path)
        except PathGuardError as exc:
            return row, None, "", 0, f"路径复核拒绝: {exc}", ARCHIVE_PREVIEW_INVALID

        # 源资料必须落在隔离 Library 根内；归档 / 临时根不作为源位置。
        try:
            lib = self._guard.resolve(self._paths.library)
        except PathGuardError:
            lib = Path(self._paths.library).resolve()
        if resolved != lib and lib not in resolved.parents:
            return row, None, "", 0, "源路径不在隔离 Library 目录内", ARCHIVE_PREVIEW_INVALID

        if not resolved.exists():
            return row, resolved, "", 0, "源文件缺失", ARCHIVE_PREVIEW_MISSING
        if resolved.is_dir():
            return row, resolved, "", 0, "源路径是目录，不是文件", ARCHIVE_PREVIEW_INVALID

        try:
            sha = self._hash.hash_file(resolved)
            size = resolved.stat().st_size
        except OSError as exc:
            return row, resolved, "", 0, f"读取源文件失败: {exc}", ARCHIVE_PREVIEW_MISSING

        return row, resolved, sha, size, "", ARCHIVE_PREVIEW_OK

    def _latest_verified(self, book_id: str) -> ArchiveEntryRow | None:
        stmt = (
            select(ArchiveEntryRow)
            .where(ArchiveEntryRow.book_id == book_id)
            .where(ArchiveEntryRow.status == ARCHIVE_STATUS_VERIFIED)
            .order_by(
                ArchiveEntryRow.created_at.desc(),
                ArchiveEntryRow.entry_id.desc(),
            )
            .limit(1)
        )
        with self._db.session() as s:
            return s.scalars(stmt).first()

    # ---- 预览（不落库、不写副本）----

    def preview_archive(self, book_id: str, source_path: str) -> ArchiveChange:
        """归档预览：核验 + 版本判定；不产生副本、不留痕。"""
        row, resolved, sha, size, reason, status = self._inspect(book_id, source_path)
        if status != ARCHIVE_PREVIEW_OK:
            return ArchiveChange(
                book_id=book_id, source_path=str(resolved or source_path),
                status=status, sha256=sha, size=size, reason=reason,
            )

        baseline = self._latest_verified(book_id)
        if baseline is None:
            kind, version_no, base_sha, arch_path = ARCHIVE_KIND_INITIAL, 1, "", ""
        elif baseline.source_sha256 == sha:
            kind, version_no, base_sha, arch_path = (
                ARCHIVE_KIND_DUPLICATE, baseline.version_no, baseline.source_sha256,
                baseline.archive_path,
            )
        else:
            kind, version_no, base_sha, arch_path = (
                ARCHIVE_KIND_CHANGED, baseline.version_no + 1,
                baseline.source_sha256, "",
            )

        return ArchiveChange(
            book_id=book_id, source_path=str(resolved), status=ARCHIVE_PREVIEW_OK,
            sha256=sha, size=size, kind=kind, version_no=version_no,
            baseline_sha256=base_sha, archive_path=arch_path,
        )

    # ---- 归档执行（经 M5b）----

    def archive(
        self,
        book_id: str,
        source_path: str,
        *,
        task_id: str | None = None,
        expected_sha256: str | None = None,
    ) -> ExecutionResult:
        """归档单条资料；副本写入与回读校验经 M5b，留痕落隔离库。"""
        if self._entry is None:
            return ExecutionResult.denied(
                OperationKind.WRITE.value, book_id, "安全执行入口未装配"
            )

        row, resolved, sha, size, reason, status = self._inspect(book_id, source_path)
        if status != ARCHIVE_PREVIEW_OK:
            return ExecutionResult.denied(
                OperationKind.WRITE.value, book_id, reason
            )
        if expected_sha256 is not None and expected_sha256 != sha:
            return ExecutionResult.denied(
                OperationKind.WRITE.value, book_id,
                "归档前源文件内容已变化，请重新预览",
            )

        baseline = self._latest_verified(book_id)
        if baseline is None:
            kind, version_no, parent_id = ARCHIVE_KIND_INITIAL, 1, ""
        elif baseline.source_sha256 == sha:
            kind, version_no, parent_id = (
                ARCHIVE_KIND_DUPLICATE, baseline.version_no, baseline.entry_id
            )
        else:
            kind, version_no, parent_id = (
                ARCHIVE_KIND_CHANGED, baseline.version_no + 1, baseline.entry_id
            )

        # 内容未变化：复用既有已核验副本，不新建、不覆盖。
        if kind == ARCHIVE_KIND_DUPLICATE:
            self._record_entry(
                book_id=book_id, file_id="", version_no=version_no,
                archive_path=baseline.archive_path, source_sha256=sha,
                archive_sha256=baseline.archive_sha256, size=size,
                kind=kind, status=ARCHIVE_STATUS_VERIFIED, parent_entry_id=parent_id,
                task_id=task_id, note="内容未变化，复用既有归档副本",
            )
            return ExecutionResult.success(
                OperationKind.WRITE.value, book_id,
                payload={"book_id": book_id, "changed": False, "kind": kind,
                         "version_no": version_no, "archive_path": baseline.archive_path},
            )

        archive_path = self._target_path(book_id, version_no, sha)
        if archive_path.exists():
            # 归档目标已存在：未经确认不覆盖既有归档内容。
            return ExecutionResult.denied(
                OperationKind.WRITE.value, book_id,
                f"归档目标已存在，未经确认不覆盖: {archive_path}",
            )

        # 1) 经入口只读取出源字节（对象哈希预检查防执行前被替换）。
        read_permit = self._entry.issue_permit(
            operation=OperationKind.READ_ONLY_QUERY, subject=book_id,
            target=str(resolved), scope="archive", object_hash=sha, task_id=task_id,
        )
        read_result = self._entry.execute(
            read_permit, OperationKind.READ_ONLY_QUERY, str(resolved),
            subject=book_id, object_hash=sha,
        )
        if not read_result.ok:
            return read_result
        data = read_result.payload
        if not isinstance(data, bytes):
            return ExecutionResult.failed(
                OperationKind.WRITE.value, book_id, "源字节读取结果类型异常",
            )

        # 2) 经入口可逆写入归档副本（同目录临时文件原子替换，避免半截文件）。
        write_permit = self._entry.issue_permit(
            operation=OperationKind.WRITE, subject=book_id,
            target=str(archive_path), scope="archive", task_id=task_id,
        )
        write_result = self._entry.execute(
            write_permit, OperationKind.WRITE, str(archive_path),
            payload={"data": data}, subject=book_id,
        )
        if not write_result.ok:
            return write_result

        # 3) 回读校验：副本哈希必须与源哈希一致。
        try:
            copied_sha = self._hash.hash_file(archive_path)
            copied_size = archive_path.stat().st_size
        except OSError as exc:
            self._record_entry(
                book_id=book_id, file_id="", version_no=version_no,
                archive_path=str(archive_path), source_sha256=sha,
                archive_sha256="", size=0, kind=kind,
                status=ARCHIVE_STATUS_MISMATCH, parent_entry_id=parent_id,
                task_id=task_id, note=f"副本回读失败: {exc}",
            )
            return ExecutionResult.failed(
                OperationKind.WRITE.value, book_id, f"副本回读失败: {exc}",
            )

        if copied_sha != sha:
            self._record_entry(
                book_id=book_id, file_id="", version_no=version_no,
                archive_path=str(archive_path), source_sha256=sha,
                archive_sha256=copied_sha, size=copied_size, kind=kind,
                status=ARCHIVE_STATUS_MISMATCH, parent_entry_id=parent_id,
                task_id=task_id, note="副本回读哈希与源不一致",
            )
            return ExecutionResult.failed(
                OperationKind.WRITE.value, book_id,
                "副本回读哈希与源不一致，未记为成功",
            )

        file_id = self._upsert_file(book_id, str(resolved), sha, size, resolved.name)
        self._record_entry(
            book_id=book_id, file_id=file_id, version_no=version_no,
            archive_path=str(archive_path), source_sha256=sha,
            archive_sha256=copied_sha, size=copied_size, kind=kind,
            status=ARCHIVE_STATUS_VERIFIED, parent_entry_id=parent_id,
            task_id=task_id, note="",
        )
        return ExecutionResult.success(
            OperationKind.WRITE.value, book_id,
            payload={"book_id": book_id, "changed": True, "kind": kind,
                     "version_no": version_no, "archive_path": str(archive_path),
                     "sha256": copied_sha},
        )

    # ---- 版本历史查询（C2）----

    def list_entries(self, book_id: str | None = None) -> list[ArchiveEntryView]:
        stmt = select(ArchiveEntryRow).order_by(
            ArchiveEntryRow.created_at.asc(), ArchiveEntryRow.entry_id.asc()
        )
        if book_id:
            stmt = stmt.where(ArchiveEntryRow.book_id == book_id)
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
        return [self._to_view(r) for r in rows]

    # ---- 一致性核验（C3）----

    def verify_book(self, book_id: str) -> list[ArchiveEntryView]:
        """重算该资料全部归档副本哈希，更新核验状态并返回视图。

        副本缺失标 ``missing``；哈希与记录不符标 ``mismatch``；一致标 ``verified``。
        核验失败结果如实落库，不把失败标记为成功。
        """
        stmt = (
            select(ArchiveEntryRow)
            .where(ArchiveEntryRow.book_id == book_id)
            .order_by(ArchiveEntryRow.created_at.asc(), ArchiveEntryRow.entry_id.asc())
        )
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
            for row in rows:
                if row.kind == ARCHIVE_KIND_DUPLICATE:
                    # 重复记录复用基线副本，不重复核验副本内容。
                    continue
                if not row.archive_path:
                    row.status = ARCHIVE_STATUS_MISSING
                    row.note = "无归档副本路径"
                    continue
                try:
                    p = self._guard.resolve(row.archive_path)
                except PathGuardError as exc:
                    row.status = ARCHIVE_STATUS_MISSING
                    row.note = f"归档路径复核拒绝: {exc}"
                    continue
                if not p.exists():
                    row.status = ARCHIVE_STATUS_MISSING
                    row.note = "归档副本缺失"
                    continue
                actual = self._hash.hash_file(p)
                if actual != row.archive_sha256:
                    row.status = ARCHIVE_STATUS_MISMATCH
                    row.note = "副本哈希与记录不一致"
                else:
                    row.status = ARCHIVE_STATUS_VERIFIED
                    row.note = ""
        return self.list_entries(book_id)

    # ---- 内部 ----

    def _target_path(self, book_id: str, version_no: int, sha: str) -> Path:
        folder = self._paths.archive / book_id
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"v{version_no}_{sha[:8]}.txt"

    def _upsert_file(
        self, book_id: str, source_path: str, sha: str, size: int, name: str
    ) -> str:
        with self._db.session() as s:
            stmt = select(BookFileRow).where(
                BookFileRow.book_id == book_id, BookFileRow.source_path == source_path
            )
            row = s.scalars(stmt).first()
            now = datetime.now()
            if row is None:
                file_id = uuid.uuid4().hex
                s.add(BookFileRow(
                    file_id=file_id, book_id=book_id, source_path=source_path,
                    sha256=sha, size=size, original_name=name,
                    created_at=now, updated_at=now,
                ))
            else:
                row.sha256 = sha
                row.size = size
                row.original_name = name
                row.updated_at = now
                file_id = row.file_id
            return file_id

    def _record_entry(
        self, *, book_id: str, file_id: str, version_no: int, archive_path: str,
        source_sha256: str, archive_sha256: str, size: int, kind: str,
        status: str, parent_entry_id: str, task_id: str | None, note: str,
    ) -> None:
        entry_id = uuid.uuid4().hex
        version_id = f"{book_id}:v{version_no}"
        with self._db.session() as s:
            s.add(ArchiveEntryRow(
                entry_id=entry_id, book_id=book_id, file_id=file_id,
                version_id=version_id, version_no=version_no,
                archive_path=archive_path, source_sha256=source_sha256,
                archive_sha256=archive_sha256, size=size, kind=kind, status=status,
                parent_entry_id=parent_entry_id, task_id=task_id or "", note=note,
                created_at=datetime.now(),
            ))

    @staticmethod
    def _to_view(r: ArchiveEntryRow) -> ArchiveEntryView:
        return ArchiveEntryView(
            entry_id=r.entry_id, book_id=r.book_id, version_id=r.version_id,
            version_no=r.version_no, archive_path=r.archive_path,
            source_sha256=r.source_sha256, archive_sha256=r.archive_sha256,
            size=r.size, kind=r.kind, status=r.status,
            parent_entry_id=r.parent_entry_id, task_id=r.task_id or None,
            note=r.note or "", created_at=r.created_at,
        )


def build_archive_handler(svc: ArchiveService, repo: Any):
    """构造 ``archive-books`` 批量归档任务 handler（C4）。

    逐条经归档服务执行：进度 / 失败原因 / 结果留痕到 M6；单条失败不阻断其余条目；
    执行前检查取消请求，收到取消即中断，不自动重放。参数（ids 与源路径映射）持久化
    在任务记录中，恢复时读原始 ``params_json``，不重新生成预览或快照。
    """
    from ..tasks.status import TaskStatus

    def handler(task: Any, entry: Any) -> dict[str, Any]:
        import json

        params = json.loads(task.params_json) if task.params_json else {}
        book_ids: Sequence[str] = params.get("ids") or []
        source_paths: dict[str, str] = params.get("source_paths") or {}
        total = len(book_ids)
        repo.update_progress(task.task_id, stage="本地归档", done=0, total=total)

        results: list[dict[str, Any]] = []
        done = 0
        for book_id in book_ids:
            record = repo.get(task.task_id)
            if record.status == TaskStatus.CANCEL_REQUESTED.value:
                break
            path = source_paths.get(book_id)
            if not path:
                results.append({
                    "book_id": book_id, "ok": False, "outcome": "denied",
                    "reason": "缺少源文件路径", "kind": "", "archive_path": "",
                })
            else:
                res = svc.archive(book_id, path, task_id=task.task_id)
                payload = res.payload or {}
                results.append({
                    "book_id": book_id, "ok": res.ok, "outcome": res.outcome.value,
                    "reason": res.reason, "kind": payload.get("kind", ""),
                    "archive_path": payload.get("archive_path", ""),
                })
            done += 1
            repo.update_progress(task.task_id, done=done, total=total)

        ok = sum(1 for r in results if r["ok"])
        dup = sum(1 for r in results if r["kind"] == ARCHIVE_KIND_DUPLICATE)
        return {
            "summary": f"成功 {ok}/{total}，重复 {dup}",
            "results": results,
        }

    return handler

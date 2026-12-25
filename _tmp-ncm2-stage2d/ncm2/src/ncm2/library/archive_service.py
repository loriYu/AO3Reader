"""本地归档与版本留痕编排服务（批次 C1–C3，fix1 整改）。

职责：
- 归档前置核验：台账身份、路径边界、源文件存在性与内容哈希；
- 版本判定：按内容 SHA256 区分首个版本 / 变化新版本 / 内容未变化重复记录；
- 副本落盘：源字节经 M5b 只读取出，副本经 M5b 可逆写入；归档目标已存在时不静默覆盖；
- 回读校验：副本哈希与源哈希比对，不一致标 ``mismatch``，不记成功；
- 版本留痕：``book_files`` 指纹 + ``book_archive_entries`` 条目分阶段落库；
- 一致性核验：历史副本重算哈希，识别缺失 / 变化 / 一致；待核验条目可经补偿流程复核。

边界（fix1）：
- 只做本地隔离归档；不接云端、不删除 / 移动源资料、不实现回收站；
- 文件副作用（副本写入、以及写入所需的父目录创建）全部经 M5b 统一入口下发到
  受控本地适配器；本服务不直接执行 ``mkdir`` / 写 / 删 / 替换等文件系统副作用；
- 哈希 / 大小为只读计算：``HashService`` 是无状态纯只读计算（rb 流式读取、无写删），
  调用路径必须先经 ``PathGuard`` 校验；用于复制的源字节读取仍经 M5b 只读查询，
  对象身份（执行前未被替换）由入口对象哈希预检查承担；
- 一致性判定只认原始字节 SHA256，不凭文件名、扩展名或 mtime；
- 身份或内容无法确认时拒绝 / 待核验，核验失败不得标记为成功；
- 副本已落盘但数据库留痕未完成时，条目停留 ``pending``，补偿复核前不得视为成功；
  未完成留痕 / 身份不可确认的副本不自动删除。
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy import func, select

from ..core.hash_service import HashService
from ..core.path_guard import PathGuard, PathGuardError
from ..db.database import Database
from ..security.entry_point import ProtectedOperationEntry
from ..security.grant_binding import AuthorizationBinding
from ..security.grant_service import GrantObject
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
    ARCHIVE_STATUS_PENDING,
    ARCHIVE_STATUS_VERIFIED,
    ArchiveEntryRow,
    BookFileRow,
    BookRow,
)


_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def _valid_sha256(value: str | None) -> bool:
    """合法 SHA256：非空且为 64 位小写十六进制。"""
    return bool(value) and bool(_SHA256_RE.fullmatch(value))


class ArchiveService:
    """本地归档编排：预览 / 归档 / 版本历史 / 一致性核验。"""

    def __init__(
        self,
        db: Database,
        entry: ProtectedOperationEntry | None,
        paths: Any,
        grant_service: Any = None,
    ) -> None:
        self._db = db
        self._entry = entry
        self._paths = paths
        # D4 持久化授权服务槽位（口径同 LibraryWriter）。
        self._grant_service = grant_service
        self._guard = PathGuard([paths.library, paths.archive, paths.temp])
        self._hash = HashService()

    # ---- 授权凭证兼容（D5）----

    def _compatible_permit(
        self,
        binding: AuthorizationBinding | None,
        operation: OperationKind,
        subject: str,
        target: str,
        scope: str,
        *,
        task_id: str | None = None,
        object_hash: str | None = None,
    ) -> Any:
        """持久化形态交入口内部签发；隔离测试形态才兼容旧当场凭证链。

        生产形态（已装配授权服务）下不进入旧直签分支；无 ``binding`` 时当场凭证
        留空，由入口在持久化核验阶段 fail-closed 拒绝。
        """
        if binding is not None:
            return None
        if getattr(self._entry, "_isolated_test", False):
            return self._entry.issue_permit(
                operation=operation, subject=subject, target=target,
                scope=scope, task_id=task_id, object_hash=object_hash,
            )
        return None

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
        binding: AuthorizationBinding | None = None,
    ) -> ExecutionResult:
        """归档单条资料；副本写入与回读校验经 M5b，留痕落隔离库。

        持久化链同 :class:`LibraryWriter`：写步骤 ``binding`` 由可信入口重建后传入；
        缺省仅隔离测试形态兼容旧当场凭证链，生产形态无绑定快照时入口 fail-closed。
        源字节读取为只读查询，不占用写授权记录。
        """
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

        # 内容未变化：复用既有副本前，必须先核验共享副本真实存在且哈希一致；
        # 缺失 / 损坏不得记为 verified，也不静默覆盖旧副本。
        if kind == ARCHIVE_KIND_DUPLICATE:
            health, health_note, _actual = self._probe_copy(
                baseline.archive_path,
                baseline.archive_sha256,
                baseline.source_sha256,
            )
            healthy = health == ARCHIVE_STATUS_VERIFIED
            if not healthy:
                self._record_entry(
                    book_id=book_id, file_id="", version_no=version_no,
                    archive_path=baseline.archive_path, source_sha256=sha,
                    archive_sha256=baseline.archive_sha256, size=size,
                    kind=kind, status=health, parent_entry_id=parent_id,
                    task_id=task_id, note=f"复用副本不可用: {health_note}",
                )
                reason = (
                    "既有归档副本缺失，重复归档未记为成功"
                    if health == ARCHIVE_STATUS_MISSING
                    else "既有归档副本哈希不一致，重复归档未记为成功"
                )
                return ExecutionResult.failed(
                    OperationKind.WRITE.value, book_id, reason,
                )

            self._record_entry(
                book_id=book_id, file_id="", version_no=version_no,
                archive_path=baseline.archive_path, source_sha256=sha,
                archive_sha256=baseline.archive_sha256, size=size,
                kind=kind, status=ARCHIVE_STATUS_VERIFIED, parent_entry_id=parent_id,
                task_id=task_id, note="内容未变化，复用既有已核验归档副本",
            )
            return ExecutionResult.success(
                OperationKind.WRITE.value, book_id,
                payload={"book_id": book_id, "changed": False, "kind": kind,
                         "version_no": version_no, "archive_path": baseline.archive_path},
            )

        archive_path = self._target_path(book_id, version_no, sha)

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

        # 2) 经入口创建式写入归档副本：目标存在性检查与创建在受控适配器内部、
        #    同一目标锁范围完成；已存在即拒绝，不修改原文件。本服务不做 exists 预检。
        write_permit = self._compatible_permit(
            binding, OperationKind.WRITE, book_id, str(archive_path), "archive",
            task_id=task_id,
        )
        write_result = self._entry.execute(
            write_permit, OperationKind.WRITE, str(archive_path),
            payload={"data": data, "create_only": True}, subject=book_id, binding=binding,
        )
        if not write_result.ok:
            return write_result

        # 3) 回读校验：副本哈希必须与源哈希一致（路径先经守卫解析再算哈希）。
        try:
            copied_path = self._guard.resolve(archive_path)
            copied_sha = self._hash.hash_file(copied_path)
            copied_size = copied_path.stat().st_size
        except (OSError, PathGuardError) as exc:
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

        # 4) 分阶段留痕：book_files 指纹与 pending 条目在同一事务落库；
        #    副本已在盘上，此阶段失败时条目不进入 verified，交由补偿流程复核。
        try:
            file_id, entry_id = self._stage_pending(
                book_id=book_id, source_path=str(resolved), source_name=resolved.name,
                source_sha256=sha, archive_path=str(archive_path),
                archive_sha256=copied_sha, size=copied_size, kind=kind,
                version_no=version_no, parent_entry_id=parent_id, task_id=task_id,
            )
        except Exception as exc:  # noqa: BLE001 - 留痕提交失败：副本保留，不得报成功
            return ExecutionResult.uncertain(
                OperationKind.WRITE.value, book_id,
                f"副本已落盘但留痕失败，待补偿核验: {exc}",
            )

        # 5) 留痕事务提交后，把条目从 pending 转 verified；此阶段中断则停留 pending。
        try:
            self._mark_verified(entry_id)
        except Exception as exc:  # noqa: BLE001
            return ExecutionResult.uncertain(
                OperationKind.WRITE.value, book_id,
                f"留痕待确认，条目停留 pending，待补偿核验: {exc}",
            )

        return ExecutionResult.success(
            OperationKind.WRITE.value, book_id,
            payload={"book_id": book_id, "changed": True, "kind": kind,
                     "version_no": version_no, "archive_path": str(archive_path),
                     "sha256": copied_sha, "file_id": file_id},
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

    # ---- 分页只读查询（D8-5 R1：DB 分页，不在 Python 侧全量切片）----

    def count_entries(self, book_id: str | None = None) -> int:
        """统计归档条目总数（DB ``count``，不载入行）。"""
        stmt = select(func.count(ArchiveEntryRow.entry_id))
        if book_id:
            stmt = stmt.where(ArchiveEntryRow.book_id == book_id)
        with self._db.session() as s:
            return int(s.scalar(stmt) or 0)

    def list_entries_page(
        self, book_id: str | None = None, offset: int = 0, limit: int = 20,
    ) -> list[ArchiveEntryView]:
        """按 DB ``LIMIT/OFFSET`` 取一页归档条目；稳定排序 ``created_at`` + ``entry_id`` 升序。

        纯查询：不触发核验、不回写状态；``offset`` / ``limit`` 为非负整数，
        越界返回空列表。不在 Python 侧全量读入后切片。
        """
        offset = max(0, int(offset))
        limit = max(1, int(limit))
        stmt = (
            select(ArchiveEntryRow)
            .order_by(
                ArchiveEntryRow.created_at.asc(), ArchiveEntryRow.entry_id.asc()
            )
            .offset(offset)
            .limit(limit)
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
        ``duplicate`` 共享副本同样核验其实际引用的副本，不无条件跳过。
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
                status, note, _ = self._probe_copy(
                    row.archive_path, row.archive_sha256, row.source_sha256,
                )
                row.status = status
                row.note = note
        return self.list_entries(book_id)

    def reconcile_pending(self, book_id: str | None = None) -> list[ArchiveEntryView]:
        """补偿复核停留 ``pending`` 的条目（副本已落盘但留痕 / 核验未完成）。

        逐条重新核验副本存在性与哈希：健康转 ``verified``；缺失标 ``missing``；
        不一致标 ``mismatch``。不删除任何副本文件；身份不可确认的副本保留待人工处置。
        """
        stmt = select(ArchiveEntryRow).where(
            ArchiveEntryRow.status == ARCHIVE_STATUS_PENDING
        )
        if book_id:
            stmt = stmt.where(ArchiveEntryRow.book_id == book_id)
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
            for row in rows:
                status, note, _ = self._probe_copy(
                    row.archive_path, row.archive_sha256, row.source_sha256,
                )
                row.status = status
                row.note = note
        return self.list_entries(book_id)

    # ---- 内部 ----

    def _target_path(self, book_id: str, version_no: int, sha: str) -> Path:
        """归档副本目标路径；不在此处创建目录。

        父目录由受控适配器（经 M5b WRITE 下发的本地网关写入）在守卫目录内创建，
        本服务不直接执行 ``mkdir`` 等文件系统写副作用。
        """
        folder = self._paths.archive / book_id
        return folder / f"v{version_no}_{sha[:8]}.txt"

    def _probe_copy(
        self, archive_path: str, expect_archive_sha: str, expect_source_sha: str,
    ) -> tuple[str, str, str]:
        """核验归档副本真实状态（统一严格核验逻辑）。

        返回 ``(status, note, actual_sha)``：``verified`` 为健康；``missing`` 为
        路径不可解析 / 不存在；``mismatch`` 为记录哈希缺失 / 格式非法、副本哈希
        不符或记录自身副本 / 源哈希不一致。路径先经 ``PathGuard`` 解析，哈希为
        只读纯计算。缺失或非法字段不得跳过比较、不得返回 verified。
        """
        if not archive_path:
            return ARCHIVE_STATUS_MISSING, "无归档副本路径", ""
        try:
            p = self._guard.resolve(archive_path)
        except PathGuardError as exc:
            return ARCHIVE_STATUS_MISSING, f"归档路径复核拒绝: {exc}", ""
        if not p.exists():
            return ARCHIVE_STATUS_MISSING, "归档副本缺失", ""

        # 记录哈希必须齐备且为合法 64 位十六进制；任一缺失 / 非法直接 mismatch。
        if not _valid_sha256(expect_archive_sha):
            return ARCHIVE_STATUS_MISMATCH, "记录副本哈希缺失或格式非法", ""
        if not _valid_sha256(expect_source_sha):
            return ARCHIVE_STATUS_MISMATCH, "记录源哈希缺失或格式非法", ""

        try:
            actual = self._hash.hash_file(p)
        except OSError as exc:
            return ARCHIVE_STATUS_MISMATCH, f"副本哈希读取失败: {exc}", ""
        if actual != expect_archive_sha:
            return ARCHIVE_STATUS_MISMATCH, "副本哈希与记录不一致", actual
        if expect_archive_sha != expect_source_sha:
            return ARCHIVE_STATUS_MISMATCH, "记录副本哈希与源哈希不一致", actual
        return ARCHIVE_STATUS_VERIFIED, "", actual

    def _upsert_file_in_session(
        self, s: Any, book_id: str, source_path: str, sha: str, size: int, name: str,
    ) -> str:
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

    def _stage_pending(
        self, *, book_id: str, source_path: str, source_name: str,
        source_sha256: str, archive_path: str, archive_sha256: str, size: int,
        kind: str, version_no: int, parent_entry_id: str, task_id: str | None,
    ) -> tuple[str, str]:
        """同一事务内落 book_files 指纹 + pending 条目；返回 ``(file_id, entry_id)``。"""
        entry_id = uuid.uuid4().hex
        version_id = f"{book_id}:v{version_no}"
        with self._db.session() as s:
            file_id = self._upsert_file_in_session(
                s, book_id, source_path, source_sha256, size, source_name,
            )
            s.add(ArchiveEntryRow(
                entry_id=entry_id, book_id=book_id, file_id=file_id,
                version_id=version_id, version_no=version_no,
                archive_path=archive_path, source_sha256=source_sha256,
                archive_sha256=archive_sha256, size=size, kind=kind,
                status=ARCHIVE_STATUS_PENDING, parent_entry_id=parent_entry_id,
                task_id=task_id or "", note="副本已落盘，待留痕核验",
                created_at=datetime.now(),
            ))
        return file_id, entry_id

    def _mark_verified(self, entry_id: str) -> None:
        """把待核验条目转为 verified（独立短事务）。

        - 条目不存在：抛出明确异常，不静默成功；
        - 仅允许 ``pending`` 转 ``verified``；非 pending 状态不得被静默改写；
        - 事务提交失败由会话上下文回滚并上抛，调用方据此返回 uncertain，不谎报成功。
        """
        with self._db.session() as s:
            row = s.get(ArchiveEntryRow, entry_id)
            if row is None:
                raise RuntimeError(f"待核验归档条目不存在: {entry_id}")
            if row.status != ARCHIVE_STATUS_PENDING:
                raise RuntimeError(
                    f"条目状态为 {row.status}，仅 pending 可转 verified，拒绝改写"
                )
            row.status = ARCHIVE_STATUS_VERIFIED
            row.note = ""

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


def build_archive_handler(svc: ArchiveService, repo: Any, grant_tasks: Any = None):
    """构造 ``archive-books`` 批量归档任务 handler（C4 / D5 授权链）。

    逐条经归档服务执行：进度 / 失败原因 / 结果留痕到 M6；单条失败不阻断其余条目；
    执行前检查取消请求，收到取消即中断，不自动重放。参数（ids 与源路径映射）持久化
    在任务记录中，恢复时读原始 ``params_json``，不重新生成预览或快照。

    ``grant_tasks``（:class:`GrantedTaskService`）注入后，handler 执行前经其可信
    重建授权绑定；未注入时保留隔离测试旧当场凭证链，不作为生产形态。
    """
    from ..tasks.status import TaskStatus

    def handler(task: Any, entry: Any) -> dict[str, Any]:
        import json

        params = json.loads(task.params_json) if task.params_json else {}
        book_ids: Sequence[str] = params.get("ids") or []
        source_paths: dict[str, str] = params.get("source_paths") or {}
        total = len(book_ids)
        repo.update_progress(task.task_id, stage="本地归档", done=0, total=total)

        binding: AuthorizationBinding | None = None
        if grant_tasks is not None:
            def _provider(_t: Any) -> list[GrantObject]:
                return [GrantObject(book_id=bid) for bid in book_ids]

            binding = grant_tasks.resolve_binding(task, object_provider=_provider)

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
                res = svc.archive(
                    book_id, path, task_id=task.task_id, binding=binding,
                )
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

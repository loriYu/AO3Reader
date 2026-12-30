"""E2 云端上传 / 补缺编排服务（隔离 mock；复用既有授权 / 审计机制，不重写）。

职责边界：
- 基于 E1 对账报告生成待上传候选，前置核验本地身份与源文件可读；
- 上传授权走既有 ``GrantService``，动作固定 ``CLOUD_UPLOAD``（不借 ``CLOUD_READ``），
  绑定对象 / 操作 / 范围 / 本次任务；准入闸门复用既有 ``PolicyGate``；
- 执行前审计意图持久化，拒绝 / 取消 / 失败 / 恢复 / 完成均经既有 ``AuditService`` 留痕；
- 上传后远端元数据 + 完整性核验；远端无可用哈希时明确标记"无法内容级验证"，
  ETag 不当 SHA-256；上传成功但核验失败不报完成；
- 本轮全部经注入内存 mock 传输；不连真实云盘、不持真实凭据、不实现真实分片协议。

fail-closed：生产缺闸门 / 注册表、上下文不可用、OFFICE 受控拒绝、审计意图无法
持久化、启动资格未可靠登记，均阻断远端写调用；拒绝路径 mock transport 调用次数为零。
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Protocol, Sequence

from sqlalchemy import select

from ..library.orm import (
    UPLOAD_TASK_ABORTED,
    UPLOAD_TASK_AUTHORIZED,
    UPLOAD_TASK_COMPLETED,
    UPLOAD_TASK_FAILED,
    UPLOAD_TASK_PREVIEWED,
    UPLOAD_TASK_QUEUED,
    UPLOAD_TASK_UNKNOWN,
    UPLOAD_TASK_UPLOADING,
    UPLOAD_TASK_VERIFYING,
    UPLOAD_VERIFY_UNVERIFIED,
    BookVersionRow,
    UploadTaskRow,
)
from ..security import policy
from ..security.errors import (
    ConfirmError,
    ConfirmExpiredError,
    ConfirmMissingError,
    ConfirmMismatchError,
)
from ..security.grant_service import GrantObject
from ..security.result import Outcome
from . import base, errors
from .upload_model import (
    UploadCandidate,
    UploadPlan,
    VerifyState,
    classify_for_upload,
    overwrite_preview_digest,
)
from .upload_transport import UploadResult, UploadTransport

# 覆盖确认凭证语境（与 ConfirmService 口径一致）。
_CONTEXT_CLOUD_OVERWRITE = "cloud_overwrite"
# 有限重试：超过该尝试次数不再自动重放，落超限失败待人工处置。
_DEFAULT_MAX_ATTEMPTS = 3


class LocalSourceReader(Protocol):
    """本地源文件只读读取器（生产文件根守卫 / 隔离临时文件分别实现）。"""

    def read_bytes(self, source_path: str) -> bytes:
        """读取源文件全部字节；缺失 / 不可读抛 OSError / FileNotFoundError。"""
        ...


@dataclass(frozen=True)
class UploadTaskView:
    """上传任务只读视图（对外返回，不暴露库行可变对象）。"""

    task_id: str
    idempotency_key: str
    backend: str
    target_path: str
    book_id: str
    file_id: str
    local_sha256: str
    local_size: Optional[int]
    stage: str
    phase: str
    verify_state: str
    grant_id: str
    intent_id: str
    remote_fingerprint: str
    remote_size: Optional[int]
    remote_etag: str
    version_snapshot: str
    attempts: int
    fail_reason: str
    error_kind: str
    is_overwrite: bool
    credential_id: str
    exported_path: str


class UploadService:
    """受控云端上传 / 补缺编排（装配到应用上下文，不向 UI 暴露写入口）。"""

    def __init__(
        self,
        db: Any,
        *,
        gate: Any,
        registry: Any,
        grant_service: Any = None,
        audit: Any = None,
        transports: Optional[dict[Any, UploadTransport]] = None,
        reader: Optional[LocalSourceReader] = None,
        hash_service: Any = None,
        confirm_service: Any = None,
        export_dir: Optional[str] = None,
        max_attempts: int = _DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        # 生产缺闸门 / 注册表即 fail-closed，不留可放行的上传服务。
        if gate is None or registry is None:
            raise errors.CloudAccessDeniedError(
                "生产形态缺少可信权限来源（闸门 / 注册表），拒绝装配云端上传服务",
                kind="context_unavailable",
            )
        self._db = db
        self._gate = gate
        self._registry = registry
        self._grant = grant_service
        self._audit = audit
        self._reader = reader
        self._hash = hash_service
        self._confirm = confirm_service
        self._export_dir = export_dir
        self._max_attempts = int(max_attempts)
        self._transports: dict[str, UploadTransport] = {}
        for key, transport in (transports or {}).items():
            self._transports[self._backend_value(key)] = transport

    # ------------------------------------------------------------------ 计划

    @staticmethod
    def build_plan(
        report: Any,
        backend: Any,
        *,
        target_prefix: str = "",
    ) -> UploadPlan:
        """从 E1 对账报告分流待上传候选（只读，不授权、不触达传输）。"""
        target = _normalize_backend(backend)
        return classify_for_upload(report, target, target_prefix=target_prefix)

    # ------------------------------------------------------------------ 入队

    def enqueue(self, candidate: UploadCandidate) -> UploadTaskView:
        """入队一个候选；幂等键查重：同身份已有任务则返回既有，不新建、不重复上传。"""
        key = candidate.idempotency_key()
        existing = self._find_by_key(key)
        if existing is not None:
            return _view(existing)

        task_id = uuid.uuid4().hex
        row = UploadTaskRow(
            task_id=task_id,
            idempotency_key=key,
            backend=candidate.backend.value,
            target_path=candidate.target_path,
            source_path=candidate.snapshot.source_path,
            book_id=candidate.snapshot.book_id,
            file_id=candidate.snapshot.file_id,
            local_sha256=candidate.snapshot.sha256,
            local_size=candidate.snapshot.size,
            version_snapshot=candidate.snapshot.version_snapshot,
            status=UPLOAD_TASK_QUEUED,
            phase="enqueued",
            verify_state=UPLOAD_VERIFY_UNVERIFIED,
            fail_reason="" if not candidate.needs_overwrite else "覆盖式补传，待授权与二次确认",
            error_kind="",
            attempts=0,
            is_overwrite=candidate.needs_overwrite,
        )
        with self._db.session() as s:
            s.add(row)
            s.flush()
        return _view(row)

    # ---------------------------------------------------------------- 前置核验

    def prepare(self, task_id: str) -> UploadTaskView:
        """上传前本地核验：源文件存在可读、大小 / 哈希与库快照一致，固化本地快照。

        源文件缺失 / 不可读、身份证据不足（无哈希或大小未知）→ 任务置 ``ABORTED``，
        不进入授权 / 传输。
        """
        row = self._require(task_id)
        if self._reader is None:
            return self._abort(row, "本地源读取器未装配（隔离形态不读真实资料）", "source_reader_unavailable")

        if not row.source_path:
            return self._abort(row, "本地源路径缺失，无法核验", "source_path_missing")
        try:
            data = self._reader.read_bytes(row.source_path)
        except (OSError, FileNotFoundError, PermissionError) as exc:
            return self._abort(row, f"本地源文件不可读: {exc}", "source_unreadable")

        size = len(data)
        sha256 = self._hash.hash_bytes(data) if self._hash is not None else row.local_sha256

        if not sha256 or row.local_size is None:
            return self._abort(row, "本地身份证据不足（哈希缺失或大小未知）", "metadata_incomplete")
        if row.local_sha256 and sha256 != row.local_sha256:
            return self._abort(row, "实读哈希与库快照不一致，源文件已变化", "source_changed")
        # 仅 ``None`` 表示大小未知；合法零字节 ``0`` 是有效值，不得用真值判断短路跳过比较。
        if row.local_size is not None and size != row.local_size:
            return self._abort(row, "实读大小与库快照不一致，源文件已变化", "source_changed")

        row.status = UPLOAD_TASK_PREVIEWED
        row.phase = "previewed"
        row.local_sha256 = sha256
        row.local_size = size
        self._save(row)
        return _view(row)

    # ------------------------------------------------------------ 授权 / 确认

    def request_authorization(
        self,
        task_id: str,
        *,
        source: Any,
        scope: Any,
    ) -> UploadTaskView:
        """准入闸门核验 + 受控例外授权请求 + 执行前审计意图持久化。

        闸门拒绝 / 上下文不可用 / 审计意图无法持久化 → 阻断，不触达传输。
        """
        row = self._require(task_id)
        scope_enum = _parse_scope(scope)
        self._gate_check(scope_enum, object_count=1, source=source)

        if self._grant is None:
            return self._abort(row, "持久化授权服务未装配，fail-closed", "grant_unavailable")

        # 远端同名预检（只读 head）：仅覆盖候选在授权前复核远端现状身份；
        # 普通新增不产生授权前远端调用，保持既有隔离口径。读取异常 / 身份不确定阻断，
        # 不得把"读不到"误判成远端缺失。预检不翻转 add / overwrite 分类。
        precheck = None
        if row.is_overwrite:
            precheck = self._precheck_remote(row)
        if precheck is not None:
            return precheck

        # 授权前绑定具体版本身份：唯一匹配 book_versions 真实 version_id；
        # 零条 / 多条 / 字段缺失 / 版本不确定 → 阻断，不提交授权请求。
        with self._db.session() as s:
            version_id = self._resolve_version_id(
                s, book_id=row.book_id, sha256=row.local_sha256, size=row.local_size,
            )
        if version_id is None:
            return self._abort(
                row, "本地版本身份无法唯一匹配 book_versions，拒绝进入授权", "version_unresolved",
            )
        row.version_snapshot = version_id

        objects = self._grant_objects(row)
        record = self._grant.submit_request(
            mode=self._registry.snapshot().mode if hasattr(self._registry, "snapshot") else None,
            action=policy.Action.CLOUD_UPLOAD,
            scope=scope_enum,
            source=source,
            objects=objects,
            category=policy.Category.CLOUD,
            target_drive=row.backend,
            target_path=row.target_path,
            task_id=row.task_id,
            lifecycle="once",
            max_uses=1,
            params={"kind": "cloud_upload", "needs_overwrite": bool(row.is_overwrite)},
        )
        record = self._grant.finalize_preview(
            record.grant_id,
            objects=objects,
            snapshot_json=row.version_snapshot,
            target_drive=row.backend,
            target_path=row.target_path,
        )

        intent = self._begin_intent(row, record.grant_id, source, scope_enum)
        if not intent.persisted:
            # 审计意图无法可靠持久化：fail-closed，撤销授权草稿，不进入执行。
            self._grant.revoke(record.grant_id, "执行前审计不可用，拒绝装配上传意图")
            return self._abort(row, "执行前审计意图无法持久化", "audit_unavailable")

        row.grant_id = record.grant_id
        row.intent_id = intent.intent_id
        self._save(row)
        return _view(row)

    def confirm_task(self, task_id: str) -> UploadTaskView:
        """二次确认：用户确认预览快照后授权签发。

        普通新增上传只经既有 grant 一次性授权；覆盖式上传（预检命中远端同名对象）
        另经 ConfirmService 云端覆盖语境签发一次性确认凭证，绑定任务 / 授权 / 远端
        预检身份 / 目标路径 / 本地身份与版本快照。
        """
        row = self._require(task_id)
        if not row.grant_id:
            return self._abort(row, "缺少已授权记录，无法确认", "grant_missing")
        snapshot = self._registry.snapshot()
        record = self._grant.confirm(
            row.grant_id,
            mode_version=getattr(snapshot, "mode_version", None),
        )

        if row.is_overwrite:
            if self._confirm is None:
                self._grant.revoke(row.grant_id, "云端覆盖确认服务未装配，fail-closed")
                return self._abort(
                    row, "云端覆盖确认服务未装配，拒绝覆盖上传", "confirm_unavailable",
                )
            scope_enum = row_scope(row)
            objects = self._grant_objects(row)
            preview_digest = self._overwrite_preview_digest(row)
            try:
                credential = self._confirm.issue(
                    grant_id=row.grant_id,
                    task_id=row.task_id,
                    action=policy.Action.CLOUD_UPLOAD,
                    scope=scope_enum,
                    objects=objects,
                    preview_digest=preview_digest,
                    target_drive=row.backend,
                    target_path=row.target_path,
                    context=_CONTEXT_CLOUD_OVERWRITE,
                )
            except ConfirmError as exc:
                self._grant.revoke(row.grant_id, "覆盖确认凭证签发失败，回收授权草稿")
                return self._abort(row, f"覆盖确认凭证签发失败: {exc}", "confirm_issue_failed")
            row.credential_id = credential.credential_id

        row.status = UPLOAD_TASK_AUTHORIZED
        row.phase = "authorized"
        self._save(row)
        return _view(row)

    # ---------------------------------------------------------------- 执行

    def execute(self, task_id: str) -> UploadTaskView:
        """核验授权绑定一致 → 启动资格登记 → 上传 → 远端完整性核验 → 占用 / 闭环。

        任一前置不符即阻断，不触达传输；上传成功但核验失败不报完成。
        """
        row = self._require(task_id)
        transport = self._transport_for(row.backend)

        # 有限重试：超过尝试上限不再自动重放，落超限失败待人工处置，不盲目覆盖远端。
        if row.attempts >= self._max_attempts:
            return self._fail(
                row, f"已达最大尝试次数 {self._max_attempts}，停止自动重试", "retry_exhausted",
            )

        # 执行前再次读取源文件，与 prepare 快照比对，防止预览后源文件变化。
        data = self._recheck_source(row)
        if data is None:
            return _view(row)

        expected_objects = self._grant_objects(row)
        scope_enum = _parse_scope(row_scope(row))

        if not row.grant_id:
            return self._abort(row, "缺少已授权记录，阻断上传", "grant_missing")
        record = self._grant.get(row.grant_id)
        if record is None:
            return self._abort(row, "授权记录已不存在，阻断上传", "grant_missing")

        # 授权后、实际执行前重新核对版本身份：与授权快照不一致即阻断，要求重新授权。
        with self._db.session() as s:
            current_version = self._resolve_version_id(
                s, book_id=row.book_id, sha256=row.local_sha256, size=row.local_size,
            )
        if current_version is None or current_version != row.version_snapshot:
            return self._abort(
                row, "执行前版本身份与授权快照不一致，需重新授权", "version_changed",
            )

        param_digest, preview_digest = record.param_digest, record.preview_digest

        # 授权绑定只读核验（不占用）。
        self._grant.verify(
            row.grant_id,
            task_id=row.task_id,
            objects=expected_objects,
            action=policy.Action.CLOUD_UPLOAD,
            scope=scope_enum,
            target_drive=row.backend,
            target_path=row.target_path,
            param_digest=param_digest,
            preview_digest=preview_digest,
            expected_mode=getattr(self._registry.snapshot(), "mode", None),
            expected_mode_version=getattr(self._registry.snapshot(), "mode_version", None),
        )

        # 覆盖式上传：执行前复核远端身份未在确认后漂移，并一次性消费覆盖确认凭证；
        # 任一绑定要素变化 / 凭证缺失或失效即 fail-closed，不触达远端写入。
        if row.is_overwrite:
            confirm_view = self._authorize_overwrite(row, transport, expected_objects, scope_enum)
            if confirm_view is not None:
                return confirm_view

        # 启动资格必须可靠持久化，否则阻断副作用分发。
        if self._audit is not None and not self._audit.mark_started(row.intent_id):
            return self._abort(row, "启动资格未可靠登记，阻断上传", "audit_start_unavailable")

        row.status = UPLOAD_TASK_UPLOADING
        row.phase = "uploading"
        row.attempts += 1
        self._save(row)

        try:
            result = self._put(transport, row, data)
        except (errors.CloudError, OSError, TimeoutError) as exc:
            self._transport_exception_failed(row, exc, "上传", data)
            raise

        if not result.ok:
            return self._fail(row, f"远端回执未成功: status={result.status}", "upload_rejected", data)

        row.status = UPLOAD_TASK_VERIFYING
        row.phase = "verifying"
        self._save(row)

        try:
            remote = transport.head_object(_normalize_backend(row.backend), row.target_path)
        except (errors.CloudError, OSError, TimeoutError) as exc:
            self._transport_exception_failed(row, exc, "远端核验", data)
            raise

        verify = self._verify_remote(row, remote)

        if verify is VerifyState.MISMATCH:
            row.verify_state = verify.value
            self._grant.revoke(row.grant_id, "远端核验身份 / 大小矛盾")
            self._complete_audit(row, Outcome.FAILED, reason="远端核验不匹配")
            return self._fail(row, "远端核验身份 / 大小矛盾", "verify_mismatch", data)

        # 占用授权（原子）。
        self._grant.consume(
            row.grant_id,
            task_id=row.task_id,
            objects=expected_objects,
            action=policy.Action.CLOUD_UPLOAD,
            scope=scope_enum,
            target_drive=row.backend,
            target_path=row.target_path,
            param_digest=param_digest,
            preview_digest=preview_digest,
            expected_mode=getattr(self._registry.snapshot(), "mode", None),
            expected_mode_version=getattr(self._registry.snapshot(), "mode_version", None),
        )

        row.remote_etag = result.etag or (remote.etag if remote else "") or ""
        row.remote_size = result.remote_size if result.remote_size is not None else (
            remote.size if remote is not None else None
        )
        row.remote_fingerprint = remote.fingerprint if remote else ""
        row.fingerprint_algorithm = remote.fingerprint_algorithm if remote else ""
        row.verify_state = verify.value
        row.status = UPLOAD_TASK_COMPLETED
        row.phase = "completed"
        self._save(row)
        self._complete_audit(row, Outcome.SUCCESS, reason="上传并核验完成")
        return _view(row)

    # ------------------------------------------------------------ 重启恢复

    def recover_pending(self) -> list[UploadTaskView]:
        """扫描中断 / 崩溃后不确定任务：先远端核验现状再定，不盲目重放或覆盖。"""
        views: list[UploadTaskView] = []
        with self._db.session() as s:
            rows = s.scalars(
                select(UploadTaskRow).where(
                    UploadTaskRow.status.in_(
                        [UPLOAD_TASK_UPLOADING, UPLOAD_TASK_UNKNOWN, UPLOAD_TASK_FAILED]
                    )
                )
            ).all()
            rows = list(rows)

        for row in rows:
            # 已达重试上限的任务不再自动重放，保持失败态待人工处置，不盲目覆盖远端。
            if row.attempts >= self._max_attempts:
                if row.error_kind != "retry_exhausted":
                    row.error_kind = "retry_exhausted"
                self._save(row)
                views.append(_view(row))
                continue
            transport = self._transport_for(row.backend)
            try:
                remote = transport.head_object(_normalize_backend(row.backend), row.target_path)
                verify = self._verify_remote(row, remote)
            except (errors.CloudError, OSError, TimeoutError) as exc:
                # 恢复阶段读取异常：不中断整轮恢复、不盲目重放上传；落可恢复失败态待下次核验。
                row.status = UPLOAD_TASK_FAILED
                row.phase = "recover_read_error"
                row.error_kind = "retry_pending"
                row.verify_state = UPLOAD_VERIFY_UNVERIFIED
                row.fail_reason = f"恢复读取远端异常: {type(exc).__name__}: {exc}"
                self._save(row)
                views.append(_view(row))
                continue
            if remote is not None and verify is VerifyState.MATCHED:
                row.status = UPLOAD_TASK_COMPLETED
                row.phase = "recovered_verified"
                row.verify_state = verify.value
            elif remote is None:
                row.status = UPLOAD_TASK_FAILED
                row.phase = "recover_remote_absent"
                row.error_kind = "retry_pending"
            else:
                # 远端存在但身份不确定 / 矛盾：停止待核验，不自动覆盖。
                row.status = UPLOAD_TASK_ABORTED
                row.phase = "recover_conflict"
                row.error_kind = "identity_uncertain"
            self._save(row)
            views.append(_view(row))
        return views

    # ---------------------------------------------------------------- 内部

    @staticmethod
    def _verify_remote(row: UploadTaskRow, remote: Optional[base.RemoteObject]) -> VerifyState:
        if remote is None:
            return VerifyState.MISMATCH
        if remote.has_sha256():
            if row.local_sha256 and remote.fingerprint and row.local_sha256.lower() != remote.fingerprint.lower():
                return VerifyState.MISMATCH
            if row.local_size is not None and remote.size is not None and row.local_size != remote.size:
                return VerifyState.MISMATCH
            return VerifyState.MATCHED
        # 远端无可用哈希（ETag 或空）：不拿 ETag 当 SHA-256；大小矛盾判不一致，否则标无法内容级验证。
        if row.local_size is not None and remote.size is not None and row.local_size != remote.size:
            return VerifyState.MISMATCH
        return VerifyState.HASH_UNAVAILABLE

    def _put(self, transport: UploadTransport, row: UploadTaskRow, data: bytes) -> UploadResult:
        return transport.put_object(
            _normalize_backend(row.backend), row.target_path, data,
            sha256=row.local_sha256, size=row.local_size,
        )

    def _recheck_source(self, row: UploadTaskRow) -> Optional[bytes]:
        """执行前复读本地源并与 prepare 快照比对；阻断时留痕并返回 ``None``。"""
        if self._reader is None:
            return b""
        if not row.source_path:
            self._abort(row, "本地源路径缺失，阻断上传", "source_path_missing")
            return None
        try:
            data = self._reader.read_bytes(row.source_path)
        except (OSError, FileNotFoundError, PermissionError) as exc:
            self._abort(row, f"执行前源文件不可读: {exc}", "source_unreadable")
            return None
        size = len(data)
        sha256 = self._hash.hash_bytes(data) if self._hash is not None else row.local_sha256
        if row.local_sha256 and sha256 != row.local_sha256:
            self._abort(row, "执行前源文件哈希与快照不一致（预览后变化）", "source_changed")
            return None
        if row.local_size is not None and size != row.local_size:
            self._abort(row, "执行前源文件大小与快照不一致（预览后变化）", "source_changed")
            return None
        return data

    def _gate_check(self, scope: Any, *, object_count: int, source: Any) -> None:
        decision = self._gate.decide(
            action=policy.Action.CLOUD_UPLOAD,
            category=policy.Category.CLOUD,
            scope=scope,
            source=source,
            object_count=object_count,
        )
        if not decision.allowed:
            raise errors.CloudAccessDeniedError(
                f"云端上传未被准入: {decision.reason}", status=None,
            )

    # ------------------------------------------------- 远端预检 / 覆盖确认

    def _precheck_remote(self, row: UploadTaskRow) -> Optional[UploadTaskView]:
        """授权前只读 head 预检，固化远端现状身份；读取异常 / 身份不确定阻断。

        读取异常不得归为"远端不存在"；预检不翻转 add / overwrite 分类。
        返回非空视图表示任务已被阻断（ABORTED），调用方直接返回。
        """
        transport = self._transport_for(row.backend)
        try:
            remote = transport.head_object(_normalize_backend(row.backend), row.target_path)
        except (errors.CloudError, OSError, TimeoutError) as exc:
            self._abort(
                row, f"远端预检读取异常: {type(exc).__name__}: {exc}", "remote_read_failed",
            )
            return _view(row)
        if remote is None:
            return None
        if remote.identity_confidence == "uncertain":
            return self._abort(
                row, "远端同名对象身份不确定，不自动覆盖", "identity_uncertain",
            )
        row.remote_fingerprint = remote.fingerprint or ""
        row.remote_size = remote.size
        row.remote_etag = remote.etag or ""
        row.fingerprint_algorithm = remote.fingerprint_algorithm or ""
        self._save(row)
        return None

    @staticmethod
    def _same_precheck_identity(row: UploadTaskRow, remote: base.RemoteObject) -> bool:
        """执行前复核远端身份与预检快照是否仍一致。

        fail-closed 口径：预检时已经取得的身份字段（指纹 / 指纹算法 / 大小 / ETag），
        执行前若缺失、变化或算法变化，一律判定身份变化；不得把字段缺失解释成
        "无法比较，因此一致"。预检未取得的字段不要求执行前一定具备。
        """
        # 指纹：预检已取得指纹，执行前必须仍在且取值一致。
        pre_fp = (row.remote_fingerprint or "").strip().lower()
        if pre_fp:
            cur_fp = (remote.fingerprint or "").strip().lower()
            if not cur_fp or cur_fp != pre_fp:
                return False

        # 指纹算法：预检已取得算法，执行前必须仍在且未发生变化。
        pre_alg = (row.fingerprint_algorithm or "").strip().lower()
        if pre_alg:
            cur_alg = (remote.fingerprint_algorithm or "").strip().lower()
            if not cur_alg or cur_alg != pre_alg:
                return False

        # 大小：预检已取得大小，执行前不得缺失或变化。
        if row.remote_size is not None:
            if remote.size is None or remote.size != row.remote_size:
                return False

        # ETag：预检已取得 ETag，执行前不得缺失或变化。
        pre_etag = (row.remote_etag or "").strip().lower()
        if pre_etag:
            cur_etag = (remote.etag or "").strip().lower()
            if not cur_etag or cur_etag != pre_etag:
                return False

        return True

    def _overwrite_preview_digest(self, row: UploadTaskRow) -> str:
        return overwrite_preview_digest(
            backend=row.backend,
            target_path=row.target_path,
            local_sha256=row.local_sha256,
            local_size=row.local_size,
            version_snapshot=row.version_snapshot,
            remote_fingerprint=row.remote_fingerprint,
            remote_size=row.remote_size,
            etag=row.remote_etag,
        )

    def _authorize_overwrite(
        self,
        row: UploadTaskRow,
        transport: UploadTransport,
        objects: list[GrantObject],
        scope: Any,
    ) -> Optional[UploadTaskView]:
        """覆盖路径执行前复核远端身份 + 一次性消费覆盖确认凭证；漂移即阻断。"""
        try:
            remote = transport.head_object(_normalize_backend(row.backend), row.target_path)
        except (errors.CloudError, OSError, TimeoutError) as exc:
            self._fail(row, f"覆盖前远端复核读取异常: {type(exc).__name__}: {exc}", "remote_read_failed")
            return _view(row)
        if remote is None:
            return self._abort(
                row, "覆盖前远端对象已不存在，需重新预检与确认", "identity_changed",
            )
        if remote.identity_confidence == "uncertain":
            return self._abort(
                row, "覆盖前远端身份置信度变为 uncertain，需重新预检与确认",
                "identity_changed",
            )
        if not self._same_precheck_identity(row, remote):
            return self._abort(
                row, "覆盖前远端身份与确认快照不一致，需重新确认", "identity_changed",
            )

        if self._confirm is None:
            self._grant.revoke(row.grant_id, "云端覆盖确认服务未装配，fail-closed")
            return self._abort(
                row, "云端覆盖确认服务未装配，拒绝覆盖上传", "confirm_unavailable",
            )
        credential = self._confirm.get(row.credential_id) if row.credential_id else None
        preview_digest = self._overwrite_preview_digest(row)
        try:
            self._confirm.verify_and_consume(
                credential,
                task_id=row.task_id,
                grant_id=row.grant_id,
                action=policy.Action.CLOUD_UPLOAD,
                scope=scope,
                objects=objects,
                preview_digest=preview_digest,
                target_drive=row.backend,
                target_path=row.target_path,
            )
        except ConfirmError as exc:
            self._grant.revoke(row.grant_id, "覆盖确认凭证核验失败，回收授权草稿")
            return self._abort(row, f"覆盖确认凭证核验失败: {exc}", "confirm_mismatch")
        return None

    def _export_copy(self, row: UploadTaskRow, data: Optional[bytes]) -> None:
        """失败 / 超限副本导出到受控隔离目录；导出失败不掩盖原始上传失败。"""
        if self._export_dir is None or data is None:
            return
        try:
            os.makedirs(self._export_dir, exist_ok=True)
            stem = Path(row.source_path).name or row.book_id or "book"
            name = f"{row.book_id or 'book'}-{row.local_sha256[:8]}-{stem}"
            out_path = Path(self._export_dir) / name
            out_path.write_bytes(data)
            row.exported_path = str(out_path)
        except OSError:
            row.exported_path = ""


    def _grant_objects(self, row: UploadTaskRow) -> list[GrantObject]:
        return [GrantObject(
            book_id=row.book_id,
            file_id=row.file_id,
            object_hash=row.local_sha256,
            size=row.local_size if row.local_size is not None else 0,
            version_snapshot=row.version_snapshot,
        )]

    def _begin_intent(self, row: UploadTaskRow, grant_id: str, source: Any, scope: Any) -> Any:
        if self._audit is None:
            # 无审计服务：隔离测试显式形态由调用方装配；生产缺审计按不可用处理。
            return _UnavailableIntent()
        return self._audit.begin_intent(
            task_id=row.task_id,
            grant_id=grant_id,
            source=getattr(source, "value", source) or "",
            action=policy.Action.CLOUD_UPLOAD.value,
            category=policy.Category.CLOUD.value,
            mode_snapshot=getattr(self._registry.snapshot(), "mode", ""),
            mode_version=getattr(self._registry.snapshot(), "mode_version", ""),
            object_summary={"book_id": row.book_id, "file_id": row.file_id, "target": row.target_path},
            preview_digest="",
            detail={
                "backend": row.backend,
                "kind": "overwrite" if row.is_overwrite else "add",
                "needs_overwrite": bool(row.is_overwrite),
            },
        )

    def _complete_audit(self, row: UploadTaskRow, outcome: Outcome, *, reason: str) -> None:
        if self._audit is None or not row.intent_id:
            return
        self._audit.complete_intent(row.intent_id, outcome, reason=reason)

    def _transport_for(self, backend: str) -> UploadTransport:
        target = _normalize_backend(backend)
        base.require_not_paused(base.CloudConfig(backend=target, endpoint="https://example.test"))
        transport = self._transports.get(target.value)
        if transport is None:
            raise errors.CloudRequestFailedError(
                "本轮未装配该后端上传传输（隔离形态，不连真实云盘）",
                kind="transport_unavailable",
            )
        return transport

    @staticmethod
    def _resolve_version_id(
        session: Any, *, book_id: str, sha256: str, size: Optional[int],
    ) -> Optional[str]:
        """按 ``book_id + sha256 + size`` 在 ``book_versions`` 唯一匹配真实 ``version_id``。

        仅返回数据库真实存在的 ``version_id``；禁止用路径、哈希或自造编号冒充版本
        ID。字段缺失 / 大小未知 / 零条 / 多条 / 版本号为空 / 查询异常 → ``None``
        （fail-closed，由调用方阻断授权或上传，不猜测、不任选一条）。
        """
        if not book_id or not sha256 or size is None:
            return None
        try:
            rows = session.scalars(
                select(BookVersionRow).where(
                    BookVersionRow.book_id == book_id,
                    BookVersionRow.sha256 == sha256,
                    BookVersionRow.size == size,
                )
            ).all()
        except Exception:
            return None
        if len(rows) != 1:
            return None
        version_id = (rows[0].version_id or "").strip()
        return version_id or None

    def _find_by_key(self, key: str) -> Optional[UploadTaskRow]:
        with self._db.session() as s:
            return s.scalars(
                select(UploadTaskRow).where(UploadTaskRow.idempotency_key == key)
            ).first()

    def _require(self, task_id: str) -> UploadTaskRow:
        with self._db.session() as s:
            row = s.get(UploadTaskRow, task_id)
        if row is None:
            raise errors.CloudNotFoundError(f"上传任务不存在: {task_id}", kind="not_found")
        return row

    def _abort(self, row: UploadTaskRow, reason: str, kind: str) -> UploadTaskView:
        row.status = UPLOAD_TASK_ABORTED
        row.phase = "aborted"
        row.fail_reason = reason
        row.error_kind = kind
        self._save(row)
        return _view(row)

    def _fail(
        self,
        row: UploadTaskRow,
        reason: str,
        kind: str,
        data: Optional[bytes] = None,
    ) -> UploadTaskView:
        row.status = UPLOAD_TASK_FAILED
        row.phase = "failed"
        row.fail_reason = reason
        row.error_kind = kind
        self._export_copy(row, data)
        self._save(row)
        return _view(row)

    def _transport_exception_failed(
        self,
        row: UploadTaskRow,
        exc: Exception,
        stage: str,
        data: Optional[bytes] = None,
    ) -> None:
        """传输层异常收敛：任务落明确失败 / 可恢复态，不遗留执行中（UPLOADING）非终态。

        纪律：不吞掉异常、不伪造成功——落库 FAILED 后由调用方重新抛出原异常；
        不 consume 授权，授权草稿回收；审计意图按失败闭环；无远端证据时核验态保持
        unverified，不标 matched / mismatch。恢复由 ``recover_pending`` 先远端核验
        现状再定，不盲目重放或覆盖。
        """
        reason = f"远端{stage}异常: {type(exc).__name__}: {exc}"
        row.verify_state = UPLOAD_VERIFY_UNVERIFIED
        if row.grant_id:
            try:
                self._grant.revoke(row.grant_id, f"远端{stage}异常，回收授权草稿")
            except Exception:
                # 回收本身失败不掩盖原传输异常；任务已落 FAILED，授权悬挂由恢复流程处理。
                pass
        self._complete_audit(row, Outcome.FAILED, reason=reason)
        self._fail(row, reason, "transport_error", data)

    def _save(self, row: UploadTaskRow) -> None:
        with self._db.session() as s:
            s.merge(row)

    @staticmethod
    def _backend_value(backend: Any) -> str:
        return _normalize_backend(backend).value


def _normalize_backend(backend: Any) -> base.CloudBackend:
    if isinstance(backend, base.CloudBackend):
        return backend
    for member in base.CloudBackend:
        if member.value == backend:
            return member
    raise errors.CloudRequestFailedError(f"未知远端后端: {backend!r}", kind="unknown_backend")


def _parse_scope(scope: Any) -> policy.Scope:
    if isinstance(scope, policy.Scope):
        return scope
    for member in policy.Scope:
        if member.value == scope:
            return member
    raise errors.CloudRequestFailedError(f"未知授权范围: {scope!r}", kind="unknown_scope")


def row_scope(row: UploadTaskRow) -> policy.Scope:
    return policy.Scope.SINGLE


def _view(row: UploadTaskRow) -> UploadTaskView:
    return UploadTaskView(
        task_id=row.task_id,
        idempotency_key=row.idempotency_key,
        backend=row.backend,
        target_path=row.target_path,
        book_id=row.book_id,
        file_id=row.file_id,
        local_sha256=row.local_sha256,
        local_size=row.local_size,
        stage=row.status,
        phase=row.phase,
        verify_state=row.verify_state,
        grant_id=row.grant_id,
        intent_id=row.intent_id,
        remote_fingerprint=row.remote_fingerprint,
        remote_size=row.remote_size,
        remote_etag=row.remote_etag,
        version_snapshot=row.version_snapshot,
        attempts=row.attempts,
        fail_reason=row.fail_reason,
        error_kind=row.error_kind,
        is_overwrite=bool(row.is_overwrite),
        credential_id=row.credential_id or "",
        exported_path=row.exported_path or "",
    )


class _UnavailableIntent:
    """审计服务未装配时的不可用意图占位：persisted=False，调用方 fail-closed。"""

    persisted: bool = False
    intent_id: str = ""
    medium: str = "unavailable"
    audit_state: str = "missing"

"""E3 云端删除编排服务（高风险不可逆；隔离 mock；复用既有授权 / 确认 / 审计机制）。

职责边界：
- 候选必须来自调用方**明确、可追溯**的对象选择；本服务不做"远端多余 / 名称重复 /
  本地不存在"等单一推断式自动删除；
- 删除动作固定 ``Action.CLOUD_DELETE``（不借 ``CLOUD_UPLOAD`` / ``CLOUD_READ``）；
  准入闸门复用既有 ``PolicyGate``；授权复用 ``GrantService`` 对象 / 操作 / 范围 / 模式
  快照绑定；高风险二次确认复用 ``ConfirmService`` 一次性凭证；执行前意图与结果留痕
  复用 ``AuditService``；不重写 D5/D6，不建第二条执行通道；
- 预览固化确切影响范围；授权后、实际删除前重读远端现状逐项比对，对象不存在 /
  身份变化 / 大小变化 / 指纹矛盾 / 读取失败 / 授权变化 / 模式变化 / 凭证失效即阻断；
- 删除回执成功不等于已核实：删除后按 ``head_object`` 复核对象确实不存在才标完成；
  中断 / 结果不确定 / 复核失败进入待核验，不自动重复删除；不确定结果不伪装成功。

fail-closed：生产缺闸门 / 注册表、上下文不可用、OFFICE 受控拒绝、缺授权 / 确认 /
审计服务、审计意图无法持久化、启动资格未可靠登记，均阻断远端删除调用；拒绝路径
mock transport 删除调用次数为零。本轮全部经注入内存 mock 传输，不连真实云盘、
不持真实凭据、不实现真实删除协议。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import select

from ..library.orm import (
    DELETE_TASK_ABORTED,
    DELETE_TASK_AUTHORIZED,
    DELETE_TASK_COMPLETED,
    DELETE_TASK_DELETING,
    DELETE_TASK_FAILED,
    DELETE_TASK_PREVIEWED,
    DELETE_TASK_QUEUED,
    DELETE_TASK_UNKNOWN,
    DELETE_TASK_VERIFYING,
    DELETE_VERIFY_GONE,
    DELETE_VERIFY_PRESENT,
    DELETE_VERIFY_UNCERTAIN,
    DELETE_VERIFY_UNVERIFIED,
    DeleteTaskRow,
)
from ..security import policy
from ..security.grant_service import GrantObject
from ..security.result import Outcome
from . import base, errors
from .delete_model import (
    RECOVERABLE_STAGES,
    DeleteCandidate,
    DeletePlan,
    RemoteTargetSnapshot,
    classify_for_delete,
    compute_preview_digest,
)
from .delete_transport import (
    DELETE_OUTCOME_REJECTED,
    DELETE_OUTCOME_TIMEOUT,
    DELETE_OUTCOME_UNCERTAIN,
    DeleteResult,
    DeleteTransport,
)


@dataclass(frozen=True)
class DeleteTaskView:
    """删除任务只读视图（对外返回，不暴露库行可变对象）。"""

    task_id: str
    idempotency_key: str
    backend: str
    target_key: str
    book_id: str
    file_id: str
    remote_fingerprint: str
    fingerprint_algorithm: str
    remote_size: Optional[int]
    etag: str
    version_snapshot: str
    scope: str
    object_count: int
    stage: str
    phase: str
    verify_state: str
    grant_id: str
    credential_id: str
    intent_id: str
    preview_digest: str
    attempts: int
    fail_reason: str
    error_kind: str


class DeleteService:
    """受控云端删除编排（装配到应用上下文，不向 UI / 任务中心暴露删除入口）。"""

    def __init__(
        self,
        db: Any,
        *,
        gate: Any,
        registry: Any,
        grant_service: Any = None,
        confirm_service: Any = None,
        audit: Any = None,
        transports: Optional[dict[Any, DeleteTransport]] = None,
    ) -> None:
        # 生产缺闸门 / 注册表即 fail-closed，不留可放行的删除服务。
        if gate is None or registry is None:
            raise errors.CloudAccessDeniedError(
                "生产形态缺少可信权限来源（闸门 / 注册表），拒绝装配云端删除服务",
                kind="context_unavailable",
            )
        self._db = db
        self._gate = gate
        self._registry = registry
        self._grant = grant_service
        self._confirm = confirm_service
        self._audit = audit
        # 远端读取成功状态不落在实例级共享字段：每次 head 读取的结论随本次调用
        # 结果返回，避免并发任务互相覆盖读取成败（R1-1 竞态收口）。
        self._transports: dict[str, DeleteTransport] = {}
        for key, transport in (transports or {}).items():
            self._transports[self._backend_value(key)] = transport

    # ---------------------------------------------------------------- 入队

    @staticmethod
    def build_delete_plan(
        report: Any,
        backend: Any,
    ) -> DeletePlan:
        """从 E1 只读对账报告分流云端删除预览候选（只读，不授权、不触达传输）。

        返回的 eligible 仅为预览候选；授权 / 确认 / 执行前身份复核仍走后续编排链。
        """
        target = _normalize_backend(backend)
        return classify_for_delete(report, target)

    def enqueue(self, candidate: DeleteCandidate) -> DeleteTaskView:
        """入队一个明确选定的删除候选；身份不完整 / 选定依据不明即落中止留痕，不入授权。

        幂等键查重：同身份已有任务则返回既有，不新建、不重复删除。
        """
        key = candidate.idempotency_key()
        existing = self._find_by_key(key)
        if existing is not None:
            return _view(existing)

        task_id = uuid.uuid4().hex
        snap = candidate.snapshot
        row = DeleteTaskRow(
            task_id=task_id,
            idempotency_key=key,
            backend=snap.backend.value,
            target_key=snap.key,
            book_id=snap.book_id,
            file_id=snap.file_id,
            remote_fingerprint=snap.fingerprint,
            fingerprint_algorithm=snap.fingerprint_algorithm,
            remote_size=snap.size,
            etag=snap.etag,
            version_snapshot=snap.version_snapshot,
            scope=getattr(candidate.scope, "value", candidate.scope) or "",
            object_count=candidate.object_count,
            status=DELETE_TASK_QUEUED,
            phase="enqueued",
            verify_state=DELETE_VERIFY_UNVERIFIED,
            fail_reason="",
            error_kind="",
            attempts=0,
        )
        if not candidate.identity_complete():
            row.status = DELETE_TASK_ABORTED
            row.phase = "aborted"
            row.fail_reason = "删除对象身份不完整 / 选定依据不明，停止待核验"
            row.error_kind = "identity_incomplete"
        with self._db.session() as s:
            s.add(row)
            s.flush()
        return _view(row)

    # ---------------------------------------------------------------- 预览

    def preview(self, task_id: str) -> DeleteTaskView:
        """读取远端现状并固化本次删除预览快照；远端不存在 / 读取失败 / 身份不确定即中止。

        预览阶段即经只读 ``head_object`` 核验；未装配传输的隔离形态阻断，不进入授权。
        """
        row = self._require(task_id)
        if row.status == DELETE_TASK_ABORTED:
            return _view(row)

        transport = self._transport_for(row.backend)
        try:
            remote = transport.head_object(_normalize_backend(row.backend), row.target_key)
        except Exception as exc:  # 读取失败不得误判为不存在
            return self._abort(
                row, f"远端读取失败，结果不完整: {exc}", "remote_read_failed",
            )

        if remote is None:
            return self._abort(row, "远端对象当前不存在，无需删除", "remote_absent")
        if remote.identity_confidence == "uncertain":
            return self._abort(row, "同名多对象 / 身份冲突，无法唯一对齐，停止", "identity_uncertain")

        # 权威版本身份缺失：预览不得进入可执行状态。空版本快照不是合法空身份，
        # 不得用入队旧值 / ETag / 路径补造版本身份；协议暂不提供版本身份时受控阻断。
        remote_version = getattr(remote, "version_snapshot", "") or ""
        if not remote_version:
            return self._abort(
                row, "远端对象缺少权威版本身份，预览不可执行", "identity_incomplete",
            )

        # 远端现状与入队快照逐项比对；矛盾即中止，不用过期快照进入授权。
        match, reason = _compare_remote(_snapshot_from_row(row), remote)
        if not match:
            return self._abort(row, f"远端身份与入队快照矛盾: {reason}", "identity_mismatch")

        row.remote_fingerprint = remote.fingerprint or ""
        row.fingerprint_algorithm = remote.fingerprint_algorithm or ""
        row.remote_size = remote.size
        row.etag = remote.etag or ""
        row.version_snapshot = remote_version
        row.preview_digest = compute_preview_digest(
            _normalize_backend(row.backend), row.target_key, _snapshot_from_row(row),
        )
        row.status = DELETE_TASK_PREVIEWED
        row.phase = "previewed"
        self._save(row)
        return _view(row)

    # ------------------------------------------------------------ 授权 / 确认

    def request_authorization(
        self,
        task_id: str,
        *,
        source: Any,
        scope: Any,
    ) -> DeleteTaskView:
        """闸门核验 + 受控授权请求 + 执行前审计意图持久化。

        服务层硬拒绝 ``Scope.ALL``（全库 / 目录 / 分类隐式扩展不得作为删除入口）；
        闸门拒绝 / 上下文不可用 / 缺授权或审计服务 / 意图无法持久化 → 阻断，不触达删除传输。
        """
        row = self._require(task_id)
        scope_enum = _parse_scope(scope)

        # 删除服务层硬约束：ALL 不得成为删除入口（不依赖授权服务层对 HOME ALL 的放行口径）。
        if scope_enum is policy.Scope.ALL:
            return self._abort(row, "删除禁止全库 / 目录 / 分类等隐式扩展范围（ALL）", "scope_forbidden")
        # 当前单对象任务模型下，SINGLE 与 SELECTED 都必须恰好绑定 1 个对象；
        # 多对象选择应拆分为多个独立删除任务，各自预览 / 授权 / 确认 / 审计 / 执行，
        # 不得用一个授权对象、一个目标键或一张确认凭证代表多个对象。
        if (
            not isinstance(row.object_count, int)
            or isinstance(row.object_count, bool)
            or row.object_count < 1
        ):
            return self._abort(row, "删除对象数量必须为正整数", "invalid_object_count")
        if scope_enum in (policy.Scope.SINGLE, policy.Scope.SELECTED) and row.object_count != 1:
            return self._abort(
                row, f"{scope_enum.value} 删除范围必须恰好绑定 1 个对象", "scope_forbidden",
            )

        self._gate_check(scope_enum, object_count=row.object_count, source=source)

        if self._grant is None:
            return self._abort(row, "持久化授权服务未装配，fail-closed", "grant_unavailable")
        if self._confirm is None:
            return self._abort(row, "高风险确认服务未装配，fail-closed", "confirm_unavailable")

        # 高风险不可逆删除：远端大小未知（None）不得被伪造为零字节进入授权对象；
        # 大小证据不足时 fail-closed（即使有 SHA-256，也不允许未知大小冒充 0）。
        if row.remote_size is None:
            return self._abort(row, "远端大小未知，身份证据不足，拒绝授权删除", "size_unknown")

        objects = self._grant_objects(row)
        record = self._grant.submit_request(
            mode=self._registry.snapshot().mode if hasattr(self._registry, "snapshot") else None,
            action=policy.Action.CLOUD_DELETE,
            scope=scope_enum,
            source=source,
            objects=objects,
            category=policy.Category.CLOUD,
            target_drive=row.backend,
            target_path=row.target_key,
            task_id=row.task_id,
            lifecycle="once",
            max_uses=1,
            params={"kind": "cloud_delete", "object_count": row.object_count},
        )
        record = self._grant.finalize_preview(
            record.grant_id,
            objects=objects,
            snapshot_json=row.version_snapshot,
            target_drive=row.backend,
            target_path=row.target_key,
        )

        intent = self._begin_intent(row, record.grant_id, source, scope_enum)
        if not intent.persisted:
            # 审计意图无法可靠持久化：fail-closed，撤销授权草稿，不进入执行。
            self._grant.revoke(record.grant_id, "执行前审计不可用，拒绝装配删除意图")
            return self._abort(row, "执行前审计意图无法持久化", "audit_unavailable")

        row.grant_id = record.grant_id
        row.intent_id = intent.intent_id
        self._save(row)
        return _view(row)

    def confirm_task(self, task_id: str) -> DeleteTaskView:
        """高风险二次确认：授权签发后绑定一次性确认凭证（不代替执行层当场核验）。"""
        row = self._require(task_id)
        if not row.grant_id:
            return self._abort(row, "缺少已授权记录，无法确认", "grant_missing")
        if self._confirm is None:
            return self._abort(row, "高风险确认服务未装配，fail-closed", "confirm_unavailable")

        snapshot = self._registry.snapshot()
        self._grant.confirm(row.grant_id, mode_version=getattr(snapshot, "mode_version", None))

        objects = self._grant_objects(row)
        scope_enum = _parse_scope(row.scope)
        credential = self._confirm.issue(
            grant_id=row.grant_id,
            task_id=row.task_id,
            action=policy.Action.CLOUD_DELETE,
            scope=scope_enum,
            objects=objects,
            preview_digest=row.preview_digest,
            target_drive=row.backend,
            target_path=row.target_key,
        )
        row.credential_id = credential.credential_id
        row.status = DELETE_TASK_AUTHORIZED
        row.phase = "authorized"
        self._save(row)
        return _view(row)

    # ---------------------------------------------------------------- 执行

    def execute(self, task_id: str, credential: Any = None) -> DeleteTaskView:
        """执行前远端复核 → 授权核验 → 一次性确认凭证消费 → 启动资格登记 → 删除 → 复核。

        任一前置不符即阻断，不触达删除传输；回执成功但复核仍存在 / 不确定，不报完成。
        """
        row = self._require(task_id)
        transport = self._transport_for(row.backend)

        # 授权后、实际删除前重读远端现状，与预览快照逐项比对。
        recheck = self._recheck_remote(row, transport)
        if recheck is not None:
            return recheck

        expected_objects = self._grant_objects(row)
        scope_enum = _parse_scope(row.scope)

        if not row.grant_id:
            return self._abort(row, "缺少已授权记录，阻断删除", "grant_missing")
        record = self._grant.get(row.grant_id) if self._grant is not None else None
        if record is None:
            return self._abort(row, "授权记录已不存在，阻断删除", "grant_missing")

        param_digest, preview_digest = record.param_digest, record.preview_digest
        current_mode = getattr(self._registry.snapshot(), "mode", None)
        current_version = getattr(self._registry.snapshot(), "mode_version", None)

        # 授权绑定只读核验（不占用）；模式 / 版本快照变化即失效。
        self._grant.verify(
            row.grant_id,
            task_id=row.task_id,
            objects=expected_objects,
            action=policy.Action.CLOUD_DELETE,
            scope=scope_enum,
            target_drive=row.backend,
            target_path=row.target_key,
            param_digest=param_digest,
            preview_digest=preview_digest,
            expected_mode=current_mode,
            expected_mode_version=current_version,
        )

        # 高风险一次性确认凭证核验并消费；缺失 / 错误 / 过期 / 重放 / 绑定不符即拒绝。
        if self._confirm is None:
            return self._abort(row, "高风险确认服务未装配，阻断删除", "confirm_unavailable")
        try:
            self._confirm.verify_and_consume(
                credential,
                task_id=row.task_id,
                grant_id=row.grant_id,
                action=policy.Action.CLOUD_DELETE,
                scope=scope_enum,
                objects=expected_objects,
                preview_digest=row.preview_digest,
                target_drive=row.backend,
                target_path=row.target_key,
            )
        except Exception as exc:
            return self._abort(row, f"确认凭证核验未通过: {exc}", "confirm_rejected")

        # 启动资格必须可靠持久化；审计服务缺失 / 意图无效 / 启动登记失败或抛异常，
        # 均阻断删除，不得跳过审计检查继续执行（fail-closed）。
        if self._audit is None:
            return self._abort(row, "执行阶段审计服务未装配，阻断删除", "audit_unavailable")
        if not row.intent_id:
            return self._abort(row, "执行意图缺失或无效，阻断删除", "intent_missing")
        try:
            started = self._audit.mark_started(row.intent_id)
        except Exception as exc:
            return self._abort(row, f"启动资格登记异常: {exc}", "audit_start_unavailable")
        if not started:
            return self._abort(row, "启动资格未可靠登记，阻断删除", "audit_start_unavailable")

        row.status = DELETE_TASK_DELETING
        row.phase = "deleting"
        row.attempts += 1
        self._save(row)

        result = self._delete(transport, row)

        if result.outcome == DELETE_OUTCOME_REJECTED:
            return self._fail(row, f"远端拒绝删除: status={result.status}", "delete_rejected")
        if result.outcome in (DELETE_OUTCOME_TIMEOUT, DELETE_OUTCOME_UNCERTAIN) or not result.ok:
            # 回执不确定 / 失败：进入待核验，不自动重复删除，不伪装成功。
            row.status = DELETE_TASK_UNKNOWN
            row.phase = "uncertain"
            row.verify_state = DELETE_VERIFY_UNCERTAIN
            self._save(row)
            self._complete_audit(row, Outcome.UNCERTAIN, reason="删除回执不确定，待远端复核")
            return _view(row)

        row.status = DELETE_TASK_VERIFYING
        row.phase = "verifying"
        self._save(row)

        remote, ok = self._safe_head(transport, row)
        if ok and remote is None:
            # 复核确认对象已不存在。
            self._grant.consume(
                row.grant_id,
                task_id=row.task_id,
                objects=expected_objects,
                action=policy.Action.CLOUD_DELETE,
                scope=scope_enum,
                target_drive=row.backend,
                target_path=row.target_key,
                param_digest=param_digest,
                preview_digest=preview_digest,
                expected_mode=current_mode,
                expected_mode_version=current_version,
            )
            row.verify_state = DELETE_VERIFY_GONE
            row.status = DELETE_TASK_COMPLETED
            row.phase = "completed"
            self._save(row)
            self._complete_audit(row, Outcome.SUCCESS, reason="删除并远端复核完成")
            return _view(row)

        if remote is not None:
            # 复核对象仍存在：删除未完成，不能标成功；身份不确定则停止待核验。
            if remote.identity_confidence == "uncertain":
                return self._abort(row, "复核对象身份不确定，停止待核验", "identity_uncertain")
            row.verify_state = DELETE_VERIFY_PRESENT
            self._grant.revoke(row.grant_id, "复核对象仍存在，删除未完成")
            self._complete_audit(row, Outcome.FAILED, reason="复核对象仍存在，删除未完成")
            return self._fail(row, "复核对象仍存在，删除未完成", "verify_present")

        # 复核读取失败 / 结果不确定：保持待核验，不自动重删。
        row.status = DELETE_TASK_UNKNOWN
        row.phase = "recheck_failed"
        row.verify_state = DELETE_VERIFY_UNCERTAIN
        self._save(row)
        self._complete_audit(row, Outcome.UNCERTAIN, reason="删除后复核读取失败，待远端核验")
        return _view(row)

    def execute_authorized(self, task_id: str) -> DeleteTaskView:
        """后台执行通道：对已预览、已授权、已二次确认的任务取回一次性凭证并执行。

        供删除任务 handler 调用；handler 不在其内部拼装授权对象或凭证——凭证由本
        服务按任务落库的 ``credential_id`` 从 ConfirmService 取回，再复用 ``execute``
        既有授权 / 确认 / 执行前身份复核与审计链路。任一前置不符仍由 ``execute``
        fail-closed，本方法不放宽任何门禁。
        """
        row = self._require(task_id)
        if self._confirm is None:
            return self._abort(row, "高风险确认服务未装配，阻断删除", "confirm_unavailable")
        if not row.credential_id:
            return self._abort(row, "缺少已签发确认凭证，阻断删除", "confirm_missing")
        credential = self._confirm.get(row.credential_id)
        if credential is None:
            return self._abort(row, "确认凭证已不存在，阻断删除", "confirm_missing")
        return self.execute(task_id, credential)

    # ------------------------------------------------------------ 重启恢复

    def recover_pending(self) -> list[DeleteTaskView]:
        """扫描中断 / 不确定任务：先远端核验现状再定，不盲目重放或重复删除。"""
        views: list[DeleteTaskView] = []
        with self._db.session() as s:
            rows = s.scalars(
                select(DeleteTaskRow).where(
                    DeleteTaskRow.status.in_(list(RECOVERABLE_STAGES))
                )
            ).all()
            rows = list(rows)

        for row in rows:
            transport = self._transport_for(row.backend)
            remote, ok = self._safe_head(transport, row)
            if ok and remote is None:
                row.status = DELETE_TASK_COMPLETED
                row.phase = "recovered_verified"
                row.verify_state = DELETE_VERIFY_GONE
            elif remote is not None:
                if remote.identity_confidence == "uncertain":
                    row.status = DELETE_TASK_ABORTED
                    row.phase = "recover_conflict"
                    row.error_kind = "identity_uncertain"
                else:
                    row.status = DELETE_TASK_FAILED
                    row.phase = "recover_present"
                    row.verify_state = DELETE_VERIFY_PRESENT
                    row.error_kind = "retry_pending"
            else:
                # 读取失败：保持不确定待核验，不自动重删。
                row.status = DELETE_TASK_UNKNOWN
                row.phase = "recover_read_failed"
                row.verify_state = DELETE_VERIFY_UNCERTAIN
            self._save(row)
            views.append(_view(row))
        return views

    # ---------------------------------------------------------------- 内部

    def _safe_head(
        self, transport: DeleteTransport, row: DeleteTaskRow,
    ) -> tuple[Optional[base.RemoteObject], bool]:
        """读取远端现状；返回 ``(remote, ok)``，成败结论随本次调用独立返回。

        ``ok=True``：读取成功（``remote`` 为 ``None`` 表示确认对象不存在）；
        ``ok=False``：读取异常 / 超时 / 失败，``remote`` 恒为 ``None``。读取失败
        不得被解释成对象不存在。成败状态不落实例级共享字段，并发任务互不影响。
        """
        try:
            remote = transport.head_object(_normalize_backend(row.backend), row.target_key)
            return remote, True
        except Exception:
            return None, False

    def _recheck_remote(self, row: DeleteTaskRow, transport: DeleteTransport) -> Optional[DeleteTaskView]:
        """执行前重读远端现状并与预览快照比对；阻断时返回中止视图，否则返回 ``None``。

        身份以本次重读的远端对象重建：指纹 / 大小 / 版本快照逐项比对；再用本次
        重建身份重算摘要，与授权 / 确认凭证绑定的 ``preview_digest`` 核验。身份
        缺失、无法重建、前后不一致均 fail-closed，不沿用预览时固化的旧身份摘要。
        """
        remote, ok = self._safe_head(transport, row)
        if not ok:
            return self._abort(row, "执行前远端读取失败，阻断删除", "remote_read_failed")
        if remote is None:
            return self._abort(row, "执行前远端对象已不存在，阻断删除", "remote_absent")
        if remote.identity_confidence == "uncertain":
            return self._abort(row, "执行前远端身份不确定，阻断删除", "identity_uncertain")
        match, reason = _compare_remote(_snapshot_from_row(row), remote)
        if not match:
            return self._abort(row, f"执行前远端身份与预览快照不一致: {reason}", "identity_changed")

        current_snapshot = _current_snapshot_from_remote(row, remote)
        current_digest = compute_preview_digest(
            _normalize_backend(row.backend), row.target_key, current_snapshot,
        )
        if current_digest != (row.preview_digest or ""):
            return self._abort(
                row,
                "执行前身份摘要与授权 / 确认绑定摘要不一致，需重新预览、授权与确认",
                "identity_drift",
            )
        return None

    def _delete(self, transport: DeleteTransport, row: DeleteTaskRow) -> DeleteResult:
        return transport.delete_object(
            _normalize_backend(row.backend), row.target_key,
            fingerprint=row.remote_fingerprint, size=row.remote_size, etag=row.etag,
        )

    def _gate_check(self, scope: Any, *, object_count: int, source: Any) -> None:
        decision = self._gate.decide(
            action=policy.Action.CLOUD_DELETE,
            category=policy.Category.CLOUD,
            scope=scope,
            source=source,
            object_count=object_count,
        )
        # DENIED 一律拒绝；RESTRICTED（HOME 受控高风险）进入授权 + 二次确认通道，
        # 不把 RESTRICTED 当作无条件允许，也不照搬上传的 allowed 二值判断。
        if decision.is_denied:
            raise errors.CloudAccessDeniedError(
                f"云端删除未被准入: {decision.reason}", status=None,
            )

    def _grant_objects(self, row: DeleteTaskRow) -> list[GrantObject]:
        # size 为授权对象既有 int 契约；授权门槛已保证 remote_size 非 None（未知大小
        # 已在 request_authorization fail-closed），这里保留真实大小：0 即合法零字节，
        # 绝不把未知大小 None 伪造为 0。
        return [GrantObject(
            book_id=row.book_id,
            file_id=row.file_id,
            object_hash=row.remote_fingerprint if row.fingerprint_algorithm == "sha256" else "",
            size=row.remote_size,  # type: ignore[arg-type]  # 门槛保证非 None
            version_snapshot=row.version_snapshot,
        )]

    def _begin_intent(self, row: DeleteTaskRow, grant_id: str, source: Any, scope: Any) -> Any:
        if self._audit is None:
            return _UnavailableIntent()
        return self._audit.begin_intent(
            task_id=row.task_id,
            grant_id=grant_id,
            source=getattr(source, "value", source) or "",
            action=policy.Action.CLOUD_DELETE.value,
            category=policy.Category.CLOUD.value,
            mode_snapshot=getattr(self._registry.snapshot(), "mode", ""),
            mode_version=getattr(self._registry.snapshot(), "mode_version", ""),
            object_summary={"book_id": row.book_id, "file_id": row.file_id, "target": row.target_key},
            preview_digest=row.preview_digest,
            detail={"backend": row.backend, "object_count": row.object_count, "scope": row.scope},
        )

    def _complete_audit(self, row: DeleteTaskRow, outcome: Outcome, *, reason: str) -> None:
        if self._audit is None or not row.intent_id:
            return
        self._audit.complete_intent(row.intent_id, outcome, reason=reason)

    def _transport_for(self, backend: str) -> DeleteTransport:
        target = _normalize_backend(backend)
        base.require_not_paused(base.CloudConfig(backend=target, endpoint="https://example.test"))
        transport = self._transports.get(target.value)
        if transport is None:
            raise errors.CloudRequestFailedError(
                "本轮未装配该后端删除传输（隔离形态，不连真实云盘）",
                kind="transport_unavailable",
            )
        return transport

    def _find_by_key(self, key: str) -> Optional[DeleteTaskRow]:
        with self._db.session() as s:
            return s.scalars(
                select(DeleteTaskRow).where(DeleteTaskRow.idempotency_key == key)
            ).first()

    def _require(self, task_id: str) -> DeleteTaskRow:
        with self._db.session() as s:
            row = s.get(DeleteTaskRow, task_id)
        if row is None:
            raise errors.CloudNotFoundError(f"删除任务不存在: {task_id}", kind="not_found")
        return row

    def _abort(self, row: DeleteTaskRow, reason: str, kind: str) -> DeleteTaskView:
        row.status = DELETE_TASK_ABORTED
        row.phase = "aborted"
        row.fail_reason = reason
        row.error_kind = kind
        self._save(row)
        return _view(row)

    def _fail(self, row: DeleteTaskRow, reason: str, kind: str) -> DeleteTaskView:
        row.status = DELETE_TASK_FAILED
        row.phase = "failed"
        row.fail_reason = reason
        row.error_kind = kind
        self._save(row)
        return _view(row)

    def _save(self, row: DeleteTaskRow) -> None:
        with self._db.session() as s:
            s.merge(row)

    @staticmethod
    def _backend_value(backend: Any) -> str:
        return _normalize_backend(backend).value


def _snapshot_from_row(row: DeleteTaskRow) -> RemoteTargetSnapshot:
    return RemoteTargetSnapshot(
        backend=_normalize_backend(row.backend),
        key=row.target_key,
        book_id=row.book_id,
        file_id=row.file_id,
        fingerprint=row.remote_fingerprint,
        fingerprint_algorithm=row.fingerprint_algorithm,
        size=row.remote_size,
        etag=row.etag,
        version_snapshot=row.version_snapshot,
    )


def _current_snapshot_from_remote(row: DeleteTaskRow, remote: base.RemoteObject) -> RemoteTargetSnapshot:
    """用本次重读的远端对象重建当前身份快照；版本身份只取本次重读远端值，
    缺失即空，不回退入队旧版本（旧版本不得冒充当前版本身份）。"""
    remote_version = getattr(remote, "version_snapshot", "") or ""
    return RemoteTargetSnapshot(
        backend=_normalize_backend(row.backend),
        key=row.target_key,
        book_id=row.book_id,
        file_id=row.file_id,
        fingerprint=remote.fingerprint or "",
        fingerprint_algorithm=remote.fingerprint_algorithm or "",
        size=remote.size,
        etag=remote.etag or "",
        identity_confidence=remote.identity_confidence or "partial",
        version_snapshot=remote_version,
    )


def _compare_remote(
    snapshot: RemoteTargetSnapshot, remote: base.RemoteObject,
) -> tuple[bool, str]:
    """预览 / 复核身份比对：哈希（仅可用 SHA-256）、大小、版本快照逐项一致；
    ETag 不冒充哈希、不参与身份判定。

    快照大小已知时，远端大小缺失（None）视为身份证据不足、拒绝匹配；
    None 不折算为 0，合法零字节 0↔0 仍可正常匹配。
    三元组要求权威版本身份：快照缺少版本身份、或执行前重读远端版本为空 /
    与快照不一致，均证据不足拒绝；不得用入队旧版本、ETag 或路径冒充当前版本。
    """
    if snapshot.has_sha256() and remote.has_sha256():
        if snapshot.fingerprint.lower() != (remote.fingerprint or "").lower():
            return False, "指纹不一致"
    elif snapshot.has_sha256() and not remote.has_sha256():
        return False, "远端缺少可比对 SHA-256"
    if snapshot.size is not None:
        if remote.size is None:
            return False, "远端大小缺失，身份证据不足"
        if snapshot.size != remote.size:
            return False, "大小不一致"
    remote_version = getattr(remote, "version_snapshot", "") or ""
    if not snapshot.version_snapshot:
        return False, "快照缺少权威版本身份"
    if not remote_version:
        return False, "执行前无法重新取得远端权威版本身份"
    if snapshot.version_snapshot != remote_version:
        return False, "版本身份不一致"
    return True, ""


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


def _view(row: DeleteTaskRow) -> DeleteTaskView:
    return DeleteTaskView(
        task_id=row.task_id,
        idempotency_key=row.idempotency_key,
        backend=row.backend,
        target_key=row.target_key,
        book_id=row.book_id,
        file_id=row.file_id,
        remote_fingerprint=row.remote_fingerprint,
        fingerprint_algorithm=row.fingerprint_algorithm,
        remote_size=row.remote_size,
        etag=row.etag,
        version_snapshot=row.version_snapshot,
        scope=row.scope,
        object_count=row.object_count,
        stage=row.status,
        phase=row.phase,
        verify_state=row.verify_state,
        grant_id=row.grant_id,
        credential_id=row.credential_id,
        intent_id=row.intent_id,
        preview_digest=row.preview_digest,
        attempts=row.attempts,
        fail_reason=row.fail_reason,
        error_kind=row.error_kind,
    )


class _UnavailableIntent:
    """审计服务未装配时的不可用意图占位：persisted=False，调用方 fail-closed。"""

    persisted: bool = False
    intent_id: str = ""
    medium: str = "unavailable"
    audit_state: str = "missing"

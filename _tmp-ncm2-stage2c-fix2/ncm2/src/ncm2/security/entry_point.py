"""统一副作用执行入口（M5b，复审加固）。

唯一可信的受保护操作调用面：
- 底层适配器（LocalFileGateway / ArchiveStorage）由入口内部构造、内部装配并
  私有持有，不向 AppContext 与业务层暴露适配器实例；入口不接收外部传入的适配器；
- 入口统一完成：许可存在性 → 签发器真伪与完整性复核（防伪造 / 篡改）→ 独立当前
  上下文核对模式 / 授权 → 要素校验 → 执行前路径 / 对象复核（TOCTOU）→ 原子消费
  许可 → 签发单次执行凭证 → 分发内部适配器 → 结果分级返回；
- 业务服务、任务处理器只能拿到本入口接口，不直接 import / 实例化适配器。

风险分层：只读查询、可逆写入、不可逆副作用（删除 / 覆盖 / 归档替换）明确区分；
远端下载 / 云端写入本批未开放，调用即拒绝。
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.archive_storage import ArchiveError, ArchiveStorage
from ..core.hash_service import HashService
from ..core.local_gateway import GatewayError, LocalFileGateway
from ..core.metadata_gateway import MetadataGateway, MetadataGatewayError
from ..core.path_guard import PathGuard, PathGuardError
from .errors import (
    AuthorizationMismatchError,
    PermitError,
    SecurityContextUnavailableError,
)
from .issuer import PermitIssuer
from .permit import OperationKind, Permit
from .result import ExecutionResult, Outcome
from .sec_context import SecurityContext
from .ticket import AssemblyCredential, ExecutionTicket, new_entry_secret


class ProtectedOperationEntry:
    """统一执行入口：内部构造并装配适配器，对外只暴露 execute 调用面。"""

    def __init__(
        self,
        guard: PathGuard,
        hash_service: HashService,
        issuer: PermitIssuer,
        context: SecurityContext,
        archive_stage_dir: str | Path,
        database: Any = None,
    ) -> None:
        self._guard = guard
        self._hash = hash_service
        self._issuer = issuer
        self._context = context
        # 入口身份与进程内秘密：用于装配适配器、签发并签名单次执行凭证。
        self._entry_id = uuid.uuid4().hex
        self._entry_secret = new_entry_secret()
        # 入口私有装配锚点：局部 object()，无可独立构造类型、不导出、不可导入；
        # 凭证与适配器都绑定这同一对象引用，外部自选身份 / 秘密 / 自造锚点无法配对。
        self._anchor = object()
        self._assembly = AssemblyCredential(
            entry_id=self._entry_id,
            secret=self._entry_secret,
            anchor=self._anchor,
        )
        # 适配器由入口内部构造；适配器构造函数不接收外部锚点参数，锚点由入口在
        # 内部闭环写入适配器内部字段，再下发装配凭证。外部实例化的适配器无锚点绑定。
        self._gateway = LocalFileGateway(guard, hash_service)
        self._archive = ArchiveStorage(guard, hash_service, archive_stage_dir)
        self._gateway._anchor = self._anchor
        self._archive._anchor = self._anchor
        self._gateway._assemble(self._assembly)
        self._archive._assemble(self._assembly)
        # 元数据写适配器仅在提供隔离库时装配；无库时该操作类型分发即拒绝。
        self._metadata: MetadataGateway | None = None
        if database is not None:
            self._metadata = MetadataGateway(database)
            self._metadata._anchor = self._anchor
            self._metadata._assemble(self._assembly)
        self._lock = threading.RLock()
        self._target_locks: dict[str, threading.RLock] = {}

    # ---- 受控签发委托 ----

    def issue_permit(self, **kwargs: Any) -> Permit:
        """经入口委托签发许可；业务层不直接持有签发器，不能自行伪造许可。"""
        return self._issuer.issue(**kwargs)

    # ---- 唯一调用面 ----

    def execute(
        self,
        permit: Permit | None,
        operation: OperationKind,
        target: str | Path,
        payload: dict[str, Any] | None = None,
        *,
        subject: str | None = None,
        object_hash: str | None = None,
    ) -> ExecutionResult:
        payload = dict(payload or {})
        op = operation.value
        target_str = str(target)
        pid = permit.permit_id if permit is not None else None

        # 1. 许可存在性 + 签发器真伪 / 完整性复核（防伪造、防篡改、防跨签发器复用）。
        if permit is None:
            return ExecutionResult.denied(op, target_str, "未持有许可", permit_id=None)
        if not self._issuer.verify(permit):
            return ExecutionResult.denied(
                op, target_str, "许可未经可信签发或已被篡改（伪造许可）", permit_id=pid
            )

        subject = subject or permit.subject
        expected_hash = object_hash if object_hash is not None else permit.object_hash

        try:
            # 2. 独立当前上下文：本次执行只读一次快照，模式 / 授权同一份；
            #    不取自许可自身，也不在授权比对时二次回读 provider。
            ctx_mode, ctx_auth = self._context.current()
            if not self._context.covers(permit.authorization, ctx_auth):
                raise AuthorizationMismatchError(
                    f"当前授权 {ctx_auth} 不覆盖许可要求 {permit.authorization}"
                )
            # 3. 要素校验：对象 / 操作 / 目标 / 模式 / 哈希（授权等级已在上一步独立核对）。
            permit.check(
                operation=operation,
                target=target_str,
                subject=subject,
                mode=ctx_mode,
                authorization=ctx_auth,
                object_hash=expected_hash,
                now=datetime.now(timezone.utc),
            )
            # 4. 执行前对象复核：文件操作走路径守卫 + 哈希；元数据写以 book_id 为目标，
            #    不经过文件路径守卫（记录存在性 / 并发核验由适配器在事务内完成）。
            is_db_op = operation is OperationKind.METADATA_WRITE
            if is_db_op:
                resolved = Path(target_str)
            else:
                resolved = self._guard.resolve(target)
                self._precheck_object(resolved, permit, expected_hash)
            # 5. 同一目标串行，避免两个许可并发改同一对象产生竞态。
            with self._target_lock(str(resolved)):
                # 6. 原子消费：校验与扣减在许可自身锁内完成，并发第二次拒绝。
                with self._lock:
                    permit.consume(datetime.now(timezone.utc))
                # 7. 签发单次执行凭证并分发内部适配器。
                ticket = self._sign_ticket(permit.permit_id, operation, str(resolved))
                return self._dispatch(permit, ticket, operation, resolved, payload)
        except SecurityContextUnavailableError as exc:
            return ExecutionResult.denied(op, target_str, f"安全上下文拒绝: {exc}", permit_id=pid)
        except PermitError as exc:
            return ExecutionResult.denied(op, target_str, str(exc), permit_id=pid)
        except PathGuardError as exc:
            return ExecutionResult.denied(op, target_str, f"路径复核拒绝: {exc}", permit_id=pid)
        except (GatewayError, ArchiveError, MetadataGatewayError, OSError) as exc:
            return ExecutionResult.failed(op, target_str, str(exc), permit_id=pid)
        except Exception as exc:  # noqa: BLE001 - 未预期异常归为状态不确定
            return ExecutionResult.uncertain(
                op, target_str, f"未预期异常，状态不确定: {exc}", permit_id=pid
            )

    # ---- 内部 ----

    def _sign_ticket(
        self, permit_id: str, operation: OperationKind, target: str
    ) -> ExecutionTicket:
        """入口私有签发单次执行凭证；票据 ID 先固定再用入口秘密签名。

        本方法不对外暴露，业务层没有可用的通用票据签名接口。
        """
        ticket_id = uuid.uuid4().hex
        provisional = ExecutionTicket._signed(
            permit_id=permit_id,
            operation=operation,
            target=target,
            entry_id=self._entry_id,
            entry_tag="",
            ticket_id=ticket_id,
        )
        tag = hmac.new(
            self._entry_secret, provisional.payload().encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return ExecutionTicket._signed(
            permit_id=permit_id,
            operation=operation,
            target=target,
            entry_id=self._entry_id,
            entry_tag=tag,
            ticket_id=ticket_id,
        )

    def _target_lock(self, target: str) -> threading.RLock:
        with self._lock:
            lock = self._target_locks.get(target)
            if lock is None:
                lock = threading.RLock()
                self._target_locks[target] = lock
            return lock

    def _precheck_object(
        self, resolved: Path, permit: Permit, expected_hash: str | None
    ) -> None:
        """执行前复核对象：存在性与身份 / 版本哈希；授权后对象变化即拒绝。"""
        if expected_hash is None:
            return
        if not resolved.exists():
            raise PermitError(f"目标对象不存在: {resolved}")
        actual = self._hash.hash_file(resolved)
        if actual != expected_hash:
            from .errors import ObjectHashMismatchError

            raise ObjectHashMismatchError(f"授权后对象哈希变化: {resolved}")

    def _dispatch(
        self,
        permit: Permit,
        ticket: ExecutionTicket,
        operation: OperationKind,
        target: Path,
        payload: dict[str, Any],
    ) -> ExecutionResult:
        op = operation.value

        if operation is OperationKind.READ_ONLY_QUERY:
            data = self._gateway.read_bytes(target)
            return ExecutionResult.success(op, str(target), payload=data, permit_id=permit.permit_id)

        if operation is OperationKind.METADATA_WRITE:
            if self._metadata is None:
                return ExecutionResult.denied(
                    op, str(target), "元数据写适配器未装配（隔离库未提供）",
                    permit_id=permit.permit_id,
                )
            action = payload.get("action", "update")
            if action == "update":
                data = self._metadata.update_book(ticket, payload)
            elif action == "undo":
                data = self._metadata.apply_undo(ticket, payload)
            else:
                return ExecutionResult.denied(
                    op, str(target), f"未知元数据动作: {action}",
                    permit_id=permit.permit_id,
                )
            return ExecutionResult.success(
                op, str(target), payload=data, permit_id=permit.permit_id
            )

        if operation is OperationKind.WRITE:
            if payload.get("create_only"):
                # 创建式归档写入：目标须不存在，已存在拒绝且不改原文件。
                p = self._gateway.write_bytes_new(target, payload["data"])
            elif "data" in payload:
                p = self._gateway.write_bytes(target, payload["data"])
            else:
                p = self._gateway.write_text(
                    target, payload["text"], payload.get("encoding", "utf-8")
                )
            return ExecutionResult.success(op, str(target), payload=str(p), permit_id=permit.permit_id)

        if operation is OperationKind.DESTRUCTIVE:
            action = payload.get("action", "delete")
            if action == "delete":
                self._gateway.delete(target, ticket)
                return ExecutionResult.success(op, str(target), payload="deleted", permit_id=permit.permit_id)
            if action == "overwrite":
                self._gateway.overwrite_replace(target, payload["staged"], ticket)
                return ExecutionResult.success(op, str(target), payload="replaced", permit_id=permit.permit_id)
            if action == "archive_replace":
                self._archive.safe_replace(target, payload["staged"], ticket)
                return ExecutionResult.success(op, str(target), payload="archived", permit_id=permit.permit_id)
            return ExecutionResult.denied(op, str(target), f"未知副作用动作: {action}", permit_id=permit.permit_id)

        # REMOTE_DOWNLOAD 及其余远端操作本批未开放。
        return ExecutionResult.denied(
            op, str(target), "该操作类型本批未开放", permit_id=permit.permit_id
        )

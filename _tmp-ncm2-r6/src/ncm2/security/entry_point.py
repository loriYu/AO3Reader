"""统一副作用执行入口（M5b）。

唯一可信的受保护操作调用面：
- 底层适配器（LocalFileGateway / ArchiveStorage）由入口内部装配和持有，
  不向 AppContext 与业务层暴露适配器实例；
- 入口统一完成：许可存在性与签发真伪校验 → 要素校验 → 执行前路径 / 对象复核
  （TOCTOU）→ 原子消费许可 → 分发到内部适配器 → 结果分级返回；
- 业务服务、任务处理器只能拿到本入口接口，不直接 import / 实例化适配器。

风险分层：只读查询、可逆写入、不可逆副作用（删除 / 覆盖 / 归档替换）明确区分；
远端下载 / 云端写入本批未开放，调用即拒绝。
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.archive_storage import ArchiveError, ArchiveStorage
from ..core.hash_service import HashService
from ..core.local_gateway import GatewayError, LocalFileGateway
from ..core.path_guard import PathGuard, PathGuardError
from .errors import PermitError
from .issuer import PermitIssuer
from .permit import OperationKind, Permit
from .result import ExecutionResult, Outcome


class ProtectedOperationEntry:
    """统一执行入口：内部持有适配器，对外只暴露 execute 调用面。"""

    def __init__(
        self,
        guard: PathGuard,
        hash_service: HashService,
        gateway: LocalFileGateway,
        archive: ArchiveStorage,
        issuer: PermitIssuer,
    ) -> None:
        # 适配器仅由入口持有；属性私有，不对外暴露实例。
        self._guard = guard
        self._hash = hash_service
        self._gateway = gateway
        self._archive = archive
        self._issuer = issuer
        self._lock = threading.RLock()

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

        # 1. 许可存在性 + 可信签发（防业务自行伪造）。
        if permit is None:
            return ExecutionResult.denied(op, target_str, "未持有许可", permit_id=None)
        if not permit.is_trusted():
            return ExecutionResult.denied(
                op, target_str, "许可未经可信签发（伪造许可）", permit_id=pid
            )

        subject = subject or permit.subject
        expected_hash = object_hash if object_hash is not None else permit.object_hash

        try:
            # 2. 要素校验：对象 / 操作 / 目标 / 模式 / 授权 / 哈希。
            permit.check(
                operation=operation,
                target=target_str,
                subject=subject,
                mode=permit.mode,
                authorization=permit.authorization,
                object_hash=expected_hash,
                now=datetime.now(timezone.utc),
            )
            # 3. 执行前路径与对象复核（路径守卫 + 授权后是否变化）。
            resolved = self._guard.resolve(target)
            self._precheck_object(resolved, permit, expected_hash)
            # 4. 原子消费：校验与扣减在锁内完成，并发第二次拒绝。
            with self._lock:
                permit.consume(datetime.now(timezone.utc))
            # 5. 分发到内部适配器。
            return self._dispatch(permit, operation, resolved, payload)
        except PermitError as exc:
            return ExecutionResult.denied(op, target_str, str(exc), permit_id=pid)
        except PathGuardError as exc:
            return ExecutionResult.denied(op, target_str, f"路径复核拒绝: {exc}", permit_id=pid)
        except (GatewayError, ArchiveError, OSError) as exc:
            return ExecutionResult.failed(op, target_str, str(exc), permit_id=pid)
        except Exception as exc:  # noqa: BLE001 - 未预期异常归为状态不确定
            return ExecutionResult.uncertain(
                op, target_str, f"未预期异常，状态不确定: {exc}", permit_id=pid
            )

    # ---- 内部 ----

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

            raise ObjectHashMismatchError(
                f"授权后对象哈希变化: {resolved}"
            )

    def _dispatch(
        self,
        permit: Permit,
        operation: OperationKind,
        target: Path,
        payload: dict[str, Any],
    ) -> ExecutionResult:
        op = operation.value

        if operation is OperationKind.READ_ONLY_QUERY:
            data = self._gateway.read_bytes(target)
            return ExecutionResult.success(op, str(target), payload=data, permit_id=permit.permit_id)

        if operation is OperationKind.WRITE:
            if "data" in payload:
                p = self._gateway.write_bytes(target, payload["data"])
            else:
                p = self._gateway.write_text(
                    target, payload["text"], payload.get("encoding", "utf-8")
                )
            return ExecutionResult.success(op, str(target), payload=str(p), permit_id=permit.permit_id)

        if operation is OperationKind.DESTRUCTIVE:
            action = payload.get("action", "delete")
            if action == "delete":
                self._gateway.delete(target, permit)
                return ExecutionResult.success(op, str(target), payload="deleted", permit_id=permit.permit_id)
            if action == "overwrite":
                self._gateway.overwrite_replace(target, payload["staged"], permit)
                return ExecutionResult.success(op, str(target), payload="replaced", permit_id=permit.permit_id)
            if action == "archive_replace":
                self._archive.safe_replace(target, payload["staged"], permit)
                return ExecutionResult.success(op, str(target), payload="archived", permit_id=permit.permit_id)
            return ExecutionResult.denied(op, str(target), f"未知副作用动作: {action}", permit_id=permit.permit_id)

        # REMOTE_DOWNLOAD 及其余远端操作本批未开放。
        return ExecutionResult.denied(
            op, str(target), "该操作类型本批未开放", permit_id=permit.permit_id
        )

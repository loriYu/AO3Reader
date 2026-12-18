"""受控许可签发器（M5b）。

唯一合法的许可来源：许可只能由 ``PermitIssuer`` 在当前安全上下文（运行模式、
授权范围）内签发并打可信标记；业务模块不得自行构造合法许可，也不得在签发时
扩大授权范围或跨对象 / 跨操作复用。

许可持久化表结构归 04 专题；本批为隔离环境内存最小实现，保留后续迁移空间。
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone

from .permit import TRUSTED_ISSUER, OperationKind, Permit, PermitStatus


class PermitIssuer:
    """按当前安全上下文签发许可；固化模式与授权范围，调用方不可扩大。"""

    def __init__(self, mode: str, authorization: str) -> None:
        self._mode = mode
        self._authorization = authorization
        self._revoked: set[str] = set()
        self._lock = threading.RLock()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def authorization(self) -> str:
        return self._authorization

    def issue(
        self,
        *,
        operation: OperationKind,
        subject: str,
        target: str,
        scope: str,
        object_hash: str | None = None,
        task_id: str | None = None,
        ttl_seconds: int = 300,
        max_uses: int = 1,
    ) -> Permit:
        """签发一次受保护操作许可。

        调用方只能指定对象 / 操作 / 目标 / 范围 / 哈希 / 任务；模式与授权范围
        取签发器当前上下文，不可在调用处覆盖。
        """
        now = datetime.now(timezone.utc)
        return Permit(
            permit_id=uuid.uuid4().hex,
            subject=subject,
            operation=operation,
            mode=self._mode,
            authorization=self._authorization,
            target=target,
            scope=scope,
            task_id=task_id,
            object_hash=object_hash,
            issued_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
            max_uses=max_uses,
            uses_remaining=max_uses,
            status=PermitStatus.ISSUED,
            issued_by=TRUSTED_ISSUER,
        )

    def revoke(self, permit: Permit) -> None:
        """撤销许可；撤销后入口与适配器双重拒绝继续使用。"""
        with self._lock:
            permit.status = PermitStatus.REVOKED
            self._revoked.add(permit.permit_id)

    def is_revoked(self, permit_id: str) -> bool:
        with self._lock:
            return permit_id in self._revoked

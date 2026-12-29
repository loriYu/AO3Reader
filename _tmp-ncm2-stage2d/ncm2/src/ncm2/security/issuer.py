"""受控许可签发器（M5b，复审加固 P0-1 / P1-1）。

唯一合法的许可来源：
- 许可只能由 ``PermitIssuer`` 在当前安全上下文（运行模式、授权范围）内签发；
  调用方不能在签发处覆盖模式或授权，也不能扩大授权范围；
- 签发器持有进程内随机秘密，对权限快照计算 HMAC 完整性凭证；许可的签发身份
  与完整性只能由本签发器用该秘密复核，业务模块无法自行构造或复制可信凭证；
- 业务模块不得自行构造合法许可，也不得跨对象 / 跨操作复用。

许可持久化表结构归 04 专题；本批为隔离环境内存最小实现，保留后续迁移空间。

诚实边界：HMAC 秘密是进程内随机值，属于进程内凭证，不是跨进程加密签名；
不可绕过的强隔离仍依赖签发器 / 入口实例不流出到业务层。入口→适配器的
不可共享装配令牌 / 来源签名归 04 专题。
"""

from __future__ import annotations

import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone

from .permit import (
    OperationKind,
    Permit,
    PermitStatus,
    compute_tag,
)
from .sec_context import SecurityContext
from .signing import SigningMaterial, SigningMaterialError


class PermitIssuer:
    """按当前安全上下文签发许可；固化模式与授权范围，调用方不可扩大。"""

    def __init__(
        self, context: SecurityContext, *, material: SigningMaterial | None = None,
    ) -> None:
        self._context = context
        if material is not None:
            if not isinstance(material, SigningMaterial):
                raise SigningMaterialError("material 必须为 SigningMaterial")
            # 生产形态：受信任装配入口注入同一份 SigningMaterial。
            self._secret: bytes = material.secret
            self._issuer_id: str = material.issuer_ref
        else:
            # 隔离 / 测试接缝：进程内随机秘密，不构成跨进程分发。
            self._secret = secrets.token_bytes(32)
            self._issuer_id = uuid.uuid4().hex
        self._revoked: set[str] = set()
        self._lock = threading.RLock()

    @property
    def issuer_id(self) -> str:
        return self._issuer_id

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
        取当前安全上下文，不可在调用处覆盖。
        """
        mode, authorization = self._context.current()
        now = datetime.now(timezone.utc)
        permit_id = uuid.uuid4().hex
        provisional = Permit._signed(
            permit_id=permit_id,
            subject=subject,
            operation=operation,
            mode=mode,
            authorization=authorization,
            target=target,
            scope=scope,
            issuer_ref=self._issuer_id,
            integrity_tag="",
            task_id=task_id,
            object_hash=object_hash,
            issued_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
            max_uses=max_uses,
        )
        tag = compute_tag(self._secret, provisional.integrity_payload())
        # 载荷已固定，仅回填完整性凭证；权限快照不再可变。
        return Permit._signed(
            permit_id=provisional.permit_id,
            subject=provisional.subject,
            operation=provisional.operation,
            mode=provisional.mode,
            authorization=provisional.authorization,
            target=provisional.target,
            scope=provisional.scope,
            issuer_ref=self._issuer_id,
            integrity_tag=tag,
            task_id=provisional.task_id,
            object_hash=provisional.object_hash,
            issued_at=provisional.issued_at,
            expires_at=provisional.expires_at,
            max_uses=provisional.max_uses,
        )

    def verify(self, permit: Permit) -> bool:
        """复核许可：确系本签发器签发、完整性凭证有效、权限字段未被篡改。

        返回布尔值；真伪不通过即视为伪造 / 篡改许可，由入口拒绝。
        """
        if not permit.is_trusted():
            return False
        if permit.issuer_ref != self._issuer_id:
            return False  # 伪造签发器身份 / 跨签发器复用
        expected = compute_tag(self._secret, permit.integrity_payload())
        return hmac_compare(expected, permit.integrity_tag)

    def revoke(self, permit: Permit) -> None:
        """撤销许可；撤销后入口与适配器双重拒绝继续使用。"""
        with self._lock:
            permit.mark_revoked()
            self._revoked.add(permit.permit_id)

    def is_revoked(self, permit_id: str) -> bool:
        with self._lock:
            return permit_id in self._revoked


def hmac_compare(expected: str, actual: str) -> bool:
    """恒定时间比较两份十六进制摘要，避免时序侧信道。"""
    import hmac as _hmac

    return _hmac.compare_digest(expected, actual)

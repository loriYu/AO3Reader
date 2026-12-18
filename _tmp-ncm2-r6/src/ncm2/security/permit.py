"""执行许可基本结构、要素校验与消费状态机（M5a 契约层）。

口径（r5b 00·0.3.4）：
- 许可由受控安全策略流程签发，绑定对象、操作类型、模式、授权、目标位置、
  对象身份 / 版本哈希、范围、有效期、使用次数、关联任务；
- 单次许可在实际执行时消费并标记；并发或重复使用第二次即拒绝；
- 失效条件：授权撤销 / 过期、对象 / 哈希 / 目标变化、切模式、任务重启、次数用尽；
- 本模块只固定结构、要素与拒绝规则；许可签发器、持久化表结构归 04 专题。
"""

from __future__ import annotations

import enum
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import errors

TRUSTED_ISSUER = "ncm2-trusted-issuer/v1"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OperationKind(str, enum.Enum):
    """操作风险分层（00·0.3.3 规则 2）。"""

    READ_ONLY_QUERY = "read_only_query"  # 远端只读查询，不占不可逆许可
    REMOTE_DOWNLOAD = "remote_download"  # 下载落地，受本地文件安全约束
    WRITE = "write"                      # 本地可逆写入
    DESTRUCTIVE = "destructive"          # 删除 / MOVE / 覆盖 / 归档替换，受保护副作用


class PermitStatus(str, enum.Enum):
    ISSUED = "issued"            # 已签发、可用
    CONSUMED = "consumed"        # 单次已消费
    REVOKED = "revoked"          # 授权撤销
    EXPIRED = "expired"          # 过期
    EXHAUSTED = "exhausted"      # 次数用尽


@dataclass
class Permit:
    """一次受保护操作的执行许可（契约快照，非持久化模型）。"""

    permit_id: str
    subject: str                                   # 对象身份 / ID
    operation: OperationKind
    mode: str                                      # 运行模式
    authorization: str                             # 授权范围
    target: str                                    # 目标位置
    scope: str                                     # 操作范围
    task_id: str | None = None                     # 关联任务
    object_hash: str | None = None                 # 对象身份 / 版本哈希绑定
    issued_at: datetime = field(default_factory=_utcnow)
    expires_at: datetime | None = None             # 有效期；None 表示未设过期（受控签发时定）
    max_uses: int = 1
    uses_remaining: int = 1
    status: PermitStatus = PermitStatus.ISSUED
    issued_by: str = ""                            # 受控签发器标记；空 = 未经可信签发
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)

    def is_trusted(self) -> bool:
        """是否由受控签发器签发（防业务模块自行伪造合法许可）。"""
        return self.issued_by == TRUSTED_ISSUER

    # ---- 要素校验 ----

    def check(
        self,
        operation: OperationKind,
        target: str,
        subject: str,
        *,
        mode: str,
        authorization: str,
        object_hash: str | None,
        now: datetime,
    ) -> None:
        """校验本次调用是否与许可要素一致；任一不符即拒绝，不产生副作用。"""
        if self.status is PermitStatus.REVOKED:
            raise errors.RevokedError(f"许可 {self.permit_id} 已撤销")
        if self.status is PermitStatus.CONSUMED:
            raise errors.PermitConsumedError(f"许可 {self.permit_id} 已消费")
        if self.status is PermitStatus.EXHAUSTED:
            raise errors.UsesExhaustedError(f"许可 {self.permit_id} 次数用尽")
        if self.expires_at is not None and now > self.expires_at:
            raise errors.PermitExpiredError(f"许可 {self.permit_id} 已过期")
        if self.operation is not operation:
            raise errors.OperationMismatchError(
                f"操作不符: 许可={self.operation.value} 调用={operation.value}"
            )
        if self.subject != subject:
            raise errors.ObjectMismatchError(
                f"对象不符: 许可={self.subject} 调用={subject}"
            )
        if self.target != target:
            raise errors.TargetMismatchError(
                f"目标不符: 许可={self.target} 调用={target}"
            )
        if self.mode != mode:
            raise errors.ModeMismatchError(
                f"模式不符: 许可={self.mode} 调用={mode}"
            )
        if self.authorization != authorization:
            raise errors.AuthorizationMismatchError("授权范围不符")
        if self.object_hash is not None and self.object_hash != object_hash:
            raise errors.ObjectHashMismatchError("对象身份 / 版本哈希不符")
        if self.uses_remaining <= 0:
            raise errors.UsesExhaustedError(f"许可 {self.permit_id} 次数用尽")

    # ---- 消费 ----

    def consume(self, now: datetime) -> None:
        """实际执行时单次消费；校验通过后扣减次数，第二次使用即拒绝。

        check 与扣减在同一把锁内完成，避免并发竞态下重复消费。
        """
        with self._lock:
            self.check(
                operation=self.operation,
                target=self.target,
                subject=self.subject,
                mode=self.mode,
                authorization=self.authorization,
                object_hash=self.object_hash,
                now=now,
            )
            if self.uses_remaining <= 0:
                raise errors.ConcurrentReuseError(f"许可 {self.permit_id} 并发重复使用")
            self.uses_remaining -= 1
            if self.uses_remaining <= 0:
                self.status = (
                    PermitStatus.EXHAUSTED if self.max_uses > 1 else PermitStatus.CONSUMED
                )
            elif self.uses_remaining < self.max_uses:
                self.status = PermitStatus.ISSUED

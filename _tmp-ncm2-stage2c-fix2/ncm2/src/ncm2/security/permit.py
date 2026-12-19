"""执行许可基本结构、要素校验与消费状态机（M5a 契约层，M5b 复审加固）。

口径（r5b 00·0.3.4）：
- 许可由受控安全策略流程签发，绑定对象、操作类型、模式、授权、目标位置、
  对象身份 / 版本哈希、范围、有效期、使用次数、关联任务；
- 单次许可在实际执行时消费并标记；并发或重复使用第二次即拒绝；
- 失效条件：授权撤销 / 过期、对象 / 哈希 / 目标变化、切模式、任务重启、次数用尽；
- 本模块只固定结构、要素与拒绝规则；签发器、持久化表结构归 04 专题。

M5b 复审加固（P0-1）：
- 权限字段签发后不可变；完整性凭证由受控签发器以机内秘密计算 HMAC，
  不再以公开字符串相等作为可信依据；
- 业务模块无法自行构造出带有合法完整性凭证的许可；字段被篡改、复制后
  重构造、伪造签发身份，均由签发器 `verify` 复核拒绝。
"""

from __future__ import annotations

import enum
import hashlib
import hmac
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import errors

# 权限字段在完整性载荷中的分隔符（不可见于业务路径，仅用于规范化序列化）。
_FIELD_SEP = ""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OperationKind(str, enum.Enum):
    """操作风险分层（00·0.3.3 规则 2）。"""

    READ_ONLY_QUERY = "read_only_query"  # 远端只读查询，不占不可逆许可
    REMOTE_DOWNLOAD = "remote_download"  # 下载落地，受本地文件安全约束
    WRITE = "write"                      # 本地可逆文件写入
    METADATA_WRITE = "metadata_write"    # 本地可逆元数据写（隔离库 books 行，经记录留痕）
    DESTRUCTIVE = "destructive"          # 删除 / MOVE / 覆盖 / 归档替换，受保护副作用


class PermitStatus(str, enum.Enum):
    ISSUED = "issued"            # 已签发、可用
    CONSUMED = "consumed"        # 单次已消费
    REVOKED = "revoked"          # 授权撤销
    EXPIRED = "expired"          # 过期
    EXHAUSTED = "exhausted"      # 次数用尽


@dataclass
class _PermitState:
    """许可运行态（可变）：与不可变权限快照分离，避免冻结字段被消费流程改写。"""

    status: PermitStatus = PermitStatus.ISSUED
    uses_remaining: int = 1
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)


@dataclass
class Permit:
    """一次受保护操作的执行许可（权限快照不可变，运行态在内部容器）。

    业务代码不要直接调用构造函数：直接构造出的许可完整性凭证为空，
    视为不可信。合法许可只能由 ``PermitIssuer`` 经 ``_signed`` 内部工厂生成。
    """

    _READONLY_FIELDS = frozenset({
        "permit_id", "subject", "operation", "mode", "authorization", "target",
        "scope", "task_id", "object_hash", "issued_at", "expires_at", "max_uses",
        "issuer_ref", "integrity_tag",
    })

    def __setattr__(self, name: str, value: object) -> None:
        # 权限字段签发后不可变；构造期（实例字典中尚无该键）放行，运行态只经
        # 内部 _state 容器修改。
        if name in self._READONLY_FIELDS and name in self.__dict__:
            raise errors.FrozenPermitError(f"许可字段 {name} 签发后不可修改")
        super().__setattr__(name, value)

    permit_id: str
    subject: str                                   # 对象身份 / ID
    operation: OperationKind
    mode: str                                      # 签发时运行模式快照
    authorization: str                             # 签发时授权范围快照
    target: str                                    # 目标位置
    scope: str                                     # 操作范围
    task_id: str | None = None                     # 关联任务
    object_hash: str | None = None                 # 对象身份 / 版本哈希绑定
    issued_at: datetime = field(default_factory=_utcnow)
    expires_at: datetime | None = None             # 有效期；None 表示未设过期
    max_uses: int = 1
    # 签发器内部标识与完整性凭证（HMAC 摘要）；空 = 未经可信签发。
    issuer_ref: str = ""
    integrity_tag: str = ""
    # 运行态容器（引用本身不可变，内部状态可变）。
    _state: _PermitState = field(default_factory=_PermitState, repr=False, compare=False)

    @classmethod
    def _untrusted(
        cls,
        *,
        permit_id: str,
        subject: str,
        operation: OperationKind,
        mode: str,
        authorization: str,
        target: str,
        scope: str,
        task_id: str | None = None,
        object_hash: str | None = None,
        issued_at: datetime | None = None,
        expires_at: datetime | None = None,
        max_uses: int = 1,
    ) -> "Permit":
        """契约层测试用：构造未受信许可（无完整性凭证），仅用于要素校验逻辑测试。"""
        return cls(
            permit_id=permit_id,
            subject=subject,
            operation=operation,
            mode=mode,
            authorization=authorization,
            target=target,
            scope=scope,
            task_id=task_id,
            object_hash=object_hash,
            issued_at=issued_at or _utcnow(),
            expires_at=expires_at,
            max_uses=max_uses,
            issuer_ref="",
            integrity_tag="",
            _state=_PermitState(status=PermitStatus.ISSUED, uses_remaining=max_uses),
        )

    # ---- 内部工厂（仅受控签发器调用）----

    @classmethod
    def _signed(
        cls,
        *,
        permit_id: str,
        subject: str,
        operation: OperationKind,
        mode: str,
        authorization: str,
        target: str,
        scope: str,
        issuer_ref: str,
        integrity_tag: str,
        task_id: str | None = None,
        object_hash: str | None = None,
        issued_at: datetime | None = None,
        expires_at: datetime | None = None,
        max_uses: int = 1,
    ) -> "Permit":
        """由受控签发器内部生成带完整性凭证的许可。"""
        return cls(
            permit_id=permit_id,
            subject=subject,
            operation=operation,
            mode=mode,
            authorization=authorization,
            target=target,
            scope=scope,
            task_id=task_id,
            object_hash=object_hash,
            issued_at=issued_at or _utcnow(),
            expires_at=expires_at,
            max_uses=max_uses,
            issuer_ref=issuer_ref,
            integrity_tag=integrity_tag,
            _state=_PermitState(status=PermitStatus.ISSUED, uses_remaining=max_uses),
        )

    # ---- 凭证与完整性 ----

    def integrity_payload(self) -> str:
        """参与 HMAC 完整性计算的规范化权限快照（不含运行态字段）。"""
        parts = [
            self.permit_id,
            self.subject,
            self.operation.value,
            self.mode,
            self.authorization,
            self.target,
            self.scope,
            self.task_id or "",
            self.object_hash or "",
            self.issued_at.isoformat(),
            self.expires_at.isoformat() if self.expires_at else "",
            str(self.max_uses),
        ]
        return _FIELD_SEP.join(parts)

    def is_trusted(self) -> bool:
        """结构上是否由受控签发器签发（凭证非空）。

        真伪与完整性（HMAC 是否对得上、字段是否被篡改）由签发器 ``verify``
        用机内秘密复核；本方法只判断凭证是否存在，不能替代签发器复核。
        """
        return bool(self.issuer_ref) and bool(self.integrity_tag)

    # ---- 运行态访问 ----

    @property
    def status(self) -> PermitStatus:
        return self._state.status

    @property
    def uses_remaining(self) -> int:
        return self._state.uses_remaining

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
        if self._state.status is PermitStatus.REVOKED:
            raise errors.RevokedError(f"许可 {self.permit_id} 已撤销")
        if self._state.status is PermitStatus.CONSUMED:
            raise errors.PermitConsumedError(f"许可 {self.permit_id} 已消费")
        if self._state.status is PermitStatus.EXHAUSTED:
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
        if self._state.uses_remaining <= 0:
            raise errors.UsesExhaustedError(f"许可 {self.permit_id} 次数用尽")

    # ---- 消费 ----

    def consume(self, now: datetime) -> None:
        """实际执行时单次消费；校验通过后扣减次数，第二次使用即拒绝。

        check 与扣减在同一把锁内完成，避免并发竞态下重复消费。
        """
        with self._state.lock:
            self.check(
                operation=self.operation,
                target=self.target,
                subject=self.subject,
                mode=self.mode,
                authorization=self.authorization,
                object_hash=self.object_hash,
                now=now,
            )
            if self._state.uses_remaining <= 0:
                raise errors.ConcurrentReuseError(f"许可 {self.permit_id} 并发重复使用")
            self._state.uses_remaining -= 1
            if self._state.uses_remaining <= 0:
                self._state.status = (
                    PermitStatus.EXHAUSTED if self.max_uses > 1 else PermitStatus.CONSUMED
                )
            elif self._state.uses_remaining < self.max_uses:
                self._state.status = PermitStatus.ISSUED

    def mark_revoked(self) -> None:
        """由签发器在锁内置撤销态。"""
        with self._state.lock:
            self._state.status = PermitStatus.REVOKED


def compute_tag(secret: bytes, payload: str) -> str:
    """以机内秘密对规范化载荷计算 HMAC-SHA256 摘要（十六进制）。"""
    return hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()

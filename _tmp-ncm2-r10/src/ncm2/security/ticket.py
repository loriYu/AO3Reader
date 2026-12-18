"""单次执行凭证与受控装配凭证（M5b，r10 装配信任边界收口）。

统一入口在原子消费许可之后，为本次执行生成一张单次 ``ExecutionTicket``：
- 凭证绑定本次许可、操作类型、目标对象与入口身份；
- 适配器只接受来自合法入口、未被重复使用、操作类型一致的凭证；
- 凭证单次有效，适配器消费后再次出示即拒绝；业务层无法自行签出合法凭证。

适配器不再接收裸许可做可信判断：许可的要素复核与原子消费由入口闭环，
适配器只凭本次执行凭证证明"调用来自本次已通过入口校验并消费的合法执行"。

受控装配凭证 ``AssemblyCredential`` 与装配句柄 ``_AssemblyHandle``：
- 装配授权不再是可被外部 ``import`` 的模块级秘密常量；句柄由入口实例在内部
  创建并私有持有，凭证在入口内部装配闭环中构造，业务层经正常公开接口
  既拿不到句柄，也拿不到适配器实例与装配方法；
- 凭证封存入口身份与入口秘密，适配器通过其受控方法验签执行凭证；
- 执行凭证的签发是入口私有方法，本模块不导出通用签名函数。

Python 同进程安全边界（诚实标注，勿夸大）：
- 本模块目标是防止业务层经由**正常公开接口**绕过统一执行入口；
- 不承诺抵御拥有任意模块访问、任意代码执行或运行时内省能力的恶意代码
  （内省仍可触及内部符号）。不可共享的跨进程装配令牌、跨进程来源签名、
  调用栈来源校验归 04 专题。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import uuid
from dataclasses import dataclass, field

from . import errors
from .permit import OperationKind

_FIELD_SEP = ""


class _AssemblyHandle:
    """入口实例私有装配句柄：装配授权的载体，不外传、不公开导出。

    句柄与具体入口身份绑定；仅由 :class:`ProtectedOperationEntry` 在内部
    创建并随装配凭证下发给适配器。业务层正常接口无法取得该句柄，因而无法
    经公开途径构造合法装配凭证。
    """

    __slots__ = ("_entry_id",)

    def __init__(self, entry_id: str) -> None:
        self._entry_id = entry_id


class AssemblyCredential:
    """入口 → 适配器的受控装配凭证（封装入口身份与入口秘密）。

    构造必须持有入口内部创建的装配句柄；不提供可被普通调用方直接调用的
    工厂类方法，也不接受可导入的秘密常量作为装配授权。
    """

    __slots__ = ("entry_id", "_secret", "_handle")

    def __init__(
        self,
        entry_id: str,
        secret: bytes,
        *,
        handle: _AssemblyHandle,
    ) -> None:
        if not isinstance(handle, _AssemblyHandle) or handle._entry_id != entry_id:
            raise errors.AdapterNotAssembledError(
                "装配凭证非法：普通调用方不得自行装配适配器"
            )
        self.entry_id = entry_id
        self._secret = secret
        self._handle = handle

    def verify_ticket(self, ticket: "ExecutionTicket") -> bool:
        """由适配器持有的受控方法验签：归属本入口 + 完整未篡改。"""
        return ticket.verify(self.entry_id, self._secret)


@dataclass
class ExecutionTicket:
    """入口签发的单次执行凭证（快照不可变，使用态在内部容器）。"""

    ticket_id: str
    permit_id: str
    operation: OperationKind
    target: str
    entry_id: str
    entry_tag: str
    _used: bool = field(default=False, repr=False, compare=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)

    @classmethod
    def _signed(
        cls,
        *,
        permit_id: str,
        operation: OperationKind,
        target: str,
        entry_id: str,
        entry_tag: str,
        ticket_id: str | None = None,
    ) -> "ExecutionTicket":
        return cls(
            ticket_id=ticket_id or uuid.uuid4().hex,
            permit_id=permit_id,
            operation=operation,
            target=target,
            entry_id=entry_id,
            entry_tag=entry_tag,
        )

    def payload(self) -> str:
        return _FIELD_SEP.join(
            [self.ticket_id, self.permit_id, self.operation.value, self.target, self.entry_id]
        )

    def verify(self, entry_id: str, secret: bytes) -> bool:
        """校验凭证确由指定入口签发、完整性未被篡改。"""
        if self.entry_id != entry_id:
            return False
        expected = hmac.new(secret, self.payload().encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, self.entry_tag)

    @property
    def used(self) -> bool:
        return self._used

    def consume(self) -> None:
        """单次消费凭证；第二次出示即拒绝。"""
        with self._lock:
            if self._used:
                raise errors.TicketInvalidError("执行凭证已被使用，拒绝重复执行")
            self._used = True


def new_entry_secret() -> bytes:
    """生成入口装配 / 凭证签名所用的进程内随机秘密。"""
    return secrets.token_bytes(32)

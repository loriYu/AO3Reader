"""单次执行凭证与受控装配凭证（M5b，r8 定向加固）。

统一入口在原子消费许可之后，为本次执行生成一张单次 ``ExecutionTicket``：
- 凭证绑定本次许可、操作类型、目标对象与入口身份；
- 适配器只接受来自合法入口、未被重复使用、操作类型一致的凭证；
- 凭证单次有效，适配器消费后再次出示即拒绝；业务层无法自行签出合法凭证。

适配器不再接收裸许可做可信判断：许可的要素复核与原子消费由入口闭环，
适配器只凭本次执行凭证证明"调用来自本次已通过入口校验并消费的合法执行"。

受控装配凭证 ``AssemblyCredential``：
- 入口身份与入口秘密只封装在该受控类型内，适配器通过它提供的受保护方法
  验签执行凭证；普通调用方无法构造出合法装配凭证，也无法拿到入口秘密；
- 装配工厂令牌在模块导入时进程内随机生成，不对外导出；外部自构适配器后
  传不进合法凭证类型，不能经 ``_assemble`` 获得受保护操作能力；
- 执行凭证的签发是入口私有方法，本模块不导出通用签名函数。

诚实边界：以上 HMAC / 工厂令牌均为进程内凭证；不可共享的跨进程装配令牌、
跨进程来源签名、调用栈来源校验归 04 专题。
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

# 装配工厂令牌：模块导入时进程内随机生成，不对外导出。普通调用方无法凑齐
# 合法装配凭证的构造条件；这是进程内隔离，不替代 04 专题的跨进程强隔离。
_FACTORY_TOKEN = secrets.token_bytes(32)


class AssemblyCredential:
    """入口 → 适配器的受控装配凭证（封装入口身份与入口秘密）。

    只能由入口内部工厂 :meth:`_new` 生成。直接构造必须传入模块级工厂令牌
    （不导出），外部自构适配器调适配器装配方法时无法提供合法凭证类型。
    """

    __slots__ = ("entry_id", "_secret")

    def __init__(self, entry_id: str, secret: bytes, *, factory_token: bytes) -> None:
        if not hmac.compare_digest(factory_token, _FACTORY_TOKEN):
            raise errors.AdapterNotAssembledError(
                "装配凭证非法：普通调用方不得自行装配适配器"
            )
        self.entry_id = entry_id
        self._secret = secret

    @classmethod
    def _new(cls, entry_id: str, secret: bytes) -> "AssemblyCredential":
        """仅统一执行入口在内部装配时调用。"""
        return cls(entry_id, secret, factory_token=_FACTORY_TOKEN)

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

"""单次执行凭证与受控装配凭证（M5b，r11 装配凭证真实来源收口）。

统一入口在原子消费许可之后，为本次执行生成一张单次 ``ExecutionTicket``：
- 凭证绑定本次许可、操作类型、目标对象与入口身份；
- 适配器只接受来自合法入口、未被重复使用、操作类型一致的凭证；
- 凭证单次有效，适配器消费后再次出示即拒绝；业务层无法自行签出合法凭证。

适配器不再接收裸许可做可信判断：许可的要素复核与原子消费由入口闭环，
适配器只凭本次执行凭证证明"调用来自本次已通过入口校验并消费的合法执行"。

受控装配凭证 ``AssemblyCredential`` 与入口私有装配锚点：
- 装配授权不再是可被外部 ``import`` 的模块级秘密常量，也不再提供一个可被
  外部 ``import`` 后直接 ``__init__`` 构造的句柄类；锚点是入口实例在构造函数
  内创建的私有对象（``object()``），无可独立构造的类型、不导出、不可导入；
- 凭证在入口内部装配闭环中构造，封存入口身份、入口秘密与该入口私有锚点；
  适配器装配时比对凭证锚点与本适配器绑定的入口锚点为**同一对象引用**，
  外部自选 entry_id / secret / 自造锚点组合不出与入口锚点一致的凭证；
- 业务层经正常公开接口既拿不到锚点，也拿不到适配器实例与装配方法；
- 执行凭证的签发是入口私有方法，本模块不导出通用签名函数。

Python 同进程安全边界（诚实标注，勿夸大）：
- 本模块目标是防止业务层经由**正常公开接口**及可直接调用的常规内部构造路径
  绕过统一执行入口；
- 不承诺抵御拥有任意模块访问、任意代码执行或运行时内省能力的恶意代码
  （内省仍可触及内部符号、直接改写实例属性）。不可共享的跨进程装配令牌、
  跨进程来源签名、调用栈来源校验、模块依赖边界强制校验归 04 专题。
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

_FIELD_SEP = ""


class AssemblyCredential:
    """入口 → 适配器的受控装配凭证（封装入口身份、秘密与入口私有锚点）。

    合法创建只能在 :class:`ProtectedOperationEntry` 内部装配闭环中完成：
    凭证绑定入口实例私有锚点（入口构造函数内创建的局部对象，不导出、不可导入、
    无对应可独立构造的类型）。不提供可被普通调用方直接调用的工厂类方法，
    也不接受可导入的秘密常量作为装配授权。

    注意：纯 Python 无法阻止外部调用 ``__init__`` 生成一个实例；实例能否被
    适配器接受，取决于其锚点引用是否与适配器绑定的同一入口锚点一致——该
    比对在适配器侧完成，凭证自身不据此自证合法。
    """

    __slots__ = ("entry_id", "_secret", "_anchor")

    def __init__(
        self,
        *,
        entry_id: str,
        secret: bytes,
        anchor: object,
    ) -> None:
        self.entry_id = entry_id
        self._secret = secret
        self._anchor = anchor

    @property
    def anchor(self) -> object:
        """适配器装配内部使用：取回凭证绑定的入口私有锚点。"""
        return self._anchor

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

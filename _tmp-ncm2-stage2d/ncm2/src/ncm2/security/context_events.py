"""进程内上下文撤销 / 变更事件订阅通道（批次 D-β）。

## 定位与边界

- 本通道是**单实例进程内内存事件总线**：同步分发，只在当前进程内可达；**不是**
  跨进程 / 跨机器事件系统，也不替代生产权威状态来源。跨进程线性化、多端授权同步、
  跨进程悬挂回收沿用 UV-7 挂账，不在本轮宣称已验收。
- 事件只是**通知**：提醒订阅者“上下文可能已变化，应重新读取权威状态”。事件通知
  **不能代替**执行前重新读取权威上下文（``ModeRegistry.snapshot()``）与许可复核
  （``GrantService.verify()``）；执行路径的放行判定仍以当场权威核验为准，订阅者
  本地缓存的旧上下文不得用于放行。
- 事件载荷只含白名单字段：事件类型、版本代际、主体标识、模式、授权等级、时间戳；
  **不含**许可凭证、HMAC / 完整性标签、对象摘要、目标盘 / 路径、任务参数等敏感信息。

## 事件类型

| 常量 | 含义 | 发布方 |
| --- | --- | --- |
| ``MODE_CHANGED`` | 运行模式发生变化（home / office） | ``ModeRegistry`` 切换成功后 |
| ``AUTHORIZATION_CHANGED`` | 授权范围等级发生变化（ro / rw） | ``ModeRegistry`` 切换成功后 |
| ``GRANT_REVOKED`` | 授权被撤销（终态） | ``GrantService.revoke`` |

## 生命周期与异常

- ``subscribe`` 返回 :class:`Subscription`；``unsubscribe`` / 关闭后该订阅者不再
  收到事件。
- 多订阅者独立分发：单个订阅者处理抛异常被隔离记录，不静默阻断其他订阅者接收。
- 订阅者处理异常不会、也不能把旧授权恢复为有效；授权有效状态只由授权服务状态机
  与当场核验决定。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

#: 运行模式变化事件。
MODE_CHANGED = "mode_changed"
#: 授权范围等级变化事件。
AUTHORIZATION_CHANGED = "authorization_changed"
#: 授权撤销事件。
GRANT_REVOKED = "grant_revoked"

#: 全部合法事件类型（供订阅过滤与校验）。
ALL_EVENT_KINDS: frozenset[str] = frozenset({
    MODE_CHANGED,
    AUTHORIZATION_CHANGED,
    GRANT_REVOKED,
})

#: 事件载荷允许的字段名（隐私白名单；除此之外的敏感字段不得进入事件）。
EVENT_PAYLOAD_FIELDS: frozenset[str] = frozenset({
    "kind", "version", "subject", "mode", "authorization", "grant_id", "issued_at",
})

EventHandler = Callable[["ContextEvent"], None]


@dataclass(frozen=True)
class ContextEvent:
    """一条不可变上下文变更 / 撤销事件（白名单载荷）。

    Attributes
    ----------
    kind:
        事件类型，见 ``MODE_CHANGED`` / ``AUTHORIZATION_CHANGED`` / ``GRANT_REVOKED``。
    version:
        与事件对应的权威状态代际（模式事件取 ``mode_version``；授权撤销事件无
        数字代际，记 0）。订阅者应据此丢弃旧版本事件，避免旧状态覆盖新状态。
    subject:
        主体标识：模式 / 范围事件记 ``"mode"`` / ``"authorization"``；撤销事件记
        被撤销授权的 ``grant_id``。
    mode:
        事件对应的新模式（模式 / 范围事件携带；撤销事件为空串）。
    authorization:
        事件对应的新授权等级（模式 / 范围事件携带；撤销事件为空串）。
    grant_id:
        被撤销授权标识（仅撤销事件携带；其余为空串）。
    issued_at:
        事件在本进程内的单调时间戳（``time.monotonic()``），仅用于本地时序观察，
        不构成跨进程顺序保证。
    """

    kind: str
    version: int
    subject: str
    mode: str = ""
    authorization: str = ""
    grant_id: str = ""
    issued_at: float = field(default_factory=time.monotonic)


class Subscription:
    """一条订阅句柄；取消订阅后不再接收事件，可幂等关闭。"""

    def __init__(self, bus: "ContextEventBus", token: int) -> None:
        self._bus = bus
        self._token = token
        self._active = True

    @property
    def active(self) -> bool:
        """订阅是否仍有效。"""
        return self._active

    @property
    def token(self) -> int:
        """内部订阅标识。"""
        return self._token

    def unsubscribe(self) -> None:
        """取消订阅；幂等，重复调用不报错。"""
        if self._active:
            self._bus.unsubscribe(self)
            self._active = False

    def close(self) -> None:
        """别名 :meth:`unsubscribe`，便于上下文管理。"""
        self.unsubscribe()

    def __enter__(self) -> "Subscription":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.unsubscribe()


class ContextEventBus:
    """进程内同步事件总线（线程安全，单实例边界）。

    分发时先在锁内快照当前匹配订阅者，再在锁外逐个调用；单个订阅者异常被隔离
    记录，不影响其余订阅者。
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handlers: dict[int, tuple[EventHandler, Optional[frozenset[str]]]] = {}
        self._next_token = 0
        self._handler_errors: list[dict[str, object]] = []

    def subscribe(
        self,
        handler: EventHandler,
        *,
        kinds: Optional[Sequence[str]] = None,
    ) -> Subscription:
        """注册订阅者。

        Parameters
        ----------
        handler:
            事件回调；接收一条 :class:`ContextEvent`。
        kinds:
            可选事件类型过滤；``None`` 表示订阅全部类型。
        """
        kind_filter = frozenset(kinds) if kinds is not None else None
        if kind_filter is not None and not kind_filter <= ALL_EVENT_KINDS:
            unknown = kind_filter - ALL_EVENT_KINDS
            raise ValueError(f"未知事件类型: {sorted(unknown)}")
        with self._lock:
            token = self._next_token
            self._next_token += 1
            self._handlers[token] = (handler, kind_filter)
        return Subscription(self, token)

    def unsubscribe(self, subscription: Subscription) -> None:
        """按句柄取消订阅；句柄失效后忽略。"""
        with self._lock:
            self._handlers.pop(subscription.token, None)

    def subscriber_count(self) -> int:
        """当前有效订阅者数量（观测用）。"""
        with self._lock:
            return len(self._handlers)

    def recent_handler_errors(self) -> list[dict[str, object]]:
        """订阅者处理异常的最近记录（观测 / 测试用；不含敏感载荷）。"""
        with self._lock:
            return list(self._handler_errors)

    def publish(self, event: ContextEvent) -> None:
        """同步分发一条事件。

        - 无订阅者时安全返回；
        - 单个订阅者抛异常被记录并跳过，其余订阅者照常收到事件；
        - 不在本方法内变更任何授权 / 上下文状态。
        """
        with self._lock:
            pending: list[EventHandler] = []
            for _token, (handler, kind_filter) in self._handlers.items():
                if kind_filter is None or event.kind in kind_filter:
                    pending.append(handler)
        for handler in pending:
            try:
                handler(event)
            except Exception as exc:  # noqa: BLE001 - 订阅者异常必须隔离，不阻断他人
                with self._lock:
                    self._handler_errors.append({
                        "kind": event.kind,
                        "error_type": exc.__class__.__name__,
                    })

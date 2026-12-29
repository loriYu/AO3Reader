"""进程内模式状态源与版本栅栏（D6-B · B-1，R4-2 / §4.2）。

本模块是 D6-B 模式切换与动作启动的**唯一进程内定序机制**：

- 模式 / 授权等级 / 模式版本号在同一把进程内锁的同步边界内原子更新；外部读取
  只能读到「旧版本旧模式」或「新版本新模式」，不存在新旧 mode 与旧 / 新版本
  错配的中间组合（R4-2）。
- 动作启动资格在同一份锁内取值并与版本号绑定；持旧版本快照的任务不得在新模式
  生效后取得新的启动资格、不得分发新的副作用动作。
- D7 批次 D · D-1：生产形态经 :class:`ModeStateStore` 本地权威持久化来源加载，
  启动时从权威表恢复模式 / 授权 / 代际；权威来源缺失、损坏或不可读时构造保守
  不可用态（``available=False``），不回落 office/rw、home/rw 等宽松默认值。
  无后端注入的构造形态仅供隔离测试显式使用，不作为生产回退路径。

线程边界：本注册表的锁只覆盖「快照取值 + 版本核对 + 资格登记 + 权威落盘」这一小段
临界区；跨进程 / 跨机器分布式并发定序不在本轮。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from .context_provider import ContextSnapshot, normalize_authorization, normalize_mode
from .context_events import (
    AUTHORIZATION_CHANGED,
    ContextEvent,
    MODE_CHANGED,
)


@dataclass(frozen=True)
class SwitchResult:
    """一次模式切换的前后不可变快照（B-4 分类与 MODE_SWITCH 事件依据）。

    ``before`` / ``after`` 均为同一注册表锁内取到的不可变快照；``after`` 携带
    切换后递增的 ``mode_version``。
    """

    before: ContextSnapshot
    after: ContextSnapshot

    @property
    def version(self) -> int:
        """切换后生效的模式版本号（= after.mode_version）。"""
        return self.after.mode_version


class ModeRegistry:
    """进程内模式状态源 + 版本栅栏，生产形态绑定本地权威持久化后端。

    Parameters
    ----------
    mode:
        初始模式规范值（``home`` / ``office``）；非法值在快照中归一化为空串，
        由上层闸门 / 入口按保守拒绝处理，注册表不在此处静默降级到放开模式。
    authorization:
        初始授权等级（``ro`` / ``rw``）；未知等级保守归一化为 ``ro``。
    available:
        上下文是否可用；置 False 后一律按上下文不可用保守拒绝。
    store:
        本地权威状态后端（``ModeStateStore``）。生产形态注入；注入后切换先把
        新模式 / 授权 / 代际落盘成功，再更新内存；落盘失败保持旧快照，不错配。
        未注入为隔离测试内存形态，不构成生产回退路径。
    mode_version:
        恢复的初始模式代际（生产从权威表恢复；隔离形态默认 0）。
    bus:
        可选进程内事件总线（D-β）；注入后切换成功按变化类型发布通知事件。
        总线只做通知，不参与状态定序，也不替代执行前权威复核。未注入时保持
        既有无事件行为。
    """

    def __init__(
        self,
        mode: str = "home",
        authorization: str = "rw",
        *,
        available: bool = True,
        store: object | None = None,
        mode_version: int = 0,
        bus: object | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._mode = mode
        self._authorization = normalize_authorization(authorization)
        self._available = available
        # 模式版本号：每次切换在同一同步边界内随 mode 原子递增（R4-2）。
        self._mode_version = (
            mode_version if isinstance(mode_version, int) and mode_version >= 0 else 0
        )
        self._store = store
        self._bus = bus

    @classmethod
    def from_store(cls, store: object, bus: object | None = None) -> "ModeRegistry":
        """从本地权威持久化后端加载生产注册表。

        - 权威记录缺失：返回保守不可用注册表（``available=False``），不写入
          宽松默认模式 / 授权；后续显式切换成功后才建立权威记录。
        - 权威记录损坏 / 不可读：``store.load()`` 抛 ``SecurityContextUnavailableError``，
          向上传播，装配 fail-closed，不构造可放行的可用注册表。
        """
        state = store.load()
        if state is None:
            return cls(None, "", available=False, store=store, mode_version=0, bus=bus)
        return cls(
            state.mode, state.authorization, available=True,
            store=store, mode_version=state.mode_version, bus=bus,
        )

    # ---- 快照读取（唯一取值入口）----

    def snapshot(self) -> ContextSnapshot:
        """返回当前不可变快照；mode / authorization / version 来自同一份锁内取值。"""
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> ContextSnapshot:
        """锁内构造快照；调用方必须已持有 ``self._lock``。"""
        normalized = normalize_mode(self._mode)
        return ContextSnapshot(
            mode=normalized.value if normalized is not None else "",
            authorization=self._authorization,
            available=self._available,
            raw_mode=self._mode,
            mode_version=self._mode_version,
        )

    @property
    def lock(self) -> threading.RLock:
        """共享定序锁：模式切换与动作启动资格登记竞争同一把锁（R4-2 线性化点）。"""
        return self._lock

    def current_version(self) -> int:
        """返回当前模式版本号（与 snapshot 同一份锁内取值口径）。"""
        with self._lock:
            return self._mode_version

    def is_available(self) -> bool:
        with self._lock:
            return self._available

    def set_available(self, available: bool) -> None:
        """标记上下文可用性；置 False 后一律保守拒绝（不递增版本号）。"""
        with self._lock:
            self._available = available

    # ---- 模式切换（原子更新 + 版本递增 + 权威落盘）----

    def switch_to(self, mode: str, authorization: str) -> SwitchResult:
        """在同一同步边界内原子更新模式 / 授权并递增版本号。

        有权威后端时：先把新模式 / 授权 / 新代际落盘成功，再更新内存；落盘失败
        则保持旧模式 / 旧版本快照并向上抛错，不留下新旧错配。非法模式（既非 home
        也非 office）拒绝切换，抛 ``ValueError``；注册表不把非法模式静默当作放开模式。
        """
        normalized = normalize_mode(mode)
        if normalized is None:
            raise ValueError(f"运行模式无法识别，拒绝切换: {mode!r}")
        auth = normalize_authorization(authorization)

        with self._lock:
            before = self._snapshot_locked()
            new_version = self._mode_version + 1
            if self._store is not None:
                # 权威落盘先于内存提交；失败抛错时下方内存写入不执行，旧快照保持。
                self._store.persist(normalized.value, auth, new_version)
            self._mode_version = new_version
            self._mode = normalized.value
            self._authorization = auth
            # 权威状态已成功落盘（含首次缺失后建立权威记录）：上下文转为可用；
            # 隔离形态（无后端）沿用既有内存口径。
            self._available = True
            after = self._snapshot_locked()
        self._publish_switch_events(before, after)
        return SwitchResult(before=before, after=after)

    def _publish_switch_events(
        self, before: ContextSnapshot, after: ContextSnapshot
    ) -> None:
        """切换成功后在锁外发布通知事件；总线为 None 或发布失败均不回滚状态。

        事件只提示上下文已变化，订阅者须重新读取权威快照；本方法不修改任何状态。
        """
        if self._bus is None:
            return
        version = after.mode_version
        if before.mode != after.mode:
            self._bus.publish(ContextEvent(
                kind=MODE_CHANGED, version=version, subject="mode",
                mode=after.mode, authorization=after.authorization,
            ))
        if before.authorization != after.authorization:
            self._bus.publish(ContextEvent(
                kind=AUTHORIZATION_CHANGED, version=version, subject="authorization",
                mode=after.mode, authorization=after.authorization,
            ))

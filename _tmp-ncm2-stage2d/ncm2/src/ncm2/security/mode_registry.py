"""进程内模式状态源与版本栅栏（D6-B · B-1，R4-2 / §4.2）。

本模块是 D6-B 模式切换与动作启动的**唯一进程内定序机制**：

- 模式 / 授权等级 / 模式版本号在同一把进程内锁的同步边界内原子更新；外部读取
  只能读到「旧版本旧模式」或「新版本新模式」，不存在新旧 mode 与旧 / 新版本
  错配的中间组合（R4-2）。
- 动作启动资格在同一份锁内取值并与版本号绑定；持旧版本快照的任务不得在新模式
  生效后取得新的启动资格、不得分发新的副作用动作。
- 本实现为隔离环境内存实现：不做模式持久化、不做多端同步、不跨进程 / 跨机器
  分布式定序（挂账项 1 生产统一上下文提供者、挂账项 4 分布式并发不在本轮）。

线程边界：本注册表的锁只覆盖「快照取值 + 版本核对 + 资格登记」这一小段临界区，
不要求全程持有全局锁；跨进程 / 跨机器竞争不纳入本轮。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from .context_provider import ContextSnapshot, normalize_authorization, normalize_mode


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
    """进程内模式状态源 + 版本栅栏。

    Parameters
    ----------
    mode:
        初始模式规范值（``home`` / ``office``）；非法值在快照中归一化为空串，
        由上层闸门 / 入口按保守拒绝处理，注册表不在此处静默降级到放开模式。
    authorization:
        初始授权等级（``ro`` / ``rw``）；未知等级保守归一化为 ``ro``。
    available:
        上下文是否可用；置 False 后一律按上下文不可用保守拒绝。
    """

    def __init__(
        self,
        mode: str = "home",
        authorization: str = "rw",
        *,
        available: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._mode = mode
        self._authorization = normalize_authorization(authorization)
        self._available = available
        # 模式版本号：每次切换在同一同步边界内随 mode 原子递增（R4-2）。
        self._mode_version = 0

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

    # ---- 模式切换（原子更新 + 版本递增）----

    def switch_to(self, mode: str, authorization: str) -> SwitchResult:
        """在同一同步边界内原子更新模式 / 授权并递增版本号。

        返回切换前后快照。非法模式（既非 home 也非 office）拒绝切换，抛
        ``ValueError``；注册表不把非法模式静默当作放开模式。
        """
        normalized = normalize_mode(mode)
        if normalized is None:
            raise ValueError(f"运行模式无法识别，拒绝切换: {mode!r}")
        auth = normalize_authorization(authorization)

        with self._lock:
            before = self._snapshot_locked()
            self._mode_version += 1
            self._mode = normalized.value
            self._authorization = auth
            after = self._snapshot_locked()
        return SwitchResult(before=before, after=after)

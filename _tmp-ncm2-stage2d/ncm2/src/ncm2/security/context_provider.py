"""上下文提供者契约与本地模式状态源（批次 D · D2）。

承接 D5 设计稿 §6.2：
- ``ContextProvider.snapshot()`` 返回当前权限上下文快照（模式 / 授权等级 / 可用性）；
- 提供者抛任意异常 / 不可用 → 上层闸门按上下文不可用保守拒绝；
- 上下文每次读取当前值，不缓存启动快照（沿用既有 ``SecurityContext.current()``
  口径）；本模块 ``LocalModeProvider`` 为隔离环境内存实现，生产权威持久化来源见
  ``mode_state_store.py``，跨端防篡改 / 多端同步归后续阶段（§8.6）。

兼容说明：
- 既有 ``SecurityContext`` 仍接受旧版自由字符串模式（``local`` / ``office`` /
  ``cloud``）与 ``(mode, authorization)`` 二元组 provider 回调；本模块新增的
  ``ContextSnapshot`` 是规范快照形态，二者通过 ``sec_context`` 增量桥接，不破坏
  既有 M5b 签发器 / 入口契约。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Protocol, Optional

from .policy import Mode

# 授权等级：与既有 sec_context 口径一致（ro < rw）。
_AUTH_LEVELS = {"ro": 0, "rw": 1}


def normalize_mode(raw: str | None) -> Optional[Mode]:
    """把原始模式串归一化为规范枚举；非 OFFICE / HOME 一律返回 ``None``（保守拒绝）。

    旧版自由字符串（``local`` / ``cloud`` 等）不属于本批规范模式，闸门层遇到
    无法归一化的模式按上下文不可用 / 未知模式拒绝，不默认落到放开的 HOME。
    """
    if raw is None:
        return None
    normalized = raw.strip().lower()
    if normalized == Mode.OFFICE.value:
        return Mode.OFFICE
    if normalized == Mode.HOME.value:
        return Mode.HOME
    return None


def normalize_authorization(raw: str | None) -> str:
    """归一化授权等级；未知等级保守视为最低 ``ro``。"""
    if raw is None:
        return "ro"
    return raw.strip().lower() if raw.strip().lower() in _AUTH_LEVELS else "ro"


@dataclass(frozen=True)
class ContextSnapshot:
    """当前权限上下文的不可变快照。

    Attributes
    ----------
    mode:
        规范模式 ``office`` / ``home``；无法归一化时为空串。
    authorization:
        授权等级 ``ro`` / ``rw``。
    available:
        上下文是否可用；False 表示上下文缺失 / 异常，执行一律保守拒绝。
    raw_mode:
        提供者返回的原始模式串（调试 / 兼容留痕，不参与放行判定）。
    mode_version:
        当前模式版本号（R4-2）：模式切换在同一同步边界内原子更新 mode 并递增
        版本；启动资格在同一边界内核对该版本。快照不可变，读取时不与后续
        切换交错。
    """

    mode: str
    authorization: str
    available: bool
    raw_mode: str = ""
    mode_version: int = 0

    @property
    def normalized_mode(self) -> Optional[Mode]:
        """归一化后的模式枚举；不可识别返回 ``None``。"""
        return normalize_mode(self.mode)

    @property
    def is_available(self) -> bool:
        """快照是否可用（上下文存在且未被标记不可用）。"""
        return self.available


class ContextProvider(Protocol):
    """上下文提供者契约：由 AppContext 装配注入，返回当前快照。"""

    def snapshot(self) -> ContextSnapshot: ...


class LocalModeProvider:
    """内存模式状态源（隔离环境实现，线程安全）。

    与既有 ``SecurityContext`` 的内存快照口径一致：模式 / 授权来自内存，可经
    ``set_current`` 切换；提供者异常或被标记不可用时，``snapshot`` 收敛为
    ``available=False``，由上层闸门保守拒绝，而不是抛出后被误当放行。
    """

    def __init__(
        self,
        mode: str = Mode.HOME.value,
        authorization: str = "rw",
        *,
        available: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._mode = mode
        # 授权等级原样保留；合法性由闸门按严格口径判定（非法 / 空等级拒绝），
        # 不在提供者层静默降级为 ro，避免等级缺失被当成只读放行写动作。
        self._authorization = authorization.strip().lower()
        self._available = available
        # 模式版本号（R4-2）：每次切换在同一同步边界内随 mode 原子递增；外部
        # 不可读到新旧 mode 与旧 / 新版本错配的中间组合。
        self._mode_version = 0

    def set_current(self, mode: str, authorization: str) -> None:
        """切换当前模式 / 授权等级（隔离测试与运行时重载使用）。

        mode 与版本号在同一锁内原子更新：先递增版本再落新模式，外部快照要么
        读到旧版本旧模式，要么读到新版本新模式，不出现错配中间态。
        """
        with self._lock:
            self._mode_version += 1
            self._mode = mode
            self._authorization = authorization.strip().lower()

    def set_available(self, available: bool) -> None:
        """标记上下文可用性；置 False 后一律保守拒绝。"""
        with self._lock:
            self._available = available

    def current_version(self) -> int:
        """返回当前模式版本号（与 snapshot 同一份锁内取值口径）。"""
        with self._lock:
            return self._mode_version

    def snapshot(self) -> ContextSnapshot:
        """返回当前快照；内部异常收敛为不可用快照，不向闸门层抛异常。"""
        with self._lock:
            mode = self._mode
            auth = self._authorization
            available = self._available
            version = self._mode_version
        normalized = normalize_mode(mode)
        mode_value = normalized.value if normalized is not None else ""
        return ContextSnapshot(
            mode=mode_value,
            authorization=auth,
            available=available,
            raw_mode=mode,
            mode_version=version,
        )

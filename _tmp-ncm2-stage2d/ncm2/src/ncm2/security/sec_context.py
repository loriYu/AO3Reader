"""当前运行安全上下文（M5b 复审加固，P1-1；r8 明确生产接入边界）。

执行入口不再从许可自身字段读取"当前模式 / 授权范围"作为校验输入，而是从
独立的当前安全上下文读取实际运行模式与授权范围，再与许可绑定快照独立核对：

- 上下文不可获取、提供者抛异常或状态不确定时，按保守策略默认拒绝受保护操作；
- 授权范围按等级覆盖：``ro`` < ``rw``；当前授权等级必须不低于许可要求等级；
- 许可签发时同样从本上下文取模式 / 授权，调用方不能在签发处扩大范围；
- 上下文每次读取都是当前值，签发器 / 入口不永久缓存启动时的模式 / 授权快照；
  模式或授权发生变化后，绑定旧快照的许可在要素复核时即被拒绝。

生产接入口径（D7 批次 D · D-1）：
- 生产上下文由装配注入的 ``ModeRegistry`` 承载，注册表经本地权威持久化来源
  （``ModeStateStore``）加载模式 / 授权等级 / 模式代际；绑定注册表后
  ``current()`` / ``snapshot()`` 一律取注册表当前快照，调用方不能经构造参数 /
  ``provider`` 回调伪造模式或授权。
- 权威来源缺失、损坏或不可读时注册表为保守不可用态；``provider`` 抛异常或
  不可用时一律保守拒绝。
- 边界：本地单进程权威状态已落地；跨进程 / 跨机器多端授权同步与分布式并发
  定序仍不在本轮（沿用既有挂账），不在此宣称多端联动已验收。
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from . import errors
from .context_provider import (
    ContextSnapshot,
    normalize_mode,
)

# 授权等级：数字越大权限越高。未知等级保守视为最低（不覆盖任何更高要求）。
_AUTH_LEVELS = {"ro": 0, "rw": 1}


def _level(scope: str) -> int:
    return _AUTH_LEVELS.get(scope, -1)


class SecurityContext:
    """独立的当前运行模式与授权范围上下文。

    Parameters
    ----------
    mode:
        当前运行模式快照（如 ``local`` / ``home`` / ``office``）。
    authorization:
        当前授权范围（``ro`` / ``rw``）。
    available:
        上下文是否可用；置 False 表示上下文缺失，执行一律保守拒绝。
    provider:
        可选回调，返回 ``(mode, authorization)``；用于外部可切换的运行环境。
        回调抛任意异常都会被收敛为上下文不可用。
    """

    def __init__(
        self,
        mode: str,
        authorization: str,
        *,
        available: bool = True,
        provider: Optional[Callable[[], tuple[str, str]]] = None,
        registry: Any = None,
    ) -> None:
        self._mode = mode
        self._authorization = authorization
        self._available = available
        self._provider = provider
        # D 批次 D-1：生产唯一可信上下文来源为装配注入的 ``ModeRegistry`` 实例；
        # 绑定后 ``current()`` / ``snapshot()`` 一律从注册表当前快照取值，调用方
        # 不能再经构造参数 / provider 回调伪造模式或授权。注册表未绑定（``None``）
        # 时保留既有隔离测试二元组 / provider 兼容口径，不作为生产回退路径。
        self._registry = registry

    def set_available(self, available: bool) -> None:
        """切换上下文可用性；置 False 后执行一律保守拒绝。"""
        self._available = available

    def set_current(self, mode: str, authorization: str) -> None:
        """切换当前模式 / 授权范围（隔离测试与运行时重载使用）。"""
        self._mode = mode
        self._authorization = authorization

    def current(self) -> tuple[str, str]:
        """返回当前 ``(模式, 授权范围)``；不可用 / 异常即抛拒绝错误。

        绑定生产注册表时以注册表当前快照为唯一来源；注册表不可用 / 快照异常
        按上下文不可用保守拒绝，不回退到构造时的固定二元组。
        """
        if self._registry is not None:
            try:
                snap = self._registry.snapshot()
            except Exception as exc:  # noqa: BLE001 - 注册表异常收敛为不可用
                raise errors.SecurityContextUnavailableError(
                    f"安全上下文注册表异常: {exc}"
                ) from exc
            if not snap.is_available:
                raise errors.SecurityContextUnavailableError("当前安全上下文不可用")
            return snap.mode, snap.authorization
        if not self._available:
            raise errors.SecurityContextUnavailableError("当前安全上下文不可用")
        if self._provider is not None:
            try:
                mode, authorization = self._provider()
            except Exception as exc:  # noqa: BLE001 - 提供者异常按上下文不可用保守拒绝
                raise errors.SecurityContextUnavailableError(
                    f"安全上下文提供者异常: {exc}"
                ) from exc
            return mode, authorization
        return self._mode, self._authorization

    def covers(self, required_authorization: str, current_authorization: str) -> bool:
        """当前授权范围是否覆盖许可要求的授权等级。

        ``current_authorization`` 必须来自本次执行读取的同一份上下文快照；
        本方法不再调用 provider / ``current()`` 二次读取，避免模式与授权落在
        不同时间点的快照上。
        """
        return _level(current_authorization) >= _level(required_authorization)

    # ---- 批次 D · D2 规范快照桥接（增量，不改变既有 current() 二元组契约）----

    def snapshot(self) -> ContextSnapshot:
        """返回规范上下文快照（批次 D 策略闸门使用）。

        绑定生产注册表时直接透传注册表不可变快照（含 ``mode_version`` 代际）；
        未绑定注册表时按既有二元组桥接，版本号记 0。上下文不可用 / 提供者异常
        返回 ``available=False`` 的不可用快照，由闸门保守拒绝。
        """
        if self._registry is not None:
            try:
                return self._registry.snapshot()
            except Exception:  # noqa: BLE001 - 注册表异常收敛为不可用快照
                return ContextSnapshot(
                    mode="", authorization="ro", available=False, raw_mode=""
                )
        try:
            mode, authorization = self.current()
        except errors.SecurityContextUnavailableError:
            return ContextSnapshot(
                mode="", authorization="ro", available=False, raw_mode=""
            )
        normalized = normalize_mode(mode)
        auth_value = (authorization or "").strip().lower()
        return ContextSnapshot(
            mode=normalized.value if normalized is not None else "",
            authorization=auth_value,
            available=True,
            raw_mode=mode,
        )

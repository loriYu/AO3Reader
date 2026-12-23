"""权威本地模式状态持久化后端（D7 批次 D · D-1）。

从隔离 SQLite 单行表 ``mode_state`` 加载 / 落盘当前权威模式状态，作为
``ModeRegistry`` 的本地可信来源：

- :meth:`load` 无记录返回 ``None``（来源缺失，由注册表构造保守不可用态，
  **不**回落 office/rw、home/rw 等宽松默认值）；读取异常、字段损坏、授权等级
  非法或模式代际缺失 / 非负整数不一致时，抛 :class:`SecurityContextUnavailableError`
  （fail-closed）。
- :meth:`persist` 在同一短事务内 upsert 单行；失败抛错，由注册表回滚内存，
  不留下新旧模式 / 版本错配的中间态。

边界：本后端只承载本地单进程权威状态；跨进程 / 跨机器分布式并发定序不在本轮。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from . import errors
from .context_provider import normalize_authorization, normalize_mode

# 单行固定主键：权威模式状态只保留当前一条。
_STATE_KEY = "current"


@dataclass(frozen=True)
class PersistedModeState:
    """从权威表恢复的不可变模式状态。"""

    mode: str
    authorization: str
    mode_version: int


def _validate(mode: str, authorization: str, mode_version: Any) -> tuple[str, str, int]:
    """校验并归一化权威状态；非法即 fail-closed 抛不可用错误。"""
    mode_enum = normalize_mode(mode)
    if mode_enum is None:
        raise errors.SecurityContextUnavailableError(
            f"权威模式状态损坏：模式无法识别: {mode!r}"
        )
    raw_auth = (authorization or "").strip().lower()
    auth = normalize_authorization(raw_auth)
    if raw_auth != auth:
        # 未知 / 空授权等级被归一化降级：视为损坏，fail-closed，不静默降级为 ro。
        raise errors.SecurityContextUnavailableError(
            f"权威模式状态损坏：授权等级无法识别: {authorization!r}"
        )
    if not isinstance(mode_version, int) or isinstance(mode_version, bool) or mode_version < 0:
        raise errors.SecurityContextUnavailableError(
            f"权威模式状态损坏：模式代际非法: {mode_version!r}"
        )
    return mode_enum.value, auth, mode_version


class ModeStateStore:
    """``mode_state`` 单行权威状态的读写后端（隔离库，短事务）。"""

    def __init__(self, database: Any) -> None:
        self._db = database

    def load(self) -> Optional[PersistedModeState]:
        """读取权威状态；缺失返回 ``None``，不可读 / 损坏抛不可用错误。"""
        from ..library import orm as _orm

        try:
            with self._db.session() as s:
                row = s.get(_orm.ModeStateRow, _STATE_KEY)
        except Exception as exc:  # noqa: BLE001 - 读取异常收敛为不可用
            raise errors.SecurityContextUnavailableError(
                f"权威模式状态不可读: {exc}"
            ) from exc
        if row is None:
            return None
        mode, auth, version = _validate(row.mode, row.authorization, row.mode_version)
        return PersistedModeState(mode=mode, authorization=auth, mode_version=version)

    def persist(self, mode: str, authorization: str, mode_version: Any) -> None:
        """同一短事务 upsert 当前权威状态；失败抛不可用错误，不留错配。"""
        from ..library import orm as _orm

        mode_value, auth, version = _validate(mode, authorization, mode_version)
        now = datetime.now()
        try:
            with self._db.session() as s:
                row = s.get(_orm.ModeStateRow, _STATE_KEY)
                if row is None:
                    s.add(_orm.ModeStateRow(
                        key=_STATE_KEY, mode=mode_value, authorization=auth,
                        mode_version=version, updated_at=now,
                    ))
                else:
                    row.mode = mode_value
                    row.authorization = auth
                    row.mode_version = version
                    row.updated_at = now
        except Exception as exc:  # noqa: BLE001 - 落盘异常向上抛，由注册表回滚
            raise errors.SecurityContextUnavailableError(
                f"权威模式状态落盘失败: {exc}"
            ) from exc

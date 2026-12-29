"""生产权威模式 / 授权状态来源边界（批次 D · D-δ）。

本模块固定**权威上下文来源**的契约与统一严格校验口径：

- 生产 HOME/OFFICE 模式、授权等级、模式代际的唯一可信取值来自装配注入的
  ``ModeRegistry``，注册表再经 :class:`ModeSource` 后端加载 / 落盘；UI 选择、
  本地内存缓存、事件载荷、构造默认值都不能伪装成生产权威状态。
- 任何权威来源（当前为本地隔离 SQLite ``ModeStateStore``；未来设备 / 系统 /
  受控标识来源）读到的状态都必须经 :func:`validate_authoritative_state` 同一套
  严格校验：模式无法识别、授权等级非法、代际缺失 / 非负整数不一致一律
  fail-closed 抛 :class:`SecurityContextUnavailableError`，不在来源层静默降级
  为宽松默认。
- 来源缺失返回 ``None``（由注册表构造保守不可用态）；读取异常由来源实现
  收敛为不可用错误，不把异常状态当作放行。

边界：本批只接通本地隔离持久化后端；真实设备 / 系统 / 受控标识来源的端到端
可信链仍未接入（沿用挂账① / UV-10 残余项），跨进程 / 跨机器并发线性化仍属
UV-7，不在本批宣称解决。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Protocol

from . import errors
from .context_provider import normalize_authorization, normalize_mode


@dataclass(frozen=True)
class PersistedModeState:
    """从权威后端恢复的不可变模式状态。"""

    mode: str
    authorization: str
    mode_version: int


def validate_authoritative_state(
    mode: str, authorization: str, mode_version: Any,
) -> tuple[str, str, int]:
    """严格校验并归一化权威状态；非法即 fail-closed 抛不可用错误。

    与 :class:`ModeStateStore` 历史口径一致：未知 / 空授权等级被归一化降级视为
    损坏（不静默降到 ro 放行）；模式代际必须为非负整数。返回校验通过后的
    ``(规范模式, 授权等级, 代际)``。
    """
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


class ModeSource(Protocol):
    """权威模式状态后端契约（本地持久化 / 未来外部来源实现）。

    ``load`` 返回当前权威状态；记录缺失返回 ``None``（来源缺失，由注册表构造
    保守不可用态）；不可读 / 损坏抛 :class:`SecurityContextUnavailableError`。
    ``persist`` 在切换时先于内存提交落盘；失败抛错，由注册表保持旧快照。
    """

    def load(self) -> Optional[PersistedModeState]: ...

    def persist(self, mode: str, authorization: str, mode_version: Any) -> None: ...

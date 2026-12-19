"""统一策略闸门（准入层）：模式 × 类别 × 动作 × 范围默认判定（批次 D · D2）。

承接 D5 设计稿 §6.1 / §6.2：策略闸门面向 UI / 服务 / 任务提交方，回答
"当前模式下某类别 + 动作 + 范围是否可申请"，产出准入结论与拒绝原因；**不产生
副作用**，准入结论也不能替代 M5b 执行层当场核验（执行层强制点在后续 D4 接入）。

默认拒绝原则（任务书安全规则 1）：
- 任何未在默认矩阵中明确允许的组合一律拒绝；
- 上下文缺失 / 提供者异常 / 不可用 → 保守拒绝，不因调用方未提供模式或权限
  上下文而自动放行；
- 未知模式 / 类别 / 动作 / 范围 / 来源一律拒绝，不回退到宽松默认。

OFFICE 例外通道硬约束（设计稿 §4.1，P1-3；本阶段在准入闸门层落地，执行层复核
归 D4）：
- OFFICE + EXCEPTION 只允许 SINGLE / SELECTED，禁止 ALL；
- SELECTED 对象明细必须非空，对象数量不得超过上限（默认 20，待拍板）；
- 第一版例外动作白名单仅 CLOUD_UPLOAD；归类 / 改名 / 删除 / 同步 / 下载不开放；
- HOME 常规批量操作与 OFFICE 例外授权是两条独立通道，互不借用范围。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Any, Optional

from . import policy
from .context_provider import (
    ContextProvider,
    ContextSnapshot,
    normalize_mode,
)

# 拒绝 / 受控原因码（供审计与测试断言；具体文案见 reason）。
CODE_CONTEXT_UNAVAILABLE = "CONTEXT_UNAVAILABLE"
CODE_UNKNOWN_MODE = "UNKNOWN_MODE"
CODE_UNKNOWN_CATEGORY = "UNKNOWN_CATEGORY"
CODE_UNKNOWN_ACTION = "UNKNOWN_ACTION"
CODE_UNKNOWN_SCOPE = "UNKNOWN_SCOPE"
CODE_UNKNOWN_SOURCE = "UNKNOWN_SOURCE"
CODE_UNKNOWN_AUTHORIZATION = "UNKNOWN_AUTHORIZATION"
CODE_READONLY_INSUFFICIENT = "READONLY_INSUFFICIENT"
CODE_CATEGORY_ACTION_MISMATCH = "CATEGORY_ACTION_MISMATCH"
CODE_DEFAULT_DENY = "DEFAULT_DENY"
CODE_RESTRICTED_CONTROLLED = "RESTRICTED_CONTROLLED"
CODE_EXCEPTION_ACTION_NOT_ALLOWED = "EXCEPTION_ACTION_NOT_ALLOWED"
CODE_EXCEPTION_SCOPE_ALL_FORBIDDEN = "EXCEPTION_SCOPE_ALL_FORBIDDEN"
CODE_EXCEPTION_SCOPE_FORBIDDEN = "EXCEPTION_SCOPE_FORBIDDEN"
CODE_EXCEPTION_OBJECTS_EMPTY = "EXCEPTION_OBJECTS_EMPTY"
CODE_EXCEPTION_OBJECT_LIMIT = "EXCEPTION_OBJECT_LIMIT"
CODE_EXCEPTION_SINGLE_COUNT = "EXCEPTION_SINGLE_COUNT"


@dataclass(frozen=True)
class PolicyDecision:
    """准入判定结论（不可变）。

    ``allowed`` 仅当矩阵明确 ``ALLOWED`` 且所有硬约束通过时为 True；
    ``RESTRICTED`` 与 ``DENIED`` 都不得被调用方当作无条件放行。
    """

    allowed: bool
    status: policy.DecisionStatus
    mode: str
    category: str
    action: str
    scope: str
    source: str
    reason: str
    reason_code: str
    visibility: policy.Visibility
    object_count: Optional[int] = None

    @property
    def is_denied(self) -> bool:
        return self.status is policy.DecisionStatus.DENIED


def _parse_enum(value: Any, enum_cls: type[enum.Enum]) -> Optional[enum.Enum]:
    """接受枚举实例或大小写不敏感字符串；非法返回 ``None``。"""
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        for member in enum_cls:
            if member.value == normalized:
                return member
    return None


class PolicyGate:
    """准入策略闸门：基于当前上下文快照与默认矩阵给出准入结论。

    运行模式与授权等级**只**来自注入的 ``ContextProvider``；``decide`` 不接收
    调用方传入的模式 / 授权覆盖参数，普通调用方无法通过参数把实际 OFFICE
    改成 HOME（或反向）。Provider 缺失 / 异常 / 不可用时按上下文不可用保守
    拒绝。测试切换模式通过注入不同的 ``LocalModeProvider`` 实现。

    Parameters
    ----------
    provider:
        上下文提供者（必需）；未注入时按上下文不可用保守拒绝。
    max_exception_objects:
        OFFICE 例外 SELECTED 对象数量上限【设计建议，默认 20，待拍板】。
    """

    def __init__(
        self,
        provider: Optional[ContextProvider] = None,
        *,
        max_exception_objects: int = policy.DEFAULT_MAX_EXCEPTION_OBJECTS,
    ) -> None:
        self._provider = provider
        self._max_exception_objects = max_exception_objects

    # ---- 快照获取（唯一来源：注入的 Provider）----

    def _resolve_snapshot(self) -> tuple[Optional[ContextSnapshot], Optional[str]]:
        """返回 (快照, 拒绝原因码)；上下文不可用返回 (None, CODE_CONTEXT_UNAVAILABLE)。"""
        if self._provider is None:
            return None, CODE_CONTEXT_UNAVAILABLE
        try:
            snapshot = self._provider.snapshot()
        except Exception as exc:  # noqa: BLE001 - 提供者异常收敛为上下文不可用
            return None, CODE_CONTEXT_UNAVAILABLE
        if not snapshot.is_available:
            return None, CODE_CONTEXT_UNAVAILABLE
        return snapshot, None

    # ---- 准入判定 ----

    def decide(
        self,
        *,
        action: Any,
        category: Any = None,
        scope: Any = policy.Scope.SINGLE,
        source: Any = policy.Source.DEFAULT,
        object_count: Optional[int] = None,
    ) -> PolicyDecision:
        """判定本次申请是否可准入。

        运行模式与授权等级只取自注入 Provider 的当前快照；本方法不接收
        模式 / 授权覆盖参数。不产生副作用；拒绝时携带原因码与呈现态建议，
        供上层留痕与 UX 参考。
        """
        snapshot, snap_code = self._resolve_snapshot()
        if snap_code is not None or snapshot is None:
            return self._denied(
                reason="当前安全上下文缺失或不可用，按保守策略拒绝",
                reason_code=snap_code or CODE_CONTEXT_UNAVAILABLE,
                action=action, scope=scope, source=source,
                category=category, snapshot=snapshot,
                object_count=object_count,
            )

        mode_enum = normalize_mode(snapshot.mode)
        if mode_enum is None:
            return self._denied(
                reason=f"运行模式无法识别: {snapshot.raw_mode!r}，保守拒绝",
                reason_code=CODE_UNKNOWN_MODE,
                action=action, scope=scope, source=source,
                category=category, snapshot=snapshot, object_count=object_count,
            )

        action_enum = _parse_enum(action, policy.Action)
        if action_enum is None:
            return self._denied(
                reason=f"操作类型无法识别: {action!r}，保守拒绝",
                reason_code=CODE_UNKNOWN_ACTION,
                action=action, scope=scope, source=source,
                category=category, snapshot=snapshot, object_count=object_count,
            )

        # 授权等级门槛（P1-2）：空 / 未知 / 非法等级保守拒绝；ro 仅可申请
        # 只读动作，写动作需 rw。等级门槛先于模式矩阵与例外通道判定。
        rank = policy.authorization_rank(snapshot.authorization)
        if rank is None:
            return self._denied(
                reason=f"授权等级无法识别: {snapshot.authorization!r}，保守拒绝",
                reason_code=CODE_UNKNOWN_AUTHORIZATION,
                action=action, scope=scope, source=source,
                category=category, snapshot=snapshot, object_count=object_count,
            )
        if rank < policy.AUTH_RW_RANK and not policy.is_readonly_action(action_enum):
            return self._denied(
                reason="当前为只读授权（ro），该动作需要读写授权（rw），拒绝准入",
                reason_code=CODE_READONLY_INSUFFICIENT,
                action=action_enum, scope=scope,
                source=source, category=category, snapshot=snapshot,
                object_count=object_count,
            )

        scope_enum = _parse_enum(scope, policy.Scope)
        if scope_enum is None:
            return self._denied(
                reason=f"操作范围无法识别: {scope!r}，保守拒绝",
                reason_code=CODE_UNKNOWN_SCOPE,
                action=action, scope=scope, source=source,
                category=category, snapshot=snapshot, object_count=object_count,
            )

        source_enum = _parse_enum(source, policy.Source)
        if source_enum is None:
            return self._denied(
                reason=f"授权来源无法识别: {source!r}，保守拒绝",
                reason_code=CODE_UNKNOWN_SOURCE,
                action=action, scope=scope, source=source,
                category=category, snapshot=snapshot, object_count=object_count,
            )

        expected_category = policy.action_category(action_enum)
        if category is not None:
            category_enum = _parse_enum(category, policy.Category)
            if category_enum is None:
                return self._denied(
                    reason=f"操作类别无法识别: {category!r}，保守拒绝",
                    reason_code=CODE_UNKNOWN_CATEGORY,
                    action=action, scope=scope, source=source,
                    category=category, snapshot=snapshot, object_count=object_count,
                )
            if category_enum is not expected_category:
                return self._denied(
                    reason=(
                        f"动作 {action_enum.value} 归属 {expected_category.value}，"
                        f"与传入类别 {category_enum.value} 不符"
                    ),
                    reason_code=CODE_CATEGORY_ACTION_MISMATCH,
                    action=action_enum, scope=scope_enum, source=source_enum,
                    category=category_enum, snapshot=snapshot,
                    object_count=object_count,
                )
        else:
            category_enum = expected_category

        # 例外通道硬约束仅作用于 OFFICE + EXCEPTION。例外白名单动作在通过
        # 范围 / 明细 / 上限约束后，为例外准入放行；不再套用矩阵对 OFFICE 云端
        # 写的默认 DENY（矩阵默认禁止针对 DEFAULT 来源）。
        if source_enum is policy.Source.EXCEPTION and mode_enum is policy.Mode.OFFICE:
            violation = self._check_office_exception(
                action_enum=action_enum,
                scope_enum=scope_enum,
                object_count=object_count,
            )
            if violation is not None:
                code, reason = violation
                return self._decision(
                    status=policy.DecisionStatus.DENIED,
                    reason=reason, reason_code=code,
                    mode_enum=mode_enum, category_enum=category_enum,
                    action_enum=action_enum, scope_enum=scope_enum,
                    source_enum=source_enum, snapshot=snapshot,
                    object_count=object_count,
                )
            return self._decision(
                status=policy.DecisionStatus.ALLOWED,
                reason="OFFICE 例外授权准入通过（选定对象上传 / 补传），执行前仍须经 M5b 核验",
                reason_code="EXCEPTION_ALLOWED",
                mode_enum=mode_enum, category_enum=category_enum,
                action_enum=action_enum, scope_enum=scope_enum,
                source_enum=source_enum, snapshot=snapshot,
                object_count=object_count,
            )

        status = policy.matrix_status(mode_enum, action_enum)
        if status is policy.DecisionStatus.ALLOWED:
            return self._decision(
                status=status, reason="默认策略允许", reason_code="DEFAULT_ALLOW",
                mode_enum=mode_enum, category_enum=category_enum,
                action_enum=action_enum, scope_enum=scope_enum,
                source_enum=source_enum, snapshot=snapshot,
                object_count=object_count,
            )
        if status is policy.DecisionStatus.RESTRICTED:
            return self._decision(
                status=status,
                reason="受控动作：需额外确认 / 分类处理，准入层不放行",
                reason_code=CODE_RESTRICTED_CONTROLLED,
                mode_enum=mode_enum, category_enum=category_enum,
                action_enum=action_enum, scope_enum=scope_enum,
                source_enum=source_enum, snapshot=snapshot,
                object_count=object_count,
            )
        return self._decision(
            status=status, reason="默认策略禁止该动作", reason_code=CODE_DEFAULT_DENY,
            mode_enum=mode_enum, category_enum=category_enum,
            action_enum=action_enum, scope_enum=scope_enum,
            source_enum=source_enum, snapshot=snapshot,
            object_count=object_count,
        )

    # ---- 内部约束 ----

    def _check_office_exception(
        self,
        *,
        action_enum: policy.Action,
        scope_enum: policy.Scope,
        object_count: Optional[int],
    ) -> Optional[tuple[str, str]]:
        """OFFICE + EXCEPTION 硬约束；返回 (原因码, 说明) 或 ``None``（通过）。"""
        if action_enum not in policy.EXCEPTION_ALLOWED_ACTIONS:
            return (
                CODE_EXCEPTION_ACTION_NOT_ALLOWED,
                f"OFFICE 例外通道第一版仅开放 {sorted(a.value for a in policy.EXCEPTION_ALLOWED_ACTIONS)}，"
                f"动作 {action_enum.value} 不在例外白名单",
            )
        if scope_enum in policy.EXCEPTION_FORBIDDEN_SCOPES:
            return (
                CODE_EXCEPTION_SCOPE_ALL_FORBIDDEN,
                "OFFICE 例外授权禁止全库 / 目录 / 分类等隐式扩展范围（ALL）",
            )
        if scope_enum not in policy.EXCEPTION_ALLOWED_SCOPES:
            return (
                CODE_EXCEPTION_SCOPE_FORBIDDEN,
                f"OFFICE 例外范围 {scope_enum.value} 不被允许",
            )
        if scope_enum is policy.Scope.SELECTED:
            if object_count is None or object_count < 1:
                return (
                    CODE_EXCEPTION_OBJECTS_EMPTY,
                    "SELECTED 例外授权对象明细必须非空",
                )
            if object_count > self._max_exception_objects:
                return (
                    CODE_EXCEPTION_OBJECT_LIMIT,
                    f"例外对象数量 {object_count} 超过上限 {self._max_exception_objects}，请改用居家链路",
                )
        if scope_enum is policy.Scope.SINGLE:
            if object_count is None or object_count != 1:
                return (
                    CODE_EXCEPTION_SINGLE_COUNT,
                    "SINGLE 例外授权必须绑定恰好 1 个对象",
                )
        return None

    # ---- 结论构造 ----

    def _visibility(
        self, mode_enum: policy.Mode, category_enum: policy.Category,
        action_enum: policy.Action, status: policy.DecisionStatus,
    ) -> policy.Visibility:
        """呈现态建议（UX 参考；执行层独立兜底，不构成安全边界）。"""
        if mode_enum is policy.Mode.OFFICE and category_enum is policy.Category.CLOUD:
            if status is policy.DecisionStatus.DENIED:
                return policy.Visibility.EXECUTION_FORBIDDEN
            if action_enum is policy.Action.CLOUD_READ:
                return policy.Visibility.REDACTED
        return policy.Visibility.VISIBLE

    def _decision(
        self,
        *,
        status: policy.DecisionStatus,
        reason: str,
        reason_code: str,
        mode_enum: policy.Mode,
        category_enum: policy.Category,
        action_enum: policy.Action,
        scope_enum: policy.Scope,
        source_enum: policy.Source,
        snapshot: ContextSnapshot,
        object_count: Optional[int],
    ) -> PolicyDecision:
        visibility = self._visibility(mode_enum, category_enum, action_enum, status)
        return PolicyDecision(
            allowed=status is policy.DecisionStatus.ALLOWED,
            status=status,
            mode=mode_enum.value,
            category=category_enum.value,
            action=action_enum.value,
            scope=scope_enum.value,
            source=source_enum.value,
            reason=reason,
            reason_code=reason_code,
            visibility=visibility,
            object_count=object_count,
        )

    def _denied(
        self,
        *,
        reason: str,
        reason_code: str,
        action: Any,
        scope: Any,
        source: Any,
        category: Any,
        snapshot: Optional[ContextSnapshot],
        object_count: Optional[int],
    ) -> PolicyDecision:
        mode_value = snapshot.mode if snapshot is not None else ""
        category_value = (
            category.value if isinstance(category, policy.Category) else str(category or "")
        )
        action_value = (
            action.value if isinstance(action, policy.Action) else str(action or "")
        )
        scope_value = scope.value if isinstance(scope, policy.Scope) else str(scope or "")
        source_value = source.value if isinstance(source, policy.Source) else str(source or "")
        return PolicyDecision(
            allowed=False,
            status=policy.DecisionStatus.DENIED,
            mode=mode_value,
            category=category_value,
            action=action_value,
            scope=scope_value,
            source=source_value,
            reason=reason,
            reason_code=reason_code,
            visibility=policy.Visibility.EXECUTION_FORBIDDEN,
            object_count=object_count,
        )

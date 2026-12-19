"""统一副作用执行入口与受保护适配器契约（M5a）。

依赖边界（r5b 00·0.3.4 第 1/2 条；01·规则 2）：
- 受保护云端适配器、受保护本地执行适配器只能由统一执行入口装配和持有；
- 业务服务、任务处理器、定时 / 恢复 / 重试 / 子任务只依赖执行入口接口，
  不 import、不实例化适配器，业务层不可见适配器实例与引用；
- 适配器执行前必须校验本次调用持有有效许可，不认普通布尔值 / 字符串等可伪造参数；
- 不存在第二条不经执行入口即可触达适配器写 / 删 / 替换的调用路径。

本模块只固定接口契约与装配持有约束；入口与许可机制的正式实现归 M5b，
许可表结构与字段归 04 专题。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .permit import OperationKind, Permit


@runtime_checkable
class ProtectedAdapter(Protocol):
    """受保护适配器契约。

    适配器在实际操作前必须校验许可真实性、对象、操作、目标、有效期与使用状态；
    无有效许可或许可要素不符即拒绝执行，拒绝责任在适配器一侧。
    """

    def execute_protected(
        self,
        permit: Permit,
        operation: OperationKind,
        target: str,
        payload: dict[str, Any],
    ) -> Any: ...


@runtime_checkable
class ProtectedEntry(Protocol):
    """统一副作用执行入口：受保护操作的唯一可信调用面。

    所有受保护云端操作（上传 / 下载 / MOVE / 删除 / 覆盖）与受保护本地操作
    （不可逆删除、覆盖替换、归档安全替换）只能经该入口发起。
    """

    def execute(
        self,
        permit: Permit,
        operation: OperationKind,
        target: str,
        handler: ProtectedAdapter,
        *,
        context: dict[str, Any] | None = None,
    ) -> Any: ...


# 依赖方向约束（供 M5b / 10 专题做依赖检查与绕过路径测试时对照）：
# 允许：业务服务 / 任务处理器 ──► 执行入口接口（ProtectedEntry）
# 允许：执行入口 ──► 受保护适配器（ProtectedAdapter）
# 禁止：业务服务 / 任务处理器 ──► 直接 import / 实例化 ProtectedAdapter
# 禁止：不经执行入口触达适配器写 / 删 / 替换
ALLOWED_BUSINESS_DEPENDS_ON = ("ProtectedEntry",)
FORBIDDEN_BUSINESS_DIRECT_DEPENDS_ON = ("ProtectedAdapter",)

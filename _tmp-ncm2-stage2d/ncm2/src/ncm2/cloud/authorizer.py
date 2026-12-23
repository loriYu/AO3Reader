"""云端只读授权收口（E1 R1）。

把 ``CLOUD_READ`` 闸门核验从对账引擎层下沉到适配器必经过的受控授权端口：

- 任何远端读取方法（``list_dir`` / ``head_object`` / 未来新增的读取方法）在触达
  底层传输层之前，都先经本端口 ``check_read``；**绕过 ``ReconcileEngine`` 直接
  调用适配器同样不能绕过权限检查**。
- 权限拒绝时不触达底层传输，mock transport 调用次数为零。
- 动作固定为 ``CLOUD_READ``；不接受调用方把 ``CLOUD_UPLOAD`` 等写动作冒充只读；
  运行模式 / 授权等级只取自注入的可信注册表快照，本端口不提供可伪造当前模式的
  参数入口。
- 生产形态缺闸门 / 注册表一律 fail-closed；``IsolatedTestAuthorizer`` 仅隔离测试
  显式使用，不作为生产回退路径，``isolated_test`` 等测试标记不影响生产装配路径。
"""

from __future__ import annotations

from typing import Any, Optional, Protocol

from ..security.policy import Action, Category, Scope
from . import errors


class CloudReadAuthorizer(Protocol):
    """云端只读授权端口：发起远端读取前核验准入。"""

    def check_read(self, *, object_count: Optional[int] = None) -> None: ...


class PolicyCloudReadAuthorizer:
    """经既有 ``PolicyGate`` + 可信注册表快照核验 ``CLOUD_READ`` 的生产授权器。

    复用 D5/D6 已验收的闸门与注册表机制，不重写；闸门的模式 / 授权只来自注入的
    注册表 Provider 快照，本类不提供模式覆盖参数。

    Parameters
    ----------
    gate:
        既有策略闸门（``PolicyGate``）；``None`` 视为生产缺可信来源，fail-closed。
    registry:
        可信模式注册表（闸门 Provider）；``None`` 同样 fail-closed。
    """

    def __init__(self, gate: Any, registry: Any) -> None:
        if gate is None or registry is None:
            raise errors.CloudAccessDeniedError(
                "生产形态缺少可信权限来源（闸门 / 注册表），拒绝装配云端只读授权",
                kind="context_unavailable",
            )
        self._gate = gate
        self._registry = registry

    def check_read(self, *, object_count: Optional[int] = None) -> None:
        # 动作固定 CLOUD_READ；写动作（CLOUD_UPLOAD / DOWNLOAD / SYNC 等）不在此端口
        # 出现，也不能经传入参数改判为只读。
        decision = self._gate.decide(
            action=Action.CLOUD_READ,
            category=Category.CLOUD,
            scope=Scope.ALL,
            object_count=object_count,
        )
        if not decision.allowed:
            raise errors.CloudAccessDeniedError(
                f"云端只读未被准入: {decision.reason}",
                status=None,
            )


class IsolatedTestAuthorizer:
    """隔离测试显式豁免授权器：不查闸门、不查注册表。

    仅隔离测试构造适配器时显式使用；类名 / 文档明确不作为生产回退路径，生产装配
    只装配 :class:`PolicyCloudReadAuthorizer`。该豁免形态不通过 ``isolated_test``
    标记在生产路径自动启用。
    """

    def check_read(self, *, object_count: Optional[int] = None) -> None:
        return None

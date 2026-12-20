"""Action ↔ OperationKind 单一映射表（D4 事项 A）。

复核 R-1 约束：
- 11 类 ``Action`` 逐项映射到 5 类 ``OperationKind`` 或未开放占位；
- 允许多对一，但持久化授权核验始终按**原始 Action** 比对 ``GrantRecord.action``，
  ``OperationKind`` 只负责入口分发定位，不替代授权语义；
- ``READ_LOCAL`` 与 ``CLOUD_READ`` 虽都映射 ``READ_ONLY_QUERY``，但类别
  LOCAL / CLOUD 不同，持久化核验按 category + action 区分，不混淆；
- ``CLOUD_DOWNLOAD`` 与 ``DOWNLOAD_BAIDU`` 虽都映射 ``REMOTE_DOWNLOAD``，
  原始 Action 分别保留、分别核验；
- 本批云端写 / 删 / 同步 / 移动适配器未开放，映射到 ``None``，分发仍拒绝"未开放"；
- 未知 Action / 未知 OperationKind / 无法映射一律拒绝；
- 本表只维护一份，准入层与执行侧共用，不得各自维护可漂移副本。
"""

from __future__ import annotations

from typing import Optional

from .permit import OperationKind
from .policy import Action


# Action -> 已开放分发层；``None`` 表示本批未开放（远端适配器未落地）。
ACTION_TO_KIND: dict[Action, Optional[OperationKind]] = {
    Action.READ_LOCAL: OperationKind.READ_ONLY_QUERY,
    Action.METADATA_WRITE: OperationKind.METADATA_WRITE,
    Action.LOCAL_WRITE: OperationKind.WRITE,
    Action.LOCAL_DESTRUCTIVE: OperationKind.DESTRUCTIVE,
    Action.CLOUD_READ: OperationKind.READ_ONLY_QUERY,
    Action.CLOUD_UPLOAD: None,
    Action.CLOUD_DOWNLOAD: OperationKind.REMOTE_DOWNLOAD,
    Action.DOWNLOAD_BAIDU: OperationKind.REMOTE_DOWNLOAD,
    Action.CLOUD_SYNC: None,
    Action.CLOUD_MOVE: None,
    Action.CLOUD_DELETE: None,
}

# 本批落地、需占用持久化授权记录的写 / 副作用分发层。
_SIDE_EFFECT_KINDS = frozenset({
    OperationKind.METADATA_WRITE,
    OperationKind.WRITE,
    OperationKind.DESTRUCTIVE,
    OperationKind.REMOTE_DOWNLOAD,
})


def map_action(action: object) -> Optional[OperationKind]:
    """返回动作分发层；未知 Action 或未开放动作返回 ``None``（保守拒绝）。"""
    if not isinstance(action, Action):
        return None
    return ACTION_TO_KIND.get(action)


def is_side_effect(operation: OperationKind) -> bool:
    """该 OperationKind 是否为需占用持久化授权的写 / 副作用。"""
    return operation in _SIDE_EFFECT_KINDS

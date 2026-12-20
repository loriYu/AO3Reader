"""持久化授权绑定快照（D4 事项 B）。

入口执行前凭本快照向 ``GrantService`` 逐项核验 / 原子占用。快照由唯一任务提交
入口在授权记录 ``confirm`` 成功后构造；业务调用方不得自行拼装授权上下文。

字段与 ``GrantService.verify / consume`` 参数一一对应；本快照只是入口与授权服务
之间的传值载体，不复制 ``GrantRecord`` 全部持久化字段（R-2：不扩展当场凭证）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence, Tuple

from .grant_service import GrantObject
from .policy import Action, Scope


@dataclass(frozen=True)
class AuthorizationBinding:
    """一次受保护副作用所对应的持久化授权绑定快照。"""

    grant_id: str
    action: Action
    scope: Scope
    task_id: Optional[str]
    objects: Tuple[GrantObject, ...]
    target_drive: str
    target_path: str
    param_digest: str
    preview_digest: str

    def normalized_objects(self) -> list[GrantObject]:
        """返回对象明细列表（供 verify / consume 传参）。"""
        return list(self.objects)

    @staticmethod
    def from_objects(
        *,
        grant_id: str,
        action: Action,
        scope: Scope,
        task_id: Optional[str],
        objects: Sequence[GrantObject],
        target_drive: str = "",
        target_path: str = "",
        param_digest: str = "",
        preview_digest: str = "",
    ) -> "AuthorizationBinding":
        return AuthorizationBinding(
            grant_id=grant_id,
            action=action,
            scope=scope,
            task_id=task_id,
            objects=tuple(objects),
            target_drive=target_drive or "",
            target_path=target_path or "",
            param_digest=param_digest or "",
            preview_digest=preview_digest or "",
        )

    @staticmethod
    def from_record(
        record: Any,
        *,
        objects: Sequence[GrantObject],
        param_digest: str,
        preview_digest: str,
    ) -> "AuthorizationBinding":
        """从持久化 ``GrantRecord`` 装配绑定快照（D5 可信重建工厂）。

        动作 / 范围 / 目标云盘 / 目标路径 / 授权句柄一律取记录值；对象集合与
        参数摘要由调用方按**当前任务实际数据**重建后传入，不由业务调用方自行
        拼装记录以外的授权结论。``record.task_id`` 归属一致性由调用方在重建前
        核验（授权不跨任务复用）。
        """
        return AuthorizationBinding(
            grant_id=record.grant_id,
            action=Action(record.action),
            scope=Scope(record.scope),
            task_id=record.task_id,
            objects=tuple(objects),
            target_drive=record.target_drive or "",
            target_path=record.target_path or "",
            param_digest=param_digest or "",
            preview_digest=preview_digest or "",
        )

    @property
    def subject(self) -> str:
        """绑定主对象标识（首个对象 book_id），供入口内部签发当场凭证。"""
        return self.objects[0].book_id if self.objects else ""

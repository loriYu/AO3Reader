"""D5 唯一可信任务提交入口与授权绑定重建器。

职责边界（设计稿事项 B · context_json 可信构造与核验责任）：

- 授权句柄 ``grant_id`` 只能由本服务在授权记录 ``confirm`` 成功后写入任务
  ``context_json``；业务调用方不得自行拼装授权上下文、不得在任务落库后替换句柄。
- handler 不自行拼装 ``grant_id`` / 对象集合 / 参数摘要 / 授权上下文，执行前统一
  经 :meth:`resolve_binding` 凭当前任务记录与库内授权记录重建绑定快照。
- ``context_json`` 中存在 ``grant_id`` 不等于授权有效；有效结论只来自回库
  ``GrantService.verify`` 逐项核验。记录缺失 / 终态 / 跨任务 / 摘要漂移一律
  fail-closed 拒绝，不降级为"无记录即放行"。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Sequence

from ..security import errors
from ..security.context_provider import normalize_mode
from ..security.grant_binding import AuthorizationBinding
from ..security.grant_service import GrantObject, GrantRecord, GrantService
from ..security.policy import Action, Mode, Scope, Source
from .models import TaskRecord
from .repository import TaskRepository
from .status import TaskStatus


class GrantTaskError(errors.GrantError):
    """任务授权链路异常（fail-closed）。"""


# 对象快照解析钩子：按当前任务记录重建对象集合（book_id / file_id /
# object_hash / size / version_snapshot）。解析责任在业务装配侧，任务授权服务
# 只回库比对，不臆造对象身份。
ObjectProvider = Callable[[TaskRecord], Sequence[GrantObject]]


class GrantedTaskService:
    """任务提交 / 授权绑定的唯一可信编排入口。"""

    def __init__(
        self,
        repo: TaskRepository,
        grant_service: GrantService,
        *,
        scheduler: Any = None,
        mode_registry: Any = None,
        isolated_test: bool = False,
    ) -> None:
        self._repo = repo
        self._grants = grant_service
        self._scheduler = scheduler
        # D6-C：可信模式代际来源（与执行入口同一 ModeRegistry 实例）。生产装配时
        # 传入注册表；签发时从注册表当前快照取可信代际，不接受调用方自造版本号。
        # 未装配且非隔离形态视为生产形态缺可信来源，签发 fail-closed，不静默退化成
        # 不绑定代际；``isolated_test=True`` 仅供隔离测试显式标注，保留既有兼容豁免。
        self._mode_registry = mode_registry
        self._isolated_test = isolated_test

    def _issued_mode_version(self) -> str | None:
        """签发授权时取当前可信模式代际（R4 §4.1 / D6-C 代际绑定）。

        - 注册表装配：读当前快照，上下文不可用或模式不可归一到 HOME / OFFICE 即
          fail-closed 拒绝；返回当前可信代际字符串。
        - 注册表未装配：隔离测试形态返回 ``None``（既有兼容口径，不绑代际）；
          生产形态抛 ``GrantTaskError``，不得静默退化成无代际的可执行 ISSUED 授权。
        """
        if self._mode_registry is not None:
            snap = self._mode_registry.snapshot()
            if not snap.is_available or normalize_mode(snap.mode) is None:
                raise GrantTaskError(
                    "生产签发缺少可信模式上下文，拒绝签发授权"
                )
            return str(snap.mode_version)
        if self._isolated_test:
            return None
        raise GrantTaskError(
            "生产形态缺少可信模式来源（ModeRegistry 未装配），拒绝签发授权，"
            "不得省略代际取得可执行授权"
        )

    def _trusted_mode(self, requested_mode: Any) -> str:
        """返回授权绑定应固化的可信运行模式（D-1）。

        - 注册表装配（生产形态）：模式只取注册表当前快照，忽略调用方传入值；
          快照不可用 / 模式不可归一即 fail-closed。调用方不得经 ``mode`` 参数
          伪造模式或把居家 / 办公模式顶进授权记录。
        - 隔离形态（``isolated_test``）：保留调用方传入模式，沿用既有兼容口径，
          不作为生产回退路径。
        - 生产形态未装配注册表：登记阶段不固化可信模式，拒绝由 ``confirm``
          阶段的代际核验（``_issued_mode_version``）在签发前 fail-closed，
          不可取得 ISSUED 授权；此分支仅出现在装配错误 / 负面夹具，真实生产
          装配链先挂注册表，不会进入此分支。
        """
        if self._mode_registry is not None:
            snap = self._mode_registry.snapshot()
            if not snap.is_available or normalize_mode(snap.mode) is None:
                raise GrantTaskError(
                    "生产签发缺少可信模式上下文，拒绝签发授权"
                )
            return snap.mode
        return requested_mode

    # ---- 唯一可信提交入口 ----

    def register_request(
        self,
        *,
        task_type: str,
        name: str,
        params: dict[str, Any],
        action: Action | str,
        scope: Scope | str,
        source: Source | str = Source.EXCEPTION,
        objects: Sequence[GrantObject | dict[str, Any]],
        target_drive: str = "",
        target_path: str = "",
        mode: Mode | str = Mode.HOME,
        description: str = "",
        priority: int = 0,
        source_ref: str = "manual",
        snapshot_json: str = "",
        expires_at: datetime | None = None,
    ) -> tuple[TaskRecord, GrantRecord]:
        """建 PENDING 任务并登记授权请求（``REQUESTED → PENDING_CONFIRM``）。

        只登记意图与范围：不 ``confirm`` 签发、不把任务入队。授权服务未装配时
        拒绝创建写 / 副作用任务，不在缺服务状态下留下可放行的任务入口。
        """
        if self._grants is None:
            raise GrantTaskError("授权服务未装配，拒绝创建写 / 副作用任务")

        # D-1：生产形态模式只取可信注册表快照，不接受调用方伪造的模式入参。
        trusted_mode = self._trusted_mode(mode)
        record = self._repo.create(
            task_type=task_type,
            name=name,
            description=description,
            priority=priority,
            source=source_ref,
            params=params,
            context={},
        )
        pending = self._grants.submit_request(
            mode=trusted_mode,
            action=action,
            scope=scope,
            source=source,
            objects=objects,
            task_id=record.task_id,
            target_drive=target_drive,
            target_path=target_path,
            params=params,
            expires_at=expires_at,
        )
        pending = self._grants.finalize_preview(
            pending.grant_id,
            objects=objects,
            params=params,
            snapshot_json=snapshot_json,
        )
        return record, pending

    def confirm_and_enqueue(self, grant_id: str) -> TaskRecord:
        """``confirm`` 成功后回写授权句柄并把任务转入队列。

        顺序：核验签发 → 回写 ``context_json.grant_id`` → 状态机转 ``QUEUED``
        → 入队。任一环节失败即中止：任务不进入可执行队列，不产生副作用；已落库
        的授权记录按其自身状态机留痕，不被本服务静默改写为终态。
        """
        if self._grants is None:
            raise GrantTaskError("授权服务未装配，拒绝确认任务授权")

        # 签发前先取可信模式代际：生产缺可信来源在此 fail-closed，不落 ISSUED。
        mode_version = self._issued_mode_version()
        issued = self._grants.confirm(grant_id, mode_version=mode_version)
        record = self._repo.get(issued.task_id)
        self._repo.attach_grant_ref(record.task_id, grant_id)
        queued = self._repo.transition(
            record.task_id, TaskStatus.QUEUED, message="授权确认通过，入队"
        )
        if self._scheduler is not None:
            self._scheduler.enqueue(queued.task_id)
        return queued

    # ---- 执行前授权绑定重建（handler 唯一调用点）----

    def resolve_binding(
        self,
        task: TaskRecord,
        *,
        object_provider: ObjectProvider,
    ) -> AuthorizationBinding:
        """凭当前任务记录与库内授权记录重建不可变绑定快照。

        核验责任：
        - 句柄取自任务 ``context_json.grant_id``，缺失即拒绝；
        - 回库读取 ``GrantRecord``，不存在 / 非 ``ISSUED`` 终态 / 与当前任务
          ``task_id`` 不一致均拒绝；
        - 对象集合由 ``object_provider`` 按当前任务实际数据重建；
        - 参数摘要按当前 ``params_json`` 同口径重算；预览摘要取记录派生快照，
          最终逐项比对由入口侧 ``GrantService.verify`` 完成。
        """
        if self._grants is None:
            raise GrantTaskError("授权服务未装配，拒绝重建授权绑定")

        ctx = self._repo.context(task)
        grant_id = str(ctx.get("grant_id") or "").strip()
        if not grant_id:
            raise GrantTaskError("任务上下文缺少授权句柄 grant_id，拒绝执行")

        record = self._grants.get(grant_id)
        if record is None:
            raise errors.GrantNotFoundError(f"授权记录不存在: {grant_id}")
        if record.status != "issued":
            raise GrantTaskError(
                f"授权记录 {grant_id} 状态 {record.status} 不可执行，拒绝重建绑定"
            )
        if record.task_id != task.task_id:
            raise errors.GrantMismatchError(
                "授权记录与任务绑定不一致，授权不跨任务复用"
            )

        objects = list(object_provider(task))
        if not objects:
            raise GrantTaskError("当前任务对象集合为空，拒绝重建授权绑定")

        params = self._repo.params(task)
        param_digest = GrantService._param_digest(params) if params else ""

        return AuthorizationBinding.from_record(
            record,
            objects=objects,
            param_digest=param_digest,
            preview_digest=record.preview_digest,
        )

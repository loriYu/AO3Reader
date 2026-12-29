"""统一副作用执行入口（M5b，复审加固）。

唯一可信的受保护操作调用面：
- 底层适配器（LocalFileGateway / ArchiveStorage）由入口内部构造、内部装配并
  私有持有，不向 AppContext 与业务层暴露适配器实例；入口不接收外部传入的适配器；
- 入口统一完成：许可存在性 → 签发器真伪与完整性复核（防伪造 / 篡改）→ 独立当前
  上下文核对模式 / 授权 → 要素校验 → 执行前路径 / 对象复核（TOCTOU）→ 原子消费
  许可 → 签发单次执行凭证 → 分发内部适配器 → 结果分级返回；
- 业务服务、任务处理器只能拿到本入口接口，不直接 import / 实例化适配器。

风险分层：只读查询、可逆写入、不可逆副作用（删除 / 覆盖 / 归档替换）明确区分；
远端下载 / 云端写入本批未开放，调用即拒绝。
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.archive_storage import ArchiveError, ArchiveStorage
from ..core.hash_service import HashService
from ..core.local_gateway import GatewayError, LocalFileGateway
from ..core.metadata_gateway import MetadataGateway, MetadataGatewayError
from ..core.path_guard import PathGuard, PathGuardError
from . import policy
from .action_mapping import is_side_effect, map_action
from .audit_service import EVENT_PERMISSION_DENIED
from .confirm_service import ConfirmCredential, ConfirmService
from .errors import (
    AuthorizationMismatchError,
    ConfirmError,
    GrantError,
    ObjectMismatchError,
    PermitError,
    SecurityContextUnavailableError,
)
from .context_provider import ContextSnapshot, normalize_mode
from .grant_binding import AuthorizationBinding
from .issuer import PermitIssuer
from .permit import OperationKind, Permit
from .result import ExecutionResult, Outcome
from .sec_context import SecurityContext
from .ticket import AssemblyCredential, ExecutionTicket, new_entry_secret


class ProtectedOperationEntry:
    """统一执行入口：内部构造并装配适配器，对外只暴露 execute 调用面。"""

    def __init__(
        self,
        guard: PathGuard,
        hash_service: HashService,
        issuer: PermitIssuer,
        context: SecurityContext,
        archive_stage_dir: str | Path,
        database: Any = None,
        grant_service: Any = None,
        audit_service: Any = None,
        mode_registry: Any = None,
        confirm_service: Any = None,
        *,
        isolated_test: bool = False,
    ) -> None:
        self._guard = guard
        self._hash = hash_service
        self._issuer = issuer
        self._context = context
        # D4：持久化授权服务（GrantService）。生产装配链先挂载授权服务再注入入口。
        # 生产模式（``isolated_test=False``）下服务缺失即 fail-closed：写 / 副作用
        # 一律拒绝，不得退回旧当场凭证链放行。``isolated_test=True`` 仅供 M5b 契约层
        # 隔离测试显式标注，保留旧当场凭证核验链，不作为生产默认形态。
        self._grant_service = grant_service
        # D6：审计服务（AuditService）。生产形态受保护写在执行前必须取得可靠持久化
        # 提交（库 / journal 三档，R4-1）；服务缺失或三档均不可用时 fail-closed
        # 阻断副作用。隔离测试形态（``isolated_test``）保留既有兼容豁免。
        self._audit_service = audit_service
        # D6-B（B-1）：进程内模式版本注册表。装配后动作启动与模式切换共用其锁形成
        # 唯一线性化顺序；持旧版本快照不得在新模式生效后取得资格 / 分发副作用。
        # 未装配（隔离兼容形态）退化为既有上下文二元组口径，版本栅栏核对跳过。
        self._mode_registry = mode_registry
        # D6-C：高风险不可逆动作一次性确认凭证服务（Source.CONFIRMED）。未装配且
        # 动作属高风险集合时 fail-closed 拒绝；低风险常规写路径不要求确认凭证。
        self._confirm_service = confirm_service
        # 资格登记共享定序锁：必须就是 ``ModeRegistry.lock`` 同一个锁对象，
        # 模式切换（``registry.switch_to``）与 begin_batch / execute / execute_in_batch
        # 的资格临界区竞争同一把锁，保证旧版本快照不能在切换生效后插入占用授权。
        # 未装配注册表的隔离兼容形态退化为本入口自建 RLock，跳过版本栅栏。
        self._mode_lock = (
            mode_registry.lock if mode_registry is not None else threading.RLock()
        )
        self._isolated_test = isolated_test
        # 入口身份与进程内秘密：用于装配适配器、签发并签名单次执行凭证。
        self._entry_id = uuid.uuid4().hex
        self._entry_secret = new_entry_secret()
        # 入口私有装配锚点：局部 object()，无可独立构造类型、不导出、不可导入；
        # 凭证与适配器都绑定这同一对象引用，外部自选身份 / 秘密 / 自造锚点无法配对。
        self._anchor = object()
        self._assembly = AssemblyCredential(
            entry_id=self._entry_id,
            secret=self._entry_secret,
            anchor=self._anchor,
        )
        # 适配器由入口内部构造；适配器构造函数不接收外部锚点参数，锚点由入口在
        # 内部闭环写入适配器内部字段，再下发装配凭证。外部实例化的适配器无锚点绑定。
        self._gateway = LocalFileGateway(guard, hash_service)
        self._archive = ArchiveStorage(guard, hash_service, archive_stage_dir)
        self._gateway._anchor = self._anchor
        self._archive._anchor = self._anchor
        self._gateway._assemble(self._assembly)
        self._archive._assemble(self._assembly)
        # 元数据写适配器仅在提供隔离库时装配；无库时该操作类型分发即拒绝。
        self._metadata: MetadataGateway | None = None
        if database is not None:
            self._metadata = MetadataGateway(database)
            self._metadata._anchor = self._anchor
            self._metadata._assemble(self._assembly)
        # 入口私有锁：仅保护许可单次消费（``permit.consume``）与目标锁字典
        # ``_target_locks`` 的懒建表。锁获取顺序固定为：先 ``self._mode_lock``
        # （资格登记共享临界区），再 ``self._lock``；禁止在持有 ``self._lock``
        # 时反向获取 ``self._mode_lock``，避免与 execute / execute_in_batch 死锁。
        self._lock = threading.RLock()
        self._target_locks: dict[str, threading.RLock] = {}

    # ---- 受控签发委托 ----

    def issue_permit(self, **kwargs: Any) -> Permit:
        """经入口委托签发许可（**仅限显式隔离测试形态**）。

        D5 收口后，生产持久化链的当场凭证由入口在持久化核验通过后内部签发，
        业务层不得调用本方法直签；保留它仅为兼容 ``isolated_test=True`` 的
        M5b 契约层隔离测试，不作为生产放行路径。
        """
        return self._issuer.issue(**kwargs)

    @property
    def legacy_chain_allowed(self) -> bool:
        """是否允许旧当场凭证链兼容（仅显式隔离测试形态）。

        生产形态返回 ``False``：写 / 副作用必须持持久化授权绑定并经核验；
        业务编排层不得仅凭 ``binding is None`` 推断当前处于隔离测试形态。
        """
        return self._isolated_test

    def _issue_internal_permit(
        self,
        binding: AuthorizationBinding,
        operation: OperationKind,
        target: str,
        subject: str | None,
        object_hash: str | None,
    ) -> Permit:
        """持久化核验通过后，由入口内部签发单次当场凭证（D5）。

        要素取自已核验的绑定快照；模式 / 授权范围仍由签发器按当前安全上下文
        固化，业务调用方不可在签发处扩大范围。
        """
        return self._issuer.issue(
            operation=operation,
            subject=subject or binding.subject,
            target=target,
            scope=binding.scope.value,
            object_hash=object_hash,
            task_id=binding.task_id,
        )

    # ---- 批量受控执行上下文（D5-R2 · P0）----

    class _BatchContext:
        """一次整批授权占用后的受控执行上下文（入口内部，业务层不可自造）。

        由 :meth:`begin_batch` 在整批核验 + 原子占用一次成功后构造；上下文持有
        已核验绑定快照、授权对象 book_id 集合与入口锚点归属。批次内逐对象执行
        都经 :meth:`execute_in_batch` 回到本入口核验归属与对象集合，不再逐本
        重复消费持久化授权；业务层拿不到本句柄的签发 / 占用接口，不能拆子授权。
        """

        __slots__ = ("_anchor", "binding", "operation", "object_ids", "_lock")

        def __init__(
            self, anchor: object, binding: AuthorizationBinding,
            operation: OperationKind, object_ids: frozenset[str],
        ) -> None:
            self._anchor = anchor
            self.binding = binding
            self.operation = operation
            self.object_ids = object_ids
            self._lock = threading.RLock()

        def ensure_object(self, book_id: str) -> None:
            """核验单对象属于授权整批集合；越界 / 替换 / 扩大即拒绝。"""
            if book_id not in self.object_ids:
                raise ObjectMismatchError(
                    f"对象 {book_id} 不在授权整批集合内，拒绝写入"
                )

    def begin_batch(
        self,
        operation: OperationKind,
        binding: AuthorizationBinding | None,
        *,
        confirm: ConfirmCredential | None = None,
    ) -> tuple["ProtectedOperationEntry._BatchContext | None", ExecutionResult | None]:
        """整批授权核验 + 一次原子占用，返回受控批次上下文。

        一次性授权模型（ONCE / max_uses=1）下，整批对象集合、动作、范围、目标、
        双摘要在批次开始前核验一次，授权在锁内条件更新占用一次（``ISSUED →
        CONSUMED``）；占用成功后批次内逐对象在同一上下文执行，不再逐本 consume。

        任一核验 / 占用失败即返回拒绝结果，不产生任何写入副作用；业务层不得在
        本方法之外自行占用授权或拼装批次上下文。
        """
        op = operation.value
        side_effect = is_side_effect(operation)

        snap = None

        if side_effect:
            if not self._isolated_test and self._audit_service is None:
                return None, ExecutionResult.denied(
                    op, "",
                    "生产模式未装配审计服务，拒绝批量写 / 副作用；审计不可用不得放行",
                    permit_id=None,
                )
            try:
                snap = self._resolve_mode_snapshot()
            except SecurityContextUnavailableError as exc:
                self._record_permission_denied(
                    operation, "", binding, None, str(exc),
                )
                return None, ExecutionResult.denied(op, "", str(exc), permit_id=None)
            if not self._mode_recognized(snap):
                self._record_permission_denied(
                    operation, "", binding, None,
                    "当前运行模式无法识别，拒绝放行；模式核验不得跳过",
                )
                return None, ExecutionResult.denied(
                    op, "",
                    "当前运行模式无法识别，拒绝放行；模式核验不得跳过",
                    permit_id=None,
                )
            if self._grant_service is not None:
                denied = self._authorize_grant(operation, binding, snap.mode, snap.mode_version)
                if denied is not None:
                    self._record_permission_denied(operation, "", binding, None, denied.reason)
                    return None, denied
            elif not self._isolated_test:
                self._record_permission_denied(
                    operation, "", binding, None,
                    "生产模式未装配持久化授权服务，拒绝批量写 / 副作用；旧当场凭证链不得作为生产放行",
                )
                return None, ExecutionResult.denied(
                    op, "",
                    "生产模式未装配持久化授权服务，拒绝批量写 / 副作用；"
                    "旧当场凭证链不得作为生产放行",
                    permit_id=None,
                )

        if binding is None:
            self._record_permission_denied(
                operation, "", None, None, "缺少持久化授权绑定：整批受保护写须持授权记录",
            )
            return None, ExecutionResult.denied(
                op, "", "缺少持久化授权绑定：整批受保护写须持授权记录", permit_id=None,
            )

        object_ids = frozenset(o.book_id for o in binding.normalized_objects())
        if not object_ids:
            self._record_permission_denied(
                operation, "", binding, None, "授权对象集合为空，拒绝整批执行",
            )
            return None, ExecutionResult.denied(
                op, "", "授权对象集合为空，拒绝整批执行", permit_id=None,
            )

        if snap is None:
            snap = self._resolve_mode_snapshot()
        try:
            # D-δ R1：整批资格登记必须与 ModeRegistry.switch_to 竞争同一把共享
            # 定序锁（self._mode_lock === registry.lock）。从权威快照重读 → 代际 /
            # 模式 / 等级复核 → 确认闸门核验 → 持久化授权占用，整段处于同一临界区：
            # 切换不能插入资格登记中间；旧版本快照不得在新模式生效后占用授权。
            with self._mode_lock:
                # D-δ · OI-7：整批占用前重读权威上下文快照；上下文在请求与占用之间
                # 变化时按旧快照失效拒绝，不沿用入口 / 创建时快照占用授权。
                fresh = self._fresh_authoritative_snapshot(snap)
                if self._snapshot_stale(snap, fresh) or not self._version_fresh(fresh):
                    self._record_permission_denied(
                        operation, "", binding, None,
                        "启动期间上下文已变化，旧版本快照失效，拒绝整批取得资格",
                    )
                    return None, ExecutionResult.denied(
                        op, "",
                        "上下文已变化，旧版本快照不得取得整批资格；未占用授权、零副作用",
                        permit_id=None,
                    )
                # D6-C：高风险不可逆动作整批一次性确认凭证核验 + 消费，先于整批授权
                #       占用；确认失败整批拒绝，不产生任何写入副作用。确认闸门仅 HOME
                #       模式生效（R4 §5.4），非 HOME 不扩大 CONFIRMED 凭证要求。
                if self._is_high_risk(fresh.mode, binding):
                    confirm_denied = self._verify_confirm(operation, binding, confirm)
                    if confirm_denied is not None:
                        self._record_permission_denied(
                            operation, "", binding, None, confirm_denied.reason,
                        )
                        return None, confirm_denied
                # 整批二次只读核验 + 原子占用一次；并发竞争 / 已占用由服务层抛错。
                # 模式 / 代际以重读权威快照为准。
                self._reverify_consume_grant(binding, fresh.mode, fresh.mode_version)
        except GrantError as exc:
            self._record_permission_denied(
                operation, "", binding, None, f"整批授权占用失败: {exc}",
            )
            return None, ExecutionResult.denied(
                op, "", f"整批授权占用失败: {exc}", permit_id=None,
            )
        except PermitError as exc:
            self._record_permission_denied(
                operation, "", binding, None, f"整批授权核验拒绝: {exc}",
            )
            return None, ExecutionResult.denied(
                op, "", f"整批授权核验拒绝: {exc}", permit_id=None,
            )

        ctx = self._BatchContext(self._anchor, binding, operation, object_ids)
        return ctx, None

    # ---- 唯一调用面 ----

    def execute(
        self,
        permit: Permit | None,
        operation: OperationKind,
        target: str | Path,
        payload: dict[str, Any] | None = None,
        *,
        subject: str | None = None,
        object_hash: str | None = None,
        binding: AuthorizationBinding | None = None,
        confirm: ConfirmCredential | None = None,
    ) -> ExecutionResult:
        payload = dict(payload or {})
        op = operation.value
        target_str = str(target)
        side_effect = is_side_effect(operation)

        # 持久化授权形态：已装配授权服务的写 / 副作用必须携带绑定快照；当场凭证
        # 由入口在持久化核验通过后内部签发，业务层不持签发动作、不自行构造许可。
        persisted = self._grant_service is not None and side_effect and binding is not None

        snap = None

        # 1. 持久化授权记录首次只读核验（D4）。仅写 / 副作用强制：
        #    - 已装配授权服务：必须携带绑定快照并经持久化记录核验；只读不占写授权。
        #    - 生产模式未装配授权服务：fail-closed，拒绝写 / 副作用，不退回旧当场
        #      凭证链放行。
        #    - 显式隔离测试模式（``isolated_test``）：保留 M5b 旧当场凭证链。
        if side_effect:
            if not self._isolated_test and self._audit_service is None:
                return ExecutionResult.denied(
                    op, target_str,
                    "生产模式未装配审计服务，拒绝写 / 副作用；审计不可用不得放行",
                    permit_id=None,
                )
            # 取可信当前快照（注册表优先 / 安全上下文回退）：首次只读核验与锁内
            # 二次核验共用同一份，本次执行只读一次，不在授权比对时二次回读 provider。
            try:
                snap = self._resolve_mode_snapshot()
            except SecurityContextUnavailableError as exc:
                self._record_permission_denied(
                    operation, target_str, binding, permit, str(exc),
                )
                return ExecutionResult.denied(op, target_str, str(exc), permit_id=None)
            if not self._mode_recognized(snap):
                self._record_permission_denied(
                    operation, target_str, binding, permit,
                    "当前运行模式无法识别，拒绝放行；模式核验不得跳过",
                )
                return ExecutionResult.denied(
                    op, target_str,
                    "当前运行模式无法识别，拒绝放行；模式核验不得跳过",
                    permit_id=None,
                )
            if self._grant_service is not None:
                denied = self._authorize_grant(operation, binding, snap.mode, snap.mode_version)
                if denied is not None:
                    self._record_permission_denied(
                        operation, target_str, binding, permit, denied.reason,
                    )
                    return denied
            elif not self._isolated_test:
                self._record_permission_denied(
                    operation, target_str, binding, permit,
                    "生产模式未装配持久化授权服务，拒绝写 / 副作用；旧当场凭证链不得作为生产放行",
                )
                return ExecutionResult.denied(
                    op, target_str,
                    "生产模式未装配持久化授权服务，拒绝写 / 副作用；"
                    "旧当场凭证链不得作为生产放行",
                    permit_id=None,
                )

        pid: str | None = None
        audit_handle: Any = None

        try:
            # 2. 当场凭证：持久化形态由入口内部签发；隔离测试形态沿用外部传入凭证。
            if persisted:
                permit = self._issue_internal_permit(
                    binding, operation, target_str, subject, object_hash
                )
            else:
                # 许可存在性 + 签发器真伪 / 完整性复核（防伪造、防篡改、防跨签发器复用）。
                if permit is None:
                    self._record_permission_denied(
                        operation, target_str, binding, None, "未持有许可",
                    )
                    return ExecutionResult.denied(op, target_str, "未持有许可", permit_id=None)
                if not self._issuer.verify(permit):
                    self._record_permission_denied(
                        operation, target_str, binding, permit,
                        "许可未经可信签发或已被篡改（伪造许可）",
                    )
                    return ExecutionResult.denied(
                        op, target_str, "许可未经可信签发或已被篡改（伪造许可）",
                        permit_id=permit.permit_id,
                    )

            pid = permit.permit_id
            subject = subject or permit.subject
            expected_hash = object_hash if object_hash is not None else permit.object_hash

            # 独立当前上下文：本次执行只读一次快照，模式 / 授权 / 版本同一份；
            # 不取自许可自身，也不在授权比对时二次回读 provider。副作用路径已在
            # 首次核验前解析快照，此处复用；只读路径再按需解析。
            if snap is None:
                snap = self._resolve_mode_snapshot()
            ctx_mode, ctx_auth = snap.mode, snap.authorization
            if not self._context.covers(permit.authorization, ctx_auth):
                raise AuthorizationMismatchError(
                    f"当前授权 {ctx_auth} 不覆盖许可要求 {permit.authorization}"
                )
            # 3. 要素校验：对象 / 操作 / 目标 / 模式 / 哈希（授权等级已在上一步独立核对）。
            permit.check(
                operation=operation,
                target=target_str,
                subject=subject,
                mode=ctx_mode,
                authorization=ctx_auth,
                object_hash=expected_hash,
                now=datetime.now(timezone.utc),
            )
            # D6 · 执行前审计：副作用前先可靠持久化执行意图（R4-1 三档来源）；
            # 审计库与 journal 均未持久化提交时阻断副作用，零写入。意图携带本次
            # 启动快照的模式版本号（B-1 版本栅栏留痕）。
            audit_handle, audit_denied = self._open_audit_intent(
                operation, target_str, binding, ctx_mode, permit,
                mode_version=str(snap.mode_version),
            )
            if audit_denied is not None:
                return audit_denied
            # 4. 执行前对象复核：文件操作走路径守卫 + 哈希；元数据写以 book_id 为目标，
            #    不经过文件路径守卫（记录存在性 / 并发核验由适配器在事务内完成）。
            is_db_op = operation is OperationKind.METADATA_WRITE
            if is_db_op:
                resolved = Path(target_str)
            else:
                resolved = self._guard.resolve(target)
                self._precheck_object(resolved, permit, expected_hash)
            # 5. 同一目标串行，避免两个许可并发改同一对象产生竞态。
            with self._target_lock(str(resolved)):
                # 5a. 资格登记临界区（B-1 整改，R4-2 §4.2.2）：版本核对 → 授权二次
                #     核验占用 → 当场许可消费 → STARTED 可靠持久化登记，全部在同一把
                #     注册表定序锁内完成；模式切换与资格登记竞争同一把锁，旧版本动作
                #     不得在切换生效后插入占用授权 / 消费许可 / 登记 STARTED。锁在资格
                #     登记成功或明确失败之后释放；业务副作用分发（_dispatch）留在锁外，
                #     不把整段执行放进全局模式锁。未装配注册表的兼容形态跳过该核对。
                with self._mode_lock:
                    # D-δ · OI-7：资格登记临界区内重读权威上下文快照，不沿用入口
                    # 快照 / 页面展示快照 / 任务创建时授权结果；重读后权威状态漂移
                    # （代际 / 模式 / 授权等级任一变化）即按旧快照失效拒绝，零副作用。
                    fresh = self._fresh_authoritative_snapshot(snap)
                    if self._snapshot_stale(snap, fresh) or not self._version_fresh(fresh):
                        self._record_permission_denied(
                            operation, target_str, binding, permit,
                            "启动期间上下文已变化，旧版本快照失效，拒绝取得启动资格",
                        )
                        self._close_audit_intent(
                            audit_handle, Outcome.DENIED,
                            "上下文变化后旧版本快照失效，未取得启动资格、未占用授权",
                        )
                        return ExecutionResult.denied(
                            op, target_str,
                            "上下文已变化，旧版本快照不得取得启动资格；未占用授权、零副作用",
                            permit_id=pid,
                        )
                    # 授权等级覆盖在临界区内按重读快照复核：授权被缩小后旧许可不得放行。
                    if not self._context.covers(permit.authorization, fresh.authorization):
                        raise AuthorizationMismatchError(
                            f"当前授权 {fresh.authorization} 不覆盖许可要求 {permit.authorization}"
                        )
                    # 5a'. D6-C：高风险不可逆动作须持有效一次性确认凭证（Source.CONFIRMED）；
                    #      核验与一次性消费在同一资格登记临界区内完成，先于授权占用 /
                    #      许可消费。确认失败即阻断，不产生副作用，也不回滚 D5 ONCE 契约。
                    if self._is_high_risk(fresh.mode, binding):
                        confirm_denied = self._verify_confirm(operation, binding, confirm)
                        if confirm_denied is not None:
                            self._record_permission_denied(
                                operation, target_str, binding, permit, confirm_denied.reason,
                            )
                            self._close_audit_intent(
                                audit_handle, Outcome.DENIED, confirm_denied.reason,
                            )
                            return confirm_denied
                    # 5b. 副作用前二次只读核验 + 持久化记录原子占用（D4）：同一临界区内
                    #     重读记录状态 / 绑定，未被撤销 / 过期 / 漂移后再条件更新占用；
                    #     占用失败不产生副作用。已装配授权服务且携带绑定快照时执行；
                    #     生产缺服务已在首次核验 fail-closed，不会到达此处。模式 / 代际
                    #     以临界区重读的权威快照为准，不用入口快照。
                    if self._grant_service is not None and side_effect and binding is not None:
                        self._reverify_consume_grant(binding, fresh.mode, fresh.mode_version)
                    # 6. 原子消费：校验与扣减在许可自身锁内完成，并发第二次拒绝。
                    with self._lock:
                        permit.consume(datetime.now(timezone.utc))
                    # 6b. 启动资格登记（STARTED ≠ 副作用落地，R4-3）：同一临界区内可靠
                    #     持久化 STARTED；取得资格不等于物理副作用已落地，崩溃恢复以
                    #     实际痕迹核对为准，不凭 STARTED 推断成功。A-2：STARTED 必须在
                    #     可靠载体持久化成功才放行分发；登记失败即阻断，不把调用返回 /
                    #     内存状态当作已登记。许可已按 ONCE 消费，此处不回滚、不篡改 D5
                    #     单次契约，结果留待受控核查。
                    if audit_handle is not None:
                        started = self._audit_service.mark_started(
                            audit_handle.intent_id, mode_version=str(fresh.mode_version),
                        )
                        if not started:
                            self._close_audit_intent(
                                audit_handle, Outcome.FAILED,
                                "启动资格登记持久化失败，阻断副作用分发；授权已消费，待受控核查",
                            )
                            return ExecutionResult.failed(
                                op, target_str,
                                "STARTED 未可靠持久化，阻断副作用；授权已消费、不回滚 ONCE 契约，待受控核查",
                                permit_id=pid,
                            )
                # 7. 签发单次执行凭证并分发内部适配器（锁外，不持有全局模式锁）。
                ticket = self._sign_ticket(permit.permit_id, operation, str(resolved))
                result = self._dispatch(permit, ticket, operation, resolved, payload)
                # 8. 业务结果回写意图记录；业务结果与审计状态两维分离记账（R4 §3.3）。
                self._close_audit_intent(audit_handle, result.outcome, result.reason)
                return result
        except SecurityContextUnavailableError as exc:
            if audit_handle is None:
                self._record_permission_denied(
                    operation, target_str, binding, permit, f"安全上下文拒绝: {exc}",
                )
            self._close_audit_intent(audit_handle, Outcome.DENIED, f"安全上下文拒绝: {exc}")
            return ExecutionResult.denied(op, target_str, f"安全上下文拒绝: {exc}", permit_id=pid)
        except PermitError as exc:
            if audit_handle is None:
                self._record_permission_denied(
                    operation, target_str, binding, permit, str(exc),
                )
            self._close_audit_intent(audit_handle, Outcome.DENIED, str(exc))
            return ExecutionResult.denied(op, target_str, str(exc), permit_id=pid)
        except PathGuardError as exc:
            if audit_handle is None:
                self._record_permission_denied(
                    operation, target_str, binding, permit, f"路径复核拒绝: {exc}",
                )
            self._close_audit_intent(audit_handle, Outcome.DENIED, f"路径复核拒绝: {exc}")
            return ExecutionResult.denied(op, target_str, f"路径复核拒绝: {exc}", permit_id=pid)
        except (GatewayError, ArchiveError, MetadataGatewayError, OSError) as exc:
            self._close_audit_intent(audit_handle, Outcome.FAILED, str(exc))
            return ExecutionResult.failed(op, target_str, str(exc), permit_id=pid)
        except Exception as exc:  # noqa: BLE001 - 未预期异常归为状态不确定
            self._close_audit_intent(audit_handle, Outcome.UNCERTAIN, f"未预期异常，状态不确定: {exc}")
            return ExecutionResult.uncertain(
                op, target_str, f"未预期异常，状态不确定: {exc}", permit_id=pid
            )

    def execute_in_batch(
        self,
        batch_ctx: _BatchContext,
        operation: OperationKind,
        target: str | Path,
        payload: dict[str, Any] | None = None,
        *,
        subject: str | None = None,
        object_hash: str | None = None,
    ) -> ExecutionResult:
        """批次上下文内逐对象执行：归属 + 对象集合核验后签发当场凭证并分发。

        持久化授权已在 :meth:`begin_batch` 整批核验并占用一次；本方法只做：
        入口锚点归属核验、批次动作一致性、单对象归属授权集合、当场凭证要素
        校验与单次分发。**不再回库核验 / 重复消费持久化授权**；对象越界、上下文
        跨入口复用、动作不符一律 fail-closed，不产生副作用。
        """
        payload = dict(payload or {})
        op = operation.value
        target_str = str(target)

        # 1. 上下文归属：必须由本入口构造；跨入口 / 自造句柄锚点不符即拒绝。
        if not isinstance(batch_ctx, self._BatchContext) or batch_ctx._anchor is not self._anchor:
            self._record_permission_denied(
                operation, target_str, None, None, "批次上下文不属于本执行入口，拒绝执行",
            )
            return ExecutionResult.denied(
                op, target_str, "批次上下文不属于本执行入口，拒绝执行", permit_id=None,
            )
        # 2. 批次动作一致性：上下文绑定动作须与本次分发一致。
        if batch_ctx.operation is not operation:
            self._record_permission_denied(
                operation, target_str, batch_ctx.binding, None, "批次动作与上下文绑定动作不符",
            )
            return ExecutionResult.denied(
                op, target_str, "批次动作与上下文绑定动作不符", permit_id=None,
            )
        # 3. 单对象归属授权整批集合（防替换 / 扩大 / 集合漂移绕过）。
        book_id = target_str
        try:
            batch_ctx.ensure_object(book_id)
        except PermitError as exc:
            self._record_permission_denied(
                operation, target_str, batch_ctx.binding, None, str(exc),
            )
            return ExecutionResult.denied(op, target_str, str(exc), permit_id=None)

        binding = batch_ctx.binding
        permit = self._issue_internal_permit(
            binding, operation, target_str, subject or book_id, object_hash,
        )
        pid = permit.permit_id
        subject = subject or permit.subject
        expected_hash = object_hash if object_hash is not None else permit.object_hash
        audit_handle: Any = None

        try:
            snap = self._resolve_mode_snapshot()
            ctx_mode, ctx_auth = snap.mode, snap.authorization
            if not self._context.covers(permit.authorization, ctx_auth):
                raise AuthorizationMismatchError(
                    f"当前授权 {ctx_auth} 不覆盖许可要求 {permit.authorization}"
                )
            permit.check(
                operation=operation,
                target=target_str,
                subject=subject,
                mode=ctx_mode,
                authorization=ctx_auth,
                object_hash=expected_hash,
                now=datetime.now(timezone.utc),
            )
            # 批次逐对象执行：每个对象在副作用前单独持久化执行意图（R4 §4.2.2 第 6 条），
            # 意图携带本次启动快照的模式版本号（B-1 版本栅栏留痕）。
            audit_handle, audit_denied = self._open_audit_intent(
                operation, target_str, binding, ctx_mode, permit,
                mode_version=str(snap.mode_version),
            )
            if audit_denied is not None:
                return audit_denied
            is_db_op = operation is OperationKind.METADATA_WRITE
            resolved = Path(target_str) if is_db_op else self._guard.resolve(target)
            if not is_db_op:
                self._precheck_object(resolved, permit, expected_hash)

            with self._target_lock(str(resolved)):
                # 资格登记临界区（B-1 整改）：版本核对 → 当场许可消费 → STARTED 可靠
                # 持久化登记，同一把注册表定序锁内完成；持久化授权已在 begin_batch
                # 整批占用，此处不重复占用。切换生效后尚未取得资格的对象不得继续
                # 启动，也不能因整批授权已占用而绕过版本栅栏。分发留锁外。
                with self._mode_lock:
                    # D-δ · OI-7：临界区内重读权威上下文快照；整批授权虽已占用，
                    # 上下文切换 / 授权缩小后尚未取得资格的对象不得继续启动。
                    fresh = self._fresh_authoritative_snapshot(snap)
                    if self._snapshot_stale(snap, fresh) or not self._version_fresh(fresh):
                        self._record_permission_denied(
                            operation, target_str, binding, permit,
                            "启动期间上下文已变化，旧版本快照失效，拒绝该对象取得启动资格",
                        )
                        self._close_audit_intent(
                            audit_handle, Outcome.DENIED,
                            "上下文变化后旧版本快照失效，该对象未取得启动资格",
                        )
                        return ExecutionResult.denied(
                            op, target_str,
                            "上下文已变化，旧版本快照对象不得取得启动资格；未分发副作用",
                            permit_id=pid,
                        )
                    if not self._context.covers(permit.authorization, fresh.authorization):
                        raise AuthorizationMismatchError(
                            f"当前授权 {fresh.authorization} 不覆盖许可要求 {permit.authorization}"
                        )
                    # 持久化授权已在 begin_batch 整批占用；此处只消费当场单次凭证。
                    with self._lock:
                        permit.consume(datetime.now(timezone.utc))
                    # A-2：STARTED 可靠持久化成功才分发；失败阻断，许可已消费不回滚 ONCE 契约。
                    if audit_handle is not None:
                        started = self._audit_service.mark_started(
                            audit_handle.intent_id, mode_version=str(fresh.mode_version),
                        )
                        if not started:
                            self._close_audit_intent(
                                audit_handle, Outcome.FAILED,
                                "启动资格登记持久化失败，阻断副作用分发；授权已消费，待受控核查",
                            )
                            return ExecutionResult.failed(
                                op, target_str,
                                "STARTED 未可靠持久化，阻断副作用；授权已消费、不回滚 ONCE 契约，待受控核查",
                                permit_id=pid,
                            )
                ticket = self._sign_ticket(permit.permit_id, operation, str(resolved))
                result = self._dispatch(permit, ticket, operation, resolved, payload)
                self._close_audit_intent(audit_handle, result.outcome, result.reason)
                return result
        except SecurityContextUnavailableError as exc:
            if audit_handle is None:
                self._record_permission_denied(
                    operation, target_str, binding, permit, f"安全上下文拒绝: {exc}",
                )
            self._close_audit_intent(audit_handle, Outcome.DENIED, f"安全上下文拒绝: {exc}")
            return ExecutionResult.denied(op, target_str, f"安全上下文拒绝: {exc}", permit_id=pid)
        except PermitError as exc:
            if audit_handle is None:
                self._record_permission_denied(
                    operation, target_str, binding, permit, str(exc),
                )
            self._close_audit_intent(audit_handle, Outcome.DENIED, str(exc))
            return ExecutionResult.denied(op, target_str, str(exc), permit_id=pid)
        except PathGuardError as exc:
            if audit_handle is None:
                self._record_permission_denied(
                    operation, target_str, binding, permit, f"路径复核拒绝: {exc}",
                )
            self._close_audit_intent(audit_handle, Outcome.DENIED, f"路径复核拒绝: {exc}")
            return ExecutionResult.denied(op, target_str, f"路径复核拒绝: {exc}", permit_id=pid)
        except (GatewayError, ArchiveError, MetadataGatewayError, OSError) as exc:
            self._close_audit_intent(audit_handle, Outcome.FAILED, str(exc))
            return ExecutionResult.failed(op, target_str, str(exc), permit_id=pid)
        except Exception as exc:  # noqa: BLE001 - 未预期异常归为状态不确定
            self._close_audit_intent(audit_handle, Outcome.UNCERTAIN, f"未预期异常，状态不确定: {exc}")
            return ExecutionResult.uncertain(
                op, target_str, f"未预期异常，状态不确定: {exc}", permit_id=pid
            )

    def verify_grant_only(
        self,
        operation: OperationKind,
        binding: AuthorizationBinding | None,
    ) -> ExecutionResult | None:
        """持久化授权只读核验（不占用、不消费）；通过返回 ``None``，否则拒绝结果。

        供无副作用路径（如空变更）在早退前完成授权有效性 / 绑定一致性核验：
        核验通过不占用一次性授权；缺授权 / 伪造 / 撤销 / 过期 / 漂移一律拒绝。
        模式适用性同样按可信快照核验（R4 §4.1），不沿用切换后的旧例外授权。
        """
        try:
            snap = self._resolve_mode_snapshot()
        except SecurityContextUnavailableError as exc:
            denied = ExecutionResult.denied(
                operation.value, "", f"安全上下文不可用，拒绝只读核验: {exc}",
                permit_id=None,
            )
            self._record_permission_denied(operation, "", binding, None, str(exc))
            return denied
        if not self._mode_recognized(snap):
            denied = ExecutionResult.denied(
                operation.value, "",
                "当前运行模式无法识别，拒绝只读核验；模式核验不得跳过",
                permit_id=None,
            )
            self._record_permission_denied(
                operation, "", binding, None,
                "当前运行模式无法识别，拒绝只读核验",
            )
            return denied
        denied = self._authorize_grant(operation, binding, snap.mode, snap.mode_version)
        if denied is not None:
            self._record_permission_denied(operation, "", binding, None, denied.reason)
        return denied

    # ---- 内部：模式快照与版本栅栏（D6-B · B-1）----

    def _resolve_mode_snapshot(self) -> ContextSnapshot:
        """取当前模式快照；优先注册表，未装配回退既有安全上下文二元组。

        上下文不可用 / 提供者异常 / 权威来源读取异常抛 ``SecurityContextUnavailableError``，
        由上层收口为保守拒绝；不把不可用状态当作放行。注册表读取异常同样收敛为
        不可用，不沿通用异常路径落到状态不确定（D-δ fail-closed）。
        """
        if self._mode_registry is not None:
            try:
                snap = self._mode_registry.snapshot()
            except Exception as exc:  # noqa: BLE001 - 权威来源读取失败 fail-closed
                raise SecurityContextUnavailableError(
                    f"权威上下文读取失败: {exc}"
                ) from exc
            if not snap.is_available:
                raise SecurityContextUnavailableError("当前安全上下文不可用")
            return snap
        # 兼容隔离形态：回退既有二元组上下文，版本号记 0（无版本栅栏定序）。
        ctx_mode, ctx_auth = self._context.current()
        return ContextSnapshot(
            mode=ctx_mode, authorization=ctx_auth, available=True,
            raw_mode=ctx_mode, mode_version=0,
        )

    def _fresh_authoritative_snapshot(self, entry_snap: ContextSnapshot) -> ContextSnapshot:
        """资格登记临界区内重读权威快照（D-δ · OI-7 执行前权威上下文重验）。

        副作用分发前在同一把注册表定序锁内重读注册表当前快照；读取异常 / 不可用 /
        模式不可识别即 fail-closed 抛不可用错误。返回的新快照若与入口快照在代际 /
        模式 / 授权等级上不一致，由调用方按旧快照失效处理，不得沿用入口快照放行。
        未装配注册表的兼容 / 隔离形态原样返回入口快照，不新增权威来源。
        """
        if self._mode_registry is None:
            return entry_snap
        try:
            fresh = self._mode_registry.snapshot()
        except Exception as exc:  # noqa: BLE001 - 权威来源重读失败 fail-closed
            raise SecurityContextUnavailableError(
                f"权威上下文重读失败: {exc}"
            ) from exc
        if not fresh.is_available:
            raise SecurityContextUnavailableError("当前安全上下文不可用")
        if not self._mode_recognized(fresh):
            raise SecurityContextUnavailableError("当前运行模式无法识别")
        return fresh

    @staticmethod
    def _snapshot_stale(entry_snap: ContextSnapshot, fresh: ContextSnapshot) -> bool:
        """重读快照与入口快照是否已不一致（代际 / 模式 / 授权等级任一漂移）。"""
        return (
            fresh.mode_version != entry_snap.mode_version
            or fresh.mode != entry_snap.mode
            or fresh.authorization != entry_snap.authorization
        )

    def _version_fresh(self, snap: ContextSnapshot) -> bool:
        """注册表装配时核对快照版本仍为当前版本；未装配返回 True（兼容跳过）。"""
        if self._mode_registry is None:
            return True
        return self._mode_registry.current_version() == snap.mode_version

    def _mode_recognized(self, snap: ContextSnapshot) -> bool:
        """当前运行模式是否可归一到明确 HOME / OFFICE。

        注册表装配的生产链路：空串 / None / 未知枚举 / 非法串 / 无法归一的模式一律
        判为不可识别，由上层 fail-closed 拒绝；不把“模式无法识别”当成“无需模式核验”。
        未装配注册表的兼容二元组形态与显式隔离测试形态不做该判定，保留既有口径。
        """
        if self._mode_registry is None or self._isolated_test:
            return True
        return normalize_mode(snap.mode) is not None

    def _grant_mode_arg(self, ctx_mode: str | None) -> str | None:
        """转发授权服务的模式参数：兼容形态（未装配注册表）与显式隔离测试形态不传
        ``expected_mode``，由服务层按既有口径跳过；生产形态传可信当前快照模式。
        """
        if self._mode_registry is None or self._isolated_test:
            return None
        return ctx_mode

    def _grant_version_arg(self, ctx_version: Any) -> str | None:
        """转发授权服务的模式代际参数：兼容 / 隔离形态不传；生产形态传可信当前版本号。"""
        if self._mode_registry is None or self._isolated_test:
            return None
        return None if ctx_version is None else str(ctx_version)

    # ---- 内部：审计生命周期（D6 · R4 §3.1 / §3.4）----

    def _open_audit_intent(
        self,
        operation: OperationKind,
        target_str: str,
        binding: AuthorizationBinding | None,
        ctx_mode: str,
        permit: Permit | None,
        mode_version: str = "",
    ) -> tuple[Any, ExecutionResult | None]:
        """副作用前持久化执行意图（三档可靠来源，R4-1）。

        返回 ``(handle, None)`` 表示意图已可靠持久化；``(None, denied)`` 表示
        执行前审计不可用（审计库与 journal 均未取得可靠持久化提交），必须
        阻断副作用、零写入，且不伪造一条已持久化记录。隔离测试形态保留既有
        兼容豁免，不强制装配审计服务。
        """
        audit = self._audit_service
        if audit is None or self._isolated_test:
            return None, None
        # 只读查询不是受保护写副作用，不登记执行前意图，也不因审计不可用阻断。
        if operation is OperationKind.READ_ONLY_QUERY:
            return None, None
        object_summary = (
            [o.book_id for o in binding.normalized_objects()]
            if binding else [target_str]
        )
        handle = audit.begin_intent(
            task_id=binding.task_id if binding else None,
            grant_id=binding.grant_id if binding else None,
            source="entry",
            action=operation.value,
            category=binding.scope.value if binding else "",
            mode_snapshot=ctx_mode,
            mode_version=mode_version,
            object_summary=object_summary,
            preview_digest=binding.preview_digest if binding else "",
            detail={"target": target_str},
        )
        if not handle.persisted:
            return None, ExecutionResult.denied(
                operation.value, target_str,
                "执行前审计不可用（审计库与 journal 均未取得可靠持久化提交），拒绝副作用",
                permit_id=permit.permit_id if permit is not None else None,
            )
        return handle, None

    def _close_audit_intent(
        self, handle: Any, outcome: Outcome, reason: str = "",
    ) -> None:
        """业务结果回写意图记录；业务结果与审计状态两维分离记账（R4 §3.3）。"""
        if handle is None or self._audit_service is None:
            return
        self._audit_service.complete_intent(handle.intent_id, outcome, reason=reason)

    def _record_permission_denied(
        self,
        operation: OperationKind,
        target_str: str,
        binding: AuthorizationBinding | None,
        permit: Permit | None,
        reason: str,
    ) -> None:
        """前置拒绝点落 ``PERMISSION_DENIED`` 事件（A-4）。

        - 审计服务缺失 / 隔离豁免：不落库，不伪造一条已持久化记录；
        - 事件写入失败不改变业务拒绝结果分类，也不因补审计而放宽授权；
        - 敏感字段由 ``AuditService.redact`` 脱敏；本方法只记账，不占用 / 消费许可。
        """
        audit = self._audit_service
        if audit is None or self._isolated_test:
            return
        task_id = binding.task_id if binding else None
        grant_id = binding.grant_id if binding else None
        subject = binding.subject if binding else ""
        category = binding.scope.value if binding else ""
        try:
            audit.record_event(
                EVENT_PERMISSION_DENIED,
                grant_id=grant_id,
                task_id=task_id,
                subject=subject,
                category=category,
                action=operation.value,
                target=target_str,
                result="denied",
                reason=reason,
                detail={"permit_id": permit.permit_id if permit is not None else ""},
            )
        except Exception:  # noqa: BLE001 - 审计补写失败不影响业务拒绝分类
            return

    # ---- 内部 ----

    @staticmethod
    def _is_home_mode(mode: Any) -> bool:
        """当前上下文是否为 HOME 模式（归一化枚举 / 字符串）。

        R4 §5.4 / T22：CONFIRMED 一次性确认凭证通道仅作用于 **HOME** 高风险动作；
        OFFICE 受控 / 禁止动作由准入矩阵与既有授权 / 版本核验兜底，不套用 HOME 确认闸门。
        """
        if isinstance(mode, policy.Mode):
            return mode is policy.Mode.HOME
        if isinstance(mode, str):
            return mode.strip().lower() == policy.Mode.HOME.value
        return False

    @classmethod
    def _is_high_risk(cls, mode: Any, binding: AuthorizationBinding | None) -> bool:
        """是否须持有效一次性确认凭证（**仅 HOME 模式** + 高风险不可逆动作集合）。

        模式与动作两个维度同时满足才进入确认闸门；非 HOME 模式即使动作落在集合内，
        也不扩大要求 CONFIRMED 凭证（R4 §5.4、§8.4 第 1 条；不自行扩大受控集合）。
        """
        return (
            binding is not None
            and cls._is_home_mode(mode)
            and policy.is_high_risk_action(binding.action)
        )

    def _verify_confirm(
        self,
        operation: OperationKind,
        binding: AuthorizationBinding,
        confirm: ConfirmCredential | None,
    ) -> ExecutionResult | None:
        """高风险动作确认凭证核验 + 一次性消费；通过返回 ``None``，否则返回拒绝结果。

        核验与消费在确认服务内受控存储条件更新完成；不替代执行层当场授权核验，
        两者分别记账。确认失败不擅自回滚 D5 ONCE / ``max_uses=1`` 契约。
        """
        op = operation.value
        if self._confirm_service is None:
            return ExecutionResult.denied(
                op, "", "生产模式未装配确认凭证服务，拒绝高风险不可逆动作二次确认",
                permit_id=None,
            )
        if confirm is None:
            return ExecutionResult.denied(
                op, "", "高风险不可逆动作缺少有效确认凭证（Source.CONFIRMED），拒绝执行",
                permit_id=None,
            )
        try:
            self._confirm_service.verify_and_consume(
                confirm,
                task_id=binding.task_id,
                grant_id=binding.grant_id,
                action=binding.action,
                scope=binding.scope,
                objects=binding.normalized_objects(),
                preview_digest=binding.preview_digest,
                target_drive=binding.target_drive,
                target_path=binding.target_path,
            )
        except ConfirmError as exc:
            return ExecutionResult.denied(op, "", f"确认凭证核验失败: {exc}", permit_id=None)
        return None

    def _authorize_grant(
        self, operation: OperationKind, binding: AuthorizationBinding | None,
        ctx_mode: str | None, ctx_version: Any = None,
    ) -> ExecutionResult | None:
        """持久化授权首次只读核验；通过返回 ``None``，否则返回拒绝结果。

        ``ctx_mode`` 来自可信当前快照（注册表 / 安全上下文），授权签发模式快照须与之
        一致；模式切换后旧例外授权不得沿用（R4 §4.1 / §4.3）。
        """
        op = operation.value
        if binding is None:
            return ExecutionResult.denied(
                op, "", "缺少持久化授权绑定：受保护副作用须持授权记录", permit_id=None,
            )
        if not binding.grant_id:
            return ExecutionResult.denied(op, "", "授权记录句柄为空", permit_id=None)
        mapped = map_action(binding.action)
        if mapped is None:
            return ExecutionResult.denied(
                op, "", f"动作 {binding.action.value} 本批未开放 / 无法映射", permit_id=None,
            )
        if mapped is not operation:
            return ExecutionResult.denied(
                op, "", "授权动作与本次分发层不一致", permit_id=None,
            )
        try:
            self._grant_service.verify(
                binding.grant_id,
                task_id=binding.task_id,
                objects=binding.normalized_objects(),
                action=binding.action,
                scope=binding.scope,
                target_drive=binding.target_drive,
                target_path=binding.target_path,
                param_digest=binding.param_digest,
                preview_digest=binding.preview_digest,
                expected_mode=self._grant_mode_arg(ctx_mode),
                expected_mode_version=self._grant_version_arg(ctx_version),
            )
        except GrantError as exc:
            return ExecutionResult.denied(
                op, "", f"持久化授权核验失败: {exc}", permit_id=None,
            )
        return None

    def _reverify_consume_grant(
        self, binding: AuthorizationBinding, ctx_mode: str | None,
        ctx_version: Any = None,
    ) -> None:
        """锁内二次只读核验后原子占用持久化记录；任一不符抛 ``GrantError``。

        模式适用性在同一资格登记临界区内复核（与 D6-B 版本栅栏同一把定序锁），
        不在版本核对之后留下可被切换插入的空档。
        """
        self._grant_service.verify(
            binding.grant_id,
            task_id=binding.task_id,
            objects=binding.normalized_objects(),
            action=binding.action,
            scope=binding.scope,
            target_drive=binding.target_drive,
            target_path=binding.target_path,
            param_digest=binding.param_digest,
            preview_digest=binding.preview_digest,
            expected_mode=self._grant_mode_arg(ctx_mode),
            expected_mode_version=self._grant_version_arg(ctx_version),
        )
        # 数据库条件更新原子占用；并发竞争 / 已占用由服务层抛 GrantConsumedError。
        # 模式不符由服务层经受控过期路径转失效待重验，不占用、不留半消费状态。
        self._grant_service.consume(
            binding.grant_id,
            task_id=binding.task_id,
            objects=binding.normalized_objects(),
            action=binding.action,
            scope=binding.scope,
            target_drive=binding.target_drive,
            target_path=binding.target_path,
            param_digest=binding.param_digest,
            preview_digest=binding.preview_digest,
            expected_mode=self._grant_mode_arg(ctx_mode),
            expected_mode_version=self._grant_version_arg(ctx_version),
        )

    def _sign_ticket(
        self, permit_id: str, operation: OperationKind, target: str
    ) -> ExecutionTicket:
        """入口私有签发单次执行凭证；票据 ID 先固定再用入口秘密签名。

        本方法不对外暴露，业务层没有可用的通用票据签名接口。
        """
        ticket_id = uuid.uuid4().hex
        provisional = ExecutionTicket._signed(
            permit_id=permit_id,
            operation=operation,
            target=target,
            entry_id=self._entry_id,
            entry_tag="",
            ticket_id=ticket_id,
        )
        tag = hmac.new(
            self._entry_secret, provisional.payload().encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return ExecutionTicket._signed(
            permit_id=permit_id,
            operation=operation,
            target=target,
            entry_id=self._entry_id,
            entry_tag=tag,
            ticket_id=ticket_id,
        )

    def _target_lock(self, target: str) -> threading.RLock:
        with self._lock:
            lock = self._target_locks.get(target)
            if lock is None:
                lock = threading.RLock()
                self._target_locks[target] = lock
            return lock

    def _precheck_object(
        self, resolved: Path, permit: Permit, expected_hash: str | None
    ) -> None:
        """执行前复核对象：存在性与身份 / 版本哈希；授权后对象变化即拒绝。"""
        if expected_hash is None:
            return
        if not resolved.exists():
            raise PermitError(f"目标对象不存在: {resolved}")
        actual = self._hash.hash_file(resolved)
        if actual != expected_hash:
            from .errors import ObjectHashMismatchError

            raise ObjectHashMismatchError(f"授权后对象哈希变化: {resolved}")

    def _dispatch(
        self,
        permit: Permit,
        ticket: ExecutionTicket,
        operation: OperationKind,
        target: Path,
        payload: dict[str, Any],
    ) -> ExecutionResult:
        op = operation.value

        if operation is OperationKind.READ_ONLY_QUERY:
            data = self._gateway.read_bytes(target)
            return ExecutionResult.success(op, str(target), payload=data, permit_id=permit.permit_id)

        if operation is OperationKind.METADATA_WRITE:
            if self._metadata is None:
                return ExecutionResult.denied(
                    op, str(target), "元数据写适配器未装配（隔离库未提供）",
                    permit_id=permit.permit_id,
                )
            action = payload.get("action", "update")
            if action == "update":
                data = self._metadata.update_book(ticket, payload)
            elif action == "undo":
                data = self._metadata.apply_undo(ticket, payload)
            else:
                return ExecutionResult.denied(
                    op, str(target), f"未知元数据动作: {action}",
                    permit_id=permit.permit_id,
                )
            return ExecutionResult.success(
                op, str(target), payload=data, permit_id=permit.permit_id
            )

        if operation is OperationKind.WRITE:
            if payload.get("create_only"):
                # 创建式归档写入：目标须不存在，已存在拒绝且不改原文件。
                p = self._gateway.write_bytes_new(target, payload["data"])
            elif "data" in payload:
                p = self._gateway.write_bytes(target, payload["data"])
            else:
                p = self._gateway.write_text(
                    target, payload["text"], payload.get("encoding", "utf-8")
                )
            return ExecutionResult.success(op, str(target), payload=str(p), permit_id=permit.permit_id)

        if operation is OperationKind.DESTRUCTIVE:
            action = payload.get("action", "delete")
            if action == "delete":
                self._gateway.delete(target, ticket)
                return ExecutionResult.success(op, str(target), payload="deleted", permit_id=permit.permit_id)
            if action == "overwrite":
                self._gateway.overwrite_replace(target, payload["staged"], ticket)
                return ExecutionResult.success(op, str(target), payload="replaced", permit_id=permit.permit_id)
            if action == "archive_replace":
                self._archive.safe_replace(target, payload["staged"], ticket)
                return ExecutionResult.success(op, str(target), payload="archived", permit_id=permit.permit_id)
            return ExecutionResult.denied(op, str(target), f"未知副作用动作: {action}", permit_id=permit.permit_id)

        # REMOTE_DOWNLOAD 及其余远端操作本批未开放。
        return ExecutionResult.denied(
            op, str(target), "该操作类型本批未开放", permit_id=permit.permit_id
        )

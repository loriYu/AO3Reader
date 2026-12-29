"""受控例外授权服务（批次 D · D3：授权模型与持久化）。

承接 D5 设计稿 §4 授权状态机、§5 持久化数据模型、§7.2 完整绑定项：

- 授权生命周期：``REQUESTED → PENDING_CONFIRM → ISSUED → CONSUMED``；
  ``REJECTED / REVOKED / EXPIRED / MISMATCH`` 为终态，**不含 ``EXECUTED``**；
- 一次授权严格绑定：明确对象 + 操作类型 + 范围 + 目标云盘 / 路径 + 预览摘要 +
  参数规范化摘要 + 对象哈希 / 版本 / 大小快照；
- 一次性授权（``lifecycle=ONCE``，``max_uses=1``）在副作用前原子占用，
  ``CONSUMED`` 永久终态，不可重复消费；并发第二次拒绝；
- 进程重启后未消费的一次性授权一律转 ``EXPIRED``，不复用、不自动重放；
- 完整性凭证为进程内 HMAC（随机 32B secret，不落库、不跨进程），仅防进程内
  业务层自造 / 篡改授权记录；不防御直接改库（设计稿 §5.6.3 诚实边界）。

边界（D3 不越界）：
- 本服务只落授权意图、范围与占用状态；当场执行许可（``Permit``）仍由签发器在
  执行前核验通过后签发，授权记录不替代许可凭证（§5.5）；
- M5b 执行入口要素复核归 D4，M6 任务重验 / 恢复挂钩归 D5，审计事件落库归 D6；
- 不连接真实云盘，不写正式库 / 正式资料目录。
"""

from __future__ import annotations

import enum
import hashlib
import hmac as hmac_mod
import json
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import and_, select, update
from sqlalchemy.exc import SQLAlchemyError

from . import errors, policy
from .context_events import GRANT_REVOKED, ContextEvent
from .permit import compute_tag
from .signing import (
    SIGNING_FORMAT_VERSION,
    SigningKeySet,
    SigningMaterial,
    SigningMaterialError,
)

# 授权侧状态常量（与 ``library.orm`` 映射同源字符串；本地副本用于解除
# security → library 的包级导入环，ORM 行类在方法内延迟导入）。
STATUS_REQUESTED = "requested"
STATUS_PENDING_CONFIRM = "pending_confirm"
STATUS_ISSUED = "issued"
STATUS_CONSUMED = "consumed"
STATUS_REJECTED = "rejected"
STATUS_REVOKED = "revoked"
STATUS_EXPIRED = "expired"
STATUS_MISMATCH = "mismatch"
LIFECYCLE_ONCE = "once"
# 本批仅支持一次性授权；TASK / TTL 生命周期与多次授权归后续专题，遇到即拒绝，
# 不保留不完整的伪支持（设计稿 §3 生命周期维度为枚举预留，本批不实现）。
SUPPORTED_LIFECYCLES = frozenset({LIFECYCLE_ONCE})
# 本批单次授权允许次数上限（与 max_uses 绑定）；多次使用不支持。
SUPPORTED_MAX_USES = 1
TERMINAL_STATUSES = frozenset({
    STATUS_CONSUMED, STATUS_REJECTED, STATUS_REVOKED,
    STATUS_EXPIRED, STATUS_MISMATCH,
})

# ---- 完整性字段分类（P0-3）----
# A 类：必须受完整性 HMAC 保护的安全 / 绑定字段，纳入 integrity_tag 载荷；
# B 类：只能通过受控状态转换修改的业务状态字段；普通调用方不得直接更新；
# C 类：可由任务侧更新的执行结果字段——本批 auth_grants 表不含 C 类字段，
#   执行结果 SUCCESS / FAILED / UNCERTAIN 记于 task_results，经 grant_id / task_id
#   关联，不回写授权表（§4.3 修订）。
#
# | 字段 | 分类 | 说明 |
# | --- | --- | --- |
# | expires_at | A + B | 授权有效期绑定要素；签发前由请求设定，签发后不可被普通调用方延长；纳入载荷 |
# | uses_remaining | A + B | 剩余次数；初值由签发设定，只能经 consume 原子扣减，不能经普通更新恢复；纳入载荷 |
# | snapshot_json | A | 快照包（版本号 / updated_at / 大小 / 参数摘要）；纳入载荷 |
# | object_digest | A | 对象集合摘要（book_id/file_id/hash/size/version）；由明细行派生，纳入载荷 |
# | preview_digest | A | 确认所绑定预览快照摘要；纳入载荷 |
# | param_digest | A | 执行参数规范化摘要；纳入载荷 |
# | status | B（纳入载荷） | 授权侧状态机字段，只能经受控转换推进；纳入载荷以便检出进程内状态回退篡改 |
# | issued_at | B（纳入载荷） | 签发时间，confirm 受控写入；纳入载荷 |
# | consumed_at | B（纳入载荷） | 占用时间，consume 受控写入；纳入载荷 |
# | reject_reason | B | 受控失效 / 拒绝原因；不纳入 HMAC 载荷（非安全绑定要素） |


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: datetime | None) -> datetime | None:
    """SQLite 读回的 datetime 为 naive；统一按 UTC 归一化为 aware 再比较。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


_orm_cache: Any = None


def _ORM() -> Any:
    """延迟导入 ORM 模块并缓存，解除 security → library 的包级导入环。

    运行时方法内取用映射类；模块加载期不反向初始化 library 包，避免
    library → writer → security.entry_point → security 包初始化的循环。
    """
    global _orm_cache
    if _orm_cache is None:
        from ..library import orm as _orm
        _orm_cache = _orm
    return _orm_cache


def _resolve_grant_signing(
    *,
    material: "SigningMaterial | None",
    secret: bytes | None,
    issuer_ref: str | None,
) -> tuple["SigningMaterial | None", bytes, str]:
    """由统一装配材料解析秘密 / 身份；多来源不一致 fail-closed。"""
    if material is None:
        resolved_secret = secret if secret is not None else secrets.token_bytes(32)
        resolved_ref = issuer_ref or uuid.uuid4().hex
        return None, resolved_secret, resolved_ref
    if not isinstance(material, SigningMaterial):
        raise SigningMaterialError("material 必须为 SigningMaterial")
    if secret is not None and secret != material.secret:
        raise SigningMaterialError("注入秘密与 SigningMaterial 不一致")
    if issuer_ref is not None and issuer_ref != material.issuer_ref:
        raise SigningMaterialError("注入 issuer_ref 与 SigningMaterial 不一致")
    return material, material.secret, material.issuer_ref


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


@dataclass(frozen=True)
class GrantObject:
    """授权绑定的单个对象快照（book_id / file_id + 哈希 / 大小 / 版本）。"""

    book_id: str
    file_id: str = ""
    object_hash: str = ""
    size: int = 0
    version_snapshot: str = ""


@dataclass(frozen=True)
class GrantRecord:
    """授权记录只读视图（不可变；运行态在库行内）。"""

    grant_id: str
    mode: str
    category: str
    action: str
    scope: str
    source: str
    lifecycle: str
    target_drive: str
    target_path: str
    status: str
    task_id: str | None
    issued_at: datetime | None
    confirmed_at: datetime | None
    consumed_at: datetime | None
    expires_at: datetime | None
    max_uses: int
    uses_remaining: int
    preview_digest: str
    param_digest: str
    snapshot_json: str
    issuer_ref: str
    reject_reason: str
    created_at: datetime | None
    objects: tuple[GrantObject, ...] = field(default_factory=tuple)


# 状态转换白名单（设计稿 §4.3）；终态不可被静默改写。
_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    STATUS_REQUESTED: frozenset({
        STATUS_PENDING_CONFIRM,
        STATUS_REJECTED,
        STATUS_REVOKED,
        STATUS_EXPIRED,
    }),
    STATUS_PENDING_CONFIRM: frozenset({
        STATUS_ISSUED,
        STATUS_REJECTED,
        STATUS_REVOKED,
        STATUS_EXPIRED,
        STATUS_MISMATCH,
    }),
    STATUS_ISSUED: frozenset({
        STATUS_CONSUMED,
        STATUS_REJECTED,
        STATUS_REVOKED,
        STATUS_EXPIRED,
        STATUS_MISMATCH,
    }),
}


class GrantService:
    """受控例外授权服务：签发、绑定、状态机、一次性占用与重启失效。"""

    def __init__(
        self,
        db: Any,
        *,
        max_exception_objects: int = policy.DEFAULT_MAX_EXCEPTION_OBJECTS,
        secret: bytes | None = None,
        issuer_ref: str | None = None,
        bus: Any | None = None,
        material: SigningMaterial | None = None,
        previous_material: SigningMaterial | None = None,
    ) -> None:
        self._db = db
        self._max_objects = max_exception_objects
        # 统一装配材料解析：生产形态由受信任入口注入同一份 SigningMaterial；
        # 未注入材料时的随机秘密仅为 / 测试接缝，不构成跨进程分发。
        self._material, self._secret, self._issuer_ref = _resolve_grant_signing(
            material=material, secret=secret, issuer_ref=issuer_ref,
        )
        self._keyset = SigningKeySet(
            current=self._material or SigningMaterial.from_parts(
                self._secret, self._issuer_ref, uuid.uuid4().hex,
                SIGNING_FORMAT_VERSION,
            ),
            previous=previous_material,
        )
        self._lock = threading.RLock()
        # 可选进程内事件总线（D-β）；撤销终态后发布通知事件。总线只做通知，
        # 不参与授权状态机定序，也不替代执行前当场核验；未注入保持既有行为。
        self._bus = bus

    @property
    def issuer_id(self) -> str:
        return self._issuer_ref

    # ======================================================================
    # 签发流程：请求 → 预览固化 → 确认签发
    # ======================================================================

    def submit_request(
        self,
        *,
        mode: Any,
        action: Any,
        scope: Any,
        source: Any,
        objects: Sequence[GrantObject | dict[str, Any]],
        category: Any = None,
        target_drive: str = "",
        target_path: str = "",
        task_id: str | None = None,
        lifecycle: str = LIFECYCLE_ONCE,
        max_uses: int = 1,
        expires_at: datetime | None = None,
        params: dict[str, Any] | None = None,
    ) -> GrantRecord:
        """第一步 / 第二步：登记授权请求（``REQUESTED``）并校验绑定要素。

        只登记意图与范围，不生成预览摘要、不签发可用授权；对象明细在此绑定。
        未知枚举要素 / 例外硬约束不符一律保守拒绝，不落可放行的请求。
        """
        mode_enum = _parse_enum(mode, policy.Mode)
        action_enum = _parse_enum(action, policy.Action)
        scope_enum = _parse_enum(scope, policy.Scope)
        source_enum = _parse_enum(source, policy.Source)
        if mode_enum is None:
            raise errors.GrantInvalidStateError(f"未知运行模式: {mode!r}")
        if action_enum is None:
            raise errors.GrantInvalidStateError(f"未知操作类型: {action!r}")
        if scope_enum is None:
            raise errors.GrantInvalidStateError(f"未知范围: {scope!r}")
        if source_enum is None:
            raise errors.GrantInvalidStateError(f"未知授权来源: {source!r}")

        expected_category = policy.action_category(action_enum)
        if category is not None:
            category_enum = _parse_enum(category, policy.Category)
            if category_enum is None or category_enum is not expected_category:
                raise errors.GrantInvalidStateError("类别与操作类型不一致")

        # 生命周期 / 允许次数硬约束：全部在数据库写入前校验，非法请求不落库。
        lifecycle_value = self._validate_lifecycle(lifecycle)
        self._validate_max_uses(max_uses)

        normalized_objects = self._normalize_objects(objects)
        self._validate_scope_hard_constraints(
            mode_enum, action_enum, scope_enum, source_enum, normalized_objects,
        )

        grant_id = uuid.uuid4().hex
        now = _utcnow()
        param_digest = self._param_digest(params) if params else ""
        target_drive = target_drive or ""
        target_path = target_path or ""

        with self._db.session() as s:
            row = _ORM().AuthGrantRow(
                grant_id=grant_id,
                mode_snapshot=mode_enum.value,
                category=expected_category.value,
                action=action_enum.value,
                scope_kind=scope_enum.value,
                source=source_enum.value,
                lifecycle=lifecycle_value,
                target_drive=target_drive,
                target_path=target_path,
                status=STATUS_REQUESTED,
                task_id=task_id,
                expires_at=expires_at,
                max_uses=SUPPORTED_MAX_USES,
                uses_remaining=SUPPORTED_MAX_USES,
                param_digest=param_digest,
                issuer_ref=self._issuer_ref,
                created_at=now,
            )
            s.add(row)
            self._insert_objects(s, grant_id, normalized_objects)
            s.flush()
            self._write_integrity_tag(s, row, normalized_objects)
            return self._load_record(s, grant_id)

    def finalize_preview(
        self,
        grant_id: str,
        *,
        objects: Sequence[GrantObject | dict[str, Any]],
        snapshot_json: str = "",
        params: dict[str, Any] | None = None,
        target_drive: str | None = None,
        target_path: str | None = None,
    ) -> GrantRecord:
        """第三步：固化预览快照，请求转 ``PENDING_CONFIRM``。

        重新绑定对象明细并计算预览摘要 / 参数摘要；对象集合、哈希、版本任一
        变化即替换旧明细并刷新摘要，不在确认时静默沿用旧预览。
        """
        normalized_objects = self._normalize_objects(objects)
        with self._db.session() as s:
            row = self._get_row(s, grant_id)
            self._assert_transition(row, STATUS_PENDING_CONFIRM)

            if target_drive is not None:
                row.target_drive = target_drive or ""
            if target_path is not None:
                row.target_path = target_path or ""

            mode_enum = _parse_enum(row.mode_snapshot, policy.Mode)
            action_enum = _parse_enum(row.action, policy.Action)
            scope_enum = _parse_enum(row.scope_kind, policy.Scope)
            self._validate_scope_hard_constraints(
                mode_enum, action_enum, scope_enum,
                _parse_enum(row.source, policy.Source), normalized_objects,
            )

            self._replace_objects(s, grant_id, normalized_objects)
            row.preview_digest = self._preview_digest(
                row.mode_snapshot, row.action, row.scope_kind,
                row.target_drive, row.target_path, normalized_objects,
            )
            row.param_digest = self._param_digest(params) if params else row.param_digest
            row.snapshot_json = snapshot_json or ""
            row.status = STATUS_PENDING_CONFIRM
            self._write_integrity_tag(s, row, normalized_objects)
            return self._load_record(s, grant_id)

    def confirm(
        self, grant_id: str, *, now: datetime | None = None,
        mode_version: str | None = None,
    ) -> GrantRecord:
        """第四步：用户确认预览快照，``PENDING_CONFIRM → ISSUED``。

        签发前先做完整性校验：对象明细与摘要必须一致、标签不得被篡改；
        不一致时拒绝签发，不在授权数据已不一致的情况下出 ISSUED。
        """
        moment = now or _utcnow()
        with self._db.session() as s:
            row = self._get_row(s, grant_id)
            self._check_integrity(row, s)
            self._assert_transition(row, STATUS_ISSUED)
            row.status = STATUS_ISSUED
            row.issued_at = moment
            row.confirmed_at = moment
            row.uses_remaining = row.max_uses
            if mode_version is not None:
                # 绑定签发时可信模式代际（registry 进程内版本号）；纳入既有快照包
                # 与完整性载荷，切换后代际不符即失效，往返后旧授权不得复活。
                row.snapshot_json = self._snapshot_pack(row.snapshot_json, mode_version)
            self._write_integrity_tag(s, row, self._load_objects(s, grant_id))
            return self._load_record(s, grant_id)

    # ======================================================================
    # 失效 / 撤销 / 漂移 / 拒绝
    # ======================================================================

    def revoke(self, grant_id: str, reason: str) -> GrantRecord:
        """撤销授权（用户 / 系统）；终态授权不可再改写。"""
        return self._mark_terminal(grant_id, STATUS_REVOKED, reason)

    def reject(self, grant_id: str, reason: str) -> GrantRecord:
        """核验不通过 / 执行被拒，转 ``REJECTED`` 终态。"""
        return self._mark_terminal(grant_id, STATUS_REJECTED, reason)

    def mark_mismatch(self, grant_id: str, reason: str) -> GrantRecord:
        """对象 / 哈希 / 参数 / 版本快照漂移，转 ``MISMATCH`` 终态。"""
        return self._mark_terminal(grant_id, STATUS_MISMATCH, reason)

    def expire(self, grant_id: str, reason: str) -> GrantRecord:
        """过期 / 预览过期 / 重启失效，转 ``EXPIRED`` 终态。"""
        return self._mark_terminal(grant_id, STATUS_EXPIRED, reason)

    def _mark_terminal(self, grant_id: str, status: str, reason: str) -> GrantRecord:
        with self._db.session() as s:
            row = self._get_row(s, grant_id)
            self._assert_transition(row, status)
            row.status = status
            row.reject_reason = reason or row.reject_reason
            self._write_integrity_tag(s, row, self._load_objects(s, grant_id))
            record = self._load_record(s, grant_id)
        self._publish_terminal(record)
        return record

    def _publish_terminal(self, record: GrantRecord) -> None:
        # 撤销终态后在会话外发布通知事件；发布失败不回滚状态、不恢复旧授权。
        # 事件只携带白名单字段（grant_id / 终态），不含凭证、摘要、路径等敏感信息。
        # 其余终态（拒绝 / 漂移 / 过期）不属于本批撤销事件范围，保持既有静默口径。
        if self._bus is None:
            return
        if record.status != STATUS_REVOKED:
            return
        self._bus.publish(ContextEvent(
            kind=GRANT_REVOKED, version=0, subject=record.grant_id,
            grant_id=record.grant_id,
        ))

    def _expire_on_mode_mismatch(self, grant_id: str) -> None:
        """模式切换后适用性失效：经既有受控过期路径转 EXPIRED（写完整性标签）。

        并发下已被另一线程 / 占用路径转入终态时不覆盖、不抛错，保留原拒绝错误
        上抛；状态转换仍走既有状态机白名单与完整性标签，不直接改库。
        """
        try:
            self._mark_terminal(
                grant_id, STATUS_EXPIRED,
                "模式切换：授权签发模式与当前上下文模式不符，失效待重验",
            )
        except errors.GrantInvalidStateError:
            pass

    # ======================================================================
    # 核验与一次性占用
    # ======================================================================

    def verify(
        self,
        grant_id: str,
        *,
        task_id: str | None,
        objects: Sequence[GrantObject | dict[str, Any]],
        action: Any,
        scope: Any,
        target_drive: str,
        target_path: str,
        param_digest: str,
        preview_digest: str,
        now: datetime | None = None,
        expected_mode: str | None = None,
        expected_mode_version: str | None = None,
    ) -> GrantRecord:
        """执行前只读核验：存在、ISSUED、未过期 / 未消费 / 未撤销、绑定项逐项一致。

        不占用授权；任一不符即抛对应拒绝错误，不产生副作用。完整绑定项口径见
        设计稿 §7.2。
        """
        moment = now or _utcnow()
        expected_objects = self._normalize_objects(objects)
        try:
            with self._db.session() as s:
                row = self._get_row(s, grant_id)
                self._check_integrity(row, s)
                self._assert_active_issued(row, moment)
                self._check_bindings(
                    s, row, task_id=task_id, objects=expected_objects, action=action,
                    scope=scope, target_drive=target_drive, target_path=target_path,
                    param_digest=param_digest, preview_digest=preview_digest,
                )
                try:
                    self._check_mode_snapshot(row, expected_mode, expected_mode_version)
                except errors.GrantModeMismatchError:
                    # 模式切换后适用性失效：经既有受控过期路径转 EXPIRED（写完整性
                    # 标签），不被续跑继承；核验事务回滚，不留半消费状态。
                    self._expire_on_mode_mismatch(grant_id)
                    raise
                return self._load_record(s, grant_id)
        except errors.GrantError:
            raise
        except SQLAlchemyError as exc:
            # 持久层失败（锁超时 / 连接 / 磁盘 / 事务中断 / 状态不一致）fail-closed；
            # 会话上下文已在异常路径回滚，不留半核验状态，不伪造核验通过。
            raise errors.GrantPersistenceUnavailableError(
                f"授权 {grant_id} 核验持久化失败，拒绝放行: {exc}"
            ) from exc

    def consume(
        self,
        grant_id: str,
        *,
        task_id: str | None,
        objects: Sequence[GrantObject | dict[str, Any]],
        action: Any,
        scope: Any,
        target_drive: str,
        target_path: str,
        param_digest: str,
        preview_digest: str,
        now: datetime | None = None,
        expected_mode: str | None = None,
        expected_mode_version: str | None = None,
    ) -> GrantRecord:
        """副作用前原子占用：核验通过后 ``ISSUED → CONSUMED``，写 ``consumed_at``。

        原子性以数据库条件更新 + 影响行数为准（不只依赖进程内 RLock）：
        仅当库内行仍为 ``ISSUED`` 且 ``uses_remaining > 0`` 时更新才成功，
        ``rowcount != 1`` 判定为并发竞争 / 已被占用，回滚并抛明确错误。
        跨 Service 实例 / 跨连接竞争由 SQLite 写锁串行化保证至多一个成功；
        进程内 ``self._lock`` 只负责同实例多线程串行，不构成跨进程互斥，跨进程
        线性化以持久层条件更新 CAS 为准。
        ``CONSUMED`` 永久终态；占用与执行结果分离：占用成功不代表副作用已落定。
        """
        moment = now or _utcnow()
        expected_objects = self._normalize_objects(objects)
        with self._lock:
            try:
                with self._db.session() as s:
                    row = self._get_row(s, grant_id)
                    self._check_integrity(row, s)
                    self._assert_active_issued(row, moment)
                    try:
                        self._check_mode_snapshot(row, expected_mode, expected_mode_version)
                    except errors.GrantModeMismatchError:
                        self._expire_on_mode_mismatch(grant_id)
                        raise
                    self._check_bindings(
                        s, row, task_id=task_id, objects=expected_objects, action=action,
                        scope=scope, target_drive=target_drive, target_path=target_path,
                        param_digest=param_digest, preview_digest=preview_digest,
                    )
                    orm = _ORM()
                    stmt = (
                        update(orm.AuthGrantRow)
                        .where(
                            and_(
                                orm.AuthGrantRow.grant_id == grant_id,
                                orm.AuthGrantRow.status == STATUS_ISSUED,
                                orm.AuthGrantRow.uses_remaining > 0,
                            )
                        )
                        .values(
                            status=STATUS_CONSUMED,
                            uses_remaining=0,
                            consumed_at=moment,
                        )
                    )
                    result = s.execute(stmt)
                    if result.rowcount != 1:
                        # 并发竞争失败或授权已被占用；事务回滚，不留半消费状态。
                        raise errors.GrantConsumedError(
                            f"授权 {grant_id} 已被占用 / 并发竞争失败，不可再次消费"
                        )
                    s.refresh(row)
                    self._write_integrity_tag(s, row, self._load_objects(s, grant_id))
                    return self._load_record(s, grant_id)
            except errors.GrantError:
                raise
            except SQLAlchemyError as exc:
                # 持久层失败（锁超时 / 连接 / 磁盘 / 事务中断 / 状态不一致）fail-closed；
                # 会话上下文已在异常路径回滚，不留半完成消费，不伪造消费成功。
                raise errors.GrantPersistenceUnavailableError(
                    f"授权 {grant_id} 占用持久化失败，拒绝放行: {exc}"
                ) from exc

    # ======================================================================
    # 重启恢复（设计稿 §5.6.1 / §7.4）
    # ======================================================================

    # 重启恢复矩阵（P0-4）：未消费、可被继续取用的状态重启后一律失效；
    # 终态保持不变，不被恢复为可执行状态。
    _RESTART_INVALIDATING = frozenset({
        STATUS_REQUESTED,
        STATUS_PENDING_CONFIRM,
        STATUS_ISSUED,
    })

    def recover_after_restart(self, *, now: datetime | None = None) -> int:
        """启动恢复：未消费的一次性授权一律转 ``EXPIRED``，不恢复成可执行状态。

        状态矩阵：
        - ``REQUESTED`` / ``PENDING_CONFIRM`` / ``ISSUED``（未消费）→ ``EXPIRED``；
        - ``CONSUMED`` 保持终态，不复用；
        - ``REJECTED`` / ``REVOKED`` / ``EXPIRED`` / ``MISMATCH`` 终态保持不变；
        - 不自动重放关联任务；需继续时重新预览 / 确认 / 签发。

        返回转失效的授权条数。
        """
        expired = 0
        with self._db.session() as s:
            stmt = select(_ORM().AuthGrantRow).where(
                _ORM().AuthGrantRow.lifecycle == LIFECYCLE_ONCE,
                _ORM().AuthGrantRow.status.in_(list(self._RESTART_INVALIDATING)),
            )
            for row in s.scalars(stmt).all():
                row.status = STATUS_EXPIRED
                row.reject_reason = "进程重启：未消费一次性授权失效，须重新预览 / 确认 / 授权"
                row.uses_remaining = 0
                self._write_integrity_tag(s, row, self._load_objects(s, row.grant_id))
                expired += 1
        return expired

    # ======================================================================
    # 查询
    # ======================================================================

    def get(self, grant_id: str) -> Optional[GrantRecord]:
        with self._db.session() as s:
            return self._load_record(s, grant_id)

    def list_grants(self, *, status: str | None = None) -> list[GrantRecord]:
        with self._db.session() as s:
            stmt = select(_ORM().AuthGrantRow).order_by(
                _ORM().AuthGrantRow.created_at.asc(), _ORM().AuthGrantRow.grant_id.asc(),
            )
            if status is not None:
                stmt = stmt.where(_ORM().AuthGrantRow.status == status)
            return [self._load_record(s, row.grant_id) for row in s.scalars(stmt).all()]

    # ======================================================================
    # 内部：硬约束 / 状态 / 绑定核验
    # ======================================================================

    @staticmethod
    def _validate_lifecycle(lifecycle: Any) -> str:
        """校验生命周期类型；本批仅 ONCE，TASK / TTL 与非法值写入前拒绝。"""
        if isinstance(lifecycle, enum.Enum):
            value = getattr(lifecycle, "value", lifecycle)
        else:
            value = lifecycle
        if not isinstance(value, str):
            raise errors.GrantLifecycleNotSupportedError(f"非法生命周期: {lifecycle!r}")
        normalized = value.strip().lower()
        if normalized not in SUPPORTED_LIFECYCLES:
            raise errors.GrantLifecycleNotSupportedError(
                f"生命周期 {value!r} 本批不支持（仅 ONCE）"
            )
        return normalized

    @staticmethod
    def _validate_max_uses(max_uses: Any) -> None:
        """校验允许次数；本批仅 1 次。0 / 负数 / 非整数 / 多次均写入前拒绝。"""
        if isinstance(max_uses, bool) or not isinstance(max_uses, int):
            raise errors.GrantUsesInvalidError(f"允许次数必须为整数: {max_uses!r}")
        if max_uses < 1:
            raise errors.GrantUsesInvalidError(f"允许次数不得为 0 或负数: {max_uses}")
        if max_uses > SUPPORTED_MAX_USES:
            raise errors.GrantUsesInvalidError(
                f"多次授权本批不支持（上限 {SUPPORTED_MAX_USES}）: {max_uses}"
            )

    def _validate_scope_hard_constraints(
        self,
        mode: policy.Mode,
        action: policy.Action,
        scope: policy.Scope,
        source: policy.Source,
        objects: list[GrantObject],
    ) -> None:
        """例外通道硬约束（§4.1）：服务层签发前校验；执行层复核归 D4。"""
        is_exception = source is policy.Source.EXCEPTION and mode is policy.Mode.OFFICE
        if scope is policy.Scope.ALL:
            if is_exception:
                raise errors.GrantScopeForbiddenError("OFFICE 例外禁止全库 / 目录 / 分类范围")
            # HOME 常规批量 ALL 不展开对象明细。
            return
        if not objects:
            raise errors.GrantObjectsEmptyError("SINGLE / SELECTED 范围对象明细必须非空")
        if is_exception:
            if action not in policy.EXCEPTION_ALLOWED_ACTIONS:
                raise errors.GrantActionNotAllowedError(
                    f"动作 {action.value} 不在第一版例外白名单内"
                )
            if scope is policy.Scope.SINGLE and len(objects) != 1:
                raise errors.GrantScopeForbiddenError("SINGLE 范围必须恰好绑定 1 个对象")
            if scope is policy.Scope.SELECTED and len(objects) > self._max_objects:
                raise errors.GrantObjectLimitError(
                    f"例外对象数量 {len(objects)} 超出上限 {self._max_objects}"
                )

    def _assert_transition(self, row: _ORM().AuthGrantRow, target: str) -> None:
        if row.status in TERMINAL_STATUSES:
            raise errors.GrantInvalidStateError(
                f"授权 {row.grant_id} 已处终态 {row.status}，不可改写"
            )
        if target == row.status:
            # 同态刷新：预览在确认前可重新固化（对象 / 快照变化后重算摘要），
            # 不视为跨状态转换。
            return
        allowed = _ALLOWED_TRANSITIONS.get(row.status, frozenset())
        if target not in allowed:
            raise errors.GrantInvalidStateError(
                f"授权 {row.grant_id} 状态 {row.status} 不可转 {target}"
            )

    def _assert_active_issued(self, row: _ORM().AuthGrantRow, now: datetime) -> None:
        if row.status == STATUS_CONSUMED:
            raise errors.GrantConsumedError(f"授权 {row.grant_id} 已消费，不可再次使用")
        if row.status == STATUS_REVOKED:
            raise errors.GrantRevokedError(f"授权 {row.grant_id} 已撤销")
        if row.status == STATUS_EXPIRED:
            raise errors.GrantExpiredError(f"授权 {row.grant_id} 已失效")
        if row.status == STATUS_MISMATCH:
            raise errors.GrantMismatchError(f"授权 {row.grant_id} 快照漂移，已失效")
        if row.status == STATUS_REJECTED:
            raise errors.GrantInvalidStateError(f"授权 {row.grant_id} 已被拒绝")
        if row.status != STATUS_ISSUED:
            raise errors.GrantInvalidStateError(f"授权 {row.grant_id} 状态 {row.status} 不可执行")
        expires_at = _as_aware(row.expires_at)
        if expires_at is not None and now > expires_at:
            # 核验发现过期：只读拒绝，不在当前核验事务内回写终态（避免异常回滚
            # 把落库状态一并撤回）；重启恢复 / 显式 expire 才落 EXPIRED 终态。
            raise errors.GrantExpiredError(f"授权 {row.grant_id} 已过期")

    @staticmethod
    def _mode_label(raw: Any) -> Optional[str]:
        """归一模式串为规范值（home/office）；未知 / 空返回 ``None``（保守拒绝）。"""
        if isinstance(raw, policy.Mode):
            return raw.value
        if isinstance(raw, str):
            v = raw.strip().lower()
            for m in policy.Mode:
                if m.value == v:
                    return m.value
        return None

    @staticmethod
    def _snapshot_pack(snapshot_json: str, mode_version: str) -> str:
        """把签发模式代际并入既有快照包 JSON；非 JSON 旧载荷包入 legacy 键。"""
        pack: dict[str, Any] = {}
        raw_pack = (snapshot_json or "").strip()
        if raw_pack:
            try:
                parsed = json.loads(raw_pack)
                if isinstance(parsed, dict):
                    pack.update(parsed)
                else:
                    pack["legacy"] = parsed
            except (ValueError, TypeError):
                pack["legacy"] = raw_pack
        pack["mode_version"] = str(mode_version)
        return json.dumps(pack, sort_keys=True)

    @staticmethod
    def _snapshot_mode_version(snapshot_json: str) -> str | None:
        """读取快照包绑定的签发模式代际；缺失 / 非 JSON 返回 None。"""
        raw_pack = (snapshot_json or "").strip()
        if not raw_pack:
            return None
        try:
            parsed = json.loads(raw_pack)
        except (ValueError, TypeError):
            return None
        if isinstance(parsed, dict) and "mode_version" in parsed:
            return str(parsed["mode_version"])
        return None

    def _check_mode_snapshot(
        self, row: Any, expected_mode: str | None,
        expected_mode_version: str | None = None,
    ) -> None:
        """授权签发模式快照与当前上下文模式一致性核验（R4 §4.1 / §4.3）。

        ``expected_mode`` 由执行入口从可信快照（注册表 / 安全上下文）取入；隔离 / 兼容
        形态不传则跳过。模式不符即抛 ``GrantModeMismatchError``，切换后不得沿用旧例外授权。
        """
        if expected_mode is None:
            return
        current = self._mode_label(expected_mode)
        # 生产上下文声称提供模式但无法归一到 HOME/OFFICE（空串 / 未知枚举 / 非法串）：
        # fail-closed 拒绝，不把“模式无法识别”当成“无需模式核验”。兼容形态由入口在
        # 转发前不传 expected_mode（None），不走此分支。
        if current is None:
            raise errors.GrantModeMismatchError(
                f"当前上下文模式 {expected_mode!r} 无法识别，拒绝按旧授权放行"
            )
        issued = self._mode_label(row.mode_snapshot)
        if issued is None or issued != current:
            raise errors.GrantModeMismatchError(
                f"授权签发模式 {row.mode_snapshot!r} 与当前上下文模式 {expected_mode!r} 不符，"
                "模式切换后不得沿用旧例外授权"
            )
        # 模式代际核对（R4 §4.1）：生产形态传入当前可信 registry 版本号；授权签发
        # 时绑定的代际与当前代际不符（含一次往返后版本递增）即拒绝并受控失效，旧
        # 授权不得仅凭模式字符串重新相等而复活。兼容形态不传代际，跳过。
        if expected_mode_version is not None:
            issued_gen = self._snapshot_mode_version(row.snapshot_json)
            if issued_gen is None or issued_gen != str(expected_mode_version):
                raise errors.GrantModeMismatchError(
                    f"授权签发模式代际 {issued_gen!r} 与当前代际 {expected_mode_version!r} 不符，"
                    "模式切换后旧授权不得沿用、不得往返复活"
                )

    def _check_bindings(
        self,
        s: Any,
        row: _ORM().AuthGrantRow,
        *,
        task_id: str | None,
        objects: list[GrantObject],
        action: Any,
        scope: Any,
        target_drive: str,
        target_path: str,
        param_digest: str,
        preview_digest: str,
    ) -> None:
        action_enum = _parse_enum(action, policy.Action)
        scope_enum = _parse_enum(scope, policy.Scope)
        if action_enum is None or action_enum.value != row.action:
            raise errors.GrantMismatchError("操作类型与授权绑定不符")
        if scope_enum is None or scope_enum.value != row.scope_kind:
            raise errors.GrantMismatchError("范围与授权绑定不符")
        if row.task_id is not None and row.task_id != (task_id or ""):
            raise errors.GrantMismatchError("任务 ID 与授权绑定不符，授权不跨任务复用")
        if row.target_drive != (target_drive or ""):
            raise errors.GrantMismatchError("目标云盘与授权绑定不符")
        if row.target_path != (target_path or ""):
            raise errors.GrantMismatchError("目标路径与授权绑定不符")
        if row.param_digest != (param_digest or ""):
            raise errors.GrantMismatchError("执行参数摘要与授权快照不符")
        if row.preview_digest != (preview_digest or ""):
            raise errors.GrantMismatchError("预览摘要与授权快照不符")

        bound = self._load_objects(s, row.grant_id)
        if not self._objects_equal(bound, objects):
            raise errors.GrantMismatchError("对象集合 / 哈希 / 版本与授权快照不符")

    # ======================================================================
    # 内部：对象明细 / 摘要 / 完整性
    # ======================================================================

    @staticmethod
    def _normalize_objects(
        objects: Sequence[GrantObject | dict[str, Any]],
    ) -> list[GrantObject]:
        normalized: list[GrantObject] = []
        for item in objects:
            if isinstance(item, GrantObject):
                obj = item
            else:
                obj = GrantObject(
                    book_id=str(item.get("book_id", "")),
                    file_id=str(item.get("file_id") or ""),
                    object_hash=str(item.get("object_hash") or ""),
                    size=int(item.get("size") or 0),
                    version_snapshot=str(item.get("version_snapshot") or ""),
                )
            if not obj.book_id:
                continue
            normalized.append(obj)
        return normalized

    @staticmethod
    def _objects_signature(objects: list[GrantObject]) -> str:
        ordered = sorted(objects, key=lambda o: (o.book_id, o.file_id))
        return "\u001f".join(
            f"{o.book_id}|{o.file_id}|{o.object_hash}|{o.size}|{o.version_snapshot}"
            for o in ordered
        )

    @classmethod
    def _objects_digest(cls, objects: list[GrantObject]) -> str:
        return hashlib.sha256(cls._objects_signature(objects).encode("utf-8")).hexdigest()

    @staticmethod
    def _param_digest(params: dict[str, Any]) -> str:
        canonical = json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def _preview_digest(
        cls, mode: str, action: str, scope: str,
        target_drive: str, target_path: str, objects: list[GrantObject],
    ) -> str:
        parts = [mode, action, scope, target_drive or "", target_path or "",
                 cls._objects_digest(objects)]
        return hashlib.sha256("\u001f".join(parts).encode("utf-8")).hexdigest()

    def _insert_objects(
        self, s: Any, grant_id: str, objects: list[GrantObject],
    ) -> None:
        for obj in objects:
            s.add(_ORM().AuthGrantObjectRow(
                row_id=uuid.uuid4().hex,
                grant_id=grant_id,
                book_id=obj.book_id,
                file_id=obj.file_id,
                object_hash=obj.object_hash,
                size=obj.size,
                version_snapshot=obj.version_snapshot,
                matched=True,
            ))

    def _replace_objects(
        self, s: Any, grant_id: str, objects: list[GrantObject],
    ) -> None:
        old = s.scalars(
            select(_ORM().AuthGrantObjectRow).where(
                _ORM().AuthGrantObjectRow.grant_id == grant_id
            )
        ).all()
        for row in old:
            s.delete(row)
        self._insert_objects(s, grant_id, objects)

    def _load_objects(self, s: Any, grant_id: str) -> list[GrantObject]:
        rows = s.scalars(
            select(_ORM().AuthGrantObjectRow)
            .where(_ORM().AuthGrantObjectRow.grant_id == grant_id)
            .order_by(_ORM().AuthGrantObjectRow.book_id.asc())
        ).all()
        return [
            GrantObject(
                book_id=r.book_id, file_id=r.file_id, object_hash=r.object_hash,
                size=r.size, version_snapshot=r.version_snapshot,
            )
            for r in rows
        ]

    @staticmethod
    def _objects_equal(a: list[GrantObject], b: list[GrantObject]) -> bool:
        def key(o: GrantObject) -> tuple[str, str, str, int, str]:
            return (o.book_id, o.file_id, o.object_hash, o.size, o.version_snapshot)
        return sorted(a, key=key) == sorted(b, key=key)

    @staticmethod
    def _iso(dt: datetime | None) -> str:
        if dt is None:
            return ""
        return _as_aware(dt).isoformat()

    def _integrity_payload(
        self, row: _ORM().AuthGrantRow, objects: list[GrantObject],
    ) -> str:
        # A 类安全 / 绑定字段 + 纳入保护的 B 类受控状态字段（见文件头分类表）。
        parts = [
            row.grant_id, row.mode_snapshot, row.category, row.action, row.scope_kind,
            row.source, row.lifecycle, row.target_drive, row.target_path,
            row.task_id or "", str(row.max_uses),
            self._iso(row.expires_at),
            str(row.uses_remaining),
            row.snapshot_json or "",
            row.preview_digest, row.param_digest,
            row.status,
            self._iso(row.issued_at), self._iso(row.consumed_at),
            self._objects_digest(objects),
        ]
        return "\u001f".join(parts)

    def _write_integrity_tag(
        self, s: Any, row: _ORM().AuthGrantRow, objects: list[GrantObject],
    ) -> None:
        row.integrity_tag = compute_tag(self._secret, self._integrity_payload(row, objects))

    def _check_integrity(self, row: _ORM().AuthGrantRow, s: Any) -> None:
        match = self._keyset.match(row.issuer_ref)
        if match is None:
            raise errors.GrantIntegrityError("授权签发身份不符 / 跨签发器复用")
        objects = self._load_objects(s, row.grant_id)
        expected = compute_tag(match.secret, self._integrity_payload(row, objects))
        if not hmac_mod.compare_digest(expected, row.integrity_tag or ""):
            raise errors.GrantIntegrityError("授权记录完整性校验失败：字段被篡改或重构造")

    def _get_row(self, s: Any, grant_id: str) -> _ORM().AuthGrantRow:
        row = s.get(_ORM().AuthGrantRow, grant_id)
        if row is None:
            raise errors.GrantNotFoundError(f"授权记录不存在: {grant_id}")
        return row

    def _load_record(self, s: Any, grant_id: str) -> GrantRecord:
        row = s.get(_ORM().AuthGrantRow, grant_id)
        if row is None:
            raise errors.GrantNotFoundError(f"授权记录不存在: {grant_id}")
        objects = tuple(
            GrantObject(
                book_id=r.book_id, file_id=r.file_id, object_hash=r.object_hash,
                size=r.size, version_snapshot=r.version_snapshot,
            )
            for r in s.scalars(
                select(_ORM().AuthGrantObjectRow)
                .where(_ORM().AuthGrantObjectRow.grant_id == grant_id)
                .order_by(_ORM().AuthGrantObjectRow.book_id.asc())
            ).all()
        )
        return GrantRecord(
            grant_id=row.grant_id, mode=row.mode_snapshot, category=row.category,
            action=row.action, scope=row.scope_kind, source=row.source,
            lifecycle=row.lifecycle, target_drive=row.target_drive,
            target_path=row.target_path, status=row.status, task_id=row.task_id,
            issued_at=row.issued_at, confirmed_at=row.confirmed_at,
            consumed_at=row.consumed_at, expires_at=row.expires_at,
            max_uses=row.max_uses, uses_remaining=row.uses_remaining,
            preview_digest=row.preview_digest, param_digest=row.param_digest,
            snapshot_json=row.snapshot_json, issuer_ref=row.issuer_ref,
            reject_reason=row.reject_reason, created_at=row.created_at, objects=objects,
        )

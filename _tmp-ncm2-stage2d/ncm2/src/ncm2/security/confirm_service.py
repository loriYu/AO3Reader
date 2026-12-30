"""D6-C：HOME 高风险动作一次性确认凭证服务（``Source.CONFIRMED`` 通道）。

职责边界（R4 §5.2 / §5.3 / §5.5）：

- 为云端删除 / 批量清理 / 覆盖替换等高风险不可逆动作生成绑定本次确认的一次性
  确认凭证；凭证绑定任务、授权、操作类型、范围、对象集合摘要、预览摘要与目标，
  不得跨操作 / 跨对象 / 跨范围复用；
- 执行前由执行入口在资格登记临界区内核验并一次性消费；并发重复提交同一凭证，
  数据库条件更新至多一个成功；伪造 / 跨任务 / 跨授权 / 跨对象 / 范围不符 / 摘要
  漂移 / 过期 / 二次使用 / 已消费重试一律 fail-closed，不产生业务副作用；
- 确认不替代执行层当场授权核验：确认消费与 D5 授权占用分别记账、分别核验；确认
  失败不擅自回滚 D5 ONCE / ``max_uses=1`` 契约，也不拆分子授权。

诚实边界：完整性 HMAC 为进程内随机秘密（不跨进程），仅防进程内业务层自造 / 篡改；
不防御直接改库（与 ``GrantService`` 同一诚实边界）。本服务不连接真实云盘，不写
正式库。
"""

from __future__ import annotations

import enum
import hashlib
import hmac as hmac_mod
import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import and_, update

from . import errors, policy
from .audit_service import EVENT_EXCEPTION_CONFIRM
from .permit import compute_tag
from .signing import SigningMaterial, SigningMaterialError

_STATUS_ISSUED = "issued"
_STATUS_CONSUMED = "consumed"

# 确认语境：
# - ``high_risk``：既有高风险不可逆动作（删除 / 批量清理 / 本地覆盖替换），走策略表
#   ``is_high_risk_action`` 闸门；
# - ``cloud_overwrite``：云端覆盖式上传。普通新增上传不经此通道；仅当预检发现远端
#   同名对象、确需覆盖 / 替换时签发。动作仍为 ``CLOUD_UPLOAD``，不把 CLOUD_UPLOAD
#   整体纳入高风险动作集合，也不复用 LOCAL_DESTRUCTIVE 类别。
_CONTEXT_HIGH_RISK = "high_risk"
_CONTEXT_CLOUD_OVERWRITE = "cloud_overwrite"

_orm_cache: Any = None


def _ORM() -> Any:
    """延迟导入 ORM 模块并缓存，解除 security → library 包级导入环（同 GrantService）。"""
    global _orm_cache
    if _orm_cache is None:
        from ..library import orm as _orm
        _orm_cache = _orm
    return _orm_cache


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: datetime | None) -> datetime | None:
    """SQLite 读回的 datetime 为 naive；统一按 UTC 归一化为 aware 再比较。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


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


def _normalize_objects(objects: Sequence[Any]) -> list[dict[str, Any]]:
    """归一化对象快照（与授权对象摘要同一签名口径），过滤空 book_id。"""
    normalized: list[dict[str, Any]] = []
    for item in objects:
        if isinstance(item, dict):
            book_id = str(item.get("book_id", ""))
            if not book_id:
                continue
            normalized.append({
                "book_id": book_id,
                "file_id": str(item.get("file_id") or ""),
                "object_hash": str(item.get("object_hash") or ""),
                "size": int(item.get("size") or 0),
                "version_snapshot": str(item.get("version_snapshot") or ""),
            })
        else:
            book_id = getattr(item, "book_id", "") or ""
            if not book_id:
                continue
            normalized.append({
                "book_id": str(book_id),
                "file_id": str(getattr(item, "file_id", "") or ""),
                "object_hash": str(getattr(item, "object_hash", "") or ""),
                "size": int(getattr(item, "size", 0) or 0),
                "version_snapshot": str(getattr(item, "version_snapshot", "") or ""),
            })
    return normalized


@dataclass(frozen=True)
class ConfirmCredential:
    """一次性确认凭证句柄（不可变快照，不含进程内秘密 / 完整性标签）。

    业务编排层可持有句柄传入执行入口；真伪、绑定一致性与一次性占用以受控
    存储内的行记录为准，句柄要素本身不构成可自造的可信凭证。
    """

    credential_id: str
    grant_id: str
    task_id: str
    action: str
    scope: str
    object_digest: str
    preview_digest: str
    target_drive: str
    target_path: str
    expires_at: datetime


class ConfirmService:
    """高风险动作确认凭证的签发、核验与一次性消费服务。"""

    def __init__(
        self, db: Any, audit_service: Any = None, *,
        material: SigningMaterial | None = None,
    ) -> None:
        self._db = db
        self._audit = audit_service
        if material is not None:
            if not isinstance(material, SigningMaterial):
                raise SigningMaterialError("material 必须为 SigningMaterial")
            # 生产形态：受信任装配入口注入同一份 SigningMaterial。
            self._secret = material.secret
            self._issuer_id = material.issuer_ref
        else:
            # 隔离 / 测试接缝：进程内随机秘密，不构成跨进程分发。
            self._secret = secrets.token_bytes(32)
            self._issuer_id = uuid.uuid4().hex
        self._lock = threading.RLock()

    # ---- 签发 ----

    def issue(
        self,
        *,
        grant_id: str,
        task_id: str | None,
        action: Any,
        scope: Any,
        objects: Sequence[Any],
        preview_digest: str,
        target_drive: str = "",
        target_path: str = "",
        ttl_seconds: int = 300,
        now: datetime | None = None,
        context: str = _CONTEXT_HIGH_RISK,
    ) -> ConfirmCredential:
        """为一次高风险不可逆动作签发一次性确认凭证。

        绑定要素：任务 / 授权 / 操作类型 / 范围 / 对象集合摘要 / 预览摘要 / 目标。

        ``context`` 取值：
        - ``high_risk``（默认）：既有高风险动作，必须命中策略表高风险集合；
        - ``cloud_overwrite``：云端覆盖式上传，动作仅限 ``CLOUD_UPLOAD``，其余动作
          拒绝签发。普通新增上传不进入本通道。
        """
        action_enum = _parse_enum(action, policy.Action)
        scope_enum = _parse_enum(scope, policy.Scope)
        if context not in (_CONTEXT_HIGH_RISK, _CONTEXT_CLOUD_OVERWRITE):
            raise errors.ConfirmMismatchError(f"非法确认语境: {context!r}")
        if action_enum is None:
            raise errors.ConfirmMismatchError("操作类型非法，无法签发确认凭证")
        if context == _CONTEXT_CLOUD_OVERWRITE:
            if action_enum is not policy.Action.CLOUD_UPLOAD:
                raise errors.ConfirmMismatchError(
                    "云端覆盖确认语境仅允许 CLOUD_UPLOAD，不走其他动作"
                )
        elif not policy.is_high_risk_action(action_enum):
            raise errors.ConfirmMismatchError(
                f"动作 {action!r} 不属于高风险确认范围，不走二次确认通道"
            )
        if scope_enum is None:
            raise errors.ConfirmMismatchError("授权范围非法，无法签发确认凭证")
        normalized = _normalize_objects(objects)
        if not normalized:
            raise errors.ConfirmMismatchError("确认对象集合为空，无法签发确认凭证")

        moment = now or _utcnow()
        expires_at = moment + timedelta(seconds=ttl_seconds)
        credential_id = uuid.uuid4().hex
        object_digest = self._objects_digest(normalized)
        orm = _ORM()

        with self._db.session() as s:
            row = orm.ConfirmCredentialRow(
                credential_id=credential_id,
                task_id=task_id or None,
                grant_id=grant_id or None,
                action=action_enum.value,
                scope_kind=scope_enum.value,
                target_drive=target_drive or "",
                target_path=target_path or "",
                object_digest=object_digest,
                preview_digest=preview_digest or "",
                status=_STATUS_ISSUED,
                uses_remaining=1,
                issuer_ref=self._issuer_id,
                integrity_tag="",
                confirmed_at=moment,
                expires_at=expires_at,
            )
            row.integrity_tag = compute_tag(self._secret, self._integrity_payload(row))
            s.add(row)

        self._record_confirm(
            task_id=task_id, grant_id=grant_id, action=action_enum.value,
            scope=scope_enum.value, subject=normalized[0]["book_id"],
            object_digest=object_digest, preview_digest=preview_digest or "",
            target=target_path or "", context=context,
        )

        return ConfirmCredential(
            credential_id=credential_id, grant_id=grant_id or "", task_id=task_id or "",
            action=action_enum.value, scope=scope_enum.value, object_digest=object_digest,
            preview_digest=preview_digest or "", target_drive=target_drive or "",
            target_path=target_path or "", expires_at=expires_at,
        )

    # ---- 核验 + 一次性消费 ----

    def verify_and_consume(
        self,
        credential: ConfirmCredential | None,
        *,
        task_id: str | None,
        grant_id: str,
        action: Any,
        scope: Any,
        objects: Sequence[Any],
        preview_digest: str,
        target_drive: str = "",
        target_path: str = "",
        now: datetime | None = None,
    ) -> None:
        """核验凭证完整性与绑定一致性，并一次性占用；任一不符 fail-closed 抛错。

        原子性以数据库条件更新 + 影响行数为准（不只依赖进程内 RLock）：仅当库内行
        仍为 ``ISSUED`` 且 ``uses_remaining > 0`` 时更新才成功，``rowcount != 1``
        判定为并发竞争 / 已被消费，事务回滚并抛 ``ConfirmConsumedError``。
        """
        moment = now or _utcnow()
        if credential is None:
            raise errors.ConfirmMissingError("高风险动作缺少有效确认凭证（Source.CONFIRMED）")

        action_enum = _parse_enum(action, policy.Action)
        scope_enum = _parse_enum(scope, policy.Scope)
        normalized = _normalize_objects(objects)
        object_digest = self._objects_digest(normalized)
        orm = _ORM()

        with self._lock:
            with self._db.session() as s:
                row = s.get(orm.ConfirmCredentialRow, credential.credential_id)
                if row is None:
                    raise errors.ConfirmMissingError(
                        f"确认凭证 {credential.credential_id} 不存在"
                    )
                # 签发身份 / 完整性：防自造、防篡改、防跨签发器复用。
                if row.issuer_ref != self._issuer_id:
                    raise errors.ConfirmTamperedError("确认凭证签发身份不符 / 跨签发器复用")
                expected = compute_tag(self._secret, self._integrity_payload(row))
                if not hmac_mod.compare_digest(expected, row.integrity_tag or ""):
                    raise errors.ConfirmTamperedError(
                        "确认凭证完整性校验失败：字段被篡改或重构造"
                    )
                # 状态 / 过期。
                if row.status == _STATUS_CONSUMED or row.uses_remaining <= 0:
                    raise errors.ConfirmConsumedError(
                        "确认凭证已被一次性消费，不可重复使用 / 重放"
                    )
                if row.status != _STATUS_ISSUED:
                    raise errors.ConfirmConsumedError("确认凭证状态非法，不可使用")
                exp = _as_aware(row.expires_at)
                if exp is not None and moment > exp:
                    raise errors.ConfirmExpiredError("确认凭证已过期，须重新确认")

                # 绑定逐项比对：不跨任务 / 授权 / 操作类型 / 范围 / 对象 / 目标 / 摘要复用。
                if (row.task_id or None) != (task_id or None):
                    raise errors.ConfirmMismatchError("凭证与任务不符，确认不跨任务复用")
                if (row.grant_id or None) != (grant_id or None):
                    raise errors.ConfirmMismatchError("凭证与授权不符，确认不跨授权复用")
                if action_enum is None or row.action != action_enum.value:
                    raise errors.ConfirmMismatchError("凭证与操作类型不符")
                if scope_enum is None or row.scope_kind != scope_enum.value:
                    raise errors.ConfirmMismatchError("凭证与授权范围不符")
                if row.target_drive != (target_drive or ""):
                    raise errors.ConfirmMismatchError("凭证与目标云盘不符")
                if row.target_path != (target_path or ""):
                    raise errors.ConfirmMismatchError("凭证与目标路径不符")
                if row.preview_digest != (preview_digest or ""):
                    raise errors.ConfirmMismatchError("凭证与预览摘要不符，确认不随预览漂移复用")
                if row.object_digest != object_digest:
                    raise errors.ConfirmMismatchError("凭证与对象集合不符，确认不跨对象复用")

                stmt = (
                    update(orm.ConfirmCredentialRow)
                    .where(
                        and_(
                            orm.ConfirmCredentialRow.credential_id == credential.credential_id,
                            orm.ConfirmCredentialRow.status == _STATUS_ISSUED,
                            orm.ConfirmCredentialRow.uses_remaining > 0,
                        )
                    )
                    .values(status=_STATUS_CONSUMED, uses_remaining=0)
                )
                result = s.execute(stmt)
                if result.rowcount != 1:
                    # 并发竞争失败或凭证已被消费；事务回滚，不留半消费状态。
                    raise errors.ConfirmConsumedError(
                        "确认凭证并发竞争失败 / 已被消费，不可再次使用"
                    )
                s.refresh(row)
                row.integrity_tag = compute_tag(self._secret, self._integrity_payload(row))

    # ---- 内部：摘要 / 完整性 / 审计 ----

    @staticmethod
    def _objects_signature(objects: list[dict[str, Any]]) -> str:
        ordered = sorted(objects, key=lambda o: (o["book_id"], o["file_id"]))
        return "\u001f".join(
            f"{o['book_id']}|{o['file_id']}|{o['object_hash']}|{o['size']}|{o['version_snapshot']}"
            for o in ordered
        )

    @classmethod
    def _objects_digest(cls, objects: list[dict[str, Any]]) -> str:
        return hashlib.sha256(cls._objects_signature(objects).encode("utf-8")).hexdigest()

    @staticmethod
    def _iso(dt: datetime | None) -> str:
        return "" if dt is None else _as_aware(dt).isoformat()

    def _integrity_payload(self, row: Any) -> str:
        parts = [
            row.credential_id, row.task_id or "", row.grant_id or "", row.action,
            row.scope_kind, row.target_drive, row.target_path, row.object_digest,
            row.preview_digest, row.status, str(row.uses_remaining),
            self._iso(row.expires_at), self._iso(row.confirmed_at),
        ]
        return "\u001f".join(parts)

    def _record_confirm(
        self, *, task_id: str | None, grant_id: str, action: str, scope: str,
        subject: str, object_digest: str, preview_digest: str, target: str,
        context: str = _CONTEXT_HIGH_RISK,
    ) -> None:
        """确认留痕；审计写入失败不阻断凭证签发（审计两维分离，见 R4 §3.3）。"""
        if self._audit is None:
            return
        try:
            self._audit.record_event(
                EVENT_EXCEPTION_CONFIRM,
                grant_id=grant_id or None,
                task_id=task_id,
                subject=subject,
                category=scope,
                action=action,
                target=target,
                snapshot_digest=object_digest,
                result="confirmed",
                detail={"preview_digest": preview_digest, "context": context},
            )
        except Exception:  # noqa: BLE001 - 审计补写失败不改变业务结论
            return

    def get(self, credential_id: str) -> Optional[ConfirmCredential]:
        """只读查询凭证快照（核验 / 测试留痕用）；不存在返回 ``None``。"""
        orm = _ORM()
        with self._db.session() as s:
            row = s.get(orm.ConfirmCredentialRow, credential_id)
            if row is None:
                return None
            return ConfirmCredential(
                credential_id=row.credential_id, grant_id=row.grant_id or "",
                task_id=row.task_id or "", action=row.action, scope=row.scope_kind,
                object_digest=row.object_digest, preview_digest=row.preview_digest,
                target_drive=row.target_drive, target_path=row.target_path,
                expires_at=_as_aware(row.expires_at) or _utcnow(),
            )

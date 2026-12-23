"""本地元数据整理业务编排（批次 B1–B4）。

职责：
- 预览：只读隔离库，构造修改前后差异、字段校验、存在性 / 乐观并发核验；**不落库**；
- 单条 / 批量写回：规范化草稿后，经 M5b 统一执行入口签发 ``METADATA_WRITE`` 许可并
  分发到元数据网关；业务层不直接持有数据库会话做写操作；
- 撤销：核验当前行仍与记录 after 一致后，经入口恢复 before 快照；
- 操作记录：只读查询，供记录页与撤销入口展示。

数据访问与 UI 分离：本模块不导入任何 Qt 组件；UI 只通过返回的
``BookChange / PreviewResult / OpRecordView`` 取值。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Sequence

from ..db.database import Database
from ..security.entry_point import ProtectedOperationEntry
from ..security.grant_binding import AuthorizationBinding
from ..security.permit import OperationKind
from ..security.result import ExecutionResult
from . import tags as tags_mod
from .models import (
    CHANGE_INVALID,
    CHANGE_NOT_FOUND,
    CHANGE_OK,
    CHANGE_SKIPPED,
    OP_EDIT_SINGLE,
    BookChange,
    FieldChange,
    OpRecordView,
    PreviewResult,
)
from .orm import BookRow, MetadataOpRecord
from .validation import EDITABLE_FIELDS, filter_editable, validate_field


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class LibraryWriter:
    """整理操作编排服务：预览 / 写回 / 撤销 / 记录查询。"""

    def __init__(
        self,
        db: Database,
        entry: ProtectedOperationEntry | None = None,
        grant_service: Any = None,
    ) -> None:
        self._db = db
        self._entry = entry
        # D5 持久化授权服务槽位：写 / 副作用的当场凭证由入口在持久化核验通过后
        # 内部签发；业务层不再内存直签，旧当场凭证链仅隔离测试形态兼容。
        self._grant_service = grant_service

    # ---- 草稿规范化与校验（纯函数，不写库）----

    def _normalize_draft(
        self, row: BookRow, draft: dict[str, Any]
    ) -> tuple[dict[str, Any], list[FieldChange], list[str]]:
        """把人工草稿规范化为可写入值，并构造与现状的字段差异。

        返回 ``(规范化变更, 字段差异, 校验错误列表)``。
        """
        cleaned = filter_editable(draft)
        normalized: dict[str, Any] = {}
        changes: list[FieldChange] = []
        errors: list[str] = []

        for field, raw in cleaned.items():
            if field == "tags":
                current = tags_mod.parse_tags(row.tags)
                new_tags = tags_mod.merge_groups(current, str(raw or ""))
                same = tags_mod.tags_equal(current, new_tags)
                before_text = tags_mod.tags_to_text(current)
                after_text = tags_mod.tags_to_text(new_tags)
                if not same:
                    normalized["tags"] = tags_mod.serialize_tags(new_tags)
                    changes.append(FieldChange("tags", before_text, after_text))
                continue

            value, msgs = validate_field(field, raw)
            errors.extend(msgs)
            if msgs:
                continue
            before = getattr(row, field)
            if before != value:
                normalized[field] = value
                changes.append(FieldChange(field, before, value))

        return normalized, changes, errors

    # ---- 预览（B1：只读，不落库）----

    def preview_edit(self, book_id: str, draft: dict[str, Any]) -> BookChange:
        """单条编辑预览：校验 + 差异 + 存在性 / 并发快照；不写库。"""
        draft = filter_editable(draft)
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                return BookChange(
                    book_id=book_id, title="", status=CHANGE_NOT_FOUND, reason="资料不存在"
                )
            normalized, changes, errors = self._normalize_draft(row, draft)
            expected_updated_at = _iso(row.updated_at)
            title = row.title or ""

        if errors:
            return BookChange(
                book_id=book_id, title=title, changes=tuple(changes),
                status=CHANGE_INVALID, reason="；".join(errors),
                expected_updated_at=expected_updated_at,
            )
        if not changes:
            return BookChange(
                book_id=book_id, title=title, changes=tuple(changes),
                status=CHANGE_SKIPPED, reason="与当前内容一致，无需修改",
                expected_updated_at=expected_updated_at,
            )
        return BookChange(
            book_id=book_id, title=title, changes=tuple(changes),
            status=CHANGE_OK, expected_updated_at=expected_updated_at,
        )

    def preview_batch(
        self, book_ids: Sequence[str], op_type: str, draft: dict[str, Any]
    ) -> PreviewResult:
        """批量整理预览：逐本只读核验；不默认对全库生效，只核对传入的 book_id。"""
        entries: list[BookChange] = []
        for book_id in book_ids:
            entries.append(self.preview_edit(book_id, draft))
        return PreviewResult(op_type=op_type, entries=tuple(entries))

    # ---- 写回（B2 / B3：经统一入口）----

    def apply_edit(
        self, book_id: str, draft: dict[str, Any], *,
        op_type: str = OP_EDIT_SINGLE, task_id: str | None = None,
        expected_updated_at: str | None = None,
        binding: AuthorizationBinding | None = None,
        batch_ctx: Any = None,
    ) -> ExecutionResult:
        """单条写回：取当前快照 → 入口持久化核验 / 分发；适配器事务内再核验。

        持久化链（生产形态）：``binding`` 由任务提交入口经可信重建器构造后传入，
        当场凭证由入口内部签发，业务层不再内存直签。``binding`` 缺省仅在显式
        隔离测试形态（``isolated_test=True``）下兼容 M5b 旧当场凭证链；生产形态
        无绑定快照时入口 fail-closed 拒绝。

        ``batch_ctx`` 为整批授权占用后的受控批次上下文（D5-R2 P0）：传入时本条目
        在批次上下文内执行，持久化授权已在批次开始前整批占用一次，不再逐本 consume。

        若调用方传入 ``expected_updated_at``（来自上一次确认过的预览快照），先在
        编排层比对当前库快照：已被后续修改则拒绝覆盖并要求重新预览；不传时维持
        既有行为，使用当前快照（兼容批量逐条 / 撤销等内部调用）。
        """
        if self._entry is None:
            return ExecutionResult.denied(
                OperationKind.METADATA_WRITE.value, book_id, "安全执行入口未装配"
            )

        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                return ExecutionResult.denied(
                    OperationKind.METADATA_WRITE.value, book_id, "资料不存在"
                )
            normalized, _changes, errors = self._normalize_draft(row, draft)
            current_snapshot = _iso(row.updated_at)

        if expected_updated_at is not None and current_snapshot != expected_updated_at:
            return ExecutionResult.denied(
                OperationKind.METADATA_WRITE.value, book_id,
                "记录已被其他操作修改，乐观并发核验未通过，请重新预览",
            )
        if errors:
            return ExecutionResult.denied(
                OperationKind.METADATA_WRITE.value, book_id, "；".join(errors)
            )
        if not normalized:
            # B1 空变更：无资料写入、无操作记录副作用。
            # 生产形态：空变更也必须持持久化绑定并先做只读核验（不占用 ONCE 授权）；
            # 缺绑定直接拒绝，不得仅凭 binding is None 回退旧兼容。仅显式隔离测试
            # 形态（entry.legacy_chain_allowed=True）保留旧无绑定兼容行为。
            if not self._legacy_allowed():
                if binding is None:
                    reason = "生产形态缺少持久化授权绑定：空变更须先完成授权只读核验"
                    self._entry._record_permission_denied(
                        OperationKind.METADATA_WRITE, book_id, None, None, reason,
                    )
                    return ExecutionResult.denied(
                        OperationKind.METADATA_WRITE.value, book_id, reason,
                    )
                denied = self._entry.verify_grant_only(
                    OperationKind.METADATA_WRITE, binding
                )
                if denied is not None:
                    return denied
            return ExecutionResult.success(
                OperationKind.METADATA_WRITE.value, book_id,
                payload={"book_id": book_id, "changed": False, "fields": []},
            )

        permit = self._compatible_permit(
            binding, OperationKind.METADATA_WRITE, book_id, book_id, "metadata",
            task_id=task_id,
        )
        payload = {
            "action": "update",
            "book_id": book_id,
            "changes": normalized,
            "expected_updated_at": expected_updated_at or current_snapshot,
            "op_id": uuid.uuid4().hex,
            "op_type": op_type,
            "task_id": task_id,
        }
        if batch_ctx is not None:
            result = self._entry.execute_in_batch(
                batch_ctx, OperationKind.METADATA_WRITE, book_id, payload,
                subject=book_id,
            )
        else:
            result = self._entry.execute(
                permit, OperationKind.METADATA_WRITE, book_id, payload,
                subject=book_id, binding=binding,
            )
        return result

    def _legacy_allowed(self) -> bool:
        """当前入口是否允许旧当场凭证链兼容（仅显式隔离测试形态）。

        统一从入口暴露的明确能力读取；writer 不凭 ``binding is None`` 推断
        当前是生产形态还是隔离测试形态。
        """
        return bool(getattr(self._entry, "legacy_chain_allowed", False))

    def _compatible_permit(
        self,
        binding: AuthorizationBinding | None,
        operation: OperationKind,
        subject: str,
        target: str,
        scope: str,
        *,
        task_id: str | None = None,
    ) -> Any:
        """持久化形态交入口内部签发；隔离测试形态才兼容旧当场凭证链。

        生产形态（已装配授权服务）下不进入旧直签分支；无 ``binding`` 时当场凭证
        留空，由入口在持久化核验阶段 fail-closed 拒绝。
        """
        if binding is not None:
            return None
        if self._legacy_allowed():
            return self._entry.issue_permit(
                operation=operation, subject=subject, target=target,
                scope=scope, task_id=task_id,
            )
        return None

    # ---- 批量整理（B3：逐条经入口，区分成功 / 失败 / 跳过）----

    def apply_batch(
        self,
        book_ids: Sequence[str],
        draft: dict[str, Any],
        op_type: str,
        *,
        task_id: str | None = None,
        on_progress=None,
        scope: dict[str, str] | None = None,
        binding: AuthorizationBinding | None = None,
    ) -> list[dict[str, Any]]:
        """对用户明确选中的资料逐条写回。

        不默认全库：只处理传入的 ``book_ids``；逐条经入口签发许可并执行，
        单条失败不影响其余条目；返回每条结果供进度 / 结果展示与失败对象标记。

        写回范围闸门（writer 层独立保证，不依赖 UI 状态）：批量写回**强制要求**
        ``scope``——「已确认预览为有效（CHANGE_OK）」的条目白名单，键为 book_id、
        值为该条目预览时的乐观并发快照。
        - ``scope`` 缺失（None）或为空：整体拒绝，不退回「无快照即按当前快照」的
          旧兼容路径，任何条目都不签发许可、不调用入口；
        - 逐条核验：book_id 不在白名单内（预览时不存在 / 无效 / 无变化 / 被删 /
          快照缺失）一律拒绝写回；
        - 白名单内条目透传其快照做并发核验；绝不允许把 ``None`` 快照解释为
          「使用当前快照」。快照过期（记录已被后续修改）单独标记失败。
        """
        results: list[dict[str, Any]] = []
        total = len(book_ids)
        scope_missing = scope is None or not scope
        # 生产形态缺少持久化授权绑定：整批拒绝，不逐本尝试、不产生写入副作用；
        # 仅显式隔离测试形态允许旧无绑定兼容。
        binding_missing = binding is None and not self._legacy_allowed()

        # 生产形态（携带持久化绑定）：批次开始前整批核验授权并原子占用一次，
        # 产出受控批次上下文；批次内逐本在同一上下文执行，不再逐本 consume。
        # 隔离旧链（binding 为空）不进入批量占用，逐本回退既有当场凭证链。
        batch_ctx: Any = None
        batch_denied: ExecutionResult | None = None
        if binding is not None and not scope_missing:
            batch_ctx, batch_denied = self._entry.begin_batch(
                OperationKind.METADATA_WRITE, binding,
            )

        for index, book_id in enumerate(book_ids, start=1):
            if scope_missing:
                # 缺少已确认预览的有效范围白名单：拒绝整批，不退回旧路径。
                results.append({
                    "book_id": book_id,
                    "ok": False,
                    "outcome": "denied",
                    "reason": "批量写回缺少已确认预览范围白名单，拒绝写入",
                    "changed": False,
                })
                if on_progress is not None:
                    on_progress(index, total)
                continue

            if binding_missing:
                # 生产形态无持久化授权绑定：整批拒绝，空变更 / 写回均不放行；
                # 早退前经入口留拒绝审计（不伪造授权、不占 ONCE、不写目标数据）。
                reason = "生产形态缺少持久化授权绑定：批量写回须经持久化授权核验"
                self._entry._record_permission_denied(
                    OperationKind.METADATA_WRITE, book_id, None, None, reason,
                )
                results.append({
                    "book_id": book_id,
                    "ok": False,
                    "outcome": "denied",
                    "reason": reason,
                    "changed": False,
                })
                if on_progress is not None:
                    on_progress(index, total)
                continue

            if batch_denied is not None:
                # 整批授权核验 / 占用失败：整批拒绝，不逐本尝试、不产生写入副作用。
                results.append({
                    "book_id": book_id,
                    "ok": False,
                    "outcome": "denied",
                    "reason": f"整批授权拒绝: {batch_denied.reason}",
                    "changed": False,
                })
                if on_progress is not None:
                    on_progress(index, total)
                continue

            snapshot = scope.get(book_id)
            if not snapshot:
                # 不在已确认预览的有效范围内：拒绝写入，避免预览后才出现的记录被改动。
                results.append({
                    "book_id": book_id,
                    "ok": False,
                    "outcome": "denied",
                    "reason": "对象不在已确认预览的有效范围内，拒绝写入",
                    "changed": False,
                })
                if on_progress is not None:
                    on_progress(index, total)
                continue

            res = self.apply_edit(
                book_id, draft, op_type=op_type, task_id=task_id,
                expected_updated_at=snapshot, binding=binding, batch_ctx=batch_ctx,
            )
            results.append({
                "book_id": book_id,
                "ok": res.ok,
                "outcome": res.outcome.value,
                "reason": res.reason,
                "changed": bool(res.payload and res.payload.get("changed")),
            })
            if on_progress is not None:
                on_progress(index, total)
        return results

    # ---- 撤销（B4）----

    def get_record(self, op_id: str) -> MetadataOpRecord | None:
        with self._db.session() as s:
            return s.get(MetadataOpRecord, op_id)

    def undo(
        self, op_id: str, *, task_id: str | None = None,
        binding: AuthorizationBinding | None = None,
    ) -> ExecutionResult:
        """受控撤销：先核验记录与现状，再经入口恢复 before 快照。

        持久化链同 :meth:`apply_edit`：``binding`` 由可信入口重建后传入；缺省仅
        隔离测试形态兼容旧当场凭证链，生产形态无绑定快照时入口 fail-closed。
        """
        if self._entry is None:
            return ExecutionResult.denied(
                OperationKind.METADATA_WRITE.value, op_id, "安全执行入口未装配"
            )

        record = self.get_record(op_id)
        if record is None:
            return ExecutionResult.denied(
                OperationKind.METADATA_WRITE.value, op_id, "操作记录不存在"
            )
        if record.status != "ok":
            return ExecutionResult.denied(
                OperationKind.METADATA_WRITE.value, op_id, "仅成功的本地修改可撤销"
            )
        if record.undone_at is not None:
            return ExecutionResult.denied(
                OperationKind.METADATA_WRITE.value, op_id, "该操作已撤销"
            )

        with self._db.session() as s:
            row = s.get(BookRow, record.book_id)
            if row is None:
                return ExecutionResult.denied(
                    OperationKind.METADATA_WRITE.value, record.book_id, "资料不存在"
                )

        permit = self._compatible_permit(
            binding, OperationKind.METADATA_WRITE, record.book_id, record.book_id,
            "metadata", task_id=task_id,
        )
        payload = {
            "action": "undo",
            "book_id": record.book_id,
            "op_id": op_id,
            "undo_op_id": uuid.uuid4().hex,
            "task_id": task_id,
        }
        return self._entry.execute(
            permit, OperationKind.METADATA_WRITE, record.book_id, payload,
            subject=record.book_id, binding=binding,
        )

    # ---- 记录查询（B4）----

    def list_records(self, book_id: str | None = None) -> list[OpRecordView]:
        from sqlalchemy import select

        stmt = select(MetadataOpRecord).order_by(MetadataOpRecord.created_at.desc())
        if book_id:
            stmt = stmt.where(MetadataOpRecord.book_id == book_id)
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
        return [self._to_view(r) for r in rows]

    @staticmethod
    def _to_view(r: MetadataOpRecord) -> OpRecordView:
        return OpRecordView(
            op_id=r.op_id,
            op_type=r.op_type,
            book_id=r.book_id,
            title=r.title or "",
            status=r.status,
            reason=r.reason or "",
            field_changes=r.field_changes or "",
            task_id=r.task_id,
            created_at=r.created_at,
            undone_at=r.undone_at,
        )

    # 供 UI / 测试判断字段白名单，避免在界面层另造一份。
    @staticmethod
    def editable_fields() -> frozenset[str]:
        return EDITABLE_FIELDS

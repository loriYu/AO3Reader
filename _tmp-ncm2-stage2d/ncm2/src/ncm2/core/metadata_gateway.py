"""MetadataGateway：受保护的隔离库元数据写适配器（批次 B2 / B4）。

职责口径：
- 只在隔离 ``Database`` 的 ``books`` 行上做**可逆**的本地元数据更新，以及受控撤销；
- 写回与操作记录在同一事务内落库，保证记录与真实结果一致；
- 与 ``LocalFileGateway`` 同一套装配信任边界：锚点由统一执行入口在内部闭环绑定，
  装配凭证 / 单次执行凭证由入口下发；外部直接实例化的适配器处于未装配状态，
  受保护写一律拒绝；
- 适配器不接收裸许可做可信判断，要素复核与许可消费由统一入口闭环；
- 适配器侧二次兜底字段白名单，杜绝越权写入身份 / 标记字段。

本适配器不接触文件系统、不接触云端、不做删除 / 归档替换。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from ..db.database import Database
from ..security.errors import (
    AdapterNotAssembledError,
    NoPermitError,
    OperationMismatchError,
    TicketInvalidError,
)
from ..security.permit import OperationKind
from ..security.ticket import AssemblyCredential, ExecutionTicket

# 注：ORM 映射与字段白名单在方法内局部导入，避免 core 适配器在模块级反向触发
# library 包初始化而形成 core→library→tasks→security→core 的循环导入。

# 进入撤销快照 / 比对的字段（与可编辑白名单对齐）。
_SNAPSHOT_FIELDS = ("title", "author", "completion", "tags", "summary", "rating",
                     "source_platform")


class MetadataGatewayError(RuntimeError):
    """隔离库元数据写回失败（记录不存在、冲突、字段非法等）。"""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _snapshot(row: BookRow) -> dict[str, Any]:
    return {f: getattr(row, f) for f in _SNAPSHOT_FIELDS}


class MetadataGateway:
    """受控隔离库元数据写适配器；仅由统一执行入口合法装配后执行写操作。"""

    def __init__(self, db: Database) -> None:
        self._db = db
        # 入口私有装配锚点：不由构造参数接收，仅由统一入口内部闭环绑定。
        self._anchor: object | None = None
        self._assembly: AssemblyCredential | None = None

    # ---- 内部装配（仅统一执行入口调用）----

    def _assemble(self, credential: AssemblyCredential) -> None:
        if self._anchor is None:
            raise AdapterNotAssembledError("适配器未经执行入口绑定，拒绝装配")
        if not isinstance(credential, AssemblyCredential):
            raise AdapterNotAssembledError("装配凭证类型非法：普通调用方不得自行装配适配器")
        if credential.anchor is not self._anchor:
            raise AdapterNotAssembledError("装配凭证锚点与本执行入口不一致，拒绝装配")
        self._assembly = credential

    # ---- 受保护元数据写 ----

    def update_book(self, ticket: ExecutionTicket | None, payload: dict[str, Any]) -> dict[str, Any]:
        """在事务内更新一本资料的可编辑字段，并落操作记录。

        校验：记录存在、乐观并发（updated_at 快照）、字段白名单兜底。
        """
        from ..library.orm import BookRow, MetadataOpRecord
        from ..library.validation import EDITABLE_FIELDS

        self._require_assembled()
        self._require_ticket(ticket, OperationKind.METADATA_WRITE, payload.get("book_id", ""))

        book_id = str(payload["book_id"])
        changes_raw = payload.get("changes") or {}
        changes = {k: v for k, v in changes_raw.items() if k in EDITABLE_FIELDS}
        if not changes:
            raise MetadataGatewayError("没有可写入的字段变更")
        expected_updated_at = payload.get("expected_updated_at")
        op_id = str(payload.get("op_id") or uuid.uuid4().hex)
        op_type = str(payload.get("op_type") or "edit_single")
        task_id = payload.get("task_id")

        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                raise MetadataGatewayError(f"资料不存在: {book_id}")

            # 乐观并发：快照时间不符即拒绝覆盖后续修改。
            if expected_updated_at is not None and _iso(row.updated_at) != expected_updated_at:
                raise MetadataGatewayError(
                    "记录已被其他操作修改，乐观并发核验未通过，拒绝覆盖"
                )

            before = _snapshot(row)
            field_changes: dict[str, dict[str, Any]] = {}
            for field, new_value in changes.items():
                old_value = before[field]
                if old_value != new_value:
                    setattr(row, field, new_value)
                    field_changes[field] = {"before": old_value, "after": new_value}

            if not field_changes:
                # 与现状一致：不落记录、不视为失败。
                return {"book_id": book_id, "changed": False, "fields": []}

            # 排序键回退填充：本批不挂拼音事件（归索引专题），缺省时用原始列。
            if "title" in field_changes:
                row.sort_title = row.title or ""
            if "author" in field_changes:
                row.sort_author = row.author or ""
            row.updated_at = datetime.now()

            after = _snapshot(row)
            record = MetadataOpRecord(
                op_id=op_id,
                op_type=op_type,
                book_id=book_id,
                title=row.title or "",
                field_changes=json.dumps(field_changes, ensure_ascii=False),
                before_json=json.dumps(before, ensure_ascii=False),
                after_json=json.dumps(after, ensure_ascii=False),
                status="ok",
                reason="",
                task_id=task_id,
                expected_updated_at=row.updated_at,
            )
            s.add(record)

        return {"book_id": book_id, "changed": True, "fields": list(field_changes), "after": after}

    def apply_undo(self, ticket: ExecutionTicket | None, payload: dict[str, Any]) -> dict[str, Any]:
        """受控撤销：核对当前行仍与记录 after 一致后，恢复 before 快照。

        当前行已被后续修改则阻止覆盖，不做不受控的历史回滚。
        """
        from ..library.orm import BookRow, MetadataOpRecord
        from ..library.validation import EDITABLE_FIELDS

        self._require_assembled()
        self._require_ticket(ticket, OperationKind.METADATA_WRITE, payload.get("book_id", ""))

        original_op_id = str(payload["op_id"])
        undo_op_id = str(payload.get("undo_op_id") or uuid.uuid4().hex)
        task_id = payload.get("task_id")

        with self._db.session() as s:
            record = s.get(MetadataOpRecord, original_op_id)
            if record is None:
                raise MetadataGatewayError(f"操作记录不存在: {original_op_id}")
            if record.status != "ok":
                raise MetadataGatewayError("仅成功的本地元数据修改可撤销")
            if record.undone_at is not None:
                raise MetadataGatewayError("该操作已撤销，不可重复撤销")

            row = s.get(BookRow, record.book_id)
            if row is None:
                raise MetadataGatewayError(f"资料不存在: {record.book_id}")

            before_snapshot = json.loads(record.before_json)
            after_snapshot = json.loads(record.after_json)

            # 核对现状：当前行必须仍等于记录的 after，否则已被后续修改，阻止覆盖。
            current = _snapshot(row)
            for field, value in after_snapshot.items():
                if current.get(field) != value:
                    raise MetadataGatewayError(
                        "记录之后资料已被修改，撤销会覆盖新改动，已阻止"
                    )

            current_snapshot = _snapshot(row)
            for field, value in before_snapshot.items():
                if field in EDITABLE_FIELDS:
                    setattr(row, field, value)
            if "title" in before_snapshot:
                row.sort_title = row.title or ""
            if "author" in before_snapshot:
                row.sort_author = row.author or ""
            row.updated_at = datetime.now()

            record.undone_at = datetime.now()
            undo_record = MetadataOpRecord(
                op_id=undo_op_id,
                op_type="undo",
                book_id=record.book_id,
                title=row.title or "",
                field_changes=json.dumps(
                    {"undo_of": original_op_id, "fields": list(before_snapshot)},
                    ensure_ascii=False,
                ),
                before_json=json.dumps(current_snapshot, ensure_ascii=False),
                after_json=json.dumps(before_snapshot, ensure_ascii=False),
                status="ok",
                reason=f"撤销操作 {original_op_id}",
                task_id=task_id,
                expected_updated_at=row.updated_at,
            )
            s.add(undo_record)

        return {"book_id": record.book_id, "undone": True, "op_id": undo_op_id}

    # ---- 内部 ----

    def _require_assembled(self) -> None:
        if self._assembly is None:
            raise AdapterNotAssembledError("适配器未经执行入口合法装配，拒绝执行受保护操作")

    def _require_ticket(self, ticket: ExecutionTicket | None,
                        operation: OperationKind, target: str) -> None:
        if ticket is None:
            raise NoPermitError("受保护操作未持有执行凭证")
        assert self._assembly is not None
        if not self._assembly.verify_ticket(ticket):
            raise TicketInvalidError("执行凭证不来自合法入口或已被篡改")
        if ticket.operation is not operation:
            raise OperationMismatchError(
                f"操作不符: 凭证={ticket.operation.value} 调用={operation.value}"
            )
        if ticket.target != target:
            raise TicketInvalidError("执行凭证目标与本次操作目标不一致")
        ticket.consume()

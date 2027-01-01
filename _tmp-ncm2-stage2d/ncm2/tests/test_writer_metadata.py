"""批次 B1/B2/B4 测试：整理预览、单条写回、操作记录与受控撤销。

隔离临时目录 + 隔离 SQLite；不触正式库与云端。所有写回经 M5b 统一入口，
业务层不直连会话写 books。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.core.hash_service import HashService
from ncm2.core.metadata_gateway import MetadataGatewayError
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import LibraryReader, LibraryWriter, seed_sample
from ncm2.library import tags as tags_mod
from ncm2.library.orm import BookRow, MetadataOpRecord
from ncm2.security import NoPermitError, OperationKind, TicketInvalidError
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.security.ticket import ExecutionTicket

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
BID5 = "a10000000000000000000000000005"


def _make_entry(root: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([root])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, hs, issuer, ctx, root / "stage", database=db,
        isolated_test=True,
    )


@pytest.fixture()
def env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    reader = LibraryReader(db)
    yield db, entry, writer, reader
    db.close()


def _current_title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


# ---- B1：预览（不落库）----

def test_preview_ok_describes_diff_without_writing(env):
    db, _entry, writer, _reader = env
    before = _current_title(db, BID1)
    preview = writer.preview_edit(BID1, {"title": "河上月色·改"})

    assert preview.status == "ok"
    assert preview.expected_updated_at is not None
    fields = [c.field for c in preview.changes]
    assert "title" in fields
    # 预览不落库：库内标题仍为原值。
    assert _current_title(db, BID1) == before


def test_preview_invalid_title_rejected(env):
    _db, _entry, writer, _ = env
    preview = writer.preview_edit(BID1, {"title": "   "})
    assert preview.status == "invalid"
    assert "书名不能为空" in preview.reason


def test_preview_not_found(env):
    _db, _entry, writer, _ = env
    preview = writer.preview_edit("no-such-id", {"title": "x"})
    assert preview.status == "not_found"


def test_preview_unchanged_marked_skipped(env):
    _db, _entry, writer, _ = env
    preview = writer.preview_edit(BID1, {"title": "河上月色"})
    assert preview.status == "skipped"


def test_preview_batch_counts_statuses(env):
    _db, _entry, writer, _ = env
    result = writer.preview_batch(
        [BID1, BID2, "no-such"], "batch_completion", {"completion": "已完结"}
    )
    assert result.total == 3
    statuses = {e.book_id: e.status for e in result.entries}
    # BID1 本就是已完结，与现状一致判 skipped；BID2 未完结→ok；缺 ID→not_found。
    assert statuses[BID1] == "skipped"
    assert statuses[BID2] == "ok"
    assert statuses["no-such"] == "not_found"


def test_non_whitelisted_fields_are_stripped(env):
    _db, _entry, writer, _ = env
    # 身份 / 后续专题字段不得进入变更草稿；平台只接受已知标准名，非法值一并被校验拒绝。
    preview = writer.preview_edit(
        BID1, {"title": "改名", "series": "x", "source_platform": "不存在的站点", "book_id": "z"}
    )
    fields = [c.field for c in preview.changes]
    assert "series" not in fields
    assert "source_platform" not in fields
    assert "book_id" not in fields


# ---- B2：单条写回（经入口）----

def test_apply_edit_writes_through_entry_and_reader_reflects(env):
    db, _entry, writer, reader = env
    res = writer.apply_edit(BID1, {
        "title": "河上月色·定稿", "author": "林晚照", "completion": "未完结",
        "tags": "日常、古风", "summary": "更新后的简介。", "rating": 2,
    })
    assert res.ok, res.reason
    detail = reader.get_detail(BID1)
    assert detail.base.title == "河上月色·定稿"
    assert detail.base.completion == "未完结"
    assert detail.base.rating == 2
    # 标签保持旧版 JSON 结构，可被解析还原；古风规整为体系标签古代。
    tags = tags_mod.parse_tags(detail.base.tags)
    assert {t["t"] for t in tags} == {"日常", "古代"}


def test_apply_edit_rating_candidate_rejected(env):
    db, _entry, writer, _ = env
    res = writer.apply_edit(BID5, {"rating": 1})
    assert not res.ok
    with db.session() as s:
        assert s.get(BookRow, BID5).rating == 1


def test_apply_edit_not_found(env):
    _db, _entry, writer, _ = env
    res = writer.apply_edit("no-such-id", {"title": "x"})
    assert not res.ok


def test_apply_edit_conflict_rejected_by_gateway(env):
    db, entry, writer, _ = env
    # 直接构造过期并发快照：适配器事务内核验 updated_at 不符，必须拒绝且不覆盖。
    old = "1999-01-01T00:00:00"
    permit = entry.issue_permit(
        operation=OperationKind.METADATA_WRITE, subject=BID1, target=BID1, scope="metadata",
    )
    payload = {
        "action": "update", "book_id": BID1,
        "changes": {"title": "冲突改名"}, "expected_updated_at": old,
        "op_id": "op-conflict", "op_type": "edit_single",
    }
    res = entry.execute(permit, OperationKind.METADATA_WRITE, BID1, payload, subject=BID1)
    assert not res.ok
    assert _current_title(db, BID1) == "河上月色"


def test_apply_edit_no_permit_rejected(env):
    db, entry, writer, _ = env
    res = entry.execute(
        None, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "book_id": BID1, "changes": {"title": "x"}},
    )
    assert not res.ok
    assert _current_title(db, BID1) == "河上月色"


def test_metadata_adapter_not_assembled_denied(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    entry = ProtectedOperationEntry(
        PathGuard([tmp_path]), HashService(), PermitIssuer(SecurityContext(mode="local", authorization="rw")),
        SecurityContext(mode="local", authorization="rw"), tmp_path / "stage",
        isolated_test=True,
    )
    permit = entry.issue_permit(
        operation=OperationKind.METADATA_WRITE, subject=BID1, target=BID1, scope="metadata",
    )
    res = entry.execute(
        permit, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "book_id": BID1, "changes": {"title": "x"}},
    )
    assert not res.ok
    db.close()


def _record_count(db: Database) -> int:
    with db.session() as s:
        return len(list(s.execute(select(MetadataOpRecord)).scalars().all()))


def _undo_record_count(db: Database) -> int:
    with db.session() as s:
        return len(list(s.scalars(
            select(MetadataOpRecord).where(MetadataOpRecord.op_type == "undo")
        ).all()))


def test_assembled_metadata_none_ticket_rejected(env):
    """已合法装配的元数据适配器：None 凭证直调 update_book 必须拒绝，原值不变、无成功记录。"""
    db, entry, _writer, _reader = env
    payload = {
        "action": "update", "book_id": BID1,
        "changes": {"title": "伪造改名"}, "op_id": "op-none", "op_type": "edit_single",
    }
    with pytest.raises(NoPermitError):
        entry._metadata.update_book(None, payload)
    assert _current_title(db, BID1) == "河上月色"
    assert _record_count(db) == 0


def test_assembled_metadata_forged_ticket_rejected(env):
    """已合法装配的元数据适配器：伪造票据直调 update_book 必须拒绝，原值不变、无成功记录。

    伪造票据要素（操作 METADATA_WRITE、目标 book_id）与本次调用一致，仅入口身份 /
    签名无效，避免因操作或目标不符而提前拒绝。
    """
    db, entry, _writer, _reader = env
    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.METADATA_WRITE, target=BID1,
        entry_id="forged-entry", entry_tag="0" * 64,
    )
    payload = {
        "action": "update", "book_id": BID1,
        "changes": {"title": "伪造改名"}, "op_id": "op-forged", "op_type": "edit_single",
    }
    with pytest.raises(TicketInvalidError):
        entry._metadata.update_book(forged_ticket, payload)
    assert _current_title(db, BID1) == "河上月色"
    assert _record_count(db) == 0


def test_assembled_metadata_undo_none_ticket_rejected(env):
    """已装配元数据适配器：None 凭证直调 apply_undo 必须拒绝，原值/记录不变、无 undo 记录。"""
    db, entry, writer, _ = env
    res = writer.apply_edit(BID1, {"title": "撤销前名"})
    assert res.ok, res.reason
    op_id = writer.list_records(BID1)[0].op_id
    before = _record_count(db)

    payload = {
        "action": "undo", "book_id": BID1,
        "op_id": op_id, "undo_op_id": "undo-none",
    }
    with pytest.raises(NoPermitError):
        entry._metadata.apply_undo(None, payload)

    assert _current_title(db, BID1) == "撤销前名"
    with db.session() as s:
        original = s.get(MetadataOpRecord, op_id)
        assert original.undone_at is None
    assert _record_count(db) == before
    assert _undo_record_count(db) == 0


def test_assembled_metadata_undo_forged_ticket_rejected(env):
    """已装配元数据适配器：伪造票据直调 apply_undo 必须拒绝，原值/记录不变、无 undo 记录。

    伪造票据要素（操作 METADATA_WRITE、目标 book_id）与本次调用一致，仅入口身份 /
    签名无效，避免因操作或目标不符而提前拒绝。
    """
    db, entry, writer, _ = env
    res = writer.apply_edit(BID1, {"title": "撤销前名"})
    assert res.ok, res.reason
    op_id = writer.list_records(BID1)[0].op_id
    before = _record_count(db)
    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.METADATA_WRITE, target=BID1,
        entry_id="forged-entry", entry_tag="0" * 64,
    )
    payload = {
        "action": "undo", "book_id": BID1,
        "op_id": op_id, "undo_op_id": "undo-forged",
    }
    with pytest.raises(TicketInvalidError):
        entry._metadata.apply_undo(forged_ticket, payload)

    assert _current_title(db, BID1) == "撤销前名"
    with db.session() as s:
        original = s.get(MetadataOpRecord, op_id)
        assert original.undone_at is None
    assert _record_count(db) == before
    assert _undo_record_count(db) == 0


# ---- B4：操作记录与撤销 ----

def test_record_matches_actual_change(env):
    db, _entry, writer, _ = env
    res = writer.apply_edit(BID1, {"title": "留痕改名"})
    assert res.ok
    records = writer.list_records(BID1)
    assert len(records) == 1
    rec = records[0]
    assert rec.status == "ok"
    assert rec.can_undo is True
    with db.session() as s:
        row = s.get(MetadataOpRecord, rec.op_id)
        import json
        changes = json.loads(row.field_changes)
        assert changes["title"]["after"] == "留痕改名"


def test_undo_restores_before_snapshot(env):
    db, _entry, writer, reader = env
    writer.apply_edit(BID1, {"title": "待撤销名"})
    records = writer.list_records(BID1)
    op_id = records[0].op_id

    res = writer.undo(op_id)
    assert res.ok, res.reason
    detail = reader.get_detail(BID1)
    assert detail.base.title == "河上月色"

    # 原记录标记已撤销，另新增一条 undo 记录。
    with db.session() as s:
        original = s.get(MetadataOpRecord, op_id)
        assert original.undone_at is not None
        undos = s.scalars(
            select(MetadataOpRecord).where(MetadataOpRecord.op_type == "undo")
        ).all()
        assert len(undos) == 1


def test_undo_blocked_after_later_change(env):
    db, entry, writer, _ = env
    writer.apply_edit(BID1, {"title": "第一轮"})
    op_id = writer.list_records(BID1)[0].op_id
    # 撤销前又做了一次新修改。
    writer.apply_edit(BID1, {"title": "第二轮"})

    res = writer.undo(op_id)
    assert not res.ok
    assert "已被修改" in res.reason or "阻止" in res.reason
    assert _current_title(db, BID1) == "第二轮"


def test_undo_twice_rejected(env):
    _db, _entry, writer, _ = env
    writer.apply_edit(BID1, {"title": "单次撤销"})
    op_id = writer.list_records(BID1)[0].op_id
    assert writer.undo(op_id).ok
    second = writer.undo(op_id)
    assert not second.ok


def test_empty_library_handled(tmp_path: Path):
    db = Database(tmp_path / "empty.db")
    db.create_all()
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    assert writer.preview_edit("x", {"title": "y"}).status == "not_found"
    assert writer.list_records() == []
    db.close()

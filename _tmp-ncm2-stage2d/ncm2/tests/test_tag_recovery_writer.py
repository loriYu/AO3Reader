"""A26-R3 历史标题标签受控回填 / 撤销编排隔离测试。

装配说明：``tmp_path`` 隔离 SQLite + 虚构夹具，调用**真实生产链路**——
``TagRecoveryService``（只读二次核对）、``TagRecoveryWriter``（编排）、
``LibraryWriter``（撤销 / 记录查询）、``ProtectedOperationEntry``（授权 / 审计 /
屏障 / 分发）、``MetadataGateway``（事务 / 乐观并发 / 前后快照 / 撤销冲突检测），
不用测试内自写模拟函数冒充生产链路。

全程不写正式库、不接正式资料目录 / 云端；不执行真实资料回填或真实撤销。
覆盖任务书 15 条：单本 / 批量回填、排除项、历史 / 待核实 / 歧义拒绝、简介逐字节
保留、身份字段不变、重复执行去重、预览后简介 / 版本冲突拒绝、单本失败隔离、
可撤销、撤销遇后续修改拒绝覆盖、审计不可用拒绝、授权屏障未通过拒绝、留痕一致。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.models import OP_TAG_RECOVERY, RecoverySnapshot, TagRecoveryPreview
from ncm2.library.orm import BookRow, BookVersionRow, MetadataOpRecord
from ncm2.library.tag_recovery_service import TagRecoveryService
from ncm2.library.tag_recovery_writer import TagRecoveryWriter
from ncm2.library.writer import LibraryWriter
from ncm2.security import AuditService
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext

from test_tag_recovery_service import _make_db, _seed


def _make_entry(root: Path, db: Database, *, isolated_test: bool = True,
                audit_service=None, grant_service=None) -> ProtectedOperationEntry:
    guard = PathGuard([root])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, hs, issuer, ctx, root / "stage", database=db,
        grant_service=grant_service, audit_service=audit_service,
        isolated_test=isolated_test,
    )


@pytest.fixture()
def env(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    recovery = TagRecoveryService(db)
    rw = TagRecoveryWriter(db, recovery, entry=entry, writer=writer)
    yield db, entry, recovery, rw, writer
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


def _summary(db: Database, book_id: str) -> str:
    return _row(db, book_id).summary or ""


def _record_count(db: Database) -> int:
    with db.session() as s:
        return len(list(s.scalars(select(MetadataOpRecord)).all()))


def _records(db: Database, book_id: str) -> list[MetadataOpRecord]:
    with db.session() as s:
        return list(s.scalars(
            select(MetadataOpRecord).where(MetadataOpRecord.book_id == book_id)
        ).all())


def _snap(rw: TagRecoveryWriter, book_id: str) -> RecoverySnapshot:
    """先 prepare 取得预览，再 capture 同一份已确认预览快照。"""
    return rw.capture(rw.prepare(book_id))


# ---- 1. 单本正常回填 ----

def test_apply_single_recovery_writes_tag_to_summary(env):
    db, _entry, _recovery, rw, _writer = env
    before = _summary(db, "b1")
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=_snap(rw, "b1"))

    assert res.ok, res.reason
    assert res.payload and res.payload.get("changed") is True
    new = _summary(db, "b1")
    assert new == "瓶邪\n\n" + before
    # 身份 / 其他字段不变。
    row = _row(db, "b1")
    assert row.title == "当前版书名"
    assert row.author == "文九"
    assert row.tags == ""


# ---- 6. 书名 / 作者 / 其他字段不变（批量场景下复核）----

def test_identity_fields_preserved_after_recovery(env):
    db, _e, _r, rw, _w = env
    row_before = _row(db, "b4")
    res = rw.apply_recovery("b4", ["黑花"], snapshot=_snap(rw, "b4"))
    assert res.ok, res.reason
    row_after = _row(db, "b4")
    assert row_after.title == row_before.title
    assert row_after.author == row_before.author
    assert row_after.tags == row_before.tags
    assert row_after.completion == row_before.completion
    assert row_after.rating == row_before.rating


# ---- 2. 多本批量回填 ----

def test_apply_batch_writes_each_book_independently(env):
    db, _e, _r, rw, _w = env
    scope = {bid: _snap(rw, bid) for bid in ("b1", "b4")}
    results = rw.apply_batch(
        {"b1": ["瓶邪"], "b4": ["黑花"]}, scope=scope,
    )
    by = {r["book_id"]: r for r in results}
    assert by["b1"]["ok"] is True
    assert by["b4"]["ok"] is True
    assert _summary(db, "b1") == "瓶邪\n\n一段围绕快递展开的故事。"
    assert _summary(db, "b4").startswith("黑花\n\n")


# ---- 3. 用户排除（未勾选）的标签不写入 ----

def test_empty_selection_is_empty_change_no_write(env):
    db, _e, _r, rw, _w = env
    before = _summary(db, "b1")
    res = rw.apply_recovery("b1", [], snapshot=_snap(rw, "b1"))  # 用户排除全部候选
    assert res.ok
    assert res.payload.get("changed") is False
    assert _summary(db, "b1") == before
    assert _record_count(db) == 0


# ---- 4. 历史版 / 待核实 / 歧义 / 未核实候选拒绝写入 ----

def test_historical_tag_rejected(env):
    db, _e, _r, rw, _w = env
    before = _summary(db, "b1")
    res = rw.apply_recovery("b1", ["H1"], snapshot=_snap(rw, "b1"))  # 历史版标签，不在允许集合
    assert not res.ok
    assert "不允许回填" in res.reason
    assert _summary(db, "b1") == before


def test_unverified_book_candidate_rejected(env):
    db, _e, _r, rw, _w = env
    res = rw.apply_recovery("b2", ["缓读"], snapshot=_snap(rw, "b2"))  # 无版本留痕 → unverified
    assert not res.ok
    assert _summary(db, "b2") == ""


def test_uncertain_book_candidate_rejected(env):
    db, _e, _r, rw, _w = env
    res = rw.apply_recovery("b3", ["高效文"], snapshot=_snap(rw, "b3"))  # relation uncertain → 待核实
    assert not res.ok
    assert _summary(db, "b3") == ""


def test_ambiguous_candidate_rejected(env):
    db, _e, _r, rw, _w = env
    res = rw.apply_recovery("b7", ["完结，番外全"], snapshot=_snap(rw, "b7"))  # 歧义项
    assert not res.ok
    assert _summary(db, "b7") == ""


# ---- 5. 原简介逐字节保留：首尾空格 / 多段换行 / 空简介 ----

def test_summary_whitespace_and_newlines_preserved(env):
    db, _e, _r, rw, _w = env
    original = _summary(db, "b4")
    res = rw.apply_recovery("b4", ["黑花"], snapshot=_snap(rw, "b4"))
    assert res.ok, res.reason
    new = _summary(db, "b4")
    head, _, body = new.partition("\n\n")
    assert head == "黑花"
    assert body == original  # 原简介首尾空格 / 内部换行逐字节保留


def test_empty_summary_preserved_with_head_tag_only(env):
    db, _e, _r, rw, _w = env
    res = rw.apply_recovery("b10", ["路径标"], snapshot=_snap(rw, "b10"))  # 空简介 + 一方缺指纹降级匹配
    assert res.ok, res.reason
    assert _summary(db, "b10") == "路径标"


# ---- 7. 重复执行不重复堆叠标签 ----

def test_second_apply_does_not_duplicate_tags(env):
    db, _e, _r, rw, _w = env
    snap = _snap(rw, "b1")
    first = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert first.ok, first.reason
    second = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert second.ok
    assert second.payload.get("changed") is False
    assert _summary(db, "b1") == "瓶邪\n\n一段围绕快递展开的故事。"
    # 第二次不新增操作记录。
    assert _record_count(db) == 1


# ---- 8. 预览后原简介被修改 → 拒绝写入 ----

def test_conflicting_summary_change_rejected(env):
    db, _e, _r, rw, _w = env
    snap = _snap(rw, "b1")
    # 预览后、回填前，简介被其他操作改掉。
    with db.session() as s:
        s.get(BookRow, "b1").summary = "被后续改掉的简介。"
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert "不一致" in res.reason
    assert _summary(db, "b1") == "被后续改掉的简介。"


# ---- 9. 预览后版本归属变化 → 拒绝写入 ----

def test_version_attribution_change_rejected(env):
    db, _e, _r, rw, _w = env
    snap = _snap(rw, "b1")
    # 把当前版留痕指纹改成与文件不符，使文件归属由 current 变为 unverified。
    with db.session() as s:
        ver = s.get(BookVersionRow, "v1")
        ver.sha256 = "z" * 64
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"


# ---- 10. 单本失败不影响其他资料的独立结果 ----

def test_batch_failure_isolated_per_book(env):
    db, _e, _r, rw, _w = env
    scope = {bid: _snap(rw, bid) for bid in ("b1", "b3", "b4")}
    results = rw.apply_batch(
        {"b1": ["瓶邪"], "b3": ["高效文"], "b4": ["黑花"]}, scope=scope,
    )
    by = {r["book_id"]: r for r in results}
    assert by["b1"]["ok"] is True
    assert by["b3"]["ok"] is False  # 待核实被拒，不拖垮其余
    assert by["b4"]["ok"] is True
    assert _summary(db, "b1").startswith("瓶邪")
    assert _summary(db, "b3") == ""
    assert _summary(db, "b4").startswith("黑花")


# ---- 11. 写入成功后可撤销 ----

def test_undo_restores_original_summary(env):
    db, _e, _r, rw, _w = env
    original = _summary(db, "b1")
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=_snap(rw, "b1"))
    assert res.ok, res.reason
    op_id = _records(db, "b1")[0].op_id

    undo = rw.undo(op_id)
    assert undo.ok, undo.reason
    assert _summary(db, "b1") == original


# ---- 12. 撤销遇后续修改 → 拒绝覆盖 ----

def test_undo_blocked_after_later_change(env):
    db, _e, _r, rw, w = env
    first = rw.apply_recovery("b1", ["瓶邪"], snapshot=_snap(rw, "b1"))
    assert first.ok
    op_id = _records(db, "b1")[0].op_id

    # 撤销前又做了一次新的简介修改。
    w.apply_edit("b1", {"summary": "第二轮被改掉的简介。"})
    undo = rw.undo(op_id)
    assert not undo.ok
    assert "已被修改" in undo.reason or "阻止" in undo.reason
    assert _summary(db, "b1") == "第二轮被改掉的简介。"


# ---- 13. 审计记录不可用 → 拒绝危险写入（非隔离形态）----

def test_audit_unavailable_denies_write(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    entry = _make_entry(tmp_path, db, isolated_test=False, audit_service=None, grant_service=None)
    writer = LibraryWriter(db, entry)
    recovery = TagRecoveryService(db)
    rw = TagRecoveryWriter(db, recovery, entry=entry, writer=writer)

    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=_snap(rw, "b1"))
    assert not res.ok
    assert "审计" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0
    db.close()


# ---- 14. 授权屏障未通过（生产形态无持久化授权服务）→ 拒绝 ----

def test_authorization_barrier_denies_write(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    audit = AuditService(db)
    entry = _make_entry(tmp_path, db, isolated_test=False, audit_service=audit, grant_service=None)
    writer = LibraryWriter(db, entry)
    recovery = TagRecoveryService(db)
    rw = TagRecoveryWriter(db, recovery, entry=entry, writer=writer)

    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=_snap(rw, "b1"))
    assert not res.ok
    assert "授权" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0
    db.close()


# ---- 15. 写入 / 撤销前后记录完整一致 ----

def test_record_snapshots_and_undo_record_consistent(env):
    db, _e, _r, rw, _w = env
    original = _summary(db, "b1")
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=_snap(rw, "b1"))
    assert res.ok, res.reason

    rec = _records(db, "b1")[0]
    assert rec.op_type == OP_TAG_RECOVERY
    assert rec.status == "ok"
    import json
    changes = json.loads(rec.field_changes)
    assert changes["summary"]["before"] == original
    assert changes["summary"]["after"] == "瓶邪\n\n" + original
    before_snap = json.loads(rec.before_json)
    after_snap = json.loads(rec.after_json)
    assert before_snap["summary"] == original
    assert after_snap["summary"] == "瓶邪\n\n" + original

    op_id = rec.op_id
    assert rw.undo(op_id).ok
    with db.session() as s:
        original_rec = s.get(MetadataOpRecord, op_id)
        assert original_rec.undone_at is not None
        undos = list(s.scalars(
            select(MetadataOpRecord).where(MetadataOpRecord.op_type == "undo")
        ).all())
    assert len(undos) == 1
    assert _summary(db, "b1") == original


# ---- 既有只读隔离回归：历史版 / 待核实 / 歧义仍不进允许集合 ----

def test_readonly_preview_allows_only_current_non_ambiguous(env):
    _db, _e, recovery, _rw, _w = env
    p1 = recovery.preview_for_book("b1")
    assert list(p1.preview_tags) == ["瓶邪"]
    p7 = recovery.preview_for_book("b7")
    assert list(p7.preview_tags) == []
    p6 = recovery.preview_for_book("b6")
    assert list(p6.preview_tags) == []


# =====================================================================
# A26-R3-R1：单本回填强制绑定已确认预览快照（fail-closed）
# =====================================================================

def _raw_snap(book_id: str, summary: str | None, updated_at: str | None,
              tags=()) -> RecoverySnapshot:
    return RecoverySnapshot(book_id, summary, updated_at, tuple(tags))


def _b1_iso(db: Database) -> str:
    return _row(db, "b1").updated_at.isoformat()


def test_missing_snapshot_object_denied(env):
    db, _e, _r, rw, _w = env
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=None)
    assert not res.ok
    assert "快照" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_missing_expected_summary_snapshot_denied(env):
    db, _e, _r, rw, _w = env
    snap = _raw_snap("b1", None, _b1_iso(db), ("瓶邪",))
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert "原简介" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_missing_expected_updated_at_snapshot_denied(env):
    db, _e, _r, rw, _w = env
    snap = _raw_snap("b1", "一段围绕快递展开的故事。", "", ("瓶邪",))
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert "更新时间" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_both_snapshot_fields_missing_denied(env):
    db, _e, _r, rw, _w = env
    snap = _raw_snap("b1", None, "", ())
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_invalid_snapshot_timestamp_format_denied(env):
    db, _e, _r, rw, _w = env
    snap = _raw_snap("b1", "一段围绕快递展开的故事。", "not-a-date", ("瓶邪",))
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert "格式无效" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_snapshot_book_id_mismatch_denied(env):
    db, _e, _r, rw, _w = env
    snap = _raw_snap("b4", _summary(db, "b4"), _row(db, "b4").updated_at.isoformat(), ("黑花",))
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert "不一致" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_conflicting_updated_at_change_rejected(env):
    db, _e, _r, rw, _w = env
    snap = _snap(rw, "b1")
    # 预览后、回填前，记录被其他操作更新（updated_at 前进）。
    with db.session() as s:
        s.get(BookRow, "b1").updated_at = datetime(2099, 1, 1, 12, 0, 0)
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert "并发" in res.reason or "重新预览" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_batch_missing_snapshot_summary_isolated_per_book(env):
    db, _e, _r, rw, _w = env
    # b3 缺少原简介快照；b1、b4 携带完整已确认快照。
    scope = {
        "b1": _snap(rw, "b1"),
        "b3": _raw_snap("b3", None, _row(db, "b3").updated_at.isoformat(), ()),
        "b4": _snap(rw, "b4"),
    }
    results = rw.apply_batch(
        {"b1": ["瓶邪"], "b3": ["高效文"], "b4": ["黑花"]}, scope=scope,
    )
    by = {r["book_id"]: r for r in results}
    assert by["b1"]["ok"] is True
    assert by["b3"]["ok"] is False  # 缺快照被拒，不拖垮其余两本
    assert by["b4"]["ok"] is True
    assert _summary(db, "b1").startswith("瓶邪")
    assert _summary(db, "b3") == ""
    assert _summary(db, "b4").startswith("黑花")
    # b3 拒绝路径不留操作记录。
    assert len(_records(db, "b3")) == 0


# =====================================================================
# A26-R3-R2：预览与 RecoverySnapshot 捕获时序一致
# =====================================================================

def test_preview_carries_same_session_updated_at(env):
    """正常预览取得的 updated_at 与预览时数据库记录一致（同一会话读取）。"""
    db, _e, _r, rw, _w = env
    p = rw.prepare("b1")
    row = _row(db, "b1")
    assert p.updated_at == row.updated_at.isoformat()


def test_capture_preserves_old_preview_time_after_db_change(env):
    """预览后库内 updated_at 变化，capture 仍保留旧预览时间，不补新时间。"""
    db, _e, _r, rw, _w = env
    preview = rw.prepare("b1")
    old_time = preview.updated_at
    with db.session() as s:
        s.get(BookRow, "b1").updated_at = datetime(2099, 1, 1, 12, 0, 0)
    snap = rw.capture(preview)
    assert snap is not None
    assert snap.updated_at == old_time
    assert snap.updated_at != _row(db, "b1").updated_at.isoformat()


def test_old_snapshot_after_time_change_rejected(env):
    """旧快照交回填：updated_at 已变，必须拒绝，不得写入或留痕。"""
    db, _e, _r, rw, _w = env
    preview = rw.prepare("b1")
    snap = rw.capture(preview)
    with db.session() as s:
        s.get(BookRow, "b1").updated_at = datetime(2099, 1, 1, 12, 0, 0)
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert "并发" in res.reason or "重新预览" in res.reason
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_old_snapshot_rejected_when_other_field_changed(env):
    """只改其他字段并推进 updated_at（简介未变），旧预览回填仍须拒绝。"""
    db, _e, _r, rw, _w = env
    preview = rw.prepare("b1")
    snap = rw.capture(preview)
    with db.session() as s:
        row = s.get(BookRow, "b1")
        row.completion = "完结"
        row.updated_at = datetime(2099, 1, 1, 12, 0, 0)
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert not res.ok
    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert _record_count(db) == 0


def test_capture_does_not_query_db(monkeypatch, env):
    """capture 不访问数据库重读更新时间；快照字段全部来自预览对象。"""
    db, _e, _r, rw, _w = env
    preview = rw.prepare("b1")

    def _raise(*args, **kwargs):
        raise AssertionError("capture 不得再访问数据库补填更新时间")

    monkeypatch.setattr(db, "session", _raise)
    snap = rw.capture(preview)
    assert snap is not None
    assert snap.updated_at == preview.updated_at
    assert snap.original_summary == preview.original_summary
    assert tuple(snap.allowed_tags) == tuple(preview.preview_tags)


def test_capture_rejects_failed_preview(env):
    """预览失败（资料不存在）时不生成可用于回填的有效快照。"""
    db, _e, _r, rw, _w = env
    missing = rw.prepare("zzz-nope")
    assert rw.capture(missing) is None


def test_capture_rejects_preview_without_updated_at(env):
    """预览缺少更新时间时不生成有效快照。"""
    db, _e, _r, rw, _w = env
    p = rw.prepare("b1")
    bare = TagRecoveryPreview(
        book_id=p.book_id, title=p.title, author=p.author,
        original_summary=p.original_summary, candidates=(),
        proposed_summary=p.proposed_summary, version_note=p.version_note,
        preview_tags=p.preview_tags, updated_at=None, status=p.status,
    )
    assert rw.capture(bare) is None


def test_full_preview_capture_apply_flow_succeeds(env):
    """正常 prepare → capture → apply_recovery 完整流程仍可成功回填。"""
    db, _e, _r, rw, _w = env
    preview = rw.prepare("b1")
    snap = rw.capture(preview)
    res = rw.apply_recovery("b1", ["瓶邪"], snapshot=snap)
    assert res.ok, res.reason
    assert _summary(db, "b1").startswith("瓶邪\n\n")


def test_batch_snapshot_times_per_book(env):
    """批量每本快照时间来自各自预览，不交叉、不统一补取。"""
    db, _e, _r, rw, _w = env
    p1 = rw.prepare("b1")
    s1 = rw.capture(p1)
    p4 = rw.prepare("b4")
    s4 = rw.capture(p4)
    assert s1.updated_at == _row(db, "b1").updated_at.isoformat()
    assert s4.updated_at == _row(db, "b4").updated_at.isoformat()
    assert s1.book_id == "b1" and s4.book_id == "b4"
    results = rw.apply_batch(
        {"b1": ["瓶邪"], "b4": ["黑花"]}, scope={"b1": s1, "b4": s4},
    )
    by = {r["book_id"]: r for r in results}
    assert by["b1"]["ok"] is True
    assert by["b4"]["ok"] is True

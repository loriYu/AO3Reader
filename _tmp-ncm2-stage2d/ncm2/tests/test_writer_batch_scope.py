"""批次 B 复核整改 P1-1：批量写回范围独立闸门（writer 层）。

复核风险：预览时不存在、执行前重新出现的记录，可能未经有效预览就被修改；
不存在 / 无效 / 无变化对象不得进入实际写回范围。本批在 writer 层设置不依赖
UI 的独立闸门：仅「已确认预览为有效（CHANGE_OK）」且快照有效的对象可写回。

覆盖：
- 预览时不存在、执行前才出现的记录，不得被写入；
- 预览对象被删除后执行，不得写入；
- 无效 / 无变化 / 越界对象不得扩大写回范围；
- 混合有效 / 无效 / 不存在对象时，实际写回范围严格等于确认的有效集合。

隔离临时目录 + 隔离 SQLite；不触正式库与云端。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import LibraryReader, LibraryWriter, seed_sample
from ncm2.library.models import CHANGE_OK
from ncm2.library.orm import BookRow
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext

BID1 = "a10000000000000000000000000001"  # 已完结 · 无变更（skipped）
BID2 = "a10000000000000000000000000002"  # 未完结 · 有效（ok）
BID3 = "a10000000000000000000000000003"  # 已完结 · 越界对象
GHOST = "ffffffffffffffffffffffffffffffff"  # 预览时不存在


def _make_entry(root: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([root])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, HashService(), issuer, ctx, root / "stage", database=db,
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


def _scope(preview) -> dict[str, str]:
    return {
        e.book_id: e.expected_updated_at
        for e in preview.entries
        if e.status == CHANGE_OK
    }


def _insert_ghost(db: Database) -> None:
    now = datetime.now(timezone.utc)
    with db.session() as s:
        s.add(BookRow(
            book_id=GHOST, title="后出现的记录", author="佚名",
            sort_title="后出现的记录", sort_author="佚名",
            completion="未完结", rating=2, tags="[]",
            created_at=now, updated_at=now,
        ))


def _completion(db: Database, book_id: str) -> str | None:
    with db.session() as s:
        row = s.get(BookRow, book_id)
        return row.completion if row is not None else None


def test_missing_then_reappearing_is_not_written(env):
    """预览时不存在的记录，执行前才出现：不在有效范围，拒绝写入。"""
    db, _entry, writer, _reader = env
    op = "batch_completion"
    draft = {"completion": "已完结"}

    preview = writer.preview_batch([BID2, GHOST], op, draft)
    scope = _scope(preview)
    assert set(scope) == {BID2}  # GHOST 预览时不存在，不在范围

    # 预览之后记录才重新出现。
    _insert_ghost(db)

    results = writer.apply_batch([BID2, GHOST], draft, op, scope=scope)
    by_id = {r["book_id"]: r for r in results}

    assert by_id[GHOST]["ok"] is False
    assert "范围" in (by_id[GHOST]["reason"] or "")
    # 后出现的记录未被改写。
    assert _completion(db, GHOST) == "未完结"
    # 范围内的 BID2 正常变更。
    assert by_id[BID2]["ok"] is True
    assert _completion(db, BID2) == "已完结"


def test_previewed_then_deleted_is_not_written(env):
    """预览对象执行时已被删除：存在性核验拒绝，不写入。"""
    db, _entry, writer, _reader = env
    op = "batch_completion"
    draft = {"completion": "已完结"}

    preview = writer.preview_batch([BID2], op, draft)
    scope = _scope(preview)
    assert set(scope) == {BID2}

    # 预览后记录被删除。
    with db.session() as s:
        row = s.get(BookRow, BID2)
        s.delete(row)

    results = writer.apply_batch([BID2], draft, op, scope=scope)
    assert results[0]["ok"] is False
    assert results[0]["changed"] is False
    assert _completion(db, BID2) is None


def test_out_of_scope_ids_rejected_regardless_of_existence(env):
    """扩大传入的 ids（含无变化 / 越界 / 不存在）：写回范围严格等于白名单。"""
    db, _entry, writer, reader = env
    op = "batch_completion"
    draft = {"completion": "已完结"}

    preview = writer.preview_batch([BID1, BID2, GHOST], op, draft)
    scope = _scope(preview)
    # BID1 无变化（skipped）、GHOST 不存在，均不进范围；仅 BID2 有效。
    assert set(scope) == {BID2}

    # 故意扩大传入范围：BID1（无变化）、BID3（预览外）、GHOST（不存在）。
    results = writer.apply_batch(
        [BID1, BID2, BID3, GHOST], draft, op, scope=scope,
    )
    by_id = {r["book_id"]: r for r in results}

    for rejected in (BID1, BID3, GHOST):
        assert by_id[rejected]["ok"] is False
        assert by_id[rejected]["changed"] is False

    # 越界对象未被错误改写：BID1/BID3 本就已完结，GHOST 不存在。
    assert _completion(db, BID1) == "已完结"
    assert _completion(db, BID3) == "已完结"
    assert _completion(db, GHOST) is None

    # 实际成功变更的集合严格等于确认的有效范围。
    changed = {r["book_id"] for r in results if r["changed"]}
    assert changed == set(scope) == {BID2}
    assert reader.get_detail(BID2).base.completion == "已完结"


def test_scope_required_for_confirmed_batch(env):
    """批量确认写回必须带有效范围白名单；白名单为空时不得写任何对象。"""
    db, _entry, writer, _reader = env
    draft = {"completion": "已完结"}
    results = writer.apply_batch([BID2, BID3], draft, "batch_completion", scope={})
    by_id = {r["book_id"]: r for r in results}
    assert all(not r["ok"] for r in results)
    assert all("范围" in (r["reason"] or "") for r in results)
    assert _completion(db, BID2) == "未完结"
    assert _completion(db, BID3) == "已完结"


def test_missing_scope_none_is_rejected_without_fallback(env):
    """不传 scope（None）：整体拒绝，不退回「无快照即按当前快照」的旧路径。"""
    db, _entry, writer, _reader = env
    draft = {"completion": "已完结"}

    results = writer.apply_batch([BID2, BID3], draft, "batch_completion")
    by_id = {r["book_id"]: r for r in results}

    assert all(not r["ok"] for r in results)
    assert all("范围" in (r["reason"] or "") for r in results)
    # 旧兼容路径被关闭：范围内的 BID2 未被改写，无操作记录落库。
    assert _completion(db, BID2) == "未完结"
    assert _completion(db, BID3) == "已完结"
    assert writer.list_records() == []


def test_none_or_empty_snapshot_in_scope_is_rejected(env):
    """白名单中快照为 None / 空串的条目不得被解释为当前快照，拒绝写入。"""
    db, _entry, writer, _reader = env
    draft = {"completion": "已完结"}

    results = writer.apply_batch(
        [BID2, BID3], draft, "batch_completion",
        scope={BID2: None, BID3: ""},
    )
    by_id = {r["book_id"]: r for r in results}

    assert all(not r["ok"] for r in results)
    assert all("范围" in (r["reason"] or "") for r in results)
    assert _completion(db, BID2) == "未完结"
    assert _completion(db, BID3) == "已完结"
    assert writer.list_records() == []

"""批次 B 定向修复：预览确认一致性（writer 层）。

覆盖：
- 单条：使用过期并发快照写回被拒绝，且不覆盖后续修改；重新预览取新快照后可保存；
- 批量：逐条绑定并发快照，快照过期的条目单独标记失败，不冒充预览结果；
- 批量：新鲜快照逐条写回成功。

隔离临时目录 + 隔离 SQLite；不触正式库与云端。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import LibraryReader, LibraryWriter, seed_sample
from ncm2.library.orm import BookRow
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
BID3 = "a10000000000000000000000000003"

from ncm2.library.models import CHANGE_OK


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


def _touch_stale(db: Database, book_id: str) -> None:
    """直接在隔离库把 updated_at 拨到未来，使旧并发快照过期（不做业务改值）。"""
    with db.session() as s:
        row = s.get(BookRow, book_id)
        row.updated_at = datetime(2026, 1, 1, 0, 0, 0)


def _title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


def test_single_stale_snapshot_rejected_without_overwrite(env):
    db, _entry, writer, _reader = env
    preview = writer.preview_edit(BID1, {"title": "改名A"})
    stale = preview.expected_updated_at
    assert stale is not None

    # 预览之后记录被另一操作改动（快照过期）。
    _touch_stale(db, BID1)

    res = writer.apply_edit(
        BID1, {"title": "改名A"}, expected_updated_at=stale,
    )
    assert not res.ok
    assert "重新预览" in res.reason or "并发" in res.reason
    # 过期快照不得覆盖后续修改。
    assert _title(db, BID1) == "河上月色"


def test_single_repreview_then_save_succeeds(env):
    db, _entry, writer, reader = env
    preview1 = writer.preview_edit(BID1, {"title": "改名A"})
    _touch_stale(db, BID1)
    # 旧快照被拒绝。
    assert not writer.apply_edit(
        BID1, {"title": "改名A"}, expected_updated_at=preview1.expected_updated_at,
    ).ok

    # 重新预览取到新快照后，再次确认才能写入。
    preview2 = writer.preview_edit(BID1, {"title": "改名B"})
    res = writer.apply_edit(
        BID1, {"title": "改名B"}, expected_updated_at=preview2.expected_updated_at,
    )
    assert res.ok, res.reason
    assert reader.get_detail(BID1).base.title == "改名B"


def _ok_scope(preview) -> dict[str, str]:
    """只收预览状态为有效（CHANGE_OK）的条目及其并发快照。"""
    return {
        e.book_id: e.expected_updated_at
        for e in preview.entries
        if e.status == CHANGE_OK
    }


def test_batch_stale_entry_marked_failed_others_succeed(env):
    db, _entry, writer, reader = env
    op = "batch_rating"
    draft = {"rating": 3}
    preview = writer.preview_batch([BID2, BID3], op, draft)
    scope = _ok_scope(preview)

    # BID2 在预览后被改动，快照过期；BID3 快照保持新鲜。
    _touch_stale(db, BID2)

    results = writer.apply_batch(
        [BID2, BID3], draft, op, scope=scope,
    )
    by_id = {r["book_id"]: r for r in results}

    assert by_id[BID2]["ok"] is False
    assert "重新预览" in (by_id[BID2]["reason"] or "") or "并发" in (by_id[BID2]["reason"] or "")
    # BID3 新鲜快照下成功。
    assert by_id[BID3]["ok"] is True
    assert reader.get_detail(BID3).base.rating == 3
    # 过期条目未被旧预览结果冒充为成功。
    assert by_id[BID2]["changed"] is False


def test_batch_fresh_snapshots_all_succeed(env):
    db, _entry, writer, reader = env
    op = "batch_rating"
    draft = {"rating": 3}
    preview = writer.preview_batch([BID2, BID3], op, draft)
    scope = _ok_scope(preview)

    results = writer.apply_batch(
        [BID2, BID3], draft, op, scope=scope,
    )
    assert all(r["ok"] for r in results)
    by_id = {r["book_id"]: r for r in results}
    assert by_id[BID2]["changed"] is True
    assert by_id[BID3]["changed"] is True

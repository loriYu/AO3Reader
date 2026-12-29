"""D8-7 服务层：资料核心元数据编辑 → 持久化 → 重新读取闭环 E2E 测试。

全部使用隔离临时目录 + 隔离 SQLite，不连接正式库、正式资料目录或云端。
写回一律经 ``LibraryWriter`` → 统一执行入口 → ``MetadataGateway`` 真实落库，
不在 Writer / Repository 层做 mock，也不直连会话伪造写回。

覆盖任务书验收点：
- 每个可编辑字段正常保存并重新从库读取；
- 多字段同时修改；未修改字段（含系统 / 派生字段）保持原值；
- 空值 / 非法值 / 越界值 / 类型错误校验失败不写入、不伪报成功；
- 保存后退出详情再重新读取，结果仍正确；列表与详情显示一致；
- 连续保存成功；过期乐观并发快照被拒；
- 非白名单身份 / 标记字段不得被写入。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.core.hash_service import HashService
from ncm2.core.metadata_gateway import MetadataGatewayError  # noqa: F401
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import LibraryReader, LibraryWriter, seed_sample
from ncm2.library import tags as tags_mod
from ncm2.library.orm import BookRow, MetadataOpRecord
from ncm2.security import OperationKind
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
BID3 = "a10000000000000000000000000003"
BID4 = "a10000000000000000000000000004"
BID5 = "a10000000000000000000000000005"
BID6 = "a10000000000000000000000000006"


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
    yield db, writer, reader
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


def _record_count(db: Database, book_id: str) -> int:
    with db.session() as s:
        return int(len(list(s.scalars(
            select(MetadataOpRecord).where(MetadataOpRecord.book_id == book_id)
        ).all())))


# ---- 逐字段正常保存并重新从库读取 ----

def test_roundtrip_title(env):
    db, writer, reader = env
    res = writer.apply_edit(BID1, {"title": "河上月色·定稿"})
    assert res.ok, res.reason
    detail = reader.get_detail(BID1)
    assert detail.base.title == "河上月色·定稿"
    assert detail.sort_title == "河上月色·定稿"


def test_roundtrip_author_normalized(env):
    db, writer, reader = env
    # 首尾分隔符 / 空白应被清洗归一；作者可空。
    res = writer.apply_edit(BID2, {"author": "  顾承安 — "})
    assert res.ok, res.reason
    detail = reader.get_detail(BID2)
    assert detail.base.author == "顾承安"
    assert detail.sort_author == "顾承安"


def test_roundtrip_completion(env):
    _db, writer, reader = env
    res = writer.apply_edit(BID3, {"completion": "未完结"})
    assert res.ok, res.reason
    assert reader.get_detail(BID3).base.completion == "未完结"


def test_roundtrip_tags(env):
    _db, writer, reader = env
    res = writer.apply_edit(BID6, {"tags": "日常、古风、山居"})
    assert res.ok, res.reason
    tags = tags_mod.parse_tags(reader.get_detail(BID6).base.tags)
    assert {t["t"] for t in tags} == {"日常", "古代", "山居"}


def test_roundtrip_summary(env):
    _db, writer, reader = env
    res = writer.apply_edit(BID4, {"summary": "补录后的简介正文。"})
    assert res.ok, res.reason
    detail = reader.get_detail(BID4)
    assert detail.summary == "补录后的简介正文。"


def test_roundtrip_rating(env):
    _db, writer, reader = env
    # BID5 原为程序判定的待删候选 1；人工可改为普通 2。
    res = writer.apply_edit(BID5, {"rating": 2})
    assert res.ok, res.reason
    assert reader.get_detail(BID5).base.rating == 2


# ---- 多字段同改：系统 / 派生字段保持原值 ----

def test_multi_field_edit_preserves_system_and_derived(env):
    db, writer, reader = env
    before = _row(db, BID1)
    before_snapshot = {
        "series": before.series,
        "source_platform": before.source_platform,
        "body_cleaned": before.body_cleaned,
        "confirmed": before.confirmed,
        "needs_confirm": before.needs_confirm,
        "title_flagged": before.title_flagged,
        "author_pending": before.author_pending,
        "created_at": before.created_at,
        "tags": before.tags,
        "summary": before.summary,
    }

    res = writer.apply_edit(BID1, {
        "title": "多字段书名", "author": "多字段作者",
        "completion": "未完结", "rating": 2,
    })
    assert res.ok, res.reason

    after = _row(db, BID1)
    # 可编辑字段已落库。
    assert after.title == "多字段书名"
    assert after.author == "多字段作者"
    assert after.completion == "未完结"
    assert after.rating == 2
    # 未在草稿中的字段一律保持原值，不得被空输入 / 缺省值批量清空。
    for key, value in before_snapshot.items():
        assert getattr(after, key) == value, f"字段 {key} 被意外改动"

    # 派生统计字段在隔离库内无文件 / 版本留痕，不得被元数据编辑伪造。
    summary = reader.get_detail(BID1).base
    assert summary.chars == 0
    assert summary.size == 0
    assert summary.seq == 0
    assert summary.chapters == 0


# ---- 非法 / 越界 / 类型错误：拒绝写入、不伪报、不留痕 ----

def test_invalid_title_rejected_original_preserved(env):
    db, writer, reader = env
    before = _row(db, BID1).title
    res = writer.apply_edit(BID1, {"title": "   "})
    assert not res.ok
    assert "书名不能为空" in res.reason
    assert _row(db, BID1).title == before
    assert _record_count(db, BID1) == 0
    assert reader.get_detail(BID1).base.title == before


def test_invalid_completion_rejected(env):
    db, writer, _reader = env
    before = _row(db, BID2).completion
    res = writer.apply_edit(BID2, {"completion": "连载中"})
    assert not res.ok
    assert "完结状态取值非法" in res.reason
    assert _row(db, BID2).completion == before
    assert _record_count(db, BID2) == 0


def test_rating_candidate_and_out_of_range_rejected(env):
    db, writer, _reader = env
    before = _row(db, BID5).rating
    # 1=待删候选，程序判定，人工不可设。
    res1 = writer.apply_edit(BID5, {"rating": 1})
    assert not res1.ok
    assert _row(db, BID5).rating == before
    # 4 越界。
    res2 = writer.apply_edit(BID5, {"rating": 4})
    assert not res2.ok
    assert _row(db, BID5).rating == before
    # 类型错误。
    res3 = writer.apply_edit(BID5, {"rating": "abc"})
    assert not res3.ok
    assert _row(db, BID5).rating == before
    assert _record_count(db, BID5) == 0


def test_invalid_draft_does_not_partial_write(env):
    db, writer, _reader = env
    before = _row(db, BID1)
    before_snapshot = {
        "title": before.title, "author": before.author,
        "completion": before.completion, "rating": before.rating, "tags": before.tags,
    }
    # 同一草稿混入非法分级；整份草稿必须被拒，合法字段也不得部分写入。
    res = writer.apply_edit(BID1, {"title": "应被拒标题", "rating": 1})
    assert not res.ok
    after = _row(db, BID1)
    for key, value in before_snapshot.items():
        assert getattr(after, key) == value
    assert _record_count(db, BID1) == 0


def test_unchanged_bookmark_is_skipped_without_record(env):
    db, writer, reader = env
    res = writer.apply_edit(BID1, {
        "title": "河上月色", "author": "林晚照", "completion": "已完结",
    })
    assert res.ok
    assert res.payload and res.payload.get("changed") is False
    assert _record_count(db, BID1) == 0
    assert reader.get_detail(BID1).base.title == "河上月色"


# ---- 保存后列表与详情一致 ----

def test_list_and_detail_consistent_after_save(env):
    db, writer, reader = env
    res = writer.apply_edit(BID1, {
        "title": "一致性书名", "author": "一致性作者",
        "completion": "未完结", "tags": "日常、古风",
        "summary": "一致性简介。", "rating": 3,
    })
    assert res.ok, res.reason

    detail = reader.get_detail(BID1)
    _, rows = reader.list_page()
    row = next(r for r in rows if r.book_id == BID1)

    assert row.title == detail.base.title == "一致性书名"
    assert row.author == detail.base.author == "一致性作者"
    assert row.completion == detail.base.completion == "未完结"
    assert row.rating == detail.base.rating == 3
    assert row.tag_text == "日常、古代"
    assert detail.summary == "一致性简介。"


# ---- 连续保存与乐观并发 ----

def test_sequential_saves_then_stale_snapshot_rejected(env):
    db, writer, reader = env
    # 第一次保存（隔离旧链不传快照）。
    first = writer.apply_edit(BID1, {"title": "第一轮书名"})
    assert first.ok, first.reason
    assert reader.get_detail(BID1).base.title == "第一轮书名"

    # 第二次保存使用最新预览快照，应成功。
    preview = writer.preview_edit(BID1, {"title": "第二轮书名"})
    assert preview.status == "ok"
    second = writer.apply_edit(
        BID1, {"title": "第二轮书名"},
        expected_updated_at=preview.expected_updated_at,
    )
    assert second.ok, second.reason
    assert reader.get_detail(BID1).base.title == "第二轮书名"

    # 复用第一次过期快照再写：并发核验必须拒绝，且不覆盖现状。
    stale = writer.apply_edit(
        BID1, {"title": "过期快照书名"},
        expected_updated_at="1999-01-01T00:00:00",
    )
    assert not stale.ok
    assert "乐观并发" in stale.reason
    assert reader.get_detail(BID1).base.title == "第二轮书名"


# ---- 非白名单字段不得越权写入 ----

def test_non_whitelist_fields_stripped_and_not_written(env):
    db, writer, _reader = env
    before = _row(db, BID1)
    before_snapshot = {
        "series": before.series, "source_platform": before.source_platform,
        "body_cleaned": before.body_cleaned, "confirmed": before.confirmed,
        "needs_confirm": before.needs_confirm, "title_flagged": before.title_flagged,
        "author_pending": before.author_pending, "created_at": before.created_at,
    }
    # source_platform 本批已纳入受控白名单（仅接受已知标准名），不再属于越权字段；
    # series / 系统派生字段仍不得越权写入。
    res = writer.apply_edit(BID1, {
        "title": "白名单内书名",
        "series": "越权系列",
        "body_cleaned": False, "confirmed": False, "needs_confirm": True,
        "book_id": "z", "created_at": "1970-01-01",
    })
    assert res.ok, res.reason
    after = _row(db, BID1)
    assert after.title == "白名单内书名"
    for key, value in before_snapshot.items():
        assert getattr(after, key) == value, f"越权字段 {key} 被写入"

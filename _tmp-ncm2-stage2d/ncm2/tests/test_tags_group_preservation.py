"""批次 B 复核整改 P2-1：编辑标签时保留原有分组。

复核问题：编辑框只回填标签名，保存时整组被归到「其他」，可能丢失原有分类。
本批最小修复：写回时同名标签沿用原分组，新增标签才归「其他」；不在本批实现
完整分类词库编辑。

覆盖：
- merge_groups 同名沿用原分组、新增归其他、被移除标签不保留；
- writer 单条写回后原有分组不被降级；
- 标签未改动时旧分类原样保留。

隔离临时目录 + 隔离 SQLite；不触正式库与云端。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import LibraryReader, LibraryWriter, seed_sample, tags as tags_mod
from ncm2.library.orm import BookRow
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext

BID1 = "a10000000000000000000000000001"  # tags: [{"g":"题材","t":"日常"}]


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


def test_merge_groups_keeps_original_group():
    old = [
        {"g": "题材", "t": "日常"},
        {"g": "系列", "t": "云栖"},
    ]
    merged = tags_mod.merge_groups(old, "日常、新增标签")
    by_name = {t["t"]: t["g"] for t in merged}

    # 同名标签沿用原分组；不认识的新增标签归其他；被移除的旧标签不保留。
    assert by_name["日常"] == "题材"
    assert by_name["新增标签"] == tags_mod.DEFAULT_GROUP
    assert "云栖" not in by_name


def test_merge_groups_parses_structured_json_tags():
    """结构化标签 JSON 候选（标签结构）按列表解析，不被当自由文本逐字符拆分。"""
    old = [{"g": "题材", "t": "日常"}]
    structured = tags_mod.serialize_tags([
        {"g": "世界观背景", "t": "现代"},
        {"g": "文风氛围", "t": "治愈"},
    ])
    merged = tags_mod.merge_groups(old, structured)
    by_name = {t["t"]: t["g"] for t in merged}
    assert set(by_name) == {"现代", "治愈"}
    assert by_name["现代"] == "世界观背景"
    assert by_name["治愈"] == "文风氛围"
    # 被移除的旧标签不保留
    assert "日常" not in by_name


def test_writeback_preserves_existing_group(env):
    db, _entry, writer, reader = env
    # 编辑标签：保留原「日常」，新增「古风」（规整为体系标签「古代」）。
    res = writer.apply_edit(BID1, {"tags": "日常、古风"})
    assert res.ok, res.reason

    tags = tags_mod.parse_tags(reader.get_detail(BID1).base.tags)
    by_name = {t["t"]: t["g"] for t in tags}
    # 原「日常」分组不被降级；认识的新标签归体系分组（古代 → 世界观背景）。
    assert by_name["日常"] == "题材"
    assert by_name["古代"] == "世界观背景"


def test_untouched_tags_keep_original_classification(env):
    db, _entry, writer, reader = env
    # 只改标题，不动标签：原分类原样保留。
    res = writer.apply_edit(BID1, {"title": "改名后的标题"})
    assert res.ok, res.reason

    tags = tags_mod.parse_tags(reader.get_detail(BID1).base.tags)
    assert tags == [{"g": "题材", "t": "日常"}]
    with db.session() as s:
        assert s.get(BookRow, BID1).tags == '[{"g":"题材","t":"日常"}]'

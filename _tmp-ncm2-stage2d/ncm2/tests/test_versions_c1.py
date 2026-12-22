"""C-1 隔离测试：本地最小版本留痕与同版识别（入库侧，隔离库）。

口径：
- 仅隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘；
- 同版判定只认 SHA256 + 大小，不凭文件名 / 标题；
- 旧版本只转历史不删除；同一本书至多一条 current；身份不确定记 uncertain，
  不自动合并、不切换当前版本、不覆盖原始资料。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import orm
from ncm2.library.ingest import IngestService
from ncm2.library.ingest import versioning
from ncm2.library.ingest.models import STATE_FAILED, STATE_INGESTED


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _write(paths: Ncm2Paths, rel: str, text: str) -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


def _item(report, name: str):
    for it in report.items:
        if it.original_name == name:
            return it
    raise AssertionError(f"未找到条目: {name}")


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService())
    yield db, svc, paths
    db.close()


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _versions(db: Database, book_id: str) -> list[dict]:
    with db.session() as s:
        rows = s.scalars(
            select(orm.BookVersionRow).where(orm.BookVersionRow.book_id == book_id)
            .order_by(orm.BookVersionRow.created_at, orm.BookVersionRow.version_id)
        ).all()
        return [
            {
                "version_id": r.version_id, "sha256": r.sha256, "size": r.size,
                "status": r.status, "relation": r.relation,
                "parent_version_id": r.parent_version_id, "source_path": r.source_path,
                "original_name": r.original_name, "created_at": r.created_at,
            }
            for r in rows
        ]


# ---- 1. 首次入库生成版本记录 ----

def test_first_ingest_creates_initial_version(env):
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("甲。"))
    r = svc.import_paths([str(paths.library)])
    book_id = r.items[0].book_id
    assert book_id

    versions = _versions(db, book_id)
    assert len(versions) == 1
    v = versions[0]
    assert v["status"] == orm.VERSION_STATUS_CURRENT
    assert v["relation"] == orm.REL_INITIAL
    assert v["sha256"] == r.items[0].sha256
    assert v["size"] == r.items[0].size
    assert v["source_path"]
    assert v["created_at"] is not None

    cur = svc.get_current_version(book_id)
    assert cur is not None and cur["version_id"] == v["version_id"]


# ---- 2. 同哈希同大小再次入库：同版跳过，不重复建版本 ----

def test_same_content_same_path_skipped_no_new_version(env):
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("甲。"))
    first = svc.import_paths([str(paths.library)])
    book_id = first.items[0].book_id

    # 同路径同内容再入库（路径级幂等跳过）。
    second = svc.import_paths([str(paths.library)])
    assert second.items[0].state == "skipped"

    versions = _versions(db, book_id)
    assert len(versions) == 1


# ---- 3. 不同路径相同内容：关联既有版本，不重复造内容实体 ----

def test_same_content_other_path_associated(env):
    db, svc, paths = env
    content = _body("同内容")
    _write(paths, "沈既明-北岸来信.txt", content)
    first = svc.import_paths([str(paths.library)])
    book_id = first.items[0].book_id

    _write(paths, "另一目录/沈既明-北岸来信.txt", content)
    second = svc.import_paths([str(paths.library)])
    # 哈希命中既有书 → duplicate，不重复建 BookRow。
    assert second.items[0].state == "duplicate"
    assert second.items[0].book_id == book_id

    # 版本表同内容只一条（复用既有内容版本，不重复制造内容实体）；
    # 来源路径关系由 book_files 保留两条。
    versions = _versions(db, book_id)
    assert len(versions) == 1
    assert versions[0]["sha256"] == first.items[0].sha256
    with db.session() as s:
        files = s.scalars(
            select(orm.BookFileRow).where(orm.BookFileRow.book_id == book_id)
        ).all()
    assert len(files) == 2
    assert _count(db, orm.BookRow) == 1


# ---- 4. 同路径内容变化：新版本，旧版本转历史 ----

def test_same_path_change_creates_new_version_old_historical(env):
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("旧版内容甲。"))
    first = svc.import_paths([str(paths.library)])
    book_id = first.items[0].book_id
    old = versions_before = _versions(db, book_id)[0]

    new_sha = HashService.hash_bytes(_body("新版内容乙。").encode("utf-8"))
    new_version_id = svc.register_version_change(
        book_id, source_path=str(paths.library / "沈既明-北岸来信.txt"),
        sha=new_sha, size=len(_body("新版内容乙。").encode("utf-8")),
        original_name="沈既明-北岸来信.txt",
    )
    assert new_version_id

    versions = _versions(db, book_id)
    assert len(versions) == 2
    old_row, new_row = versions
    assert old_row["status"] == orm.VERSION_STATUS_HISTORICAL
    assert new_row["status"] == orm.VERSION_STATUS_CURRENT
    assert old_row["relation"] == orm.REL_INITIAL
    assert new_row["relation"] == orm.REL_CHANGED
    # 父子链：新版本指向旧版本。
    assert new_row["parent_version_id"] == old_row["version_id"]
    # 旧版本指纹 / 路径 / 时间未被覆盖。
    assert old_row["sha256"] == old["sha256"]
    assert old_row["source_path"] == old["source_path"]
    assert old_row["created_at"] == old["created_at"]


# ---- 5. 同一资料多个版本保留历史 ----

def test_multiple_versions_keep_history_chain(env):
    db, svc, paths = env
    _write(paths, "书.txt", _body("v1。"))
    first = svc.import_paths([str(paths.library)])
    book_id = first.items[0].book_id

    for idx, text in enumerate(("v2 内容", "v3 内容"), start=2):
        data = _body(text).encode("utf-8")
        svc.register_version_change(
            book_id, source_path=str(paths.library / "书.txt"),
            sha=HashService.hash_bytes(data), size=len(data), original_name="书.txt",
        )

    versions = _versions(db, book_id)
    assert len(versions) == 3
    assert [v["relation"] for v in versions] == [
        orm.REL_INITIAL, orm.REL_CHANGED, orm.REL_CHANGED,
    ]
    # 仅最后一条 current，前两条历史；父子链 v3→v2→v1。
    current = [v for v in versions if v["status"] == orm.VERSION_STATUS_CURRENT]
    assert len(current) == 1 and current[0]["sha256"] == versions[-1]["sha256"]
    assert versions[1]["parent_version_id"] == versions[0]["version_id"]
    assert versions[2]["parent_version_id"] == versions[1]["version_id"]


# ---- 6. 当前版本唯一性 ----

def test_current_version_unique(env):
    db, svc, paths = env
    _write(paths, "书.txt", _body("a。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id
    data = _body("b。").encode("utf-8")
    svc.register_version_change(
        book_id, source_path=str(paths.library / "书.txt"),
        sha=HashService.hash_bytes(data), size=len(data), original_name="书.txt",
    )
    with db.session() as s:
        n = s.scalar(
            select(func.count()).select_from(orm.BookVersionRow).where(
                orm.BookVersionRow.book_id == book_id,
                orm.BookVersionRow.status == orm.VERSION_STATUS_CURRENT,
            )
        )
    assert n == 1


# ---- 7. 连续两次版本登记（竞争序）不产生多个当前版本 ----

def test_two_sequential_changes_single_current(env):
    db, svc, paths = env
    _write(paths, "书.txt", _body("a。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id
    for text in ("b。", "c。"):
        data = _body(text).encode("utf-8")
        svc.register_version_change(
            book_id, source_path=str(paths.library / "书.txt"),
            sha=HashService.hash_bytes(data), size=len(data), original_name="书.txt",
        )
    cur = svc.get_current_version(book_id)
    versions = _versions(db, book_id)
    assert cur is not None
    assert cur["version_id"] == versions[-1]["version_id"]
    assert sum(v["status"] == orm.VERSION_STATUS_CURRENT for v in versions) == 1


# ---- 8. 事务中途失败回滚，不留半成品 ----

def test_failed_transaction_rolls_back_versions(env):
    db, svc, paths = env
    _write(paths, "书.txt", _body("a。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    data = _body("回滚版本").encode("utf-8")
    try:
        with db.session() as s:
            versioning.record_change(
                s, book_id=book_id,
                source_path=str(paths.library / "书.txt"),
                sha=HashService.hash_bytes(data), size=len(data),
                original_name="书.txt",
            )
            raise RuntimeError("模拟中途失败，触发回滚")
    except RuntimeError:
        pass

    versions = _versions(db, book_id)
    assert len(versions) == 1  # 失败的新版本未落库，无半成品。
    assert versions[0]["status"] == orm.VERSION_STATUS_CURRENT


# ---- 9. 文件缺失 / 零字节 / 哈希为空：保守处理，不建版本 ----

def test_missing_and_zero_byte_conservative(env):
    db, svc, paths = env
    # 零字节文件：链路判失败，不入库、不建版本。
    (paths.library / "empty.txt").write_text("", encoding="utf-8")
    r_empty = svc.import_paths([str(paths.library)])
    assert r_empty.items[0].state == "failed"
    assert _count(db, orm.BookVersionRow) == 0

    # 不存在的路径：受理阶段判不可访问（unsupported），不建版本。
    r_missing = svc.import_paths([str(paths.library / "no-such-file.txt")])
    assert r_missing.items[0].state == "unsupported"
    assert _count(db, orm.BookVersionRow) == 0

    # 空哈希 / 空书不建版本。
    assert svc.register_version_change("", "/x", "", 0) == ""
    assert svc.register_version_change("missing-book", "/x", "a" * 64, 10) == ""
    assert _count(db, orm.BookVersionRow) == 0


# ---- 10. 不同资料不能仅凭相同文件名合并版本 ----

def test_same_filename_different_content_not_merged(env):
    db, svc, paths = env
    _write(paths, "同名书.txt", _body("甲书内容。"))
    first = svc.import_paths([str(paths.library)])
    # 同名文件、不同正文（不同内容哈希），放第二目录避免路径幂等跳过。
    _write(paths, "另一目录/同名书.txt", _body("乙书不同内容。"))
    second = svc.import_paths([str(paths.library)])

    books = first.items + second.items
    book_ids = {it.book_id for it in books if it.book_id}
    assert len(book_ids) == 2
    assert _count(db, orm.BookRow) == 2
    # 两本各自保留自己的当前版本，不合并版本序列。
    for bid in book_ids:
        versions = _versions(db, bid)
        assert len(versions) == 1
        assert versions[0]["status"] == orm.VERSION_STATUS_CURRENT


# ---- 11. 身份待确认：登记 uncertain 线索，不切换当前版本 ----

def test_uncertain_relation_recorded(env):
    db, svc, paths = env
    _write(paths, "书.txt", _body("a。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id
    cur_before = svc.get_current_version(book_id)

    data = _body("待确认版本").encode("utf-8")
    vid = svc.register_version_uncertain(
        book_id, source_path=str(paths.library / "书.txt"),
        sha=HashService.hash_bytes(data), size=len(data),
        original_name="书.txt", note="同路径哈希变化，身份待人工确认",
    )
    assert vid

    versions = _versions(db, book_id)
    uncertain = [v for v in versions if v["relation"] == orm.REL_UNCERTAIN]
    assert len(uncertain) == 1
    # 既有 current 未被 uncertain 切换。
    assert svc.get_current_version(book_id)["version_id"] == cur_before["version_id"]


# ---- 12. 旧版本指纹 / 路径 / 时间不被覆盖或删除 ----

def test_old_version_preserved_after_change(env):
    db, svc, paths = env
    _write(paths, "书.txt", _body("旧。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id
    old = _versions(db, book_id)[0]

    data = _body("新。").encode("utf-8")
    svc.register_version_change(
        book_id, source_path=str(paths.library / "书.txt"),
        sha=HashService.hash_bytes(data), size=len(data), original_name="书.txt",
    )
    old_after = _versions(db, book_id)[0]
    assert old_after["version_id"] == old["version_id"]
    assert old_after["sha256"] == old["sha256"]
    assert old_after["size"] == old["size"]
    assert old_after["source_path"] == old["source_path"]
    assert old_after["created_at"] == old["created_at"]


# ---- 13. 同版判定纯函数边界 ----

def test_is_same_content_pure_function():
    assert versioning.is_same_content("a" * 64, 100, "a" * 64, 100)
    # 大小不一致 → 不同内容。
    assert not versioning.is_same_content("a" * 64, 100, "a" * 64, 101)
    # 哈希不一致 → 不同内容。
    assert not versioning.is_same_content("a" * 64, 100, "b" * 64, 100)
    # 空哈希 → 保守判不同。
    assert not versioning.is_same_content("", 100, "a" * 64, 100)
    assert not versioning.is_same_content("", 0, "", 0)


# ---- R1：同路径内容变化接入真实入库链路（经 import_paths 入口）----

def _file_sha(text: str) -> str:
    return HashService.hash_bytes(text.encode("utf-8"))


def test_r1_same_path_rewrite_auto_change_version(env):
    """原路径正文改写后经正常入库入口：自动记 same_path_changed，旧版转历史。"""
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("旧版甲。"))
    first = svc.import_paths([str(paths.library)])
    book_id = first.items[0].book_id
    old = _versions(db, book_id)[0]

    # 原路径覆盖改写（文件名 / 题名 / 作者不变），再次走正常入库入口。
    _write(paths, "沈既明-北岸来信.txt", _body("新版乙。"))
    second = svc.import_paths([str(paths.library)])
    assert second.items[0].state == STATE_INGESTED
    assert second.items[0].book_id == book_id

    versions = _versions(db, book_id)
    assert len(versions) == 2
    old_row, new_row = versions
    # 旧版 historical、新版唯一 current，关系 changed。
    assert old_row["status"] == orm.VERSION_STATUS_HISTORICAL
    assert new_row["status"] == orm.VERSION_STATUS_CURRENT
    assert new_row["relation"] == orm.REL_CHANGED
    # 父子链：新版指向旧版。
    assert new_row["parent_version_id"] == old_row["version_id"]
    # 旧版哈希 / 大小 / 路径 / 时间 / 版本 ID 全部保留，未被覆盖。
    assert old_row["sha256"] == old["sha256"]
    assert old_row["size"] == old["size"]
    assert old_row["source_path"] == old["source_path"]
    assert old_row["original_name"] == old["original_name"]
    assert old_row["created_at"] == old["created_at"]
    assert old_row["version_id"] == old["version_id"]
    # 新指纹与本次文件内容一致。
    assert new_row["sha256"] == second.items[0].sha256
    assert new_row["sha256"] == _file_sha(_body("新版乙。"))


def test_r1_two_rewrites_full_chain_single_current(env):
    """连续两次真实改写并重新导入：完整父子链，全程仅一条 current。"""
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("v1。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    _write(paths, "沈既明-北岸来信.txt", _body("v2 内容"))
    svc.import_paths([str(paths.library)])
    _write(paths, "沈既明-北岸来信.txt", _body("v3 内容"))
    svc.import_paths([str(paths.library)])

    versions = _versions(db, book_id)
    assert len(versions) == 3
    assert [v["relation"] for v in versions] == [
        orm.REL_INITIAL, orm.REL_CHANGED, orm.REL_CHANGED,
    ]
    current = [v for v in versions if v["status"] == orm.VERSION_STATUS_CURRENT]
    assert len(current) == 1 and current[0]["sha256"] == versions[-1]["sha256"]
    # 父子链 v3 → v2 → v1。
    assert versions[1]["parent_version_id"] == versions[0]["version_id"]
    assert versions[2]["parent_version_id"] == versions[1]["version_id"]


def test_r1_revert_to_history_no_second_current(env):
    """内容变回历史指纹：复用既有历史行，恢复 current，不新增行、不留两个 current。"""
    db, svc, paths = env
    v1_text = _body("v1 历史内容。")
    v2_text = _body("v2 中间内容。")
    _write(paths, "沈既明-北岸来信.txt", v1_text)
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    _write(paths, "沈既明-北岸来信.txt", v2_text)
    svc.import_paths([str(paths.library)])

    # 正文写回 v1 历史指纹。
    _write(paths, "沈既明-北岸来信.txt", v1_text)
    revert = svc.import_paths([str(paths.library)])
    assert revert.items[0].state == STATE_INGESTED

    versions = _versions(db, book_id)
    # 历史复用：不新增第三个版本行。
    assert len(versions) == 2
    current = [v for v in versions if v["status"] == orm.VERSION_STATUS_CURRENT]
    assert len(current) == 1
    # 恢复为 v1 历史指纹；v2 转历史，历史记录未被删除 / 覆盖。
    assert current[0]["sha256"] == _file_sha(v1_text)
    v2_row = next(v for v in versions if v["sha256"] == _file_sha(v2_text))
    assert v2_row["status"] == orm.VERSION_STATUS_HISTORICAL


def test_r1_identity_conflict_uncertain_no_merge(env):
    """路径身份与查重归属冲突：保守记 uncertain，不切当前版本、不误合并。"""
    db, svc, paths = env
    body_a = _body("甲书正文。")
    body_b = _body("乙书不同正文。")
    name_a = "沈既明-北岸来信.txt"
    name_b = "顾清溪-云间旧事.txt"
    # 书 A：路径 沈既明-北岸来信。
    _write(paths, name_a, body_a)
    book_a = _item(svc.import_paths([str(paths.library)]), name_a).book_id
    # 书 B：另一路径、另一作者 / 书名。
    _write(paths, name_b, body_b)
    r_b = svc.import_paths([str(paths.library)])
    book_b = _item(r_b, name_b).book_id
    assert book_a != book_b

    # 把 A 的路径改写为 B 的正文内容（哈希命中 B，但路径历史归属 A）。
    _write(paths, name_a, body_b)
    r = svc.import_paths([str(paths.library)])
    a_item = _item(r, name_a)

    # 仍归 A，不并入 B；结果待人工确认。
    assert a_item.book_id == book_a
    assert a_item.needs_confirm is True
    # A 的当前版本仍是 v1，未被冲突内容切换。
    cur = svc.get_current_version(book_a)
    assert cur["sha256"] == _file_sha(body_a)
    # 未误建 / 合并：仍两本。
    assert _count(db, orm.BookRow) == 2
    # uncertain 线索登记到 A。
    a_versions = _versions(db, book_a)
    uncertain = [v for v in a_versions if v["relation"] == orm.REL_UNCERTAIN]
    assert len(uncertain) == 1
    assert uncertain[0]["sha256"] == _file_sha(body_b)


def test_r1_path_update_failure_rolls_back_partial(env, monkeypatch):
    """版本登记 / 指纹更新中途失败：整个事务回滚，不留半成品。"""
    db, svc, paths = env
    name = "沈既明-北岸来信.txt"
    _write(paths, name, _body("旧版。"))
    first = svc.import_paths([str(paths.library)])
    book_id = first.items[0].book_id
    old_sha = first.items[0].sha256

    new_text = _body("回滚版本。")
    # 模拟版本登记中途抛错（替换为抛错函数）。
    def _boom(*args, **kwargs):
        raise RuntimeError("模拟中途失败，触发回滚")
    monkeypatch.setattr(versioning, "record_change", _boom)
    _write(paths, name, new_text)
    r = svc.import_paths([str(paths.library)])
    assert r.items[0].state == STATE_FAILED

    # 文件指纹未被更新（仍旧哈希），版本表无新增，旧版仍 current。
    with db.session() as s:
        file_row = s.scalars(
            select(orm.BookFileRow).where(
                orm.BookFileRow.book_id == book_id,
                orm.BookFileRow.source_path.endswith("沈既明-北岸来信.txt"),
            )
        ).first()
    assert file_row.sha256 == old_sha

    versions = _versions(db, book_id)
    assert len(versions) == 1
    assert versions[0]["status"] == orm.VERSION_STATUS_CURRENT
    assert versions[0]["sha256"] == old_sha

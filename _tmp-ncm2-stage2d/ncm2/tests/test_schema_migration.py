"""Schema 6 → 7 迁移验证（D6-A · 隔离数据库，禁止使用正式 library.db）。

**证据边界（沿用 D3.1 第二轮补证明确标注）**：

- 下列旧库由**现行 ORM 建表后 DROP 批次 D 表、再把版本号改回 6** 构造，属于
  "伪旧库"，**不是**从真实历史 Schema 6 库导出的结构快照；
- 本批可证明的范围仅限：① 升级路径创建批次 D 新表与关键索引；② 注入的
  样例旧表数据在升级后保留；③ 版本号推进到 7；④ 重复迁移幂等；⑤ 空库初始化与
  升级库表集合一致；⑥ 测试库位于隔离 tmp_path；
- 本批**不能**证明历史 Schema 6 的全部列、约束、索引与现行测试库逐列一致；
  真实历史结构一致性属【未验证 / 设计边界】，待取得真实旧库 DDL 或结构快照后
  另行补验；
- 全程使用 ``tmp_path`` 隔离 SQLite，不连接、不修改正式 ``library.db``，不写正式
  资料目录。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, inspect, select, text

from ncm2.db.base import SchemaMeta
from ncm2.db.database import SCHEMA_VERSION, Database
from ncm2.library import orm
from ncm2.library.pending_service import PendingService
from ncm2.tasks import models as task_models

D3_TABLES = {"auth_grants", "auth_grant_objects", "security_audit_events"}
D6_TABLES = {"audit_intents", "confirm_credentials"}
ALL_BATCH_D_TABLES = D3_TABLES | D6_TABLES
# IN-next-A 新增：查重候选表与免查重对表（Schema 9）。
IN_NEXT_A_TABLES = {"candidates", "book_distinct_pairs"}
# C-1 新增：入库侧本地版本留痕表（Schema 10）。
C1_TABLES = {"book_versions"}
ALL_DROPPED_TABLES = ALL_BATCH_D_TABLES | IN_NEXT_A_TABLES | C1_TABLES

LEGACY_TABLES = {
    "books", "metadata_op_records", "book_files", "book_archive_entries",
    "tasks", "task_events", "task_logs", "task_results",
}


def _seed_legacy_data(db: Database) -> None:
    """向既有旧表写入样例数据（schema 6 口径）。"""
    with db.session() as s:
        s.add(orm.BookRow(
            book_id="b-mig-1", title="迁移样例书", author="迁移作者",
            sort_title="迁移样例书", sort_author="迁移作者", summary="旧数据",
            tags="tag-a", completion="已完结", rating=5, confirmed=True,
        ))
        s.add(orm.MetadataOpRecord(
            op_id="op-mig-1", op_type="tag_edit", book_id="b-mig-1",
            title="迁移样例书", field_changes='{"tags":"tag-a"}',
            before_json="{}", after_json='{"tags":"tag-a"}', status="ok",
        ))
        s.add(orm.BookFileRow(
            file_id="f-mig-1", book_id="b-mig-1", source_path="/legacy/b.txt",
            sha256="a" * 64, size=1024, original_name="b.txt",
        ))
        s.add(orm.ArchiveEntryRow(
            entry_id="e-mig-1", book_id="b-mig-1", file_id="f-mig-1",
            version_id="v1", version_no=1, archive_path="/archive/b.zip",
            source_sha256="a" * 64, archive_sha256="b" * 64, size=1024,
            kind="initial", status="verified",
        ))
        s.add(task_models.TaskRecord(
            task_id="t-mig-1", task_type="archive", name="迁移样例任务",
            status="succeeded", params_json='{"k":1}', context_json="{}",
        ))
    with db.session() as s:
        s.add(task_models.TaskEvent(
            event_id="ev-mig-1", task_id="t-mig-1", from_status="queued",
            to_status="succeeded", event_type="status_change", message="完成",
        ))
        s.add(task_models.TaskLog(
            log_id="log-mig-1", task_id="t-mig-1", level="info",
            stage="done", message="旧任务日志",
        ))
        s.add(task_models.TaskResult(
            result_id="r-mig-1", task_id="t-mig-1", outcome="SUCCESS",
            summary="旧结果", detail_json="{}",
        ))


def _build_schema6_legacy_db(path: Path) -> Database:
    """构造伪旧库（非真实历史快照）：现行 ORM 全量建表 → DROP 批次 D 表 → 回写版本 6。

    仅用于验证新表创建与样例旧数据保留；历史真实列 / 约束 / 索引一致性不在本用例
    覆盖范围（见模块 docstring 证据边界）。
    """
    db = Database(path)
    db.create_all()
    with db.engine.connect() as conn:
        for table in ALL_DROPPED_TABLES:
            conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
        conn.commit()
    _seed_legacy_data(db)
    with db.session() as s:
        row = s.get(SchemaMeta, "schema_version")
        row.value = "6"
    return db


def test_upgrade_preserves_legacy_tables_and_data(tmp_path: Path):
    """升级后既有表与样例数据完整，不丢字段、不丢行。"""
    path = tmp_path / "ncm2.db"
    legacy = _build_schema6_legacy_db(path)
    legacy.close()

    upgraded = Database(path)
    upgraded.create_all()

    with upgraded.session() as s:
        book = s.get(orm.BookRow, "b-mig-1")
        assert book is not None
        assert book.title == "迁移样例书"
        assert book.author == "迁移作者"
        assert book.summary == "旧数据"

        op = s.get(orm.MetadataOpRecord, "op-mig-1")
        assert op is not None and op.status == "ok"

        f = s.get(orm.BookFileRow, "f-mig-1")
        assert f is not None and f.sha256 == "a" * 64 and f.size == 1024

        entry = s.get(orm.ArchiveEntryRow, "e-mig-1")
        assert entry is not None and entry.status == "verified"

        task = s.get(task_models.TaskRecord, "t-mig-1")
        assert task is not None and task.status == "succeeded"
        result = s.get(task_models.TaskResult, "r-mig-1")
        assert result is not None and result.outcome == "SUCCESS"

        # 旧表行数核验
        assert s.scalar(select(func.count()).select_from(orm.BookRow)) == 1
        assert s.scalar(select(func.count()).select_from(task_models.TaskRecord)) == 1
    upgraded.close()


def test_upgrade_creates_d3_tables_and_indexes(tmp_path: Path):
    """升级后批次 D 三张新表创建，关键索引存在。"""
    path = tmp_path / "ncm2.db"
    legacy = _build_schema6_legacy_db(path)
    legacy.close()

    upgraded = Database(path)
    upgraded.create_all()

    inspector = inspect(upgraded.engine)
    tables = set(inspector.get_table_names())
    assert ALL_BATCH_D_TABLES <= tables

    grant_indexes = {idx["name"] for idx in inspector.get_indexes("auth_grants")}
    assert any("status" in name for name in grant_indexes)
    obj_indexes = {idx["name"] for idx in inspector.get_indexes("auth_grant_objects")}
    assert any("grant_id" in name for name in obj_indexes)
    intent_indexes = {idx["name"] for idx in inspector.get_indexes("audit_intents")}
    assert any("status" in name for name in intent_indexes)
    upgraded.close()


def test_upgrade_creates_innext_a_tables_and_constraints(tmp_path: Path):
    """升级后 IN-next-A 候选表 / 免查重对表创建，唯一约束与外键列在位。"""
    path = tmp_path / "ncm2.db"
    legacy = _build_schema6_legacy_db(path)
    legacy.close()

    upgraded = Database(path)
    upgraded.create_all()

    inspector = inspect(upgraded.engine)
    tables = set(inspector.get_table_names())
    assert IN_NEXT_A_TABLES <= tables

    cand_uniq = [u["column_names"] for u in inspector.get_unique_constraints("candidates")]
    assert sorted(["new_book_id", "existing_book_id"]) in [sorted(c) for c in cand_uniq]

    pair_uniq = [u["column_names"] for u in inspector.get_unique_constraints("book_distinct_pairs")]
    assert sorted(["book_a", "book_b"]) in [sorted(c) for c in pair_uniq]

    cand_fk = {fk["referred_table"] for fk in inspector.get_foreign_keys("candidates")}
    pair_fk = {fk["referred_table"] for fk in inspector.get_foreign_keys("book_distinct_pairs")}
    assert "books" in cand_fk
    assert "books" in pair_fk
    upgraded.close()


def test_upgrade_creates_c1_version_table_and_constraints(tmp_path: Path):
    """升级后 C-1 版本留痕表创建，唯一约束（书+哈希+大小）与外键在位。"""
    path = tmp_path / "ncm2.db"
    legacy = _build_schema6_legacy_db(path)
    legacy.close()

    upgraded = Database(path)
    upgraded.create_all()

    inspector = inspect(upgraded.engine)
    tables = set(inspector.get_table_names())
    assert C1_TABLES <= tables

    ver_uniq = [u["column_names"] for u in inspector.get_unique_constraints("book_versions")]
    assert sorted(["book_id", "sha256", "size"]) in [sorted(c) for c in ver_uniq]

    ver_fk = {fk["referred_table"] for fk in inspector.get_foreign_keys("book_versions")}
    assert "books" in ver_fk
    upgraded.close()


def test_schema_version_advances_to_7(tmp_path: Path):
    """升级后 schema_meta 版本记为当前版本（7）。"""
    path = tmp_path / "ncm2.db"
    legacy = _build_schema6_legacy_db(path)
    legacy.close()

    upgraded = Database(path)
    upgraded.create_all()
    with upgraded.session() as s:
        assert s.get(SchemaMeta, "schema_version").value == SCHEMA_VERSION
    upgraded.close()


def test_repeated_migration_is_idempotent(tmp_path: Path):
    """重复执行 create_all 不报错、不丢数据、版本仍为 7。"""
    path = tmp_path / "ncm2.db"
    legacy = _build_schema6_legacy_db(path)
    legacy.close()

    db = Database(path)
    db.create_all()
    db.create_all()  # 第二次重复迁移
    db.create_all()  # 第三次

    with db.session() as s:
        assert s.get(SchemaMeta, "schema_version").value == SCHEMA_VERSION
        assert s.get(orm.BookRow, "b-mig-1") is not None
        assert s.scalar(select(func.count()).select_from(orm.BookRow)) == 1
        tables = set(inspect(db.engine).get_table_names())
        assert ALL_DROPPED_TABLES <= tables
    db.close()


def test_fresh_init_table_set_matches_upgraded(tmp_path: Path):
    """空库初始化路径与旧库升级路径的表集合一致（新旧初始化口径一致）。"""
    fresh = Database(tmp_path / "fresh.db")
    fresh.create_all()
    fresh_tables = set(inspect(fresh.engine).get_table_names())
    fresh.close()

    path = tmp_path / "legacy.db"
    legacy = _build_schema6_legacy_db(path)
    legacy.close()
    upgraded = Database(path)
    upgraded.create_all()
    upgraded_tables = set(inspect(upgraded.engine).get_table_names())
    upgraded.close()

    assert fresh_tables == upgraded_tables


def test_tasks_attempts_column_added_on_upgrade(tmp_path: Path):
    """B2-a：旧库缺少 ``tasks.attempts`` 列时，create_all 补列且旧行保留、默认 0。"""
    path = tmp_path / "legacy_tasks.db"
    db = Database(path)
    db.create_all()
    with db.session() as s:
        s.add(task_models.TaskRecord(
            task_id="t-old-1", task_type="echo", name="旧任务",
            status="failed", params_json="{}", context_json="{}",
        ))
    # 模拟历史旧库：删掉补列迁移要补的列，版本回退。
    with db.engine.begin() as conn:
        conn.execute(text("ALTER TABLE tasks DROP COLUMN attempts"))
        conn.execute(text("UPDATE schema_meta SET value='17' WHERE key='schema_version'"))
    db.close()

    upgraded = Database(path)
    upgraded.create_all()
    cols = {c["name"] for c in inspect(upgraded.engine).get_columns("tasks")}
    assert "attempts" in cols
    with upgraded.session() as s:
        row = s.get(task_models.TaskRecord, "t-old-1")
        assert row is not None
        assert int(row.attempts or 0) == 0
        assert s.get(SchemaMeta, "schema_version").value == SCHEMA_VERSION
    upgraded.close()


def test_pending_version_compare_columns_present(tmp_path: Path):
    """第一批：book_files / book_versions 落字数 / 章节数 / 末章展示线索列。"""
    db = Database(tmp_path / "cols.db")
    db.create_all()
    inspector = inspect(db.engine)
    file_cols = {c["name"] for c in inspector.get_columns("book_files")}
    version_cols = {c["name"] for c in inspector.get_columns("book_versions")}
    for col in ("chars", "chapter_count", "last_chapter"):
        assert col in file_cols
        assert col in version_cols
    db.close()


def test_legacy_db_uses_isolated_path(tmp_path: Path):
    """迁移测试库位于隔离 tmp_path，路径为绝对路径且在临时目录下。"""
    db = Database(tmp_path / "iso" / "ncm2.db")
    assert db.db_path.is_absolute()
    assert tmp_path in db.db_path.parents
    db.close()


def test_sqlite_runs_wal_and_synchronous_full(tmp_path: Path):
    """A-3：执行前持久化口径为 WAL + synchronous=FULL（SQLite 语义下每次 commit fsync）。

    证据边界：本用例只核验连接实际读到的 PRAGMA 配置为 FULL / WAL；不证明任意
    硬件、文件系统或掉电工况下绝对不丢失，也不把 commit 返回成功等同于绝对断电持久。
    """
    db = Database(tmp_path / "sync.db")
    with db.engine.connect() as conn:
        synchronous = conn.execute(text("PRAGMA synchronous")).scalar()
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
    db.close()
    assert synchronous == 2  # 2 = FULL（1=NORMAL，0=OFF）
    assert str(journal_mode).lower() == "wal"


# =====================================================================
# Schema 13 → 14：book_files / book_versions 缺列真实迁移（D8-1 复核整改）
# =====================================================================

PENDING_VERSION_COLUMNS = ("chars", "chapter_count", "last_chapter")


def _build_schema13_db(path: Path) -> Database:
    """构造缺六列的 Schema 13 旧库（伪旧库，证据边界同模块 docstring）。

    现行 ORM 全量建表 → 写入样例旧数据 → DROP ``book_files / book_versions`` 六列
    → 回写 ``schema_version=13``。SQLite 3.35+ 支持 DROP COLUMN。本用例证明的是
    缺列升级路径补列、旧数据保留、默认值、幂等与失败不推进；不证明历史真实 DDL
    逐列一致。全程隔离 tmp_path，不碰正式库 / 正式资料。
    """
    db = Database(path)
    db.create_all()
    with db.session() as s:
        s.add(orm.BookRow(
            book_id="b-13", title="十三版旧书", author="十三版作者",
            sort_title="十三版旧书", sort_author="十三版作者", summary="旧版正文",
            tags="", completion="已完结", rating=5, confirmed=True,
            needs_confirm=True,
        ))
        s.add(orm.BookFileRow(
            file_id="f-13", book_id="b-13", source_path="/legacy/13.txt",
            sha256="9" * 64, size=4096, original_name="13.txt",
        ))
        s.add(orm.BookVersionRow(
            version_id="v-13", book_id="b-13", source_path="/legacy/13.txt",
            sha256="9" * 64, size=4096, status="current", relation="initial",
            basis="旧版留痕", parent_version_id="", original_name="13.txt",
            task_id=None,
        ))
    with db.engine.begin() as conn:
        for table in ("book_files", "book_versions"):
            for col in PENDING_VERSION_COLUMNS:
                conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {col}"))
    with db.session() as s:
        row = s.get(SchemaMeta, "schema_version")
        row.value = "13"
    return db


def test_migrate_13_to_14_preserves_data_and_adds_columns(tmp_path: Path):
    """升级后六列出现，旧行 / 指纹 / 大小 / 版本关系完整保留，新列默认值正确。"""
    path = tmp_path / "s13.db"
    legacy = _build_schema13_db(path)
    # 迁移前确认六列确实不存在（真实缺列结构）。
    insp = inspect(legacy.engine)
    for table in ("book_files", "book_versions"):
        cols = {c["name"] for c in insp.get_columns(table)}
        assert not set(PENDING_VERSION_COLUMNS) & cols
    legacy.close()

    db = Database(path)
    db.create_all()

    insp = inspect(db.engine)
    for table in ("book_files", "book_versions"):
        cols = {c["name"] for c in insp.get_columns(table)}
        assert set(PENDING_VERSION_COLUMNS) <= cols

    with db.session() as s:
        book = s.get(orm.BookRow, "b-13")
        assert book is not None
        assert book.title == "十三版旧书" and book.author == "十三版作者"
        assert book.summary == "旧版正文"

        f = s.get(orm.BookFileRow, "f-13")
        assert f is not None and f.sha256 == "9" * 64 and f.size == 4096
        assert f.original_name == "13.txt"
        assert f.chars == 0 and f.chapter_count == 0 and f.last_chapter == ""

        v = s.get(orm.BookVersionRow, "v-13")
        assert v is not None and v.relation == "initial"
        assert v.sha256 == "9" * 64 and v.size == 4096
        assert v.chars == 0 and v.chapter_count == 0 and v.last_chapter == ""

        assert s.scalar(select(func.count()).select_from(orm.BookRow)) == 1
        assert s.scalar(select(func.count()).select_from(orm.BookFileRow)) == 1
        assert s.scalar(select(func.count()).select_from(orm.BookVersionRow)) == 1
        assert s.get(SchemaMeta, "schema_version").value == SCHEMA_VERSION
    db.close()


def test_migrate_13_to_14_is_idempotent(tmp_path: Path):
    """重复迁移不重复加列、不改旧数据，版本保持 14。"""
    path = tmp_path / "s13.db"
    legacy = _build_schema13_db(path)
    legacy.close()

    db = Database(path)
    db.create_all()
    db.create_all()
    db.create_all()

    insp = inspect(db.engine)
    for table in ("book_files", "book_versions"):
        cols = {c["name"] for c in insp.get_columns(table)}
        assert set(PENDING_VERSION_COLUMNS) <= cols
        # 列集合不出现重复同名列（ADD COLUMN 不被重复执行）。
        all_names = [c["name"] for c in insp.get_columns(table)]
        assert len(all_names) == len(set(all_names))

    with db.session() as s:
        assert s.get(orm.BookRow, "b-13") is not None
        assert s.get(orm.BookFileRow, "f-13").sha256 == "9" * 64
        assert s.get(orm.BookVersionRow, "v-13").relation == "initial"
        assert s.scalar(select(func.count()).select_from(orm.BookRow)) == 1
        assert s.get(SchemaMeta, "schema_version").value == SCHEMA_VERSION
    db.close()


def test_migrate_failure_keeps_version_and_retry_succeeds(tmp_path: Path, monkeypatch):
    """迁移失败时版本号不提前推进到 14；故障解除后重试成功。"""
    path = tmp_path / "s13.db"
    legacy = _build_schema13_db(path)
    legacy.close()

    db = Database(path)

    def _boom(_self):
        raise RuntimeError("模拟迁移失败")

    monkeypatch.setattr(Database, "_migrate_column_additions", _boom)
    with pytest.raises(RuntimeError, match="模拟迁移失败"):
        db.create_all()
    with db.session() as s:
        assert s.get(SchemaMeta, "schema_version").value == "13"
        assert s.get(orm.BookRow, "b-13") is not None

    monkeypatch.undo()
    db.create_all()
    with db.session() as s:
        assert s.get(SchemaMeta, "schema_version").value == SCHEMA_VERSION
    insp = inspect(db.engine)
    for table in ("book_files", "book_versions"):
        assert set(PENDING_VERSION_COLUMNS) <= {
            c["name"] for c in insp.get_columns(table)
        }
    db.close()


def test_migrated_db_pending_service_listing_works(tmp_path: Path):
    """迁移后的库可被 PendingService 正常读取，不再出现缺列错误。"""
    path = tmp_path / "s13.db"
    legacy = _build_schema13_db(path)
    legacy.close()

    db = Database(path)
    db.create_all()
    svc = PendingService(db)

    items = svc.list_pending()
    assert any(item.book_id == "b-13" for item in items)

    versions = svc.list_versions_for("b-13")
    assert any(v.version_id == "v-13" for v in versions)

    db.close()

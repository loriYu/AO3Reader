"""M1 隔离数据层测试：建表、会话读写、持久化、回滚、隔离路径。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.base import SchemaMeta
from ncm2.db.database import SCHEMA_VERSION, Database


def test_create_all_writes_schema_version(tmp_path: Path):
    db = Database(tmp_path / "db" / "ncm2.db")
    db.create_all()
    with db.session() as s:
        row = s.get(SchemaMeta, "schema_version")
        assert row is not None
        assert row.value == SCHEMA_VERSION
    db.close()


def test_session_read_write_meta(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    with db.session() as s:
        s.add(SchemaMeta(key="probe", value="hello"))
    with db.session() as s:
        row = s.get(SchemaMeta, "probe")
        assert row is not None
        assert row.value == "hello"
    db.close()


def test_persists_across_reopen(tmp_path: Path):
    path = tmp_path / "ncm2.db"
    db1 = Database(path)
    db1.create_all()
    with db1.session() as s:
        s.add(SchemaMeta(key="probe", value="persist"))
    db1.close()

    db2 = Database(path)
    with db2.session() as s:
        assert s.get(SchemaMeta, "schema_version").value == SCHEMA_VERSION
        assert s.get(SchemaMeta, "probe").value == "persist"
    db2.close()


def test_session_rollback_on_error(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    with pytest.raises(RuntimeError):
        with db.session() as s:
            s.add(SchemaMeta(key="ghost", value="x"))
            raise RuntimeError("触发回滚")
    with db.session() as s:
        assert s.get(SchemaMeta, "ghost") is None
    db.close()


def test_db_path_is_isolated(tmp_path: Path):
    db = Database(tmp_path / "iso" / "ncm2.db")
    assert db.db_path.is_absolute()
    assert tmp_path in db.db_path.parents
    db.close()


def test_close_disposes_engine(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    db.close()
    # dispose 后再访问 engine 不抛异常
    assert db.engine is not None

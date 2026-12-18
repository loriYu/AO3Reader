"""隔离数据库连接与会话管理。

口径（r5b）：
- 开发与内测使用独立隔离数据库，不直连、不回填正式库；正式资料库接入须等 02 专题
  批准迁移方案；
- 本类只负责连接、会话生命周期与元数据表初始化，不内置旧版触发器 / FTS / 统计回填，
  那些归 02 专题。
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .base import Base, SchemaMeta

SCHEMA_VERSION = "3"  # M6-2：tasks 表加重复防护 fingerprint 列


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=30000")
    cur.close()


class Database:
    """隔离 SQLite 数据库入口。"""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite+pysqlite:///{self.db_path.as_posix()}"
        self.engine: Engine = create_engine(
            url,
            future=True,
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        event.listen(self.engine, "connect", _sqlite_pragmas)
        self._session_factory = sessionmaker(
            bind=self.engine, expire_on_commit=False, future=True
        )
        self._lock = threading.RLock()

    @property
    def metadata(self):
        return Base.metadata

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._session_factory()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    def create_all(self) -> None:
        """建出本批已注册的表，并写入 / 校正 schema 版本号。"""
        Base.metadata.create_all(self.engine)
        with self.session() as s:
            row = s.get(SchemaMeta, "schema_version")
            if row is None:
                s.add(SchemaMeta(key="schema_version", value=SCHEMA_VERSION))
            else:
                row.value = SCHEMA_VERSION

    def close(self) -> None:
        with self._lock:
            self.engine.dispose()

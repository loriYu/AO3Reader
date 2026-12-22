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
from sqlalchemy.pool import NullPool

from .base import Base, SchemaMeta

SCHEMA_VERSION = "9"  # IN-next-A：新增 candidates / book_distinct_pairs 查重候选与免查重对表


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    # D6-A3：执行前意图 / 审计记录采用 WAL + synchronous=FULL。SQLite 语义下
    # FULL 在每次 commit 落盘 fsync，缩小崩溃 / 掉电窗口；WAL 下 NORMAL 在崩溃
    # （含电源故障）时可能丢失最后已提交事务。该配置不构成对任意硬件、文件系统或
    # 掉电工况下绝对不丢失的保证，也不凭事务 commit 返回成功即声称绝对断电持久；
    # 性能代价由隔离短事务口径承担。
    cur.execute("PRAGMA synchronous=FULL")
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
            # SQLite + 调度工作线程 / 主线程并发：用 NullPool 让每个会话使用独立
            # DBAPI 连接、用完即关闭，避免底层连接跨线程复用导致 pysqlite abort；
            # 会话仍由 session() 内的重入锁串行化。
            poolclass=NullPool,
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
        # 隔离内测存在 M6 调度工作线程与主线程并发会话（批量任务写回 + UI / 轮询读）。
        # 用进程内重入锁把会话串行化：同一时刻只允许一个线程使用连接，避免
        # pysqlite 底层连接被多线程并发取用导致 abort；会话都为短事务，代价可接受。
        with self._lock:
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
        # 显式加载 ORM 模型模块，保证全部业务表注册到 Base.metadata，
        # 不依赖调用方是否已先 import reader / writer / seed。
        from ..library import orm as _orm  # noqa: F401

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

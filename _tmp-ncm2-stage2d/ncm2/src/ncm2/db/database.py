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

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from .base import Base, SchemaMeta

SCHEMA_VERSION = "19"  # S3-R1 B-2：新增 zip_password_entries（ZIP 密码库，create_all 建表，无补列）

# 既有表版本比较线索列，以及 C2-C5-R1 广告扫描留痕表的快照列。
# 结构：{表名: {列名: ADD COLUMN DDL 定义}}。ADD COLUMN 的 NOT NULL 列必须带非空
# 默认值，与 ORM 定义兼容：chars/chapter_count 默认 0，last_chapter 默认空串。
_COLUMN_ADDITIONS: dict[str, dict[str, str]] = {
    "book_files": {
        "chars": "INTEGER DEFAULT 0 NOT NULL",
        "chapter_count": "INTEGER DEFAULT 0 NOT NULL",
        "last_chapter": "VARCHAR(400) DEFAULT '' NOT NULL",
    },
    "book_versions": {
        "chars": "INTEGER DEFAULT 0 NOT NULL",
        "chapter_count": "INTEGER DEFAULT 0 NOT NULL",
        "last_chapter": "VARCHAR(400) DEFAULT '' NOT NULL",
    },
    "ad_scan_results": {
        # 扫描时刻简介 updated_at 快照可空（历史留痕无快照）；body_cleaned 快照非空默认 0。
        "summary_updated_at": "DATETIME",
        "original_body_cleaned": "BOOLEAN DEFAULT 0 NOT NULL",
    },
    "tasks": {
        "attempts": "INTEGER DEFAULT 0 NOT NULL",
    },
}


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
        """建出本批已注册的表，补齐既有表缺失列，并在迁移成功后校正 schema 版本号。

        迁移口径（Schema 13 → 14）：
        - ``Base.metadata.create_all`` 只补建尚不存在的新表，不会给既有表加列；
          既有表的缺列由 :meth:`_migrate_column_additions` 按实际列结构逐条 ALTER；
        - 缺列才加，已存在的列跳过，重复执行幂等；
        - 全部补列确认存在后才把 ``schema_version`` 推进到当前版本；中途失败保持
          旧版本号，不得谎报为当前版本，再次启动可安全重试；
        - 迁移只补列、不改写既有行，不重建表、不清空数据、不覆盖旧记录。
        """
        # 显式加载 ORM 模型模块，保证全部业务表注册到 Base.metadata，
        # 不依赖调用方是否已先 import reader / writer / seed。
        from ..library import orm as _orm  # noqa: F401

        Base.metadata.create_all(self.engine)
        self._migrate_column_additions()
        with self.session() as s:
            row = s.get(SchemaMeta, "schema_version")
            if row is None:
                s.add(SchemaMeta(key="schema_version", value=SCHEMA_VERSION))
            else:
                row.value = SCHEMA_VERSION

    def _migrate_column_additions(self) -> None:
        """对既有表补齐 ``_COLUMN_ADDITIONS`` 中缺失的列。

        逐条 ALTER TABLE ADD COLUMN；先按 inspector 实际列结构计算缺列集合，
        加列后二次校验六列全部存在。任何一步抛异常都向上抛出，此时版本号尚未
        推进；调用方重试时已存在的列会被跳过，不会重复加列。
        """
        inspector = inspect(self.engine)
        existing_tables = set(inspector.get_table_names())
        for table, columns in _COLUMN_ADDITIONS.items():
            if table not in existing_tables:
                # 全新库已由 create_all 建出且含全部列，无需补列。
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            missing = [name for name in columns if name not in existing]
            if not missing:
                continue
            with self.engine.begin() as conn:
                for name in missing:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {name} {columns[name]}")
                    )
        # 二次校验：补列全部确认存在，才允许上层把版本号推进到当前版本。
        inspector = inspect(self.engine)
        existing_tables = set(inspector.get_table_names())
        for table, columns in _COLUMN_ADDITIONS.items():
            if table not in existing_tables:
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name in columns:
                if name not in existing:
                    raise RuntimeError(
                        f"Schema 迁移失败：{table}.{name} 缺失，版本号不推进到 "
                        f"{SCHEMA_VERSION}"
                    )

    def close(self) -> None:
        with self._lock:
            self.engine.dispose()

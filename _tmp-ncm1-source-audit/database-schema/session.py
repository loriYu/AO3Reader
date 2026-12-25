"""数据库连接与建表。"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .models import Base, SchemaMeta

SCHEMA_VERSION = "1"


class Database:
    def __init__(self, db_path: str | Path):
        from sqlalchemy import create_engine

        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite+pysqlite:///{self.db_path.as_posix()}"
        self.engine: Engine = create_engine(
            url,
            future=True,
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        event.listen(self.engine, "connect", _sqlite_pragmas)
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        self._lock = threading.RLock()

    @contextmanager
    def session(self) -> Session:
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
        Base.metadata.create_all(self.engine)
        self._migrate_columns()
        with self.session() as s:
            row = s.get(SchemaMeta, "schema_version")
            if row is None:
                s.add(SchemaMeta(key="schema_version", value=SCHEMA_VERSION))
                s.add(SchemaMeta(key="app_created", value="1"))
            elif row.value != SCHEMA_VERSION:
                # 后续阶段在这里补充迁移逻辑；当前只升级版本号
                row.value = SCHEMA_VERSION

    def _migrate_columns(self) -> None:
        """老库补列：SQLAlchemy 的 create_all 不会给已存在的表加列，这里手工补。"""
        wanted = {            "books": {
                "deleted_at": "DATETIME",     # 回收站：非空表示已删除、可恢复
                "trash_reason": "VARCHAR(255) DEFAULT ''",
                "needs_archive": "BOOLEAN DEFAULT 0",   # 待本地归档标记
                "archive_name": "VARCHAR(120) DEFAULT ''",
                "update_seq": "INTEGER DEFAULT 0",      # 连载更新到第几更
                "update_source": "VARCHAR(64) DEFAULT ''",
                "tags": "TEXT DEFAULT ''",              # 标签 JSON，由 tagging 模块生成
                "sort_title": "VARCHAR(512) DEFAULT ''",  # 拼音排序键（百万级分页用）
                "sort_author": "VARCHAR(512) DEFAULT ''",
                # 每本书的统计值预先存一份：按字数/章数/大小排序时不用每次全表聚合，
                # 几十万本也不会把界面冻住。文件增删改由触发器维护。
                "stat_chars": "INTEGER DEFAULT 0",
                "stat_chapters": "INTEGER DEFAULT 0",
                "stat_size": "INTEGER DEFAULT 0",
                # 老库没有这一列时要补上，否则「未删除且已确认」的部分索引建不出来
                "needs_confirm": "BOOLEAN DEFAULT 0",
                # 扫尾判定命中信号（末章是番外/站点尾巴/像单篇等），送待处理后留档给人工判
                "tail_signal": "VARCHAR(255) DEFAULT ''",
                # 分级打星：0 未评/待铺底，1 待删候选（程序判），2 普通，3 重点
                "rating": "INTEGER DEFAULT 0",
                "rating_reason": "VARCHAR(255) DEFAULT ''",
                # 正文已去广告标记 + 留痕时间；已洗书不再重复进清洗队列
                "body_cleaned": "BOOLEAN DEFAULT 0",
                "body_cleaned_at": "DATETIME",
                # 来源平台标准名（认不出为空）；作者待补 / 书名存疑标记
                "source_platform": "VARCHAR(40) DEFAULT ''",
                "author_pending": "BOOLEAN DEFAULT 0",
                "title_flagged": "BOOLEAN DEFAULT 0",
            },
            "book_files": {
                "update_seq": "INTEGER DEFAULT 0",
            },
            "tasks": {
                # 老任务一律当成「提示过」：升级后不该把历史账重新弹一遍
                "confirm_prompted": "INTEGER DEFAULT 1",
                "serial_prompted": "INTEGER DEFAULT 1",
            },
            "vault_meta": {
                # 老库默认仍是加密模式；新库由用户首次启动时选择
                "mode": "VARCHAR(16) DEFAULT 'encrypted'",
            },
            "purge_queue": {
                "remote_identity": "TEXT DEFAULT ''",
                "cloud_status": "VARCHAR(20) DEFAULT ''",
                "failure_detail": "TEXT DEFAULT ''",
            },
            "file_locations": {
                "upload_state": "VARCHAR(20) DEFAULT ''",
                "upload_state_detail": "TEXT DEFAULT ''",
            },
        }
        with self.engine.connect() as conn:
            added: set[tuple[str, str]] = set()
            for table, columns in wanted.items():
                existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
                if not existing:
                    continue
                for name, ddl in columns.items():
                    if name in existing:
                        continue
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
                    added.add((table, name))
            # 老库里的书早就进了回收站、但没有「待归档」概念：只在刚加这一列时补一次标记，
            # 否则升级后点「增量归档并彻底删除」会说没有待归档的书。
            if ("books", "needs_archive") in added:
                conn.exec_driver_sql(
                    "UPDATE books SET needs_archive = 1 WHERE deleted_at IS NOT NULL"
                )
            # create_all 只建新表，老库上的索引不会自动补；分页排序全靠这两个。
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_books_sort_title ON books(sort_title)"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_books_sort_author ON books(sort_author)"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_books_sort_title_author_book "
                "ON books(sort_title, sort_author, book_id)"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_books_sort_author_title_book "
                "ON books(sort_author, sort_title, book_id)"
            )
            # 待上传/云端状态判断要按 (file_id, kind, state) 反复回查；
            # 只有 file_id 单列索引时，三万多本要逐条回表，一次查询近 1 秒。
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_file_locations_file_kind_state "
                "ON file_locations(file_id, kind, state)"
            )
            # 底栏「已校验本地 / 待上传」按 kind+state 计数，走这条覆盖索引不再回表
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_file_locations_kind_state "
                "ON file_locations(kind, state, file_id)"
            )
            # 整库回填/云端归位要按物理路径反查同路径的旧版记录；path 高基数，
            # 缺索引时按 kind+state 扫三万多行再逐行比 path，单条 UPDATE 一百多毫秒。
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_file_locations_path_kind_state "
                "ON file_locations(path, kind, state)"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_book_files_current "
                "ON book_files(is_current)"
            )
            # 按书取「当前版」文件时，如果只有 is_current 单列索引，SQLite 会对每本书
            # 扫一遍全部在版文件（3 万本 × 3.5 万行，查重直接卡死）。带上 content_id 才能直取。
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_book_files_content_current "
                "ON book_files(content_id, is_current)"
            )
            # 按字数/章数/大小排序时要做「每本书取最大值」的聚合，覆盖索引可免回表
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_book_files_sort_stats "
                "ON book_files(content_id, chars, chapter_count, size)"
            )
            # 书库分页的 WHERE 永远是「未删除 + 已确认」，而且按 sort_title 深翻页。
            # 索引里必须把 needs_confirm=0 也放进谓词，否则 SQLite 每跳一行都要回表
            # 判断这行要不要，3 万本翻到第 150 页要 0.5 秒；放进谓词后是纯索引扫描，
            # 翻到几十万行也只是顺序跳索引项，数据量再涨也是线性、可预期的。
            conn.exec_driver_sql("DROP INDEX IF EXISTS ix_books_live_title")
            conn.exec_driver_sql("DROP INDEX IF EXISTS ix_books_live_author")
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_books_pub_title "
                "ON books(sort_title, sort_author, book_id) "
                "WHERE deleted_at IS NULL AND needs_confirm = 0"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_books_pub_author "
                "ON books(sort_author, sort_title, book_id) "
                "WHERE deleted_at IS NULL AND needs_confirm = 0"
            )
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_books_live_updated "
                "ON books(updated_at) WHERE deleted_at IS NULL"
            )
            # 待确认页每次刷新都要 count(needs_confirm=1) + max(updated_at)，
            # 三万多本全表扫一遍要 60–70 ms；部分索引只装待确认的几百行。
            # 很老的库可能还没迁移出 needs_confirm 列，建索引失败不影响打开。
            try:
                conn.exec_driver_sql(
                    "CREATE INDEX IF NOT EXISTS ix_books_pending "
                    "ON books(needs_confirm, updated_at) WHERE needs_confirm = 1"
                )
            except Exception:  # noqa: BLE001
                pass
            # 书名/作者/标签的模糊搜索：LIKE '%词%' 天生要全表扫，3 万本 0.5 秒，
            # 上百万本时不可用。FTS5 的 trigram 分词器可以直接给 LIKE '%词%' 走索引
            # （SQLite ≥3.34，当前 3.53），子串命中结果和原来完全一致。
            #
            # 用 books.rowid 做键：FTS5 没有二级索引，按 book_id 删一行要扫全表，
            # 标签回填两万本会退化成 O(n²)。rowid 删除是 O(1)，触发器里同步。
            try:
                conn.exec_driver_sql("DROP TRIGGER IF EXISTS book_search_ai")
                conn.exec_driver_sql("DROP TRIGGER IF EXISTS book_search_au")
                conn.exec_driver_sql("DROP TRIGGER IF EXISTS book_search_ad")
                # 早期试验版本按 book_id 存，删除要扫全表；发现旧结构就重建一次
                cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(book_search)")}
                if "book_id" in cols:
                    conn.exec_driver_sql("DROP TABLE IF EXISTS book_search")
                conn.exec_driver_sql(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS book_search USING fts5("
                    "body, tokenize='trigram')"
                )
                conn.exec_driver_sql(
                    "CREATE TRIGGER IF NOT EXISTS book_search_ai AFTER INSERT ON books BEGIN "
                    "INSERT INTO book_search(rowid, body) VALUES (new.rowid, "
                    "lower(coalesce(new.title,'')||' '||coalesce(new.author,'')||' '||coalesce(new.tags,'')));"
                    " END"
                )
                conn.exec_driver_sql(
                    "CREATE TRIGGER IF NOT EXISTS book_search_au AFTER UPDATE OF title, author, tags ON books BEGIN "
                    "DELETE FROM book_search WHERE rowid = old.rowid;"
                    "INSERT INTO book_search(rowid, body) VALUES (new.rowid, "
                    "lower(coalesce(new.title,'')||' '||coalesce(new.author,'')||' '||coalesce(new.tags,'')));"
                    " END"
                )
                conn.exec_driver_sql(
                    "CREATE TRIGGER IF NOT EXISTS book_search_ad AFTER DELETE ON books BEGIN "
                    "DELETE FROM book_search WHERE rowid = old.rowid;"
                    " END"
                )
                # 只回填一次：用 schema_meta 里的标记记住「已建好」，否则每次启动
                # 都会把整库再塞一遍，FTS 表会无限膨胀。
                done = conn.exec_driver_sql(
                    "SELECT value FROM schema_meta WHERE key = 'book_search_ready'"
                ).scalar()
                if done != "1":
                    conn.exec_driver_sql("DELETE FROM book_search")
                    last = 0
                    while True:
                        rows = conn.exec_driver_sql(
                            "SELECT b.rowid, lower(coalesce(b.title,'')||' '||coalesce(b.author,'')"
                            "||' '||coalesce(b.tags,'')) FROM books b "
                            "WHERE b.rowid > ? ORDER BY b.rowid LIMIT 5000",
                            (last,),
                        ).fetchall()
                        if not rows:
                            break
                        conn.exec_driver_sql(
                            "INSERT INTO book_search(rowid, body) VALUES (?, ?)",
                            [tuple(row) for row in rows],
                        )
                        last = int(rows[-1][0])
                    conn.exec_driver_sql(
                        "INSERT OR REPLACE INTO schema_meta(key, value) "
                        "VALUES ('book_search_ready', '1')"
                    )
            except Exception:  # noqa: BLE001 - 没有 FTS5 就继续用原来的 LIKE
                pass
            # 统计列的触发器 + 一次性回填
            try:
                recompute = (
                    "UPDATE books SET "
                    "stat_chars = (SELECT COALESCE(MAX(f.chars),0) FROM book_contents c "
                    "JOIN book_files f ON f.content_id = c.content_id WHERE c.book_id = books.book_id), "
                    "stat_chapters = (SELECT COALESCE(MAX(f.chapter_count),0) FROM book_contents c "
                    "JOIN book_files f ON f.content_id = c.content_id WHERE c.book_id = books.book_id), "
                    "stat_size = (SELECT COALESCE(MAX(f.size),0) FROM book_contents c "
                    "JOIN book_files f ON f.content_id = c.content_id WHERE c.book_id = books.book_id) "
                )
                conn.exec_driver_sql("DROP TRIGGER IF EXISTS book_stats_ai")
                conn.exec_driver_sql("DROP TRIGGER IF EXISTS book_stats_au")
                conn.exec_driver_sql("DROP TRIGGER IF EXISTS book_stats_ad")
                conn.exec_driver_sql(
                    "CREATE TRIGGER book_stats_ai AFTER INSERT ON book_files BEGIN "
                    + recompute +
                    "WHERE book_id = (SELECT book_id FROM book_contents WHERE content_id = new.content_id);"
                    " END"
                )
                conn.exec_driver_sql(
                    "CREATE TRIGGER book_stats_au AFTER UPDATE OF chars, chapter_count, size, content_id ON book_files BEGIN "
                    + recompute +
                    "WHERE book_id = (SELECT book_id FROM book_contents WHERE content_id = old.content_id);"
                    + recompute +
                    "WHERE book_id = (SELECT book_id FROM book_contents WHERE content_id = new.content_id);"
                    " END"
                )
                conn.exec_driver_sql(
                    "CREATE TRIGGER book_stats_ad AFTER DELETE ON book_files BEGIN "
                    + recompute +
                    "WHERE book_id = (SELECT book_id FROM book_contents WHERE content_id = old.content_id);"
                    " END"
                )
                done = conn.exec_driver_sql(
                    "SELECT value FROM schema_meta WHERE key = 'book_stats_ready'"
                ).scalar()
                if done != "1":
                    max_rowid = int(conn.exec_driver_sql(
                        "SELECT COALESCE(MAX(rowid), 0) FROM books").scalar() or 0)
                    last = 0
                    while last < max_rowid:
                        conn.exec_driver_sql(
                            "UPDATE books SET "
                            "stat_chars = (SELECT COALESCE(MAX(f.chars),0) FROM book_contents c "
                            "JOIN book_files f ON f.content_id = c.content_id WHERE c.book_id = books.book_id), "
                            "stat_chapters = (SELECT COALESCE(MAX(f.chapter_count),0) FROM book_contents c "
                            "JOIN book_files f ON f.content_id = c.content_id WHERE c.book_id = books.book_id), "
                            "stat_size = (SELECT COALESCE(MAX(f.size),0) FROM book_contents c "
                            "JOIN book_files f ON f.content_id = c.content_id WHERE c.book_id = books.book_id) "
                            "WHERE rowid > ? AND rowid <= ?",
                            (last, last + 2000),
                        )
                        last += 2000
                    conn.exec_driver_sql(
                        "INSERT OR REPLACE INTO schema_meta(key, value) "
                        "VALUES ('book_stats_ready', '1')"
                    )
                    conn.exec_driver_sql(
                        "INSERT OR REPLACE INTO schema_meta(key, value) "
                        "VALUES ('book_stats_ready', '1')"
                    )
                # 排序索引要从单列升级成 (列, book_id)，只在第一次升级时重建。
                idx2 = conn.exec_driver_sql(
                    "SELECT value FROM schema_meta WHERE key = 'book_stats_idx2'"
                ).scalar()
                if idx2 != "1":
                    for col in ("stat_chars", "stat_chapters", "stat_size"):
                        conn.exec_driver_sql(f"DROP INDEX IF EXISTS ix_books_pub_{col}")
                    conn.exec_driver_sql(
                        "INSERT OR REPLACE INTO schema_meta(key, value) "
                        "VALUES ('book_stats_idx2', '1')"
                    )
                for col in ("stat_chars", "stat_chapters", "stat_size"):
                    conn.exec_driver_sql(
                        f"CREATE INDEX IF NOT EXISTS ix_books_pub_{col} ON books({col}, book_id) "
                        "WHERE deleted_at IS NULL AND needs_confirm = 0"
                    )
            except Exception:  # noqa: BLE001
                pass
            conn.commit()

    def close(self) -> None:
        self.engine.dispose()


def _sqlite_pragmas(dbapi_connection, _record):
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=30000")
    cur.close()

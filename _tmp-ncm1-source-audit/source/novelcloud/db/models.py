"""SQLAlchemy 数据模型。

核心关系：
    books ─ book_contents ─ book_files ─ file_locations
每本小说一个永久 book_id，每个正文/番外一个 content_id，
每个实际文件一个 file_id，每个存储位置一个 location_id。
改名、移动、上传、备份都不会改变这些编号。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Float,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class SchemaMeta(Base):
    __tablename__ = "schema_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class VaultMeta(Base):
    """主密码派生信息；只保存盐和校验串，绝不保存主密码本身。"""

    __tablename__ = "vault_meta"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    salt: Mapped[str] = mapped_column(String(128), default="")
    verifier: Mapped[str] = mapped_column(Text, default="")
    iterations: Mapped[int] = mapped_column(Integer, default=260000)
    # plain = 免密明文模式；encrypted = 主密码派生密钥加密
    mode: Mapped[str] = mapped_column(String(16), default="encrypted")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PasswordEntry(Base):
    __tablename__ = "password_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cipher: Mapped[str] = mapped_column(Text, default="")        # Fernet 密文
    note: Mapped[str] = mapped_column(String(255), default="")
    source: Mapped[str] = mapped_column(String(255), default="")  # 来源压缩包/备注
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    try_count: Mapped[int] = mapped_column(Integer, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Account(Base):
    """网盘账户（WebDAV / 百度 / 夸克）。凭据加密保存。"""

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    kind: Mapped[str] = mapped_column(String(20), default="webdav")
    role: Mapped[str] = mapped_column(String(20), default="primary")  # primary/backup
    base_url: Mapped[str] = mapped_column(Text, default="")
    root_path: Mapped[str] = mapped_column(Text, default="")
    username: Mapped[str] = mapped_column(String(255), default="")
    cipher: Mapped[str] = mapped_column(Text, default="")            # 密码/令牌密文
    extra: Mapped[str] = mapped_column(Text, default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class BaiduAccount(Base):
    """百度网盘 Cookie 会话（与 WebDAV 账户分开，避免被上传流程误当成主网盘）。"""

    __tablename__ = "baidu_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), default="百度网盘")
    cipher: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Book(Base):
    __tablename__ = "books"

    book_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(255), default="")
    author: Mapped[str] = mapped_column(String(255), default="")
    # 列表分页排序用：中文按拼音、英文按字母、数字按自然序。不能靠 SQLite 的 Unicode
    # 顺序，否则「阿」「爸」会按字形乱排；每次改书名/作者时由 before_insert/update 同步。
    sort_title: Mapped[str] = mapped_column(String(512), default="", index=True)
    sort_author: Mapped[str] = mapped_column(String(512), default="", index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(Text, default="")   # JSON: [{"g":分组,"t":标签}]
    series: Mapped[str] = mapped_column(String(255), default="")
    completion: Mapped[str] = mapped_column(String(20), default="未知")
    title_source: Mapped[str] = mapped_column(String(64), default="")
    author_source: Mapped[str] = mapped_column(String(64), default="")
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    confirm_reason: Mapped[str] = mapped_column(String(255), default="")
    tail_signal: Mapped[str] = mapped_column(String(255), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)   # 非空=在回收站
    trash_reason: Mapped[str] = mapped_column(String(255), default="")
    needs_archive: Mapped[bool] = mapped_column(Boolean, default=False)   # 进回收站后待本地 ZIP 归档
    archive_name: Mapped[str] = mapped_column(String(120), default="")    # 已归档所在的 ZIP 包名
    update_seq: Mapped[int] = mapped_column(Integer, default=0)           # 连载书更新到第几更（0=无更号）
    update_source: Mapped[str] = mapped_column(String(64), default="")    # 更号来源（文件名/人工）
    # 分级打星（清洗前置）：0=未评/待铺底，1=待删候选（程序判），2=普通，3=重点
    rating: Mapped[int] = mapped_column(Integer, default=0, index=True)
    rating_reason: Mapped[str] = mapped_column(String(255), default="")   # 定级命中理由（供清单复核）
    body_cleaned: Mapped[bool] = mapped_column(Boolean, default=False, index=True)  # 正文已去广告标记
    body_cleaned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 去广告留痕时间
    source_platform: Mapped[str] = mapped_column(String(40), default="")  # 来源平台标准名，认不出为空
    author_pending: Mapped[bool] = mapped_column(Boolean, default=False)  # 作者待补标记
    title_flagged: Mapped[bool] = mapped_column(Boolean, default=False)    # 书名存疑标记
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    contents: Mapped[list["BookContent"]] = relationship(back_populates="book", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_books_title_author", "title", "author"),
        # 分页排序要 ORDER BY sort_title, sort_author, book_id；复合索引才能避免
        # SQLite 为最后一项建临时 B 树（百万行时深翻页会从 0.5 秒变 16 秒）。
        Index("ix_books_sort_title_author_book", "sort_title", "sort_author", "book_id"),
        Index("ix_books_sort_author_title_book", "sort_author", "sort_title", "book_id"),
    )


def _keep_book_sort_keys(_mapper, _connection, book: Book) -> None:
    """写入前把标题/作者变成可 SQL 排序的拼音键。

    百万级书库不可能每次刷新都在 Python 里把全库重新排序；列表分页要直接
    ``ORDER BY sort_title``。pinyin_key 自带缓存，同一批导入不会重复算。
    """
    from ..core.util import pinyin_key

    book.sort_title = pinyin_key(book.title)
    book.sort_author = pinyin_key(book.author)


event.listen(Book, "before_insert", _keep_book_sort_keys)
event.listen(Book, "before_update", _keep_book_sort_keys)


class ArchiveMark(Base):
    """本地 ZIP 归档索引的镜像表。

    归档索引在 `archive_index.json` 里，分页 SQL 不能拿一个 Python set 去过滤百万行；
    这里只存已归档的 book_id，刷新索引时整表重写一次，查询走 EXISTS。
    """

    __tablename__ = "book_archive_marks"

    book_id: Mapped[str] = mapped_column(String(32), primary_key=True)


class BookDistinctPair(Base):
    """人工确认过「这两本是不同的书」的书对（主要来自手动拆书）。

    查重按书名主体分组，拆出来的两本主体一样，下次扫描还会被当成疑似重复。
    这里记一笔「已经人工认定为两本」，分组时把这条边去掉；之后新导入的书
    跟其中任意一本撞名，仍然照常提示——只免掉这两本之间。
    """

    __tablename__ = "book_distinct_pairs"

    pair_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    book_a: Mapped[str] = mapped_column(String(32), index=True)
    book_b: Mapped[str] = mapped_column(String(32), index=True)
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BookContent(Base):
    __tablename__ = "book_contents"
    content_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.book_id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="main")  # main/extra
    seq: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(255), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    book: Mapped[Book] = relationship(back_populates="contents")
    files: Mapped[list["BookFile"]] = relationship(back_populates="content", cascade="all, delete-orphan")


class BookFile(Base):
    __tablename__ = "book_files"

    file_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    content_id: Mapped[str] = mapped_column(ForeignKey("book_contents.content_id", ondelete="CASCADE"), index=True)
    format: Mapped[str] = mapped_column(String(10), default="txt")
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    chars: Mapped[int] = mapped_column(Integer, default=0)
    chars_no_space: Mapped[int] = mapped_column(Integer, default=0)
    chinese_chars: Mapped[int] = mapped_column(Integer, default=0)
    chapter_count: Mapped[int] = mapped_column(Integer, default=0)
    first_chapter: Mapped[str] = mapped_column(String(255), default="")
    last_chapter: Mapped[str] = mapped_column(String(255), default="")
    encoding: Mapped[str] = mapped_column(String(40), default="")
    version_tag: Mapped[str] = mapped_column(String(255), default="")
    quality_flags: Mapped[str] = mapped_column(String(255), default="")
    volume_info: Mapped[str] = mapped_column(String(255), default="")
    volume_index: Mapped[int] = mapped_column(Integer, default=0)
    update_seq: Mapped[int] = mapped_column(Integer, default=0)      # 这份文件对应的「更N」
    original_name: Mapped[str] = mapped_column(String(400), default="")
    current_name: Mapped[str] = mapped_column(String(400), default="")
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    compare_note: Mapped[str] = mapped_column(Text, default="")
    parse_state: Mapped[str] = mapped_column(String(20), default="ok")  # ok/failed/partial
    parse_note: Mapped[str] = mapped_column(Text, default="")
    head_sample: Mapped[str] = mapped_column(Text, default="")
    tail_sample: Mapped[str] = mapped_column(Text, default="")
    source_ref: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    content: Mapped[BookContent] = relationship(back_populates="files")
    locations: Mapped[list["FileLocation"]] = relationship(back_populates="file", cascade="all, delete-orphan")


class FileLocation(Base):
    __tablename__ = "file_locations"

    location_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    file_id: Mapped[str] = mapped_column(ForeignKey("book_files.file_id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="local")  # local/cloud/backup/pending_delete
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    path: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(30), default="pending")  # pending/verified/failed/cleanup_ready
    remote_id: Mapped[str] = mapped_column(String(255), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    retain_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    # 上传状态机：''（未走上传）/ pending / uploading / registered / unknown /
    # pending_hash / conflict / verified。
    # uploading=请求已发出；registered=远端已写但台账未登记；unknown=结果未知待核对；
    # pending_hash=远端暂不可核验哈希待复核；conflict=已确认远端同名内容冲突（如哈希不一致）。
    upload_state: Mapped[str] = mapped_column(String(20), default="", index=True)
    # 上传状态细节 JSON：remote_path / attempt_at / error / remote_size。
    upload_state_detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    file: Mapped[BookFile] = relationship(back_populates="locations")

    __table_args__ = (Index("ix_locations_kind_path", "kind", "path"),)


class Candidate(Base):
    """书名/作者/简介的多来源候选项。人工确认的记录优先。"""

    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.book_id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String(20), default="title")
    value: Mapped[str] = mapped_column(Text, default="")
    source_kind: Mapped[str] = mapped_column(String(40), default="")
    source_ref: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TaskRecord(Base):
    __tablename__ = "tasks"

    task_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    type: Mapped[str] = mapped_column(String(30), default="import")
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    payload: Mapped[str] = mapped_column(Text, default="{}")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    parent_id: Mapped[str] = mapped_column(String(32), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    # 这两个标记以前塞在 payload 里，查一次就得把整条 payload（几十 KB 的整批书清单）解析一遍；
    # 独立成列后，SQL 直接过滤，界面刷新不用再碰 payload。
    confirm_prompted: Mapped[int] = mapped_column(Integer, default=0)
    serial_prompted: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LogRecord(Base):
    __tablename__ = "logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    level: Mapped[str] = mapped_column(String(10), default="INFO")
    module: Mapped[str] = mapped_column(String(40), default="")
    task_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    action: Mapped[str] = mapped_column(String(60), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[str] = mapped_column(Text, default="")


class ChangeRecord(Base):
    """云端外部变更记录（新增/改名/删除/替换）。"""

    __tablename__ = "changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="")
    path: Mapped[str] = mapped_column(Text, default="")
    old_path: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    handled: Mapped[bool] = mapped_column(Boolean, default=False)


class PurgeQueue(Base):
    """待删队列（方案 A：扫描落队列，删除环节批量消费，扫描与删除解耦）。

    扫描判定命中自动删类（乱码不可救 / 填零损坏 / 解析失败 / 过短残篇 / 重复副本）
    先落 pending；删除环节逐条 purge（归档剔条目 + 云端清除 + 清 DB），成功置 done、
    失败置 failed 留 message。snapshot 为删除前留证的台账快照 JSON。
    """

    __tablename__ = "purge_queue"

    entry_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    # 不设外键：书 purge 成功后队列 done 记录要留痕审计，不能随 books 级联删掉。
    book_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    reason: Mapped[str] = mapped_column(String(60), default="")
    snapshot: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    # 删除前快照的远端对象身份（JSON 数组）：[{account_id, backend, path, remote_id}]，
    # 供失败重排/人工核对时重新定位远端对象；旧条目缺此字段为空，不得猜测远端对象。
    remote_identity: Mapped[str] = mapped_column(Text, default="")
    # 云端删除结果：none / deleted / kept / unknown；kept 表示仍有远端残留。
    cloud_status: Mapped[str] = mapped_column(String(20), default="")
    # 结构化失败原因（JSON）：残留路径、失败项、operation/attempt 标识。
    failure_detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

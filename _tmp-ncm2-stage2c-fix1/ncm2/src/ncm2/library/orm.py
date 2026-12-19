"""批次 A 只读台账映射（最小子集）。

仅映射本地只读浏览所需的 ``books`` 主表字段，列名与旧版 v0.4.207
``novelcloud/db/models.py`` 的 ``Book`` 保持一致，便于后续 02 专题迁移对齐。

口径：
- 本映射只供 ``library.reader`` 读取；不在此处提供写入 / 更新 / 删除方法；
- 不建立旧版 contents / files / locations 等完整关系映射（归后续专题）；
- 不挂旧版 before_insert / before_update 拼音排序键事件；排序键缺省时由
  reader 回退到原始标题 / 作者列。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db.base import Base

# 批次 B 操作记录落库状态值（与 models.CHANGE_* 对齐）。
OP_STATUS_OK = "ok"
OP_STATUS_FAILED = "failed"
OP_STATUS_SKIPPED = "skipped"

# 批次 C 归档 / 版本条目种类与核验状态。
ARCHIVE_KIND_INITIAL = "initial"
ARCHIVE_KIND_CHANGED = "changed"
ARCHIVE_KIND_DUPLICATE = "duplicate"

ARCHIVE_STATUS_VERIFIED = "verified"
ARCHIVE_STATUS_PENDING = "pending"
ARCHIVE_STATUS_MISMATCH = "mismatch"
ARCHIVE_STATUS_MISSING = "missing"
ARCHIVE_STATUS_REJECTED = "rejected"


class BookRow(Base):
    """books 主表只读映射（批次 A 子集）。"""

    __tablename__ = "books"

    book_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    author: Mapped[str] = mapped_column(String(255), default="")
    sort_title: Mapped[str] = mapped_column(String(512), default="", index=True)
    sort_author: Mapped[str] = mapped_column(String(512), default="", index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(Text, default="")
    series: Mapped[str] = mapped_column(String(255), default="")
    completion: Mapped[str] = mapped_column(String(20), default="未知")
    rating: Mapped[int] = mapped_column(Integer, default=0, index=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    source_platform: Mapped[str] = mapped_column(String(40), default="")
    body_cleaned: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    title_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    author_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MetadataOpRecord(Base):
    """本地元数据整理操作记录（批次 B4）。

    与 ``books`` 的写回在同一事务内落库，保证记录与真实结果一致；
    ``before_json`` 为整行快照，供受控撤销比对。仅在隔离库建表。
    """

    __tablename__ = "metadata_op_records"

    op_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    op_type: Mapped[str] = mapped_column(String(32), index=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    field_changes: Mapped[str] = mapped_column(Text, default="")
    before_json: Mapped[str] = mapped_column(Text, default="")
    after_json: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), index=True, default=OP_STATUS_OK)
    reason: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    expected_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


class BookFileRow(Base):
    """批次 C：资料文件身份与当前文件指纹。

    只记录隔离 Library 内源文件的身份与内容指纹；一致性判定只认 SHA256
    原始字节，不凭文件名、扩展名或 mtime。
    """

    __tablename__ = "book_files"
    __table_args__ = (UniqueConstraint("book_id", "source_path", name="uq_book_file_path"),)

    file_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    source_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    original_name: Mapped[str] = mapped_column(String(400), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


class ArchiveEntryRow(Base):
    """批次 C：归档副本身份与版本留痕。

    每条记录对应一次归档动作；``duplicate`` 复用既有已核验副本，不新建副本。
    版本关联经 ``parent_entry_id`` 指向上一版本条目，历史版本可沿链追溯。
    """

    __tablename__ = "book_archive_entries"

    entry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    file_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    version_id: Mapped[str] = mapped_column(String(64), index=True)
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    archive_path: Mapped[str] = mapped_column(Text, default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    archive_sha256: Mapped[str] = mapped_column(String(64), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    parent_entry_id: Mapped[str] = mapped_column(String(64), default="")
    task_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())

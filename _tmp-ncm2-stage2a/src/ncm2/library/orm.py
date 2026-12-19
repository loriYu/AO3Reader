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

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..db.base import Base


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
